from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.delivery import Delivery
from app.models.exception import ExceptionRecord
from app.models.order import Order
from app.models.pick_pack_task import PickPackTask
from app.services.delivery_integrity import (
    DELIVERY_STATUSES,
    ORDER_STATUSES,
    normalize_status,
)
from app.services.gemini_service import GeminiServiceError, generate_response
from app.services.ai_integrity import generated_narrative_preserves_facts
from app.services.sla_service import calculate_validated_sla_status


logger = logging.getLogger(__name__)


class FrontlineRetrievalError(RuntimeError):
    pass


class FrontlineNotFoundError(RuntimeError):
    pass


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _order_sla(order: Order, delivery: Delivery) -> dict:
    return calculate_validated_sla_status(
        promised_delivery_at=_utc(order.promised_delivery_at),
        delivered_at=_utc(delivery.delivered_at),
        order_created_at=_utc(order.created_at),
        delivery_record_present=True,
        delivery_status=normalize_status(
            delivery.delivery_status,
            DELIVERY_STATUSES,
        ),
        delivery_created_at=_utc(delivery.created_at),
        assigned_at=_utc(delivery.assigned_at),
        dispatched_at=_utc(delivery.dispatched_at),
    )


def retrieve_frontline_context(
    db: Session,
    *,
    order_id: UUID | None,
    order_number: str | None,
    exception_id: UUID | None,
) -> dict[str, Any]:
    order: Order | None = None
    exception_record: ExceptionRecord | None = None

    try:
        if exception_id is not None:
            exception_record = db.get(ExceptionRecord, exception_id)
            if exception_record is None:
                raise FrontlineNotFoundError(
                    "The supplied exception reference could not be found."
                )

        if order_id is not None:
            order = db.get(Order, order_id)
            if order is None:
                raise FrontlineNotFoundError(
                    "The supplied order ID could not be found."
                )
        elif order_number is not None:
            order = db.scalar(
                select(Order).where(Order.order_number == order_number.strip())
            )
            if order is None:
                raise FrontlineNotFoundError(
                    "The supplied order number could not be found."
                )
        elif exception_record is not None:
            order = db.get(Order, exception_record.order_id)
            if order is None:
                raise FrontlineNotFoundError(
                    "The order associated with the exception could not be found."
                )

        if exception_record is not None and order is not None:
            if exception_record.order_id != order.id:
                raise FrontlineNotFoundError(
                    "The supplied exception and order references do not match."
                )

        if order is None and exception_record is None:
            unresolved = db.execute(
                select(ExceptionRecord)
                .where(ExceptionRecord.exception_status.in_(["OPEN", "IN_PROGRESS"]))
                .order_by(ExceptionRecord.detected_at.desc())
                .limit(10)
            ).scalars().all()
            return {
                "order": None,
                "delivery": None,
                "tasks": [],
                "exceptions": list(unresolved),
            }

        delivery = None
        tasks: list[PickPackTask] = []
        exceptions: list[ExceptionRecord] = []

        if order is not None:
            matching_deliveries = list(
                db.execute(
                    select(Delivery).where(Delivery.order_id == order.id)
                ).scalars().all()
            )
            if len(matching_deliveries) > 1:
                raise FrontlineRetrievalError(
                    "Multiple delivery records are linked to this order."
                )
            delivery = matching_deliveries[0] if matching_deliveries else None
            tasks = list(db.execute(
                select(PickPackTask)
                .where(PickPackTask.order_id == order.id)
                .order_by(PickPackTask.created_at.asc())
            ).scalars().all())
            exceptions = list(db.execute(
                select(ExceptionRecord)
                .where(ExceptionRecord.order_id == order.id)
                .order_by(ExceptionRecord.detected_at.desc())
            ).scalars().all())
        elif exception_record is not None:
            exceptions = [exception_record]

        if exception_record is not None:
            exceptions = [
                item for item in exceptions
                if item.id == exception_record.id
            ]
            if not exceptions:
                exceptions = [exception_record]

        return {
            "order": order,
            "delivery": delivery,
            "tasks": tasks,
            "exceptions": exceptions,
        }
    except FrontlineNotFoundError:
        raise
    except FrontlineRetrievalError:
        raise
    except Exception as error:
        raise FrontlineRetrievalError(
            "Operational context could not be retrieved."
        ) from error


