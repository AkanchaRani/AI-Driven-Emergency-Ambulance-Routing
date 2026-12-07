"""Purpose-bound mailbox challenges and backend-only mail delivery."""
import logging
import os
from email.utils import parseaddr
from secrets import token_urlsafe
from time import time
from urllib.parse import urlsplit

import httpx

from . import auth, store

log = logging.getLogger(__name__)


def initialize():
    with store.connection() as (conn, _):
        conn.execute("""CREATE TABLE IF NOT EXISTS public_signup_challenges (
            digest TEXT PRIMARY KEY, username TEXT NOT NULL, email TEXT NOT NULL,
            expires BIGINT NOT NULL)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS recovery_emails (
            username TEXT PRIMARY KEY REFERENCES accounts(username),
            email TEXT UNIQUE NOT NULL, verified_at BIGINT NOT NULL)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS email_challenges (
            digest TEXT PRIMARY KEY, purpose TEXT NOT NULL,
            username TEXT NOT NULL REFERENCES accounts(username),
            email TEXT NOT NULL, credential TEXT NOT NULL, expires BIGINT NOT NULL,
            UNIQUE (username, purpose))""")
        conn.execute("""CREATE TABLE IF NOT EXISTS email_delivery_totals (
            day BIGINT NOT NULL, provider TEXT NOT NULL, outcome TEXT NOT NULL, total INTEGER NOT NULL,
            PRIMARY KEY (day, provider, outcome))""")
        conn.execute("""CREATE TABLE IF NOT EXISTS recovery_limits (
            bucket TEXT NOT NULL, slot BIGINT NOT NULL, hits INTEGER NOT NULL,
            PRIMARY KEY (bucket, slot))""")


def provider():
    return os.getenv("EMAIL_PROVIDER", "resend").strip().lower()


def configured():
    origin = os.getenv("PULSEROUTE_PUBLIC_ORIGIN", "")
    try:
        url = urlsplit(origin)
        valid = bool(url.hostname and origin == f"{url.scheme}://{url.netloc}"
                     and not url.username and not url.password
                     and (url.scheme == "https" or (url.scheme == "http"
                          and url.hostname in {"localhost", "127.0.0.1"})))
    except ValueError:
        return False
    if provider() == "brevo":
        return bool(valid and os.getenv("BREVO_API_KEY", "").strip()
                    and os.getenv("BREVO_SENDER_EMAIL", "").strip())
    return bool(valid and provider() == "resend" and os.getenv("RESEND_API_KEY", "").strip()
                and os.getenv("RECOVERY_FROM_EMAIL", "").strip())


def test_sender():
    address = parseaddr(os.getenv("RECOVERY_FROM_EMAIL", ""))[1]
    return provider() == "resend" and address.rpartition("@")[2].lower() == "resend.dev"


def allow(scope, key, maximum):
    slot = int(time()) // 900
    bucket = auth.session_hash(scope + ":" + key)
    with store.connection() as (conn, p):
        conn.execute(f"DELETE FROM recovery_limits WHERE slot < {p}", (slot - 1,))
        result = conn.execute(
            f"INSERT INTO recovery_limits VALUES ({p},{p},1) "
            f"ON CONFLICT(bucket,slot) DO UPDATE SET hits=recovery_limits.hits+1 "
            f"WHERE recovery_limits.hits < {p}", (bucket, slot, maximum))
        return result.rowcount == 1


def issue(conn, p, purpose, username, email, credential):
    now = int(time())
    token = token_urlsafe(32)
    conn.execute(f"DELETE FROM email_challenges WHERE expires <= {p}", (now,))
    conn.execute(
        f"INSERT INTO email_challenges VALUES ({p},{p},{p},{p},{p},{p}) "
        "ON CONFLICT(username,purpose) DO UPDATE SET digest=excluded.digest, "
        "email=excluded.email, credential=excluded.credential, expires=excluded.expires",
        (auth.session_hash(token), purpose, username, email, auth.session_hash(credential), now + 900))
    return token


def record_delivery(outcome):
    day = int(time()) // 86400
    try:
        with store.connection() as (db, p):
            db.execute(f"DELETE FROM email_delivery_totals WHERE day < {p}", (day - 7,))
            db.execute(f"""INSERT INTO email_delivery_totals VALUES ({p},{p},{p},1)
                ON CONFLICT(day, provider, outcome) DO UPDATE SET total=email_delivery_totals.total+1""",
                (day, provider(), outcome))
    except (store.sqlite3.Error, store.PostgresError):
        log.warning("Email diagnostic counter could not be updated.")


def send(email, subject, message):
    try:
        transport = provider()
        if transport == "brevo":
            url = "https://api.brevo.com/v3/smtp/email"
            headers = {"api-key": os.environ["BREVO_API_KEY"]}
            payload = {"sender": {"name": "PulseRoute", "email": os.environ["BREVO_SENDER_EMAIL"]},
                       "to": [{"email": email}], "subject": subject, "textContent": message}
        elif transport == "resend":
            url = "https://api.resend.com/emails"
            headers = {"Authorization": "Bearer " + os.environ["RESEND_API_KEY"]}
            payload = {"from": os.environ["RECOVERY_FROM_EMAIL"], "to": [email],
                       "subject": subject, "text": message}
        else:
            return False
        response = httpx.post(url, headers=headers, json=payload, timeout=httpx.Timeout(8, connect=3))
        response.raise_for_status()
        record_delivery("provider_accepted")
        return True
    except httpx.HTTPStatusError as error:
        record_delivery(f"provider_http_{error.response.status_code}")
        log.warning("Recovery email refused by provider (HTTP %d, provider=%s, test sender=%s).",
                    error.response.status_code, transport, test_sender())
    except httpx.TimeoutException:
        record_delivery("provider_timeout")
        log.warning("Recovery email provider timed out.")
    except httpx.HTTPError:
        record_delivery("provider_connection_failure")
        log.warning("Recovery email provider connection failed.")
    except KeyError:
        log.warning("Recovery email configuration is incomplete.")
    return False


def send_link(email, subject, purpose, token):
    origin = os.environ["PULSEROUTE_PUBLIC_ORIGIN"]
    # The fragment stays out of HTTP request URLs and proxy logs.
    return send(email, subject, f"Open {origin}/?view={purpose}#{token}\n"
                "This link expires in 15 minutes. Ignore this email if you did not request it.")
