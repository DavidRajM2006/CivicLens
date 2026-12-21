from typing import Annotated

from fastapi import Cookie, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import COOKIE_NAME, read_token
from app.models import Role, User

Db = Annotated[Session, Depends(get_db)]


def current_user(db: Db, token: Annotated[str | None, Cookie(alias=COOKIE_NAME)] = None) -> User:
    user_id = read_token(token) if token else None
    # Role and active flag are read on every request, so admin changes apply immediately.
    user = db.get(User, user_id) if user_id else None
    if user is None or not user.is_active:
        raise HTTPException(401, "Please sign in")
    return user


CurrentUser = Annotated[User, Depends(current_user)]


def analyst_user(user: CurrentUser) -> User:
    if user.role not in (Role.analyst, Role.admin):
        raise HTTPException(403, "Analyst access is required")
    return user


def admin_user(user: CurrentUser) -> User:
    if user.role != Role.admin:
        raise HTTPException(403, "Admin access is required")
    return user


Analyst = Annotated[User, Depends(analyst_user)]
Admin = Annotated[User, Depends(admin_user)]
