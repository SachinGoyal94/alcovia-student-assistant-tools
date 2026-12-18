import math
import re
from collections import Counter
from datetime import date

from .access import Caller, ToolError
from .schemas import SearchFaqsArgs
from .store import Dataset, Record


STOP_WORDS = set(
    "a an the and or of to in on at for from with by as is are was were be been being "
    "do does did can could should would will may i me my we our you your it its they their "
    "what which who where when how this that these those there any some if about please "
    "tell know want need get gets got have has had policy information detail details "
    "all during after last quickly soon s t".split()
)

PHRASE_ALIASES = {
    "how many minutes": "duration",
    "how long": "duration",
    "money back": "refund",
    "second child": "sibling",
    "family discount": "sibling discount",
    "two kids": "sibling",
    "two children": "sibling",
    "brothers and sisters": "sibling",
    "brother or sister": "sibling",
    "take a break": "pause",
    "on hold": "pause",
    "year long": "duration year",
    "check ins": "checkin",
    "check in": "checkin",
    "get in touch": "contact",
    "guidance coach": "coach",
    "year end break": "winter break",
    "christmas break": "winter break",
    "december holidays": "winter break",
    "new year": "winter",
    "do not attend": "miss",
    "don t attend": "miss",
    "no show": "miss",
    "will not attend": "miss",
    "won t attend": "miss",
    "cannot attend": "miss",
    "can t attend": "miss",
    "unable to attend": "miss",
    "data protection": "privacy",
    "data security": "privacy",
    "personal data": "student data",
    "personal information": "student data",
    "student information": "student data",
    "student records": "student data",
    "progress updates": "progress report",
    "progress update": "progress report",
    "contact number": "phone",
    "mobile number": "phone",
    "telephone number": "phone",
    "email address": "email",
    "customer service": "support",
}

WORD_ALIASES = {
    "program": "programme",
    "coaches": "coach",
    "appointments": "session",
    "appointment": "session",
    "meeting": "session",
    "mentoring": "mentor",
    "coaching": "coach",
    "rescheduled": "reschedule",
    "rescheduling": "reschedule",
    "rebook": "reschedule",
    "rebooking": "reschedule",
    "move": "reschedule",
    "shift": "reschedule",
    "shifting": "reschedule",
    "switch": "change",
    "replacement": "change",
    "replace": "change",
    "postpone": "reschedule",
    "postponing": "reschedule",
    "cancellation": "cancel",
    "reimbursement": "refund",
    "refunding": "refund",
    "length": "duration",
    "timing": "schedule",
    "held": "schedule",
    "run": "schedule",
    "frequency": "often",
    "frequently": "often",
    "misses": "miss",
    "missed": "miss",
    "missing": "miss",
    "skip": "miss",
    "skipping": "miss",
    "skipped": "miss",
    "absent": "miss",
    "reach": "contact",
    "reply": "response",
    "respond": "response",
    "paused": "pause",
    "freezing": "pause",
    "freeze": "pause",
    "install": "download",
    "tracked": "track",
    "tracking": "track",
    "updated": "update",
    "pay": "payment",
    "paying": "payment",
    "accepted": "accept",
    "renewal": "retention",
    "renew": "retention",
    "concession": "discount",
    "brother": "sibling",
    "sister": "sibling",
    "approve": "approval",
    "staff": "coach",
    "protected": "privacy",
    "protect": "privacy",
    "protecting": "privacy",
    "confidential": "privacy",
    "private": "privacy",
    "see": "visible",
    "view": "visible",
    "access": "visible",
    "share": "visible",
    "college": "university",
    "admission": "application",
    "admissions": "application",
    "escalate": "escalation",
    "holiday": "break",
    "vacation": "break",
    "completion": "complete",
    "graduate": "complete",
    "teen": "student",
}

# These domain terms distinguish specific FAQ topics from generic shared words.
# A distinctive question match can remain useful even with extra query context.
TOPIC_TERMS = {
    "reschedule", "refund", "workshop", "certificate", "roadmap", "pause", "download",
    "privacy", "university", "sibling", "retention", "escalation", "miss", "winter", "payment", "mentor_change",
    "coach_response", "progress_tracking",
}

# Actions and policy requests often contain additional personal context not present in the FAQ.
ACTION_TOPICS = {"reschedule", "refund", "pause", "miss", "escalation", "mentor_change", "download"}
REQUESTED_DETAILS = {"phone", "email", "password", "processing"}


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.casefold())


