
import logging
import json
import re
import time
import unicodedata
from collections import Counter
from math import isfinite

from sqlalchemy.orm import Session

from app.agents.evidence import filter_evidence_for_synthesis
from app.agents.contracts import GroundedAnswerResult, ToolId
from app.agents.orchestrator import build_request, orchestrate
from app.services.gemini_service import GeminiServiceError, generate_response
from app.services.ai_integrity import (
    generated_narrative_preserves_facts,
    integrity_failure_reasons,
)


logger = logging.getLogger(__name__)


class OperationalDataRetrievalError(RuntimeError):
    pass


def determine_retrieval_categories(question: str) -> set[str]:
    q = question.lower()
    uncertain_phrases = (
        "ప్రస్తుత కార్యాచరణ పరిస్థితి",
        "కార్యాచరణ పరిస్థితిని వివరించండి",
        "ప్రస్తుత కార్యాచరణ పరిస్థితిని వివరించండి",
        "సंचालन स्थिति",
        "आजकल परिचालन स्थिति",
    )
    if any(phrase in q for phrase in uncertain_phrases):
        return {"delivery", "exception", "partner", "partner_performance"}
    categories = set()
    performance_requested = any(
        phrase in q
        for phrase in [
            "partner performance",
            "delivery partner performance",
            "compare partners",
            "compare delivery partners",
            "partner comparison",
            "on-time delivery rate",
            "delivery rate by partner",
            "पार्टनर प्रदर्शन",
            "डिलीवरी पार्टनर प्रदर्शन",
            "పార్టనర్ పనితీరు",
            "డెలివరీ పార్టనర్ పనితీరు",
        ]
    )

    delivery_keywords = [
        "delivery", "deliveries", "order", "orders",
        "sla", "breached", "breach", "overdue",
        "at risk", "in transit", "on time", "promised",
        "डिलीवरी", "ऑर्डर", "देरी", "समय सीमा", "खतरे", "स्थिति",
        "ఆర్డర్లు", "ఆర్డర్", "డెలివరీలు", "డెలివరీ", "సరఫరా",
        "లేటు", "ఆలస్య", "గడువు", "ప్రమాద", "ప్రస్తుత",
        "స్థితి", "ఎస్లా", "ఎస్ ఎల్ ఎ", "ఏఆర్డర్లు",
    ]

    exception_keywords = [
        "exception", "exceptions", "issue", "issues",
        "problem", "problems", "severity",
        "unresolved", "resolved",
        "अपवाद", "समस्या", "समस्याएँ", "अनसुलझी",
        "సమస్య", "సమస్యలు", "ఎక్సెప్షన్", "పరిష్కరించబడని",
        "పరిష్కరించిన", "తీర్చిన", "అమరిక",
    ]

    partner_keywords = [
        "partner", "partners", "availability",
        "available", "busy", "workload",
        "पार्टनर", "उपलब्ध", "व्यस्त", "कार्यभार",
        "పార్టనర్", "అందుబాటు", "బిజీ", "పనిభారం", "భాగస్వామి",
    ]

    performance_keywords = [
        "partner performance",
        "delivery partner performance",
        "compare partners",
        "compare delivery partners",
        "partner comparison",
        "on-time delivery rate",
        "delivery rate by partner",
        "पार्टनर प्रदर्शन", "डिलीवरी पार्टनर प्रदर्शन",
        "పార్టనర్ పనితీరు", "డెలివరీ పార్టనర్ పనితీరు",
    ]

    if any(word in q for word in delivery_keywords):
        categories.add("delivery")

    if any(word in q for word in exception_keywords):
        categories.add("exception")

    if any(word in q for word in partner_keywords):
        categories.add("partner")

    if any(word in q for word in performance_keywords):
        categories.add("partner_performance")

    confident_multilingual_categories: set[str] = set()
    if any(word in q for word in (
        "डिलीवरी", "ऑर्डर", "एसएलए", "देरी", "समय सीमा",
        "డెలివరీ", "ఆర్డర్", "ఆర్డర్లు", "ఎస్ ఎల్ ఎ", "గడువు",
        "ఆలస్య", "ప్రమాద", "స్థితి",
    )):
        confident_multilingual_categories.add("delivery")
    if any(word in q for word in (
        "अपवाद", "समस्या", "समस्याएँ", "अनसुलझी",
        "సమస్య", "సమస్యలు", "ఎక్సెప్షన్", "పరిష్కరించబడని",
    )):
        confident_multilingual_categories.add("exception")
    if any(word in q for word in (
        "पार्टनर", "उपलब्ध", "कार्यभार",
        "పార్టనర్", "అందుబాటు", "పనిభారం",
    )):
        confident_multilingual_categories.add("partner")
    if any(word in q for word in (
        "पार्टनर प्रदर्शन", "डिलीवरी पार्टनर प्रदर्शन",
        "పార్టనర్ పనితీరు", "డెలివరీ పార్టనర్ పనితీరు",
    )):
        confident_multilingual_categories.add("partner_performance")

    has_english_category_signals = any(
        word in q for word in (
            "delivery", "deliveries", "order", "orders", "sla",
            "breach", "breached", "overdue", "exception", "partner",
            "performance", "issue", "problem",
        )
    )
    if not has_english_category_signals:
        categories = (
            confident_multilingual_categories
            if confident_multilingual_categories
            else {
                "delivery",
                "exception",
                "partner",
                "partner_performance",
            }
        )

    # General operational questions retrieve all categories.
    if not categories:
        categories = {
            "delivery",
            "exception",
            "partner",
            "partner_performance",
        }

    # A partner-performance request should not automatically
    # retrieve every delivery record.
    if performance_requested and "partner_performance" in categories:
        explicit_order_details = any(
            word in q
            for word in [
                "which orders",
                "order status",
                "delivery status",
                "specific order",
                "breached orders",
                "overdue orders",
            ]
        )

        if not explicit_order_details:
            categories.discard("delivery")

    return categories


def readable_status(value: str | None) -> str:
    if not value:
        return "Unknown"

    return value.replace("_", " ").title()


def is_unresolved_exception(record: dict) -> bool:
    status = (record.get("exception_status") or "").upper()
    return status in {"OPEN", "IN_PROGRESS"}


def build_delivery_context(records: list[dict]) -> str:
    if not records:
        return "No delivery records were retrieved."

    breached = [
        r for r in records
        if (r.get("sla_status") or "").upper() == "BREACHED"
    ]

    at_risk = [
        r for r in records
        if (r.get("sla_status") or "").upper() in {"AT_RISK", "AT RISK"}
    ]

    on_time = [
        r for r in records
        if (r.get("sla_status") or "").upper() == "ON_TIME"
    ]

    total = len(records)
    unclassified = total - len(breached) - len(at_risk) - len(on_time)
    delivery_status_counts = Counter(
        readable_status(record.get("delivery_status"))
        for record in records
    )
    order_status_counts = Counter(
        readable_status(record.get("order_status"))
        for record in records
    )
    included_records = records[:10]

    lines = [
        f"Total delivery records: {total}",
        f"Breached: {len(breached)} of {total} ({len(breached) / total:.1%})",
        f"At risk: {len(at_risk)} of {total} ({len(at_risk) / total:.1%})",
        f"On time: {len(on_time)} of {total} ({len(on_time) / total:.1%})",
        f"Other or unclassified SLA status: {unclassified} of {total} "
        f"({unclassified / total:.1%})",
        "Delivery status distribution: "
        + "; ".join(
            f"{status}: {count} of {total} ({count / total:.1%})"
            for status, count in sorted(delivery_status_counts.items())
        ),
        "Order status distribution: "
        + "; ".join(
            f"{status}: {count} of {total} ({count / total:.1%})"
            for status, count in sorted(order_status_counts.items())
        ),
    ]

    lines.extend([
        "",
        f"Record-level delivery findings "
        f"({len(included_records)} of {total} records):",
    ])

    for record in included_records:
        finding = (
            f"- Delivery ID UUID: {record.get('delivery_id') or 'not recorded'}; "
            f"Order ID UUID: {record.get('order_id') or 'not recorded'}; "
            f"order number: {record.get('order_number') or 'not recorded'}: "
            f"SLA {readable_status(record.get('sla_status'))}; "
            f"order status {readable_status(record.get('order_status'))}; "
            f"delivery status {readable_status(record.get('delivery_status'))}; "
            f"partner {record.get('partner_name') or 'Unassigned'}; "
            f"promised delivery {record.get('promised_delivery_at') or 'not recorded'}; "
            f"actual delivery {record.get('delivered_at') or 'not recorded'}."
        )
        if record.get("minutes_overdue") is not None:
            finding += f" Minutes overdue: {record['minutes_overdue']}."
        elif record.get("minutes_remaining") is not None:
            finding += f" Minutes remaining: {record['minutes_remaining']}."
        lines.append(finding)

    if total > 10:
        lines.append(
            f"Record-level findings above cover 10 of {total} records; "
            "do not generalize those individual examples to omitted records."
        )

    lines.extend([
        "",
        "Cause information: these retrieved delivery fields contain status and "
        "timing data, but no explicit cause for an SLA breach; the cause "
        "cannot be determined from the available delivery records.",
    ])

    return "\n".join(lines)


def build_order_delivery_context(
    records: list[dict],
    tasks: list[dict],
) -> str:
    lines: list[str] = []
    for record in records:
        lines.extend([
            f"Order number: {record.get('order_number') or 'not recorded'}",
            f"Order ID UUID: {record.get('order_id') or 'not recorded'}",
            f"Order status: {record.get('order_status') or 'not recorded'}",
            f"Delivery status: {record.get('delivery_status') or 'not recorded'}",
            f"SLA status: {record.get('sla_status') or 'not recorded'}",
            "Promised delivery: "
            f"{record.get('promised_delivery_at') or 'not recorded'}",
            f"Delivered at: {record.get('delivered_at') or 'not recorded'}",
            f"Partner code: {record.get('partner_code') or 'not recorded'}",
            f"Partner name: {record.get('partner_name') or 'not recorded'}",
        ])

    if not tasks:
        lines.append("No PICK/PACK task records are linked to this order.")
    else:
        lines.append("PICK/PACK tasks linked to this order:")
        for task in tasks:
            lines.append(
                f"- Task ID UUID: {task.get('task_id') or 'not recorded'}; "
                f"type: {task.get('task_type') or 'not recorded'}; "
                f"status: {task.get('task_status') or 'not recorded'}; "
                f"started at: {task.get('started_at') or 'not recorded'}; "
                f"completed at: {task.get('completed_at') or 'not recorded'}."
            )

    return "\n".join(lines)


def build_order_delivery_fallback(
    record: dict,
    tasks: list[dict],
    language: str,
) -> str:
    order_number = record.get("order_number") or "not recorded"
    order_status = record.get("order_status") or "not recorded"
    delivery_status = record.get("delivery_status") or "not recorded"
    sla_status = record.get("sla_status") or "not recorded"
    promised_at = record.get("promised_delivery_at") or "not recorded"
    delivered_at = record.get("delivered_at") or "not recorded"

    if language == "hi":
        lines = [
            f"ऑर्डर {order_number}: ऑर्डर स्थिति {order_status}; "
            f"डिलीवरी स्थिति {delivery_status}; SLA स्थिति {sla_status}.",
            f"वादा की गई डिलीवरी: {promised_at}; दर्ज डिलीवरी समय: {delivered_at}.",
        ]
        lines.extend(
            f"{task.get('task_type') or 'PICK/PACK'} कार्य की स्थिति "
            f"{task.get('task_status') or 'not recorded'} दर्ज है."
            for task in tasks
        )
        return "\n".join(lines)
    if language == "te":
        lines = [
            f"ఆర్డర్ {order_number}: ఆర్డర్ స్థితి {order_status}; "
            f"డెలివరీ స్థితి {delivery_status}; SLA స్థితి {sla_status}.",
            f"వాగ్దానం చేసిన డెలివరీ: {promised_at}; నమోదైన డెలివరీ సమయం: {delivered_at}.",
        ]
        lines.extend(
            f"{task.get('task_type') or 'PICK/PACK'} పని స్థితి "
            f"{task.get('task_status') or 'not recorded'}గా నమోదైంది."
            for task in tasks
        )
        return "\n".join(lines)

    lines = [
        f"Order {order_number}: order status {order_status}; "
        f"delivery status {delivery_status}; SLA status {sla_status}.",
        f"Promised delivery: {promised_at}; recorded delivery time: {delivered_at}.",
    ]
    lines.extend(
        f"{task.get('task_type') or 'PICK/PACK'} task status is "
        f"{task.get('task_status') or 'not recorded'}."
        for task in tasks
    )
    return "\n".join(lines)


