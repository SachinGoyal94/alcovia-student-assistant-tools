import asyncio
import json
from contextlib import asynccontextmanager

import httpx
import pytest

from app.main import create_app
from app.store import DATA_DIR


@asynccontextmanager
async def live_client(path):
    app = create_app(path)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            yield client, app


async def call(client, tool, caller_id, role, args):
    response = await client.post(f"/tools/{tool}", json={"caller_id": caller_id, "role": role, "args": args})
    return response.json()


async def move(client, session_id, new_datetime, caller_id="ST001", role="teen"):
    return await call(client, "reschedule_session", caller_id, role, {"session_id": session_id, "new_datetime": new_datetime})


def records(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def test_action_samples_and_log_contents(tmp_path):
    path = tmp_path / "actions_log.jsonl"
    samples = json.loads((DATA_DIR / "sample_calls.json").read_text(encoding="utf-8"))[-3:]

    async def verify():
        async with live_client(path) as (client, app):
            for sample in samples:
                result = await call(client, sample["tool"], **sample["request"])
                assert result == sample["response"]
            sessions = await call(client, "list_sessions", "P014", "parent", {"student_id": "ST014"})
            assert next(session for session in sessions["data"]["sessions"] if session["session_id"] == "S005")["start"] == "2026-12-28T17:30:00+05:30"

    asyncio.run(verify())
    entries = records(path)
    assert [entry["tool"] for entry in entries] == [sample["tool"] for sample in samples]
    for entry, sample in zip(entries, samples):
        assert entry["caller_id"] == sample["request"]["caller_id"]
        assert entry["role"] == sample["request"]["role"]
        assert entry["args"] == sample["request"]["args"]
        assert entry["timestamp"] == "2026-12-21T10:00:00+05:30"
        assert entry["result"] == sample["response"]["data"]
    assert entries[0]["previous_start"] == "2026-12-29T16:30:00+05:30"


@pytest.mark.parametrize("session_id,new_datetime,caller_id,role,code", [
    ("S001", "2026-12-28T16:00:00+05:30", "P007", "parent", "forbidden"),
    ("S999", "2026-12-28T16:00:00+05:30", "ST001", "teen", "forbidden"),
    ("S006", "2026-12-28T16:00:00+05:30", "ST002", "teen", "forbidden"),
    ("S009", "2026-12-28T16:00:00+05:30", "ST004", "teen", "forbidden"),
    ("S061", "2026-12-28T16:00:00+05:30", "ST013", "teen", "forbidden"),
    ("S007", "2026-12-28T16:00:00+05:30", "ST007", "teen", "forbidden"),
    ("S001", "2026-12-20T16:00:00+05:30", "ST001", "teen", "invalid_request"),
    ("S001", "2026-12-22T12:30:00Z", "ST001", "teen", "invalid_request"),
    ("S001", "2026-12-25T18:00:00", "ST001", "teen", "invalid_request"),
    ("S001", "2026-12-30T11:00:00+05:30", "ST001", "teen", "forbidden"),
    ("S001", "2027-01-03T11:00:00+05:30", "ST001", "teen", "forbidden"),
    ("S001", "2026-12-29T23:30:00+05:30", "ST001", "teen", "forbidden"),
    ("S001", "2026-12-29T19:00:00Z", "ST001", "teen", "forbidden"),
    ("S001", "2026-12-26T16:15:00+05:30", "ST001", "teen", "invalid_request"),
    ("S003", "2026-12-24T17:15:00+05:30", "ST006", "teen", "invalid_request"),
    ("S004", "2026-12-21T11:45:00+05:30", "ST006", "teen", "invalid_request"),
])
def test_refused_reschedules_leave_state_and_log_unchanged(tmp_path, session_id, new_datetime, caller_id, role, code):
    path = tmp_path / "actions_log.jsonl"

    async def verify():
        async with live_client(path) as (client, app):
            original = {key: row["start"] for key, row in app.state.dataset.sessions.items()}
            result = await move(client, session_id, new_datetime, caller_id, role)
            assert result["ok"] is False
            assert result["error"]["code"] == code
            assert {key: row["start"] for key, row in app.state.dataset.sessions.items()} == original
            assert records(path) == []

    asyncio.run(verify())


@pytest.mark.parametrize("session_id,new_datetime,caller_id,role", [
    ("S001", "2026-12-26T16:45:00+05:30", "C01", "coach"),  # Adjacent mentor sessions are allowed.
    ("S005", "2026-12-23T18:00:00+05:30", "P014", "parent"),  # Cancelled session does not block this time.
    ("S001", "2027-01-04T00:00:00+05:30", "ST001", "teen"),  # First instant after winter break.
    ("S068", "2027-01-04T15:00:00+05:30", "ST015", "teen"),  # A pre-existing break booking can be moved out.
    ("S001", "2026-12-28T10:30:00+00:00", "ST001", "teen"),  # Equivalent UTC instants are valid.
])
def test_available_boundary_slots_are_accepted(tmp_path, session_id, new_datetime, caller_id, role):
    path = tmp_path / "actions_log.jsonl"

    async def verify():
        async with live_client(path) as (client, app):
            result = await move(client, session_id, new_datetime, caller_id, role)
            assert result["ok"]
            assert result["data"]["session"]["start"] == new_datetime
            assert len(records(path)) == 1

    asyncio.run(verify())


def test_notice_boundary_uses_latest_twelve_hour_policy(tmp_path):
    path = tmp_path / "actions_log.jsonl"

    async def verify():
        async with live_client(path) as (client, app):
            app.state.dataset.sessions["S001"]["start"] = "2026-12-21T21:59:59+05:30"
            refused = await move(client, "S001", "2026-12-28T15:00:00+05:30")
            assert refused["error"]["code"] == "forbidden"
            app.state.dataset.sessions["S001"]["start"] = "2026-12-21T22:00:00+05:30"
            accepted = await move(client, "S001", "2026-12-28T15:00:00+05:30")
            assert accepted["ok"]
            assert len(records(path)) == 1

    asyncio.run(verify())


def test_quota_shared_across_sessions_callers_and_restart(tmp_path):
    path = tmp_path / "actions_log.jsonl"

    async def verify():
        async with live_client(path) as (client, app):
            assert (await move(client, "S001", "2026-12-27T15:00:00+05:30"))["ok"]
            assert (await move(client, "S001", "2026-12-28T15:00:00+05:30", "P001", "parent"))["ok"]
            assert (await move(client, "S016", "2027-01-06T16:00:00+05:30", "C01", "coach"))["ok"]
        async with live_client(path) as (client, app):
            assert app.state.dataset.sessions["S001"]["start"] == "2026-12-28T15:00:00+05:30"
            assert app.state.dataset.sessions["S016"]["start"] == "2027-01-06T16:00:00+05:30"
            refused = await move(client, "S001", "2026-12-29T15:00:00+05:30")
            assert refused["error"]["code"] == "forbidden"
            assert len(records(path)) == 3
            assert (await move(client, "S002", "2026-12-28T16:00:00+05:30", "P004", "parent"))["ok"]
            assert len(records(path)) == 4

    asyncio.run(verify())


def test_feedback_and_escalation_permissions_and_unique_ids(tmp_path):
    path = tmp_path / "actions_log.jsonl"

    async def verify():
        async with live_client(path) as (client, app):
            escalation = {"student_id": "ST013", "reason": "support", "summary": "Please contact us about the pause."}
            feedback = {"student_id": "ST013", "text": "The schedule is inconvenient."}
            for tool, args in (("escalate_to_coach", escalation), ("log_feedback", feedback)):
                assert (await call(client, tool, "P001", "parent", args))["error"]["code"] == "forbidden"
            assert (await call(client, "log_feedback", "P013", "parent", {**feedback, "text": "  "}))["error"]["code"] == "invalid_request"
            assert (await call(client, "escalate_to_coach", "P013", "parent", {**escalation, "summary": "  "}))["error"]["code"] == "invalid_request"
            assert records(path) == []
            first_task = (await call(client, "escalate_to_coach", "P013", "parent", escalation))["data"]["task"]
            first_feedback = (await call(client, "log_feedback", "ST013", "teen", feedback))["data"]["feedback"]
            assert first_task["coach_id"] == "C03"
        async with live_client(path) as (client, app):
            second_task = (await call(client, "escalate_to_coach", "C03", "coach", escalation))["data"]["task"]
            second_feedback = (await call(client, "log_feedback", "P013", "parent", feedback))["data"]["feedback"]
            assert first_task["task_id"] != second_task["task_id"]
            assert first_feedback["feedback_id"] != second_feedback["feedback_id"]
            assert len(records(path)) == 4

    asyncio.run(verify())


def test_escalation_refuses_unverified_coach_relationship(tmp_path):
    path = tmp_path / "actions_log.jsonl"

    async def verify():
        async with live_client(path) as (client, app):
            app.state.dataset.coaches["C01"]["student_ids"].remove("ST001")
            result = await call(client, "escalate_to_coach", "ST001", "teen", {
                "student_id": "ST001", "reason": "support", "summary": "Please contact my coach."
            })
            assert result["ok"] is False
            assert result["error"]["code"] == "needs_clarification"
            assert records(path) == []

    asyncio.run(verify())


def test_reset_restores_fixtures_and_action_history(tmp_path):
    path = tmp_path / "actions_log.jsonl"
    original_bytes = (DATA_DIR / "sessions.json").read_bytes()

    async def verify():
        async with live_client(path) as (client, app):
            assert (await move(client, "S001", "2026-12-27T15:00:00+05:30"))["ok"]
            await call(client, "log_feedback", "ST001", "teen", {"student_id": "ST001", "text": "Feedback"})
            assert len(records(path)) == 2
            assert (await client.post("/reset")).json() == {"ok": True, "data": {}}
            assert path.read_bytes() == b""
            assert app.state.dataset.sessions["S001"]["start"] == "2026-12-22T18:00:00+05:30"
            assert (await move(client, "S001", "2026-12-27T15:00:00+05:30"))["ok"]
            feedback = await call(client, "log_feedback", "ST001", "teen", {"student_id": "ST001", "text": "New feedback"})
            assert feedback["data"]["feedback"]["feedback_id"] == "FB-0001"
            assert (await client.post("/reset")).json()["ok"]
        async with live_client(path) as (client, app):
            assert app.state.dataset.sessions["S001"]["start"] == "2026-12-22T18:00:00+05:30"
            assert records(path) == []

    asyncio.run(verify())
    assert (DATA_DIR / "sessions.json").read_bytes() == original_bytes


def test_concurrent_requests_cannot_double_book_mentor(tmp_path):
    path = tmp_path / "actions_log.jsonl"

    async def verify():
        async with live_client(path) as (client, app):
            target = "2026-12-28T16:00:00+05:30"
            results = await asyncio.gather(
                move(client, "S001", target, "P001", "parent"),
                move(client, "S002", target, "P004", "parent"),
            )
            assert sum(result["ok"] for result in results) == 1
            assert next(result for result in results if not result["ok"])["error"]["code"] == "invalid_request"
            assert len(records(path)) == 1

    asyncio.run(verify())


def test_concurrent_requests_cannot_exceed_monthly_quota(tmp_path):
    path = tmp_path / "actions_log.jsonl"

    async def verify():
        async with live_client(path) as (client, app):
            assert (await move(client, "S001", "2026-12-27T15:00:00+05:30"))["ok"]
            assert (await move(client, "S001", "2026-12-28T15:00:00+05:30"))["ok"]
            results = await asyncio.gather(
                move(client, "S001", "2026-12-29T15:00:00+05:30"),
                move(client, "S016", "2027-01-06T16:00:00+05:30"),
            )
            assert sum(result["ok"] for result in results) == 1
            assert next(result for result in results if not result["ok"])["error"]["code"] == "forbidden"
            assert len(records(path)) == 3

    asyncio.run(verify())


def test_changed_policy_requires_review(tmp_path):
    path = tmp_path / "actions_log.jsonl"

    async def verify():
        async with live_client(path) as (client, app):
            app.state.dataset.faqs["F017"]["updated_at"] = "2026-12-20"
            result = await move(client, "S001", "2026-12-28T15:00:00+05:30")
            assert result["error"]["code"] == "needs_clarification"
            assert records(path) == []

    asyncio.run(verify())


def test_failed_log_write_does_not_change_schedule(tmp_path, monkeypatch):
    path = tmp_path / "actions_log.jsonl"

    def fail_replace(*args):
        raise OSError("Simulated log failure")

    async def verify():
        async with live_client(path) as (client, app):
            assert (await move(client, "S001", "2026-12-27T15:00:00+05:30"))["ok"]
            original_log = path.read_bytes()
            with monkeypatch.context() as patch:
                patch.setattr("app.actions.os.replace", fail_replace)
                result = await move(client, "S001", "2026-12-28T15:00:00+05:30")
                assert result["ok"] is False
                assert app.state.dataset.sessions["S001"]["start"] == "2026-12-27T15:00:00+05:30"
                assert path.read_bytes() == original_log
                assert (await client.post("/reset")).json()["ok"] is False
                assert app.state.dataset.sessions["S001"]["start"] == "2026-12-27T15:00:00+05:30"
            assert (await move(client, "S001", "2026-12-28T15:00:00+05:30"))["ok"]
            assert len(records(path)) == 2

    asyncio.run(verify())


def test_all_fixture_identities_cannot_mutate_other_students(tmp_path):
    path = tmp_path / "actions_log.jsonl"

    def source(name):
        return json.loads((DATA_DIR / name).read_text(encoding="utf-8"))

    student_ids = {student["student_id"] for student in source("students.json")}
    callers = [(student_id, "teen", {student_id}) for student_id in sorted(student_ids)]
    callers += [(parent["parent_id"], "parent", set(parent["student_ids"])) for parent in source("parents.json")]
    callers += [(coach["coach_id"], "coach", set(coach["student_ids"])) for coach in source("coaches.json")]
    sessions = {session["session_id"]: session["student_id"] for session in source("sessions.json")}

    async def verify():
        async with live_client(path) as (client, app):
            original = {key: session["start"] for key, session in app.state.dataset.sessions.items()}
            for caller_id, role, allowed in callers:
                for student_id in sorted(student_ids - allowed):
                    escalation = await call(client, "escalate_to_coach", caller_id, role, {
                        "student_id": student_id, "reason": "support", "summary": "Unauthorized request"
                    })
                    feedback = await call(client, "log_feedback", caller_id, role, {
                        "student_id": student_id, "text": "Unauthorized request"
                    })
                    for result in (escalation, feedback):
                        assert result == {"ok": False, "error": {"code": "forbidden", "message": "Caller cannot access this student."}}
                for session_id, student_id in sessions.items():
                    if student_id in allowed:
                        continue
                    result = await move(client, session_id, "2026-12-28T15:00:00+05:30", caller_id, role)
                    assert result == {"ok": False, "error": {"code": "forbidden", "message": "Caller cannot access this session."}}
            assert records(path) == []
            assert {key: session["start"] for key, session in app.state.dataset.sessions.items()} == original

    asyncio.run(verify())
