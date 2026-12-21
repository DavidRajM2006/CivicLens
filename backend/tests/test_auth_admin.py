import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.main import app
from app.models import AuditLog, Role, User
from tests.conftest import PASSWORD


def test_register_creates_only_citizens_and_hashes_password(db):
    client = TestClient(app)
    body = {"email": "New@Example.com", "display_name": "New", "password": PASSWORD, "role": "admin"}
    response = client.post("/api/auth/register", json=body)
    assert response.status_code == 201
    assert response.json()["role"] == "citizen"
    assert "password" not in response.text
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie
    assert db.scalar(select(User.password_hash)).startswith("$argon2id$")
    assert client.get("/api/auth/me").json()["email"] == "new@example.com"
    assert client.post("/api/auth/register", json=body).status_code == 409


def test_bad_login_logout_and_throttling(db, make_user, login):
    user = make_user()
    client = login(user)
    client.post("/api/auth/logout")
    assert client.get("/api/auth/me").status_code == 401
    body = {"email": user.email, "password": "wrong-password"}
    codes = [client.post("/api/auth/login", json=body).status_code for _ in range(11)]
    assert codes == [401] * 10 + [429]


def test_forged_session_is_rejected(db, make_user):
    make_user()
    client = TestClient(app, cookies={"civiclens_session": "eyJhbGciOiJub25lIn0.eyJzdWIiOiIxIn0."})
    assert client.get("/api/auth/me").status_code == 401


def test_cross_site_writes_are_refused(db, make_user, login):
    client = login(make_user())
    refused = client.post("/api/auth/logout", headers={"Origin": "https://evil.example"})
    assert refused.status_code == 403
    allowed = client.post("/api/auth/logout", headers={"Origin": "http://localhost:5173"})
    assert allowed.status_code == 204


ANALYST_ONLY = [
    ("GET", "/api/suggestions"), ("POST", "/api/suggestions/rescan"), ("POST", "/api/suggestions/1/decision"),
    ("POST", "/api/suggestions/1/reopen"), ("GET", "/api/clusters"), ("POST", "/api/clusters"),
    ("GET", "/api/clusters/1"), ("PATCH", "/api/clusters/1"), ("POST", "/api/clusters/1/members"),
    ("DELETE", "/api/clusters/1/members/1"), ("POST", "/api/clusters/1/merge"), ("GET", "/api/triage"),
    ("GET", "/api/analytics"), ("GET", "/api/settings"), ("PATCH", "/api/reports/1"),
]
ADMIN_ONLY = [
    ("GET", "/api/admin/users"), ("POST", "/api/admin/users"), ("PATCH", "/api/admin/users/1"),
    ("GET", "/api/admin/audit"), ("POST", "/api/categories"), ("PATCH", "/api/categories/1"),
    ("PUT", "/api/settings/matching"),
]


@pytest.mark.parametrize(("role", "routes"), [
    (None, ANALYST_ONLY + ADMIN_ONLY + [("GET", "/api/reports"), ("GET", "/api/categories")]),
    (Role.citizen, ANALYST_ONLY + ADMIN_ONLY),
    (Role.analyst, ADMIN_ONLY),
])
def test_permissions(db, make_user, login, role, routes):
    client = login(make_user(role)) if role else TestClient(app)
    expected = 403 if role else 401
    for method, path in routes:
        kw = {} if method in ("GET", "DELETE") else {"json": {}}
        assert client.request(method, path, **kw).status_code == expected, (method, path)


def test_admin_changes_apply_to_existing_sessions(db, make_user, login):
    admin, other = make_user(Role.admin), make_user()
    admin_client, other_client = login(admin), login(other)
    assert other_client.get("/api/triage").status_code == 403
    admin_client.patch(f"/api/admin/users/{other.id}", json={"role": "analyst"})
    assert other_client.get("/api/triage").status_code == 200
    admin_client.patch(f"/api/admin/users/{other.id}", json={"is_active": False})
    assert other_client.get("/api/triage").status_code == 401
    assert db.scalar(select(AuditLog).where(AuditLog.action == "user.update")) is not None


def test_last_admin_cannot_be_removed(db, make_user, login):
    admin = make_user(Role.admin)
    client = login(admin)
    for change in ({"role": "citizen"}, {"is_active": False}):
        assert client.patch(f"/api/admin/users/{admin.id}", json=change).status_code == 409
    assert client.get("/api/admin/users").status_code == 200


def test_categories_and_settings(db, make_user, login):
    client = login(make_user(Role.admin))
    body = {"slug": "test-noise", "name": "Noise", "asset_type": "Other", "default_severity": 2}
    created = client.post("/api/categories", json=body)
    assert created.status_code == 201
    assert client.post("/api/categories", json=body).status_code == 409
    client.patch(f"/api/categories/{created.json()['id']}", json={"is_active": False})
    assert "test-noise" not in [c["slug"] for c in client.get("/api/categories").json()]

    settings = client.get("/api/settings").json()["matching"]
    assert client.put("/api/settings/matching", json={**settings, "max_distance_m": 100}).status_code == 200
    assert client.get("/api/settings").json()["matching"]["max_distance_m"] == 100
    assert client.put("/api/settings/matching", json={**settings, "max_distance_m": -1}).status_code == 422
    assert client.put("/api/settings/matching", json={"typo": 1}).status_code == 422
    log = client.get("/api/admin/audit", params={"action": "settings"}).json()
    assert log[0]["details"]["changed"] == {"max_distance_m": [300.0, 100.0]}
