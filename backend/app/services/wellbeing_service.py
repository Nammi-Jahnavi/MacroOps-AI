FALLBACK_GUIDANCE = (
    "If it is safe, take a short pause and slow your breathing. "
    "Prioritize immediate safety, and use the available delivery support "
    "channel if the situation becomes difficult."
)


def generate_wellbeing_guidance(
    mood: str,
    stress_level: int,
    personal_note: str | None,
) -> str:
    del mood, stress_level, personal_note
    return FALLBACK_GUIDANCE
