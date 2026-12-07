"""ORM models. Every business table carries id/org_id/site_id/created_at/created_by/updated_at/deleted_at."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


LEAD_STAGES = ("new", "contacted", "site_visit", "negotiating", "contracting", "won", "lost")
POOL_STATUSES = ("public", "owned")
LOG_ACTIONS = ("claim", "release", "transfer")
RELEASE_REASONS = ("invalid_lead", "demand_deferred", "long_unreachable", "other")
ROLES = ("consultant", "supervisor", "club_manager")


def _in_clause(column: str, values: tuple[str, ...]) -> str:
    literals = ", ".join("'" + v + "'" for v in values)
    return f"{column} IN ({literals})"


class AuditMixin:
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Lead(AuditMixin, Base):
    """Sales lead (opportunity) that can live in the public pool or be owned by one consultant."""

    __tablename__ = "sales_leads"
    __table_args__ = (
        UniqueConstraint("org_id", "lead_no", name="uq_sales_leads_org_lead_no"),
        CheckConstraint(_in_clause("stage", LEAD_STAGES), name="ck_sales_leads_stage"),
        CheckConstraint("pool_status IN ('public', 'owned')", name="ck_sales_leads_pool_status"),
        CheckConstraint(
            "(pool_status = 'public' AND owner_id IS NULL) OR (pool_status = 'owned' AND owner_id IS NOT NULL)",
            name="ck_sales_leads_owner_state",
        ),
        Index("ix_sales_leads_scope", "org_id", "site_id", "pool_status"),
        Index("ix_sales_leads_owner", "owner_id"),
    )

    lead_no: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="demo")
    stage: Mapped[str] = mapped_column(String(32), nullable=False, default="new")
    pool_status: Mapped[str] = mapped_column(String(16), nullable=False, default="public")
    owner_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    team_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    assigned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    registered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    release_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    release_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    recycled_from_owner_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    reclaim_blocked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class LeadOwnerLog(AuditMixin, Base):
    """Immutable ownership history: one row per claim / release / transfer."""

    __tablename__ = "sales_lead_owner_logs"
    __table_args__ = (
        CheckConstraint(_in_clause("action", LOG_ACTIONS), name="ck_sales_lead_owner_logs_action"),
        Index("ix_sales_lead_owner_logs_actor_time", "actor_id", "created_at"),
        Index("ix_sales_lead_owner_logs_lead_time", "lead_id", "created_at"),
    )

    lead_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("sales_leads.id"), nullable=False)
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    actor_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    from_owner_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    to_owner_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    payload: Mapped[dict | None] = mapped_column(JSONB, nullable=True)


class Notification(AuditMixin, Base):
    """Outbox stub for the notification service (no external push in this ticket)."""

    __tablename__ = "sales_notifications"
    __table_args__ = (
        CheckConstraint("status IN ('pending', 'sent', 'failed')", name="ck_sales_notifications_status"),
        Index("ix_sales_notifications_recipient", "recipient_id", "status"),
    )

    recipient_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    channel: Mapped[str] = mapped_column(String(16), nullable=False, default="in_app")
    template: Mapped[str] = mapped_column(String(64), nullable=False)
    payload: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")


class Consultant(AuditMixin, Base):
    """IAM projection (mock for S2-IAM): who may hold leads, in which team."""

    __tablename__ = "sales_consultants"
    __table_args__ = (
        CheckConstraint(_in_clause("role", ROLES), name="ck_sales_consultants_role"),
        CheckConstraint("status IN ('active', 'inactive')", name="ck_sales_consultants_status"),
        Index("ix_sales_consultants_team", "org_id", "team_id", "status"),
    )

    display_name: Mapped[str] = mapped_column(String(80), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="consultant")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    team_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