def build_recorded_facts(context: dict[str, Any]) -> tuple[
    list[str],
    list[str],
    list[str],
    list[str],
]:
    facts: list[str] = []
    attention: list[str] = []
    missing: list[str] = []
    next_steps: list[str] = []

    order = context.get("order")
    delivery = context.get("delivery")
    tasks = context.get("tasks", [])
    exceptions = context.get("exceptions", [])

    if order is None:
        if not exceptions:
            missing.append(
                "No specific order or exception was supplied and no unresolved exception records are available."
            )
        for exception in exceptions[:10]:
            facts.append(
                f"Exception {exception.id}: order {exception.order_id}; "
                f"type {exception.exception_type}; severity {exception.severity}; "
                f"status {exception.exception_status}; "
                f"description: {exception.description}"
            )
            if (exception.exception_status or "").upper() != "RESOLVED":
                attention.append(
                    f"Exception {exception.id} is unresolved."
                )
        return facts, attention, missing, next_steps

    facts.append(
        f"Order ID: {order.id}; order number: {order.order_number}; "
        f"order status: {normalize_status(order.order_status, ORDER_STATUSES)}; "
        f"promised delivery: "
        f"{_utc(order.promised_delivery_at).isoformat() if _utc(order.promised_delivery_at) else 'not recorded'}"
    )

    if delivery is None:
        missing.append("No delivery record is currently linked to this order.")
    else:
        delivered_at = _utc(delivery.delivered_at)
        facts.append(
            f"Delivery status: "
            f"{normalize_status(delivery.delivery_status, DELIVERY_STATUSES)}; "
            f"assigned at: {_utc(delivery.assigned_at).isoformat() if _utc(delivery.assigned_at) else 'not recorded'}; "
            f"dispatched at: {_utc(delivery.dispatched_at).isoformat() if _utc(delivery.dispatched_at) else 'not recorded'}; "
            f"delivered at: {delivered_at.isoformat() if delivered_at else 'not recorded'}"
        )

        sla = _order_sla(order, delivery)
        facts.append(
            f"Calculated SLA status: {sla['sla_status']}; "
            f"{sla['minutes_overdue']} minutes overdue"
        )
        if sla["sla_status"] in {"BREACHED", "AT_RISK"}:
            attention.append(
                f"The order has an actual SLA status of {sla['sla_status']}."
            )

    if not tasks:
        missing.append("No PICK/PACK task records are currently available for this order.")
    else:
        for task in tasks:
            facts.append(
                f"{task.task_type} task {task.id}: status {task.task_status}; "
                f"started {_utc(task.started_at).isoformat() if _utc(task.started_at) else 'not recorded'}; "
                f"completed {_utc(task.completed_at).isoformat() if _utc(task.completed_at) else 'not recorded'}"
            )
            if (task.task_status or "").upper() != "COMPLETED":
                attention.append(
                    f"The {task.task_type} task is not recorded as COMPLETED."
                )

    if not exceptions:
        missing.append("No exception record is linked to this order.")
    else:
        for exception in exceptions:
            facts.append(
                f"Exception {exception.id}: type {exception.exception_type}; "
                f"severity {exception.severity}; status {exception.exception_status}; "
                f"description: {exception.description}"
            )
            if (exception.exception_status or "").upper() != "RESOLVED":
                attention.append(
                    f"Exception {exception.id} is recorded as "
                    f"{exception.exception_status} and requires review."
                )

    if not tasks:
        next_steps.append(
            "Verify whether task records exist in the source system before drawing conclusions."
        )
    if exceptions:
        next_steps.append(
            "Review the linked exception description and status with the relevant operational records."
        )
    if delivery is not None:
        next_steps.append(
            "Compare the recorded promised and actual timestamps before making a delivery decision."
        )

    return facts, attention, missing, next_steps


