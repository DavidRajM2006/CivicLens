import threading
import time

from fastapi import APIRouter, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.deps import CurrentUser, Db
from app.core.config import get_settings
from app.core.security import COOKIE_NAME, create_token, hash_password, verify_password
from app.models import Role, User
from app.schemas import LoginIn, RegisterIn, UserOut
from app.services.audit import audit

router = APIRouter(prefix="/auth", tags=["auth"])

MAX_FAILURES, WINDOW_SECONDS = 10, 900
_failures: dict[tuple[str, str], list[float]] = {}  # per process; see README known limitations
_failures_lock = threading.Lock()


def _recent_failures(key) -> list[float]:
    cutoff = time.monotonic() - WINDOW_SECONDS
    recent = [t for t in _failures.get(key, []) if t > cutoff]
    if recent:
        _failures[key] = recent
    else:
        _failures.pop(key, None)
    return recent


def _start_session(response: Response, user: User) -> None:
    settings = get_settings()
    response.set_cookie(COOKIE_NAME, create_token(user.id), max_age=settings.session_hours * 3600,
                        httponly=True, samesite="lax", secure=settings.cookie_secure, path="/")


@router.post("/register", response_model=UserOut, status_code=201)
def register(body: RegisterIn, response: Response, db: Db):
    """Create a citizen account. Other roles are assigned by an admin."""
    user = User(email=body.email.lower(), display_name=body.display_name,
                password_hash=hash_password(body.password), role=Role.citizen)
    db.add(user)
    try:
        db.flush()
    except IntegrityError as exc:
        raise HTTPException(409, "An account with this email already exists") from exc
    audit(db, user, "user.register", "user", user.id)
    db.commit()
    _start_session(response, user)
    return user


@router.post("/login", response_model=UserOut)
def login(body: LoginIn, request: Request, response: Response, db: Db):
    email = body.email.lower()
    key = (email, request.client.host if request.client else "")
    with _failures_lock:
        if len(_recent_failures(key)) >= MAX_FAILURES:
            raise HTTPException(429, "Too many failed attempts. Try again in 15 minutes")
    user = db.scalar(select(User).where(User.email == email))
    valid = verify_password(body.password, user.password_hash if user else None)
    if not valid or not user.is_active:
        with _failures_lock:
            _failures.setdefault(key, []).append(time.monotonic())
        raise HTTPException(401, "Email or password is incorrect")
    with _failures_lock:
        _failures.pop(key, None)
    audit(db, user, "user.login", "user", user.id)
    db.commit()
    _start_session(response, user)
    return user


@router.post("/logout", status_code=204)
def logout(response: Response):
    response.delete_cookie(COOKIE_NAME, path="/")


@router.get("/me", response_model=UserOut)
def me(user: CurrentUser):
    return user
