"""Account provisioning and database-backed browser sessions."""
from hashlib import scrypt, sha256
from hmac import compare_digest
import os
import re
from secrets import token_hex, token_urlsafe
from time import time
from typing import Annotated, Literal

from fastapi import APIRouter, Cookie, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field

from . import store


router = APIRouter(prefix="/api/auth")
COOKIE = "pulseroute_session"
SESSION_SECONDS = 8 * 60 * 60
REGISTRATION_ROLES = ("dispatcher", "crew", "pending", "public")


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


def initialize():
    with store.connection() as (conn, p):
        if p == "?":
            conn.execute("BEGIN IMMEDIATE")
        conn.execute("CREATE TABLE IF NOT EXISTS accounts "
                     "(username TEXT PRIMARY KEY, role TEXT NOT NULL, "
                     "salt TEXT NOT NULL, password_hash TEXT NOT NULL, unit_id TEXT)")
        if p == "?":
            columns = {row[1] for row in conn.execute("PRAGMA table_info(accounts)")}
            if "unit_id" not in columns:
                conn.execute("ALTER TABLE accounts ADD COLUMN unit_id TEXT")
        else:
            conn.execute("ALTER TABLE accounts ADD COLUMN IF NOT EXISTS unit_id TEXT")
        conn.execute("CREATE TABLE IF NOT EXISTS login_sessions "
                     "(token_hash TEXT PRIMARY KEY, username TEXT NOT NULL "
                     "REFERENCES accounts(username), expires BIGINT NOT NULL)")
        conn.execute("CREATE TABLE IF NOT EXISTS deleted_usernames (username TEXT PRIMARY KEY)")

def password_hash(password, salt):
    return scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**15, r=8, p=1,
                  maxmem=64 * 1024 * 1024).hex()


def normalized_username(username):
    username = username.strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{2,29}", username):
        raise ValueError("Username must be 3–30 characters, start with a letter or number, and use only letters, numbers, dots, underscores or hyphens.")
    return username.lower()


def validated_username(username, password):
    if not 12 <= len(password) <= 256:
        raise ValueError("Use a password of 12–256 characters.")
    return normalized_username(username)


def insert_account(conn, p, username, password, role, unit_id):
    salt = token_hex(16)
    digest = password_hash(password, salt)
    result = conn.execute(f"INSERT INTO accounts VALUES ({p}, {p}, {p}, {p}, {p}) "
                          "ON CONFLICT DO NOTHING",
                          (username, role, salt, digest, unit_id))
    if result.rowcount != 1:
        raise ValueError("That username already exists.")
    if conn.execute(f"SELECT 1 FROM deleted_usernames WHERE username={p}", (username,)).fetchone():
        raise ValueError("That username is reserved.")


def create_account(username, password, role, unit_id=None):
    username = validated_username(username, password)
    if role not in REGISTRATION_ROLES:
        raise ValueError("Invalid account role.")
    if role == "crew":
        if unit_id not in {unit["id"] for unit in store.read()[1]["units"]}:
            raise ValueError("Assign the crew account to a valid ambulance unit.")
    elif unit_id is not None:
        raise ValueError("Only crew accounts can be assigned an ambulance unit.")
    with store.connection() as (conn, p):
        insert_account(conn, p, username, password, role, unit_id)


def session_hash(token):
    return sha256(token.encode()).hexdigest()


def optional_user(token):
    from . import staff_identity

    if token:
        with store.connection() as (conn, p):
            row = conn.execute(
                "SELECT a.username, a.role, a.unit_id FROM login_sessions s JOIN accounts a "
                f"ON a.username = s.username WHERE s.token_hash = {p} AND s.expires > {p}",
                (session_hash(token), int(time()))).fetchone()
            if row and staff_identity.blocked(conn, p, row[0]):
                return None
        if row and row[1] not in ("disabled", "pending", "rejected"):
            return {"username": row[0], "role": row[1], "unit_id": row[2]}
    return None


def current_user(token: Annotated[str | None, Cookie(alias=COOKIE)] = None):
    user = optional_user(token)
    if user:
        return user
    raise HTTPException(401, "Sign in to continue.")


def staff(user: Annotated[dict, Depends(current_user)]):
    if user["role"] not in ("dispatcher", "crew", "administrator", "super_admin", "supervisor"):
        raise HTTPException(403, "A staff account is required.")
    return user


def dispatcher(user: Annotated[dict, Depends(current_user)]):
    if user["role"] != "dispatcher":
        raise HTTPException(403, "A dispatcher account is required.")


