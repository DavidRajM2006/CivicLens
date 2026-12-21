"""Load clearly labelled synthetic DEMO data. Usage: python -m scripts.seed_demo"""
import csv
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import ROOT, get_settings
from app.core.db import session_factory
from app.core.security import hash_password
from app.models import (
    AnalystAction,
    Category,
    ClusterStatus,
    DuplicateSuggestion,
    IncidentCluster,
    Report,
    ReportStatus,
    Role,
    StatusEvent,
    SuggestionStatus,
    User,
)
from app.services import clusters
from app.services.audit import audit
from app.services.matching import suggest_for

SOURCE = ROOT / "data" / "labelled_clusters.csv"
CITIZENS = 9


def seed_users(db: Session) -> tuple[User, list[User], str | None]:
    """Create or refresh demo accounts. Returns the analyst, the citizens and any generated password."""
    password = get_settings().demo_password
    generated = None
    if not password:
        password = generated = secrets.token_urlsafe(12)
    elif len(password) < 10:
        raise SystemExit("DEMO_PASSWORD must be at least 10 characters")
    password_hash = hash_password(password)
    wanted = [("admin", "Demo Admin", Role.admin), ("analyst", "Demo Analyst", Role.analyst)]
    wanted += [(f"citizen{i}", f"Demo Citizen {i}", Role.citizen) for i in range(1, CITIZENS + 1)]
    users = []
    for name, display, role in wanted:
        email = f"demo-{name}@example.org"
        user = db.scalar(select(User).where(User.email == email))
        if user is None:
            user = User(email=email, is_demo=True)
            db.add(user)
        elif not user.is_demo:
            raise SystemExit(f"{email} exists and is not a demo account; nothing was changed")
        user.display_name, user.role = display, role
        user.password_hash, user.is_active = password_hash, True
        users.append(user)
    db.flush()
    return users[1], users[2:], generated


def seed_reports(db: Session, citizens: list[User]) -> dict[str, list[Report]]:
    categories = {c.slug: c for c in db.scalars(select(Category))}
    with SOURCE.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    # Shift the fixed dates in the file so the newest report is about a day old.
    shift = datetime.now(UTC) - timedelta(days=1) - max(datetime.fromisoformat(r["occurred_at"]) for r in rows)
    incidents: dict[str, list[Report]] = {}
    for i, row in enumerate(rows):
        occurred = datetime.fromisoformat(row["occurred_at"]) + shift
        category = categories[row["category"]]
        reporter = citizens[i % len(citizens)]
        report = Report(
            reporter_id=reporter.id, category_id=category.id, description=row["description"], area=row["area"],
            latitude=float(row["latitude"]) if row["latitude"] else None,
            longitude=float(row["longitude"]) if row["longitude"] else None,
            occurred_at=occurred, created_at=occurred + timedelta(minutes=30),
            severity=category.default_severity, status=ReportStatus.new, is_demo=True)
        db.add(report)
        db.flush()
        db.add(StatusEvent(report_id=report.id, to_status="new", actor_id=reporter.id, created_at=report.created_at))
        incidents.setdefault(row["incident_id"], []).append(report)
    return incidents


def seed_decisions(db: Session, analyst: User, incidents: dict[str, list[Report]]) -> None:
    """Decide older pairs through the normal service; recent ones stay pending for a demo."""
    incident_of = {r.id: key for key, reports in incidents.items() for r in reports}
    recent = datetime.now(UTC) - timedelta(days=9)
    for s in db.scalars(select(DuplicateSuggestion).where(DuplicateSuggestion.report_a_id.in_(incident_of))
                        .order_by(DuplicateSuggestion.id)).all():
        reports = [db.get(Report, i) for i in (s.report_a_id, s.report_b_id)]
        if max(r.occurred_at for r in reports) > recent:
            continue
        same = incident_of[s.report_a_id] == incident_of[s.report_b_id]
        decision = SuggestionStatus.same_incident if same else SuggestionStatus.related
        clusters.decide(db, s.id, decision, analyst, "DEMO decision")
    db.flush()
    old = datetime.now(UTC) - timedelta(days=20)
    for cluster in db.scalars(select(IncidentCluster).where(IncidentCluster.is_demo)).all():
        newest = max(r.occurred_at for r in clusters.member_reports(db, cluster.id))
        if newest < old:
            clusters.set_cluster_status(db, cluster, ClusterStatus.resolved, analyst, "DEMO: repair completed", True)
            cluster.resolved_at = newest + timedelta(days=4)
        cluster.created_at = newest + timedelta(hours=6)
    db.flush()
    # Give demo activity believable times instead of the moment the script ran.
    for report_id in incident_of:
        created = db.get(Report, report_id).created_at
        acted = created + timedelta(hours=4 + report_id * 7 % 40)
        db.execute(update(AnalystAction).where(AnalystAction.report_id == report_id).values(created_at=acted))
        db.execute(update(StatusEvent).where(StatusEvent.report_id == report_id, StatusEvent.actor_id == analyst.id)
                   .values(created_at=created + timedelta(days=4)))
    for cluster in db.scalars(select(IncidentCluster).where(IncidentCluster.is_demo)).all():
        db.execute(update(StatusEvent).where(StatusEvent.cluster_id == cluster.id)
                   .values(created_at=cluster.created_at))
        if cluster.resolved_at:
            db.execute(update(StatusEvent).where(StatusEvent.cluster_id == cluster.id,
                                                 StatusEvent.to_status == "resolved")
                       .values(created_at=cluster.resolved_at))


def seed(db: Session) -> None:
    if db.scalar(select(Report.id).where(Report.is_demo).limit(1)):
        raise SystemExit("DEMO data is already loaded. Use: python -m scripts.reset_demo")
    analyst, citizens, generated = seed_users(db)
    incidents = seed_reports(db, citizens)
    reports = sorted((r for group in incidents.values() for r in group), key=lambda r: r.created_at)
    corpus = [r.description for r in reports]
    for report in reports:
        suggest_for(db, report, corpus)
    db.flush()
    seed_decisions(db, analyst, incidents)
    audit(db, None, "demo.seed", "demo", None, reports=len(reports))
    db.commit()
    print(f"Loaded {len(reports)} synthetic DEMO reports.")
    print("Sign in as demo-admin@example.org, demo-analyst@example.org or demo-citizen1@example.org")
    print(f"Password (shown once): {generated}" if generated else "Password: the DEMO_PASSWORD value in .env")


if __name__ == "__main__":
    with session_factory()() as session:
        seed(session)
