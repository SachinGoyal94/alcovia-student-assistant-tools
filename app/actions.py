import json
import os
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

from .access import Caller, ToolError, require_student
from .faq_search import current_faqs
from .schemas import EscalateToCoachArgs, LogFeedbackArgs, RescheduleSessionArgs, ToolModel
from .store import Dataset, Record, normalize_id, parse_timestamp
from .tools import session_response


ACTION_LOG_PATH = Path(__file__).resolve().parents[1] / "actions_log.jsonl"
NOTICE_PERIOD = timedelta(hours=12)  # Current policy F017.
MONTHLY_LIMIT = 3
REVIEWED_SCHEDULING_FAQS = {"F017": "2026-09-01", "F016": "2026-11-15"}


class ActionJournal:
    """Durable action records and replay for the single-process service."""

    def __init__(self, path: Path):
        self.path = path
        self.records: list[Record] = []
        if path.exists():
            with path.open(encoding="utf-8") as file:
                self.records = [json.loads(line) for line in file if line.strip()]

    def restore_sessions(self, dataset: Dataset) -> None:
        for record in self.records:
            if record["tool"] != "reschedule_session":
                continue
            moved = record["result"]["session"]
            session = dataset.sessions.get(moved["session_id"])
            if (
                session is None
                or session["student_id"] != moved["student_id"]
                or session["start"] != record["previous_start"]
            ):
                raise ValueError("Action history conflicts with the original session data")
            parse_timestamp(moved["start"])
            session["start"] = moved["start"]

    def _persist(self, records: list[Record]) -> None:
        # Publish a whole JSONL file atomically so a failed write cannot leave a partial action.
        temporary_path = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", newline="\n", delete=False,
                dir=self.path.parent, prefix=f".{self.path.name}.", suffix=".tmp",
            ) as file:
                temporary_path = Path(file.name)
                for record in records:
                    file.write(json.dumps(record, ensure_ascii=True) + "\n")
                file.flush()
                os.fsync(file.fileno())
            os.replace(temporary_path, self.path)
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)

    def append(self, record: Record) -> None:
        updated = [*self.records, record]
        self._persist(updated)
        self.records = updated

    def clear(self) -> None:
        self._persist([])
        self.records = []

    def next_id(self, tool: str, prefix: str) -> str:
        count = sum(record["tool"] == tool for record in self.records)
        return f"{prefix}-{count + 1:04d}"

    def monthly_reschedules(self, student_id: str, now: datetime) -> int:
        month = (now.year, now.month)
        count = 0
        for record in self.records:
            if record["tool"] == "reschedule_session" and record["student_id"] == student_id:
                timestamp = parse_timestamp(record["timestamp"]).astimezone(now.tzinfo)
                if (timestamp.year, timestamp.month) == month:
                    count += 1
        return count


def record_action(
    journal: ActionJournal, dataset: Dataset, caller: Caller, tool: str,
    args: ToolModel, student_id: str, result: dict, *, previous_start: str | None = None,
) -> None:
    entry = {
        "tool": tool,
        "caller_id": caller.caller_id,
        "role": caller.role,
        "student_id": student_id,
        "timestamp": dataset.now.isoformat(),
        "args": args.model_dump(mode="json", by_alias=True),
        "result": result,
    }
    if previous_start is not None:
        entry["previous_start"] = previous_start
    journal.append(entry)


def overlaps_winter_break(start: datetime, end: datetime) -> bool:
    first_day = start.date()
    last_day = (end - timedelta(microseconds=1)).date()
    for offset in range((last_day - first_day).days + 1):
        day = first_day + timedelta(days=offset)
        if (day.month == 12 and day.day >= 30) or (day.month == 1 and day.day <= 3):
            return True
    return False


def reschedule_session(dataset: Dataset, caller: Caller, args: RescheduleSessionArgs, journal: ActionJournal) -> dict:
    session = dataset.sessions.get(normalize_id(args.session_id)) if args.session_id.isascii() else None
    if session is None or session["student_id"] not in caller.student_ids:
        raise ToolError("forbidden", "Caller cannot access this session.")
    student = require_student(dataset, caller, session["student_id"])
    if student["status"] != "active":
        raise ToolError("forbidden", "Only active students can reschedule sessions.")

    original_start = parse_timestamp(session["start"])
    if session["status"] != "scheduled" or original_start <= dataset.now:
        raise ToolError("forbidden", "Only upcoming scheduled sessions can be rescheduled.")

    # The business rules implement the reviewed current FAQs. Refuse if those versions change.
    current_versions = {faq["faq_id"]: faq["updated_at"] for faq in current_faqs(dataset)}
    if any(current_versions.get(faq_id) != version for faq_id, version in REVIEWED_SCHEDULING_FAQS.items()):
        raise ToolError("needs_clarification", "The scheduling policy requires review by the coach.")

    if original_start - dataset.now < NOTICE_PERIOD:
        raise ToolError("forbidden", "Rescheduling requires at least 12 hours' notice before the original session.")
    if journal.monthly_reschedules(student["student_id"], dataset.now) >= MONTHLY_LIMIT:
        raise ToolError("forbidden", "The student has reached the monthly limit of three reschedules.")

    try:
        new_start = args.new_datetime.astimezone(dataset.now.tzinfo)
        new_end = new_start + timedelta(minutes=session["duration_min"])
    except (ValueError, OverflowError) as error:
        raise ToolError("invalid_request", "The proposed datetime is outside the supported range.") from error
    if new_start <= dataset.now or new_start == original_start:
        raise ToolError("invalid_request", "Choose a different start time in the future.")
    if overlaps_winter_break(new_start, new_end):
        raise ToolError("forbidden", "Sessions cannot be scheduled during the winter break from 30 December to 3 January.")

    for other in dataset.sessions.values():
        if other["session_id"] == session["session_id"] or other["status"] != "scheduled":
            continue
        if other["student_id"] != session["student_id"] and other["mentor_id"] != session["mentor_id"]:
            continue
        other_start = parse_timestamp(other["start"])
        other_end = other_start + timedelta(minutes=other["duration_min"])
        if new_start < other_end and other_start < new_end:
            raise ToolError("invalid_request", "The proposed time conflicts with an existing student or mentor session.")

    updated = {**session, "start": args.new_datetime.isoformat()}
    result = {"session": session_response(updated)}
    record_action(
        journal, dataset, caller, "reschedule_session", args, student["student_id"], result,
        previous_start=session["start"],
    )
    dataset.sessions[session["session_id"]] = updated
    return result


def escalate_to_coach(dataset: Dataset, caller: Caller, args: EscalateToCoachArgs, journal: ActionJournal) -> dict:
    student = require_student(dataset, caller, args.student_id)
    coach = dataset.coaches.get(student["coach_id"])
    if coach is None or student["student_id"] not in coach["student_ids"]:
        raise ToolError("needs_clarification", "The student's assigned coach could not be verified.")

    result = {"task": {
        "task_id": journal.next_id("escalate_to_coach", "T"),
        "student_id": student["student_id"],
        "coach_id": coach["coach_id"],
        "reason": args.reason,
    }}
    record_action(journal, dataset, caller, "escalate_to_coach", args, student["student_id"], result)
    return result


def log_feedback(dataset: Dataset, caller: Caller, args: LogFeedbackArgs, journal: ActionJournal) -> dict:
    student = require_student(dataset, caller, args.student_id)
    result = {"feedback": {
        "feedback_id": journal.next_id("log_feedback", "FB"),
        "student_id": student["student_id"],
    }}
    record_action(journal, dataset, caller, "log_feedback", args, student["student_id"], result)
    return result
