"""Run locally with python -m backend.setup_admin."""
from getpass import GetPassWarning, getpass
import warnings

from . import admin, auth, store


def main():
    try:
        username = input("Super Admin username: ")
        with warnings.catch_warnings():
            warnings.simplefilter("error", GetPassWarning)
            password = getpass("Super Admin password: ")
            if password != getpass("Confirm password: "):
                raise ValueError("Passwords differ.")
        store.initialize()
        auth.initialize()
        admin.initialize()
        admin.bootstrap(username, password)
    except (ValueError, GetPassWarning, EOFError) as error:
        raise SystemExit(str(error) or "Run setup in an interactive terminal.") from None
    print("Super Admin setup completed.")


if __name__ == "__main__":
    main()
