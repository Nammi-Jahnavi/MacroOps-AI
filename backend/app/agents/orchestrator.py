import logging
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Literal, Protocol
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from app.agents.contracts import (
    EvidenceFact,
    GroundedAnswerResult,
    OrchestrationTask,
    OrchestratorRequest,
    ToolId,
    ToolResult,
)
from app.agents.evidence import (
    EvidenceAdapterError,
    PredictionProvenanceUnavailable,
    evidence_from_tool_result,
)
from app.agents.tool_registry import tool_registry
from app.services.ai_integrity import ORDER_NUMBER_PATTERN, UUID_PATTERN


logger = logging.getLogger(__name__)

_TASK_DEADLINE = timedelta(seconds=60)

_OPERATIONAL_OVERVIEW_PHRASES = (
    "operational overview",
    "operational status",
    "operations overview",
    "status of operations",
    "fulfillment overview",
    "warehouse overview",
    "inventory overview",
    "overall operations",
    "overall operational status",
    "operations status overview",
    "delivery performance",
    "परिचालन स्थिति",
    "संचालन स्थिति",
    "संपूर्ण संचालन",
    "కార్యాచరణ పరిస్థితి",
    "కార్యకలాపాల స్థితి",
    "మొత్తం కార్యకలాపాలు",
)
_SLA_RISK_PHRASES = (
    "predict sla",
    "sla risk",
    "sla prediction",
    "sla risk prediction",
    "predictive sla",
    "predict breach",
    "breach risk",
    "risk of breach",
    "probability of breach",
    "breach probability",
    "forecast sla",
    "sla पूर्वानुमान",
    "जोखिम का पूर्वानुमान",
    "एसएलए जोखिम",
    "sla ప్రమాద అంచనా",
    "sla అంచనా",
    "ప్రమాదాన్ని అంచనా",
)
_EXCEPTION_PHRASES = (
    "exception",
    "exceptions",
    "issue",
    "issues",
    "problem",
    "problems",
    "अपवाद",
    "समस्या",
    "समस्याएँ",
    "समस्याएं",
    "సమస్య",
    "సమస్యలు",
    "ఎక్సెప్షన్",
    "ఎక్సెప్షన్లు",
)
_PARTNER_PERFORMANCE_PHRASES = (
    "partner performance",
    "delivery partner performance",
    "which delivery partners need attention",
    "which partners need attention",
    "delivery partners needing attention",
    "partners needing attention",
    "partner performance concerns",
    "partner performance issues",
    "compare partners",
    "compare delivery partners",
    "partner comparison",
    "on-time delivery rate",
    "on time delivery rate",
    "delivery rate by partner",
    "पार्टनर प्रदर्शन",
    "डिलीवरी पार्टनर प्रदर्शन",
    "पार्टनरों की तुलना",
    "पार्टनर तुलना",
    "పార్టనర్ పనితీరు",
    "డెలివరీ పార్టనర్ పనితీరు",
    "పార్టనర్ల పనితీరు",
    "పార్టనర్లను పోల్చండి",
)
_SLA_STATUS_PHRASES = (
    "sla",
    "breach",
    "breached",
    "breaches",
    "overdue",
    "on time",
    "at risk",
    "एसएलए",
    "समय सीमा",
    "उल्लंघन",
    "देरी",
    "గడువు",
    "ఆలస్య",
    "ఉల్లంఘన",
    "ఎస్ ఎల్ ఎ",
)
_DELIVERY_MANAGEMENT_PHRASES = (
    "delivery management",
    "delivery overview",
    "delivery operations",
    "delivery workload",
    "delivery status",
    "show deliveries",
    "list deliveries",
    "rider availability",
    "available riders",
    "partner availability",
    "available partners",
    "partner workload",
    "delivery partner status",
    "delivery partners available",
    "डिलीवरी प्रबंधन",
    "डिलीवरी की स्थिति",
    "डिलीवरी दिखाएं",
    "पार्टनर उपलब्धता",
    "उपलब्ध पार्टनर",
    "पार्टनर की स्थिति",
    "राइडर उपलब्धता",
    "डिलीवरी पार्टनर उपलब्ध",
    "డెలివరీ నిర్వహణ",
    "డెలివరీల పరిస్థితి",
    "డెలివరీలు చూపించండి",
    "పార్టనర్ లభ్యత",
    "అందుబాటులో ఉన్న పార్టనర్లు",
    "పార్టనర్ స్థితి",
    "రైడర్ లభ్యత",
    "డెలివరీ పార్టనర్లు అందుబాటులో",
)
_ORDER_SPECIFIC_PHRASES = (
    "order status",
    "delivery status for",
    "delivery status of",
    "track order",
    "track the order",
    "status for order",
    "status of order",
    "ऑर्डर की स्थिति",
    "ऑर्डर का स्टेटस",
    "ऑर्डर की डिलीवरी",
    "इस ऑर्डर",
    "ఆర్డర్ స్థితి",
    "ఆర్డర్ డెలివరీ",
    "ఈ ఆర్డర్",
)
_ORDER_WORDS = (
    "order",
    "ऑर्डर",
    "ఆర్డర్",
    "ఆర్డర్లు",
)
_WRITE_ACTION_PHRASES = (
    "assign a rider",
    "assign rider",
    "assign a delivery partner",
    "assign delivery partner",
    "assign a partner",
    "assign partner",
    "allocate a rider",
    "allocate rider",
    "allocate a delivery partner",
    "allocate delivery partner",
    "allocate a partner",
    "allocate partner",
    "dispatch this order",
    "dispatch the order",
    "dispatch order",
    "create an exception",
    "create exception",
    "raise an exception",
    "update exception",
    "update an exception",
    "update the exception",
    "change exception status",
    "change the exception status",
    "modify exception",
    "modify the exception",
    "resolve exception",
    "close exception",
    "आवंटित करें",
    "डिलीवरी पार्टनर नियुक्त करें",
    "पार्टनर नियुक्त करें",
    "डिलीवरी पार्टनर असाइन करें",
    "पार्टनर असाइन करें",
    "राइडर असाइन करें",
    "डिस्पैच करें",
    "अपवाद बनाएं",
    "अपवाद अपडेट करें",
    "अपवाद को अपडेट करें",
    "अपवाद का स्टेटस अपडेट करें",
    "अपवाद की स्थिति बदलें",
    "డెలివరీ భాగస్వామిని కేటాయించండి",
    "డెలివరీ పార్టనర్‌ను కేటాయించండి",
    "పార్టనర్‌ను కేటాయించండి",
    "రైడర్‌ను కేటాయించండి",
    "డెలివరీని పంపండి",
    "ఎక్సెప్షన్ సృష్టించండి",
    "ఎక్సెప్షన్‌ను అప్‌డేట్ చేయండి",
    "ఎక్సెప్షన్ స్థితిని మార్చండి",
    "ఎక్సెప్షన్‌ను నవీకరించండి",
)