def build_localized_delivery_fallback(records: list[dict], language: str) -> str:
    total = len(records)
    breached = sum(
        1 for r in records
        if (r.get("sla_status") or "").upper() == "BREACHED"
    )
    at_risk = sum(
        1 for r in records
        if (r.get("sla_status") or "").upper() in {"AT_RISK", "AT RISK"}
    )
    on_time = sum(
        1 for r in records
        if (r.get("sla_status") or "").upper() == "ON_TIME"
    )
    unclassified = total - breached - at_risk - on_time

    delivery_status_counts = Counter(
        (r.get("delivery_status") or "Unknown") for r in records
    )
    order_status_counts = Counter(
        (r.get("order_status") or "Unknown") for r in records
    )

    if language == "hi":
        lines = [
            "सारांश",
            f"कुल डिलीवरी रिकॉर्ड: {total}",
            f"BREACHED: {breached}",
            f"AT_RISK: {at_risk}",
            f"ON_TIME: {on_time}",
            f"अन्य या असंगठित SLA स्थिति: {unclassified}",
            "डिलीवरी स्थिति वितरण: " + "; ".join(
                f"{status}: {count}" for status, count in sorted(delivery_status_counts.items())
            ),
            "ऑर्डर स्थिति वितरण: " + "; ".join(
                f"{status}: {count}" for status, count in sorted(order_status_counts.items())
            ),
            "",
            "विस्तृत निष्कर्ष",
        ]
        cause = "उपलब्ध रिकॉर्ड्स से SLA breach का कारण निर्धारित नहीं किया जा सकता."
    elif language == "te":
        lines = [
            "సారాంశం",
            f"మొత్తం డెలివరీ రికార్డులు: {total}",
            f"BREACHED: {breached}",
            f"AT_RISK: {at_risk}",
            f"ON_TIME: {on_time}",
            f"ఇతర లేదా వర్గీకరించని SLA స్థితి: {unclassified}",
            "డెలివరీ స్థితి పంపిణీ: " + "; ".join(
                f"{status}: {count}" for status, count in sorted(delivery_status_counts.items())
            ),
            "ఆర్డర్ స్థితి పంపిణీ: " + "; ".join(
                f"{status}: {count}" for status, count in sorted(order_status_counts.items())
            ),
            "",
            "వివరణాత్మక కనుగొనులు",
        ]
        cause = "అందుబాటులో ఉన్న రికార్డుల ఆధారంగా SLA breach కారణం నిర్ణయించలేము."
    else:
        lines = [
            "Summary",
            f"Total delivery records: {total}",
            f"Breached: {breached}",
            f"AT_RISK: {at_risk}",
            f"ON_TIME: {on_time}",
            f"Other or unclassified SLA status: {unclassified}",
        ]
        cause = "The cause of any SLA breach cannot be determined from the available records."

    for record in records[:10]:
        finding = (
            f"Order ID UUID: {record.get('order_id') or 'not recorded'}; "
            f"order number: {record.get('order_number') or 'not recorded'}; "
            f"SLA {record.get('sla_status') or 'not recorded'}; "
            f"order status {record.get('order_status') or 'not recorded'}; "
            f"delivery status {record.get('delivery_status') or 'not recorded'}; "
            f"promised delivery {record.get('promised_delivery_at') or 'not recorded'}; "
            f"actual delivery {record.get('delivered_at') or 'not recorded'}."
        )
        if language == "hi":
            finding = finding.replace("not recorded", "रिकॉर्ड नहीं है")
            finding = finding.replace("Order ID UUID:", "ऑर्डर ID UUID:")
            finding = finding.replace("order number:", "ऑर्डर नंबर:")
            finding = finding.replace("order status ", "ऑर्डर स्थिति ")
            finding = finding.replace("delivery status ", "डिलीवरी स्थिति ")
            finding = finding.replace("promised delivery", "अनुमानित डिलीवरी")
            finding = finding.replace("actual delivery", "वास्तविक डिलीवरी")
        elif language == "te":
            finding = finding.replace("not recorded", "రికార్డ్ చేయబడలేదు")
            finding = finding.replace("Order ID UUID:", "ఆర్డర్ ID UUID:")
            finding = finding.replace("order number:", "ఆర్డర్ నంబర్:")
            finding = finding.replace("order status ", "ఆర్డర్ స్థితి ")
            finding = finding.replace("delivery status ", "డెలివరీ స్థితి ")
            finding = finding.replace("promised delivery", "ప్రామిస్ చేసిన డెలివరీ")
            finding = finding.replace("actual delivery", "వాస్తవ డెలివరీ")
        lines.append("- " + finding)

    if len(records) > 10:
        if language == "hi":
            lines.append(f"रिकॉर्ड-स्तर के निष्कर्ष {len(records)} में से 10 रिकॉर्ड दिखाते हैं.")
        elif language == "te":
            lines.append(f"రికార్డ్-స్థాయి కనుగొనులు మొత్తం {len(records)}లో 10 రికార్డులను చూపుతాయి.")
        else:
            lines.append(f"Record-level findings cover 10 of {total} records.")

    if language == "hi":
        lines.extend(["", "परिचालन जोखिम", cause, "", "सुझाए गए अगले चरण", "रिकॉर्ड किए गए SLA स्थिति और डिलीवरी टाइमस्टैम्प की समीक्षा करें."])
    elif language == "te":
        lines.extend(["", "కార్యాచరణ ప్రమాదాలు", cause, "", "సూచించిన తదుపరి చర్యలు", "రికార్డ్ చేసిన SLA స్థితి మరియు డెలివరీ సమయముద్రలను పరిశీలించండి."])
    else:
        lines.extend(["", "Operational Risks", cause, "", "Recommended Actions", "Review the recorded SLA status and delivery timestamps."])
    return "\n".join(lines)


def build_exception_context(records: list[dict], detailed: bool) -> str:
    if not records:
        return "No exception records were retrieved."

    unresolved = [r for r in records if is_unresolved_exception(r)]
    resolved = [r for r in records if not is_unresolved_exception(r)]

    lines = [
        f"Total exceptions: {len(records)}",
        f"Unresolved exceptions: {len(unresolved)}",
        f"Resolved exceptions: {len(resolved)}",
    ]

    if detailed and unresolved:
        lines.append("")
        lines.append("Unresolved exceptions:")

        for record in unresolved[:10]:
            lines.append(
                f"- Exception ID: {record.get('exception_id') or 'not recorded'}; "
                f"Order ID UUID: {record.get('order_id') or 'not recorded'}; "
                f"order number: {record.get('order_number') or 'not recorded'}; "
                f"{readable_status(record.get('exception_type'))}, "
                f"{readable_status(record.get('severity'))} severity, "
                f"status {readable_status(record.get('exception_status'))}. "
                f"{record.get('description', '')}"
            )

    return "\n".join(lines)


def build_partner_context(records: list[dict]) -> str:
    if not records:
        return "No delivery partner records were retrieved."

    lines = [f"Total delivery partners: {len(records)}"]

    for record in records[:10]:
        lines.append(
            f"- {record.get('partner_name', 'Unknown partner')}: "
            f"availability {readable_status(record.get('availability_status'))}, "
            f"total deliveries {record.get('total_deliveries', 0)}, "
            f"active deliveries {record.get('active_deliveries', 0)}, "
            f"completed deliveries {record.get('completed_deliveries', 0)}."
        )

    return "\n".join(lines)


def build_performance_context(records: list[dict]) -> str:
    if not records:
        return "No partner performance records were retrieved."

    lines = [f"Total partner performance records: {len(records)}"]

    for record in records[:10]:
        completed = record.get("completed_deliveries")
        on_time_completed = record.get("on_time_completed_deliveries")
        rate = record.get("on_time_delivery_rate")

        if completed == 0:
            rate_text = "Unavailable (0 completed deliveries; no denominator)"
        elif (
            completed is None
            or on_time_completed is None
            or rate is None
        ):
            rate_text = (
                "Unavailable (completed-delivery denominator or "
                "on-time completed count is missing)"
            )
        else:
            rate_text = (
                f"{rate}% ({on_time_completed} of {completed} "
                "completed deliveries)"
            )

        lines.append(
            f"- {record.get('partner_name', 'Unknown partner')}: "
            f"total deliveries {record.get('total_deliveries', 0)}, "
            f"completed {record.get('completed_deliveries', 0)}, "
            f"breached {record.get('breached_sla_deliveries', 0)}, "
            f"at risk {record.get('at_risk_deliveries', 0)}, "
            f"on-time rate {rate_text}."
        )

    return "\n".join(lines)


def clean_response(response: str) -> str:
    """Remove escaped Markdown and formatting markers for plain-text UI."""

    text = response.strip()

    replacements = {
        r"\###": "",
        r"\##": "",
        r"\#": "",
        r"\*\*": "",
        r"\*": "",
        "**": "",
        "__": "",
    }

    for old, new in replacements.items():
        text = text.replace(old, new)

    return text.strip()


def simple_conversation_response(
    question: str,
    language: str = "en",
) -> str | None:
    normalized = unicodedata.normalize("NFC", question.casefold())
    normalized = re.sub(r"\s+", " ", normalized).strip()
    normalized = normalized.strip(" \t\r\n!?,.;:।॥。！？、")
    greetings = {
        "en": {
            "hello",
            "hi",
            "hey",
            "good morning",
            "good afternoon",
            "good evening",
        },
        "hi": {"नमस्ते", "नमस्कार", "हाय", "हेलो", "हैलो"},
        "te": {"హలో", "నమస్కారం", "హాయ్"},
    }
    if normalized in set().union(*greetings.values()):
        greeting_responses = {
            "en": (
                "Hello! 👋 Welcome to MacroOps AI. I'm here to help you "
                "understand your operations, track orders and deliveries, "
                "monitor SLA performance, investigate exceptions, and "
                "explore operational insights. What would you like to know today?"
            ),
            "hi": (
                "नमस्ते! 👋 MacroOps AI में आपका स्वागत है। मैं ऑर्डर और "
                "डिलीवरी की स्थिति समझने, SLA प्रदर्शन देखने, समस्याओं की "
                "जाँच करने और ऑपरेशनल जानकारी प्राप्त करने में आपकी मदद "
                "कर सकता हूँ। आज आप क्या जानना चाहेंगे?"
            ),
            "te": (
                "నమస్కారం! 👋 MacroOps AIకి స్వాగతం. ఆర్డర్లు, డెలివరీల "
                "స్థితి తెలుసుకోవడం, SLA పనితీరును పర్యవేక్షించడం, సమస్యలను "
                "విశ్లేషించడం మరియు కార్యకలాపాలకు సంబంధించిన సమాచారాన్ని "
                "పొందడంలో నేను మీకు సహాయం చేయగలను. ఈరోజు మీరు ఏమి "
                "తెలుసుకోవాలనుకుంటున్నారు?"
            ),
        }
        return greeting_responses.get(language, greeting_responses["en"])

    introduction = (
        "I'm MacroOps AI, your AI-powered fulfillment and last-mile "
        "operations assistant. I can help you understand delivery "
        "performance, monitor SLAs, investigate exceptions, and explore "
        "operational insights. How can I help you today?"
    )

    responses = {
        "hello there": f"Hello! {introduction}",
        "hi there": f"Hi! {introduction}",
        "good morning": f"Good morning! {introduction}",
        "good afternoon": f"Good afternoon! {introduction}",
        "good evening": f"Good evening! {introduction}",
        "thank you": "You're welcome! Let me know if you have a fulfillment or last-mile operations question.",
        "thanks": "You're welcome! Let me know if you have a fulfillment or last-mile operations question.",
        "thanks a lot": "You're welcome! Let me know if you have a fulfillment or last-mile operations question.",
        "thank you very much": "You're welcome! Let me know if you have a fulfillment or last-mile operations question.",
        "how are you": "I'm here and ready to help with fulfillment and last-mile operations.",
        "how are you doing": "I'm here and ready to help with fulfillment and last-mile operations.",
        "how's it going": "I'm here and ready to help with fulfillment and last-mile operations.",
        "what can you do": "I can help answer questions about fulfillment and last-mile operations.",
    }

    result = responses.get(normalized)
    if result is None:
        return None
    if language == "hi":
        if normalized in {"thank you", "thanks", "thanks a lot", "thank you very much"}:
            return "धन्यवाद! मैं फुलफिलमेंट और लास्ट-माइल संचालन के बारे में आपकी मदद कर सकता हूं।"
        return "मैं फुलफिलमेंट और लास्ट-माइल संचालन के बारे में मदद करने के लिए यहां हूं।"
    if language == "te":
        if normalized in {"thank you", "thanks", "thanks a lot", "thank you very much"}:
            return "ధన్యవాదాలు! ఫుల్ఫిల్మెంట్ మరియు లాస్ట్-మైల్ కార్యకలాపాల గురించి నేను సహాయం చేయగలను."
        return "ఫుల్ఫిల్మెంట్ మరియు లాస్ట్-మైల్ కార్యకలాపాల గురించి సహాయం చేయడానికి నేను ఇక్కడ ఉన్నాను."
    return result