def build_hindi_recorded_facts(context: dict[str, Any]) -> tuple[
    list[str],
    list[str],
    list[str],
    list[str],
]:
    facts: list[str] = []
    attention: list[str] = []
    missing: list[str] = []
    next_steps: list[str] = []

    order = context.get("order")
    delivery = context.get("delivery")
    tasks = context.get("tasks", [])
    exceptions = context.get("exceptions", [])

    if order is None:
        if not exceptions:
            missing.append(
                "कोई विशिष्ट ऑर्डर या अपवाद नहीं दिया गया है और कोई "
                "अनसुलझा अपवाद रिकॉर्ड उपलब्ध नहीं है।"
            )
        for exception in exceptions[:10]:
            facts.append(
                f"अपवाद {exception.id}: ऑर्डर ID {exception.order_id}; "
                f"प्रकार {exception.exception_type}; गंभीरता {exception.severity}; "
                f"स्थिति {exception.exception_status}; रिकॉर्ड में दर्ज विवरण: "
                f"{exception.description}"
            )
            if (exception.exception_status or "").upper() != "RESOLVED":
                attention.append(
                    f"अपवाद {exception.id} अनसुलझा दर्ज है।"
                )
        return facts, attention, missing, next_steps

    promised_at = _utc(order.promised_delivery_at)
    facts.append(
        f"ऑर्डर ID: {order.id}; ऑर्डर नंबर: {order.order_number}; "
        f"ऑर्डर स्थिति: {normalize_status(order.order_status, ORDER_STATUSES)}; वादा की गई डिलीवरी: "
        f"{promised_at.isoformat() if promised_at else 'रिकॉर्ड नहीं है'}"
    )

    if delivery is None:
        missing.append("इस ऑर्डर से जुड़ा कोई डिलीवरी रिकॉर्ड उपलब्ध नहीं है।")
    else:
        delivered_at = _utc(delivery.delivered_at)
        facts.append(
            f"डिलीवरी स्थिति: "
            f"{normalize_status(delivery.delivery_status, DELIVERY_STATUSES)}; "
            f"सौंपे जाने का समय: "
            f"{_utc(delivery.assigned_at).isoformat() if _utc(delivery.assigned_at) else 'रिकॉर्ड नहीं है'}; "
            f"भेजे जाने का समय: "
            f"{_utc(delivery.dispatched_at).isoformat() if _utc(delivery.dispatched_at) else 'रिकॉर्ड नहीं है'}; "
            f"डिलीवरी का समय: "
            f"{delivered_at.isoformat() if delivered_at else 'रिकॉर्ड नहीं है'}"
        )
        sla = _order_sla(order, delivery)
        facts.append(
            f"गणना की गई SLA स्थिति: {sla['sla_status']}; "
            f"{sla['minutes_overdue']} मिनट की देरी"
        )
        if sla["sla_status"] in {"BREACHED", "AT_RISK"}:
            attention.append(
                f"ऑर्डर की वास्तविक SLA स्थिति {sla['sla_status']} दर्ज है।"
            )

    if not tasks:
        missing.append(
            "इस ऑर्डर के लिए कोई PICK/PACK कार्य रिकॉर्ड उपलब्ध नहीं है।"
        )
    else:
        for task in tasks:
            started_at = _utc(task.started_at)
            completed_at = _utc(task.completed_at)
            facts.append(
                f"{task.task_type} कार्य {task.id}: स्थिति {task.task_status}; "
                f"शुरू होने का समय "
                f"{started_at.isoformat() if started_at else 'रिकॉर्ड नहीं है'}; "
                f"पूरा होने का समय "
                f"{completed_at.isoformat() if completed_at else 'रिकॉर्ड नहीं है'}"
            )
            if (task.task_status or "").upper() != "COMPLETED":
                attention.append(
                    f"{task.task_type} कार्य की स्थिति COMPLETED के रूप में "
                    "दर्ज नहीं है।"
                )

    if not exceptions:
        missing.append("इस ऑर्डर से जुड़ा कोई अपवाद रिकॉर्ड उपलब्ध नहीं है।")
    else:
        for exception in exceptions:
            facts.append(
                f"अपवाद {exception.id}: प्रकार {exception.exception_type}; "
                f"गंभीरता {exception.severity}; स्थिति "
                f"{exception.exception_status}; रिकॉर्ड में दर्ज विवरण: "
                f"{exception.description}"
            )
            if (exception.exception_status or "").upper() != "RESOLVED":
                attention.append(
                    f"अपवाद {exception.id} की स्थिति "
                    f"{exception.exception_status} दर्ज है और इसकी समीक्षा "
                    "आवश्यक है।"
                )

    if not tasks:
        next_steps.append(
            "निष्कर्ष निकालने से पहले स्रोत प्रणाली में कार्य रिकॉर्ड की "
            "उपलब्धता की पुष्टि करें।"
        )
    if exceptions:
        next_steps.append(
            "संबंधित संचालन रिकॉर्ड के साथ जुड़े अपवाद का विवरण और स्थिति देखें।"
        )
    if delivery is not None:
        next_steps.append(
            "डिलीवरी संबंधी निर्णय लेने से पहले वादा किए गए और वास्तविक "
            "टाइमस्टैम्प की तुलना करें।"
        )

    return facts, attention, missing, next_steps