_TOOL_NAMES = {
    ToolId.OPERATIONS_OVERVIEW: "operations overview",
    ToolId.SLA_ORDERS: "SLA orders",
    ToolId.SLA_RISK_PREDICTIONS: "SLA risk predictions",
    ToolId.EXCEPTIONS_FOR_SCOPE: "order-scoped exceptions",
    ToolId.DELIVERY_OVERVIEW: "delivery overview",
    ToolId.RAG_DELIVERY_RECORDS: "order delivery records",
    ToolId.RAG_PARTNER_RECORDS: "partner records",
}


@dataclass(frozen=True)
class _ToolCall:
    tool_id: ToolId
    arguments: Mapping[str, object]


_TaskIntent = Literal[
    "greeting",
    "order_detail",
    "operations_overview",
    "sla_query",
    "exception_query",
    "delivery_query",
    "multi_domain",
    "general",
]


@dataclass(frozen=True)
class _RouteDecision:
    outcome: Literal["route", "needs_clarification", "unsupported"]
    intent: _TaskIntent | None = None
    calls: tuple[_ToolCall, ...] = ()
    order_number: str | None = None
    message_key: str | None = None


class _Registry(Protocol):
    def execute(
        self,
        tool_id: ToolId,
        arguments: Mapping[str, object],
        db: Session,
    ) -> ToolResult: ...


def _contains(question: str, phrases: Sequence[str]) -> bool:
    return any(phrase in question for phrase in phrases)


def _normalized_question(question: str) -> str:
    return unicodedata.normalize("NFC", question).casefold()


