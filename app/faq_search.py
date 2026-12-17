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
    "tell know want need get gets got have has had policy information detail details".split()
)

PHRASE_ALIASES = {
    "how many minutes": "duration",
    "how long": "duration",
    "money back": "refund",
    "second child": "sibling",
    "take a break": "pause",
    "on hold": "pause",
    "year long": "duration year",
    "check ins": "checkin",
    "check in": "checkin",
    "get in touch": "contact",
    "year end break": "winter break",
    "christmas break": "winter break",
    "data protection": "privacy",
    "data security": "privacy",
    "progress updates": "progress report",
    "progress update": "progress report",
}

WORD_ALIASES = {
    "program": "programme",
    "coaches": "coach",
    "appointments": "session",
    "appointment": "session",
    "meeting": "session",
    "mentoring": "mentor",
    "rescheduled": "reschedule",
    "rescheduling": "reschedule",
    "rebook": "reschedule",
    "rebooking": "reschedule",
    "move": "reschedule",
    "shift": "reschedule",
    "switch": "change",
    "postpone": "reschedule",
    "cancellation": "cancel",
    "reimbursement": "refund",
    "refunding": "refund",
    "length": "duration",
    "misses": "miss",
    "missed": "miss",
    "skipped": "miss",
    "reach": "contact",
    "reply": "response",
    "respond": "response",
    "paused": "pause",
    "freezing": "pause",
    "freeze": "pause",
    "install": "download",
    "tracked": "track",
    "tracking": "track",
    "pay": "payment",
    "paying": "payment",
    "accepted": "accept",
    "renewal": "retention",
    "renew": "retention",
    "protected": "privacy",
    "protect": "privacy",
    "confidential": "privacy",
    "private": "privacy",
    "college": "university",
    "admission": "application",
    "admissions": "application",
    "escalate": "escalation",
}

# These domain terms distinguish specific FAQ topics from generic shared words.
# A distinctive question match can remain useful even with extra query context.
TOPIC_TERMS = {
    "reschedule", "refund", "workshop", "certificate", "roadmap", "pause", "download",
    "privacy", "university", "sibling", "retention", "escalation", "miss", "winter", "payment", "mentor_change",
}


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
        terms.add(WORD_ALIASES.get(token, token))
    if {"change", "session"} <= terms:
        terms.add("reschedule")
    if {"change", "mentor"} <= terms and "session" not in terms:
        terms.add("mentor_change")
    return terms


def current_faqs(dataset: Dataset) -> list[Record]:
    """Select the newest version of each question as of the dataset clock."""
    latest: dict[str, Record] = {}
    for faq in dataset.faqs.values():
        if date.fromisoformat(faq["updated_at"]) > dataset.now.date():
            continue
        question = " ".join(words(faq["question"]))
        previous = latest.get(question)
        if previous is None or faq["updated_at"] > previous["updated_at"]:
            latest[question] = faq
    return list(latest.values())


def search_faqs(dataset: Dataset, caller: Caller, args: SearchFaqsArgs) -> dict:
    query = term_set(args.query)
    if not query:
        raise ToolError("not_found", "No relevant FAQ answer is available.")

    eligible = [
        faq for faq in current_faqs(dataset)
        if faq["audience"] == "all" or (caller.role == "coach" and faq["audience"] == "internal")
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
        question_matches = query & question
        answer_matches = (query & answer) - question_matches
        matches = question_matches | answer_matches
        if not question_matches or (topics and not topics & matches):
            continue
        question_weight = math.fsum(weights[term] for term in question_matches)
        coverage = math.fsum(weights[term] for term in matches) / total_weight
        specific_question_match = bool(topics & question_matches) or (
            "duration" in question_matches and len(matches) >= 2
        )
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
