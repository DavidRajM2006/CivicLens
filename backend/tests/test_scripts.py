import csv
from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select

from app.core.config import ROOT, get_settings
from app.models import (
    ClusterStatus,
    DuplicateSuggestion,
    ImportBatch,
    IncidentCluster,
    Report,
    SuggestionStatus,
    User,
)
from scripts import evaluate_matching, evaluate_triage, pilot, reset_demo, seed_demo
from scripts.import_csv import Mapping, import_file

DATA = ROOT / "data"


def count(db, model, *where):
    return db.scalar(select(func.count()).select_from(model).where(*where))


def mapping(name="sample", **changes):
    m = Mapping.model_validate_json((DATA / "mappings" / f"{name}.json").read_text(encoding="utf-8"))
    return m.model_copy(update=changes)


def test_seed_and_reset_touch_only_demo_rows(db, make_report, monkeypatch):
    monkeypatch.setattr(get_settings(), "demo_password", "demo-password-1")
    real = make_report("A real report that must survive")
    seed_demo.seed(db)
    seeded = count(db, Report, Report.is_demo)
    assert seeded == len(evaluate_matching.read(DATA / "labelled_clusters.csv"))
    assert count(db, IncidentCluster, IncidentCluster.status == ClusterStatus.resolved) > 0
    for status in (SuggestionStatus.pending, SuggestionStatus.same_incident, SuggestionStatus.related):
        assert count(db, DuplicateSuggestion, DuplicateSuggestion.status == status) > 0
    assert db.scalar(select(func.max(Report.occurred_at))) <= datetime.now(UTC)
    with pytest.raises(SystemExit, match="already loaded"):
        seed_demo.seed(db)
    assert reset_demo.clear(db) == seeded
    assert db.scalars(select(Report.id)).all() == [real.id]
    assert count(db, IncidentCluster) == 0
    seed_demo.seed(db)
    assert count(db, Report, Report.is_demo) == seeded
    assert count(db, User, User.is_demo) == 2 + seed_demo.CITIZENS


def test_import_records_source_and_explains_skipped_rows(db):
    result = import_file(db, DATA / "sample_reports.csv", mapping(), match=True)
    assert result["imported"] == 6
    assert result["skipped"] == {"category not mapped: Noise": 1, "unreadable date": 1}
    assert result["suggestions"] >= 2
    batch = db.scalar(select(ImportBatch))
    assert batch.source and batch.licence and batch.created_at and batch.rows_skipped == 2
    first = db.scalar(select(Report).where(Report.external_id == "SYN-001"))
    assert first.is_demo and first.reporter_id is None
    assert first.occurred_at == datetime(2026, 10, 2, 3, 45, tzinfo=UTC)  # 09:15 in India
    again = import_file(db, DATA / "sample_reports.csv", mapping())
    assert again["imported"] == 0 and again["skipped"]["already imported, or repeated in the file"] == 6


def test_import_refuses_a_schema_it_was_not_mapped_for(db):
    with pytest.raises(SystemExit, match="no column named: .*sr_number"):
        import_file(db, DATA / "sample_reports.csv", mapping("chicago_311"))
    with pytest.raises(SystemExit, match="unknown category slugs: nope"):
        import_file(db, DATA / "sample_reports.csv", mapping(unmapped_category="nope"))
    assert mapping("nyc_311").columns.description == ["complaint_type", "descriptor"]


def test_metric_arithmetic():
    result = evaluate_matching.prf([True, True, True, False], [True, True, False, True])
    assert result["precision"] == result["recall"] == result["f1"] == pytest.approx(2 / 3)
    assert evaluate_matching.prf([True], [False])["f1"] == 0
    assert evaluate_matching.best_threshold([True, False], [0.8, 0.4]) == 0.8
    groups = evaluate_matching.connected(["a", "b", "c", "d"], [("a", "b"), ("b", "c")])
    assert groups["a"] == groups["c"] != groups["d"]


def test_labelled_data_keeps_incidents_in_one_split():
    splits = {}
    for row in evaluate_matching.read(DATA / "labelled_clusters.csv"):
        splits.setdefault(row["incident_id"], set()).add(row["split"])
    assert all(len(s) == 1 for s in splits.values())
    with (DATA / "import_template.csv").open() as a, (DATA / "sample_reports.csv").open() as b:
        assert next(csv.reader(a)) == next(csv.reader(b))


def test_rater_agreement():
    rows = [{"item": i, "rater": r, "band": b} for r, bands in
            {"a": ["low", "high", "urgent"], "b": ["low", "high", "urgent"], "c": ["urgent", "low", "low"]}.items()
            for i, b in enumerate(bands)]
    result = {r["raters"]: r for r in evaluate_triage.agreement(rows)}
    assert result["a", "b"]["kappa"] == 1 and result["a", "c"]["kappa"] < 0


def test_pilot_export_is_blind_separate_and_ready_to_label(db, make_report):
    for lat in (12.90, 12.90, 12.90, 13.10, 13.10):
        make_report("=HYPERLINK(1) pothole", latitude=lat, longitude=77.5)
    make_report("Synthetic pothole", latitude=12.90, longitude=77.5, is_demo=True)
    rows = pilot.export_pairs(db)
    assert len(rows) == 4  # three pairs in one place, one in the other, none with DEMO
    assert {r["split"] for r in rows} == {"dev", "test"}
    assert all(r["is_duplicate"] == "" and "score" not in r for r in rows)
    assert rows[0]["description_a"].startswith("'=")
    assert set(rows[0]) == set(evaluate_matching.read(DATA / "labelled_pairs.csv")[0])
    with pytest.raises(SystemExit, match="4 pairs have no label"):
        evaluate_matching.evaluate(rows, [], ["rules"])
    a = [{**r, "is_duplicate": "1" if i < 2 else "0"} for i, r in enumerate(rows)]
    b = [{**r, "is_duplicate": "1" if i < 1 else "0"} for i, r in enumerate(rows)]
    combined, summary = pilot.combine(a, b)
    assert [r["is_duplicate"] for r in combined] == ["1", "", "0", "0"]
    assert summary["agreed"] == 3 and summary["kappa"] == pytest.approx(0.5)
    with pytest.raises(SystemExit, match="need a label"):
        pilot.combine(rows, b)