def _resolve_order_number(
    request: OrchestratorRequest,
) -> tuple[str | None, str | None]:
    extracted = ORDER_NUMBER_PATTERN.findall(request.question)
    distinct_extracted = {value.casefold(): value for value in extracted}
    if len(distinct_extracted) > 1:
        return None, "multiple_order_references"

    explicit = request.order_number.strip() if request.order_number else None
    if explicit and UUID_PATTERN.fullmatch(explicit):
        return None, "unsupported_identifier"

    if explicit and distinct_extracted:
        found = next(iter(distinct_extracted.values()))
        if explicit.casefold() != found.casefold():
            return None, "conflicting_order_references"

    textual_uuids = UUID_PATTERN.findall(request.question)
    if textual_uuids:
        supplied_order_id = str(request.order_id) if request.order_id else None
        if not supplied_order_id or any(
            value.casefold() != supplied_order_id.casefold()
            for value in textual_uuids
        ):
            return None, "unsupported_identifier"

    if request.exception_id is not None:
        return None, "exception_identifier_unsupported"

    order_number = explicit
    if order_number is None and distinct_extracted:
        order_number = next(iter(distinct_extracted.values()))
    if request.order_id is not None and order_number is None:
        return None, "order_number_required"
    return order_number, None


def _decision(
    outcome: Literal["needs_clarification", "unsupported"],
    message_key: str,
) -> _RouteDecision:
    return _RouteDecision(outcome=outcome, message_key=message_key)


def _classify_request(request: OrchestratorRequest) -> _RouteDecision:
    question = _normalized_question(request.question)
    if _contains(question, _WRITE_ACTION_PHRASES):
        return _decision("unsupported", "read_only_only")

    order_number, entity_error = _resolve_order_number(request)

    if entity_error in {
        "multiple_order_references",
        "conflicting_order_references",
        "unsupported_identifier",
        "exception_identifier_unsupported",
        "order_number_required",
    }:
        return _decision("needs_clarification", entity_error)

    order_cue = _contains(question, _ORDER_WORDS) or _contains(
        question, _ORDER_SPECIFIC_PHRASES
    )
    exception_requested = _contains(question, _EXCEPTION_PHRASES)
    risk_requested = _contains(question, _SLA_RISK_PHRASES)
    partner_performance_requested = _contains(
        question, _PARTNER_PERFORMANCE_PHRASES
    )
    sla_requested = _contains(question, _SLA_STATUS_PHRASES)
    delivery_requested = _contains(question, _DELIVERY_MANAGEMENT_PHRASES)
    overview_requested = _contains(question, _OPERATIONAL_OVERVIEW_PHRASES)

    if order_number is None and _contains(question, _ORDER_SPECIFIC_PHRASES):
        return _decision("needs_clarification", "order_number_required")

    if exception_requested:
        if order_number is None:
            return _decision("needs_clarification", "order_number_required")
        return _RouteDecision(
            outcome="route",
            intent="exception_query",
            order_number=order_number,
            calls=(
                _ToolCall(
                    ToolId.RAG_DELIVERY_RECORDS,
                    {"order_number": order_number},
                ),
                _ToolCall(
                    ToolId.EXCEPTIONS_FOR_SCOPE,
                    {"order_number": order_number},
                ),
            ),
        )

    if partner_performance_requested:
        if order_number is not None:
            return _decision("needs_clarification", "partner_scope_unsupported")
        return _RouteDecision(
            outcome="route",
            intent="delivery_query",
            calls=(_ToolCall(ToolId.RAG_PARTNER_RECORDS, {}),),
        )

    if risk_requested:
        if order_number is not None:
            return _decision("unsupported", "scoped_prediction_unsupported")
        return _RouteDecision(
            outcome="route",
            intent="sla_query",
            calls=(_ToolCall(ToolId.SLA_RISK_PREDICTIONS, {}),),
        )

    if overview_requested:
        if order_number is not None or request.order_id is not None:
            return _decision("needs_clarification", "overview_scope_conflict")
        return _RouteDecision(
            outcome="route",
            intent="multi_domain",
            calls=(
                _ToolCall(ToolId.OPERATIONS_OVERVIEW, {}),
                _ToolCall(ToolId.DELIVERY_OVERVIEW, {"offset": 0, "limit": 50}),
            ),
        )

    if order_number is not None:
        if order_cue or sla_requested or delivery_requested:
            return _RouteDecision(
                outcome="route",
                intent="order_detail",
                order_number=order_number,
                calls=(
                    _ToolCall(
                        ToolId.RAG_DELIVERY_RECORDS,
                        {"order_number": order_number},
                    ),
                ),
            )
        return _decision("needs_clarification", "order_intent_required")

    if order_cue and not sla_requested and not delivery_requested:
        return _decision("needs_clarification", "order_number_required")

    if sla_requested:
        return _RouteDecision(
            outcome="route",
            intent="sla_query",
            calls=(_ToolCall(ToolId.SLA_ORDERS, {}),),
        )

    if delivery_requested:
        return _RouteDecision(
            outcome="route",
            intent="delivery_query",
            calls=(
                _ToolCall(
                    ToolId.DELIVERY_OVERVIEW,
                    {"offset": 0, "limit": 50},
                ),
            ),
        )

    return _decision("unsupported", "unsupported_question")


