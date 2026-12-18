import asyncio
from datetime import date

import httpx
import pytest
from pydantic import ValidationError

from app.main import app
from app.schemas import GetProgressArgs, RescheduleSessionArgs, ToolRequest


def test_tool_catalogue_lists_eight_tools_with_argument_schemas():
    async def get_catalogue():
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                return await client.get("/tools")

    response = asyncio.run(get_catalogue())

    assert response.status_code == 200
    tools = {tool["name"]: tool for tool in response.json()}
    assert set(tools) == {
        "list_students",
        "get_roadmap",
        "list_sessions",
        "get_progress",
        "search_faqs",
        "reschedule_session",
        "escalate_to_coach",
        "log_feedback",
    }
    assert all(tool["description"] for tool in tools.values())
    for tool in tools.values():
        assert all(code in tool["description"] for code in ("forbidden", "not_found", "invalid_request", "needs_clarification"))
    assert all(tool["parameters"]["type"] == "object" for tool in tools.values())
    assert set(tools["get_progress"]["parameters"]["properties"]) == {"student_id", "from", "to"}
    assert set(tools["reschedule_session"]["parameters"]["required"]) == {"session_id", "new_datetime"}
    reschedule = tools["reschedule_session"]["description"]
    assert "30 December through 3 January" in reschedule
    assert "Paused students cannot reschedule" in reschedule
    assert "12 hours" in reschedule and "three successful moves" in reschedule


def test_request_requires_supported_role_and_arguments():
    request = ToolRequest.model_validate({"caller_id": "P001", "role": "parent", "args": {}})
    assert request.caller_id == "P001"

    with pytest.raises(ValidationError):
        ToolRequest.model_validate({"caller_id": "P001", "role": "admin", "args": {}})

    with pytest.raises(ValidationError):
        ToolRequest.model_validate({"caller_id": "P001", "role": "parent", "args": []})


@pytest.mark.parametrize("invalid_date", ["17/12/2026", "20261217", "2026-02-30", 1892160000])
def test_progress_rejects_invalid_request_dates(invalid_date):
    with pytest.raises(ValidationError):
        GetProgressArgs.model_validate({"student_id": "ST001", "from": invalid_date})


def test_progress_accepts_iso_dates_and_rejects_inverted_range():
    args = GetProgressArgs.model_validate({"student_id": "ST001", "from": "2026-12-01", "to": "2026-12-21"})
    assert args.from_date == date(2026, 12, 1)
    assert args.to_date == date(2026, 12, 21)

    with pytest.raises(ValidationError):
        GetProgressArgs.model_validate({"student_id": "ST001", "from": "2026-12-21", "to": "2026-12-01"})


@pytest.mark.parametrize("invalid_datetime", ["2026-12-27T17:00:00", "tomorrow evening", 1892160000])
def test_rescheduling_requires_timezone_aware_datetime(invalid_datetime):
    with pytest.raises(ValidationError):
        RescheduleSessionArgs.model_validate({"session_id": "S001", "new_datetime": invalid_datetime})
