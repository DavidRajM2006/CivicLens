"""Tests run on real PostgreSQL. Each pytest-xdist worker gets its own throwaway database."""
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path

os.environ["EMBEDDING_PROVIDER"] = "tfidf"
os.environ["LOG_LEVEL"] = "WARNING"
os.environ["UPLOAD_DIR"] = tempfile.mkdtemp(prefix="civiclens-test-")
os.environ["POSTGRES_DB"] = "civiclens_test_" + os.environ.get("PYTEST_XDIST_WORKER", "main")

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text

from alembic import command
from app.api import auth
from app.core.config import get_settings
from app.core.db import session_factory
from app.core.security import hash_password
from app.main import app
from app.models import Base, Category, Report, Role, User

PASSWORD = "correct-horse-battery"
PASSWORD_HASH = hash_password(PASSWORD)


def _admin_sql(*statements: str) -> None:
    url = get_settings().database_url.set(database="postgres")
    engine = create_engine(url, isolation_level="AUTOCOMMIT")
    with engine.connect() as connection:
        for statement in statements:
            connection.execute(text(statement))
    engine.dispose()


@pytest.fixture(scope="session")
def alembic_config():
    return Config(Path(__file__).parents[1] / "alembic.ini")


@pytest.fixture(scope="session")
def database(alembic_config):
    name = get_settings().postgres_db
    assert name.startswith("civiclens_test_")
    _admin_sql(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)", f"CREATE DATABASE {name}")
    command.upgrade(alembic_config, "head")
    yield
    session_factory().kw["bind"].dispose()
    _admin_sql(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")


@pytest.fixture
def db(database):
    auth._failures.clear()
    with session_factory()() as session:
        yield session
        session.rollback()
        # Categories come from the migration, so they are restored rather than emptied.
        tables = ", ".join(t.name for t in Base.metadata.sorted_tables if t.name != "categories")
        session.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
        session.execute(text("DELETE FROM categories WHERE slug LIKE 'test-%'"))
        session.execute(text("UPDATE categories SET is_active = true"))
        session.commit()


@pytest.fixture
def category(db):
    return lambda slug: db.scalar(select(Category).where(Category.slug == slug))


@pytest.fixture
def make_user(db):
    def make(role=Role.citizen, **kw):
        count = db.query(User).count()
        user = User(email=f"user{count}@example.com", display_name=f"Name {count}",
                    password_hash=PASSWORD_HASH, role=role, **kw)
        db.add(user)
        db.commit()
        return user
    return make


@pytest.fixture
def login(db):
    """Return a client signed in as the given user."""
    def make(user):
        client = TestClient(app)
        response = client.post("/api/auth/login", json={"email": user.email, "password": PASSWORD})
        assert response.status_code == 200, response.text
        return client
    return make


@pytest.fixture
def make_report(db, category, make_user):
    """Insert a report directly, bypassing matching."""
    def make(description="Large pothole near the bus stop", slug="pothole", **kw):
        cat = category(slug)
        if "reporter_id" not in kw:
            kw["reporter_id"] = make_user().id
        values = {"occurred_at": datetime.now(UTC), "area": "Test Nagar",
                  "severity": cat.default_severity, **kw}
        report = Report(description=description, category_id=cat.id, **values)
        db.add(report)
        db.commit()
        return report
    return make
