"""Privileged account changes and the local, one-time owner setup."""
from datetime import datetime, timezone
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Cookie, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from . import auth, store

router = APIRouter(prefix="/api/admin")


def initialize():
    with store.connection() as (conn, _):
        conn.execute("CREATE TABLE IF NOT EXISTS admin_setup (id INTEGER PRIMARY KEY, completed INTEGER NOT NULL)")
        conn.execute("INSERT INTO admin_setup VALUES (1, 0) ON CONFLICT (id) DO NOTHING")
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


class VerifiedChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current_password: str = Field(min_length=1, max_length=256)
    role: Literal["administrator", "super_admin", "dispatcher", "disabled"]


class AdminCreation(VerifiedChange):
    role: Literal["administrator", "super_admin"]
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=12, max_length=256)


def verify(conn, p, user, token, password):
    lock(conn)
    row = conn.execute(
        f"SELECT a.salt, a.password_hash FROM accounts a JOIN login_sessions s ON a.username = s.username "
        f"WHERE a.username = {p} AND a.role = 'super_admin' AND s.token_hash = {p} AND s.expires > {p}",
        (user["username"], auth.session_hash(token or ""), int(auth.time()))).fetchone()
    if not row or not auth.compare_digest(auth.password_hash(password, row[0]), row[1]):
        raise HTTPException(403, "Super Admin password verification failed.")


@router.get("/accounts", dependencies=[Depends(super_admin)])
def accounts():
    with store.connection() as (conn, _):
        rows = conn.execute("SELECT username, role, unit_id FROM accounts ORDER BY username").fetchall()
        return [{"username": name, "role": role, "unit_id": unit} for name, role, unit in rows]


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
        row = conn.execute(f"SELECT role FROM accounts WHERE username = {p}", (username,)).fetchone()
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
        conn.execute(f"UPDATE accounts SET role = {p}, unit_id = NULL WHERE username = {p}",
                     (payload.role, username))
        conn.execute(f"DELETE FROM login_sessions WHERE username = {p}", (username,))
        promoted = payload.role == "super_admin" or (payload.role == "administrator" and before != "super_admin")
        audit(conn, p, user["username"], username, "promoted" if promoted else "permission changed",
              before, payload.role)