def _localized_message(language: str, key: str) -> str:
    messages = {
        "en": {
            "multiple_order_references": (
                "Please provide one order number at a time."
            ),
            "conflicting_order_references": (
                "The supplied order number conflicts with the one in your question. "
                "Please confirm the order number."
            ),
            "unsupported_identifier": (
                "Please provide a supported order number; UUID references cannot "
                "be used as order numbers."
            ),
            "exception_identifier_unsupported": (
                "Exception-ID lookup is not supported. Please ask about exceptions "
                "for one order number."
            ),
            "order_number_required": (
                "Please provide one order number so I can check scoped records."
            ),
            "partner_scope_unsupported": (
                "Partner performance is available as an overall report, not for "
                "a single order."
            ),
            "scoped_prediction_unsupported": (
                "Order-specific SLA risk predictions are not supported by the "
                "current read-only prediction tool."
            ),
            "overview_scope_conflict": (
                "Please clarify whether you want the overall operational overview "
                "or records for the supplied order."
            ),
            "order_intent_required": (
                "Please clarify what you would like to know about this order."
            ),
            "read_only_only": (
                "This assistant supports read-only operational questions; it "
                "cannot dispatch, assign, create, or update records."
            ),
            "unsupported_question": (
                "I can answer read-only questions about operations, SLA status, "
                "delivery management, order-scoped exceptions, and partner performance."
            ),
            "not_found": (
                "Order {order_number} was not found in the operational records."
            ),
            "no_exceptions": (
                "No exception records were found for order {order_number}."
            ),
            "unavailable": (
                "The requested operational information is currently unavailable."
            ),
            "prediction_unavailable": (
                "Experimental SLA risk predictions are unavailable because the "
                "model version cannot be verified."
            ),
            "evidence_ready": (
                "Verified operational evidence is ready for grounded synthesis."
            ),
            "partial": (
                "Some verified operational evidence is available, but one or more "
                "requested sources could not be retrieved."
            ),
        },
        "hi": {
            "multiple_order_references": (
                "कृपया एक बार में केवल एक ऑर्डर नंबर दें।"
            ),
            "conflicting_order_references": (
                "दिया गया ऑर्डर नंबर प्रश्न में मौजूद नंबर से मेल नहीं खाता। "
                "कृपया सही ऑर्डर नंबर की पुष्टि करें।"
            ),
            "unsupported_identifier": (
                "कृपया समर्थित ऑर्डर नंबर दें; UUID को ऑर्डर नंबर की तरह उपयोग "
                "नहीं किया जा सकता।"
            ),
            "exception_identifier_unsupported": (
                "अपवाद-ID से खोज समर्थित नहीं है। कृपया एक ऑर्डर नंबर के "
                "अपवादों के बारे में पूछें।"
            ),
            "order_number_required": (
                "सीमित रिकॉर्ड देखने के लिए कृपया एक ऑर्डर नंबर दें।"
            ),
            "partner_scope_unsupported": (
                "पार्टनर प्रदर्शन की समग्र रिपोर्ट उपलब्ध है, किसी एक ऑर्डर "
                "के लिए नहीं।"
            ),
            "scoped_prediction_unsupported": (
                "मौजूदा केवल-पठन पूर्वानुमान टूल किसी एक ऑर्डर का SLA जोखिम "
                "पूर्वानुमान नहीं दे सकता।"
            ),
            "overview_scope_conflict": (
                "कृपया स्पष्ट करें कि आपको समग्र परिचालन अवलोकन चाहिए या दिए "
                "गए ऑर्डर के रिकॉर्ड।"
            ),
            "order_intent_required": (
                "कृपया स्पष्ट करें कि आप इस ऑर्डर के बारे में क्या जानना चाहते हैं।"
            ),
            "read_only_only": (
                "यह सहायक केवल-पठन परिचालन प्रश्नों में मदद करता है; यह "
                "डिस्पैच, असाइन, निर्माण या रिकॉर्ड अपडेट नहीं कर सकता।"
            ),
            "unsupported_question": (
                "मैं संचालन, SLA स्थिति, डिलीवरी प्रबंधन, ऑर्डर-विशिष्ट "
                "अपवादों और पार्टनर प्रदर्शन पर केवल-पठन जानकारी दे सकता हूँ।"
            ),
            "not_found": (
                "ऑर्डर {order_number} परिचालन रिकॉर्ड में नहीं मिला।"
            ),
            "no_exceptions": (
                "ऑर्डर {order_number} के लिए कोई अपवाद रिकॉर्ड नहीं मिला।"
            ),
            "unavailable": (
                "अनुरोधित परिचालन जानकारी अभी उपलब्ध नहीं है।"
            ),
            "prediction_unavailable": (
                "प्रायोगिक SLA जोखिम पूर्वानुमान उपलब्ध नहीं हैं क्योंकि "
                "मॉडल संस्करण सत्यापित नहीं किया जा सकता।"
            ),
            "evidence_ready": (
                "सत्यापित परिचालन साक्ष्य पर आधारित उत्तर तैयार करने के लिए उपलब्ध है।"
            ),
            "partial": (
                "कुछ सत्यापित परिचालन साक्ष्य उपलब्ध हैं, लेकिन एक या अधिक "
                "अनुरोधित स्रोत प्राप्त नहीं हो सके।"
            ),
        },
        "te": {
            "multiple_order_references": (
                "దయచేసి ఒక్కసారి ఒక ఆర్డర్ నంబర్ మాత్రమే ఇవ్వండి."
            ),
            "conflicting_order_references": (
                "మీరు ఇచ్చిన ఆర్డర్ నంబర్ ప్రశ్నలో ఉన్న నంబర్‌తో సరిపోలడం లేదు. "
                "దయచేసి సరైన నంబర్‌ను నిర్ధారించండి."
            ),
            "unsupported_identifier": (
                "దయచేసి మద్దతు ఉన్న ఆర్డర్ నంబర్ ఇవ్వండి; UUIDను ఆర్డర్ "
                "నంబర్‌గా ఉపయోగించలేము."
            ),
            "exception_identifier_unsupported": (
                "ఎక్సెప్షన్ ID ద్వారా శోధనకు మద్దతు లేదు. దయచేసి ఒక ఆర్డర్ "
                "నంబర్‌కు సంబంధించిన ఎక్సెప్షన్‌లను అడగండి."
            ),
            "order_number_required": (
                "పరిధి కలిగిన రికార్డులను చూడటానికి దయచేసి ఒక ఆర్డర్ నంబర్ ఇవ్వండి."
            ),
            "partner_scope_unsupported": (
                "పార్టనర్ పనితీరు సమగ్ర నివేదికగా మాత్రమే అందుబాటులో ఉంది; "
                "ఒక ఆర్డర్‌కు మాత్రమే కాదు."
            ),
            "scoped_prediction_unsupported": (
                "ప్రస్తుత రీడ్-ఓన్లీ అంచనా సాధనం ఒక ఆర్డర్‌కు మాత్రమే SLA "
                "ప్రమాద అంచనాను అందించదు."
            ),
            "overview_scope_conflict": (
                "దయచేసి మొత్తం కార్యాచరణ అవలోకనం కావాలా లేదా ఇచ్చిన ఆర్డర్ "
                "రికార్డులు కావాలా స్పష్టం చేయండి."
            ),
            "order_intent_required": (
                "ఈ ఆర్డర్ గురించి మీరు ఏమి తెలుసుకోవాలనుకుంటున్నారో స్పష్టం చేయండి."
            ),
            "read_only_only": (
                "ఈ సహాయకుడు రీడ్-ఓన్లీ కార్యాచరణ ప్రశ్నలకు మాత్రమే సహాయం చేస్తుంది; "
                "డిస్పాచ్, కేటాయింపు లేదా రికార్డు మార్పులు చేయదు."
            ),
            "unsupported_question": (
                "కార్యకలాపాలు, SLA స్థితి, డెలివరీ నిర్వహణ, ఆర్డర్-పరిధి "
                "ఎక్సెప్షన్‌లు మరియు పార్టనర్ పనితీరుపై రీడ్-ఓన్లీ సమాచారం ఇవ్వగలను."
            ),
            "not_found": (
                "ఆర్డర్ {order_number} కార్యాచరణ రికార్డుల్లో కనుగొనబడలేదు."
            ),
            "no_exceptions": (
                "ఆర్డర్ {order_number} కోసం ఎక్సెప్షన్ రికార్డులు కనుగొనబడలేదు."
            ),
            "unavailable": (
                "మీరు కోరిన కార్యాచరణ సమాచారం ప్రస్తుతం అందుబాటులో లేదు."
            ),
            "prediction_unavailable": (
                "మోడల్ సంస్కరణను ధృవీకరించలేకపోవడంతో ప్రయోగాత్మక SLA "
                "ప్రమాద అంచనాలు అందుబాటులో లేవు."
            ),
            "evidence_ready": (
                "ధృవీకరించిన కార్యాచరణ ఆధారాలు తదుపరి సమాధాన రూపకల్పనకు సిద్ధంగా ఉన్నాయి."
            ),
            "partial": (
                "కొంత ధృవీకరించిన కార్యాచరణ ఆధారం అందుబాటులో ఉంది, కానీ "
                "అభ్యర్థించిన ఒకటి లేదా అంతకంటే ఎక్కువ మూలాలు పొందలేకపోయాం."
            ),
        },
    }
    return messages[language][key]


