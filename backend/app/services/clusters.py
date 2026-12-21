"""Cluster membership and duplicate decisions. Report content is never altered or removed here."""
from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import (
    ClusterMembership,
    ClusterStatus,
    DuplicateSuggestion,
    IncidentCluster,
    Report,
    ReportLink,
    ReportStatus,
    StatusEvent,
    SuggestionStatus,
    User,
)
from app.services.audit import analyst_action, audit


def lock_reports(db: Session, ids: list[int]) -> list[Report]:
    """Lock in id order so two analysts working on the same reports cannot deadlock or race."""
    reports = list(db.scalars(select(Report).where(Report.id.in_(ids)).order_by(Report.id)
                              .with_for_update(of=Report)))
    if len(reports) != len(set(ids)):
        raise HTTPException(404, "Report not found")
    return reports


def get_cluster(db: Session, cluster_id: int, lock: bool = False) -> IncidentCluster:
    query = select(IncidentCluster).where(IncidentCluster.id == cluster_id)
    if lock:
        query = query.with_for_update(of=IncidentCluster)
    cluster = db.scalar(query)
    if cluster is None:
        raise HTTPException(404, "Cluster not found")
    return cluster


def _editable(cluster: IncidentCluster) -> None:
    if cluster.merged_into_id:
        raise HTTPException(409, f"This cluster was merged into cluster {cluster.merged_into_id}")
    if cluster.status == ClusterStatus.resolved:
        raise HTTPException(409, "This cluster is resolved. Reopen it before changing its reports")


def active_membership(db: Session, report_id: int) -> ClusterMembership | None:
    return db.scalar(select(ClusterMembership).where(
        ClusterMembership.report_id == report_id, ClusterMembership.removed_at.is_(None)))


def member_reports(db: Session, cluster_id: int) -> list[Report]:
    return list(db.scalars(
        select(Report).join(ClusterMembership, ClusterMembership.report_id == Report.id)
        .where(ClusterMembership.cluster_id == cluster_id, ClusterMembership.removed_at.is_(None))
        .order_by(Report.occurred_at, Report.id)))


def create_cluster(db: Session, reports: list[Report], actor: User, title: str | None = None,
                   note: str | None = None) -> IncidentCluster:
    if len({r.is_demo for r in reports}) > 1:
        raise HTTPException(409, "DEMO reports cannot be grouped with real reports")
    first = min(reports, key=lambda r: (r.occurred_at, r.id))
    place = first.location_text or first.area
    cluster = IncidentCluster(
        title=(title or (f"{first.category.name}: {place}" if place else first.category.name))[:160],
        category_id=first.category_id, created_by=actor.id, is_demo=first.is_demo,
        status=ClusterStatus.open)
    db.add(cluster)
    db.flush()
    db.add(StatusEvent(cluster_id=cluster.id, to_status=ClusterStatus.open.value, actor_id=actor.id, note=note))
    audit(db, actor, "cluster.create", "cluster", cluster.id, report_ids=[r.id for r in reports])
    for report in reports:
        add_member(db, cluster, report, actor)
    return cluster


def add_member(db: Session, cluster: IncidentCluster, report: Report, actor: User) -> None:
    _editable(cluster)
    current = active_membership(db, report.id)
    if current and current.cluster_id == cluster.id:
        return
    if current:
        raise HTTPException(409, f"Report {report.id} is already in cluster {current.cluster_id}")
    if report.is_demo != cluster.is_demo:
        raise HTTPException(409, "DEMO reports cannot be grouped with real reports")
    db.add(ClusterMembership(cluster_id=cluster.id, report_id=report.id, added_by=actor.id))
    db.flush()
    analyst_action(db, actor, "cluster.add_report", report_id=report.id, cluster_id=cluster.id)
    audit(db, actor, "cluster.add_report", "cluster", cluster.id, report_id=report.id)


def remove_member(db: Session, cluster: IncidentCluster, report_id: int, actor: User, note: str | None) -> None:
    _editable(cluster)
    membership = active_membership(db, report_id)
    if membership is None or membership.cluster_id != cluster.id:
        raise HTTPException(404, "That report is not in this cluster")
    membership.removed_at = datetime.now(UTC)
    analyst_action(db, actor, "cluster.remove_report", report_id=report_id, cluster_id=cluster.id, note=note)
    audit(db, actor, "cluster.remove_report", "cluster", cluster.id, report_id=report_id, note=note)


def merge_clusters(db: Session, target_id: int, source_id: int, actor: User,
                   note: str | None) -> IncidentCluster:
    if target_id == source_id:
        raise HTTPException(422, "Choose a different cluster to merge")
    locked = {cid: get_cluster(db, cid, lock=True) for cid in sorted((target_id, source_id))}
    target, source = locked[target_id], locked[source_id]
    _editable(target)
    _editable(source)
    if target.is_demo != source.is_demo:
        raise HTTPException(409, "DEMO clusters cannot be merged with real clusters")
    now, moved = datetime.now(UTC), []
    for membership in db.scalars(select(ClusterMembership).where(
            ClusterMembership.cluster_id == source.id, ClusterMembership.removed_at.is_(None))).all():
        membership.removed_at = now
        moved.append(membership.report_id)
    db.flush()  # free the one-active-cluster-per-report index before re-adding
    db.add_all(ClusterMembership(cluster_id=target.id, report_id=rid, added_by=actor.id) for rid in moved)
    source.merged_into_id = target.id
    analyst_action(db, actor, "cluster.merge", cluster_id=target.id, note=note)
    for cluster in (target, source):
        audit(db, actor, "cluster.merge", "cluster", cluster.id, source_cluster_id=source.id,
              target_cluster_id=target.id, report_ids=moved, note=note)
    return target


