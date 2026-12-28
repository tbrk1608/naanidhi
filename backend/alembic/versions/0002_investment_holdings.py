"""Add investment_holdings table for Fidelity positions and portfolio tracking.

Revision ID: 0002_investment_holdings
Revises: 0001_initial_schema
Create Date: 2026-12-28
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0002_investment_holdings"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "investment_holdings",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("account_id", sa.Uuid(), sa.ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("import_batch_id", sa.Uuid(), sa.ForeignKey("import_batches.id", ondelete="SET NULL"), nullable=True),
        sa.Column("snapshot_date", sa.Date(), nullable=False),
        sa.Column("symbol", sa.String(length=32), nullable=False),
        sa.Column("description", sa.String(length=200), nullable=False, server_default=""),
        sa.Column("quantity", sa.Numeric(18, 6), nullable=True),
        sa.Column("last_price", sa.Numeric(14, 4), nullable=True),
        sa.Column("current_value", sa.Numeric(14, 2), nullable=False),
        sa.Column("cost_basis", sa.Numeric(14, 2), nullable=True),
        sa.Column("total_gain_loss", sa.Numeric(14, 2), nullable=True),
        sa.Column("total_gain_loss_pct", sa.Numeric(10, 2), nullable=True),
        sa.Column("asset_class", sa.String(length=40), nullable=False, server_default="Equity / ETF"),
        sa.Column("currency", sa.String(length=3), nullable=False, server_default="USD"),
        sa.Column("source", sa.String(length=24), nullable=False, server_default="statement"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("account_id", "snapshot_date", "symbol", name="uq_holding_account_date_symbol"),
    )
    op.create_index("ix_investment_holdings_account_id", "investment_holdings", ["account_id"])
    op.create_index("ix_investment_holdings_import_batch_id", "investment_holdings", ["import_batch_id"])
    op.create_index("ix_investment_holdings_snapshot_date", "investment_holdings", ["snapshot_date"])


def downgrade() -> None:
    op.drop_index("ix_investment_holdings_snapshot_date", table_name="investment_holdings")
    op.drop_index("ix_investment_holdings_import_batch_id", table_name="investment_holdings")
    op.drop_index("ix_investment_holdings_account_id", table_name="investment_holdings")
    op.drop_table("investment_holdings")
