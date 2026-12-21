import io
from datetime import UTC, datetime, timedelta

import pytest
from PIL import Image
from sqlalchemy import select

from app.core.config import get_settings
from app.models import ReportImage, Role


def body(category, **kw):
    return {"category_id": category("pothole").id, "description": "Deep pothole outside the school gate",
            "area": "Test Nagar", **kw}


def test_submit_and_read_back(db, category, make_user, login):
    client = login(make_user())
    created = client.post("/api/reports", json=body(category, latitude=12.97, longitude=77.59))
    assert created.status_code == 201
    detail = client.get(f"/api/reports/{created.json()['id']}").json()
    assert (detail["status"], detail["severity"], detail["reporter_label"]) == ("new", 3, "You")
    assert [h["to_status"] for h in detail["history"]] == ["new"]


@pytest.mark.parametrize("bad", [
    {"description": "short"}, {"category_id": 99999}, {"latitude": 12.9}, {"latitude": 91, "longitude": 0},
    {"area": " "}, {"occurred_at": (datetime.now(UTC) + timedelta(days=1)).isoformat()},
    {"occurred_at": "2026-01-01T10:00:00"},
])
def test_invalid_reports_are_rejected(db, category, make_user, login, bad):
    assert login(make_user()).post("/api/reports", json=body(category, **bad)).status_code == 422


def test_citizens_cannot_see_each_other(db, category, make_user, login):
    owner, other = login(make_user()), login(make_user())
    rid = owner.post("/api/reports", json=body(category)).json()["id"]
    assert other.get(f"/api/reports/{rid}").status_code == 404
    assert other.get("/api/reports").json()["total"] == 0
    assert owner.get("/api/reports").json()["total"] == 1


def test_analyst_view_hides_reporter_identity(db, category, make_user, login):
    citizen = make_user()
    rid = login(citizen).post("/api/reports", json=body(category)).json()["id"]
    client = login(make_user(Role.analyst))
    for path in (f"/api/reports/{rid}", "/api/reports", "/api/triage"):
        text = client.get(path).text
        assert citizen.email not in text and citizen.display_name not in text
    assert client.get(f"/api/reports/{rid}").json()["reporter_label"] == f"Reporter #{citizen.id}"


def test_filters_and_search(db, make_user, make_report, login):
    old = datetime.now(UTC) - timedelta(days=40)
    make_report("Pothole at 100% depth", latitude=12.9, longitude=77.5, severity=5)
    make_report("Garbage heap uncollected", slug="waste", area="Lake View", occurred_at=old)
    client = login(make_user(Role.analyst))

    def total(**params):
        response = client.get("/api/reports", params=params)
        assert response.status_code == 200, response.text
        return response.json()["total"]

    assert total() == 2
    assert total(q="garbage") == total(q="lake view") == total(area="LAKE VIEW") == 1
    assert total(q="100%") == 1 and total(q="%") == 1  # wildcards are literal
    assert total(min_severity=4) == total(has_coordinates=True) == total(has_coordinates=False) == 1
    assert total(date_from=(old + timedelta(days=1)).isoformat()) == 1
    assert total(status="resolved") == total(clustered=True) == 0
    page = client.get("/api/reports", params={"page": 2, "page_size": 1}).json()
    assert page["total"] == 2 and len(page["items"]) == 1


def test_analyst_updates_status_but_not_original_text(db, make_user, make_report, login):
    report = make_report()
    client = login(make_user(Role.analyst))
    updated = client.patch(f"/api/reports/{report.id}", json={
        "status": "under_review", "severity": 5, "note": "Site visit planned", "description": "tampered"}).json()
    assert (updated["status"], updated["severity"]) == ("under_review", 5)
    assert updated["description"] == report.description
    assert updated["history"][-1]["note"] == "Site visit planned"


def picture(fmt="JPEG", **kw):
    buffer = io.BytesIO()
    Image.new("RGB", (40, 30), "red").save(buffer, fmt, **kw)
    return buffer.getvalue()


def test_image_upload_strips_metadata_and_checks_access(db, category, make_user, login):
    owner = login(make_user())
    rid = owner.post("/api/reports", json=body(category)).json()["id"]
    exif = Image.Exif()
    exif[0x010E] = "secret-home-address"
    data = picture(exif=exif)
    assert b"secret-home-address" in data
    response = owner.post(f"/api/reports/{rid}/images", files={"file": ("../../evil.php", data, "text/html")})
    assert response.status_code == 201
    url = f"/api/reports/{rid}/images/{response.json()['image_ids'][0]}"
    served = owner.get(url)
    assert served.headers["content-type"] == "image/jpeg"
    assert b"secret-home-address" not in served.content
    stored = db.scalar(select(ReportImage.stored_name))
    assert "evil" not in stored and (get_settings().upload_dir / stored).is_file()
    assert login(make_user()).get(url).status_code == 404
    analyst = login(make_user(Role.analyst))
    assert analyst.get(url).status_code == 200
    assert analyst.post(f"/api/reports/{rid}/images", files={"file": ("a.jpg", data)}).status_code == 403


def test_bad_images_are_rejected(db, category, make_user, login):
    client = login(make_user())
    rid = client.post("/api/reports", json=body(category)).json()["id"]

    def upload(data):
        return client.post(f"/api/reports/{rid}/images", files={"file": ("a.jpg", data, "image/jpeg")}).status_code

    assert upload(b"<script>alert(1)</script>") == 422
    assert upload(picture("GIF")) == 422
    assert upload(picture()[:200]) == 422
    assert upload(b"\xff" * (get_settings().max_image_bytes + 1)) == 413
    assert [upload(picture("PNG")), upload(picture("WEBP")), upload(picture()), upload(picture())] == [201] * 3 + [409]
