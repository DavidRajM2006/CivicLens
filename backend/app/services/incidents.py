"""Builds the incident view behind triage and analytics.

An incident is one cluster, or one report that is not in a cluster. Counting incidents rather
than reports keeps ten reports of one pothole from looking like ten recurrences.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from statistics import median

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.matching.scoring import haversine_m
from app.models import (
    AnalystAction,
    ClusterMembership,
    DuplicateSuggestion,
    IncidentCluster,
    Report,
    ReportLink,
    SuggestionStatus,
)
from app.services.priority import PriorityConfig, score_priority
from app.services.settings import load


@dataclass
class Incident:
    reports: list[Report]
    cluster: IncidentCluster | None = None
    related: set[int] = field(default_factory=set)  # indexes of incidents linked as related
    undecided: set[int] = field(default_factory=set)  # likely the same incident, awaiting a decision
    recurrence: int = 0

    @property
    def first(self) -> Report:
        return min(self.reports, key=lambda r: (r.occurred_at, r.id))

    @property
    def category(self):
        return self.cluster.category if self.cluster else self.first.category

    @property
    def is_open(self) -> bool:
        return (self.cluster.status if self.cluster else self.first.status).value != "resolved"

    @property
    def area(self) -> str | None:
        areas = Counter(r.area for r in self.reports if r.area)
        return min(areas, key=lambda a: (-areas[a], a)) if areas else None

    @property
    def point(self) -> tuple[float, float] | None:
        points = [(r.latitude, r.longitude) for r in self.reports if r.latitude is not None]
        if not points:
            return None
        return sum(p[0] for p in points) / len(points), sum(p[1] for p in points) / len(points)

    @property
    def reporters(self) -> int:
        # Reports with no known reporter (imports) count as one, since independence is unknown.
        return len({r.reporter_id for r in self.reports})


def build_incidents(db: Session, include_demo: bool, cfg: PriorityConfig) -> list[Incident]:
    query = (select(Report, IncidentCluster)
             .outerjoin(ClusterMembership, (ClusterMembership.report_id == Report.id)
                        & ClusterMembership.removed_at.is_(None))
             .outerjoin(IncidentCluster, IncidentCluster.id == ClusterMembership.cluster_id)
             .order_by(Report.id))
    if not include_demo:
        query = query.where(Report.is_demo.is_(False))
    incidents: list[Incident] = []
    cluster_index: dict[int, int] = {}
    report_index: dict[int, int] = {}
    for report, cluster in db.execute(query):
        if cluster and cluster.id in cluster_index:
            index = cluster_index[cluster.id]
            incidents[index].reports.append(report)
        else:
            index = len(incidents)
            incidents.append(Incident([report], cluster))
            if cluster:
                cluster_index[cluster.id] = index
        report_index[report.id] = index
    for a, b in db.execute(select(ReportLink.report_a_id, ReportLink.report_b_id)):
        ia, ib = report_index.get(a), report_index.get(b)
        if ia is not None and ib is not None and ia != ib:
            incidents[ia].related.add(ib)
            incidents[ib].related.add(ia)
    likely_same = select(DuplicateSuggestion.report_a_id, DuplicateSuggestion.report_b_id).where(
        DuplicateSuggestion.status == SuggestionStatus.pending, DuplicateSuggestion.hint == "same_incident")
    for a, b in db.execute(likely_same):
        ia, ib = report_index.get(a), report_index.get(b)
        if ia is not None and ib is not None and ia != ib:
            incidents[ia].undecided.add(ib)
            incidents[ib].undecided.add(ia)
    _count_recurrence(incidents, cfg)
    return incidents


def _count_recurrence(incidents: list[Incident], cfg: PriorityConfig) -> None:
    # Bucket by category and coarse grid cell so each incident is compared only with neighbours.
    cell = cfg.recurrence_radius_m / 111_000
    grid: dict[tuple, list[int]] = defaultdict(list)
    info = []
    for i, incident in enumerate(incidents):
        point, when = incident.point, incident.first.occurred_at
        key = (incident.category.id, incident.first.is_demo)
        info.append((point, when, key))
        if point:
            grid[(*key, int(point[0] // cell), int(point[1] // cell))].append(i)
    for i, incident in enumerate(incidents):
        point, when, key = info[i]
        nearby = set(incident.related)
        if point:
            row, col = int(point[0] // cell), int(point[1] // cell)
            # A degree of longitude shrinks towards the poles, so search more columns there.
            span = 2 if abs(point[0]) < 59 else 6
            for r in range(row - 1, row + 2):
                for c in range(col - span, col + span + 1):
                    for j in grid.get((*key, r, c), ()):
                        other, other_when, _ = info[j]
                        gap = abs((when - other_when).total_seconds()) / 86400
                        if (j != i and gap <= cfg.recurrence_window_days
                                and haversine_m(*point, *other) <= cfg.recurrence_radius_m):
                            nearby.add(j)
        # Two likely duplicates are not evidence of a repeat until an analyst has decided.
        incident.recurrence = len(nearby - incident.undecided)


def priority_of(incident: Incident, cfg: PriorityConfig) -> dict:
    end = (incident.cluster.resolved_at if incident.cluster else None) or datetime.now(UTC)
    age = max(0.0, (end - incident.first.occurred_at).total_seconds() / 86400)
    result = score_priority(max(r.severity for r in incident.reports), age, incident.reporters,
                            incident.recurrence, cfg)
    override = incident.cluster.priority_override if incident.cluster else None
    return {**result, "override": override, "effective_band": override or result["band"]}


def triage_queue(db: Session, include_demo: bool, include_resolved: bool = False) -> list[dict]:
    cfg = load(db, "priority")
    confidence: dict[int, float] = {}
    for a, b, score in db.execute(select(
            DuplicateSuggestion.report_a_id, DuplicateSuggestion.report_b_id, DuplicateSuggestion.score
    ).where(DuplicateSuggestion.status.in_([SuggestionStatus.pending, SuggestionStatus.same_incident]))):
        confidence[a] = max(confidence.get(a, 0), score)
        confidence[b] = max(confidence.get(b, 0), score)
    rows = []
    for incident in build_incidents(db, include_demo, cfg):
        if not incident.is_open and not include_resolved:
            continue
        first, cluster = incident.first, incident.cluster
        scores = [confidence[r.id] for r in incident.reports if r.id in confidence]
        rows.append({
            "kind": "cluster" if cluster else "report",
            "id": cluster.id if cluster else first.id,
            "title": cluster.title if cluster else first.description[:120],
            "category": incident.category.name,
            "area": incident.area,
            "status": (cluster.status if cluster else first.status).value,
            "severity": max(r.severity for r in incident.reports),
            "first_occurred_at": first.occurred_at,
            "report_count": len(incident.reports),
            "independent_reporters": incident.reporters,
            "recurrence": incident.recurrence,
            "match_confidence": max(scores) if scores else None,
            "is_demo": first.is_demo,
            "priority": priority_of(incident, cfg),
        })
    order = {"urgent": 0, "high": 1, "medium": 2, "low": 3}
    rows.sort(key=lambda r: (order[r["priority"]["effective_band"]], -r["priority"]["score"], r["id"]))
    return rows


def _months(incidents: list[Incident], now: datetime) -> list[dict]:
    counts = Counter(i.first.occurred_at.astimezone(UTC).strftime("%Y-%m") for i in incidents)
    year, month = now.year, now.month
    oldest = min(counts, default=now.strftime("%Y-%m"))
    months = []
    while (label := f"{year:04d}-{month:02d}") >= oldest:
        months.append({"month": label, "incidents": counts.get(label, 0)})
        year, month = (year - 1, 12) if month == 1 else (year, month - 1)
    return months[::-1]


def _tally(incidents: list[Incident], key) -> list[dict]:
    counts, reports = Counter(), Counter()
    for incident in incidents:
        counts[key(incident)] += 1
        reports[key(incident)] += len(incident.reports)
    return [{"label": label, "incidents": n, "reports": reports[label]}
            for label, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]


def analytics(db: Session, include_demo: bool, days: int) -> dict:
    now = datetime.now(UTC)
    incidents = [i for i in build_incidents(db, include_demo, load(db, "priority"))
                 if (now - i.first.occurred_at).total_seconds() <= days * 86400]
    reports = [r for i in incidents for r in i.reports]
    groups: dict[tuple, list[Incident]] = defaultdict(list)
    for incident in incidents:
        if incident.area:
            groups[(incident.area, incident.category.name, incident.category.asset_type)].append(incident)
    recurring = [{
        "area": area, "category": category, "asset_type": asset,
        "incidents": len(items), "reports": sum(len(i.reports) for i in items),
        "open_incidents": sum(i.is_open for i in items),
        "last_seen": max(r.occurred_at for i in items for r in i.reports),
    } for (area, category, asset), items in groups.items() if len(items) >= 2]
    recurring.sort(key=lambda g: (-g["incidents"], -g["reports"], g["area"], g["category"]))

    # Imported history was not triaged here, so it is left out of the operational timing.
    created = {r.id: r.created_at for r in reports if r.import_batch_id is None}
    first_action = dict(db.execute(
        select(AnalystAction.report_id, func.min(AnalystAction.created_at))
        .where(AnalystAction.report_id.is_not(None)).group_by(AnalystAction.report_id)).all())
    hours = [(first_action[i] - at).total_seconds() / 3600 for i, at in created.items() if i in first_action]
    return {
        "days": days,
        "totals": {
            "reports": len(reports),
            "demo_reports": sum(r.is_demo for r in reports),
            "imported_reports": sum(r.import_batch_id is not None for r in reports),
            "incidents": len(incidents),
            "open_incidents": sum(i.is_open for i in incidents),
            "duplicates_consolidated": sum(len(i.reports) - 1 for i in incidents if i.cluster),
            "undecided_incidents": sum(bool(i.undecided) for i in incidents),
            "unresolved_recurring": sum(i.is_open and i.recurrence >= 1 for i in incidents),
            "median_hours_to_triage": round(median(hours), 1) if hours else None,
            "triaged_reports": len(hours),
            "triage_eligible_reports": len(created),
        },
        "recurring": recurring[:50],
        "by_category": _tally(incidents, lambda i: i.category.name),
        "by_asset_type": _tally(incidents, lambda i: i.category.asset_type),
        "by_area": _tally(incidents, lambda i: i.area or "Area not given")[:20],
        "by_month": _months(incidents, now),
    }
