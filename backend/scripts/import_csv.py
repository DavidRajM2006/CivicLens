"""Import reports from a CSV, using an explicit mapping file (see docs/import-schema.md).

Usage: python -m scripts.import_csv FILE.csv --mapping MAPPING.json [--dry-run] [--limit N] [--match]
"""
import argparse
import csv
import math
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import session_factory
from app.models import Category, ImportBatch, Report, ReportStatus, StatusEvent
from app.services.audit import audit
from app.services.matching import recent_corpus, suggest_for

Columns = str | Annotated[list[str], Field(min_length=1)]


class ColumnMap(BaseModel):
    model_config = ConfigDict(extra="forbid")
    external_id: str
    description: Columns  # several columns are joined with ": "
    category: str
    occurred_at: str
    latitude: str | None = None
    longitude: str | None = None
    area: str | None = None
    location_text: Columns | None = None
    status: str | None = None


class Mapping(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: str = Field(min_length=1, max_length=120)
    source_url: str | None = Field(None, max_length=500)
    licence: str = Field(min_length=1)  # required: record what permits this use
    attribution: str | None = None
    synthetic: bool = False  # true marks every row as DEMO
    columns: ColumnMap
    category_map: dict[str, str]  # source value -> CivicLens category slug
    unmapped_category: str = "skip"  # "skip", or a slug to use for everything else
    status_map: dict[str, ReportStatus] = {}
    date_format: str = "iso"  # "iso" or a strptime pattern
    timezone: str  # applied to timestamps that carry no offset

    @field_validator("timezone")
    @classmethod
    def known_timezone(cls, value):
        try:
            ZoneInfo(value)
        except Exception as exc:
            raise ValueError(f"unknown timezone {value!r}") from exc
        return value


class RowError(ValueError):
    pass


def _names(columns: Columns | None) -> list[str]:
    return [columns] if isinstance(columns, str) else columns or []


def _text(row: dict, columns: Columns | None, separator: str) -> str | None:
    return separator.join(v for c in _names(columns) if (v := (row[c] or "").strip())) or None


def parse_row(row: dict, m: Mapping, categories: dict[str, Category]) -> dict:
    """Convert one CSV row, or raise RowError with a reason that is counted and shown."""
    c = m.columns
    external_id, description = _text(row, c.external_id, ""), _text(row, c.description, ": ")
    if not external_id:
        raise RowError("missing external id")
    if not description:
        raise RowError("missing description")
    raw = (row[c.category] or "").strip()
    slug = m.category_map.get(raw, m.unmapped_category)
    if slug == "skip":
        raise RowError(f"category not mapped: {raw or '(blank)'}")
    raw_time = (row[c.occurred_at] or "").strip()
    try:
        occurred = datetime.fromisoformat(raw_time) if m.date_format == "iso" \
            else datetime.strptime(raw_time, m.date_format)
    except ValueError:
        raise RowError("unreadable date") from None
    if occurred.tzinfo is None:
        occurred = occurred.replace(tzinfo=ZoneInfo(m.timezone))
    if occurred > datetime.now(UTC):
        raise RowError("date is in the future")
    lat, lon = _text(row, c.latitude, ""), _text(row, c.longitude, "")
    latitude = longitude = None
    if lat and lon:
        try:
            latitude, longitude = float(lat), float(lon)
        except ValueError:
            raise RowError("unreadable coordinates") from None
        if not (math.isfinite(latitude) and abs(latitude) <= 90 and math.isfinite(longitude) and abs(longitude) <= 180):
            raise RowError("coordinates out of range")
        if latitude == longitude == 0:  # a common placeholder for "unknown"
            latitude = longitude = None
    status = ReportStatus.new
    if raw_status := _text(row, c.status, ""):
        if raw_status not in m.status_map:
            raise RowError(f"status not mapped: {raw_status}")
        status = m.status_map[raw_status]
    area, location = _text(row, c.area, ""), _text(row, c.location_text, ", ")
    if len(external_id) > 120 or len(area or "") > 100 or len(location or "") > 200:
        raise RowError("external id, area or location is too long")
    return {"external_id": external_id, "description": description, "category_id": categories[slug].id,
            "severity": categories[slug].default_severity, "occurred_at": occurred, "latitude": latitude,
            "longitude": longitude, "area": area, "location_text": location, "status": status}


def import_file(db: Session, path: Path, m: Mapping, limit: int | None = None, match: bool = False) -> dict:
    """Add rows to the session and return a summary. The caller commits or rolls back."""
    categories = {c.slug: c for c in db.scalars(select(Category))}
    slugs = {*m.category_map.values(), m.unmapped_category} - {"skip"}
    if unknown := slugs - set(categories):
        raise SystemExit(f"Mapping uses unknown category slugs: {', '.join(sorted(unknown))}")
    batch = ImportBatch(source=m.source, source_url=m.source_url, licence=m.licence, attribution=m.attribution,
                        file_name=path.name, mapping=m.model_dump(mode="json"))
    db.add(batch)
    db.flush()
    seen = set(db.scalars(select(Report.external_id).where(Report.source == m.source)))
    reasons: Counter = Counter()
    reports = []
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        needed = {name for value in m.columns.model_dump().values() for name in _names(value)}
        if missing := needed - set(reader.fieldnames or []):
            raise SystemExit(f"The CSV has no column named: {', '.join(sorted(missing))}\n"
                             f"Columns found: {', '.join(reader.fieldnames or [])}")
        for i, row in enumerate(reader):
            if limit is not None and i >= limit:
                break
            try:
                values = parse_row(row, m, categories)
                if values["external_id"] in seen:
                    raise RowError("already imported, or repeated in the file")
            except RowError as exc:
                reasons[str(exc)] += 1
                continue
            seen.add(values["external_id"])
            reports.append(Report(**values, source=m.source, import_batch_id=batch.id, is_demo=m.synthetic))
    db.add_all(reports)
    db.flush()
    db.add_all(StatusEvent(report_id=r.id, to_status=r.status.value, note=f"Imported from {m.source}")
               for r in reports)
    batch.rows_imported, batch.rows_skipped = len(reports), sum(reasons.values())
    suggestions = None
    if match and reports:
        corpus = recent_corpus(db, m.synthetic)
        suggestions = sum(suggest_for(db, r, corpus) for r in reports)
    audit(db, None, "import.csv", "import_batch", batch.id, source=m.source, file=path.name,
          imported=len(reports), skipped=dict(reasons))
    return {"batch_id": batch.id, "imported": len(reports), "skipped": dict(reasons), "suggestions": suggestions}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("file", type=Path)
    parser.add_argument("--mapping", type=Path, required=True)
    parser.add_argument("--dry-run", action="store_true", help="check every row but save nothing")
    parser.add_argument("--limit", type=int, help="read at most this many rows")
    parser.add_argument("--match", action="store_true", help="look for possible duplicates after importing")
    args = parser.parse_args()
    for path in (args.file, args.mapping):
        if not path.is_file():
            raise SystemExit(f"File not found: {path}")
    try:
        mapping = Mapping.model_validate_json(args.mapping.read_text(encoding="utf-8"))
    except ValidationError as exc:
        raise SystemExit(f"Problem in {args.mapping}:\n{exc}") from None
    with session_factory()() as session:
        result = import_file(session, args.file, mapping, args.limit, args.match)
        session.rollback() if args.dry_run else session.commit()
    print("Dry run, nothing saved." if args.dry_run else f"Saved as import batch {result['batch_id']}.")
    print(f"Rows {'that would be ' if args.dry_run else ''}imported: {result['imported']}")
    for reason, count in sorted(result["skipped"].items(), key=lambda kv: -kv[1]):
        print(f"  skipped {count}: {reason}")
    if result["suggestions"] is not None:
        print(f"Duplicate suggestions created or refreshed: {result['suggestions']}")
