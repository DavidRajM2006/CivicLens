from sqlalchemy.orm import Session

from app.models import AnalystAction, AuditLog, User


def audit(db: Session, actor: User | None, action: str, entity_type: str, entity_id=None, **details) -> None:
    db.add(AuditLog(actor_id=actor.id if actor else None, action=action, entity_type=entity_type,
                    entity_id=None if entity_id is None else str(entity_id), details=details))


def analyst_action(db: Session, analyst: User, action: str, *, report_id=None, cluster_id=None,
                   suggestion_id=None, note=None) -> None:
    db.add(AnalystAction(analyst_id=analyst.id, action=action, report_id=report_id,
                         cluster_id=cluster_id, suggestion_id=suggestion_id, note=note))