def _answer_result(
    request: OrchestratorRequest,
    *,
    status: Literal[
        "ok",
        "partial",
        "not_found",
        "unavailable",
        "needs_clarification",
        "unsupported",
    ],
    answer: str,
    evidence: list[EvidenceFact] | None = None,
    warnings: list[str] | None = None,
    evidence_coverage: Literal["complete", "partial", "insufficient"] = "insufficient",
    confidence_basis: list[str] | None = None,
) -> GroundedAnswerResult:
    return GroundedAnswerResult(
        request_id=request.request_id,
        status=status,
        answer=answer,
        evidence=evidence or [],
        warnings=warnings or [],
        evidence_coverage=evidence_coverage,
        confidence_basis=confidence_basis or [],
    )


def _task_for_request(
    request: OrchestratorRequest,
    decision: _RouteDecision,
) -> OrchestrationTask:
    if decision.intent is None:
        raise ValueError("A routed request must have an intent.")
    return OrchestrationTask(
        request_id=request.request_id,
        intent=decision.intent,
        question=request.question,
        language=request.language,
        tool_ids=tuple(call.tool_id for call in decision.calls),
        order_id=request.order_id,
        order_number=decision.order_number,
        exception_id=None,
        read_only=True,
        deadline_at=datetime.now(timezone.utc) + _TASK_DEADLINE,
    )


