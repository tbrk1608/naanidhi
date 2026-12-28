"""Add parent_id to categories for subcategory hierarchy.

Revision ID: 0003_category_subcategories
Revises: 0002_investment_holdings
Create Date: 2026-12-28
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0003_category_subcategories"
down_revision = "0002_investment_holdings"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("categories", sa.Column("parent_id", sa.Uuid(), nullable=True))
    op.create_index("ix_categories_parent_id", "categories", ["parent_id"])
    op.create_foreign_key(
        "fk_categories_parent_id",
        "categories",
        "categories",
        ["parent_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint("fk_categories_parent_id", "categories", type_="foreignkey")
    op.drop_index("ix_categories_parent_id", table_name="categories")
    op.drop_column("categories", "parent_id")