def term_set(text: str) -> set[str]:
    normalized = " ".join(words(text))
    for phrase, replacement in PHRASE_ALIASES.items():
        normalized = re.sub(rf"\b{phrase}\b", replacement, normalized)

    terms = set()
    for token in normalized.split():
        if token in STOP_WORDS:
            continue
        if token.endswith("ies") and len(token) > 4:
            token = token[:-3] + "y"
        elif token.endswith("s") and len(token) > 3 and not token.endswith(("ss", "us")):
            token = WORD_ALIASES.get(token, token[:-1])
        token = WORD_ALIASES.get(token, token)
        if token not in STOP_WORDS:
            terms.add(token)
    if {"change", "session"} <= terms:
        terms.add("reschedule")
    if {"change", "mentor"} <= terms and "session" not in terms:
        terms.add("mentor_change")
    if {"coach", "response"} <= terms:
        terms.add("coach_response")
    if {"support", "schedule"} <= terms:
        terms.remove("schedule")
        terms.add("hour")
    if {"progress", "track"} <= terms or {"milestone", "update"} <= terms:
        terms.add("progress_tracking")
    if {"student", "visible"} <= terms and terms & {"data", "another", "other"}:
        terms.add("privacy")
    data_safety_terms = terms & {"safe", "safety", "secure", "security", "safeguard"}
    if "data" in terms and data_safety_terms:
        terms.difference_update(data_safety_terms)
        terms.add("privacy")
    return terms


def current_faqs(dataset: Dataset) -> list[Record]:
    """Select the newest version of each question as of the dataset clock."""
    latest: dict[str, Record] = {}
    conflicts = set()
    for faq in dataset.faqs.values():
        if date.fromisoformat(faq["updated_at"]) > dataset.now.date():
            continue
        question = " ".join(words(faq["question"]))
        previous = latest.get(question)
        if previous is None or faq["updated_at"] > previous["updated_at"]:
            latest[question] = faq
            conflicts.discard(question)
        elif faq["updated_at"] == previous["updated_at"] and (
            faq["answer"] != previous["answer"] or faq["audience"] != previous["audience"]
        ):
            conflicts.add(question)
    return [faq for question, faq in latest.items() if question not in conflicts]


def search_faqs(dataset: Dataset, caller: Caller, args: SearchFaqsArgs) -> dict:
    query = term_set(args.query)
    internal_requested = "internal" in query
    query.discard("internal")
    if not query:
        raise ToolError("not_found", "No relevant FAQ answer is available.")

    eligible = [
        faq for faq in current_faqs(dataset)
        if (faq["audience"] == "all" and not internal_requested)
        or (caller.role == "coach" and faq["audience"] == "internal")
    ]
    documents = [(faq, term_set(faq["question"]), term_set(faq["answer"])) for faq in eligible]
    document_frequency = Counter(term for _, question, answer in documents for term in question | answer)
    weights = {
        term: 1 + math.log((len(documents) + 1) / (document_frequency[term] + 1)) for term in query
    }
    total_weight = math.fsum(weights.values())
    topics = query & TOPIC_TERMS
    ranked = []

    for faq, question, answer in documents:
        if (query & REQUESTED_DETAILS) - (question | answer):
            continue
        question_matches = query & question
        answer_matches = (query & answer) - question_matches
        matches = question_matches | answer_matches
        if not question_matches or (topics and not topics & matches):
            continue
        question_weight = math.fsum(weights[term] for term in question_matches)
        coverage = math.fsum(weights[term] for term in matches) / total_weight
        specific_question_match = bool(ACTION_TOPICS & question_matches) or (
            bool(topics & question_matches) and coverage >= 0.6
        ) or ("duration" in question_matches and len(matches) >= 2)
        if coverage < 0.6 and not specific_question_match:
            continue
        answer_supports_topic = bool((topics | {"duration"}) & answer_matches) and coverage >= 0.8
        if not specific_question_match and question_weight / total_weight < 0.5 and not answer_supports_topic:
            continue

        score = 3 * question_weight
        score += math.fsum(weights[term] for term in answer_matches)
        score += len(question_matches) / max(len(question), 1)
        ranked.append((score, faq))

    if not ranked:
        raise ToolError("not_found", "No relevant FAQ answer is available.")

    ranked.sort(key=lambda item: (-item[0], item[1]["faq_id"]))
    minimum_score = ranked[0][0] * 0.6
    return {"results": [
        {key: faq[key] for key in ("faq_id", "question", "answer", "updated_at")}
        for score, faq in ranked[:3]
        if score >= minimum_score
    ]}
