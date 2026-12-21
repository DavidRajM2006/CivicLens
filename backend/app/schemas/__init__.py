from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.models import ClusterStatus, ReportStatus, Role, SuggestionStatus

Text200 = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]
Text100 = Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
ShortName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=160)]
Password = Annotated[str, StringConstraints(min_length=10, max_length=128)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)]
Slug = Annotated[str, StringConstraints(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=50)]
Severity = Annotated[int, Field(ge=1, le=5)]


class Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(max_length=128)


class RegisterIn(BaseModel):
    email: EmailStr
    display_name: Name
    password: Password


class UserCreate(RegisterIn):
    role: Role = Role.citizen


class UserPatch(BaseModel):
    role: Role | None = None
    is_active: bool | None = None


class UserOut(Out):
    id: int
    email: str
    display_name: str
    role: Role
    is_active: bool
    is_demo: bool
    created_at: datetime


class CategoryIn(BaseModel):
    slug: Slug
    name: Name
    asset_type: ShortName
    compat_group: Slug | None = None
    default_severity: Severity = 3


class CategoryPatch(BaseModel):
    name: Name | None = None
    asset_type: ShortName | None = None
    compat_group: Slug | None = None
    default_severity: Severity | None = None
    is_active: bool | None = None


class CategoryOut(Out):
    id: int
    slug: str
    name: str
    asset_type: str
    compat_group: str | None
    default_severity: int
    is_active: bool


class ReportIn(BaseModel):
    category_id: int
    description: Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=2000)]
    location_text: Text200 | None = None
    area: Text100 | None = None
    latitude: float | None = Field(None, ge=-90, le=90)
    longitude: float | None = Field(None, ge=-180, le=180)
    occurred_at: AwareDatetime | None = None

    @field_validator("location_text", "area")
    @classmethod
    def blank_is_none(cls, value):
        return value or None

    @model_validator(mode="after")
    def check(self):
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Give both latitude and longitude, or neither")
        if self.latitude is None and not self.location_text and not self.area:
            raise ValueError("Give an approximate location: an area, a landmark or a map point")
        if self.occurred_at and self.occurred_at > datetime.now(UTC) + timedelta(minutes=5):
            raise ValueError("The time cannot be in the future")
        return self


class ReportPatch(BaseModel):
    status: ReportStatus | None = None
    severity: Severity | None = None
    note: Note | None = None


class ReportOut(BaseModel):
    id: int
    description: str
    category: CategoryOut
    location_text: str | None
    area: str | None
    latitude: float | None
    longitude: float | None
    occurred_at: datetime
    created_at: datetime
    severity: int
    status: ReportStatus
    is_demo: bool
    source: str | None
    reporter_label: str
    is_mine: bool
    cluster_id: int | None = None
    image_ids: list[int] = []


class StatusEventOut(BaseModel):
    from_status: str | None
    to_status: str
    note: str | None
    created_at: datetime
    actor: str


class IncidentSummary(BaseModel):
    id: int
    title: str
    status: ClusterStatus


class ImportOut(Out):
    source: str
    source_url: str | None
    licence: str
    attribution: str | None
    created_at: datetime


class ReportDetail(ReportOut):
    history: list[StatusEventOut]
    incident: IncidentSummary | None
    related: list[ReportOut] = []
    import_info: ImportOut | None = None


class ReportPage(BaseModel):
    items: list[ReportOut]
    total: int
    page: int
    page_size: int


class SuggestionOut(BaseModel):
    id: int
    score: float
    hint: str
    components: list[dict]
    provider: str
    status: SuggestionStatus
    decided_at: datetime | None
    report_a: ReportOut
    report_b: ReportOut


class SuggestionPage(BaseModel):
    items: list[SuggestionOut]
    total: int


class DecisionIn(BaseModel):
    decision: Literal["same_incident", "related", "rejected"]
    note: Note | None = None


class DecisionOut(BaseModel):
    status: SuggestionStatus
    cluster_id: int | None


class ClusterCreate(BaseModel):
    title: Title | None = None
    report_ids: list[int] = Field(min_length=1, max_length=100)


class ClusterPatch(BaseModel):
    title: Title | None = None
    status: ClusterStatus | None = None
    # Send null to clear the override; leave the field out to keep it.
    priority_override: Literal["low", "medium", "high", "urgent"] | None = None
    note: Note | None = None
    apply_to_reports: bool = False


class MemberIn(BaseModel):
    report_id: int


class MergeIn(BaseModel):
    source_cluster_id: int
    note: Note | None = None


class ClusterOut(BaseModel):
    id: int
    title: str
    category: CategoryOut
    status: ClusterStatus
    priority_override: str | None
    report_count: int
    created_at: datetime
    resolved_at: datetime | None
    merged_into_id: int | None
    is_demo: bool


class AuditOut(BaseModel):
    id: int
    created_at: datetime
    actor: str
    action: str
    entity_type: str
    entity_id: str | None
    details: dict


class ClusterDetail(ClusterOut):
    reports: list[ReportOut]
    history: list[StatusEventOut]
    audit: list[AuditOut]
    priority: dict | None
