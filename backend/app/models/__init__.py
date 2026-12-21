"""Database schema. Citizen-submitted text on `Report` is never edited after creation."""
import enum
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention={
        "ix": "ix_%(table_name)s_%(column_0_N_name)s",
        "uq": "uq_%(table_name)s_%(column_0_N_name)s",
        "ck": "ck_%(table_name)s_%(constraint_name)s",
        "fk": "fk_%(table_name)s_%(column_0_name)s",
        "pk": "pk_%(table_name)s",
    })
    type_annotation_map = {datetime: DateTime(timezone=True), dict: JSONB, list: JSONB}


class Role(str, enum.Enum):
    citizen = "citizen"
    analyst = "analyst"
    admin = "admin"


class ReportStatus(str, enum.Enum):
    new = "new"
    under_review = "under_review"
    in_progress = "in_progress"
    resolved = "resolved"


class ClusterStatus(str, enum.Enum):
    open = "open"
    investigating = "investigating"
    resolved = "resolved"


class SuggestionStatus(str, enum.Enum):
    pending = "pending"
    same_incident = "same_incident"
    related = "related"
    rejected = "rejected"


def _enum(cls):
    # Stored as text with a CHECK constraint, so adding a value is an ordinary migration.
    return Enum(cls, native_enum=False, length=20, create_constraint=True,
                name=cls.__name__.lower(), values_callable=lambda e: [m.value for m in e])


class Timestamps:
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


def _user_fk(**kw):
    return mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, **kw)


class User(Timestamps, Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    display_name: Mapped[str] = mapped_column(String(80))
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[Role] = mapped_column(_enum(Role), default=Role.citizen)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)


class Category(Timestamps, Base):
    __tablename__ = "categories"
    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(50), unique=True)
    name: Mapped[str] = mapped_column(String(80))
    asset_type: Mapped[str] = mapped_column(String(50))
    # Different categories sharing a group are "compatible" (e.g. blocked drain and flooding).
    compat_group: Mapped[str | None] = mapped_column(String(50))
    default_severity: Mapped[int] = mapped_column(Integer, default=3)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    __table_args__ = (CheckConstraint("default_severity BETWEEN 1 AND 5", name="severity_range"),)


class ImportBatch(Timestamps, Base):
    __tablename__ = "import_batches"
    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(120))
    source_url: Mapped[str | None] = mapped_column(String(500))
    licence: Mapped[str] = mapped_column(Text)
    attribution: Mapped[str | None] = mapped_column(Text)
    file_name: Mapped[str] = mapped_column(String(255))
    mapping: Mapped[dict]
    rows_imported: Mapped[int] = mapped_column(Integer, default=0)
    rows_skipped: Mapped[int] = mapped_column(Integer, default=0)


class Report(Timestamps, Base):
    __tablename__ = "reports"
    id: Mapped[int] = mapped_column(primary_key=True)
    reporter_id: Mapped[int | None] = _user_fk(index=True)
    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id", ondelete="RESTRICT"))
    description: Mapped[str] = mapped_column(Text)
    location_text: Mapped[str | None] = mapped_column(String(200))
    area: Mapped[str | None] = mapped_column(String(100), index=True)
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    occurred_at: Mapped[datetime] = mapped_column(index=True)
    severity: Mapped[int] = mapped_column(Integer)
    status: Mapped[ReportStatus] = mapped_column(_enum(ReportStatus), default=ReportStatus.new, index=True)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    import_batch_id: Mapped[int | None] = mapped_column(
        ForeignKey("import_batches.id", ondelete="RESTRICT"), index=True)
    source: Mapped[str | None] = mapped_column(String(120))
    external_id: Mapped[str | None] = mapped_column(String(120))

    category: Mapped[Category] = relationship(lazy="joined")
    images: Mapped[list["ReportImage"]] = relationship(cascade="all, delete-orphan", passive_deletes=True)
    __table_args__ = (
        CheckConstraint("severity BETWEEN 1 AND 5", name="severity_range"),
        CheckConstraint("latitude BETWEEN -90 AND 90", name="latitude_range"),
        CheckConstraint("longitude BETWEEN -180 AND 180", name="longitude_range"),
        CheckConstraint("(latitude IS NULL) = (longitude IS NULL)", name="coordinates_paired"),
        UniqueConstraint("source", "external_id"),
        Index("ix_reports_category_time", "category_id", "occurred_at"),
        Index("ix_reports_lat_lon", "latitude", "longitude"),
    )


class ReportImage(Timestamps, Base):
    __tablename__ = "report_images"
    id: Mapped[int] = mapped_column(primary_key=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("reports.id", ondelete="CASCADE"), index=True)
    stored_name: Mapped[str] = mapped_column(String(60), unique=True)
    content_type: Mapped[str] = mapped_column(String(30))
    size_bytes: Mapped[int] = mapped_column(Integer)


