"""R-138 plans: usage_ledger, plan_subscriptions, payment_transactions.

Revision ID: 091_r138_plans_usage_payments
Revises: 090_i7_user_attachments

ADDITIVE ONLY: three new tables + indexes. No existing table or column is touched; downgrade drops only these tables.
Metering and enforcement stay OFF until SEDI_USAGE_METERING_ENABLED / SEDI_ENTITLEMENT_ENFORCE_ENABLED are set.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "091_r138_plans_usage_payments"
down_revision: Union[str, None] = "090_i7_user_attachments"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "usage_ledger",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("weight", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("tokens_in", sa.Integer(), nullable=True),
        sa.Column("tokens_out", sa.Integer(), nullable=True),
        sa.Column("cost_micro", sa.Integer(), nullable=True),
        sa.Column("model", sa.String(48), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_usage_ledger_id", "usage_ledger", ["id"])
    op.create_index("ix_usage_ledger_user_day", "usage_ledger", ["user_id", "day"])

    op.create_table(
        "plan_subscriptions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("plan", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="active"),
        sa.Column("period_start", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("period_end", sa.DateTime(), nullable=True),
        sa.Column("provider", sa.String(24), nullable=False, server_default="manual"),
        sa.Column("provider_ref", sa.String(96), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_plan_subscriptions_id", "plan_subscriptions", ["id"])
    op.create_index("ix_plan_subscriptions_user_status", "plan_subscriptions", ["user_id", "status"])

    op.create_table(
        "payment_transactions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("plan", sa.String(16), nullable=False),
        sa.Column("period", sa.String(16), nullable=False),
        sa.Column("amount_rial", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(8), nullable=False, server_default="IRR"),
        sa.Column("provider", sa.String(24), nullable=False),
        sa.Column("provider_ref", sa.String(96), nullable=True),
        sa.Column("idempotency_key", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="created"),
        sa.Column("meta_json", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("paid_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("idempotency_key", name="uq_payment_transactions_idem"),
    )
    op.create_index("ix_payment_transactions_id", "payment_transactions", ["id"])
    op.create_index("ix_payment_transactions_user_created", "payment_transactions", ["user_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_payment_transactions_user_created", table_name="payment_transactions")
    op.drop_index("ix_payment_transactions_id", table_name="payment_transactions")
    op.drop_table("payment_transactions")
    op.drop_index("ix_plan_subscriptions_user_status", table_name="plan_subscriptions")
    op.drop_index("ix_plan_subscriptions_id", table_name="plan_subscriptions")
    op.drop_table("plan_subscriptions")
    op.drop_index("ix_usage_ledger_user_day", table_name="usage_ledger")
    op.drop_index("ix_usage_ledger_id", table_name="usage_ledger")
    op.drop_table("usage_ledger")
