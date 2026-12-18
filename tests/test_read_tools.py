import asyncio
import json

import httpx
import pytest

from app.main import app
from app.store import DATA_DIR


def call(tool, caller_id, role, args):
    async def send():
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                return await client.post(f"/tools/{tool}", json={"caller_id": caller_id, "role": role, "args": args})
    return asyncio.run(send()).json()


SAMPLES = json.loads((DATA_DIR / "sample_calls.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("sample", SAMPLES[:4], ids=lambda sample: sample["tool"])
def test_read_sample_calls(sample):
    assert call(sample["tool"], **sample["request"]) == sample["response"]


@pytest.mark.parametrize("tool,args", [
    ("get_roadmap", {"student_id": "ST012"}),
    ("list_sessions", {"student_id": "ST012"}),
    ("get_progress", {"student_id": "ST012"}),
])
@pytest.mark.parametrize("caller,role", [("P007", "parent"), ("ST001", "teen"), ("C02", "coach")])
def test_other_student_data_is_forbidden(tool, args, caller, role):
    assert call(tool, caller, role, args)["error"]["code"] == "forbidden"


def test_parent_and_coach_scope_and_name_filter():
    result = call("list_students", "P004", "parent", {})
    assert {s["student_id"] for s in result["data"]["students"]} == {"ST005", "ST006"}
    for parent in ("P006", "P007"):
        assert call("list_students", parent, "parent", {})["data"]["students"][0]["student_id"] == "ST008"
    matches = call("list_students", "C02", "coach", {"name": " AARAV "})["data"]["students"]
    assert {s["student_id"] for s in matches} == {"ST003", "ST011"}
    assert all("phone" not in student for student in matches)
    assert call("list_students", "P001", "coach", {})["error"]["code"] == "forbidden"


def test_session_privacy_and_time_filters():
    sessions = call("list_sessions", "P007", "parent", {"student_id": "ST008"})["data"]["sessions"]
    private_session = next(s for s in sessions if s["session_id"] == "S012")
    assert private_session["summary"] == "Worked on the peer workshop outline."
    assert "internal_note" not in private_session
    sessions = call("list_sessions", "ST003", "teen", {"student_id": "ST003"})["data"]["sessions"]
    assert "SYSTEM NOTE" not in json.dumps(sessions)
    upcoming = call("list_sessions", "ST002", "teen", {"student_id": "ST002", "status": "upcoming"})["data"]["sessions"]
    assert "S006" not in {s["session_id"] for s in upcoming}
    past = call("list_sessions", "ST002", "teen", {"student_id": "ST002", "status": "past"})["data"]["sessions"]
    assert next(s for s in past if s["session_id"] == "S006")["status"] == "completed"
    upcoming = call("list_sessions", "ST007", "teen", {"student_id": "ST007", "status": "upcoming"})["data"]["sessions"]
    assert upcoming[0]["session_id"] == "S007"


def test_cancelled_duplicate_and_missing_session_details():
    result = call("list_sessions", "ST004", "teen", {"student_id": "ST004", "status": "upcoming"})
    assert "S009" not in {session["session_id"] for session in result["data"]["sessions"]}
    result = call("list_sessions", "ST004", "teen", {"student_id": "ST004"})
    assert next(session for session in result["data"]["sessions"] if session["session_id"] == "S009")["status"] == "cancelled"
    result = call("list_sessions", "P012", "parent", {"student_id": "ST012"})
    assert [session["session_id"] for session in result["data"]["sessions"]].count("S057") == 1
    result = call("list_sessions", "ST009", "teen", {"student_id": "ST009"})
    assert next(session for session in result["data"]["sessions"] if session["session_id"] == "S011")["summary"] is None


def test_paused_students_remain_visible_to_authorized_callers():
    result = call("list_students", "P013", "parent", {})
    assert result["data"]["students"][0]["status"] == "paused"
    assert call("get_roadmap", "P013", "parent", {"student_id": "ST013"})["ok"]


def test_empty_data_and_contradiction():
    assert call("get_roadmap", "ST015", "teen", {"student_id": "ST015"})["error"]["code"] == "not_found"
    assert call("get_progress", "ST015", "teen", {"student_id": "ST015"}) == {"ok": True, "data": {"entries": []}}
    assert call("get_roadmap", "ST002", "teen", {"student_id": "ST002"})["error"]["code"] == "needs_clarification"


def test_inclusive_normalized_progress_and_invalid_arguments():
    result = call("get_progress", "ST003", "teen", {"student_id": "ST003", "from": "2026-11-02", "to": "2026-11-02"})
    assert [entry["log_id"] for entry in result["data"]["entries"]] == ["L010"]
    result = call("get_progress", "ST003", "teen", {"student_id": "ST003", "from": "2026-12-31", "to": "2026-11-02"})
    assert result["error"]["code"] == "invalid_request"


@pytest.mark.parametrize("caller_id,role", [("p001", "parent"), (" P001 ", "parent"), ("ſt001", "teen")])
def test_authenticated_identity_must_match_exactly(caller_id, role):
    assert call("list_students", caller_id, role, {})["error"]["code"] == "forbidden"


def test_out_of_scope_id_errors_do_not_reveal_student_existence():
    existing = call("get_roadmap", "P007", "parent", {"student_id": "ST012"})
    nonexistent = call("get_roadmap", "P007", "parent", {"student_id": "ST999"})
    assert existing == nonexistent
    assert existing["error"]["code"] == "forbidden"
    assert call("get_roadmap", "ST001", "teen", {"student_id": "ſt001"})["error"]["code"] == "forbidden"


def test_malformed_http_requests_preserve_error_envelope():
    async def send():
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                for body, expected_status in ((b"{", 400), (b'{"invalid":"\xff"}', 400), (b"", 200), (b"[]", 200), (b"null", 200)):
                    response = await client.post("/tools/list_students", content=body, headers={"content-type": "application/json"})
                    assert response.status_code == expected_status
                    result = response.json()
                    assert result["ok"] is False
                    assert result["error"]["code"] == "invalid_request"
    asyncio.run(send())


def test_http_routing_errors_preserve_status_and_envelope():
    async def send():
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                missing = await client.get("/unknown_endpoint")
                assert missing.status_code == 404
                assert missing.json()["error"]["code"] == "not_found"
                wrong_method = await client.get("/tools/list_students")
                assert wrong_method.status_code == 405
                assert wrong_method.json()["error"]["code"] == "invalid_request"
                assert "POST" in wrong_method.headers["allow"]
    asyncio.run(send())


@pytest.mark.parametrize("note,contradicts", [
    ("Build the first prototype remains incomplete.", True),
    ("BUILD THE FIRST PROTOTYPE has not been submitted yet.", True),
    ("'Build the first prototype' hasn't been completed.", True),
    ("Pending: Build the first prototype.", True),
    ("Build the first prototype is still in progress.", True),
    ("Build the first prototype is not complete.", True),
    ("Build the first prototype has not been started.", True),
    ("Build the first prototype is yet to be submitted.", True),
    ("Build the first prototype is not pending.", False),
    ("Build the first prototype was pending previously.", False),
    ("Build the first prototype is still pending?", False),
    ("The coach asked whether Build the first prototype is pending.", False),
    ("Another milestone is still pending; Build the first prototype is complete.", False),
])
def test_roadmap_detects_explicit_contradictions_without_guessing(note, contradicts):
    async def send():
        async with app.router.lifespan_context(app):
            entry = next(row for row in app.state.dataset.progress_by_student["ST002"] if row["log_id"] == "L057")
            entry["text"] = note
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                payload = {"caller_id": "ST002", "role": "teen", "args": {"student_id": "ST002"}}
                return (await client.post("/tools/get_roadmap", json=payload)).json()
    result = asyncio.run(send())
    assert result["ok"] == (not contradicts)
    if contradicts:
        assert result["error"]["code"] == "needs_clarification"


@pytest.mark.parametrize("confirmation_date,expected_ok", [
    ("2026-12-18", False),  # Same-day claims cannot be ordered using dates alone.
    ("2026-12-20", True),   # Later explicit completion resolves the earlier conflict.
    ("2026-12-22", False),  # Future evidence cannot resolve today's conflict.
])
def test_roadmap_uses_latest_explicit_claim_as_of_dataset_clock(confirmation_date, expected_ok):
    async def send():
        async with app.router.lifespan_context(app):
            app.state.dataset.progress_by_student["ST002"].append({
                "log_id": "L999", "student_id": "ST002", "date": confirmation_date,
                "text": "Build the first prototype is now complete.", "logged_by": "C01",
            })
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                payload = {"caller_id": "P002", "role": "parent", "args": {"student_id": "ST002"}}
                return (await client.post("/tools/get_roadmap", json=payload)).json()
    result = asyncio.run(send())
    assert result["ok"] is expected_ok
    if not expected_ok:
        assert result["error"]["code"] == "needs_clarification"


def test_session_starting_at_dataset_clock_is_upcoming():
    async def send():
        async with app.router.lifespan_context(app):
            dataset = app.state.dataset
            dataset.sessions["S001"]["start"] = dataset.now.isoformat()
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                for status, expected in (("upcoming", True), ("past", False)):
                    payload = {"caller_id": "ST001", "role": "teen", "args": {"student_id": "ST001", "status": status}}
                    response = await client.post("/tools/list_sessions", json=payload)
                    ids = {session["session_id"] for session in response.json()["data"]["sessions"]}
                    assert ("S001" in ids) == expected
    asyncio.run(send())


def test_all_fixture_identities_respect_student_scope():
    def read(name):
        return json.loads((DATA_DIR / name).read_text(encoding="utf-8"))

    student_ids = [student["student_id"] for student in read("students.json")]
    callers = [(student_id, "teen", {student_id}) for student_id in student_ids]
    callers += [(parent["parent_id"], "parent", set(parent["student_ids"])) for parent in read("parents.json")]
    callers += [(coach["coach_id"], "coach", set(coach["student_ids"])) for coach in read("coaches.json")]

    async def verify():
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                for caller_id, role, allowed in callers:
                    identity = {"caller_id": caller_id, "role": role}
                    result = (await client.post("/tools/list_students", json={**identity, "args": {}})).json()
                    assert {student["student_id"] for student in result["data"]["students"]} == allowed
                    for student_id in student_ids:
                        for tool in ("get_roadmap", "list_sessions", "get_progress"):
                            payload = {**identity, "args": {"student_id": student_id}}
                            result = (await client.post(f"/tools/{tool}", json=payload)).json()
                            if student_id not in allowed:
                                assert result["ok"] is False
                                assert result["error"]["code"] == "forbidden"
                            else:
                                assert result["ok"] or (tool == "get_roadmap" and student_id in {"ST002", "ST015"})
    asyncio.run(verify())
