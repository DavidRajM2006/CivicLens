from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.models import AnalystAction, ClusterMembership, DuplicateSuggestion, Report, ReportLink, Role
from app.services import matching

HERE = {"latitude": 12.97, "longitude": 77.59}
TEXT = "Large pothole near the bus stop on Station Road"


@pytest.fixture
def analyst(make_user, login):
    return login(make_user(Role.analyst))


def suggest(db, *reports):
    for report in reports:
        matching.suggest_for(db, report)
    db.commit()


def pending(client):
    return client.get("/api/suggestions").json()["items"]


def test_submission_creates_explained_suggestion_and_changes_nothing_else(db, category, make_user, login, analyst):
    payload = {"category_id": category("pothole").id, "area": "Test Nagar", **HERE}
    login(make_user()).post("/api/reports", json={**payload, "description": TEXT})
    login(make_user()).post("/api/reports", json={**payload, "description": "Pothole near bus stop, Station Road"})
    [suggestion] = pending(analyst)
    assert suggestion["hint"] == "same_incident"
    assert {c["name"] for c in suggestion["components"]} == {"text", "distance", "time", "category"}
    assert set(db.scalars(select(Report.status))) == {"new"}
    assert db.scalar(select(func.count()).select_from(ClusterMembership)) == 0


def test_matching_failure_does_not_lose_the_report(db, category, make_user, login, monkeypatch):
    monkeypatch.setattr(matching, "suggest_for", lambda *a, **k: 1 / 0)
    response = login(make_user()).post("/api/reports", json={
        "category_id": category("pothole").id, "area": "Test Nagar", "description": TEXT})
    assert response.status_code == 201
    assert db.scalar(select(func.count()).select_from(Report)) == 1


def test_demo_and_real_reports_are_never_matched_or_grouped(db, make_report, analyst):
    real, demo = make_report(TEXT, **HERE), make_report(TEXT, is_demo=True, **HERE)
    suggest(db, real, demo)
    assert pending(analyst) == []
    assert analyst.post("/api/clusters", json={"report_ids": [real.id, demo.id]}).status_code == 409


def test_same_incident_builds_then_extends_one_cluster(db, make_report, analyst):
    a, b, c = (make_report(TEXT, **HERE) for _ in range(3))
    suggest(db, a, b)
    [s] = [s for s in pending(analyst) if {s["report_a"]["id"], s["report_b"]["id"]} == {a.id, b.id}]
    first = analyst.post(f"/api/suggestions/{s['id']}/decision", json={"decision": "same_incident"}).json()
    s2 = next(s for s in pending(analyst) if c.id in (s["report_a"]["id"], s["report_b"]["id"]))
    second = analyst.post(f"/api/suggestions/{s2['id']}/decision", json={"decision": "same_incident"}).json()
    assert first["cluster_id"] == second["cluster_id"]
    detail = analyst.get(f"/api/clusters/{first['cluster_id']}").json()
    assert {r["id"] for r in detail["reports"]} == {a.id, b.id, c.id}
    assert detail["priority"]["components"][2]["reason"].startswith("3 independent reporters")
    assert "cluster.create" in [e["action"] for e in detail["audit"]]
    assert analyst.post(f"/api/suggestions/{s['id']}/decision", json={"decision": "rejected"}).status_code == 409
    assert db.scalar(select(func.count()).select_from(AnalystAction)) > 0


def test_related_links_without_clustering_and_can_be_reopened(db, make_report, analyst):
    a, b = make_report(TEXT, **HERE), make_report(TEXT, **HERE)
    suggest(db, a)
    [s] = pending(analyst)
    decided = analyst.post(f"/api/suggestions/{s['id']}/decision", json={"decision": "related"}).json()
    assert decided["cluster_id"] is None
    assert [r["id"] for r in analyst.get(f"/api/reports/{a.id}").json()["related"]] == [b.id]
    assert analyst.post(f"/api/suggestions/{s['id']}/reopen").status_code == 200
    assert db.scalar(select(func.count()).select_from(ReportLink)) == 0
    assert len(pending(analyst)) == 1


def test_rejected_pair_survives_rescan(db, make_report, analyst):
    a, _ = make_report(TEXT, **HERE), make_report(TEXT, **HERE)
    suggest(db, a)
    [s] = pending(analyst)
    analyst.post(f"/api/suggestions/{s['id']}/decision", json={"decision": "rejected"})
    assert analyst.post("/api/suggestions/rescan").json() == {"reports_scanned": 2, "pending_suggestions": 0}
    assert db.scalar(select(DuplicateSuggestion.status)) == "rejected"


def test_two_clusters_need_an_explicit_merge(db, make_report, analyst):
    a, b, c, d = (make_report(TEXT, **HERE) for _ in range(4))
    one = analyst.post("/api/clusters", json={"report_ids": [a.id, b.id]}).json()["id"]
    two = analyst.post("/api/clusters", json={"report_ids": [c.id, d.id]}).json()["id"]
    suggest(db, a)
    s = pending(analyst)[0]
    conflict = analyst.post(f"/api/suggestions/{s['id']}/decision", json={"decision": "same_incident"})
    assert conflict.status_code == 409 and "Merge" in conflict.json()["detail"]
    merged = analyst.post(f"/api/clusters/{one}/merge", json={"source_cluster_id": two}).json()
    assert merged["report_count"] == 4
    assert analyst.get(f"/api/clusters/{two}").json()["merged_into_id"] == one
    assert analyst.patch(f"/api/clusters/{two}", json={"status": "resolved", "note": "x"}).status_code == 409
    assert [c["id"] for c in analyst.get("/api/clusters").json()] == [one]


