"""Fictional academic staff registry and verification workflow."""
from typing import Annotated, Literal

from psycopg import IntegrityError as PostgresIntegrityError

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, StringConstraints

from . import admin, auth, email_verification as mail, recovery, store

router = APIRouter(prefix="/api/staff-identity")
StaffRole = Literal["dispatcher", "crew"]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]


class Identity(recovery.EmailInput):
    full_name: Text
    employee_id: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9-]{2,40}$")]
    organization: Text
    role: StaffRole


class RegistryRecord(Identity):
    status: Literal["active", "suspended"]


class Application(Identity, auth.Credentials):
    pass


class Status(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["active", "suspended"]


def initialize():
    with store.connection() as (conn, _):
        conn.execute("""CREATE TABLE IF NOT EXISTS staff_registry (
            employee_id TEXT PRIMARY KEY, full_name TEXT NOT NULL, organization TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL, role TEXT NOT NULL, status TEXT NOT NULL)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS staff_verifications (
            username TEXT PRIMARY KEY REFERENCES accounts(username),
            employee_id TEXT UNIQUE NOT NULL REFERENCES staff_registry(employee_id),
            verified INTEGER NOT NULL DEFAULT 0, legacy INTEGER NOT NULL DEFAULT 0)""")


def normalized(text):
    return " ".join(text.split()).casefold()


def blocked(conn, p, username):
    return conn.execute(
        "SELECT 1 FROM staff_verifications v JOIN staff_registry r ON r.employee_id=v.employee_id "
        f"JOIN accounts a ON a.username=v.username WHERE v.username={p} AND r.status='suspended' AND a.role IN ('dispatcher','crew')", (username,)).fetchone() is not None


def check_approval(conn, p, username, role):
    row = conn.execute(
        "SELECT v.verified,r.status,r.role FROM staff_verifications v JOIN staff_registry r "
        f"ON r.employee_id=v.employee_id WHERE v.username={p}", (username,)).fetchone()
    if row != (1, "active", role):
        raise HTTPException(409, "Active registry match and verified official email are required.")


@router.get("/registry")
def registry(_: Annotated[dict, Depends(auth.administrator)]):
    with store.connection() as (conn, _):
        rows = conn.execute(
            "SELECT r.employee_id,r.full_name,r.organization,r.email,r.role,r.status,"
            "v.username,v.verified,v.legacy,a.role FROM staff_registry r "
            "LEFT JOIN staff_verifications v ON v.employee_id=r.employee_id "
            "LEFT JOIN accounts a ON a.username=v.username ORDER BY r.employee_id").fetchall()
    keys = ("employee_id", "full_name", "organization", "email", "role", "status",
            "username", "verified", "legacy", "account_role")
    return [dict(zip(keys, row)) for row in rows]


@router.post("/registry", status_code=201)
def add_record(payload: RegistryRecord, user: Annotated[dict, Depends(admin.super_admin)]):
    try:
        with store.connection() as (conn, p):
            admin.lock(conn)
            result = conn.execute(f"INSERT INTO staff_registry VALUES ({p},{p},{p},{p},{p},{p}) ON CONFLICT DO NOTHING",
                                  (payload.employee_id.upper(), payload.full_name, payload.organization,
                                   payload.email, payload.role, payload.status))
            if result.rowcount != 1:
                raise HTTPException(409, "Employee ID or official email is already registered.")
    except (store.sqlite3.IntegrityError, PostgresIntegrityError):
        raise HTTPException(409, "The official email is already associated with another account.") from None
    return {"message": "Registry record added."}


@router.patch("/registry/{employee_id}", status_code=204)
def change_status(employee_id: str, payload: Status, user: Annotated[dict, Depends(admin.super_admin)]):
    with store.connection() as (conn, p):
        admin.lock(conn)
        employee_id = employee_id.upper()
        conn.execute(f"UPDATE accounts SET role=role WHERE username IN (SELECT username FROM staff_verifications WHERE employee_id={p})",
                     (employee_id,))
        if conn.execute(f"UPDATE staff_registry SET status={p} WHERE employee_id={p}",
                        (payload.status, employee_id)).rowcount != 1:
            raise HTTPException(404, "Registry record not found.")
        if payload.status == "suspended":
            conn.execute(f"DELETE FROM login_sessions WHERE username IN (SELECT v.username FROM staff_verifications v JOIN accounts a ON a.username=v.username WHERE v.employee_id={p} AND a.role IN ('dispatcher','crew'))",
                         (employee_id,))
            conn.execute(f"DELETE FROM email_challenges WHERE purpose='verify-staff' AND username IN (SELECT username FROM staff_verifications WHERE employee_id={p})",
                         (employee_id,))


class LegacyApplication(Identity):
    current_password: Annotated[str, StringConstraints(min_length=1, max_length=256)]


def apply(payload, request, existing=None):
    recovery.available("Staff verification email is temporarily unavailable. Please try again later.")
    recovery.throttle(request, "staff-apply")
    if not mail.allow("staff-address", payload.email, 6):
        raise HTTPException(429, "Too many requests. Try again later.")
    employee_id = payload.employee_id.upper()
    try:
        name = existing["username"] if existing else auth.validated_username(payload.username, payload.password)
        with store.connection() as (conn, p):
            admin.lock(conn)
            row = conn.execute(f"SELECT full_name,organization,email,role,status FROM staff_registry WHERE employee_id={p}",
                               (employee_id,)).fetchone()
            if not row or (normalized(row[0]), normalized(row[1]), *row[2:]) != (
                    normalized(payload.full_name), normalized(payload.organization), payload.email, payload.role, "active"):
                raise HTTPException(400, "Staff details do not match an active academic registry record.")
            linked = conn.execute(f"SELECT username,verified,legacy FROM staff_verifications WHERE employee_id={p}",
                                  (employee_id,)).fetchone()
            if linked and linked != (name, 0, int(bool(existing))):
                raise HTTPException(409, "This employee ID already has an application.")
            if existing or linked:
                from secrets import compare_digest
                account = conn.execute(f"SELECT role,salt,password_hash FROM accounts WHERE username={p}", (name,)).fetchone()
                password = payload.current_password if existing else payload.password
                if not account or account[0] != (payload.role if existing else "pending") or not compare_digest(
                        auth.password_hash(password, account[1]), account[2]):
                    raise HTTPException(403, "Account credentials or role do not match.")
            else:
                auth.insert_account(conn, p, name, payload.password, "pending", None)
            if not linked:
                result = conn.execute(f"INSERT INTO staff_verifications VALUES ({p},{p},0,{p}) ON CONFLICT DO NOTHING",
                                      (name, employee_id, int(bool(existing))))
                if result.rowcount != 1:
                    raise HTTPException(409, "This account already has an application.")
            credential = conn.execute(f"SELECT password_hash FROM accounts WHERE username={p}", (name,)).fetchone()[0]
            token = mail.issue(conn, p, "verify-staff", name, payload.email, credential)
    except (store.sqlite3.IntegrityError, PostgresIntegrityError):
        raise HTTPException(409, "The official email is already associated with another account.") from None
    except ValueError as error:
        raise HTTPException(400, str(error)) from None
    if not mail.send_link(payload.email, "Verify your PulseRoute academic staff application", "verify-staff", token):
        raise HTTPException(503, "Email delivery failed. Submit the same application to retry.")
    return {"message": "Check your official inbox to verify your email. After verification, an administrator will review your request."}


@router.post("/enroll")
def enroll(payload: LegacyApplication, request: Request, user: Annotated[dict, Depends(auth.staff)]):
    if user["role"] not in ("dispatcher", "crew"):
        raise HTTPException(403, "Only existing operators and ambulance personnel can enroll here.")
    return apply(payload, request, user)


@router.post("/verify")
def verify(payload: recovery.Challenge, request: Request):
    recovery.available()
    recovery.throttle(request, "staff-verify")
    with store.connection() as (conn, p):
        name, email = recovery.redeem(conn, p, payload.token, "verify-staff", {"pending", "dispatcher", "crew"})
        row = conn.execute(
            "SELECT r.status,r.email FROM staff_verifications v JOIN staff_registry r "
            f"ON v.employee_id=r.employee_id WHERE v.username={p}", (name,)).fetchone()
        if row != ("active", email):
            raise HTTPException(400, "This link is invalid or expired.")
        conn.execute(f"UPDATE staff_verifications SET verified=1 WHERE username={p}", (name,))
    return {"message": "Mailbox verified. Administrator review is required for new accounts."}


def register(payload: Application, request: Request):
    return apply(payload, request)
