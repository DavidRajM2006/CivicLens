"""Analyst endpoints: duplicate review, clusters, triage and analytics."""
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select

from app.api.deps import Analyst, Db, analyst_user
from app.api.serializers import audit_out, history_out, reports_out
from app.models import (
    AuditLog,
    ClusterMembership,
    ClusterStatus,
    DuplicateSuggestion,
    IncidentCluster,
    Report,
    StatusEvent,
    SuggestionStatus,
)
from app.schemas import (
    CategoryOut,
    ClusterCreate,
    ClusterDetail,
    ClusterOut,
    ClusterPatch,
    DecisionIn,
    DecisionOut,
    MemberIn,
    MergeIn,
    SuggestionOut,
    SuggestionPage,
)
from app.services import clusters, incidents
from app.services.audit import analyst_action, audit
from app.services.matching import rescan
from app.services.settings import load

router = APIRouter(dependencies=[Depends(analyst_user)])
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0)]


@router.get("/suggestions", response_model=SuggestionPage, tags=["duplicate review"])
def list_suggestions(user: Analyst, db: Db, status: SuggestionStatus = SuggestionStatus.pending,
                     report_id: int | None = None, limit: Limit = 20, offset: Offset = 0):
    where = [DuplicateSuggestion.status == status]
    if report_id is not None:
        where.append(or_(DuplicateSuggestion.report_a_id == report_id,
                         DuplicateSuggestion.report_b_id == report_id))
    total = db.scalar(select(func.count()).select_from(DuplicateSuggestion).where(*where))
    rows = db.scalars(select(DuplicateSuggestion).where(*where)
                      .order_by(DuplicateSuggestion.score.desc(), DuplicateSuggestion.id)
                      .limit(limit).offset(offset)).all()
    ids = {i for s in rows for i in (s.report_a_id, s.report_b_id)}
    found = {r.id: r for r in reports_out(db, db.scalars(select(Report).where(Report.id.in_(ids))), user)}
    return SuggestionPage(total=total, items=[SuggestionOut(
        id=s.id, score=s.score, hint=s.hint, components=s.components, provider=s.provider,
        status=s.status, decided_at=s.decided_at,
        report_a=found[s.report_a_id], report_b=found[s.report_b_id]) for s in rows])


@router.post("/suggestions/rescan", tags=["duplicate review"])
def rescan_suggestions(user: Analyst, db: Db):
    """Re-score the most recent 1,000 reports with current settings. Past decisions are kept."""
    result = rescan(db)
    audit(db, user, "suggestion.rescan", "suggestion", None, **result)
    db.commit()
    return result


@router.post("/suggestions/{suggestion_id}/decision", response_model=DecisionOut, tags=["duplicate review"])
def decide_suggestion(suggestion_id: int, body: DecisionIn, user: Analyst, db: Db):
    """`same_incident` joins a cluster, `related` links the two reports, `rejected` does neither."""
    suggestion, cluster_id = clusters.decide(db, suggestion_id, SuggestionStatus(body.decision), user, body.note)
    db.commit()
    return DecisionOut(status=suggestion.status, cluster_id=cluster_id)


@router.post("/suggestions/{suggestion_id}/reopen", response_model=DecisionOut, tags=["duplicate review"])
def reopen_suggestion(suggestion_id: int, user: Analyst, db: Db):
    """Return a decided pair to the queue. This does not remove reports from a cluster."""
    suggestion = clusters.reopen_suggestion(db, suggestion_id, user)
    db.commit()
    return DecisionOut(status=suggestion.status, cluster_id=None)


def _cluster_out(cluster: IncidentCluster, count: int) -> dict:
    return ClusterOut(
        id=cluster.id, title=cluster.title, category=CategoryOut.model_validate(cluster.category),
        status=cluster.status, priority_override=cluster.priority_override, report_count=count,
        created_at=cluster.created_at, resolved_at=cluster.resolved_at,
        merged_into_id=cluster.merged_into_id, is_demo=cluster.is_demo).model_dump()


def _detail(db, cluster: IncidentCluster, user) -> ClusterDetail:
    cfg = load(db, "priority")
    incident = next((i for i in incidents.build_incidents(db, True, cfg)
                     if i.cluster and i.cluster.id == cluster.id), None)
    members = clusters.member_reports(db, cluster.id)
    return ClusterDetail(
        **_cluster_out(cluster, len(members)), reports=reports_out(db, members, user),
        history=history_out(db, user, StatusEvent.cluster_id == cluster.id),
        audit=audit_out(db, user, AuditLog.entity_type == "cluster", AuditLog.entity_id == str(cluster.id)),
        priority=incidents.priority_of(incident, cfg) if incident else None)


