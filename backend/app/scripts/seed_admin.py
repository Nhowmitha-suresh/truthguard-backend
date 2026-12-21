"""CLI utility to create an initial ADMIN or RBAC user from explicit CLI/env arguments."""

from __future__ import annotations

import argparse
from uuid import uuid4

from app.database.models.user import User
from app.database.session import SessionLocal
from app.repositories.users import get_user_by_email, get_user_by_username
from app.schemas.enums import UserRole
from app.security.passwords import hash_password


def main() -> None:
    parser = argparse.ArgumentParser(description="Create a TruthGuard user account.")
    parser.add_argument("--email", required=True)
    parser.add_argument("--username", required=True)
    parser.add_argument("--password", required=True)
    parser.add_argument(
        "--role",
        default="ADMIN",
        choices=[r.value for r in UserRole],
    )
    parser.add_argument("--full-name", default="")
    args = parser.parse_args()

    with SessionLocal() as db:
        if get_user_by_email(db, args.email) or get_user_by_username(db, args.username):
            print(f"User {args.username} / {args.email} already exists.")
            return
        user = User(
            user_id=str(uuid4()),
            email=args.email.strip().lower(),
            username=args.username.strip(),
            full_name=args.full_name.strip() or args.username.strip(),
            role=UserRole(args.role).value,
            password_hash=hash_password(args.password),
            is_active=True,
        )
        db.add(user)
        db.commit()
        print(f"Created user {user.username} with role {user.role} ({user.user_id}).")


if __name__ == "__main__":
    main()