def _unavailable_tool_result(tool_id: ToolId, error_code: str) -> ToolResult:
    return ToolResult(
        tool_id=tool_id,
        status="unavailable",
        error_code=error_code,
        warnings=["The tool returned an unavailable result."],
    )


def _execute_tool(
    registry: _Registry,
    call: _ToolCall,
    db: Session,
) -> ToolResult:
    try:
        result = registry.execute(call.tool_id, call.arguments, db)
    except Exception:
        logger.exception("Read-only orchestration tool failed: %s", call.tool_id.value)
        return _unavailable_tool_result(call.tool_id, "tool_execution_failed")

    if not isinstance(result, ToolResult) or result.tool_id != call.tool_id:
        logger.error(
            "Read-only orchestration tool returned an invalid result: %s",
            call.tool_id.value,
        )
        return _unavailable_tool_result(call.tool_id, "invalid_tool_result")
    return result


def _safe_warnings(result: ToolResult) -> list[str]:
    if result.status == "partial" and result.tool_id == ToolId.RAG_PARTNER_RECORDS:
        data = result.data
        if isinstance(data, Mapping):
            warnings = []
            if data.get("partners") is None:
                warnings.append("Partner profile data is unavailable.")
            if data.get("performance") is None:
                warnings.append("Partner performance data is unavailable.")
            return warnings or ["Some partner data is unavailable."]
    if result.status == "unavailable":
        return [f"{_TOOL_NAMES[result.tool_id]} data is unavailable."]
    if result.warnings:
        return ["Some requested tool data is unavailable."]
    return []


def _normalize_result(
    result: ToolResult,
    retrieved_at: datetime,
) -> tuple[ToolResult, list[EvidenceFact], list[str]]:
    warnings = _safe_warnings(result)
    if result.status == "unavailable":
        return result, [], warnings

    try:
        evidence = evidence_from_tool_result(result, retrieved_at)
    except PredictionProvenanceUnavailable:
        logger.warning("SLA prediction provenance is incomplete.")
        return (
            _unavailable_tool_result(
                result.tool_id,
                "prediction_provenance_unavailable",
            ),
            [],
            [
                "Experimental SLA predictions are unavailable because the model "
                "version cannot be verified."
            ],
        )
    except EvidenceAdapterError:
        logger.exception(
            "Tool evidence could not be normalized: %s",
            result.tool_id.value,
        )
        return (
            _unavailable_tool_result(result.tool_id, "invalid_tool_evidence"),
            [],
            [f"{_TOOL_NAMES[result.tool_id]} data is unavailable."],
        )
    return result, evidence, warnings


