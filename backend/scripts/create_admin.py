"""Create a real admin account. Usage: python -m scripts.create_admin EMAIL "Display name" """
import argparse
import getpass

from pydantic import ValidationError
from sqlalchemy import select

from app.core.db import session_factory
from app.core.security import hash_password
from app.models import Role, User
from app.schemas import UserCreate
from app.services.audit import audit

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("email")
    parser.add_argument("display_name")
    args = parser.parse_args()
    password = getpass.getpass("Password (at least 10 characters): ")
    if password != getpass.getpass("Repeat password: "):
        raise SystemExit("The passwords do not match")
    try:
        body = UserCreate(email=args.email, display_name=args.display_name, password=password, role=Role.admin)
    except ValidationError as exc:
        raise SystemExit("; ".join(f"{e['loc'][0]}: {e['msg']}" for e in exc.errors())) from None
    with session_factory()() as db:
        if db.scalar(select(User.id).where(User.email == body.email.lower())):
            raise SystemExit("An account with this email already exists")
        user = User(email=body.email.lower(), display_name=body.display_name, role=Role.admin,
                    password_hash=hash_password(password))
        db.add(user)
        db.flush()
        audit(db, None, "user.create", "user", user.id, role="admin", via="create_admin")
        db.commit()
    print(f"Created admin {body.email.lower()}")
