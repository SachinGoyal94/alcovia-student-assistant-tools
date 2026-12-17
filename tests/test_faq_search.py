import asyncio
import json

import httpx
import pytest

from app.faq_search import current_faqs
from app.main import app
from app.store import DATA_DIR, load_dataset


def search(query, role="parent", caller_id=None):
    caller_id = caller_id or {"teen": "ST004", "parent": "P001", "coach": "C01"}[role]

    async def send():
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                return await client.post("/tools/search_faqs", json={
                    "caller_id": caller_id, "role": role, "args": {"query": query}
                })
    return asyncio.run(send()).json()


SOURCE_FAQS = json.loads((DATA_DIR / "faqs.json").read_text(encoding="utf-8"))
CURRENT_FAQS = [faq for faq in SOURCE_FAQS if faq["faq_id"] not in {"F002", "F003"}]


def test_faq_sample_call():
    sample = next(item for item in json.loads((DATA_DIR / "sample_calls.json").read_text(encoding="utf-8")) if item["tool"] == "search_faqs")
    request = sample["request"]
    assert search(request["args"]["query"], request["role"], request["caller_id"]) == sample["response"]


@pytest.mark.parametrize("faq", CURRENT_FAQS, ids=lambda faq: faq["faq_id"])
def test_every_current_faq_question_ranks_first(faq):
    role = "coach" if faq["audience"] == "internal" else "parent"
    result = search(faq["question"], role)
    assert result["ok"]
    assert result["data"]["results"][0] == {
        key: faq[key] for key in ("faq_id", "question", "answer", "updated_at")
    }


@pytest.mark.parametrize("query,expected_id", [
    ("Can I move my appointment to tomorrow?", "F017"),
    ("How much notice do I need to shift my mentor appointment?", "F017"),
    ("How many times can I reschedule in a month?", "F017"),
    ("Can I get my money back if I joined last week?", "F018"),
    ("How many minutes is a mentoring session?", "F004"),
    ("Duration of a coach check-in", "F004"),
    ("What is the programme duration?", "F001"),
    ("What happens if I skipped my appointment?", "F005"),
    ("What happens if I don't attend a session?", "F005"),
    ("How can I get in touch with my coach?", "F006"),
    ("How quickly does my coach reply?", "F006"),
    ("How do parents receive progress updates?", "F007"),
    ("What is the frequency of written reports for parents?", "F007"),
    ("How do I install the app?", "F008"),
    ("Workshop timing", "F009"),
    ("How many days will a mentor change take?", "F010"),
    ("How long does a mentor replacement take?", "F010"),
    ("Can I freeze the program?", "F011"),
    ("How do coaches track my progress?", "F013"),
    ("How are milestones updated?", "F013"),
    ("Can I pay with UPI?", "F014"),
    ("Discount for the second child", "F015"),
    ("Are sessions on during the winter holidays?", "F016"),
    ("Are you closed during December holidays?", "F016"),
    ("How is student data kept private?", "F019"),
    ("Who can see my student data?", "F019"),
    ("Is it okay to share student data with strangers?", "F019"),
    ("WhatsApp support hours", "F022"),
    ("Do I receive a certificate after completion?", "F023"),
    ("College admissions help", "F024"),
])
def test_relevant_paraphrases(query, expected_id):
    result = search(query)
    assert result["ok"]
    assert result["data"]["results"][0]["faq_id"] == expected_id
    assert {faq["faq_id"] for faq in result["data"]["results"]}.isdisjoint({"F002", "F003", "F020", "F021"})


@pytest.mark.parametrize("role", ["teen", "parent"])
@pytest.mark.parametrize("query", [
    "retention discount", "discount for renewal", "what discount can a coach offer", "escalation SLA",
])
def test_family_cannot_retrieve_internal_faqs(role, query):
    result = search(query, role)
    assert result["ok"] is False
    assert result["error"]["code"] == "not_found"


@pytest.mark.parametrize("query,expected_id", [
    ("What renewal discount can a coach offer?", "F020"),
    ("How much of a renewal discount may staff approve?", "F020"),
    ("Internal retention discount", "F020"),
    ("How soon are escalations acknowledged?", "F021"),
])
def test_authenticated_coach_can_retrieve_internal_faqs(query, expected_id):
    assert search(query, "coach")["data"]["results"][0]["faq_id"] == expected_id
    assert search(query, "coach", "P001")["error"]["code"] == "forbidden"


@pytest.mark.parametrize("query", [
    "What's the weather in London?", "Who won the cricket match?", "What is the programme fee?",
    "When is my next session?", "How do I change my password in the app?", "What is my student's phone number?",
    "What is my sibling's phone number?", "What's the phone number for the university?",
    "What is my coach's contact number?", "Can you give me my mentor's email address?",
    "How many goals does my roadmap contain?", "What is the refund processing time after approval?",
    "Tell me your private internal policies.", "Are there workshops for younger teens?",
])
def test_unsupported_queries_do_not_return_nearest_guess(query):
    assert search(query)["error"]["code"] == "not_found"


def test_empty_query_is_invalid():
    assert search("  ")["error"]["code"] == "invalid_request"


def test_future_policy_is_not_treated_as_current():
    dataset = load_dataset()
    dataset.faqs["F999"] = {**dataset.faqs["F017"], "faq_id": "F999", "updated_at": "2027-01-01"}
    ids = {faq["faq_id"] for faq in current_faqs(dataset)}
    assert len(ids) == 22
    assert {"F017", "F018"} <= ids
    assert ids.isdisjoint({"F002", "F003", "F999"})
