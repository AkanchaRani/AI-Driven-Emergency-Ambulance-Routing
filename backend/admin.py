"""Privileged account changes and the local, one-time owner setup."""
from datetime import datetime, timezone
import json
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Cookie, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from . import auth, email_verification as mail, relationships, store

router = APIRouter(prefix="/api/admin")


def initialize():
    with store.connection() as (conn, _):
        conn.execute("CREATE TABLE IF NOT EXISTS admin_setup (id INTEGER PRIMARY KEY, completed INTEGER NOT NULL)")
        conn.execute("INSERT INTO admin_setup VALUES (1, 0) ON CONFLICT (id) DO NOTHING")
        conn.execute("CREATE TABLE IF NOT EXISTS suspended_accounts (username TEXT PRIMARY KEY, previous_role TEXT NOT NULL)")
        conn.execute("CREATE TABLE IF NOT EXISTS permission_audit (id TEXT PRIMARY KEY, occurred_at TEXT NOT NULL, "
                     "actor TEXT NOT NULL, target TEXT NOT NULL, action TEXT NOT NULL, before_role TEXT, "
                     "after_role TEXT NOT NULL, unit_id TEXT)")


def lock(conn):
    # This row is shared across processes and serializes privilege changes in both databases.
    conn.execute("UPDATE admin_setup SET completed = completed WHERE id = 1")


def audit(conn, p, actor, target, action, before, after, unit=None):
    marks = ", ".join([p] * 8)
    conn.execute(f"INSERT INTO permission_audit VALUES ({marks})",
                 (uuid4().hex, datetime.now(timezone.utc).isoformat(), actor, target, action, before, after, unit))


def bootstrap(username, password):
    username = auth.validated_username(username, password)
    with store.connection() as (conn, p):
        result = conn.execute("UPDATE admin_setup SET completed = 1 WHERE id = 1 AND completed = 0")
        if result.rowcount != 1:
            raise ValueError("Super Admin setup has already been completed.")
        auth.insert_account(conn, p, username, password, "super_admin", None)
        audit(conn, p, "local setup", username, "created", None, "super_admin")


def super_admin(user: Annotated[dict, Depends(auth.current_user)]):
    if user["role"] != "super_admin":
        raise HTTPException(403, "A Super Admin account is required.")
    return user


class PasswordProof(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current_password: str = Field(min_length=1, max_length=256)


class VerifiedChange(PasswordProof):
    role: Literal["administrator", "super_admin", "dispatcher", "disabled"]


class AdminCreation(VerifiedChange):
    role: Literal["administrator", "super_admin"]
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=12, max_length=256)


def verify(conn, p, user, token, password, *, allow_administrator=False):
    lock(conn)
    roles = "('super_admin','administrator')" if allow_administrator else "('super_admin')"
    row = conn.execute(
        f"SELECT a.salt, a.password_hash FROM accounts a JOIN login_sessions s ON a.username = s.username "
        f"WHERE a.username = {p} AND a.role IN {roles} AND s.token_hash = {p} AND s.expires > {p}",
        (user["username"], auth.session_hash(token or ""), int(auth.time()))).fetchone()
    if not row or not auth.compare_digest(auth.password_hash(password, row[0]), row[1]):
        raise HTTPException(403, "Super Admin password verification failed.")


@router.get("/accounts", dependencies=[Depends(super_admin)])
def accounts():
    from . import recovery

    with store.connection() as (conn, _):
        rows = conn.execute("""SELECT a.username, a.role, a.unit_id, e.verified_at IS NOT NULL,
                                      s.previous_role IS NOT NULL
            FROM accounts a LEFT JOIN recovery_emails e ON e.username=a.username
            LEFT JOIN suspended_accounts s ON s.username=a.username ORDER BY a.username""").fetchall()
        super_count = sum(role == "super_admin" for _, role, *_ in rows)
        return [{"username": name, "role": role, "unit_id": unit,
                 "can_suspend": role in recovery.ACTIVE and (role != "super_admin" or super_count > 1),
                 "can_reactivate": role == "disabled" and bool(previous),
                 "can_request_reset": role in recovery.ACTIVE and bool(verified),
                 "last_super_admin": role == "super_admin" and super_count == 1}
                for name, role, unit, verified, previous in rows]


