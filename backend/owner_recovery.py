"""Issue a mailbox challenge from a trusted database-owner terminal."""
from getpass import getpass

from . import email_verification as mail, recovery, store

PURPOSE = "owner-assisted-reset"


def issue(username, address):
    email = recovery.EmailInput(email=address).email
    if not mail.configured():
        raise ValueError("Email provider is unavailable.")
    with store.connection() as (db, p):
        if p == "?":
            db.execute("BEGIN IMMEDIATE")
        result = db.execute(f"UPDATE accounts SET role=role WHERE username={p}", (username,))
        if result.rowcount != 1:
            raise ValueError("Account is not eligible.")
        role, credential = db.execute(f"SELECT role,password_hash FROM accounts WHERE username={p}",
                                      (username,)).fetchone()
        if role not in recovery.ACTIVE or db.execute(
            f"SELECT 1 FROM recovery_emails WHERE username={p}", (username,)
        ).fetchone():
            raise ValueError("Account is not eligible.")
        token = mail.issue(db, p, PURPOSE, username, email, credential)
    return mail.send_link(email, "Recover your PulseRoute account", "reset-password", token)


def main():
    if not store.DATABASE_URL:
        raise SystemExit("Set DATABASE_URL explicitly in the trusted terminal.")
    username = input("Exact existing username: ").strip()
    address = getpass("Account owner's confirmed email: ")
    if input("Type RECOVER to issue a verification link: ") != "RECOVER":
        raise SystemExit("Cancelled.")
    try:
        accepted = issue(username, address)
    except (ValueError, store.PostgresError):
        raise SystemExit("Recovery request could not be issued. Verify the target, account and email configuration.") from None
    print("Provider accepted the verification message." if accepted else "Provider did not accept the message.")


if __name__ == "__main__":
    main()
