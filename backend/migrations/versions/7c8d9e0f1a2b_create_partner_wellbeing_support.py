"""create partner wellbeing support

Revision ID: 7c8d9e0f1a2b
Revises: d4f7a91c2e60
"""

from datetime import datetime, timezone

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "7c8d9e0f1a2b"
down_revision = "d4f7a91c2e60"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "wellbeing_resources",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=150), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("category", sa.String(length=50), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("estimated_reading_time", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_wellbeing_resources_category"),
        "wellbeing_resources",
        ["category"],
        unique=False,
    )

    mood_enum = postgresql.ENUM(
        "GOOD",
        "OKAY",
        "LOW",
        "OVERWHELMED",
        name="wellbeing_mood",
        create_type=False,
    )
    mood_enum.create(op.get_bind(), checkfirst=True)

    op.create_table(
        "partner_wellbeing_check_ins",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("partner_id", sa.Uuid(), nullable=False),
        sa.Column("mood", mood_enum, nullable=False),
        sa.Column("stress_level", sa.Integer(), nullable=False),
        sa.Column("personal_note", sa.Text(), nullable=True),
        sa.Column("ai_guidance", sa.Text(), nullable=False),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "stress_level >= 1 AND stress_level <= 5",
            name="ck_partner_wellbeing_stress_level",
        ),
        sa.ForeignKeyConstraint(["partner_id"], ["delivery_partners.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_partner_wellbeing_check_ins_partner_id"),
        "partner_wellbeing_check_ins",
        ["partner_id"],
        unique=False,
    )

    resources = sa.table(
        "wellbeing_resources",
        sa.column("id", sa.Uuid()),
        sa.column("title", sa.String()),
        sa.column("description", sa.Text()),
        sa.column("category", sa.String()),
        sa.column("content", sa.Text()),
        sa.column("estimated_reading_time", sa.Integer()),
        sa.column("is_active", sa.Boolean()),
        sa.column("created_at", sa.DateTime(timezone=True)),
    )
    now = datetime.now(timezone.utc)

    op.bulk_insert(
        resources,
        [
            {
                "id": "c3000000-0000-4000-8000-000000000001",
                "title": "Quick Stress Relief Techniques",
                "description": "Simple ways to reduce pressure during a demanding shift.",
                "category": "STRESS_RELIEF",
                "content": "If it is safe, stop for a brief pause away from traffic. Relax your shoulders, notice your surroundings, and choose the next small step instead of trying to solve everything at once.",
                "estimated_reading_time": 2,
                "is_active": True,
                "created_at": now,
            },
            {
                "id": "c3000000-0000-4000-8000-000000000002",
                "title": "Simple Breathing Exercises",
                "description": "A practical breathing reset that can be used safely at rest.",
                "category": "BREATHING",
                "content": "While parked safely, breathe in gently for three counts and out for four counts. Repeat for one minute if comfortable. Stop if it feels uncomfortable.",
                "estimated_reading_time": 2,
                "is_active": True,
                "created_at": now,
            },
            {
                "id": "c3000000-0000-4000-8000-000000000003",
                "title": "Managing Pressure During Busy Hours",
                "description": "Ways to handle an overloaded delivery schedule without rushing.",
                "category": "BUSY_HOURS",
                "content": "When the schedule feels intense, prioritize immediate safety and use approved support channels for delays or difficulties. One task at a time and a short rest when safe can help.",
                "estimated_reading_time": 3,
                "is_active": True,
                "created_at": now,
            },
            {
                "id": "c3000000-0000-4000-8000-000000000004",
                "title": "Handling Customer-Related Stress",
                "description": "Practical ways to stay calm during difficult customer interactions.",
                "category": "CUSTOMER_STRESS",
                "content": "Keep your tone calm, listen briefly, and avoid arguing. Use clear and respectful phrases, follow approved procedures, and disengage or seek support if the situation feels unsafe.",
                "estimated_reading_time": 3,
                "is_active": True,
                "created_at": now,
            },
            {
                "id": "c3000000-0000-4000-8000-000000000005",
                "title": "Taking Safe Breaks",
                "description": "Guidance for choosing a safe place to pause.",
                "category": "RECOVERY",
                "content": "Where company procedures allow, take a brief break in a safe, suitable location. Avoid stopping on roads or in places that create risk.",
                "estimated_reading_time": 2,
                "is_active": True,
                "created_at": now,
            },
        ],
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_partner_wellbeing_check_ins_partner_id"),
        table_name="partner_wellbeing_check_ins",
    )
    op.drop_table("partner_wellbeing_check_ins")
    postgresql.ENUM(name="wellbeing_mood").drop(op.get_bind(), checkfirst=True)
    op.drop_index(
        op.f("ix_wellbeing_resources_category"),
        table_name="wellbeing_resources",
    )
    op.drop_table("wellbeing_resources")