@router.get("/clusters", response_model=list[ClusterOut], tags=["clusters"])
def list_clusters(user: Analyst, db: Db, status: ClusterStatus | None = None,
                  include_demo: bool = True, limit: Limit = 100, offset: Offset = 0):
    count = (select(func.count(ClusterMembership.id)).where(
        ClusterMembership.cluster_id == IncidentCluster.id, ClusterMembership.removed_at.is_(None))
        .correlate(IncidentCluster).scalar_subquery())
    query = select(IncidentCluster, count).where(IncidentCluster.merged_into_id.is_(None))
    if status:
        query = query.where(IncidentCluster.status == status)
    if not include_demo:
        query = query.where(IncidentCluster.is_demo.is_(False))
    rows = db.execute(query.order_by(IncidentCluster.updated_at.desc(), IncidentCluster.id.desc())
                      .limit(limit).offset(offset))
    return [_cluster_out(c, n) for c, n in rows]


@router.post("/clusters", response_model=ClusterDetail, status_code=201, tags=["clusters"])
def create_cluster(body: ClusterCreate, user: Analyst, db: Db):
    reports = clusters.lock_reports(db, sorted(set(body.report_ids)))
    cluster = clusters.create_cluster(db, reports, user, body.title)
    db.commit()
    return _detail(db, cluster, user)


@router.get("/clusters/{cluster_id}", response_model=ClusterDetail, tags=["clusters"])
def get_cluster(cluster_id: int, user: Analyst, db: Db):
    return _detail(db, clusters.get_cluster(db, cluster_id), user)


@router.patch("/clusters/{cluster_id}", response_model=ClusterDetail, tags=["clusters"])
def update_cluster(cluster_id: int, body: ClusterPatch, user: Analyst, db: Db):
    """Resolving or reopening needs a note. Member reports change only if `apply_to_reports` is true."""
    cluster = clusters.get_cluster(db, cluster_id, lock=True)
    if body.title and body.title != cluster.title:
        audit(db, user, "cluster.rename", "cluster", cluster.id, from_title=cluster.title, to_title=body.title)
        cluster.title = body.title
    if "priority_override" in body.model_fields_set and body.priority_override != cluster.priority_override:
        audit(db, user, "cluster.priority_override", "cluster", cluster.id,
              from_priority=cluster.priority_override, to_priority=body.priority_override, note=body.note)
        analyst_action(db, user, "cluster.priority_override", cluster_id=cluster.id, note=body.note)
        cluster.priority_override = body.priority_override
    if body.status:
        clusters.set_cluster_status(db, cluster, body.status, user, body.note, body.apply_to_reports)
    db.commit()
    return _detail(db, cluster, user)


@router.post("/clusters/{cluster_id}/members", response_model=ClusterDetail, tags=["clusters"])
def add_member(cluster_id: int, body: MemberIn, user: Analyst, db: Db):
    report = clusters.lock_reports(db, [body.report_id])[0]
    cluster = clusters.get_cluster(db, cluster_id, lock=True)
    clusters.add_member(db, cluster, report, user)
    db.commit()
    return _detail(db, cluster, user)


@router.delete("/clusters/{cluster_id}/members/{report_id}", response_model=ClusterDetail, tags=["clusters"])
def remove_member(cluster_id: int, report_id: int, user: Analyst, db: Db,
                  note: Annotated[str | None, Query(max_length=1000)] = None):
    """Ungroup a report. The report itself is kept."""
    clusters.lock_reports(db, [report_id])
    cluster = clusters.get_cluster(db, cluster_id, lock=True)
    clusters.remove_member(db, cluster, report_id, user, note)
    db.commit()
    return _detail(db, cluster, user)


@router.post("/clusters/{cluster_id}/merge", response_model=ClusterDetail, tags=["clusters"])
def merge_cluster(cluster_id: int, body: MergeIn, user: Analyst, db: Db):
    """Move every report from the source cluster into this one. The source stays as a record."""
    cluster = clusters.merge_clusters(db, cluster_id, body.source_cluster_id, user, body.note)
    db.commit()
    return _detail(db, cluster, user)


@router.get("/triage", tags=["triage and analytics"])
def triage(db: Db, include_demo: bool = True, include_resolved: bool = False,
           limit: Limit = 50, offset: Offset = 0):
    """Clusters and ungrouped reports, ordered by an explainable, configurable priority score."""
    rows = incidents.triage_queue(db, include_demo, include_resolved)
    return {"total": len(rows), "items": rows[offset:offset + limit]}


@router.get("/analytics", tags=["triage and analytics"])
def get_analytics(db: Db, include_demo: bool = True, days: Annotated[int, Query(ge=1, le=3650)] = 180):
    """Recurrence counts incidents, not reports, so duplicates do not inflate it."""
    return incidents.analytics(db, include_demo, days)