def _is_scoped_delivery_result(
    result: ToolResult,
    request: OrchestratorRequest,
) -> bool:
    if result.status != "ok" or not isinstance(result.data, list) or not result.data:
        return False
    if request.order_id is None:
        return True
    requested_id = str(request.order_id).casefold()
    return any(
        isinstance(record, Mapping)
        and isinstance(record.get("order_id"), str)
        and record["order_id"].casefold() == requested_id
        for record in result.data
    )


def _run_calls(
    calls: Sequence[_ToolCall],
    request: OrchestratorRequest,
    db: Session,
    registry: _Registry,
) -> tuple[list[ToolResult], list[EvidenceFact], list[str]]:
    retrieved_at = datetime.now(timezone.utc)
    results: list[ToolResult] = []
    evidence: list[EvidenceFact] = []
    warnings: list[str] = []
    for call in calls:
        raw_result = _execute_tool(registry, call, db)
        result, facts, result_warnings = _normalize_result(
            raw_result,
            retrieved_at,
        )
        results.append(result)
        evidence.extend(facts)
        warnings.extend(result_warnings)
    return results, evidence, warnings


def _result_from_tool_calls(
    request: OrchestratorRequest,
    calls: Sequence[_ToolCall],
    db: Session,
    registry: _Registry,
) -> GroundedAnswerResult:
    results, evidence, warnings = _run_calls(calls, request, db, registry)

    if (
        len(results) == 1
        and results[0].tool_id == ToolId.RAG_DELIVERY_RECORDS
        and (
            results[0].status == "not_found"
            or (
                results[0].status == "ok"
                and not _is_scoped_delivery_result(results[0], request)
            )
        )
    ):
        order_number = str(calls[0].arguments.get("order_number", ""))
        return _answer_result(
            request,
            status="not_found",
            answer=_localized_message(request.language, "not_found").format(
                order_number=order_number
            ),
            warnings=warnings,
            evidence_coverage="insufficient",
            confidence_basis=["A scoped order lookup returned no matching record."],
        )

    if results and all(result.status == "unavailable" for result in results):
        prediction_failure = any(
            result.error_code == "prediction_provenance_unavailable"
            for result in results
        )
        message_key = "prediction_unavailable" if prediction_failure else "unavailable"
        return _answer_result(
            request,
            status="unavailable",
            answer=_localized_message(request.language, message_key),
            warnings=warnings,
            evidence_coverage="insufficient",
            confidence_basis=(
                [
                    "SLA prediction provenance is incomplete; the model version "
                    "could not be verified."
                ]
                if prediction_failure
                else ["No usable tool evidence was available."]
            ),
        )

    if any(result.status in {"partial", "unavailable"} for result in results):
        status = "partial"
        coverage = "partial"
        answer = _localized_message(request.language, "partial")
    else:
        status = "ok"
        coverage = "complete"
        answer = _localized_message(request.language, "evidence_ready")

    return _answer_result(
        request,
        status=status,
        answer=answer,
        evidence=evidence,
        warnings=warnings,
        evidence_coverage=coverage,
        confidence_basis=[
            "Evidence came from validated, sequential, read-only tool results.",
            "Natural-language synthesis is not performed by the deterministic orchestrator.",
        ],
    )


