"""Small admin CLI. See ``python -m ticketing.cli --help``."""

import argparse
import getpass
import sys

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from ticketing.config import get_settings
from ticketing.db import make_engine
from ticketing.models import Role, User
from ticketing.schemas import MIN_PASSWORD_LENGTH
from ticketing.security import hash_password


def create_admin(email: str, display_name: str) -> int:
    """Create the first admin account (or another one)."""
    settings = get_settings()
    password = getpass.getpass("Password: ")
    if len(password) < MIN_PASSWORD_LENGTH:
        print(f"Password must be at least {MIN_PASSWORD_LENGTH} characters", file=sys.stderr)
        return 1
    if password != getpass.getpass("Repeat password: "):
        print("Passwords do not match", file=sys.stderr)
        return 1

    factory = sessionmaker(bind=make_engine(settings.database_url))
    with factory() as db:
        email = email.strip().lower()
        if db.scalar(select(User).where(User.email == email)) is not None:
            print(f"{email} already exists", file=sys.stderr)
            return 1
        db.add(
            User(
                email=email,
                display_name=display_name,
                role=Role.ADMIN,
                password_hash=hash_password(password, iterations=settings.password_hash_iterations),
            )
        )
        db.commit()
    print(f"Created admin {email}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m ticketing.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    admin = sub.add_parser("create-admin", help="create a support admin account")
    admin.add_argument("--email", required=True)
    admin.add_argument("--name", required=True)

    args = parser.parse_args(argv)
    if args.command == "create-admin":
        return create_admin(args.email, args.name)
    return 2


if __name__ == "__main__":
    sys.exit(main())
