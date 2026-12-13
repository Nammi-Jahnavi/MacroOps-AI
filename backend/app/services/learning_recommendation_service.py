
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.learning_resource import LearningResource
from app.models.partner_learning_profile import PartnerLearningProfile
from app.models.partner_learning_progress import PartnerLearningProgress
from app.services.gemini_service import generate_response


TOPIC_ALIASES = {
    "ROAD_SAFETY": [
        "road safety", "safety", "safe driving", "driving",
        "rain", "traffic", "road hazards",
    ],
    "CUSTOMER_INTERACTION": [
        "customer interaction", "customer", "customers",
        "communication", "difficult customer",
    ],
    "DELIVERY_EFFICIENCY": [
        "delivery efficiency", "efficiency", "time management",
        "route planning", "delivery route",
    ],
}


def normalize(value: str) -> str:
    return str(value).lower().replace("_", " ").strip()


def get_topic_matches(profile, resource) -> list[str]:
    resource_text = normalize(
        f"{resource.title} {resource.description} "
        f"{resource.category} {resource.learning_content}"
    )

    matched_topics = []

    for interest in profile.learning_interests:
        topic = normalize(interest)
        aliases = TOPIC_ALIASES.get(interest.upper(), [topic])

        if any(alias in resource_text for alias in aliases):
            matched_topics.append(interest)

    for goal in profile.learning_goals:
        goal_text = normalize(goal)

        for topic, aliases in TOPIC_ALIASES.items():
            if any(alias in goal_text for alias in aliases):
                if any(alias in resource_text for alias in aliases):
                    if topic not in matched_topics:
                        matched_topics.append(topic)

    return matched_topics


def calculate_recommendation_score(profile, resource, matched_topics) -> int:
    score = len(matched_topics) * 3

    if normalize(profile.experience_level) == normalize(resource.difficulty_level):
        score += 2

    return score


def generate_resource_explanation(resource) -> str:
    prompt = f"""
You are an assistant helping delivery partners improve their practical skills.

Explain the practical value of this learning resource.

Resource title: {resource.title}
Description: {resource.description}
Category: {resource.category}
Learning content: {resource.learning_content}

Instructions:
- Explain what useful skill the partner can gain.
- Connect the learning to realistic delivery-work situations when supported by the content.
- Do not repeat the partner's profile, interests, goals, or experience level.
- Do not say "This resource is recommended because".
- Do not invent lessons, features, or benefits that are not supported by the resource.
- Use simple, encouraging language.
- Keep the explanation to 2 or 3 sentences.
- Return only the explanation.
"""

    try:
        explanation = generate_response(prompt)
        if explanation and explanation.strip():
            return explanation.strip()
    except Exception:
        pass

    return (
        f"This resource covers {resource.title.lower()}. "
        f"It can help build practical skills through: {resource.description}"
    )


def get_personalized_recommendations(partner_id, db: Session) -> dict:
    profile = db.scalar(
        select(PartnerLearningProfile).where(
            PartnerLearningProfile.partner_id == partner_id
        )
    )

    if not profile:
        return {"error": "Learning profile not found for this partner."}

    resources = db.scalars(
        select(LearningResource).where(
            LearningResource.is_active.is_(True)
        )
    ).all()

    progress_records = db.scalars(
        select(PartnerLearningProgress).where(
            PartnerLearningProgress.partner_id == partner_id
        )
    ).all()

    excluded_resource_ids = {
        record.resource_id
        for record in progress_records
        if record.status in {"IN_PROGRESS", "COMPLETED"}
    }

    recommendations = []

    for resource in resources:
        if resource.id in excluded_resource_ids:
            continue

        matched_topics = get_topic_matches(profile, resource)

        if not matched_topics:
            continue

        score = calculate_recommendation_score(
            profile, resource, matched_topics
        )

        recommendations.append({
            "resource_id": str(resource.id),
            "title": resource.title,
            "description": resource.description,
            "category": resource.category,
            "difficulty_level": resource.difficulty_level,
            "estimated_duration_minutes": resource.estimated_duration_minutes,
            "matched_topics": matched_topics,
            "recommendation_score": score,
        })

    recommendations.sort(
        key=lambda item: item["recommendation_score"],
        reverse=True,
    )

    # Gemini explains each resource selected by the matching engine.
    for recommendation in recommendations:
        resource = next(
            (
                item for item in resources
                if str(item.id) == recommendation["resource_id"]
            ),
            None,
        )

        if resource:
            recommendation["ai_explanation"] = (
                generate_resource_explanation(resource)
            )

    return {
        "partner_id": str(partner_id),
        "experience_level": profile.experience_level,
        "preferred_learning_style": profile.preferred_learning_style,
        "total_recommendations": len(recommendations),
        "recommendations": recommendations,
    }