_EVIDENCE_CONTEXT_LABELS = {
    "en": {
        "orchestration_status": "Orchestration status",
        "evidence_coverage": "Evidence coverage",
        "source_limitations": "Verified source limitations",
        "evidence_facts": "Evidence facts",
        "evidence_kind": "Evidence kind",
        "source_tool": "Source tool",
        "source_service": "Source service",
        "record_type": "Record type",
        "record_id": "Record ID",
        "field": "Field",
        "value": "Value",
        "retrieved_at": "Retrieved at",
        "derivation": "Derivation",
        "prediction_classification": (
            "Prediction classification: EXPERIMENTAL PREDICTION; "
            "not an observed status."
        ),
        "model_identifier": "Model identifier",
        "model_version": "Model version",
        "prediction_point": "Prediction point",
        "prediction_threshold": "Prediction threshold",
        "experimental_notice": "Experimental notice",
        "not_supplied": "not supplied",
        "no_evidence": "No evidence facts were returned.",
        "verified_data": "Verified operational data",
        "unavailable_information": "Unavailable information",
    },
    "hi": {
        "orchestration_status": "समन्वय स्थिति",
        "evidence_coverage": "साक्ष्य कवरेज",
        "source_limitations": "सत्यापित स्रोत सीमाएँ",
        "evidence_facts": "साक्ष्य तथ्य",
        "evidence_kind": "साक्ष्य प्रकार",
        "source_tool": "स्रोत टूल",
        "source_service": "स्रोत सेवा",
        "record_type": "रिकॉर्ड प्रकार",
        "record_id": "रिकॉर्ड ID",
        "field": "फ़ील्ड",
        "value": "मान",
        "retrieved_at": "प्राप्ति समय",
        "derivation": "गणना का आधार",
        "prediction_classification": (
            "पूर्वानुमान वर्गीकरण: EXPERIMENTAL PREDICTION; "
            "यह observed status नहीं है।"
        ),
        "model_identifier": "मॉडल पहचानकर्ता",
        "model_version": "मॉडल संस्करण",
        "prediction_point": "पूर्वानुमान बिंदु",
        "prediction_threshold": "पूर्वानुमान सीमा",
        "experimental_notice": "प्रयोगात्मक सूचना",
        "not_supplied": "उपलब्ध नहीं कराया गया",
        "no_evidence": "कोई साक्ष्य तथ्य प्राप्त नहीं हुए।",
        "verified_data": "सत्यापित परिचालन डेटा",
        "unavailable_information": "अनुपलब्ध जानकारी",
    },
    "te": {
        "orchestration_status": "సమన్వయ స్థితి",
        "evidence_coverage": "సాక్ష్యాల పరిధి",
        "source_limitations": "ధృవీకరించిన మూల పరిమితులు",
        "evidence_facts": "సాక్ష్య వివరాలు",
        "evidence_kind": "సాక్ష్య రకం",
        "source_tool": "మూల టూల్",
        "source_service": "మూల సేవ",
        "record_type": "రికార్డు రకం",
        "record_id": "రికార్డు ID",
        "field": "ఫీల్డ్",
        "value": "విలువ",
        "retrieved_at": "పొందిన సమయం",
        "derivation": "గణన ఆధారం",
        "prediction_classification": (
            "అంచనా వర్గీకరణ: EXPERIMENTAL PREDICTION; "
            "ఇది observed status కాదు."
        ),
        "model_identifier": "మోడల్ గుర్తింపు",
        "model_version": "మోడల్ వెర్షన్",
        "prediction_point": "అంచనా సమయం",
        "prediction_threshold": "అంచనా పరిమితి",
        "experimental_notice": "ప్రయోగాత్మక గమనిక",
        "not_supplied": "అందించలేదు",
        "no_evidence": "సాక్ష్య వివరాలు ఏవీ అందలేదు.",
        "verified_data": "ధృవీకరించిన కార్యాచరణ సమాచారం",
        "unavailable_information": "అందుబాటులో లేని సమాచారం",
    },
}

_LOCALIZED_SOURCE_WARNINGS = {
    "hi": {
        "Partner profile data is unavailable.": "पार्टनर प्रोफ़ाइल डेटा उपलब्ध नहीं है।",
        "Partner performance data is unavailable.": "पार्टनर प्रदर्शन डेटा उपलब्ध नहीं है।",
        "Some partner data is unavailable.": "पार्टनर का कुछ डेटा उपलब्ध नहीं है।",
        "Some requested tool data is unavailable.": "अनुरोधित टूल का कुछ डेटा उपलब्ध नहीं है।",
        "operations overview data is unavailable.": "संचालन अवलोकन डेटा उपलब्ध नहीं है।",
        "SLA orders data is unavailable.": "SLA ऑर्डर डेटा उपलब्ध नहीं है।",
        "SLA risk predictions data is unavailable.": "SLA जोखिम पूर्वानुमान डेटा उपलब्ध नहीं है।",
        "order-scoped exceptions data is unavailable.": "ऑर्डर-सीमित अपवाद डेटा उपलब्ध नहीं है।",
        "delivery overview data is unavailable.": "डिलीवरी अवलोकन डेटा उपलब्ध नहीं है।",
        "order delivery records data is unavailable.": "ऑर्डर डिलीवरी रिकॉर्ड उपलब्ध नहीं हैं।",
        "partner records data is unavailable.": "पार्टनर रिकॉर्ड उपलब्ध नहीं हैं।",
    },
    "te": {
        "Partner profile data is unavailable.": "పార్ట్నర్ ప్రొఫైల్ సమాచారం అందుబాటులో లేదు.",
        "Partner performance data is unavailable.": "పార్ట్నర్ పనితీరు సమాచారం అందుబాటులో లేదు.",
        "Some partner data is unavailable.": "కొంత పార్ట్నర్ సమాచారం అందుబాటులో లేదు.",
        "Some requested tool data is unavailable.": "అభ్యర్థించిన టూల్ సమాచారం కొంత అందుబాటులో లేదు.",
        "operations overview data is unavailable.": "కార్యాచరణ అవలోకన సమాచారం అందుబాటులో లేదు.",
        "SLA orders data is unavailable.": "SLA ఆర్డర్ సమాచారం అందుబాటులో లేదు.",
        "SLA risk predictions data is unavailable.": "SLA ప్రమాద అంచనా సమాచారం అందుబాటులో లేదు.",
        "order-scoped exceptions data is unavailable.": "ఆర్డర్‌కు సంబంధించిన మినహాయింపు సమాచారం అందుబాటులో లేదు.",
        "delivery overview data is unavailable.": "డెలివరీ అవలోకన సమాచారం అందుబాటులో లేదు.",
        "order delivery records data is unavailable.": "ఆర్డర్ డెలివరీ రికార్డులు అందుబాటులో లేవు.",
        "partner records data is unavailable.": "పార్ట్నర్ రికార్డులు అందుబాటులో లేవు.",
    },
}

_GENERIC_LOCALIZED_SOURCE_WARNINGS = {
    "hi": "कुछ स्रोतों से मिली जानकारी उपलब्ध नहीं है।",
    "te": "కొన్ని మూలాల సమాచారం అందుబాటులో లేదు.",
}


def _localized_source_warning(warning: str, language: str) -> str:
    localized_warnings = _LOCALIZED_SOURCE_WARNINGS.get(language, {})
    if warning in localized_warnings:
        return localized_warnings[warning]
    return _GENERIC_LOCALIZED_SOURCE_WARNINGS.get(language, warning)


def _grounded_evidence_context(
    result: GroundedAnswerResult,
    language: str = "en",
) -> str:
    evidence = filter_evidence_for_synthesis(result.evidence)
    labels = _EVIDENCE_CONTEXT_LABELS.get(
        language,
        _EVIDENCE_CONTEXT_LABELS["en"],
    )
    lines = [
        f"{labels['orchestration_status']}: {result.status}",
        f"{labels['evidence_coverage']}: {result.evidence_coverage}",
    ]
    if result.warnings:
        lines.extend(["", f"{labels['source_limitations']}:"])
        lines.extend(
            f"- {_localized_source_warning(warning, language)}"
            for warning in result.warnings
        )

    lines.extend(["", f"{labels['evidence_facts']}:"])
    if not evidence:
        lines.append(labels["no_evidence"])
    for fact in evidence:
        lines.extend([
            f"{labels['evidence_kind']}: {fact.kind}",
            f"{labels['source_tool']}: {fact.source_tool.value}",
            f"{labels['source_service']}: {fact.source_service}",
            f"{labels['record_type']}: {fact.record_type}",
            f"{labels['record_id']}: {fact.record_id or labels['not_supplied']}",
            f"{labels['field']}: {fact.field}",
            f"{labels['value']}: " + json.dumps(
                fact.value,
                ensure_ascii=False,
                sort_keys=True,
                allow_nan=False,
            ),
            f"{labels['retrieved_at']}: {fact.retrieved_at.isoformat()}",
        ])
        if fact.derivation:
            lines.append(f"{labels['derivation']}: {fact.derivation}")
        if fact.prediction:
            lines.extend([
                labels["prediction_classification"],
                f"{labels['model_identifier']}: {fact.prediction.model_identifier}",
                f"{labels['model_version']}: {fact.prediction.model_version}",
                f"{labels['prediction_point']}: {fact.prediction.prediction_point}",
                f"{labels['prediction_threshold']}: {fact.prediction.threshold}",
                f"{labels['experimental_notice']}: {fact.prediction.notice}",
            ])
        lines.append("")
    return "\n".join(lines).strip()


_RECORD_BOUNDARY_FIELDS = {
    "delivery": "order_id",
    "sla_order": "order_id",
    "exception": "exception_id",
    "delivery_partner": "partner_code",
    "partner_performance": "partner_code",
    "sla_risk_prediction": "order_id",
    "warehouse": "warehouse_code",
}

_SYNTHESIS_FIELDS = {
    "delivery": (
        "order_number", "delivery_id", "order_id", "order_status",
        "delivery_status", "sla_status", "partner_name", "partner_code",
        "promised_delivery_at", "delivered_at", "minutes_overdue",
        "minutes_remaining",
    ),
    "sla_order": (
        "order_number", "order_id", "delivery_id", "order_status",
        "sla_status", "promised_delivery_at", "delivered_at",
        "minutes_overdue", "minutes_remaining",
    ),
    "exception": (
        "exception_id", "order_number", "order_id", "exception_type",
        "severity", "exception_status",
    ),
    "delivery_partner": (
        "partner_name", "partner_code", "availability_status",
        "total_deliveries", "active_deliveries", "completed_deliveries",
    ),
    "sla_risk_prediction": (
        "order_number", "order_id", "predicted_breach",
        "breach_probability", "prediction_timestamp",
    ),
    "delivery_summary": (
        "total_deliveries", "active_deliveries", "completed_deliveries",
        "on_time_completed_deliveries",
        "late_completed_deliveries", "currently_overdue_deliveries",
        "sla_breached_deliveries", "approaching_deadline_deliveries",
        "unknown_delivery_status_deliveries", "unknown_sla_status_deliveries",
        "assigned_active_deliveries", "unassigned_active_deliveries",
        "missing_or_unmatched_partner_active_deliveries",
    ),
    "pagination": ("offset", "limit", "total_records", "has_more"),
    "operational_insight": ("type", "count", "order_numbers"),
    "inventory_summary": (
        "inventory_records", "available_units", "reserved_units",
        "zero_available_records",
    ),
    "inventory_record": (
        "warehouse_code", "product_code", "product_name",
        "available_quantity", "reserved_quantity",
    ),
    "order_status_count": ("status", "count"),
    "warehouse": (
        "warehouse_code", "warehouse_name", "city", "order_count",
        "inventory_records", "available_units", "reserved_units",
        "zero_available_records",
    ),
    "daily_activity": ("date", "orders_created"),
    "fulfillment_workload": (
        "total_tasks", "pending_tasks", "in_progress_tasks",
        "completed_tasks",
    ),
}

