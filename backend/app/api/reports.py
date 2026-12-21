from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import AwareDatetime
from sqlalchemy import func, or_, select

from app.api.deps import Analyst, CurrentUser, Db
from app.api.serializers import history_out, reports_out
from app.models import (
    Category,
    ClusterMembership,
    ImportBatch,
    IncidentCluster,
    Report,
    ReportImage,
    ReportLink,
    ReportStatus,
    Role,
    StatusEvent,
    User,
)
from app.schemas import (
    ImportOut,
    IncidentSummary,
    ReportDetail,
    ReportIn,
    ReportOut,
    ReportPage,
    ReportPatch,
)
from app.services import clusters, images
from app.services.audit import analyst_action, audit
from app.services.matching import suggest_safely

router = APIRouter(prefix="/reports", tags=["reports"])
MAX_IMAGES = 3


def visible_report(db, report_id: int, user: User) -> Report:
    report = db.get(Report, report_id)
    # Citizens get the same 404 for other people's reports as for missing ones.
    if report is None or (user.role == Role.citizen and report.reporter_id != user.id):
        raise HTTPException(404, "Report not found")
    return report


@router.post("", response_model=ReportOut, status_code=201)
def create_report(body: ReportIn, user: CurrentUser, db: Db):
    """Save a report, then look for possible duplicates. This does not notify any municipality."""
    category = db.get(Category, body.category_id)
    if category is None or not category.is_active:
        raise HTTPException(422, "Choose an available category")
    report = Report(**body.model_dump(exclude={"occurred_at"}), reporter_id=user.id,
                    occurred_at=body.occurred_at or datetime.now(UTC), status=ReportStatus.new,
                    severity=category.default_severity, is_demo=user.is_demo)
    db.add(report)
    db.flush()
    db.add(StatusEvent(report_id=report.id, to_status=ReportStatus.new.value, actor_id=user.id))
    audit(db, user, "report.create", "report", report.id)
    db.commit()
    suggest_safely(db, report)
    return reports_out(db, [report], user)[0]


@router.get("", response_model=ReportPage)
def list_reports(
    user: CurrentUser, db: Db,
    q: Annotated[str | None, Query(max_length=100, description="Text in description, area or location")] = None,
    category_id: int | None = None,
    status: ReportStatus | None = None,
    area: Annotated[str | None, Query(max_length=100)] = None,
    min_severity: Annotated[int | None, Query(ge=1, le=5)] = None,
    date_from: AwareDatetime | None = None,
    date_to: AwareDatetime | None = None,
    has_coordinates: bool | None = None,
    clustered: bool | None = None,
    mine: bool = False,
    include_demo: bool = True,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=500)] = 25,
):
    """Citizens see only their own reports; analysts and admins see all."""
    where = []
    if mine or user.role == Role.citizen:
        where.append(Report.reporter_id == user.id)
    if q and q.strip():
        where.append(or_(*(column.icontains(q.strip(), autoescape=True)
                           for column in (Report.description, Report.area, Report.location_text))))
    if category_id is not None:
        where.append(Report.category_id == category_id)
    if status:
        where.append(Report.status == status)
    if area:
        where.append(func.lower(Report.area) == area.strip().lower())
    if min_severity:
        where.append(Report.severity >= min_severity)
    if date_from:
        where.append(Report.occurred_at >= date_from)
    if date_to:
        where.append(Report.occurred_at <= date_to)
    if has_coordinates is not None:
        where.append(Report.latitude.is_not(None) if has_coordinates else Report.latitude.is_(None))
    if clustered is not None:
        member = select(ClusterMembership.id).where(
            ClusterMembership.report_id == Report.id, ClusterMembership.removed_at.is_(None)).exists()
        where.append(member if clustered else ~member)
    if not include_demo:
        where.append(Report.is_demo.is_(False))
    total = db.scalar(select(func.count()).select_from(Report).where(*where))
    rows = db.scalars(select(Report).where(*where).order_by(Report.occurred_at.desc(), Report.id.desc())
                      .limit(page_size).offset((page - 1) * page_size))
    return ReportPage(items=reports_out(db, rows, user), total=total, page=page, page_size=page_size)


@router.get("/{report_id}", response_model=ReportDetail)
def get_report(report_id: int, user: CurrentUser, db: Db):
    report = visible_report(db, report_id, user)
    base = reports_out(db, [report], user)[0]
    incident = db.get(IncidentCluster, base.cluster_id) if base.cluster_id else None
    related = []
    if user.role != Role.citizen:
        pairs = db.execute(select(ReportLink.report_a_id, ReportLink.report_b_id).where(
            or_(ReportLink.report_a_id == report_id, ReportLink.report_b_id == report_id))).all()
        others = [b if a == report_id else a for a, b in pairs]
        related = reports_out(db, db.scalars(select(Report).where(Report.id.in_(others))), user)
    batch = db.get(ImportBatch, report.import_batch_id) if report.import_batch_id else None
    return ReportDetail(
        **base.model_dump(), history=history_out(db, user, StatusEvent.report_id == report_id),
        incident=IncidentSummary(id=incident.id, title=incident.title, status=incident.status)
        if incident else None,
        related=related, import_info=ImportOut.model_validate(batch) if batch else None)


@router.patch("/{report_id}", response_model=ReportDetail)
def update_report(report_id: int, body: ReportPatch, user: Analyst, db: Db):
    """Change status or severity. The citizen's original text and location cannot be edited.

    The note is stored in the status history, which the reporter can read.
    """
    report = clusters.lock_reports(db, [report_id])[0]
    if body.status:
        clusters.set_report_status(db, report, body.status, user, body.note)
    if body.severity and body.severity != report.severity:
        audit(db, user, "report.severity", "report", report.id,
              from_severity=report.severity, to_severity=body.severity, note=body.note)
        analyst_action(db, user, "report.severity", report_id=report.id, note=body.note)
        report.severity = body.severity
    db.commit()
    return get_report(report_id, user, db)


@router.post("/{report_id}/images", response_model=ReportOut, status_code=201)
def add_image(report_id: int, file: UploadFile, user: CurrentUser, db: Db):
    """Attach a JPEG, PNG or WebP. Metadata such as GPS position is removed. No image recognition is run."""
    visible_report(db, report_id, user)
    report = clusters.lock_reports(db, [report_id])[0]
    if report.reporter_id != user.id:
        raise HTTPException(403, "Only the person who made the report can add photos")
    count = db.scalar(select(func.count()).select_from(ReportImage).where(ReportImage.report_id == report_id))
    if count >= MAX_IMAGES:
        raise HTTPException(409, f"A report can have up to {MAX_IMAGES} photos")
    name, content_type, size = images.store_image(file)
    try:
        image = ReportImage(report_id=report_id, stored_name=name, content_type=content_type, size_bytes=size)
        db.add(image)
        db.flush()
        audit(db, user, "report.add_image", "report", report_id, image_id=image.id)
        db.commit()
    except Exception:
        images.delete_image(name)
        raise
    return reports_out(db, [report], user)[0]


@router.get("/{report_id}/images/{image_id}", response_class=FileResponse)
def get_image(report_id: int, image_id: int, user: CurrentUser, db: Db):
    visible_report(db, report_id, user)
    image = db.get(ReportImage, image_id)
    if image is None or image.report_id != report_id or not images.image_path(image.stored_name).is_file():
        raise HTTPException(404, "Image not found")
    return FileResponse(images.image_path(image.stored_name), media_type=image.content_type,
                        headers={"Cache-Control": "private, max-age=3600"})
