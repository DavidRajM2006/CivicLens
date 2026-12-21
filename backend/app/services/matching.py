"""Finds candidate pairs for a report and stores them as suggestions for an analyst."""
import logging
import math
from datetime import timedelta

from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, aliased

from app.matching.embeddings import get_provider, similarities
from app.matching.scoring import Item, is_candidate, score_pair
from app.models import Category, ClusterMembership, DuplicateSuggestion, Report, SuggestionStatus
from app.services.settings import load

log = logging.getLogger("civiclens.matching")
CORPUS_SIZE = 1000


def to_item(r: Report) -> Item:
    return Item(r.category_id, r.category.name, r.category.compat_group, r.occurred_at,
                r.latitude, r.longitude, r.area)


def _candidates(db: Session, report: Report, cfg) -> list[Report]:
    window = timedelta(days=cfg.max_time_days)
    category = Report.category_id == report.category_id
    if group := report.category.compat_group:
        category = or_(category, Category.compat_group == group)
    # DEMO and real reports are never compared with each other.
    query = (select(Report).join(Category, Report.category_id == Category.id)
             .where(Report.id != report.id, Report.is_demo == report.is_demo, category,
                    Report.occurred_at.between(report.occurred_at - window, report.occurred_at + window)))
    if report.latitude is not None:
        # Cheap bounding box first; exact distance is checked in is_candidate.
        dlat = cfg.max_distance_m / 111_000
        dlon = min(180.0, dlat / max(math.cos(math.radians(report.latitude)), 0.01))
        query = query.where(or_(Report.latitude.is_(None), and_(
            Report.latitude.between(report.latitude - dlat, report.latitude + dlat),
            Report.longitude.between(report.longitude - dlon, report.longitude + dlon))))
    # Reports already in the same cluster need no suggestion.
    mine, theirs = aliased(ClusterMembership), aliased(ClusterMembership)
    query = query.where(~select(mine.id).join(theirs, mine.cluster_id == theirs.cluster_id).where(
        mine.report_id == report.id, theirs.report_id == Report.id,
        mine.removed_at.is_(None), theirs.removed_at.is_(None)).correlate(Report).exists())
    item = to_item(report)
    return [r for r in db.scalars(query.order_by(Report.id)) if is_candidate(item, to_item(r), cfg)]


def recent_corpus(db: Session, is_demo: bool) -> list[str]:
    return list(db.scalars(select(Report.description).where(Report.is_demo == is_demo)
                           .order_by(Report.id.desc()).limit(CORPUS_SIZE)))


def suggest_for(db: Session, report: Report, corpus: list[str] | None = None) -> int:
    """Create or refresh pending suggestions. Decided pairs are never changed."""
    cfg, provider = load(db, "matching"), get_provider()
    candidates = _candidates(db, report, cfg)
    if not candidates:
        return 0
    corpus = recent_corpus(db, report.is_demo) if corpus is None else corpus
    texts = similarities(provider, report.description, [c.description for c in candidates], corpus)
    count = 0
    for other, text in zip(candidates, texts, strict=True):
        result = score_pair(to_item(report), to_item(other), text, cfg)
        if result is None or result.score < cfg.suggest_threshold:
            continue
        a, b = sorted((report.id, other.id))
        values = {"score": result.score, "hint": result.hint, "components": result.components,
                  "provider": provider.name}
        db.execute(insert(DuplicateSuggestion)
                   .values(report_a_id=a, report_b_id=b, status=SuggestionStatus.pending, **values)
                   .on_conflict_do_update(index_elements=["report_a_id", "report_b_id"],
                                          set_={**values, "updated_at": func.now()},
                                          where=DuplicateSuggestion.status == SuggestionStatus.pending))
        count += 1
    return count


def suggest_safely(db: Session, report: Report) -> None:
    """Matching trouble must never lose a citizen's already-saved report."""
    report_id = report.id
    try:
        count = suggest_for(db, report)
        db.commit()
        log.info("matching finished", extra={"fields": {"report_id": report_id, "suggestions": count}})
    except Exception:
        db.rollback()
        log.exception("matching failed", extra={"fields": {"report_id": report_id}})


def rescan(db: Session, limit: int = 1000) -> dict:
    """Re-score recent reports with current settings, dropping pending pairs that no longer qualify."""
    reports = list(db.scalars(select(Report).order_by(Report.id.desc()).limit(limit)))
    ids = [r.id for r in reports]
    db.execute(delete(DuplicateSuggestion).where(
        DuplicateSuggestion.status == SuggestionStatus.pending,
        or_(DuplicateSuggestion.report_a_id.in_(ids), DuplicateSuggestion.report_b_id.in_(ids)),
    ).execution_options(synchronize_session=False))
    corpora = {demo: recent_corpus(db, demo) for demo in {r.is_demo for r in reports}}
    for report in reports:
        suggest_for(db, report, corpora[report.is_demo])
    pending = db.scalar(select(func.count()).select_from(DuplicateSuggestion)
                        .where(DuplicateSuggestion.status == SuggestionStatus.pending))
    return {"reports_scanned": len(reports), "pending_suggestions": pending}