_FIELD_LABELS = {
    "order_number": "Order",
    "order_id": "Order ID",
    "delivery_id": "Delivery ID",
    "order_status": "Order status",
    "delivery_status": "Delivery status",
    "sla_status": "SLA status",
    "partner_name": "Partner",
    "partner_code": "Partner code",
    "promised_delivery_at": "Promised delivery",
    "delivered_at": "Delivered at",
    "minutes_overdue": "Minutes overdue",
    "minutes_remaining": "Minutes remaining",
    "exception_id": "Exception ID",
    "exception_type": "Exception type",
    "severity": "Severity",
    "exception_status": "Exception status",
    "availability_status": "availability status",
    "total_deliveries": "Total deliveries",
    "active_deliveries": "Active deliveries",
    "completed_deliveries": "Completed deliveries",
    "late_completed_deliveries": "Late completed deliveries",
    "currently_overdue_deliveries": "Currently overdue deliveries",
    "sla_breached_deliveries": "SLA-breached deliveries",
    "approaching_deadline_deliveries": "Approaching-deadline deliveries",
    "on_time_completed_deliveries": "On-time completed deliveries",
    "unknown_delivery_status_deliveries": "Unknown delivery-status records",
    "unknown_sla_status_deliveries": "Unclassified SLA deliveries",
    "assigned_active_deliveries": "Assigned active deliveries",
    "unassigned_active_deliveries": "Unassigned active deliveries",
    "missing_or_unmatched_partner_active_deliveries": (
        "Active deliveries with missing or unmatched partners"
    ),
    "inventory_records": "Inventory records",
    "available_units": "Available units",
    "reserved_units": "Reserved units",
    "zero_available_records": "Zero-available records",
    "warehouse_code": "Warehouse",
    "warehouse_name": "Warehouse name",
    "product_code": "Product code",
    "product_name": "Product",
    "available_quantity": "Available quantity",
    "reserved_quantity": "Reserved quantity",
    "city": "City",
    "order_count": "Orders",
    "status": "Status",
    "count": "Count",
    "date": "Date",
    "orders_created": "Orders created",
    "total_tasks": "Total tasks",
    "pending_tasks": "Pending tasks",
    "in_progress_tasks": "In-progress tasks",
    "completed_tasks": "Completed tasks",
    "predicted_breach": "Predicted SLA breach",
    "breach_probability": "Predicted breach probability",
    "prediction_timestamp": "Prediction timestamp",
}

_FALLBACK_COPY = {
    "en": {
        "summary": "Summary",
        "findings": "Detailed Findings",
        "risks": "Operational Risks",
        "actions": "Recommended Actions",
        "limitations": "Evidence Limitations",
        "partial": "Only partial operational evidence was retrieved.",
        "no_evidence": (
            "I could not retrieve verified operational evidence for this "
            "question, so I cannot provide a grounded answer."
        ),
        "unavailable": "Some requested operational data is unavailable.",
        "no_actions": "No specific operational action is supported by the returned evidence.",
        "no_cause": "The available evidence does not establish the cause.",
        "calculated": "Calculated",
        "recorded": "Recorded",
        "experimental": "Experimental prediction (not an observed status)",
        "partner_records": "partner performance records",
        "partner_comparison": "Comparison of reported calculated on-time rates",
        "rate": "reported on-time rate",
        "completed": "completed",
        "on_time": "on time",
        "breached": "SLA-breached",
        "at_risk": "at-risk",
        "rate_denominator": (
            "The reported on-time rate uses completed deliveries as its "
            "denominator, not total deliveries."
        ),
        "priority_note": (
            "Comparable partners are prioritized by recorded SLA breaches, "
            "then reported on-time rate."
        ),
        "insufficient_volume": (
            "Not ranked: fewer than two completed deliveries, or the "
            "completed-delivery denominator is missing."
        ),
        "unavailable_rate": "Not ranked by rate: a valid reported rate is unavailable.",
        "individual_attention": (
            "Treat these as individual recorded cases, not a partner trend."
        ),
        "individual_heading": (
            "Insufficient-volume partners with recorded concerns:"
        ),
        "low_volume_heading": "Partners not ranked due to insufficient volume:",
        "individual_case": "(individual case)",
        "review_rate": "Review completed-delivery performance records for",
        "missing_rates": "partner records have no reported on-time rate.",
        "showing": "Showing",
        "of": "of",
        "omitted": "additional records are omitted from this concise fallback.",
        "not_enough": "Not enough partner records with reported rates to compare.",
        "review_breaches": "Review recorded SLA-breached delivery records for",
        "review_risk": "Review delivery records reported as at risk for",
        "breached_orders": "breached-SLA order numbers",
        "at_risk_orders": "at-risk order numbers",
        "breach_references_missing": (
            "breached-SLA order references are unavailable in the returned evidence"
        ),
        "risk_references_missing": (
            "at-risk order references are unavailable in the returned evidence"
        ),
        "retrieved_records": "Retrieved {count} relevant operational record(s).",
        "breached_records": (
            "{count} retrieved record(s) have SLA status BREACHED."
        ),
        "at_risk_records": "{count} retrieved record(s) have SLA status AT_RISK.",
        "unresolved_records": (
            "{count} retrieved exception record(s) are unresolved."
        ),
        "review_breach": "Review the recorded SLA breach for {identity}.",
        "review_exception": "Review the unresolved exception for {identity}.",
    },
    "hi": {
        "summary": "सारांश",
        "findings": "विस्तृत निष्कर्ष",
        "risks": "परिचालन जोखिम",
        "actions": "सुझाए गए अगले चरण",
        "limitations": "साक्ष्य सीमाएँ",
        "partial": "केवल आंशिक परिचालन साक्ष्य प्राप्त हुआ।",
        "no_evidence": (
            "इस प्रश्न के लिए सत्यापित परिचालन साक्ष्य प्राप्त नहीं हुआ, "
            "इसलिए मैं प्रमाण-आधारित उत्तर नहीं दे सकता।"
        ),
        "unavailable": "कुछ अनुरोधित परिचालन डेटा उपलब्ध नहीं है।",
        "no_actions": "प्राप्त साक्ष्य किसी विशिष्ट परिचालन कार्रवाई का समर्थन नहीं करता।",
        "no_cause": "उपलब्ध साक्ष्य कारण स्थापित नहीं करता।",
        "calculated": "गणना किया गया",
        "recorded": "रिकॉर्ड किया गया",
        "experimental": "प्रयोगात्मक पूर्वानुमान (देखी गई स्थिति नहीं)",
        "partner_records": "पार्टनर प्रदर्शन रिकॉर्ड",
        "partner_comparison": "रिपोर्ट की गई गणना-आधारित समय-पर दरों की तुलना",
        "rate": "रिपोर्ट की गई समय-पर दर",
        "completed": "पूर्ण",
        "on_time": "समय पर",
        "breached": "SLA उल्लंघन",
        "at_risk": "जोखिम में",
        "rate_denominator": "रिपोर्ट की गई समय-पर दर का हर पूर्ण डिलीवरी है, कुल डिलीवरी नहीं।",
        "priority_note": "तुलनीय पार्टनरों को पहले दर्ज SLA उल्लंघनों और फिर रिपोर्ट की गई समय-पर दर के आधार पर प्राथमिकता दी गई है।",
        "insufficient_volume": "रैंक नहीं किया गया: दो से कम पूर्ण डिलीवरी हैं या पूर्ण-डिलीवरी हर उपलब्ध नहीं है।",
        "unavailable_rate": "दर के आधार पर रैंक नहीं किया गया: मान्य रिपोर्ट की गई दर उपलब्ध नहीं है।",
        "individual_attention": "इन्हें पार्टनर के रुझान के बजाय अलग-अलग दर्ज मामले मानें।",
        "individual_heading": "दर्ज चिंताओं वाले कम-मात्रा पार्टनर:",
        "low_volume_heading": "अपर्याप्त मात्रा के कारण रैंक नहीं किए गए पार्टनर:",
        "individual_case": "(व्यक्तिगत मामला)",
        "review_rate": "पूर्ण डिलीवरी प्रदर्शन रिकॉर्ड की समीक्षा करें:",
        "missing_rates": "पार्टनर रिकॉर्ड में रिपोर्ट की गई समय-पर दर उपलब्ध नहीं है।",
        "showing": "दिखाए गए",
        "of": "में से",
        "omitted": "अतिरिक्त रिकॉर्ड इस संक्षिप्त उत्तर में शामिल नहीं हैं।",
        "not_enough": "तुलना के लिए रिपोर्ट की गई दर वाले पर्याप्त पार्टनर रिकॉर्ड नहीं हैं।",
        "review_breaches": "इनके रिकॉर्ड किए गए SLA-उल्लंघन डिलीवरी रिकॉर्ड की समीक्षा करें:",
        "review_risk": "इनके जोखिम में रिपोर्ट किए गए डिलीवरी रिकॉर्ड की समीक्षा करें:",
        "breached_orders": "SLA-उल्लंघन वाले ऑर्डर नंबर",
        "at_risk_orders": "जोखिम वाले ऑर्डर नंबर",
        "breach_references_missing": (
            "प्राप्त साक्ष्य में SLA-उल्लंघन वाले ऑर्डर संदर्भ उपलब्ध नहीं हैं"
        ),
        "risk_references_missing": (
            "प्राप्त साक्ष्य में जोखिम वाले ऑर्डर संदर्भ उपलब्ध नहीं हैं"
        ),
        "retrieved_records": "{count} संबंधित परिचालन रिकॉर्ड प्राप्त हुए।",
        "breached_records": (
            "{count} प्राप्त रिकॉर्ड में SLA स्थिति BREACHED दर्ज है।"
        ),
        "at_risk_records": (
            "{count} प्राप्त रिकॉर्ड में SLA स्थिति AT_RISK दर्ज है।"
        ),
        "unresolved_records": (
            "{count} प्राप्त अपवाद रिकॉर्ड अनसुलझे हैं।"
        ),
        "review_breach": "दर्ज SLA उल्लंघन की समीक्षा करें: {identity}।",
        "review_exception": "अनसुलझे अपवाद की समीक्षा करें: {identity}।",
    },
    "te": {
        "summary": "సారాంశం",
        "findings": "వివరణాత్మక కనుగొనులు",
        "risks": "కార్యాచరణ ప్రమాదాలు",
        "actions": "సూచించిన తదుపరి చర్యలు",
        "limitations": "ఆధార పరిమితులు",
        "partial": "పాక్షిక కార్యాచరణ ఆధారాలు మాత్రమే లభించాయి.",
        "no_evidence": (
            "ఈ ప్రశ్నకు ధృవీకరించిన కార్యాచరణ ఆధారాలు లభించలేదు; "
            "అందువల్ల ఆధారపూర్వక సమాధానం ఇవ్వలేను."
        ),
        "unavailable": "అభ్యర్థించిన కొంత కార్యాచరణ సమాచారం అందుబాటులో లేదు.",
        "no_actions": "లభించిన ఆధారాలు నిర్దిష్ట కార్యాచరణ చర్యకు మద్దతు ఇవ్వవు.",
        "no_cause": "లభించిన ఆధారాలు కారణాన్ని నిర్ధారించవు.",
        "calculated": "లెక్కించిన",
        "recorded": "నమోదైన",
        "experimental": "ప్రయోగాత్మక అంచనా (గమనించిన స్థితి కాదు)",
        "partner_records": "పార్ట్నర్ పనితీరు రికార్డులు",
        "partner_comparison": "నివేదించిన లెక్కించిన సమయపాలన రేట్ల పోలిక",
        "rate": "నివేదించిన సమయపాలన రేటు",
        "completed": "పూర్తైన",
        "on_time": "సమయానికి",
        "breached": "SLA ఉల్లంఘన",
        "at_risk": "ప్రమాదంలో",
        "rate_denominator": "నివేదించిన సమయపాలన రేటు హారం పూర్తి డెలివరీలు; మొత్తం డెలివరీలు కాదు.",
        "priority_note": "పోల్చదగిన పార్ట్నర్లకు ముందుగా నమోదైన SLA ఉల్లంఘనలు, ఆపై నివేదించిన సమయపాలన రేటు ఆధారంగా ప్రాధాన్యత ఇచ్చాం.",
        "insufficient_volume": "రాంక్ చేయలేదు: రెండు కంటే తక్కువ పూర్తి డెలివరీలు ఉన్నాయి లేదా పూర్తి డెలివరీల హారం లేదు.",
        "unavailable_rate": "రేటు ఆధారంగా రాంక్ చేయలేదు: చెల్లుబాటు అయ్యే నివేదించిన రేటు లేదు.",
        "individual_attention": "వీటిని పార్ట్నర్ ధోరణిగా కాకుండా వ్యక్తిగతంగా నమోదైన కేసులుగా చూడండి.",
        "individual_heading": "నమోదైన ఆందోళనలు ఉన్న తక్కువ-పరిమాణ పార్ట్నర్లు:",
        "low_volume_heading": "తగినంత పరిమాణం లేనందున రాంక్ చేయని పార్ట్నర్లు:",
        "individual_case": "(వ్యక్తిగత కేసు)",
        "review_rate": "పూర్తైన డెలివరీ పనితీరు రికార్డులను సమీక్షించండి:",
        "missing_rates": "పార్ట్నర్ రికార్డులకు నివేదించిన సమయపాలన రేటు లేదు.",
        "showing": "చూపుతున్నవి",
        "of": "లో",
        "omitted": "మరిన్ని రికార్డులు ఈ సంక్షిప్త సమాధానంలో చూపబడలేదు.",
        "not_enough": "పోల్చడానికి నివేదించిన రేట్లు ఉన్న పార్ట్నర్ రికార్డులు సరిపోవు.",
        "review_breaches": "వీరి నమోదైన SLA ఉల్లంఘన డెలివరీ రికార్డులను సమీక్షించండి:",
        "review_risk": "వీరి ప్రమాదంలో ఉన్నట్లు నివేదించిన డెలివరీ రికార్డులను సమీక్షించండి:",
        "breached_orders": "SLA ఉల్లంఘన గల ఆర్డర్ నంబర్లు",
        "at_risk_orders": "ప్రమాదంలో ఉన్న ఆర్డర్ నంబర్లు",
        "breach_references_missing": (
            "పొందిన ఆధారాల్లో SLA ఉల్లంఘన ఆర్డర్ వివరాలు లేవు"
        ),
        "risk_references_missing": (
            "పొందిన ఆధారాల్లో ప్రమాదంలో ఉన్న ఆర్డర్ వివరాలు లేవు"
        ),
        "retrieved_records": "{count} సంబంధిత కార్యాచరణ రికార్డులు పొందబడ్డాయి.",
        "breached_records": (
            "{count} పొందిన రికార్డుల్లో SLA స్థితి BREACHEDగా నమోదైంది."
        ),
        "at_risk_records": (
            "{count} పొందిన రికార్డుల్లో SLA స్థితి AT_RISKగా నమోదైంది."
        ),
        "unresolved_records": (
            "{count} పొందిన మినహాయింపు రికార్డులు పరిష్కారం కాలేదు."
        ),
        "review_breach": "నమోదైన SLA ఉల్లంఘనను సమీక్షించండి: {identity}.",
        "review_exception": "పరిష్కారం కాని మినహాయింపును సమీక్షించండి: {identity}.",
    },
}