@router.get("/audit", dependencies=[Depends(super_admin)])
def history():
    columns = ("occurred_at", "actor", "target", "action", "before_role", "after_role", "unit_id")
    with store.connection() as (conn, _):
        rows = conn.execute(f"SELECT {', '.join(columns)} FROM permission_audit "
                            "ORDER BY occurred_at DESC, id DESC LIMIT 100").fetchall()
    return [dict(zip(columns, row)) for row in rows]


@router.post("/accounts", status_code=201)
def create(payload: AdminCreation, user: Annotated[dict, Depends(super_admin)],
           token: Annotated[str | None, Cookie(alias=auth.COOKIE)] = None):
    try:
        username = auth.validated_username(payload.username, payload.password)
        with store.connection() as (conn, p):
            verify(conn, p, user, token, payload.current_password)
            auth.insert_account(conn, p, username, payload.password, payload.role, None)
            audit(conn, p, user["username"], username, "created", None, payload.role)
    except ValueError as error:
        raise HTTPException(400, str(error)) from error
    return {"username": username, "role": payload.role}


@router.patch("/accounts/{username}", status_code=204)
def change(username: str, payload: VerifiedChange, user: Annotated[dict, Depends(super_admin)],
           token: Annotated[str | None, Cookie(alias=auth.COOKIE)] = None):
    with store.connection() as (conn, p):
        verify(conn, p, user, token, payload.current_password)
        row = conn.execute(f"SELECT role,unit_id FROM accounts WHERE username = {p}", (username,)).fetchone()
        if not row:
            raise HTTPException(404, "Account not found.")
        before = row[0]
        if before == payload.role:
            return
        if before == "super_admin":
            count = conn.execute("SELECT COUNT(*) FROM accounts WHERE role = 'super_admin'").fetchone()[0]
            if count <= 1:
                raise HTTPException(409, "Keep at least one active Super Admin.")
        if before in ("pending", "disabled", "rejected", "public") and payload.role != "disabled":
            raise HTTPException(409, "Only active, previously approved accounts can be promoted here.")
        if payload.role == "disabled":
            if before in ("pending", "rejected"):
                raise HTTPException(409, "Use the registration review controls.")
            conn.execute(f"INSERT INTO suspended_accounts VALUES ({p},{p})", (username, before))
            conn.execute(f"UPDATE accounts SET role='disabled' WHERE username={p}", (username,))
        else:
            if row[1]:
                raise HTTPException(409, "An assigned ambulance must be reviewed before changing this role.")
            conn.execute(f"UPDATE accounts SET role = {p}, unit_id = NULL WHERE username = {p}",
                         (payload.role, username))
        conn.execute(f"DELETE FROM login_sessions WHERE username = {p}", (username,))
        conn.execute(f"DELETE FROM email_challenges WHERE username = {p}", (username,))
        promoted = payload.role == "super_admin" or (payload.role == "administrator" and before != "super_admin")
        audit(conn, p, user["username"], username, "promoted" if promoted else "permission changed",
              before, payload.role)


@router.post("/accounts/{username}/reactivate", status_code=204)
def reactivate(username: str, payload: PasswordProof, user: Annotated[dict, Depends(super_admin)],
               token: Annotated[str | None, Cookie(alias=auth.COOKIE)] = None):
    with store.connection() as (conn, p):
        verify(conn, p, user, token, payload.current_password)
        row = conn.execute(f"DELETE FROM suspended_accounts WHERE username={p} RETURNING previous_role",
                           (username,)).fetchone()
        result = conn.execute(f"UPDATE accounts SET role={p} WHERE username={p} AND role='disabled'",
                              (row[0], username)) if row else None
        if result is None or result.rowcount != 1:
            raise HTTPException(409, "No recorded suspension can be reversed for this account.")
        audit(conn, p, user["username"], username, "reactivated", "disabled", row[0])


