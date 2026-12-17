from datetime import date

from .access import Caller, ToolError, require_student
from .schemas import GetProgressArgs, ListSessionsArgs, ListStudentsArgs, StudentArgs
from .store import Dataset, Record, parse_timestamp


def list_students(dataset: Dataset, caller: Caller, args: ListStudentsArgs) -> dict:
    name = " ".join(args.name.casefold().split()) if args.name else ""
    students = [
        {key: student[key] for key in ("student_id", "name", "grade", "coach_id", "status")}
        for student_id, student in dataset.students.items()
        if student_id in caller.student_ids and name in student["name"].casefold()
    ]
    return {"students": students}


def get_roadmap(dataset: Dataset, caller: Caller, args: StudentArgs) -> dict:
    student = require_student(dataset, caller, args.student_id)
    student_id = student["student_id"]
    roadmap = dataset.roadmaps.get(student_id)
    if roadmap is None:
        raise ToolError("not_found", "This student does not have a roadmap yet.")

    # Only flag explicit newer reports of a completed milestone still being pending.
    for goal in roadmap["goals"]:
        for milestone in goal["milestones"]:
            if milestone["status"] != "done":
                continue
            quoted_title = f"'{milestone['title'].casefold()}'"
            for entry in dataset.progress_by_student.get(student_id, []):
                if entry["date"] <= roadmap["updated_at"]:
                    continue
                text = entry["text"].casefold()
                if quoted_title in text and ("still pending" in text or "not submitted" in text):
                    raise ToolError(
                        "needs_clarification",
                        f"The roadmap marks '{milestone['title']}' done, but newer progress evidence reports it pending. "
                        "Ask the coach to confirm its status.",
                    )

    return {
        "student_id": student_id,
        "updated_at": roadmap["updated_at"],
        "goals": [
            {
                "goal_id": goal["goal_id"], "title": goal["title"],
                "milestones": [
                    {key: milestone[key] for key in ("milestone_id", "title", "status", "due_date")}
                    for milestone in goal["milestones"]
                ],
            }
            for goal in roadmap["goals"]
        ],
    }


def session_response(session: Record) -> dict:
    result = {key: session[key] for key in (
        "session_id", "student_id", "type", "mentor_name", "start", "duration_min", "status"
    )}
    result["summary"] = session["summary_for_family"]
    return result


def list_sessions(dataset: Dataset, caller: Caller, args: ListSessionsArgs) -> dict:
    student = require_student(dataset, caller, args.student_id)
    sessions = []
    for session in dataset.sessions.values():
        if session["student_id"] != student["student_id"]:
            continue
        start = parse_timestamp(session["start"])
        if args.status == "upcoming" and (start < dataset.now or session["status"] != "scheduled"):
            continue
        if args.status == "past" and start >= dataset.now:
            continue
        sessions.append(session_response(session))
    sessions.sort(key=lambda item: (parse_timestamp(item["start"]), item["session_id"]))
    return {"sessions": sessions}


def get_progress(dataset: Dataset, caller: Caller, args: GetProgressArgs) -> dict:
    student = require_student(dataset, caller, args.student_id)
    entries = []
    for entry in dataset.progress_by_student.get(student["student_id"], []):
        entry_date = date.fromisoformat(entry["date"])
        if args.from_date and entry_date < args.from_date:
            continue
        if args.to_date and entry_date > args.to_date:
            continue
        entries.append({key: entry[key] for key in ("log_id", "student_id", "date", "text")})
    return {"entries": entries}
