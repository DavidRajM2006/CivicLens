from typing import Annotated, Any

from fastapi import APIRouter, Body, HTTPException, Query
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.api.deps import Admin, Analyst, CurrentUser, Db
from app.api.serializers import audit_out
from app.core.security import hash_password
from app.models import AppSetting, AuditLog, Category, Role, User
from app.schemas import (
    AuditOut,
    CategoryIn,
    CategoryOut,
    CategoryPatch,
    UserCreate,
    UserOut,
    UserPatch,
)
from app.services.audit import audit
from app.services.settings import SCHEMAS, load

router = APIRouter()


@router.get("/categories", response_model=list[CategoryOut], tags=["categories"])
def list_categories(user: CurrentUser, db: Db, include_inactive: bool = False):
    query = select(Category).order_by(Category.name)
    if not include_inactive:
        query = query.where(Category.is_active)
    return db.scalars(query).all()


@router.post("/categories", response_model=CategoryOut, status_code=201, tags=["categories"])
def create_category(body: CategoryIn, admin: Admin, db: Db):
    category = Category(**body.model_dump(), is_active=True)
    db.add(category)
    try:
        db.flush()
    except IntegrityError as exc:
        raise HTTPException(409, "A category with this slug already exists") from exc
    audit(db, admin, "category.create", "category", category.id, **body.model_dump())
    db.commit()
    return category


@router.patch("/categories/{category_id}", response_model=CategoryOut, tags=["categories"])
def update_category(category_id: int, body: CategoryPatch, admin: Admin, db: Db):
    """Deactivate rather than delete, so existing reports keep their category."""
    category = db.get(Category, category_id)
    if category is None:
        raise HTTPException(404, "Category not found")
    changes = body.model_dump(exclude_unset=True)
    for key, value in changes.items():
        if value is None and key != "compat_group":
            raise HTTPException(422, f"{key} cannot be empty")
        setattr(category, key, value)
    audit(db, admin, "category.update", "category", category.id, **changes)
    db.commit()
    return category


@router.get("/settings", tags=["settings"])
def get_all_settings(user: Analyst, db: Db):
    return {key: load(db, key).model_dump() for key in SCHEMAS}


@router.put("/settings/{key}", tags=["settings"])
def update_setting(key: str, admin: Admin, db: Db, body: Annotated[dict[str, Any], Body()]):
    """Replace one settings group. Run a rescan afterwards to re-score pending suggestions."""
    if key not in SCHEMAS:
        raise HTTPException(404, "Unknown settings group")
    if unknown := set(body) - set(SCHEMAS[key].model_fields):
        raise HTTPException(422, f"Unknown settings: {', '.join(sorted(unknown))}")
    try:
        value = SCHEMAS[key](**body).model_dump()
    except ValidationError as exc:
        problems = "; ".join(f"{'.'.join(map(str, e['loc'])) or key}: {e['msg']}" for e in exc.errors())
        raise HTTPException(422, problems) from exc
    before = load(db, key).model_dump()
    row = db.get(AppSetting, key)
    if row:
        row.value, row.updated_by = value, admin.id
    else:
        db.add(AppSetting(key=key, value=value, updated_by=admin.id))
    audit(db, admin, "settings.update", "settings", key,
          changed={k: [before[k], v] for k, v in value.items() if before[k] != v})
    db.commit()
    return value


@router.get("/admin/users", response_model=list[UserOut], tags=["admin"])
def list_users(admin: Admin, db: Db):
    return db.scalars(select(User).order_by(User.id)).all()


@router.post("/admin/users", response_model=UserOut, status_code=201, tags=["admin"])
def create_user(body: UserCreate, admin: Admin, db: Db):
    user = User(email=body.email.lower(), display_name=body.display_name, role=body.role,
                password_hash=hash_password(body.password))
    db.add(user)
    try:
        db.flush()
    except IntegrityError as exc:
        raise HTTPException(409, "An account with this email already exists") from exc
    audit(db, admin, "user.create", "user", user.id, role=user.role.value)
    db.commit()
    return user


@router.patch("/admin/users/{user_id}", response_model=UserOut, tags=["admin"])
def update_user(user_id: int, body: UserPatch, admin: Admin, db: Db):
    # Lock all admins so two simultaneous changes cannot remove the last one.
    db.scalars(select(User).where(User.role == Role.admin).order_by(User.id).with_for_update()).all()
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(404, "User not found")
    before = {"role": user.role.value, "is_active": user.is_active}
    if body.role is not None:
        user.role = body.role
    if body.is_active is not None:
        user.is_active = body.is_active
    db.flush()
    if not db.scalar(select(func.count()).select_from(User).where(User.role == Role.admin, User.is_active)):
        raise HTTPException(409, "At least one active admin is required")
    audit(db, admin, "user.update", "user", user.id, before=before,
          after={"role": user.role.value, "is_active": user.is_active})
    db.commit()
    return user


@router.get("/admin/audit", response_model=list[AuditOut], tags=["admin"])
def list_audit(admin: Admin, db: Db, action: Annotated[str | None, Query(max_length=60)] = None,
               entity_type: Annotated[str | None, Query(max_length=40)] = None,
               limit: Annotated[int, Query(ge=1, le=200)] = 50,
               offset: Annotated[int, Query(ge=0)] = 0):
    where = []
    if action:
        where.append(AuditLog.action.startswith(action, autoescape=True))
    if entity_type:
        where.append(AuditLog.entity_type == entity_type)
    return audit_out(db, admin, *where, limit=limit, offset=offset)