def set_cluster_status(db: Session, cluster: IncidentCluster, status: ClusterStatus, actor: User,
                       note: str | None, apply_to_reports: bool) -> None:
    if cluster.merged_into_id:
        raise HTTPException(409, f"This cluster was merged into cluster {cluster.merged_into_id}")
    previous = cluster.status
    if previous == status:
        return
    if ClusterStatus.resolved in (previous, status) and not note:
        raise HTTPException(422, "Add a note when resolving or reopening a cluster")
    cluster.status = status
    cluster.resolved_at = datetime.now(UTC) if status == ClusterStatus.resolved else None
    db.add(StatusEvent(cluster_id=cluster.id, from_status=previous.value, to_status=status.value,
                       note=note, actor_id=actor.id))
    analyst_action(db, actor, f"cluster.status.{status.value}", cluster_id=cluster.id, note=note)
    audit(db, actor, "cluster.status", "cluster", cluster.id, from_status=previous.value,
          to_status=status.value, note=note, applied_to_reports=apply_to_reports)
    if apply_to_reports:  # only when the analyst explicitly asks; never automatic
        target = {ClusterStatus.open: ReportStatus.under_review,
                  ClusterStatus.investigating: ReportStatus.in_progress,
                  ClusterStatus.resolved: ReportStatus.resolved}[status]
        for report in member_reports(db, cluster.id):
            set_report_status(db, report, target, actor, note)


def set_report_status(db: Session, report: Report, status: ReportStatus, actor: User,
                      note: str | None) -> None:
    if report.status == status:
        return
    db.add(StatusEvent(report_id=report.id, from_status=report.status.value, to_status=status.value,
                       note=note, actor_id=actor.id))
    analyst_action(db, actor, f"report.status.{status.value}", report_id=report.id, note=note)
    audit(db, actor, "report.status", "report", report.id, from_status=report.status.value,
          to_status=status.value, note=note)
    report.status = status


def _get_suggestion(db: Session, suggestion_id: int) -> DuplicateSuggestion:
    suggestion = db.scalar(select(DuplicateSuggestion).where(DuplicateSuggestion.id == suggestion_id)
                           .with_for_update())
    if suggestion is None:
        raise HTTPException(404, "Suggestion not found")
    return suggestion


def decide(db: Session, suggestion_id: int, decision: SuggestionStatus, actor: User,
           note: str | None) -> tuple[DuplicateSuggestion, int | None]:
    """Record the analyst's choice. Returns the suggestion and the cluster id, if any."""
    suggestion = _get_suggestion(db, suggestion_id)
    if suggestion.status != SuggestionStatus.pending:
        raise HTTPException(409, "This suggestion has already been decided. Reopen it to change the decision")
    a_id, b_id = suggestion.report_a_id, suggestion.report_b_id
    cluster_id = None
    if decision == SuggestionStatus.same_incident:
        a, b = lock_reports(db, [a_id, b_id])
        in_a, in_b = active_membership(db, a.id), active_membership(db, b.id)
        if in_a and in_b:
            if in_a.cluster_id != in_b.cluster_id:
                raise HTTPException(409, f"These reports are in clusters {in_a.cluster_id} and "
                                         f"{in_b.cluster_id}. Merge the clusters first, then confirm")
            cluster_id = in_a.cluster_id
        elif in_a or in_b:
            cluster = get_cluster(db, (in_a or in_b).cluster_id, lock=True)
            add_member(db, cluster, b if in_a else a, actor)
            cluster_id = cluster.id
        else:
            cluster_id = create_cluster(db, [a, b], actor, note=note).id
    elif decision == SuggestionStatus.related:
        db.add(ReportLink(report_a_id=a_id, report_b_id=b_id, created_by=actor.id))
    suggestion.status = decision
    suggestion.decided_by = actor.id
    suggestion.decided_at = datetime.now(UTC)
    for rid in (a_id, b_id):
        analyst_action(db, actor, f"suggestion.{decision.value}", report_id=rid,
                       suggestion_id=suggestion.id, cluster_id=cluster_id, note=note)
    audit(db, actor, f"suggestion.{decision.value}", "suggestion", suggestion.id,
          report_ids=[a_id, b_id], cluster_id=cluster_id, score=suggestion.score, note=note)
    return suggestion, cluster_id


def reopen_suggestion(db: Session, suggestion_id: int, actor: User) -> DuplicateSuggestion:
    """Return a decided pair to the queue. Cluster membership is changed separately and explicitly."""
    suggestion = _get_suggestion(db, suggestion_id)
    if suggestion.status == SuggestionStatus.pending:
        raise HTTPException(409, "This suggestion is already pending")
    previous = suggestion.status
    if previous == SuggestionStatus.related:
        db.execute(delete(ReportLink).where(ReportLink.report_a_id == suggestion.report_a_id,
                                            ReportLink.report_b_id == suggestion.report_b_id))
    suggestion.status, suggestion.decided_by, suggestion.decided_at = SuggestionStatus.pending, None, None
    audit(db, actor, "suggestion.reopen", "suggestion", suggestion.id, previous=previous.value)
    return suggestion