def localize_frontline_fallback_text(value: str, language: str) -> str:
    if language == "en":
        return value

    replacements_hi = {
        "Order ID": "ऑर्डर ID",
        "order number": "ऑर्डर नंबर",
        "order status": "ऑर्डर स्थिति",
        "promised delivery": "अनुमानित डिलीवरी",
        "Delivery status": "डिलीवरी स्थिति",
        "assigned at": "सौंपा गया",
        "dispatched at": "प्रेषित",
        "delivered at": "वास्तविक डिलीवरी",
        "Actual SLA status": "वास्तविक SLA स्थिति",
        "minutes overdue": "मिनट देरी",
        "task": "कार्य",
        "status": "स्थिति",
        "not recorded": "रिकॉर्ड नहीं है",
        "Exception": "अपवाद",
        "type": "प्रकार",
        "severity": "गंभीरता",
        "description": "विवरण",
        "No delivery record": "कोई डिलीवरी रिकॉर्ड",
        "No exception record": "कोई अपवाद रिकॉर्ड",
        "No PICK/PACK task": "कोई PICK/PACK कार्य रिकॉर्ड",
    }
    replacements_te = {
        "Order ID": "ఆర్డర్ ID",
        "order number": "ఆర్డర్ నంబర్",
        "order status": "ఆర్డర్ స్థితి",
        "promised delivery": "ప్రామిస్ చేసిన డెలివరీ",
        "Delivery status": "డెలివరీ స్థితి",
        "assigned at": "కేటాయించిన సమయం",
        "dispatched at": "పంపిన సమయం",
        "delivered at": "వాస్తవ డెలివరీ",
        "Actual SLA status": "వాస్తవ SLA స్థితి",
        "minutes overdue": "నిమిషాలు ఆలస్యం",
        "task": "పని",
        "status": "స్థితి",
        "not recorded": "రికార్డ్ చేయబడలేదు",
        "Exception": "ఎక్సెప్షన్",
        "type": "రకం",
        "severity": "తీవ్రత",
        "description": "వివరణ",
        "No delivery record": "డెలివరీ రికార్డు లేదు",
        "No exception record": "ఎక్సెప్షన్ రికార్డు లేదు",
        "No PICK/PACK task": "PICK/PACK పని రికార్డు లేదు",
    }
    replacements = replacements_hi if language == "hi" else replacements_te
    localized = value
    for source, target in replacements.items():
        localized = localized.replace(source, target)
    return localized


