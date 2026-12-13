from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.api.write_access import require_write_access
from app.models.delivery_partner import DeliveryPartner
from app.models.safety_scenario import (
    SafetyScenario,
    SafetyScenarioAttempt,
)
from app.services.gemini_service import generate_response


router = APIRouter(
    prefix="/api/safety-scenarios",
    tags=["Partner Learning & Wellbeing"],
)


class SafetyScenarioAttemptCreate(BaseModel):
    partner_id: UUID
    response: str = Field(min_length=5, max_length=3000)

    @field_validator("response")
    @classmethod
    def validate_response(cls, value: str) -> str:
        value = value.strip()

        if len(value) < 5:
            raise ValueError("Please provide a meaningful response.")

        return value


def scenario_response(scenario: SafetyScenario) -> dict:
    return {
        "scenario_id": str(scenario.id),
        "title": scenario.title,
        "situation": scenario.situation,
        "question": scenario.question,
        "category": scenario.category,
        "difficulty_level": scenario.difficulty_level,
    }


def evaluate_safety_response(
    scenario: SafetyScenario,
    partner_response: str,
) -> str:

    prompt = f"""
You are an assistant providing practical safety-learning feedback
to last-mile delivery partners.

SCENARIO:
{scenario.title}

SITUATION:
{scenario.situation}

QUESTION:
{scenario.question}

EXPECTED SAFETY GUIDANCE:
{scenario.reference_guidance}

PARTNER'S RESPONSE:
{partner_response}

Evaluate the partner's answer using only the expected safety guidance
and the situation provided.

Instructions:
- Identify what the partner handled correctly.
- Point out important safety steps they missed, if any.
- Explain what they should do in this situation.
- Give a short example of a safer response or action.
- Be supportive, respectful, and practical.
- Do not praise an unsafe action.
- Do not invent company policies or emergency procedures.
- If the answer is unsafe, clearly explain the risk.
- If the answer is already good, acknowledge that and suggest
  any useful improvement.
- Keep the feedback simple and concise.

Use exactly these three headings:

What you did well:
What could be improved:
A safer approach:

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


# Get all active safety scenarios
@router.get("/")
def get_safety_scenarios(
    db: Session = Depends(get_db),
):
    scenarios = db.scalars(
        select(SafetyScenario)
        .where(SafetyScenario.is_active.is_(True))
        .order_by(SafetyScenario.created_at.desc())
    ).all()

    return {
        "total_scenarios": len(scenarios),
        "scenarios": [
            scenario_response(item)
            for item in scenarios
        ],
    }


# Get one safety scenario
@router.get("/{scenario_id}")
def get_safety_scenario(
    scenario_id: UUID,
    db: Session = Depends(get_db),
):
    scenario = db.get(SafetyScenario, scenario_id)

    if scenario is None or not scenario.is_active:
        raise HTTPException(
            status_code=404,
            detail="Safety scenario not found.",
        )

    return scenario_response(scenario)


# Submit an answer and receive Gemini feedback
@router.post(
    "/{scenario_id}/attempts",
    dependencies=[Depends(require_write_access)],
)
def submit_safety_scenario_attempt(
    scenario_id: UUID,
    request: SafetyScenarioAttemptCreate,
    db: Session = Depends(get_db),
):
    scenario = db.get(SafetyScenario, scenario_id)

    if scenario is None or not scenario.is_active:
        raise HTTPException(
            status_code=404,
            detail="Safety scenario not found.",
        )

    partner = db.get(DeliveryPartner, request.partner_id)

    if partner is None:
        raise HTTPException(
            status_code=404,
            detail="Delivery partner not found.",
        )

    feedback = evaluate_safety_response(
        scenario,
        request.response,
    )

    attempt = SafetyScenarioAttempt(
        partner_id=request.partner_id,
        scenario_id=scenario_id,
        partner_response=request.response,
        ai_feedback=feedback,
    )

    db.add(attempt)
    db.commit()
    db.refresh(attempt)

    return {
        "message": "Safety scenario submitted successfully.",
        "attempt_id": str(attempt.id),
        "scenario_title": scenario.title,
        "partner_response": attempt.partner_response,
        "ai_feedback": attempt.ai_feedback,
        "submitted_at": attempt.submitted_at,
    }