class IncidentCluster(Timestamps, Base):
    __tablename__ = "incident_clusters"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(160))
    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id", ondelete="RESTRICT"), index=True)
    status: Mapped[ClusterStatus] = mapped_column(_enum(ClusterStatus), default=ClusterStatus.open, index=True)
    priority_override: Mapped[str | None] = mapped_column(String(10))
    resolved_at: Mapped[datetime | None]
    merged_into_id: Mapped[int | None] = mapped_column(
        ForeignKey("incident_clusters.id", ondelete="SET NULL"))
    created_by: Mapped[int | None] = _user_fk()
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)

    category: Mapped[Category] = relationship(lazy="joined")
    __table_args__ = (
        CheckConstraint("priority_override IN ('low','medium','high','urgent')", name="priority_values"),
    )


class ClusterMembership(Timestamps, Base):
    """Removal sets `removed_at`; the row stays as history."""
    __tablename__ = "cluster_memberships"
    id: Mapped[int] = mapped_column(primary_key=True)
    cluster_id: Mapped[int] = mapped_column(ForeignKey("incident_clusters.id", ondelete="CASCADE"), index=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("reports.id", ondelete="CASCADE"), index=True)
    added_by: Mapped[int | None] = _user_fk()
    removed_at: Mapped[datetime | None]
    __table_args__ = (
        Index("uq_cluster_memberships_active_report", "report_id", unique=True,
              postgresql_where=text("removed_at IS NULL")),
    )


class DuplicateSuggestion(Timestamps, Base):
    __tablename__ = "duplicate_suggestions"
    id: Mapped[int] = mapped_column(primary_key=True)
    report_a_id: Mapped[int] = mapped_column(ForeignKey("reports.id", ondelete="CASCADE"))
    report_b_id: Mapped[int] = mapped_column(ForeignKey("reports.id", ondelete="CASCADE"), index=True)
    score: Mapped[float] = mapped_column(Float)
    hint: Mapped[str] = mapped_column(String(20))
    components: Mapped[list]
    provider: Mapped[str] = mapped_column(String(80))
    status: Mapped[SuggestionStatus] = mapped_column(_enum(SuggestionStatus), default=SuggestionStatus.pending)
    decided_by: Mapped[int | None] = _user_fk()
    decided_at: Mapped[datetime | None]
    __table_args__ = (
        UniqueConstraint("report_a_id", "report_b_id"),
        CheckConstraint("report_a_id < report_b_id", name="ordered_pair"),
        Index("ix_duplicate_suggestions_queue", "status", "score"),
    )


class ReportLink(Timestamps, Base):
    """Two reports about the same general problem but not the same incident."""
    __tablename__ = "report_links"
    id: Mapped[int] = mapped_column(primary_key=True)
    report_a_id: Mapped[int] = mapped_column(ForeignKey("reports.id", ondelete="CASCADE"))
    report_b_id: Mapped[int] = mapped_column(ForeignKey("reports.id", ondelete="CASCADE"), index=True)
    created_by: Mapped[int | None] = _user_fk()
    __table_args__ = (
        UniqueConstraint("report_a_id", "report_b_id"),
        CheckConstraint("report_a_id < report_b_id", name="ordered_pair"),
    )


class StatusEvent(Timestamps, Base):
    __tablename__ = "status_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    report_id: Mapped[int | None] = mapped_column(ForeignKey("reports.id", ondelete="CASCADE"), index=True)
    cluster_id: Mapped[int | None] = mapped_column(
        ForeignKey("incident_clusters.id", ondelete="CASCADE"), index=True)
    from_status: Mapped[str | None] = mapped_column(String(20))
    to_status: Mapped[str] = mapped_column(String(20))
    note: Mapped[str | None] = mapped_column(Text)
    actor_id: Mapped[int | None] = _user_fk()
    __table_args__ = (
        CheckConstraint("(report_id IS NULL) <> (cluster_id IS NULL)", name="one_subject"),
    )


class AnalystAction(Timestamps, Base):
    """Analyst decisions, tied to the records they concern. Drives time-to-triage."""
    __tablename__ = "analyst_actions"
    id: Mapped[int] = mapped_column(primary_key=True)
    analyst_id: Mapped[int | None] = _user_fk(index=True)
    action: Mapped[str] = mapped_column(String(50))
    report_id: Mapped[int | None] = mapped_column(ForeignKey("reports.id", ondelete="CASCADE"), index=True)
    cluster_id: Mapped[int | None] = mapped_column(
        ForeignKey("incident_clusters.id", ondelete="CASCADE"), index=True)
    suggestion_id: Mapped[int | None] = mapped_column(
        ForeignKey("duplicate_suggestions.id", ondelete="CASCADE"))
    note: Mapped[str | None] = mapped_column(Text)


class AuditLog(Timestamps, Base):
    """Append-only. Entity ids are plain values so entries outlive what they describe."""
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    actor_id: Mapped[int | None] = _user_fk(index=True)
    action: Mapped[str] = mapped_column(String(60), index=True)
    entity_type: Mapped[str] = mapped_column(String(40))
    entity_id: Mapped[str | None] = mapped_column(String(40))
    details: Mapped[dict]
    __table_args__ = (Index("ix_audit_logs_entity", "entity_type", "entity_id"),
                      Index("ix_audit_logs_created_at", "created_at"))


class AppSetting(Timestamps, Base):
    __tablename__ = "app_settings"
    key: Mapped[str] = mapped_column(String(40), primary_key=True)
    value: Mapped[dict]
    updated_by: Mapped[int | None] = _user_fk()