def test_membership_is_exclusive_and_removal_keeps_the_report(db, make_report, analyst):
    a, b = make_report(TEXT), make_report(TEXT)
    one = analyst.post("/api/clusters", json={"report_ids": [a.id]}).json()["id"]
    assert analyst.post("/api/clusters", json={"report_ids": [a.id, b.id]}).status_code == 409
    analyst.post(f"/api/clusters/{one}/members", json={"report_id": b.id})
    after = analyst.delete(f"/api/clusters/{one}/members/{a.id}").json()
    assert [r["id"] for r in after["reports"]] == [b.id]
    assert analyst.get(f"/api/reports/{a.id}").json()["cluster_id"] is None
    # The old membership stays as history, and the report can join a cluster again.
    assert db.scalar(select(func.count()).select_from(ClusterMembership)) == 2
    assert analyst.post(f"/api/clusters/{one}/members", json={"report_id": a.id}).json()["report_count"] == 2


def test_resolve_and_reopen_leave_reports_alone_unless_asked(db, make_report, analyst):
    report = make_report(TEXT)
    url = f"/api/clusters/{analyst.post('/api/clusters', json={'report_ids': [report.id]}).json()['id']}"

    def report_status():
        return analyst.get(f"/api/reports/{report.id}").json()["status"]

    assert analyst.patch(url, json={"status": "resolved"}).status_code == 422
    assert analyst.patch(url, json={"status": "resolved", "note": "Filled"}).json()["resolved_at"]
    assert report_status() == "new"
    other = make_report(TEXT)
    assert analyst.post(f"{url}/members", json={"report_id": other.id}).status_code == 409
    reopened = analyst.patch(url, json={"status": "open", "note": "Failed again"}).json()
    assert reopened["resolved_at"] is None
    analyst.patch(url, json={"status": "resolved", "note": "Done", "apply_to_reports": True})
    assert report_status() == "resolved"
    history = analyst.get(url).json()["history"]
    assert [h["to_status"] for h in history] == ["open", "resolved", "open", "resolved"]


def test_triage_order_override_and_recurrence(db, make_user, make_report, analyst):
    old = datetime.now(UTC) - timedelta(days=60)
    earlier = make_report("Earlier pothole here", occurred_at=old, **HERE)
    same_person = make_user().id
    a, b = (make_report(TEXT, reporter_id=same_person, **HERE) for _ in range(2))
    light = make_report("Streetlight out on lane four", slug="streetlight", severity=1)
    cid = analyst.post("/api/clusters", json={"report_ids": [a.id, b.id]}).json()["id"]
    rows = {(r["kind"], r["id"]): r for r in analyst.get("/api/triage").json()["items"]}
    assert set(rows) == {("cluster", cid), ("report", earlier.id), ("report", light.id)}
    cluster = rows[("cluster", cid)]
    assert (cluster["report_count"], cluster["independent_reporters"], cluster["recurrence"]) == (2, 1, 1)
    assert rows[("report", light.id)]["recurrence"] == 0
    analyst.patch(f"/api/clusters/{cid}", json={"priority_override": "urgent", "note": "School route"})
    top = analyst.get("/api/triage").json()["items"][0]
    assert (top["id"], top["priority"]["effective_band"]) == (cid, "urgent")
    cleared = analyst.patch(f"/api/clusters/{cid}", json={"priority_override": None}).json()
    assert cleared["priority_override"] is None
    assert analyst.patch(f"/api/clusters/{cid}", json={"title": "Bus stop"}).json()["title"] == "Bus stop"


def test_analytics_counts_incidents_not_duplicate_reports(db, make_report, analyst):
    a, b = make_report(TEXT, **HERE), make_report(TEXT, **HERE)
    analyst.post("/api/clusters", json={"report_ids": [a.id, b.id]})
    data = analyst.get("/api/analytics").json()
    assert data["recurring"] == []  # one incident reported twice is not recurrence
    assert data["totals"]["duplicates_consolidated"] == 1
    make_report("Another pothole", occurred_at=datetime.now(UTC) - timedelta(days=50), is_demo=True, **HERE)
    make_report("New pothole after repair", occurred_at=datetime.now(UTC) - timedelta(days=30), **HERE)
    data = analyst.get("/api/analytics", params={"include_demo": False}).json()
    assert [(g["area"], g["incidents"], g["reports"]) for g in data["recurring"]] == [("Test Nagar", 2, 3)]
    assert (data["totals"]["demo_reports"], data["totals"]["unresolved_recurring"]) == (0, 2)
    assert data["totals"]["triaged_reports"] == 2
    assert sum(m["incidents"] for m in data["by_month"]) == 2


def test_undecided_duplicates_do_not_count_as_recurrence(db, make_report, analyst):
    a, b = make_report(TEXT, **HERE), make_report(TEXT, **HERE)
    suggest(db, a, b)

    def recurrence():
        return {r["recurrence"] for r in analyst.get("/api/triage").json()["items"]}

    assert recurrence() == {0}
    totals = analyst.get("/api/analytics").json()["totals"]
    assert (totals["undecided_incidents"], totals["unresolved_recurring"]) == (2, 0)
    [s] = pending(analyst)
    analyst.post(f"/api/suggestions/{s['id']}/decision", json={"decision": "related"})
    assert recurrence() == {1}
    assert analyst.get("/api/analytics").json()["totals"]["undecided_incidents"] == 0


def test_empty_analytics(db, analyst):
    data = analyst.get("/api/analytics").json()
    assert data["totals"]["reports"] == 0 and data["totals"]["median_hours_to_triage"] is None