def _fallback_copy(language: str) -> dict[str, str]:
    return _FALLBACK_COPY.get(language, _FALLBACK_COPY["en"])


def _evidence_records(result: GroundedAnswerResult) -> list[dict]:
    records: list[dict] = []
    current_by_identity: dict[tuple[str, str | None], dict] = {}
    for fact in filter_evidence_for_synthesis(result.evidence):
        field = fact.field.rsplit(".", 1)[-1]
        identity = (fact.record_type, fact.record_id)
        record = current_by_identity.get(identity)
        boundary_field = _RECORD_BOUNDARY_FIELDS.get(fact.record_type)
        if (
            record is None
            or (field == boundary_field and field in record["fields"])
        ):
            record = {
                "record_type": fact.record_type,
                "record_id": fact.record_id,
                "fields": {},
                "kinds": {},
                "prediction": None,
            }
            records.append(record)
            current_by_identity[identity] = record
        record["fields"][field] = fact.value
        record["kinds"][field] = fact.kind
        if fact.prediction is not None:
            record["prediction"] = fact.prediction
    return records


def _is_number(value: object) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and isfinite(value)
    )


def _partner_performance_records(result: GroundedAnswerResult) -> list[dict]:
    return [
        record for record in _evidence_records(result)
        if record["record_type"] == "partner_performance"
    ]


_MIN_COMPLETED_DELIVERIES_FOR_COMPARISON = 2

_DELIVERY_FALLBACK_LABELS = {
    "en": {
        "scope": "Service-reported delivery aggregates; row-level counts, if shown, cover returned rows only.",
        "total": "Total deliveries",
        "completed": "Completed",
        "active": "Active",
        "on_time": "On-time completed",
        "on_time_rate": "On-time share of completed deliveries",
        "late": "Late-completed",
        "overdue": "Currently overdue",
        "breached": "SLA-breached",
        "at_risk": "Approaching deadline (at-risk)",
        "unknown_delivery": "Unknown delivery status",
        "unknown_sla": "Unknown SLA classification",
        "assigned": "Assigned active",
        "unassigned": "Unassigned active",
        "unmatched": "Active with missing or unmatched partner",
        "missing": "No service-reported delivery summary counts were returned.",
        "page": "Returned delivery rows",
        "of": "of",
        "more_pages": "more pages available",
        "delivery_rows": "Delivery statuses among returned rows",
        "sla_rows": "SLA classifications among returned rows",
        "notable": "Returned rows with notable SLA classifications",
        "order_number": "Order",
        "order_id": "Order ID",
        "delivery_id": "Delivery ID",
        "identity_missing": "Record identity unavailable",
    },
    "hi": {
        "scope": "सेवा द्वारा रिपोर्ट किए गए डिलीवरी समुच्चय; पंक्ति-स्तर की गणनाएँ केवल लौटाई गई पंक्तियों के लिए हैं।",
        "total": "कुल डिलीवरी",
        "completed": "पूर्ण",
        "active": "सक्रिय",
        "on_time": "समय पर पूर्ण",
        "on_time_rate": "पूर्ण डिलीवरी में समय पर डिलीवरी का हिस्सा",
        "late": "देर से पूर्ण",
        "overdue": "वर्तमान में अतिदेय",
        "breached": "SLA उल्लंघन",
        "at_risk": "समय-सीमा निकट (जोखिम में)",
        "unknown_delivery": "अज्ञात डिलीवरी स्थिति",
        "unknown_sla": "अज्ञात SLA वर्गीकरण",
        "assigned": "सक्रिय और असाइन की गई",
        "unassigned": "सक्रिय और असाइन नहीं की गई",
        "unmatched": "सक्रिय; पार्टनर अनुपलब्ध या मेल नहीं खाता",
        "missing": "सेवा द्वारा रिपोर्ट की गई डिलीवरी सारांश गणनाएँ उपलब्ध नहीं हैं।",
        "page": "लौटाई गई डिलीवरी पंक्तियाँ",
        "of": "में से",
        "more_pages": "और पृष्ठ उपलब्ध हैं",
        "delivery_rows": "लौटाई गई पंक्तियों में डिलीवरी स्थितियाँ",
        "sla_rows": "लौटाई गई पंक्तियों में SLA वर्गीकरण",
        "notable": "ध्यान देने योग्य SLA वर्गीकरण वाली लौटाई गई पंक्तियाँ",
        "order_number": "ऑर्डर",
        "order_id": "ऑर्डर ID",
        "delivery_id": "डिलीवरी ID",
        "identity_missing": "रिकॉर्ड पहचान उपलब्ध नहीं",
    },
    "te": {
        "scope": "సేవ నివేదించిన డెలివరీ సమగ్ర లెక్కలు; వరుసల లెక్కలు ఉంటే అవి తిరిగి వచ్చిన వరుసలకే వర్తిస్తాయి.",
        "total": "మొత్తం డెలివరీలు",
        "completed": "పూర్తైనవి",
        "active": "క్రియాశీలం",
        "on_time": "సమయానికి పూర్తైనవి",
        "on_time_rate": "పూర్తైన డెలివరీల్లో సమయపాలన వాటా",
        "late": "ఆలస్యంగా పూర్తైనవి",
        "overdue": "ప్రస్తుతం గడువు దాటినవి",
        "breached": "SLA ఉల్లంఘన",
        "at_risk": "గడువు సమీపంలో (ప్రమాదంలో)",
        "unknown_delivery": "తెలియని డెలివరీ స్థితి",
        "unknown_sla": "తెలియని SLA వర్గీకరణ",
        "assigned": "కేటాయించిన క్రియాశీల డెలివరీలు",
        "unassigned": "కేటాయించని క్రియాశీల డెలివరీలు",
        "unmatched": "పార్ట్నర్ లేని లేదా సరిపోలని క్రియాశీల డెలివరీలు",
        "missing": "సేవ నివేదించిన డెలివరీ సమగ్ర లెక్కలు తిరిగి రాలేదు.",
        "page": "తిరిగి వచ్చిన డెలివరీ వరుసలు",
        "of": "లో",
        "more_pages": "మరిన్ని పేజీలు అందుబాటులో ఉన్నాయి",
        "delivery_rows": "తిరిగి వచ్చిన వరుసల్లో డెలివరీ స్థితులు",
        "sla_rows": "తిరిగి వచ్చిన వరుసల్లో SLA వర్గీకరణలు",
        "notable": "గమనించదగిన SLA వర్గీకరణలతో తిరిగి వచ్చిన వరుసలు",
        "order_number": "ఆర్డర్",
        "order_id": "ఆర్డర్ ID",
        "delivery_id": "డెలివరీ ID",
        "identity_missing": "రికార్డు గుర్తింపు అందుబాటులో లేదు",
    },
}


def _partner_identity(record: dict) -> str:
    fields = record["fields"]
    name = fields.get("partner_name")
    code = fields.get("partner_code") or record.get("record_id")
    if isinstance(name, str) and name.strip() and isinstance(code, str) and code.strip():
        return f"{name} ({code})"
    if isinstance(name, str) and name.strip():
        return name
    if isinstance(code, str) and code.strip():
        return code
    return "Partner identity unavailable"


def _partner_rate(record: dict) -> float | None:
    fields = record["fields"]
    completed = fields.get("completed_deliveries")
    rate = fields.get("on_time_delivery_rate")
    if (
        not _is_number(completed)
        or completed < _MIN_COMPLETED_DELIVERIES_FOR_COMPARISON
        or not _is_number(rate)
        or not 0 <= rate <= 100
    ):
        return None
    return float(rate)


def _partner_count(record: dict, field: str) -> float:
    value = record["fields"].get(field)
    return float(value) if _is_number(value) else 0.0


def _partner_has_sufficient_volume(record: dict) -> bool:
    completed = record["fields"].get("completed_deliveries")
    return (
        _is_number(completed)
        and completed >= _MIN_COMPLETED_DELIVERIES_FOR_COMPARISON
    )


def _ranked_partners(records: list[dict]) -> list[dict]:
    ranked = [
        record for record in records if _partner_rate(record) is not None
    ]
    return sorted(
        ranked,
        key=lambda record: (
            -float(_partner_rate(record)),
            _partner_identity(record).casefold(),
        ),
    )


def _partner_attention_rank(records: list[dict]) -> list[dict]:
    candidates = []
    for record in records:
        if not _partner_has_sufficient_volume(record):
            continue
        rate = _partner_rate(record)
        breaches = _partner_count(record, "breached_sla_deliveries")
        at_risk = _partner_count(record, "at_risk_deliveries")
        if not (breaches > 0 or at_risk > 0 or (rate is not None and rate < 100)):
            continue
        candidates.append(record)

    def priority(record: dict) -> tuple:
        rate = _partner_rate(record)
        breaches = _partner_count(record, "breached_sla_deliveries")
        at_risk = _partner_count(record, "at_risk_deliveries")
        has_breaches_and_low_rate = breaches > 0 and rate is not None and rate < 100
        tier = (
            0 if has_breaches_and_low_rate
            else 1 if breaches > 0
            else 2 if rate is not None and rate < 100
            else 3
        )
        return (
            tier,
            -breaches,
            rate if rate is not None else 101.0,
            -at_risk,
            _partner_identity(record).casefold(),
        )

    return sorted(candidates, key=priority)


def _insufficient_volume_partners(records: list[dict]) -> list[dict]:
    return [
        record for record in records
        if not _partner_has_sufficient_volume(record)
    ]


def _selected_ranked_partners(records: list[dict]) -> list[dict]:
    if len(records) <= 6:
        return records
    selected_indexes = set(range(3)) | set(range(len(records) - 3, len(records)))
    return [record for index, record in enumerate(records) if index in selected_indexes]


def _selected_priority_partners(records: list[dict]) -> list[dict]:
    return records[:6]


def _partner_metrics_line(record: dict, language: str) -> str:
    copy = _fallback_copy(language)
    fields = record["fields"]
    parts = []
    for field, label in (
        ("total_deliveries", "total deliveries"),
        ("completed_deliveries", copy["completed"] + " deliveries"),
        ("on_time_completed_deliveries", copy["on_time"] + " " + copy["completed"]),
        ("on_time_delivery_rate", copy["rate"]),
        ("breached_sla_deliveries", copy["breached"]),
        ("at_risk_deliveries", copy["at_risk"]),
    ):
        value = fields.get(field)
        if field == "on_time_delivery_rate" and _partner_rate(record) is None:
            if _is_number(value) and 0 <= value <= 100:
                parts.append(
                    f"{label}: {value}% ({copy['insufficient_volume']})"
                )
            else:
                parts.append(f"{label}: unavailable for comparison")
        elif _is_number(value):
            parts.append(f"{label}: {value}{'%' if field == 'on_time_delivery_rate' else ''}")
        elif field == "on_time_delivery_rate":
            completed = fields.get("completed_deliveries")
            if _is_number(completed) and completed == 0:
                parts.append(f"{label}: unavailable (0 completed deliveries)")
            elif value is None:
                parts.append(f"{label}: unavailable")
    for field, count_field, label, missing_label in (
        (
            "breached_order_numbers",
            "breached_sla_deliveries",
            copy["breached_orders"],
            copy["breach_references_missing"],
        ),
        (
            "at_risk_order_numbers",
            "at_risk_deliveries",
            copy["at_risk_orders"],
            copy["risk_references_missing"],
        ),
    ):
        values = fields.get(field)
        order_numbers = [
            value.strip()
            for value in values
            if isinstance(value, str) and value.strip()
        ] if isinstance(values, list) else []
        if order_numbers:
            shown = order_numbers[:5]
            parts.append(f"{label}: {', '.join(shown)}")
            if len(order_numbers) > len(shown):
                parts.append(
                    f"{len(order_numbers) - len(shown)} more order reference(s) omitted"
                )
        elif (
            _is_number(fields.get(count_field))
            and fields[count_field] > 0
        ):
            parts.append(missing_label)
    return f"- {_partner_identity(record)}: " + "; ".join(parts)