def _run_exception_query(
    request: OrchestratorRequest,
    decision: _RouteDecision,
    db: Session,
    registry: _Registry,
) -> GroundedAnswerResult:
    preflight, evidence, warnings = _run_calls(
        decision.calls[:1],
        request,
        db,
        registry,
    )
    preflight_result = preflight[0]
    order_number = decision.order_number or ""
    if preflight_result.status == "unavailable":
        return _answer_result(
            request,
            status="unavailable",
            answer=_localized_message(request.language, "unavailable"),
            evidence_coverage="insufficient",
            warnings=warnings,
            confidence_basis=["Order scope could not be verified."],
        )
    if preflight_result.status == "not_found" or preflight_result.data == []:
        return _answer_result(
            request,
            status="not_found",
            answer=_localized_message(request.language, "not_found").format(
                order_number=order_number
            ),
            evidence_coverage="insufficient",
            warnings=warnings,
            confidence_basis=["The scoped delivery lookup found no matching order."],
        )
    if (
        preflight_result.status != "ok"
        or not isinstance(preflight_result.data, list)
    ):
        return _answer_result(
            request,
            status="unavailable",
            answer=_localized_message(request.language, "unavailable"),
            evidence_coverage="insufficient",
            warnings=warnings,
            confidence_basis=["Order scope could not be verified completely."],
        )
    if not _is_scoped_delivery_result(preflight_result, request):
        return _answer_result(
            request,
            status="not_found",
            answer=_localized_message(request.language, "not_found").format(
                order_number=order_number
            ),
            evidence_coverage="insufficient",
            warnings=warnings,
            confidence_basis=["The scoped lookup did not match the supplied order ID."],
        )

    exception_result, exception_evidence, exception_warnings = _run_calls(
        decision.calls[1:],
        request,
        db,
        registry,
    )
    result = exception_result[0]
    evidence.extend(exception_evidence)
    warnings.extend(exception_warnings)

    if result.status == "unavailable":
        return _answer_result(
            request,
            status="partial",
            answer=_localized_message(request.language, "partial"),
            evidence=evidence,
            warnings=warnings,
            evidence_coverage="partial",
            confidence_basis=[
                "The order was verified, but scoped exception data was unavailable."
            ],
        )

    if result.status == "not_found" or result.data == []:
        return _answer_result(
            request,
            status="ok",
            answer=_localized_message(request.language, "no_exceptions").format(
                order_number=order_number
            ),
            evidence=evidence,
            warnings=warnings,
            evidence_coverage="complete",
            confidence_basis=[
                "The order was verified and the scoped exception query returned no records."
            ],
        )

    status = "partial" if result.status == "partial" else "ok"
    return _answer_result(
        request,
        status=status,
        answer=(
            _localized_message(request.language, "partial")
            if status == "partial"
            else _localized_message(request.language, "evidence_ready")
        ),
        evidence=evidence,
        warnings=warnings,
        evidence_coverage="partial" if status == "partial" else "complete",
        confidence_basis=[
            "Exception records were retrieved only after the supplied order was verified."
        ],
    )


def orchestrate(
    request: OrchestratorRequest,
    db: Session,
    registry: _Registry | None = None,
) -> GroundedAnswerResult:
    from app.services.rag_service import simple_conversation_response

    conversation_response = simple_conversation_response(
        request.question,
        request.language,
    )
    if conversation_response is not None:
        return _answer_result(
            request,
            status="ok",
            answer=conversation_response,
            evidence_coverage="complete",
            confidence_basis=["Localized deterministic response; no tools required."],
        )

    decision = _classify_request(request)
    if decision.outcome == "needs_clarification":
        return _answer_result(
            request,
            status="needs_clarification",
            answer=_localized_message(
                request.language,
                decision.message_key or "unsupported_question",
            ),
            evidence_coverage="insufficient",
            confidence_basis=["No tools were executed because scope was ambiguous."],
        )
    if decision.outcome == "unsupported":
        return _answer_result(
            request,
            status="unsupported",
            answer=_localized_message(
                request.language,
                decision.message_key or "unsupported_question",
            ),
            evidence_coverage="insufficient",
            confidence_basis=["No tools were executed for this unsupported request."],
        )

    try:
        task = _task_for_request(request, decision)
        if task.tool_ids != tuple(call.tool_id for call in decision.calls):
            raise ValueError("Validated task tools do not match the route plan.")
    except (ValueError, TypeError):
        logger.exception("Orchestration task validation failed.")
        return _answer_result(
            request,
            status="unavailable",
            answer=_localized_message(request.language, "unavailable"),
            warnings=["The request could not be safely routed."],
            evidence_coverage="insufficient",
            confidence_basis=["Task validation failed before tool execution."],
        )

    active_registry = registry or tool_registry
    if decision.intent == "exception_query":
        return _run_exception_query(
            request,
            decision,
            db,
            active_registry,
        )
    return _result_from_tool_calls(
        request,
        decision.calls,
        db,
        active_registry,
    )


def build_request(
    question: str,
    language: Literal["en", "hi", "te"] = "en",
    *,
    request_id: UUID | None = None,
    order_id: UUID | None = None,
    order_number: str | None = None,
    exception_id: UUID | None = None,
) -> OrchestratorRequest:
    return OrchestratorRequest(
        request_id=request_id or uuid4(),
        question=question,
        language=language,
        order_id=order_id,
        order_number=order_number,
        exception_id=exception_id,
    )