@router.post("/login")
def login(credentials: Credentials, response: Response,
          previous: Annotated[str | None, Cookie(alias=COOKIE)] = None):
    from . import staff_identity

    username = credentials.username.strip().lower()
    with store.connection() as (conn, p):
        row = conn.execute(f"SELECT role, salt, password_hash, unit_id FROM accounts WHERE username = {p}",
                           (username,)).fetchone()
    role, salt, expected, unit_id = row or ("", "0" * 32, "0" * 128, None)
    if not compare_digest(password_hash(credentials.password, salt), expected) or not row:
        raise HTTPException(401, "Incorrect username or password.")
    if role == "disabled":
        raise HTTPException(401, "Incorrect username or password.")
    if role == "rejected":
        raise HTTPException(403, "Your registration was rejected. Contact your administrator.")
    if role == "pending":
        with store.connection() as (conn, p):
            enrollment = conn.execute(
                f"SELECT verified FROM staff_verifications WHERE username={p}", (username,)).fetchone()
        message = ("Your email is verified. Your access request is awaiting administrator approval."
                   if not enrollment or enrollment[0] else
                   "Verify your official email before an administrator can review your request.")
        raise HTTPException(403, message)
    token = token_urlsafe(32)
    now = int(time())
    with store.connection() as (conn, p):
        # Serialize with password changes before issuing a session for this hash.
        valid = conn.execute(f"UPDATE accounts SET role = role WHERE username = {p} AND password_hash = {p} AND role = {p}",
                             (username, expected, role))
        if valid.rowcount != 1 or staff_identity.blocked(conn, p, username):
            raise HTTPException(401, "Credentials changed. Sign in again.")
        conn.execute(f"DELETE FROM login_sessions WHERE expires <= {p}", (now,))
        if previous:
            conn.execute(f"DELETE FROM login_sessions WHERE token_hash = {p}", (session_hash(previous),))
        conn.execute(f"INSERT INTO login_sessions VALUES ({p}, {p}, {p})",
                     (session_hash(token), username, now + SESSION_SECONDS))
    response.set_cookie(COOKIE, token, max_age=SESSION_SECONDS, httponly=True,
                        samesite="strict", secure=os.getenv("PULSEROUTE_SECURE_COOKIE") == "1")
    return {"username": username, "role": role, "unit_id": unit_id}


@router.get("/me")
def me(user: Annotated[dict, Depends(current_user)]):
    return user


@router.post("/logout", status_code=204)
def logout(response: Response, token: Annotated[str | None, Cookie(alias=COOKIE)] = None):
    if token:
        with store.connection() as (conn, p):
            conn.execute(f"DELETE FROM login_sessions WHERE token_hash = {p}", (session_hash(token),))
    response.delete_cookie(COOKIE)


def administrator(user: Annotated[dict, Depends(current_user)]):
    if user["role"] not in ("administrator", "super_admin"):
        raise HTTPException(403, "An administrator account is required.")
    return user


class ApprovalProof(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current_password: str = Field(min_length=1, max_length=256)


class Approval(ApprovalProof):
    role: Literal["dispatcher", "crew"]
    unit_id: str | None = Field(default=None, max_length=20)


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=12, max_length=256)


@router.get("/accounts", dependencies=[Depends(administrator)])
def pending_accounts():
    with store.connection() as (conn, _):
        rows = conn.execute("SELECT username FROM accounts WHERE role = 'pending' ORDER BY username").fetchall()
    return [row[0] for row in rows]


def decide_registration(username, role, unit_id, action, user, token, password):
    from . import admin, staff_identity

    with store.connection() as (conn, p):
        admin.verify(conn, p, user, token, password, allow_administrator=True)
        if action == "approved":
            staff_identity.check_approval(conn, p, username, role)
        updated = conn.execute(f"UPDATE accounts SET role = {p}, unit_id = {p} "
                               f"WHERE username = {p} AND role = 'pending'",
                               (role, unit_id, username))
        if updated.rowcount != 1:
            raise HTTPException(404, "Pending account not found.")
        admin.audit(conn, p, user["username"], username, action, "pending", role, unit_id)


@router.patch("/accounts/{username}", status_code=204)
def approve(username: str, approval: Approval, user: Annotated[dict, Depends(administrator)],
            token: Annotated[str | None, Cookie(alias=COOKIE)] = None):
    unit_id = None
    if approval.role == "crew":
        units = store.read()[1]["units"]
        if approval.unit_id not in {unit["id"] for unit in units}:
            raise HTTPException(422, "Select a valid ambulance unit.")
        unit_id = approval.unit_id
    decide_registration(username, approval.role, unit_id, "approved", user, token, approval.current_password)


@router.post("/accounts/{username}/reject", status_code=204)
def reject(username: str, proof: ApprovalProof, user: Annotated[dict, Depends(administrator)],
           token: Annotated[str | None, Cookie(alias=COOKIE)] = None):
    decide_registration(username, "rejected", None, "rejected", user, token, proof.current_password)


@router.post("/password", status_code=204)
def change_password(change: PasswordChange, response: Response,
                    user: Annotated[dict, Depends(current_user)]):
    username = user["username"]
    with store.connection() as (conn, p):
        salt, expected = conn.execute(
            f"SELECT salt, password_hash FROM accounts WHERE username = {p}", (username,)).fetchone()
        if not compare_digest(password_hash(change.current_password, salt), expected):
            raise HTTPException(400, "Current password is incorrect.")
        new_salt = token_hex(16)
        result = conn.execute(
            f"UPDATE accounts SET salt = {p}, password_hash = {p} WHERE username = {p} AND password_hash = {p}",
            (new_salt, password_hash(change.new_password, new_salt), username, expected))
        if result.rowcount != 1:
            raise HTTPException(409, "Password changed. Sign in again.")
        conn.execute(f"DELETE FROM login_sessions WHERE username = {p}", (username,))
    response.delete_cookie(COOKIE)
