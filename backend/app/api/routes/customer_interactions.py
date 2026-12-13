from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.api.write_access import require_write_access
from app.models.delivery_partner import DeliveryPartner
from app.models.customer_interaction import (
    CustomerInteractionScenario,
    CustomerInteractionAttempt,
)
from app.services.gemini_service import generate_response


router = APIRouter(
    prefix="/api/customer-interactions",
    tags=["Partner Learning & Wellbeing"],
)


class CustomerInteractionAttemptCreate(BaseModel):
    partner_id: UUID
    response: str = Field(min_length=5, max_length=3000)

    @field_validator("response")
    @classmethod
    def validate_response(cls, value: str) -> str:
        value = value.strip()

        if len(value) < 5:
            raise ValueError("Please provide a meaningful response.")

        return value


def scenario_response(scenario: CustomerInteractionScenario) -> dict:
    return {
        "scenario_id": str(scenario.id),
        "title": scenario.title,
        "situation": scenario.situation,
        "customer_message": scenario.customer_message,
        "question": scenario.question,
        "category": scenario.category,
        "difficulty_level": scenario.difficulty_level,
    }


def evaluate_customer_response(
    scenario: CustomerInteractionScenario,
    partner_response: str,
) -> str:

    prompt = f"""
You are an AI communication coach helping last-mile delivery partners
handle difficult customer interactions professionally.

SCENARIO:
{scenario.title}

SITUATION:
{scenario.situation}

CUSTOMER'S MESSAGE:
{scenario.customer_message}

TASK:
{scenario.question}

EXPECTED GUIDANCE:
{scenario.reference_guidance}

PARTNER'S RESPONSE:
{partner_response}

Evaluate the partner's response using the scenario and expected guidance.

Consider:
- Empathy: Did the partner acknowledge the customer's concern?
- Professionalism: Was the response respectful and calm?
- Clarity: Did the partner communicate clearly?
- Problem-solving: Did the partner offer an appropriate next step?
- Boundaries: Did the partner avoid making promises or claims
  they cannot guarantee?

Instructions:
- Identify what the partner handled well.
- Explain what could be improved.
- Suggest a more effective response.
- Do not reward rude, argumentative, misleading, or dishonest replies.
- Do not encourage the partner to accept abuse or unsafe situations.
- Do not invent company policies, refunds, delivery guarantees,
  or actions outside the partner's control.
- If the response is already good, acknowledge that.
- Use simple, practical and encouraging language.
- Keep feedback concise.

Use exactly these three headings:

What you did well:
What could be improved:
A better response:

Return only the feedback.
"""

    try:
        feedback = generate_response(prompt)

        if not feedback or not feedback.strip():
            raise ValueError("Empty Gemini response.")

        return feedback.strip()

    except Exception:
        raise HTTPException(
            status_code=503,
            detail="AI feedback is temporarily unavailable. Please try again.",
        )


# Get all active customer interaction scenarios
@router.get("/")
def get_customer_interaction_scenarios(
    db: Session = Depends(get_db),
):
    scenarios = db.scalars(
        select(CustomerInteractionScenario)
        .where(CustomerInteractionScenario.is_active.is_(True))
        .order_by(CustomerInteractionScenario.created_at.desc())
    ).all()

    return {
        "total_scenarios": len(scenarios),
        "scenarios": [
            scenario_response(item)
            for item in scenarios
        ],
    }


# Get one scenario
@router.get("/{scenario_id}")
def get_customer_interaction_scenario(
    scenario_id: UUID,
    db: Session = Depends(get_db),
):
    scenario = db.get(CustomerInteractionScenario, scenario_id)

    if scenario is None or not scenario.is_active:
        raise HTTPException(
            status_code=404,
            detail="Customer interaction scenario not found.",
        )

    return scenario_response(scenario)


# Submit an answer and receive Gemini feedback
@router.post(
    "/{scenario_id}/attempts",
    dependencies=[Depends(require_write_access)],
)
def submit_customer_interaction_attempt(
    scenario_id: UUID,
    request: CustomerInteractionAttemptCreate,
    db: Session = Depends(get_db),
):
    scenario = db.get(CustomerInteractionScenario, scenario_id)

    if scenario is None or not scenario.is_active:
        raise HTTPException(
            status_code=404,
            detail="Customer interaction scenario not found.",
        )

    partner = db.get(DeliveryPartner, request.partner_id)

    if partner is None:
        raise HTTPException(
            status_code=404,
            detail="Delivery partner not found.",
        )

    feedback = evaluate_customer_response(
        scenario,
        request.response,
    )

    attempt = CustomerInteractionAttempt(
        partner_id=request.partner_id,
        scenario_id=scenario_id,
        partner_response=request.response,
        ai_feedback=feedback,
    )

    db.add(attempt)
    db.commit()
    db.refresh(attempt)

    return {
        "message": "Customer interaction practice submitted successfully.",
        "attempt_id": str(attempt.id),
        "scenario_title": scenario.title,
        "partner_response": attempt.partner_response,
        "ai_feedback": attempt.ai_feedback,
        "submitted_at": attempt.submitted_at,
    }


# Get a partner's previous practice attempts
@router.get("/partner/{partner_id}/attempts")
def get_partner_customer_interaction_attempts(
    partner_id: UUID,
    db: Session = Depends(get_db),
):
    partner = db.get(DeliveryPartner, partner_id)

    if partner is None:
        raise HTTPException(
            status_code=404,
            detail="Delivery partner not found.",
        )

    attempts = db.scalars(
        select(CustomerInteractionAttempt)
        .where(CustomerInteractionAttempt.partner_id == partner_id)
        .order_by(CustomerInteractionAttempt.submitted_at.desc())
    ).all()

    return {
        "partner_id": str(partner_id),
        "total_attempts": len(attempts),
        "attempts": [
            {
                "attempt_id": str(item.id),
                "scenario_id": str(item.scenario_id),
                "partner_response": item.partner_response,
                "ai_feedback": item.ai_feedback,
                "submitted_at": item.submitted_at,
            }
            for item in attempts
        ],
    }