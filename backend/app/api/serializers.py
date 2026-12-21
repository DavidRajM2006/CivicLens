"""Response builders. Reporter names and emails never leave through these."""
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AuditLog, ClusterMembership, Report, ReportImage, Role, StatusEvent, User
from app.schemas import AuditOut, CategoryOut, ReportOut, StatusEventOut


def reports_out(db: Session, reports: Iterable[Report], viewer: User) -> list[ReportOut]:
    reports = list(reports)
    ids = [r.id for r in reports]
    clusters = dict(db.execute(select(ClusterMembership.report_id, ClusterMembership.cluster_id).where(
        ClusterMembership.report_id.in_(ids), ClusterMembership.removed_at.is_(None))).all())
    images: dict[int, list[int]] = {}
    for image_id, report_id in db.execute(select(ReportImage.id, ReportImage.report_id)
                                          .where(ReportImage.report_id.in_(ids)).order_by(ReportImage.id)):
        images.setdefault(report_id, []).append(image_id)
    out = []
    for r in reports:
        mine = r.reporter_id == viewer.id
        label = "You" if mine else f"Reporter #{r.reporter_id}" if r.reporter_id else "Imported record"
        out.append(ReportOut(
            id=r.id, description=r.description, category=CategoryOut.model_validate(r.category),
            location_text=r.location_text, area=r.area, latitude=r.latitude, longitude=r.longitude,
            occurred_at=r.occurred_at, created_at=r.created_at, severity=r.severity, status=r.status,
            is_demo=r.is_demo, source=r.source, reporter_label=label, is_mine=mine,
            cluster_id=clusters.get(r.id), image_ids=images.get(r.id, [])))
    return out


def _actor(actor_id: int | None, role: Role | None, viewer: User) -> str:
    if actor_id is None:
        return "System"
    if actor_id == viewer.id:
        return "You"
    if role == Role.citizen:
        return f"Reporter #{actor_id}"
    return "Operations team" if viewer.role == Role.citizen else f"Staff #{actor_id}"


def history_out(db: Session, viewer: User, *where) -> list[StatusEventOut]:
    rows = db.execute(select(StatusEvent, User.role).outerjoin(User, User.id == StatusEvent.actor_id)
                      .where(*where).order_by(StatusEvent.id))
    return [StatusEventOut(from_status=e.from_status, to_status=e.to_status, note=e.note,
                           created_at=e.created_at, actor=_actor(e.actor_id, role, viewer))
            for e, role in rows]


def audit_out(db: Session, viewer: User, *where, limit: int = 100, offset: int = 0) -> list[AuditOut]:
    rows = db.execute(select(AuditLog, User.role).outerjoin(User, User.id == AuditLog.actor_id)
                      .where(*where).order_by(AuditLog.id.desc()).limit(limit).offset(offset))
    return [AuditOut(id=e.id, created_at=e.created_at, actor=_actor(e.actor_id, role, viewer),
                     action=e.action, entity_type=e.entity_type, entity_id=e.entity_id, details=e.details)
            for e, role in rows]