def _partner_attention_fallback(
    records: list[dict],
    result: GroundedAnswerResult,
    language: str,
) -> str:
    copy = _fallback_copy(language)
    ranked = _partner_attention_rank(records)
    selected = _selected_priority_partners(ranked)
    low_volume_attention = sorted(
        (
            record for record in _insufficient_volume_partners(records)
            if _partner_count(record, "breached_sla_deliveries") > 0
            or _partner_count(record, "at_risk_deliveries") > 0
        ),
        key=lambda record: (
            -_partner_count(record, "breached_sla_deliveries"),
            -_partner_count(record, "at_risk_deliveries"),
            _partner_identity(record).casefold(),
        ),
    )

    lines = [
        copy["summary"],
        copy["priority_note"],
        "",
        copy["findings"],
    ]
    if selected:
        lines.extend(_partner_metrics_line(record, language) for record in selected)
        if len(ranked) > len(selected):
            lines.append(copy["omitted"])
    elif not low_volume_attention:
        lines.append(copy["no_actions"])

    if low_volume_attention:
        lines.extend(["", copy["individual_heading"]])
        lines.extend(
            _partner_metrics_line(record, language)
            for record in low_volume_attention[:6]
        )
        lines.append(copy["individual_attention"])
        if len(low_volume_attention) > 6:
            lines.append(copy["omitted"])

    lines.extend(["", copy["risks"]])
    if not selected and not low_volume_attention:
        lines.append(copy["no_actions"])

    lines.extend(["", copy["actions"]])
    for record in selected[:3]:
        breaches = _partner_count(record, "breached_sla_deliveries")
        at_risk = _partner_count(record, "at_risk_deliveries")
        rate = _partner_rate(record)
        identity = _partner_identity(record)
        if breaches > 0:
            lines.append(f"- {copy['review_breaches']} {identity}.")
        if at_risk > 0:
            lines.append(f"- {copy['review_risk']} {identity}.")
        if breaches == 0 and at_risk == 0 and rate is not None and rate < 100:
            lines.append(f"- {copy['review_rate']} {identity}.")
    for record in low_volume_attention[:3]:
        if _partner_count(record, "breached_sla_deliveries") > 0:
            lines.append(
                f"- {copy['review_breaches']} {_partner_identity(record)} "
                f"{copy['individual_case']}."
            )
        if _partner_count(record, "at_risk_deliveries") > 0:
            lines.append(
                f"- {copy['review_risk']} {_partner_identity(record)} "
                f"{copy['individual_case']}."
            )
    if not selected and not low_volume_attention:
        lines.append(copy["no_actions"])

    limitations = _safe_fallback_warnings(result, language)
    if ranked:
        limitations.append(copy["rate_denominator"])
    if _insufficient_volume_partners(records):
        limitations.append(copy["insufficient_volume"])
    if any(
        _partner_count(record, "breached_sla_deliveries") > 0
        for record in records
    ):
        limitations.append(copy["no_cause"])
    if limitations:
        lines.extend(["", copy["limitations"]])
        lines.extend(f"- {item}" for item in dict.fromkeys(limitations))
    return "\n".join(lines)


def _safe_fallback_warnings(
    result: GroundedAnswerResult,
    language: str,
) -> list[str]:
    copy = _fallback_copy(language)
    known_warnings = set(_LOCALIZED_SOURCE_WARNINGS["hi"]) | set(
        _LOCALIZED_SOURCE_WARNINGS["te"]
    )
    warnings = []
    for warning in result.warnings:
        if warning in known_warnings:
            value = _localized_source_warning(warning, language)
        else:
            value = copy["unavailable"]
        if value not in warnings:
            warnings.append(value)
    if result.status == "partial" or result.evidence_coverage == "partial":
        if copy["partial"] not in warnings:
            warnings.append(copy["partial"])
    return warnings


def _partner_performance_context(
    records: list[dict],
    result: GroundedAnswerResult,
    language: str,
    *,
    attention_requested: bool,
) -> str:
    copy = _fallback_copy(language)
    ranked = _ranked_partners(records)
    insufficient = _insufficient_volume_partners(records)
    missing_rates = [
        record for record in records
        if _partner_has_sufficient_volume(record)
        and _partner_rate(record) is None
    ]
    lines = [f"Partner performance records returned: {len(records)}."]

    if attention_requested:
        priority = _partner_attention_rank(records)
        selected = _selected_priority_partners(priority)
        lines.append(
            "Rank comparable partners first when both breach count is positive "
            "and on-time rate is below 100%; then use higher breach count, "
            "lower rate, and higher at-risk count."
        )
        if selected:
            lines.append("Partner attention ranking:")
            lines.extend(_partner_metrics_line(record, language) for record in selected)
            if len(priority) > len(selected):
                lines.append(
                    f"Showing the {len(selected)} highest-priority partners "
                    f"of {len(priority)} concern records."
                )
        else:
            lines.append(
                "No comparable partner has a recorded breach/at-risk count "
                "or reported on-time rate below 100%."
            )
        lines.append(copy["rate_denominator"])
    else:
        selected = _selected_ranked_partners(ranked)
        if ranked:
            lines.append(f"{copy['partner_comparison']}:")
            lines.extend(
                _partner_metrics_line(record, language)
                for record in selected
            )
            if len(selected) < len(ranked):
                lines.append(
                    f"Showing the highest and lowest reported rates among "
                    f"{len(ranked)} comparable partners."
                )
            lines.append(copy["rate_denominator"])
        else:
            lines.append(copy["not_enough"])

    if insufficient:
        lines.append(
            "Separate partners with insufficient completed-delivery volume:"
        )
        for record in insufficient[:6]:
            lines.append(_partner_metrics_line(record, language))
            lines.append(f"  {copy['insufficient_volume']}")
        if len(insufficient) > 6:
            lines.append(
                f"{len(insufficient) - 6} additional unranked records omitted."
            )
    if missing_rates:
        lines.append("Separate partners with unavailable on-time rates:")
        for record in missing_rates[:6]:
            lines.append(_partner_metrics_line(record, language))
            lines.append(f"  {copy['unavailable_rate']}")
        if len(missing_rates) > 6:
            lines.append(
                f"{len(missing_rates) - 6} additional records omitted."
            )
    lines.extend(f"Evidence limitation: {warning}" for warning in _safe_fallback_warnings(result, language))
    return "\n".join(lines)


_GENERIC_RECORD_TITLES = {
    "delivery": "Delivery",
    "sla_order": "Order delivery",
    "exception": "Exception",
    "delivery_partner": "Delivery partner",
    "delivery_summary": "Delivery summary",
    "inventory_summary": "Inventory summary",
    "inventory_record": "Inventory record",
    "order_status_count": "Order status count",
    "warehouse": "Warehouse",
    "daily_activity": "Daily order activity",
    "fulfillment_workload": "Workload summary",
}

_GENERIC_IDENTITY_FIELDS = {
    "delivery": ("order_number", "delivery_id", "order_id"),
    "sla_order": ("order_number", "order_id", "delivery_id"),
    "exception": ("exception_id", "order_number", "order_id"),
    "delivery_partner": ("partner_name", "partner_code"),
    "sla_risk_prediction": ("order_number", "order_id"),
    "warehouse": ("warehouse_code",),
    "inventory_record": ("product_code", "warehouse_code"),
}


def _format_evidence_record(record: dict, language: str) -> str | None:
    record_type = record["record_type"]
    allowed_fields = _SYNTHESIS_FIELDS.get(record_type, ())
    fields = record["fields"]
    if not allowed_fields:
        return None

    identity_fields = _GENERIC_IDENTITY_FIELDS.get(record_type, ())
    identity_parts = [
        str(fields[field])
        for field in identity_fields
        if isinstance(fields.get(field), (str, int, float))
        and not isinstance(fields.get(field), bool)
    ]
    title = _GENERIC_RECORD_TITLES.get(
        record_type,
        record_type.replace("_", " ").title(),
    )
    heading = title
    if identity_parts:
        heading += " (" + " / ".join(identity_parts) + ")"
    elif record_type == "sla_risk_prediction" and record.get("record_id"):
        heading += f" ({record['record_id']})"

    details = []
    copy = _fallback_copy(language)
    for field in allowed_fields:
        value = fields.get(field)
        if value is None or isinstance(value, (dict, list)):
            continue
        label = _FIELD_LABELS.get(field, field.replace("_", " "))
        kind = record["kinds"].get(field)
        if kind == "computed":
            label = f"{copy['calculated']} {label}"
        elif kind == "predicted":
            label = f"{copy['experimental']}: {label}"
        elif kind == "observed":
            label = f"{copy['recorded']} {label}"
        details.append(f"{label}: {value}")

    if not details:
        return None
    prediction = record.get("prediction")
    if prediction is not None:
        details.append(
            f"Model {prediction.model_identifier} version "
            f"{prediction.model_version}, prediction point "
            f"{prediction.prediction_point}; experimental, not observed."
        )
    return f"- {heading}: " + "; ".join(details)


def _fallback_record_identity(record: dict) -> str:
    fields = record["fields"]
    for field in _GENERIC_IDENTITY_FIELDS.get(record["record_type"], ()):
        value = fields.get(field)
        if isinstance(value, (str, int, float)) and not isinstance(value, bool):
            label = _FIELD_LABELS.get(field, field.replace("_", " "))
            return f"{label} {value}"
    return "record identity unavailable"


def _is_delivery_performance_overview(question: str) -> bool:
    normalized = question.casefold()
    return any(
        phrase in normalized
        for phrase in (
            "delivery performance",
            "delivery overview",
            "delivery performance overview",
            "डिलीवरी प्रदर्शन",
            "డెలివరీ పనితీరు",
        )
    )


def _question_requests_inventory(question: str) -> bool:
    normalized = question.casefold()
    return any(
        term in normalized
        for term in (
            "inventory",
            "warehouse",
            "stock",
            "इन्वेंटरी",
            "गोदाम",
            "స్టాక్",
            "గిడ్డంగి",
        )
    )


