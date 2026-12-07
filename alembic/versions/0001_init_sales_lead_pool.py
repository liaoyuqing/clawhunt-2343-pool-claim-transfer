"""init sales lead pool tables

Revision ID: 0001_init_sales_lead_pool
Revises:
Create Date: 2026-12-07
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001_init_sales_lead_pool"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sales_consultants",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("display_name", sa.String(80), nullable=False),
        sa.Column("role", sa.String(32), nullable=False, server_default="consultant"),
        sa.Column("status", sa.String(16), nullable=False, server_default="active"),
        sa.Column("team_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.CheckConstraint(
            "role IN ('consultant', 'supervisor', 'club_manager')", name="ck_sales_consultants_role"
        ),
        sa.CheckConstraint("status IN ('active', 'inactive')", name="ck_sales_consultants_status"),
    )
    op.create_index("ix_sales_consultants_team", "sales_consultants", ["org_id", "team_id", "status"])

    op.create_table(
        "sales_leads",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("lead_no", sa.String(64), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("source", sa.String(32), nullable=False, server_default="demo"),
        sa.Column("stage", sa.String(32), nullable=False, server_default="new"),
        sa.Column("pool_status", sa.String(16), nullable=False, server_default="public"),
        sa.Column("owner_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("team_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("assigned_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("registered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("release_reason", sa.String(32), nullable=True),
        sa.Column("release_note", sa.Text(), nullable=True),
        sa.Column("recycled_from_owner_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("reclaim_blocked_until", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "stage IN ('new', 'contacted', 'site_visit', 'negotiating', 'contracting', 'won', 'lost')",
            name="ck_sales_leads_stage",
        ),
        sa.CheckConstraint("pool_status IN ('public', 'owned')", name="ck_sales_leads_pool_status"),
        sa.CheckConstraint(
            "(pool_status = 'public' AND owner_id IS NULL) OR (pool_status = 'owned' AND owner_id IS NOT NULL)",
            name="ck_sales_leads_owner_state",
        ),
        sa.UniqueConstraint("org_id", "lead_no", name="uq_sales_leads_org_lead_no"),
    )
    op.create_index("ix_sales_leads_scope", "sales_leads", ["org_id", "site_id", "pool_status"])
    op.create_index("ix_sales_leads_owner", "sales_leads", ["owner_id"])

    op.create_table(
        "sales_lead_owner_logs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("lead_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("sales_leads.id"), nullable=False),
        sa.Column("action", sa.String(16), nullable=False),
        sa.Column("actor_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("from_owner_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("to_owner_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("reason", sa.String(32), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("payload", postgresql.JSONB(), nullable=True),
        sa.CheckConstraint(
            "action IN ('claim', 'release', 'transfer')", name="ck_sales_lead_owner_logs_action"
        ),
    )
    op.create_index(
        "ix_sales_lead_owner_logs_actor_time", "sales_lead_owner_logs", ["actor_id", "created_at"]
    )
    op.create_index("ix_sales_lead_owner_logs_lead_time", "sales_lead_owner_logs", ["lead_id", "created_at"])

    op.create_table(
        "sales_notifications",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("recipient_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("channel", sa.String(16), nullable=False, server_default="in_app"),
        sa.Column("template", sa.String(64), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.CheckConstraint(
            "status IN ('pending', 'sent', 'failed')", name="ck_sales_notifications_status"
        ),
    )
    op.create_index("ix_sales_notifications_recipient", "sales_notifications", ["recipient_id", "status"])


def downgrade() -> None:
    op.drop_index("ix_sales_notifications_recipient", table_name="sales_notifications")
    op.drop_table("sales_notifications")
    op.drop_index("ix_sales_lead_owner_logs_lead_time", table_name="sales_lead_owner_logs")
    op.drop_index("ix_sales_lead_owner_logs_actor_time", table_name="sales_lead_owner_logs")
    op.drop_table("sales_lead_owner_logs")
    op.drop_index("ix_sales_leads_owner", table_name="sales_leads")
    op.drop_index("ix_sales_leads_scope", table_name="sales_leads")
    op.drop_table("sales_leads")
    op.drop_index("ix_sales_consultants_team", table_name="sales_consultants")
    op.drop_table("sales_consultants")
