
"""seed customer interaction scenarios"""

from datetime import datetime, timezone

from alembic import op
import sqlalchemy as sa


revision = "c2e1dba3ba51"
down_revision = "9699864a303c"
branch_labels = None
depends_on = None


def upgrade() -> None:
    scenarios = sa.table(
        "customer_interaction_scenarios",
        sa.column("id", sa.Uuid()),
        sa.column("title", sa.String(150)),
        sa.column("situation", sa.Text()),
        sa.column("question", sa.Text()),
        sa.column("category", sa.String(50)),
        sa.column("reference_guidance", sa.Text()),
        sa.column("difficulty_level", sa.String(20)),
        sa.column("is_active", sa.Boolean()),
        sa.column("created_at", sa.DateTime(timezone=True)),
    )

    op.bulk_insert(
        scenarios,
        [
            {
                "id": "b2000000-0000-4000-8000-000000000001",
                "title": "Handling an Angry Customer During a Delay",
                "situation": (
                    "You arrive later than the expected delivery time. "
                    "The customer is upset and says they have been waiting "
                    "too long. They begin speaking angrily to you."
                ),
                "question": (
                    "How would you respond calmly and handle the customer's "
                    "complaint professionally?"
                ),
                "category": "DELAYED_DELIVERY",
                "reference_guidance": (
                    "Listen without interrupting. Acknowledge the customer's "
                    "frustration and apologize for the inconvenience. "
                    "Explain only the information you know to be accurate. "
                    "Do not blame others or promise an exact resolution "
                    "time unless confirmed. Contact the appropriate support "
                    "team if further assistance is needed."
                ),
                "difficulty_level": "BEGINNER",
                "is_active": True,
                "created_at": datetime.now(timezone.utc),
            },
            {
                "id": "b2000000-0000-4000-8000-000000000002",
                "title": "Responding to a Missing Item Complaint",
                "situation": (
                    "A customer receives their order and says that one "
                    "of the items is missing. They are frustrated and "
                    "demand that you immediately provide the missing item."
                ),
                "question": (
                    "What would you say and how would you handle the complaint?"
                ),
                "category": "CUSTOMER_COMPLAINT",
                "reference_guidance": (
                    "Listen carefully and acknowledge the customer's concern. "
                    "Remain polite and avoid arguing. Do not claim that the "
                    "item was packed or promise a replacement or refund "
                    "without confirmation. Explain that you will contact "
                    "the appropriate support team or follow the approved "
                    "complaint process."
                ),
                "difficulty_level": "INTERMEDIATE",
                "is_active": True,
                "created_at": datetime.now(timezone.utc),
            },
            {
                "id": "b2000000-0000-4000-8000-000000000003",
                "title": "Handling an Aggressive Customer",
                "situation": (
                    "During a delivery, a customer becomes verbally "
                    "aggressive and starts shouting at you. They refuse "
                    "to listen to your explanation."
                ),
                "question": (
                    "How would you manage the interaction while maintaining "
                    "professionalism and personal safety?"
                ),
                "category": "DIFFICULT_CUSTOMER",
                "reference_guidance": (
                    "Remain calm and avoid responding aggressively. Use "
                    "respectful, brief communication. Do not argue, threaten "
                    "or physically confront the customer. If the situation "
                    "feels unsafe, disengage and move to a safe location "
                    "when possible. Contact the appropriate support team "
                    "or emergency services if there is an immediate threat."
                ),
                "difficulty_level": "ADVANCED",
                "is_active": True,
                "created_at": datetime.now(timezone.utc),
            },
        ],
    )


def downgrade() -> None:
    op.execute(
        sa.text(
            """
            DELETE FROM customer_interaction_scenarios
            WHERE id IN (
                'b2000000-0000-4000-8000-000000000001',
                'b2000000-0000-4000-8000-000000000002',
                'b2000000-0000-4000-8000-000000000003'
            )
            """
        )
    )
