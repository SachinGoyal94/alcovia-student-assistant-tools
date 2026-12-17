from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any


DATA_DIR = Path(__file__).resolve().parents[1] / "data"
Record = dict[str, Any]


def normalize_id(value: str) -> str:
    return value.strip().upper()


def parse_timestamp(value: str) -> datetime:
    timestamp = datetime.fromisoformat(value)
    if timestamp.utcoffset() is None:
        raise ValueError("Datetime must include a timezone offset")
    return timestamp


def normalize_progress_date(value: str) -> str:
    if "/" in value:
        return datetime.strptime(value, "%d/%m/%Y").date().isoformat()
    return date.fromisoformat(value).isoformat()


def read_json(path: Path) -> Any:
    with path.open(encoding="utf-8") as file:
        return json.load(file)


def load_index(path: Path, id_field: str) -> dict[str, Record]:
    """Index records by canonical ID and collapse identical duplicate rows."""
    records: dict[str, Record] = {}
    for record in read_json(path):
        record_id = normalize_id(record[id_field])
        record[id_field] = record_id
        if record_id in records and records[record_id] != record:
            raise ValueError(f"Conflicting records in {path.name} for {record_id}")
        records[record_id] = record
    return records


@dataclass
class Dataset:
    now: datetime
    timezone: str
    students: dict[str, Record]
    parents: dict[str, Record]
    coaches: dict[str, Record]
    roadmaps: dict[str, Record]
    sessions: dict[str, Record]
    progress_by_student: dict[str, list[Record]]
    faqs: dict[str, Record]


def load_dataset(data_dir: Path = DATA_DIR) -> Dataset:
    """Load a fresh working copy of the supplied JSON data."""
    meta = read_json(data_dir / "meta.json")
    now = parse_timestamp(meta["now"])

    students = load_index(data_dir / "students.json", "student_id")
    for student in students.values():
        student["name"] = " ".join(student["name"].split())
        student["coach_id"] = normalize_id(student["coach_id"])
        student["parent_ids"] = [normalize_id(value) for value in student["parent_ids"]]

    parents = load_index(data_dir / "parents.json", "parent_id")
    for parent in parents.values():
        parent["student_ids"] = [normalize_id(value) for value in parent["student_ids"]]

    coaches = load_index(data_dir / "coaches.json", "coach_id")
    for coach in coaches.values():
        coach["student_ids"] = [normalize_id(value) for value in coach["student_ids"]]

    roadmaps = load_index(data_dir / "roadmaps.json", "student_id")

    sessions = load_index(data_dir / "sessions.json", "session_id")
    for session in sessions.values():
        session["student_id"] = normalize_id(session["student_id"])
        session["mentor_id"] = normalize_id(session["mentor_id"])
        start = parse_timestamp(session["start"])
        # Missing family summaries have the null representation in the API contract.
        summary = session["summary_for_family"] or ""
        session["summary_for_family"] = summary.strip() or None
        # The source explicitly confirms completion despite the stale scheduled status.
        if (
            start < now
            and session["status"] == "scheduled"
            and session["internal_note"] == "Session happened; status not updated in sheet."
            and session["summary_for_family"]
        ):
            session["status"] = "completed"

    progress_by_student: dict[str, list[Record]] = {}
    progress_logs = load_index(data_dir / "progress_logs.json", "log_id")
    for entry in progress_logs.values():
        student_id = normalize_id(entry["student_id"])
        entry["student_id"] = student_id
        entry["logged_by"] = normalize_id(entry["logged_by"])
        entry["date"] = normalize_progress_date(entry["date"])
        progress_by_student.setdefault(student_id, []).append(entry)

    for entries in progress_by_student.values():
        entries.sort(key=lambda entry: (entry["date"], entry["log_id"]))

    return Dataset(
        now=now,
        timezone=meta["timezone"],
        students=students,
        parents=parents,
        coaches=coaches,
        roadmaps=roadmaps,
        sessions=sessions,
        progress_by_student=progress_by_student,
        faqs=load_index(data_dir / "faqs.json", "faq_id"),
    )