def _delivery_performance_context(
    records: list[dict],
    result: GroundedAnswerResult,
    language: str,
    question: str,
) -> str:
    copy = _fallback_copy(language)
    delivery_types = {
        "delivery_summary",
        "delivery",
        "sla_order",
        "pagination",
        "operational_insight",
    }
    relevant = [record for record in records if record["record_type"] in delivery_types]
    summary = next(
        (
            record["fields"] for record in relevant
            if record["record_type"] == "delivery_summary"
        ),
        {},
    )
    pagination = next(
        (
            record["fields"] for record in relevant
            if record["record_type"] == "pagination"
        ),
        {},
    )
    deliveries = [
        record for record in relevant if record["record_type"] == "delivery"
    ]
    sla_records = [
        record for record in relevant if record["record_type"] == "sla_order"
    ]
    lines = [
        "Delivery-specific evidence. Summary values are service-reported "
        "aggregates; counts from delivery rows apply only to the returned page."
    ]
    summary_fields = (
        ("total_deliveries", "Total deliveries"),
        ("completed_deliveries", "Completed deliveries"),
        ("active_deliveries", "Active deliveries"),
        ("on_time_completed_deliveries", "On-time completed deliveries"),
        ("late_completed_deliveries", "Late-completed deliveries"),
        ("currently_overdue_deliveries", "Currently overdue deliveries"),
        ("sla_breached_deliveries", "SLA-breached deliveries"),
        (
            "approaching_deadline_deliveries",
            "Approaching-deadline deliveries (at-risk classification)",
        ),
        ("unknown_delivery_status_deliveries", "Unknown delivery-status deliveries"),
        ("unknown_sla_status_deliveries", "Unknown SLA-classification deliveries"),
        ("assigned_active_deliveries", "Assigned active deliveries"),
        ("unassigned_active_deliveries", "Unassigned active deliveries"),
        (
            "missing_or_unmatched_partner_active_deliveries",
            "Active deliveries with missing or unmatched partners",
        ),
    )
    lines.append("Service-reported delivery summary:")
    summary_lines = [
        f"- {label}: {summary[field]}"
        for field, label in summary_fields
        if _is_number(summary.get(field))
    ]
    lines.extend(summary_lines or ["- No delivery summary counts were returned."])
    if (
        _is_number(summary.get("on_time_completed_deliveries"))
        and _is_number(summary.get("completed_deliveries"))
        and summary["completed_deliveries"] > 0
    ):
        on_time_rate = round(
            summary["on_time_completed_deliveries"]
            / summary["completed_deliveries"]
            * 100,
            1,
        )
        lines.append(
            "Calculated on-time share of completed deliveries: "
            f"{on_time_rate}% "
            f"({summary['on_time_completed_deliveries']} / "
            f"{summary['completed_deliveries']})."
        )

    total_records = pagination.get("total_records")
    has_more = pagination.get("has_more")
    lines.append(
        f"Returned delivery rows: {len(deliveries)}"
        + (
            f" of {total_records} total rows; more pages: {str(has_more).lower()}."
            if _is_number(total_records) and isinstance(has_more, bool)
            else "."
        )
    )
    status_counts = Counter(
        str(record["fields"]["delivery_status"])
        for record in deliveries
        if isinstance(record["fields"].get("delivery_status"), str)
        and record["fields"]["delivery_status"].strip()
    )
    if status_counts:
        lines.append(
            "Delivery-status counts on returned rows only: "
            + ", ".join(
                f"{status}: {count}"
                for status, count in sorted(status_counts.items())
            )
        )
    sla_counts = Counter(
        str(record["fields"]["sla_status"])
        for record in deliveries
        if isinstance(record["fields"].get("sla_status"), str)
        and record["fields"]["sla_status"].strip()
    )
    if sla_counts:
        lines.append(
            "SLA-classification counts on returned rows only: "
            + ", ".join(
                f"{status}: {count}"
                for status, count in sorted(sla_counts.items())
            )
        )

    detail_records = [*deliveries, *sla_records]
    notable = [
        record for record in detail_records
        if record["fields"].get("sla_status") in {"BREACHED", "AT_RISK"}
    ]
    if notable:
        lines.append("Returned records with notable SLA classifications:")
        for record in notable[:5]:
            fields = record["fields"]
            identity = fields.get("order_number") or fields.get("order_id")
            delivery_id = fields.get("delivery_id")
            identifiers = []
            if identity is not None:
                identifiers.append(f"order {identity}")
            if delivery_id is not None:
                identifiers.append(f"delivery {delivery_id}")
            lines.append(
                f"- {', '.join(identifiers) or 'Record identity unavailable'}: "
                f"{fields['sla_status']}"
            )

    limitations = []
    for fact in filter_evidence_for_synthesis(result.evidence):
        if (
            fact.source_tool in {ToolId.DELIVERY_OVERVIEW, ToolId.SLA_ORDERS}
            and fact.field.rsplit(".", 1)[-1] == "data_limitations"
        ):
            values = fact.value if isinstance(fact.value, list) else [fact.value]
            limitations.extend(
                value.strip()
                for value in values
                if isinstance(value, str) and value.strip()
            )
    limitations.extend(_safe_fallback_warnings(result, language))
    if any(
        record["fields"].get("sla_status") == "BREACHED"
        for record in notable
    ):
        limitations.append(copy["no_cause"])
    if limitations:
        lines.append("Delivery evidence limitations:")
        lines.extend(f"- {item}" for item in dict.fromkeys(limitations))

    if _question_requests_inventory(question):
        inventory_records = [
            record for record in records
            if record["record_type"] in {
                "warehouse",
                "inventory_summary",
                "inventory_record",
            }
        ]
        if inventory_records:
            lines.append("Additional requested warehouse/inventory evidence:")
            lines.extend(
                line for record in inventory_records[:5]
                if (line := _format_evidence_record(record, language)) is not None
            )

    return "\n".join(lines)


def _grounded_synthesis_context(
    result: GroundedAnswerResult,
    language: str,
    question: str,
) -> str:
    records = _evidence_records(result)
    if _is_delivery_performance_overview(question):
        return _delivery_performance_context(records, result, language, question)

    partners = [
        record for record in records
        if record["record_type"] == "partner_performance"
    ]
    if partners:
        return _partner_performance_context(
            partners,
            result,
            language,
            attention_requested="attention" in question.casefold(),
        )

    records = [
        record for record in records
        if _format_evidence_record(record, language) is not None
    ]
    lines = [
        f"Retrieved {len(records)} relevant operational record(s).",
        "Summarize only the selected business facts; do not repeat provenance metadata.",
    ]
    shown_records = records[:20]
    lines.extend(
        _format_evidence_record(record, language) or ""
        for record in shown_records
    )
    if len(records) > len(shown_records):
        lines.append(
            f"Only {len(shown_records)} of {len(records)} records are included; "
            "do not generalize beyond the supplied records."
        )
    lines.extend(
        f"Evidence limitation: {warning}"
        for warning in _safe_fallback_warnings(result, language)
    )
    return "\n".join(lines)


def _grounded_prompt(
    question: str,
    language: str,
    evidence_context: str,
) -> str:
    if language == "hi":
        response_language = "Hindi"
        headings = "सारांश\nविस्तृत निष्कर्ष\nपरिचालन जोखिम\nसुझाए गए अगले चरण"
    elif language == "te":
        response_language = "Telugu"
        headings = "సారాంశం\nవివరణాత్మక కనుగొనులు\nకార్యాచరణ ప్రమాదాలు\nసూచించిన తదుపరి చర్యలు"
    else:
        response_language = "English"
        headings = "Summary\nDetailed Findings\nOperational Risks\nRecommended Actions"

    return f"""
You are MacroOps AI, an operational intelligence assistant.

RESPONSE LANGUAGE:
Respond in {response_language}. The selected response language is authoritative.
Preserve relevant UUIDs, order numbers, exception IDs, operational timestamps,
quantities, numeric values, partner names, and canonical status labels exactly.
Do not invent, modify, abbreviate, or infer identifiers or operational facts.
Keep technical labels such as PICK, PACK, SLA, BREACHED, AT_RISK, ON_TIME, and
OPEN readable and unchanged. Do not describe pick/pack tasks; no approved tool
provides order-specific task evidence.

USER QUESTION:
{question}

VERIFIED OPERATIONAL EVIDENCE:
{evidence_context}

GROUNDING INSTRUCTIONS:
1. Answer the user's actual question, using only the evidence above.
2. Do not invent figures, causes, statuses, events, SOPs, GPS information,
   partner capacity, dispatch actions, or unsupported capabilities.
3. Preserve supplied counts and record-level facts. Report calculated
   percentages only when the verified numerator and denominator are available.
4. Distinguish observed facts, calculated values, interpretations, and
   predictions. A predicted fact is not an observed status.
5. Any predicted evidence is experimental. Preserve its model version,
   prediction point, threshold, and experimental notice; never present it as a
   verified result or calibrated production estimate.
6. If evidence coverage is partial, state what source or information is missing
   and do not imply that the available facts cover omitted data.
7. For delivery-performance overviews, use all four sections below. Give a
   substantive summary and relevant findings; include only risks and actions
   grounded in retrieved facts.
8. Do not infer why an SLA breach occurred. If the records do not state a
   cause, say that the cause cannot be determined from the available records.
9. Distinguish resolved exceptions from unresolved exceptions. SLA statuses
   and exception statuses are separate fields.
10. Partner availability does not establish partner capacity. Do not infer
    capacity, workload limits, or ability to accept more deliveries from
    availability status alone.
11. A missing timestamp means it is not present in the retrieved records.
    Never attribute its absence to a data-entry or tracking failure.
12. A breached or overdue SLA establishes only the recorded status and timing.
    Do not describe it as a stall, bottleneck, or execution issue without
    evidence that establishes that cause.
13. For partner on-time rates, use on-time completed deliveries divided by
    completed deliveries. Never use total deliveries as the denominator. If
    the denominator is unavailable or zero, say that the rate is unavailable.
14. Do not claim that any real-world action has been performed. Tie any
    recommendation to the relevant supplied record and omit unsupported
    recommendations.
15. Clearly acknowledge information unavailable in the supplied evidence.
16. For partner-attention questions, prioritize partners with recorded breach
    counts, at-risk counts, or a below-100% reported on-time rate. Compare
    on-time rates only when at least two completed deliveries are evidenced;
    label lower or missing denominators separately rather than ranking them.
    Explain recorded counts and include returned order numbers when available.
    Recommend review of the highest-priority recorded concerns. If references
    or metrics are missing, say so; do not infer causes.

FORMATTING:
Use plain text only. Do not use Markdown symbols, hashtags, asterisks, or
backslashes. Use these localized headings on separate lines when an overview
or multi-part analysis is requested:
{headings}
Keep the answer concise. Summarize related records and metrics instead of
enumerating every field. Do not repeat evidence/provenance labels, source
tool or service names, record metadata, retrieval timestamps, or derivations.
Use concise bullet points for supported recommendations. Return only the answer.
""".strip()


def _verified_evidence_fallback(
    result: GroundedAnswerResult,
    language: str,
    question: str,
) -> str:
    copy = _fallback_copy(language)
    records = _evidence_records(result)
    if _is_delivery_performance_overview(question):
        return _delivery_performance_fallback(result, language)

    partner_records = [
        record for record in records
        if record["record_type"] == "partner_performance"
    ]

    lines = [copy["summary"]]
    if partner_records:
        if "attention" in question.casefold():
            return _partner_attention_fallback(
                partner_records,
                result,
                language,
            )
        ranked = _ranked_partners(partner_records)
        if len(ranked) > 1:
            lines.append(
                f"{copy['partner_comparison']}: {len(ranked)} rated partners. "
                f"Highest: {_partner_identity(ranked[0])} "
                f"({ranked[0]['fields']['on_time_delivery_rate']}%); "
                f"lowest: {_partner_identity(ranked[-1])} "
                f"({ranked[-1]['fields']['on_time_delivery_rate']}%)."
            )
        elif ranked:
            lines.append(
                f"One partner has a reported calculated on-time rate: "
                f"{_partner_identity(ranked[0])} "
                f"({ranked[0]['fields']['on_time_delivery_rate']}%). "
                f"{copy['not_enough']}"
            )
        else:
            lines.append(
                f"{len(partner_records)} {copy['partner_records']}; "
                f"{copy['not_enough']}"
            )

        lines.extend(["", copy["findings"]])
        selected = _selected_ranked_partners(ranked)
        if selected:
            lines.extend(
                _partner_metrics_line(record, language)
                for record in selected
            )
        insufficient = _insufficient_volume_partners(partner_records)
        if insufficient:
            lines.extend(["", copy["low_volume_heading"]])
            lines.extend(
                _partner_metrics_line(record, language)
                for record in insufficient[:6]
            )
            lines.append(copy["insufficient_volume"])
            if len(insufficient) > 6:
                lines.append(copy["omitted"])

        missing_rates = len(partner_records) - len(ranked) - len(insufficient)
        if missing_rates:
            lines.append(f"- {missing_rates} {copy['missing_rates']}")
        if len(selected) < len(partner_records):
            lines.append(
                f"- {copy['showing']} {len(selected)} {copy['of']} "
                f"{len(partner_records)}. {copy['omitted']}"
            )

        breached = sorted(
            [
                record for record in partner_records
            if _is_number(record["fields"].get("breached_sla_deliveries"))
            and record["fields"]["breached_sla_deliveries"] > 0
            ],
            key=lambda record: (
                -_partner_count(record, "breached_sla_deliveries"),
                -_partner_count(record, "at_risk_deliveries"),
                _partner_rate(record) if _partner_rate(record) is not None else 101.0,
                _partner_identity(record).casefold(),
            ),
        )
        at_risk = sorted(
            [
                record for record in partner_records
            if _is_number(record["fields"].get("at_risk_deliveries"))
            and record["fields"]["at_risk_deliveries"] > 0
            ],
            key=lambda record: (
                -_partner_count(record, "breached_sla_deliveries"),
                -_partner_count(record, "at_risk_deliveries"),
                _partner_rate(record) if _partner_rate(record) is not None else 101.0,
                _partner_identity(record).casefold(),
            ),
        )
        lines.extend(["", copy["risks"]])
        if breached:
            lines.append(
                f"{len(breached)} partner record(s) include a recorded "
                f"{copy['breached']} count. {copy['no_cause']}"
            )
        if at_risk:
            lines.append(
                f"{len(at_risk)} partner record(s) include a recorded "
                f"{copy['at_risk']} count."
            )
        if not breached and not at_risk:
            lines.append(copy["no_actions"])

        lines.extend(["", copy["actions"]])
        for record in breached[:3]:
            lines.append(f"- {copy['review_breaches']} {_partner_identity(record)}.")
        for record in at_risk[:3]:
            lines.append(f"- {copy['review_risk']} {_partner_identity(record)}.")
        if not breached and not at_risk:
            lines.append(copy["no_actions"])

        limitations = _safe_fallback_warnings(result, language)
        if ranked:
            limitations.append(copy["rate_denominator"])
        if breached:
            limitations.append(copy["no_cause"])
        if limitations:
            lines.extend(["", copy["limitations"]])
            lines.extend(f"- {item}" for item in dict.fromkeys(limitations))
        return "\n".join(lines)

    visible_records = [
        (record, _format_evidence_record(record, language))
        for record in records
    ]
    visible_records = [
        (record, line) for record, line in visible_records if line is not None
    ]
    lines.append(
        copy["retrieved_records"].format(count=len(visible_records))
    )
    lines.extend(["", copy["findings"]])
    shown_records = visible_records[:6]
    if shown_records:
        lines.extend(line for _, line in shown_records)
    else:
        lines.append(copy["no_evidence"])
    if len(visible_records) > len(shown_records):
        lines.append(
            f"- {copy['showing']} {len(shown_records)} {copy['of']} "
            f"{len(visible_records)}. {copy['omitted']}"
        )

    breached = [
        record for record, _ in visible_records
        if record["fields"].get("sla_status") == "BREACHED"
    ]
    at_risk = [
        record for record, _ in visible_records
        if record["fields"].get("sla_status") == "AT_RISK"
    ]
    open_exceptions = [
        record for record, _ in visible_records
        if record["record_type"] == "exception"
        and record["fields"].get("exception_status") in {"OPEN", "IN_PROGRESS"}
    ]
    lines.extend(["", copy["risks"]])
    if breached:
        lines.append(
            copy["breached_records"].format(count=len(breached))
            + " "
            f"{copy['no_cause']}"
        )
    if at_risk:
        lines.append(copy["at_risk_records"].format(count=len(at_risk)))
    if open_exceptions:
        lines.append(
            copy["unresolved_records"].format(count=len(open_exceptions))
        )
    if not breached and not at_risk and not open_exceptions:
        lines.append(copy["no_actions"])

    lines.extend(["", copy["actions"]])
    if breached:
        for record in breached[:3]:
            lines.append(
                "- "
                + copy["review_breach"].format(
                    identity=_fallback_record_identity(record)
                )
                + f" {copy['no_cause']}"
            )
    if open_exceptions:
        for record in open_exceptions[:3]:
            lines.append(
                "- "
                + copy["review_exception"].format(
                    identity=_fallback_record_identity(record)
                )
            )
    if not breached and not open_exceptions:
        lines.append(copy["no_actions"])

    limitations = _safe_fallback_warnings(result, language)
    if breached:
        limitations.append(copy["no_cause"])
    if limitations:
        lines.extend(["", copy["limitations"]])
        lines.extend(f"- {item}" for item in dict.fromkeys(limitations))
    return "\n".join(lines)