def answer_frontline_question(
    *,
    question: str,
    language: str = "en",
    order_id: UUID | None,
    order_number: str | None,
    exception_id: UUID | None,
    db: Session,
) -> dict[str, Any]:
    context = retrieve_frontline_context(
        db,
        order_id=order_id,
        order_number=order_number,
        exception_id=exception_id,
    )
    if language == "hi":
        facts, attention, missing, next_steps = build_hindi_recorded_facts(context)
    else:
        facts, attention, missing, next_steps = build_recorded_facts(context)

    if language == "hi":
        sop_notice = (
            "इस समस्या के लिए ज्ञान आधार में कोई स्वीकृत कंपनी मानक संचालन "
            "प्रक्रिया (SOP) उपलब्ध नहीं है।"
        )
    elif language == "te":
        sop_notice = (
            "ఈ సమస్యకు knowledge baseలో ఆమోదించబడిన కంపెనీ SOP ప్రస్తుతం అందుబాటులో లేదు."
        )
    else:
        sop_notice = (
            "No approved company SOP is currently available in the knowledge base "
            "for this issue."
        )
    if language == "hi":
        answer_parts = [
            "रिकॉर्ड किए गए संचालन तथ्य",
            *facts,
            "",
            "सत्यापन आवश्यक ध्यान",
            *(attention or ["कोई विशिष्ट ध्यान बिंदु दर्ज नहीं है।"]),
            "",
            "अनुपलब्ध जानकारी",
            *(missing or ["कोई अतिरिक्त अनुपलब्ध जानकारी दर्ज नहीं है।"]),
            "",
            "सुझाए गए अगले चरण",
            *(next_steps or ["सत्यापित तथ्यों से कोई अगला चरण समर्थित नहीं है।"]),
            "",
            "SOP मार्गदर्शन उपलब्धता",
            sop_notice,
        ]
        return {
            "answer": "\n".join(answer_parts),
            "recorded_facts": facts,
            "what_needs_attention": attention,
            "missing_information": missing,
            "suggested_next_steps": next_steps,
            "sop_guidance_available": False,
            "sop_guidance": sop_notice,
        }

    canonical_context = "\n".join(
        [*facts, *attention, *missing, *next_steps, sop_notice]
    )
    if language == "hi":
        response_headings = (
            "रिकॉर्ड किए गए संचालन तथ्य\n"
            "सत्यापन आवश्यक ध्यान\n"
            "अनुपलब्ध जानकारी\n"
            "सुझाए गए अगले चरण\n"
            "SOP मार्गदर्शन उपलब्धता"
        )
    elif language == "te":
        response_headings = (
            "రికార్డ్ చేసిన కార్యాచరణ వాస్తవాలు\n"
            "పరిగణనలోకి తీసుకోవలసినది\n"
            "లేని సమాచారం\n"
            "సూచించిన తదుపరి చర్యలు\n"
            "SOP మార్గదర్శకత్వ లభ్యత"
        )
    else:
        response_headings = (
            "Recorded Operational Facts\n"
            "What Needs Attention\n"
            "Missing Information\n"
            "Suggested Next Steps\n"
            "SOP Guidance Availability"
        )

    prompt = f"""
You are a Frontline AI Assistant for fulfillment and delivery operations.

RESPONSE LANGUAGE:
Respond in {"Hindi" if language == "hi" else "Telugu" if language == "te" else "English"}.
Preserve all UUIDs, order numbers, exception IDs, timestamps, quantities,
numeric values, and canonical labels exactly as supplied. Do not alter or
abbreviate identifiers. Keep technical labels such as PICK, PACK, SLA,
BREACHED, AT_RISK, ON_TIME, and OPEN unchanged.
Translate explanatory field labels and prose into the selected language;
do not translate or alter IDs, order numbers, exception IDs, timestamps,
quantities, or canonical status values.

USER QUESTION:
{question}

RECORDED OPERATIONAL FACTS:
{chr(10).join(facts) if facts else "No specific operational facts were retrieved."}

WHAT NEEDS ATTENTION:
{chr(10).join(attention) if attention else "No specific unresolved attention item is recorded."}

MISSING INFORMATION:
{chr(10).join(missing) if missing else "No additional missing information was identified."}

SUPPORTED GENERAL NEXT STEPS:
{chr(10).join(next_steps) if next_steps else "No general next step is supported by the retrieved facts."}

SOP GUIDANCE AVAILABILITY:
{sop_notice}

STRICT RULES:
1. Return exactly these five localized section headings on separate lines:
{response_headings}
2. Use only the supplied facts.
3. Do not invent task assignment or employee ownership.
4. Do not infer an exception root cause.
5. Do not invent escalation contacts or company procedures.
6. Do not claim an action was performed.
7. Clearly distinguish general suggestions from approved procedures.
8. Because no approved SOP is in the knowledge base, state this exact meaning:
{sop_notice}
9. Keep next steps practical and tied to the supplied facts.
10. Explicitly say when a cause cannot be determined.
Return only the answer.
"""

    try:
        answer = generate_response(prompt)
    except GeminiServiceError:
        raise

    if not answer or not answer.strip():
        return {
            "answer": "",
            "recorded_facts": facts,
            "what_needs_attention": attention,
            "missing_information": missing,
            "suggested_next_steps": next_steps,
            "sop_guidance_available": False,
            "sop_guidance": sop_notice,
        }

    cleaned = answer.strip()
    if not generated_narrative_preserves_facts(cleaned, canonical_context):
        if language == "hi":
            cleaned = (
                "सुरक्षा नोटिस: जनरेट किया गया विवरण सत्यापित नहीं किया जा सका। नीचे सत्यापित संचालन तथ्य दिए गए हैं।\n\n"
                "रिकॉर्ड किए गए संचालन तथ्य\n"
                + "\n".join(localize_frontline_fallback_text(value, "hi") for value in facts)
                + "\n\nसत्यापन आवश्यक ध्यान\n"
                + ("\n".join(localize_frontline_fallback_text(value, "hi") for value in attention) if attention else "कोई विशिष्ट ध्यान बिंदु नहीं मिला।")
                + "\n\nअनुपलब्ध जानकारी\n"
                + ("\n".join(localize_frontline_fallback_text(value, "hi") for value in missing) if missing else "कोई अतिरिक्त अनुपलब्ध जानकारी नहीं मिली।")
                + "\n\nसुझाए गए अगले चरण\n"
                + ("\n".join(localize_frontline_fallback_text(value, "hi") for value in next_steps) if next_steps else "सत्यापित तथ्य पर्याप्त कोई अगला चरण नहीं है।")
                + "\n\nSOP मार्गदर्शन उपलब्धता\n"
                + sop_notice
            )
        elif language == "te":
            cleaned = (
                "భద్రతా నోటీసు: రూపొందించిన వివరణను ధృవీకరించలేకపోయాము. క్రింద ధృవీకరించిన కార్యాచరణ వాస్తవాలు ఉన్నాయి.\n\n"
                "రికార్డ్ చేసిన కార్యాచరణ వాస్తవాలు\n"
                + "\n".join(localize_frontline_fallback_text(value, "te") for value in facts)
                + "\n\nపరిగణనలోకి తీసుకోవలసినది\n"
                + ("\n".join(localize_frontline_fallback_text(value, "te") for value in attention) if attention else "ఏ ప్రత్యేక శ్రద్ధ అంశం లేదు.")
                + "\n\nలేని సమాచారం\n"
                + ("\n".join(localize_frontline_fallback_text(value, "te") for value in missing) if missing else "అదనపు లేని సమాచారం లేదు.")
                + "\n\nసూచించిన తదుపరి చర్యలు\n"
                + ("\n".join(localize_frontline_fallback_text(value, "te") for value in next_steps) if next_steps else "ధృవీకరించిన వాస్తవాలు వల్ల తదుపరి చర్య మద్దతు లేదు.")
                + "\n\nSOP మార్గదర్శకత్వ లభ్యత\n"
                + sop_notice
            )
        else:
            cleaned = (
                "Safety Notice: The generated explanation could not be safely validated. Verified operational facts are shown below.\n\n"
                "Recorded Operational Facts\n"
                + "\n".join(facts)
                + "\n\nWhat Needs Attention\n"
                + ("\n".join(attention) if attention else "No specific attention item was identified.")
                + "\n\nMissing Information\n"
                + ("\n".join(missing) if missing else "No additional missing information was identified.")
                + "\n\nSuggested Next Steps\n"
                + ("\n".join(next_steps) if next_steps else "No next step is supported by the verified facts.")
                + "\n\nSOP Guidance Availability\n"
                + sop_notice
            )

    return {
        "answer": cleaned,
        "recorded_facts": facts,
        "what_needs_attention": attention,
        "missing_information": missing,
        "suggested_next_steps": next_steps,
        "sop_guidance_available": False,
        "sop_guidance": sop_notice,
    }
