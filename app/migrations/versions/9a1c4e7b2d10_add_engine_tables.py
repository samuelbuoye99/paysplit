"""add split runs, notifications, audit logs, password resets

Revision ID: 9a1c4e7b2d10
Revises: 5c8af1bd2448
"""
from collections.abc import Sequence
from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = "9a1c4e7b2d10"
down_revision: Union[str, Sequence[str], None] = "5c8af1bd2448"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Paystack returns the same recipient_code for the same bank account,
    # so two users paying the same person must be allowed.
    op.drop_constraint(
        "beneficiaries_recipient_code_key", "beneficiaries", type_="unique"
    )

    op.create_table(
        "split_runs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("cycle_key", sa.String(150), nullable=False),
        sa.Column("trigger", sa.String(20), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("total_amount", sa.Integer(), nullable=False),
        sa.Column("allocated_amount", sa.Integer(), nullable=False),
        sa.Column("retained_amount", sa.Integer(), nullable=False),
        sa.Column("notes", sa.String(1000), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "cycle_key", name="uq_split_run_user_cycle"),
        sa.CheckConstraint("trigger IN ('deposit', 'scheduled', 'manual')", name="ck_split_run_trigger"),
        sa.CheckConstraint("status IN ('completed', 'completed_with_issues')", name="ck_split_run_status"),
    )
    op.create_index("ix_split_runs_user_id", "split_runs", ["user_id"])

    op.add_column("transactions", sa.Column("split_run_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_transactions_split_run", "transactions", "split_runs",
        ["split_run_id"], ["id"], ondelete="SET NULL",
    )
    op.create_index("ix_transactions_split_run_id", "transactions", ["split_run_id"])

    op.create_table(
        "notifications",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("event_type", sa.String(50), nullable=False),
        sa.Column("title", sa.String(150), nullable=False),
        sa.Column("message", sa.String(500), nullable=False),
        sa.Column("is_read", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_notifications_user_id", "notifications", ["user_id"])
    op.create_index("ix_notification_user_created", "notifications", ["user_id", "created_at"])

    op.create_table(
        "audit_logs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("action", sa.String(80), nullable=False),
        sa.Column("entity_type", sa.String(50), nullable=True),
        sa.Column("entity_id", sa.String(64), nullable=True),
        sa.Column("ip_address", sa.String(64), nullable=True),
        sa.Column("details", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_audit_logs_action", "audit_logs", ["action"])
    op.create_index("ix_audit_user_created", "audit_logs", ["user_id", "created_at"])

    op.create_table(
        "password_reset_tokens",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_password_reset_tokens_user_id", "password_reset_tokens", ["user_id"])


def downgrade() -> None:
    op.create_unique_constraint(
        "beneficiaries_recipient_code_key", "beneficiaries", ["recipient_code"]
    )
    op.drop_table("password_reset_tokens")
    op.drop_table("audit_logs")
    op.drop_table("notifications")
    op.drop_index("ix_transactions_split_run_id", table_name="transactions")
    op.drop_constraint("fk_transactions_split_run", "transactions", type_="foreignkey")
    op.drop_column("transactions", "split_run_id")
    op.drop_table("split_runs")
