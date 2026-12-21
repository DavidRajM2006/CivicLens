"""Explainable triage score. A configurable sorting aid, not a measure of human harm."""
from pydantic import BaseModel, Field, model_validator


class PriorityConfig(BaseModel):
    weight_severity: float = Field(0.40, ge=0, le=1)
    weight_age: float = Field(0.15, ge=0, le=1)
    weight_reporters: float = Field(0.25, ge=0, le=1)
    weight_recurrence: float = Field(0.20, ge=0, le=1)
    age_cap_days: float = Field(30, gt=0, le=3650)
    reporters_cap: int = Field(5, ge=2, le=1000)
    recurrence_cap: int = Field(4, ge=1, le=1000)
    recurrence_radius_m: float = Field(250, gt=0, le=5000)
    recurrence_window_days: float = Field(180, gt=0, le=3650)

    @model_validator(mode="after")
    def has_weight(self):
        if self.weight_severity + self.weight_age + self.weight_reporters + self.weight_recurrence <= 0:
            raise ValueError("At least one priority weight must be above 0")
        return self


BANDS = ((75, "urgent"), (50, "high"), (25, "medium"), (0, "low"))


def score_priority(severity: int, age_days: float, reporters: int, recurrence: int,
                   cfg: PriorityConfig) -> dict:
    parts = [
        ("severity", (severity - 1) / 4, cfg.weight_severity, f"Highest severity is {severity} of 5"),
        ("age", min(age_days / cfg.age_cap_days, 1), cfg.weight_age,
         f"Oldest report is {age_days:.0f} days old"),
        ("reporters", min((reporters - 1) / (cfg.reporters_cap - 1), 1), cfg.weight_reporters,
         f"{reporters} independent reporter{'' if reporters == 1 else 's'}"),
        ("recurrence", min(recurrence / cfg.recurrence_cap, 1), cfg.weight_recurrence,
         f"{recurrence} other incident{'' if recurrence == 1 else 's'} of this category nearby "
         f"within {cfg.recurrence_window_days:g} days, or linked as related"),
    ]
    total = sum(p[2] for p in parts)
    score = round(100 * sum(value * weight for _, value, weight, _ in parts) / total, 1)
    return {
        "score": score,
        "band": next(name for floor, name in BANDS if score >= floor),
        "components": [
            {"name": name, "value": round(value, 3), "weight": round(weight / total, 3),
             "contribution": round(100 * value * weight / total, 1), "reason": reason}
            for name, value, weight, reason in parts
        ],
    }