_RAW_EVIDENCE_MARKER = re.compile(
    r"(?im)^\s*(?:[-*>#]+\s*)?(?:Evidence kind|Source tool|Source service|"
    r"Record type|Record ID|Field|Value|Retrieved at|Derivation)\s*:"
)
_MAX_SYNTHESIZED_ANSWER_CHARACTERS = 5000
_UNSUPPORTED_CAUSE_MARKER = re.compile(
    r"\b(?:caused(?: by)?|because(?: of)?|due to|resulted from|led to)\b"
    r"|के कारण|की वजह से|కారణంగా|వల్ల",
    re.IGNORECASE,
)


def _has_unsupported_causal_claim(
    answer: str,
    result: GroundedAnswerResult,
) -> bool:
    if not _UNSUPPORTED_CAUSE_MARKER.search(answer):
        return False

    supported_causes = {
        str(fact.value).strip().casefold()
        for fact in filter_evidence_for_synthesis(result.evidence)
        if fact.field.rsplit(".", 1)[-1].casefold()
        in {"cause", "delay_cause", "reason", "cause_description"}
        and isinstance(fact.value, str)
        and fact.value.strip()
    }
    return not any(value in answer.casefold() for value in supported_causes)


def _append_evidence_limitations(
    answer: str,
    result: GroundedAnswerResult,
    language: str,
) -> str:
    warnings = _safe_fallback_warnings(result, language)
    missing = [
        warning for warning in warnings
        if warning.casefold() not in answer.casefold()
    ]
    if not missing:
        return answer
    copy = _fallback_copy(language)
    return (
        f"{answer.rstrip()}\n\n{copy['limitations']}:\n"
        + "\n".join(f"- {warning}" for warning in missing)
    )


def _delivery_performance_fallback(
    result: GroundedAnswerResult,
    language: str,
) -> str:
    labels = _DELIVERY_FALLBACK_LABELS.get(
        language,
        _DELIVERY_FALLBACK_LABELS["en"],
    )
    copy = _fallback_copy(language)
    records = _evidence_records(result)
    summary = next(
        (
            record["fields"] for record in records
            if record["record_type"] == "delivery_summary"
        ),
        {},
    )
    pagination = next(
        (
            record["fields"] for record in records
            if record["record_type"] == "pagination"
        ),
        {},
    )
    deliveries = [
        record for record in records if record["record_type"] == "delivery"
    ]

    fields = (
        ("total_deliveries", "total"),
        ("completed_deliveries", "completed"),
        ("active_deliveries", "active"),
        ("on_time_completed_deliveries", "on_time"),
        ("late_completed_deliveries", "late"),
        ("currently_overdue_deliveries", "overdue"),
        ("sla_breached_deliveries", "breached"),
        ("approaching_deadline_deliveries", "at_risk"),
        ("unknown_delivery_status_deliveries", "unknown_delivery"),
        ("unknown_sla_status_deliveries", "unknown_sla"),
        ("assigned_active_deliveries", "assigned"),
        ("unassigned_active_deliveries", "unassigned"),
        ("missing_or_unmatched_partner_active_deliveries", "unmatched"),
    )
    lines = [copy["summary"], labels["scope"]]
    has_summary = False
    for field, label_key in fields:
        value = summary.get(field)
        if _is_number(value):
            lines.append(f"- {labels[label_key]}: {value}")
            has_summary = True
    if not has_summary:
        lines.append(labels["missing"])
    on_time = summary.get("on_time_completed_deliveries")
    completed = summary.get("completed_deliveries")
    if (
        _is_number(on_time)
        and _is_number(completed)
        and completed > 0
    ):
        rate = round(on_time / completed * 100, 1)
        lines.append(
            f"- {labels['on_time_rate']}: {rate}% ({on_time} / {completed})"
        )

    total_records = pagination.get("total_records")
    has_more = pagination.get("has_more")
    if deliveries or _is_number(total_records):
        returned = len(deliveries)
        line = f"{labels['page']}: {returned}"
        if _is_number(total_records):
            line += f" {labels['of']} {total_records}"
        if has_more is True:
            line += f" ({labels['more_pages']})"
        lines.append(line)
    for field, label_key in (
        ("delivery_status", "delivery_rows"),
        ("sla_status", "sla_rows"),
    ):
        counts = Counter(
            record["fields"][field]
            for record in deliveries
            if isinstance(record["fields"].get(field), str)
            and record["fields"][field].strip()
        )
        if counts:
            lines.append(
                f"- {labels[label_key]}: "
                + ", ".join(
                    f"{status}: {count}"
                    for status, count in sorted(counts.items())
                )
            )

    notable = [
        record for record in deliveries
        if record["fields"].get("sla_status") in {"BREACHED", "AT_RISK"}
    ]
    if notable:
        lines.extend(["", labels["notable"]])
        for record in notable[:5]:
            fields = record["fields"]
            identities = [
                f"{labels[label_key]} {fields[field]}"
                for field, label_key in (
                    ("order_number", "order_number"),
                    ("order_id", "order_id"),
                    ("delivery_id", "delivery_id"),
                )
                if isinstance(fields.get(field), (str, int, float))
                and not isinstance(fields.get(field), bool)
            ]
            identity = " / ".join(identities) or labels["identity_missing"]
            lines.append(f"- {identity}: {fields['sla_status']}")
        lines.extend(["", copy["actions"]])
        for record in notable[:3]:
            fields = record["fields"]
            identities = [
                f"{labels[label_key]} {fields[field]}"
                for field, label_key in (
                    ("order_number", "order_number"),
                    ("order_id", "order_id"),
                    ("delivery_id", "delivery_id"),
                )
                if isinstance(fields.get(field), (str, int, float))
                and not isinstance(fields.get(field), bool)
            ]
            identity = " / ".join(identities) or labels["identity_missing"]
            if fields.get("sla_status") == "BREACHED":
                lines.append(
                    f"- {copy['review_breach'].format(identity=identity)}"
                )
            elif fields.get("sla_status") == "AT_RISK":
                lines.append(f"- {copy['review_risk']} {identity}.")

    limitations = []
    for fact in filter_evidence_for_synthesis(result.evidence):
        if (
            fact.source_tool in {ToolId.DELIVERY_OVERVIEW, ToolId.SLA_ORDERS}
            and fact.field.rsplit(".", 1)[-1] == "data_limitations"
        ):
            values = fact.value if isinstance(fact.value, list) else [fact.value]
            limitations.extend(
                value.strip()
                for value in values
                if isinstance(value, str) and value.strip()
            )
    limitations.extend(_safe_fallback_warnings(result, language))
    if any(
        record["fields"].get("sla_status") == "BREACHED"
        for record in notable
    ):
        limitations.append(copy["no_cause"])
    if limitations:
        lines.extend(["", copy["limitations"]])
        lines.extend(f"- {item}" for item in dict.fromkeys(limitations))
    return "\n".join(lines)


def answer_operations_question(
    question: str,
    db: Session,
    language: str = "en",
) -> str:
    if not question or not question.strip():
        return "Please enter a question about operational data."

    normalized_question = question.strip()
    request = build_request(normalized_question, language)
    retrieval_started = time.perf_counter()
    result = orchestrate(request, db)
    retrieval_ms = (time.perf_counter() - retrieval_started) * 1000

    if result.status in {
        "needs_clarification",
        "unsupported",
        "not_found",
    }:
        return result.answer

    if result.status == "unavailable":
        if any(
            "SLA prediction provenance is incomplete" in basis
            for basis in result.confidence_basis
        ):
            return result.answer
        raise OperationalDataRetrievalError(
            "Operational records could not be retrieved."
        )

    if any(
        "scoped exception query returned no records" in basis
        for basis in result.confidence_basis
    ):
        return result.answer

    if not result.evidence:
        return result.answer

    if not filter_evidence_for_synthesis(result.evidence):
        return _fallback_copy(language)["no_evidence"]

    context_started = time.perf_counter()
    canonical_context = _grounded_evidence_context(result, language)
    synthesis_context = _grounded_synthesis_context(
        result,
        language,
        normalized_question,
    )
    context_ms = (time.perf_counter() - context_started) * 1000
    prompt = _grounded_prompt(
        normalized_question,
        language,
        synthesis_context,
    )

    generation_started = time.perf_counter()
    try:
        interpretation = generate_response(prompt)
    except GeminiServiceError:
        logger.info(
            "RAG timing: retrieval=%.2fms context=%.2fms generation=%.2fms "
            "(provider error; using evidence fallback)",
            retrieval_ms,
            context_ms,
            (time.perf_counter() - generation_started) * 1000,
        )
        interpretation = None
    except Exception:
        logger.exception(
            "Grounded response generation failed; using verified evidence fallback."
        )
        interpretation = None

    generation_ms = (time.perf_counter() - generation_started) * 1000
    logger.info(
        "RAG timing: retrieval=%.2fms context=%.2fms generation=%.2fms",
        retrieval_ms,
        context_ms,
        generation_ms,
    )

    if interpretation and interpretation.strip():
        cleaned = clean_response(interpretation)
        reasons = []
        integrity_context = f"{canonical_context}\n\n{synthesis_context}"
        if not generated_narrative_preserves_facts(cleaned, integrity_context):
            reasons.extend(integrity_failure_reasons(cleaned, integrity_context))
        if _RAW_EVIDENCE_MARKER.search(cleaned):
            reasons.append("raw evidence metadata in generated answer")
        if (
            len(cleaned) > _MAX_SYNTHESIZED_ANSWER_CHARACTERS
            or len(cleaned.splitlines()) > 40
        ):
            reasons.append("generated answer exceeds concise response limits")
        if _has_unsupported_causal_claim(cleaned, result):
            reasons.append("unsupported causal claim")
        if cleaned.casefold().startswith(
            "the ai assistant could not generate a response"
        ):
            reasons.append("empty provider synthesis")
        if not reasons:
            return _append_evidence_limitations(cleaned, result, language)
        logger.warning(
            "RAG integrity fallback triggered: %s",
            "; ".join(dict.fromkeys(reasons)),
        )

    return _verified_evidence_fallback(
        result,
        language,
        normalized_question,
    )
