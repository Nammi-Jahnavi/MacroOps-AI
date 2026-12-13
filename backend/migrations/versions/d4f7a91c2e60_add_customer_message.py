"""add customer message to interaction scenarios

Revision ID: d4f7a91c2e60
Revises: c2e1dba3ba51
"""

from alembic import op
import sqlalchemy as sa


revision = "d4f7a91c2e60"
down_revision = "c2e1dba3ba51"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "customer_interaction_scenarios",
        sa.Column("customer_message", sa.Text(), nullable=True),
    )

    op.execute(
        sa.text(
            """
            UPDATE customer_interaction_scenarios
            SET customer_message = CASE
                WHEN id = 'b2000000-0000-4000-8000-000000000001'
                    THEN 'I have been waiting for a long time. Why is my order late?'
                WHEN id = 'b2000000-0000-4000-8000-000000000002'
                    THEN 'My order is missing an item. I want you to bring it right now.'
                WHEN id = 'b2000000-0000-4000-8000-000000000003'
                    THEN 'This is unacceptable! You people never do your job. Fix this immediately!'
                ELSE 'I have a concern about my delivery. Can you please help me?'
            END
            """
        )
    )

    op.alter_column(
        "customer_interaction_scenarios",
        "customer_message",
        existing_type=sa.Text(),
        nullable=False,
    )


def downgrade() -> None:
    op.drop_column("customer_interaction_scenarios", "customer_message")
