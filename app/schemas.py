from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

from .store import parse_timestamp


NonEmptyText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Role = Literal["teen", "parent", "coach"]


class ToolModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class ToolRequest(ToolModel):
    caller_id: Annotated[str, StringConstraints(min_length=1)]
    role: Role
    args: dict[str, Any]


class StudentArgs(ToolModel):
    student_id: NonEmptyText = Field(description="The student's ID from list_students.")


class ListStudentsArgs(ToolModel):
    name: NonEmptyText | None = Field(default=None, description="Optional full or partial student name.")


class ListSessionsArgs(StudentArgs):
    status: Literal["upcoming", "past"] | None = Field(
        default=None, description="Filter by upcoming or past sessions; omit to see all sessions."
    )


class GetProgressArgs(StudentArgs):
    from_date: date | None = Field(default=None, alias="from", description="Inclusive start date, YYYY-MM-DD.")
    to_date: date | None = Field(default=None, alias="to", description="Inclusive end date, YYYY-MM-DD.")

    @field_validator("from_date", "to_date", mode="before")
    @classmethod
    def parse_date(cls, value: Any) -> date | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("Date must be a YYYY-MM-DD string")
        parsed = date.fromisoformat(value)
        if parsed.isoformat() != value:
            raise ValueError("Date must be in YYYY-MM-DD format")
        return parsed

    @model_validator(mode="after")
    def check_date_range(self):
        if self.from_date and self.to_date and self.from_date > self.to_date:
            raise ValueError("The from date must be on or before the to date")
        return self


class SearchFaqsArgs(ToolModel):
    query: NonEmptyText = Field(description="A question about the Alcovia programme or its policies.")


class RescheduleSessionArgs(ToolModel):
    session_id: NonEmptyText = Field(description="The session ID from list_sessions.")
    new_datetime: datetime = Field(description="Proposed start time in ISO 8601 with a timezone offset.")

    @field_validator("new_datetime", mode="before")
    @classmethod
    def parse_new_datetime(cls, value: Any) -> datetime:
        if not isinstance(value, str):
            raise ValueError("New datetime must be an ISO 8601 string with a timezone offset")
        return parse_timestamp(value)


class EscalateToCoachArgs(StudentArgs):
    reason: NonEmptyText = Field(description="A short reason for escalation, such as mentor_change.")
    summary: NonEmptyText = Field(description="A factual summary of the issue and relevant user context.")


class LogFeedbackArgs(StudentArgs):
    text: NonEmptyText = Field(description="The feedback or complaint supplied by the caller.")


TOOL_DEFINITIONS: dict[str, tuple[str, type[ToolModel]]] = {
    "list_students": (
        "Find students the caller is authorized to act for. Use their returned student IDs for other tools. "
        "An optional name filter can narrow the list. If several students match, identify the intended student "
        "before calling a student-specific tool.",
        ListStudentsArgs,
    ),
    "get_roadmap": (
        "Get an authorized student's goals, milestones, statuses and due dates. Use this when asked about "
        "the student's personal roadmap or remaining milestones. Report when a roadmap is unavailable, "
        "and seek clarification when the source records conflict.",
        StudentArgs,
    ),
    "list_sessions": (
        "List an authorized student's sessions in chronological order, including session IDs and family summaries. "
        "Use upcoming for scheduled sessions starting at or after the current time, and past for earlier sessions. "
        "Omit status to see all sessions.",
        ListSessionsArgs,
    ),
    "get_progress": (
        "Get an authorized student's dated progress entries in chronological order. Both date bounds are optional "
        "and inclusive. Omit a bound when the caller has not specified one.",
        GetProgressArgs,
    ),
    "search_faqs": (
        "Find current Alcovia programme information and policy answers relevant to the question. Results respect "
        "the caller's audience permissions. If the question cannot be answered by a relevant FAQ, explain that "
        "the information is unavailable.",
        SearchFaqsArgs,
    ),
    "reschedule_session": (
        "Move an authorized student's existing upcoming session to a specified time. Use list_sessions to identify "
        "the exact session and obtain the intended new datetime with a timezone offset before calling. A successful call changes "
        "the schedule. The current policy requires at least 12 hours' notice before the original session and allows three moves "
        "per student per month. Winter break and student or mentor scheduling conflicts can block the move. Explain any refusal "
        "to the caller and choose a new time or escalate to the coach when appropriate.",
        RescheduleSessionArgs,
    ),
    "escalate_to_coach": (
        "Record an issue requiring the authorized student's assigned coach to follow up. Supply a clear reason and "
        "summary of the caller's request. Use this when the caller requests coach follow-up, for concerns such as mentor "
        "changes or unclear progress. A successful call creates a local task record and returns its ID.",
        EscalateToCoachArgs,
    ),
    "log_feedback": (
        "Record feedback or a complaint on behalf of an authorized student. Supply the caller's actual feedback text. "
        "Use this when the caller wants to register feedback. A successful call creates a local feedback record and returns its ID.",
        LogFeedbackArgs,
    ),
}


def tool_catalogue() -> list[dict[str, Any]]:
    return [
        {"name": name, "description": description, "parameters": schema.model_json_schema()}
        for name, (description, schema) in TOOL_DEFINITIONS.items()
    ]
