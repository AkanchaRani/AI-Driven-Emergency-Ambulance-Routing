"""Opt-in account recovery for verified mailboxes."""
import logging
import re
from secrets import compare_digest, token_hex
from time import time
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from psycopg import IntegrityError as PostgresIntegrityError
from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import auth, email_verification as mail, store

router = APIRouter(prefix="/api/recovery")
ACTIVE = {"public", "dispatcher", "crew", "administrator", "super_admin", "supervisor"}


class EmailInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(max_length=254)

    @field_validator("email")
    @classmethod
    def normalize(cls, value):
        value = value.strip()
        if not value.isascii():
            raise ValueError("Enter a valid email address.")
        value = value.lower()
        local, _, domain = value.rpartition("@")
        labels = domain.split(".")
        if (local.startswith(".") or local.endswith(".") or ".." in local or any(
            not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in labels
        )) or not re.fullmatch(r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@[a-z0-9-]+(?:\.[a-z0-9-]+)+", value):
            raise ValueError("Enter a valid email address.")
        return value


class Enrollment(EmailInput):
    current_password: str = Field(min_length=1, max_length=256)


class Challenge(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")


class Reset(Challenge):
    password: str = Field(min_length=12, max_length=256)
    confirmation: str = Field(min_length=12, max_length=256)


def available(message="Email recovery is unavailable. Contact the project owner."):
    if not mail.configured():
        raise HTTPException(503, message)


def throttle(request, scope, maximum=15):
    if not mail.allow(scope, request.client.host if request.client else "unknown", maximum):
        raise HTTPException(429, "Too many requests. Try again later.")


@router.get("/status")
def status(response: Response):
    response.headers["Cache-Control"] = "no-store"
    enabled = mail.configured()
    return {"enabled": enabled, "test_sender": enabled and mail.test_sender()}


@router.get("/delivery-diagnostics")
def diagnostics(response: Response, _: Annotated[dict, Depends(auth.administrator)]):
    response.headers["Cache-Control"] = "no-store"
    with store.connection() as (db, _):
        rows = db.execute("SELECT day,provider,outcome,total FROM email_delivery_totals ORDER BY day DESC").fetchall()
    return {"delivery_confirmation": "Check the provider's transactional log for confirmed delivery or bounce.",
            "days": [dict(zip(("utc_day", "provider", "outcome", "count"), row)) for row in rows]}


@router.get("/email")
def enrolled(response: Response, user: Annotated[dict, Depends(auth.current_user)]):
    response.headers["Cache-Control"] = "no-store"
    with store.connection() as (conn, p):
        row = conn.execute(f"SELECT verified_at FROM recovery_emails WHERE username={p}",
                           (user["username"],)).fetchone()
    return {"verified": bool(row)}


@router.post("/email")
def enroll(payload: Enrollment, request: Request, user: Annotated[dict, Depends(auth.current_user)]):
    available()
    throttle(request, "enroll-peer")
    name = user["username"]
    if not mail.allow("enroll-account", name, 4) or not mail.allow("enroll-address", payload.email, 4):
        raise HTTPException(429, "Too many requests. Try again later.")
    with store.connection() as (conn, p):
        conn.execute(f"UPDATE accounts SET role=role WHERE username={p}", (name,))
        role, salt, credential = conn.execute(
            f"SELECT role,salt,password_hash FROM accounts WHERE username={p}", (name,)).fetchone()
        if role not in ACTIVE or not compare_digest(auth.password_hash(payload.current_password, salt), credential):
            raise HTTPException(403, "Current password is incorrect or account is unavailable.")
        token = mail.issue(conn, p, "verify-email", name, payload.email, credential)
    if not mail.send_link(payload.email, "Verify your PulseRoute recovery email", "verify-email", token):
        detail = ("Verification email could not be sent. Test delivery is limited to the Resend account owner's mailbox."
                  if mail.test_sender() else "Verification email could not be sent. Try again later.")
        raise HTTPException(503, detail)
    return {"message": "Verification email accepted by the provider. Check your inbox."}


def deliver(kind, email):
    try:
        with store.connection() as (conn, p):
            row = conn.execute(
                "SELECT a.username,a.password_hash FROM recovery_emails e "
                f"JOIN accounts a ON a.username=e.username WHERE lower(e.email)={p} "
                "AND a.role NOT IN ('pending','disabled','rejected')", (email,)).fetchone()
            if not row:
                return
            name, credential = row
            if kind == "password":
                token = mail.issue(conn, p, "reset-password", name, email, credential)
        if kind == "password":
            mail.send_link(email, "Reset your PulseRoute password", "reset-password", token)
        else:
            mail.send(email, "Your PulseRoute username", f"Your PulseRoute username is {name}.")
    except Exception:
        logging.getLogger(__name__).warning("Account recovery delivery task failed.")


@router.post("/request/{kind}", status_code=202)
def request_recovery(kind: Literal["username", "password"], payload: EmailInput,
                     request: Request, response: Response, tasks: BackgroundTasks):
    available()
    throttle(request, "recovery-peer")
    if mail.allow("recovery-address", payload.email, 3):
        tasks.add_task(deliver, kind, payload.email)
    response.headers["Cache-Control"] = "no-store"
    return {"message": "If this is an eligible, verified recovery address, check your inbox and spam folder. If you never verified a recovery address, contact the project owner."}


def redeem(conn, p, token, purpose, allowed_roles=ACTIVE):
    if p == "?":
        conn.execute("BEGIN IMMEDIATE")
    digest = auth.session_hash(token)
    row = conn.execute(f"SELECT username,email,credential FROM email_challenges WHERE digest={p} AND purpose={p}",
                       (digest, purpose)).fetchone()
    error = HTTPException(400, "This link is invalid or expired.")
    if not row:
        raise error
    username, email, fingerprint = row
    conn.execute(f"UPDATE accounts SET role=role WHERE username={p}", (username,))
    role, credential = conn.execute(f"SELECT role,password_hash FROM accounts WHERE username={p}",
                                    (username,)).fetchone()
    if role not in allowed_roles or not compare_digest(auth.session_hash(credential), fingerprint):
        raise error
    result = conn.execute(f"DELETE FROM email_challenges WHERE digest={p} AND purpose={p} AND expires>{p}",
                          (digest, purpose, int(time())))
    if result.rowcount != 1:
        raise error
    return username, email


@router.post("/email/verify")
def verify(payload: Challenge, request: Request):
    available()
    throttle(request, "redeem-peer", maximum=30)
    try:
        with store.connection() as (conn, p):
            name, email = redeem(conn, p, payload.token, "verify-email")
            conn.execute(
                f"INSERT INTO recovery_emails VALUES ({p},{p},{p}) ON CONFLICT(username) "
                "DO UPDATE SET email=excluded.email, verified_at=excluded.verified_at",
                (name, email, int(time())))
            conn.execute(f"DELETE FROM email_challenges WHERE username={p}", (name,))
    except (store.sqlite3.IntegrityError, PostgresIntegrityError):
        raise HTTPException(400, "This address cannot be enrolled.") from None
    return {"message": "Recovery email verified."}


@router.post("/password/reset")
def reset(payload: Reset, request: Request, response: Response):
    from .owner_recovery import PURPOSE

    available()
    throttle(request, "redeem-peer", maximum=30)
    if payload.password != payload.confirmation:
        raise HTTPException(400, "Passwords must match.")
    with store.connection() as (conn, p):
        purpose = conn.execute(f"SELECT purpose FROM email_challenges WHERE digest={p}",
                               (auth.session_hash(payload.token),)).fetchone()
        purpose = PURPOSE if purpose == (PURPOSE,) else "reset-password"
        name, email = redeem(conn, p, payload.token, purpose)
        enrolled = conn.execute(f"SELECT lower(email) FROM recovery_emails WHERE username={p}", (name,)).fetchone()
        if purpose == PURPOSE and enrolled is None:
            try:
                result = conn.execute(f"INSERT INTO recovery_emails VALUES ({p},{p},{p}) ON CONFLICT DO NOTHING",
                                      (name, email, int(time())))
            except (store.sqlite3.IntegrityError, PostgresIntegrityError):
                raise HTTPException(400, "This link is invalid or expired.") from None
            if result.rowcount != 1:
                raise HTTPException(400, "This link is invalid or expired.")
        elif purpose == PURPOSE or enrolled != (email,):
            raise HTTPException(400, "This link is invalid or expired.")
        salt = token_hex(16)
        conn.execute(f"UPDATE accounts SET salt={p},password_hash={p} WHERE username={p}",
                     (salt, auth.password_hash(payload.password, salt), name))
        conn.execute(f"DELETE FROM email_challenges WHERE username={p}", (name,))
        conn.execute(f"DELETE FROM login_sessions WHERE username={p}", (name,))
    response.headers["Cache-Control"] = "no-store"
    return {"message": "Password reset. Sign in with your new password."}
