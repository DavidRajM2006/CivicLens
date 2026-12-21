from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.matching.scoring import MatchingConfig
from app.models import AppSetting
from app.services.priority import PriorityConfig

SCHEMAS: dict[str, type[BaseModel]] = {"matching": MatchingConfig, "priority": PriorityConfig}


def load(db: Session, key: str):
    row = db.get(AppSetting, key)
    return SCHEMAS[key](**(row.value if row else {}))
