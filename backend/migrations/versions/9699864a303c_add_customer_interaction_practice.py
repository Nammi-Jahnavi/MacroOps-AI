
"""create customer interaction practice

Revision ID: 9699864a303c
Revises: a88bb409a392
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "9699864a303c"
down_revision: Union[str, Sequence[str], None] = "a88bb409a392"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "customer_interaction_scenarios",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=150), nullable=False),
        sa.Column("situation", sa.Text(), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("category", sa.String(length=50), nullable=False),
        sa.Column("reference_guidance", sa.Text(), nullable=False),
        sa.Column("difficulty_level", sa.String(length=20), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_customer_interaction_scenarios_category"),
        "customer_interaction_scenarios",
        ["category"],
        unique=False,
    )
    op.create_table(
        "customer_interaction_attempts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("partner_id", sa.Uuid(), nullable=False),
        sa.Column("scenario_id", sa.Uuid(), nullable=False),
        sa.Column("partner_response", sa.Text(), nullable=False),
        sa.Column("ai_feedback", sa.Text(), nullable=False),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["partner_id"], ["delivery_partners.id"]),
        sa.ForeignKeyConstraint(
            ["scenario_id"],
            ["customer_interaction_scenarios.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_customer_interaction_attempts_partner_id"),
        "customer_interaction_attempts",
        ["partner_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_customer_interaction_attempts_scenario_id"),
        "customer_interaction_attempts",
        ["scenario_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_customer_interaction_attempts_scenario_id"),
        table_name="customer_interaction_attempts",
    )
    op.drop_index(
        op.f("ix_customer_interaction_attempts_partner_id"),
        table_name="customer_interaction_attempts",
    )
    op.drop_table("customer_interaction_attempts")
    op.drop_index(
        op.f("ix_customer_interaction_scenarios_category"),
        table_name="customer_interaction_scenarios",
    )
    op.drop_table("customer_interaction_scenarios")
