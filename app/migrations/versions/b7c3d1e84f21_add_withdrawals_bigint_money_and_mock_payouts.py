"""withdrawals, sandbox payouts, and 64-bit money columns

Revision ID: b7c3d1e84f21
Revises: 9a1c4e7b2d10

Three changes:

1. ``transactions.transaction_type`` gains ``withdrawal`` (money going back
   out to the user's own bank account).
2. ``mock_payouts`` records payouts made by the sandbox payments simulator
   (only used when ``PAYMENTS_PROVIDER=mock``).
3. Money columns move from INTEGER to BIGINT. Amounts are kobo, so a 32-bit
   column overflowed at about 21 million NGN; a single large salary or a
   treasury balance can exceed that. The 2,147,483,647 ceiling is removed
   without changing how the application stores money (still integer kobo).
"""
from collections.abc import Sequence
from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = "b7c3d1e84f21"
down_revision: Union[str, Sequence[str], None] = "9a1c4e7b2d10"
branch_labels = None
depends_on = None

_MONEY_COLUMNS = [
    ("transactions", "amount"),
    ("ledger_entries", "amount"),
    ("split_runs", "total_amount"),
    ("split_runs", "allocated_amount"),
    ("split_runs", "retained_amount"),
    ("savings", "target_amount"),
    ("savings", "current_amount"),
    ("split_rules", "amount"),
]

_TYPE_CHECK = (
    "transaction_type IN ('salary_deposit', 'split_allocation', "
    "'beneficiary_transfer', 'savings_deposit', 'withdrawal', 'refund')"
)

_OLD_TYPE_CHECK = (
    "transaction_type IN ('salary_deposit', 'split_allocation', "
    "'beneficiary_transfer', 'savings_deposit', 'refund')"
)


def upgrade() -> None:
    op.drop_constraint("ck_transaction_type", "transactions", type_="check")
    op.create_check_constraint(
        "ck_transaction_type", "transactions", _TYPE_CHECK
    )

    for table, column in _MONEY_COLUMNS:
        op.alter_column(
            table, column, type_=sa.BigInteger(), existing_nullable=False
        )

    op.create_table(
        "mock_payouts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("reference", sa.String(100), nullable=False),
        sa.Column("recipient_code", sa.String(100), nullable=False),
        sa.Column("amount", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_mock_payouts_reference", "mock_payouts", ["reference"], unique=True
    )


def downgrade() -> None:
    op.drop_index("ix_mock_payouts_reference", table_name="mock_payouts")
    op.drop_table("mock_payouts")

    for table, column in _MONEY_COLUMNS:
        op.alter_column(
            table, column, type_=sa.Integer(), existing_nullable=False
        )

    op.drop_constraint("ck_transaction_type", "transactions", type_="check")
    op.create_check_constraint(
        "ck_transaction_type", "transactions", _OLD_TYPE_CHECK
    )
