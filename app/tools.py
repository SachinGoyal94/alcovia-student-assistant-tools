import re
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


def statement_words(text: str) -> str:
    normalized = text.casefold().replace("’", "'").replace("n't", " not")
    return " ".join(re.findall(r"\w+", normalized))


PENDING_CLAIM = re.compile(
    r"(?:(?:is|remains|status) )?(?:(?:still|now) )?(?:pending|incomplete|unfinished|in progress)\b"
    r"|(?:(?:is|was|has) )?(?:(?:still|now) )?not (?:yet |been )*(?:submitted|complete|completed|finished|done|started|begun)\b"
    r"|(?:is )?yet to be (?:submitted|completed|finished)\b"
)
COMPLETED_CLAIM = re.compile(
    r"(?:(?:is|was|has been) )?(?:now )?(?:complete|completed|finished|done)"
    r"(?: successfully| today| yesterday| as planned| as scheduled)?"
)


def milestone_claims(title: str, text: str) -> set[str]:
    """Find explicit status claims attached to the named milestone, with or without quotes."""
    title_pattern = re.compile(rf"(?<!\w){re.escape(statement_words(title))}(?!\w)")
    claims = set()
    for clause in re.split(r"(?<=[.;!?])\s*|\n", text):
        if clause.rstrip().endswith("?"):
            continue
        statement = statement_words(clause)
        for match in title_pattern.finditer(statement):
            before = statement[:match.start()].strip()
            after = statement[match.end():].strip()
            if re.search(r"\b(?:if|whether|maybe|possibly)\b", before):
                continue
            pending_prefix = re.fullmatch(r"(?:(?:still|now) )?(?:pending|incomplete|unfinished)(?: milestone)?", before)
            if PENDING_CLAIM.match(after) or pending_prefix:
                claims.add("pending")
            elif COMPLETED_CLAIM.fullmatch(after):
                claims.add("done")
    return claims


def get_roadmap(dataset: Dataset, caller: Caller, args: StudentArgs) -> dict:
    student = require_student(dataset, caller, args.student_id)
    student_id = student["student_id"]
    roadmap = dataset.roadmaps.get(student_id)
    if roadmap is None:
        raise ToolError("not_found", "This student does not have a roadmap yet.")

    # Use the latest explicit evidence for each named milestone. Conflicting claims
    # on the same date remain ambiguous because progress entries have no timestamp.
    today = dataset.now.date().isoformat()
    for goal in roadmap["goals"]:
        for milestone in goal["milestones"]:
            if milestone["status"] != "done":
                continue
            claims_by_date: dict[str, set[str]] = {}
            for entry in dataset.progress_by_student.get(student_id, []):
                if not roadmap["updated_at"] < entry["date"] <= today:
                    continue
                claims = milestone_claims(milestone["title"], entry["text"])
                if claims:
                    claims_by_date.setdefault(entry["date"], set()).update(claims)
            if claims_by_date and "pending" in claims_by_date[max(claims_by_date)]:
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