@router.post("/accounts/{username}/password-reset")
def reset_account(username: str, payload: PasswordProof, user: Annotated[dict, Depends(super_admin)],
                  session: Annotated[str | None, Cookie(alias=auth.COOKIE)] = None):
    from . import recovery

    recovery.available()
    if not mail.allow("admin-reset", user["username"], 5):
        raise HTTPException(429, "Too many reset requests. Try again later.")
    with store.connection() as (conn, p):
        verify(conn, p, user, session, payload.current_password)
        conn.execute(f"UPDATE accounts SET role=role WHERE username={p}", (username,))
        row = conn.execute(f"""SELECT a.role,a.password_hash,e.email FROM accounts a
            JOIN recovery_emails e ON a.username=e.username
            WHERE a.username={p} AND e.verified_at IS NOT NULL""", (username,)).fetchone()
        if not row or row[0] not in recovery.ACTIVE:
            raise HTTPException(409, "An active account with a verified recovery email is required.")
        role, credential, email = row
        token = mail.issue(conn, p, "reset-password", username, email, credential)
        audit(conn, p, user["username"], username, "password reset requested", role, role)
    if not mail.send_link(email, "Reset your PulseRoute password", "reset-password", token):
        raise HTTPException(503, "The email provider did not accept the reset request.")
    return {"message": "The email provider accepted the password reset request."}


def deletion_impact(conn, p, username):
    account = conn.execute(f"SELECT role,unit_id FROM accounts WHERE username={p}", (username,)).fetchone()
    if not account:
        raise HTTPException(404, "Account not found.")
    snapshot = json.loads(conn.execute("SELECT payload FROM dispatch_state WHERE id=1").fetchone()[0])
    counts = {
        label: conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {column}={p}", (username,)).fetchone()[0]
        for label, table, column in (
            ("staff verification", "staff_verifications", "username"),
            ("support tickets", "support_tickets", "owner"),
            ("incident records", "srs_requests", "created_by"),
            ("sessions", "login_sessions", "username"),
            ("recovery emails", "recovery_emails", "username"),
            ("email challenges", "email_challenges", "username"),
            ("notification receipts", "notification_reads", "username"),
        )
    }
    counts["public reports"] = sum(r.get("owner") == username for r in snapshot.get("public_reports", {}).values())
    counts["incident records"] = max(counts["incident records"], sum(
        r.get("created_by") == username for r in relationships.incident_records(snapshot).values()))
    blocking = [key for key in ("staff verification", "support tickets", "incident records", "public reports")
                if counts[key]]
    if account[1]:
        blocking.append("ambulance assignment")
    if account[0] == "super_admin" and conn.execute(
        "SELECT COUNT(*) FROM accounts WHERE role='super_admin'"
    ).fetchone()[0] <= 1:
        blocking.append("last active Super Admin")
    return {"role": account[0], "counts": counts, "blocking": blocking}


@router.get("/accounts/{username}/deletion-impact", dependencies=[Depends(super_admin)])
def preview_deletion(username: str):
    with store.connection() as (conn, p):
        return deletion_impact(conn, p, username)


class DeleteAccount(PasswordProof):
    confirmation: str = Field(min_length=1, max_length=64)


@router.post("/accounts/{username}/delete", status_code=204)
def delete_account(username: str, payload: DeleteAccount, user: Annotated[dict, Depends(super_admin)],
                   token: Annotated[str | None, Cookie(alias=auth.COOKIE)] = None):
    if payload.confirmation != username or user["username"] == username:
        raise HTTPException(400, "Confirm the exact username of another account.")
    with store.connection() as (conn, p):
        verify(conn, p, user, token, payload.current_password)
        conn.execute("UPDATE dispatch_state SET revision=revision WHERE id=1")
        if p != "?":
            conn.execute(f"SELECT username FROM accounts WHERE username={p} FOR UPDATE", (username,))
        impact = deletion_impact(conn, p, username)
        if impact["blocking"]:
            raise HTTPException(409, "Account has protected dependencies. Review deletion impact.")
        for table in ("login_sessions", "email_challenges", "recovery_emails", "notification_reads", "suspended_accounts"):
            conn.execute(f"DELETE FROM {table} WHERE username={p}", (username,))
        conn.execute(f"INSERT INTO deleted_usernames VALUES ({p})", (username.lower(),))
        conn.execute(f"DELETE FROM accounts WHERE username={p}", (username,))
        audit(conn, p, user["username"], username, "deleted", impact["role"], "deleted")
