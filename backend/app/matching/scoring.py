"""Interpretable pair scoring. Pure functions with no database access.

Rules (category, time, distance, area) decide whether a pair is a candidate at all.
Candidates get a weighted score, and every component carries a plain-language reason.
"""
import math
from dataclasses import dataclass
from datetime import datetime

from pydantic import BaseModel, Field, model_validator


class MatchingConfig(BaseModel):
    max_distance_m: float = Field(300, gt=0, le=5000)
    max_time_days: float = Field(14, gt=0, le=365)
    weight_text: float = Field(0.45, ge=0, le=1)
    weight_distance: float = Field(0.30, ge=0, le=1)
    weight_time: float = Field(0.15, ge=0, le=1)
    weight_category: float = Field(0.10, ge=0, le=1)
    # 0.47 is the TF-IDF threshold chosen on the dev split by scripts/evaluate_matching.py.
    # Other text providers need their own value.
    suggest_threshold: float = Field(0.35, ge=0, le=1)
    same_incident_threshold: float = Field(0.47, ge=0, le=1)

    @model_validator(mode="after")
    def consistent(self):
        # Distance can be missing, so the remaining weights must still be able to score a pair.
        if self.weight_text + self.weight_time + self.weight_category <= 0:
            raise ValueError("At least one of the text, time or category weights must be above 0")
        if self.same_incident_threshold < self.suggest_threshold:
            raise ValueError("same_incident_threshold must not be below suggest_threshold")
        return self


@dataclass(frozen=True)
class Item:
    category_id: int
    category_name: str
    compat_group: str | None
    occurred_at: datetime
    latitude: float | None = None
    longitude: float | None = None
    area: str | None = None


@dataclass(frozen=True)
class MatchResult:
    score: float
    hint: str  # "same_incident" or "related": a suggestion for the analyst, never a decision
    components: list[dict]


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = (math.sin((p2 - p1) / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2)
    return 2 * 6_371_000 * math.asin(min(1, math.sqrt(a)))


def category_score(a: Item, b: Item) -> float:
    if a.category_id == b.category_id:
        return 1.0
    return 0.5 if a.compat_group and a.compat_group == b.compat_group else 0.0


def days_apart(a: Item, b: Item) -> float:
    return abs((a.occurred_at - b.occurred_at).total_seconds()) / 86400


def distance_m(a: Item, b: Item) -> float | None:
    if None in (a.latitude, a.longitude, b.latitude, b.longitude):
        return None
    return haversine_m(a.latitude, a.longitude, b.latitude, b.longitude)


def _norm(value: str | None) -> str:
    return " ".join((value or "").lower().split())


def is_candidate(a: Item, b: Item, cfg: MatchingConfig) -> bool:
    if category_score(a, b) == 0 or days_apart(a, b) > cfg.max_time_days:
        return False
    distance = distance_m(a, b)
    if distance is not None:
        return distance <= cfg.max_distance_m
    # Without coordinates, a shared named area is the only location evidence available.
    return bool(_norm(a.area)) and _norm(a.area) == _norm(b.area)


def score_pair(a: Item, b: Item, text_similarity: float, cfg: MatchingConfig) -> MatchResult | None:
    """Score a pair, or return None when the rules exclude it."""
    if not is_candidate(a, b, cfg):
        return None
    category, days, distance = category_score(a, b), days_apart(a, b), distance_m(a, b)
    parts = [
        ("text", text_similarity, cfg.weight_text,
         f"Descriptions score {text_similarity:.0%} on text similarity"),
        ("time", 1 - days / cfg.max_time_days, cfg.weight_time,
         f"Reported {days:.1f} days apart (limit {cfg.max_time_days:g})"),
        ("category", category, cfg.weight_category,
         f"Same category: {a.category_name}" if category == 1
         else f"Compatible categories: {a.category_name} and {b.category_name}"),
    ]
    if distance is not None:
        parts.insert(1, ("distance", 1 - distance / cfg.max_distance_m, cfg.weight_distance,
                         f"{distance:.0f} m apart (limit {cfg.max_distance_m:g} m)"))
    total = sum(p[2] for p in parts)
    components = [
        {"name": name, "value": round(value, 3), "weight": round(weight / total, 3),
         "contribution": round(value * weight / total, 3), "reason": reason}
        for name, value, weight, reason in parts
    ]
    if distance is None:
        components.append({
            "name": "distance", "value": None, "weight": 0, "contribution": 0,
            "reason": f"Coordinates missing; both name the area {a.area}. "
                      "Distance weight was shared among the other factors"})
    score = round(sum(value * weight for _, value, weight, _ in parts) / total, 3)
    hint = "same_incident" if score >= cfg.same_incident_threshold else "related"
    return MatchResult(score, hint, components)
