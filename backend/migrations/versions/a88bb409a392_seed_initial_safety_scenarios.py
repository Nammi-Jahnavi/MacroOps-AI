"""seed initial safety scenarios"""

from datetime import datetime, timezone

from alembic import op
import sqlalchemy as sa


revision = "a88bb409a392"
down_revision = "903ba58a1cbd"
branch_labels = None
depends_on = None


def upgrade() -> None:
    scenarios = sa.table(
        "safety_scenarios",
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
                "id": "a1000000-0000-4000-8000-000000000001",
                "title": "Riding Safely During Heavy Rain",
                "situation": (
                    "You are delivering an order during heavy rain. "
                    "The road is slippery, visibility is poor, and "
                    "vehicles ahead are braking suddenly."
                ),
                "question": (
                    "What steps would you take to complete the delivery safely?"
                ),
                "category": "ROAD_SAFETY",
                "reference_guidance": (
                    "Reduce speed, maintain a safe distance, avoid sudden "
                    "braking or sharp turns, use appropriate visibility "
                    "measures, and stop at a safe location if conditions "
                    "become too dangerous to continue."
                ),
                "difficulty_level": "BEGINNER",
                "is_active": True,
                "created_at": datetime.now(timezone.utc),
            },
            {
                "id": "a1000000-0000-4000-8000-000000000002",
                "title": "Unfamiliar Delivery Location at Night",
                "situation": (
                    "A customer asks you to deliver an order to an unfamiliar "
                    "and poorly lit location late at night. You feel unsafe "
                    "about entering the area."
                ),
                "question": (
                    "How would you handle the delivery while prioritizing "
                    "your personal safety?"
                ),
                "category": "PERSONAL_SAFETY",
                "reference_guidance": (
                    "Do not enter a location where you feel unsafe. Stay in "
                    "a well-lit public area, contact the customer through "
                    "approved communication channels, and seek assistance "
                    "from the appropriate delivery support team. Follow "
                    "applicable safety procedures."
                ),
                "difficulty_level": "INTERMEDIATE",
                "is_active": True,
                "created_at": datetime.now(timezone.utc),
            },
            {
                "id": "a1000000-0000-4000-8000-000000000003",
                "title": "Unexpected Road Hazard",
                "situation": (
                    "While riding to a delivery location, you notice a large "
                    "obstacle on the road. A vehicle behind you is approaching "
                    "quickly, and there is limited space to move."
                ),
                "question": (
                    "What would you do to avoid an accident?"
                ),
                "category": "ROAD_SAFETY",
                "reference_guidance": (
                    "Stay alert, avoid sudden swerving, maintain control of "
                    "the vehicle, slow down safely when possible, and keep "
                    "a safe distance. Do not attempt a risky maneuver. Stop "
                    "in a safe place if necessary."
                ),
                "difficulty_level": "INTERMEDIATE",
                "is_active": True,
                "created_at": datetime.now(timezone.utc),
            },
        ],
    )


def downgrade() -> None:
    op.execute(
        sa.text(
            """
            DELETE FROM safety_scenarios
            WHERE id IN (
                'a1000000-0000-4000-8000-000000000001',
                'a1000000-0000-4000-8000-000000000002',
                'a1000000-0000-4000-8000-000000000003'
            )
            """
        )
    )