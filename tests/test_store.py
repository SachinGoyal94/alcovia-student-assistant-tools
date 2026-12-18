import json
import shutil
from datetime import datetime

import pytest

from app.store import DATA_DIR, load_dataset, load_index, parse_timestamp


def test_uses_dataset_clock():
    dataset = load_dataset()
    assert dataset.now == datetime.fromisoformat("2026-12-21T10:00:00+05:30")
    assert dataset.timezone == "Asia/Kolkata"


def test_normalizes_source_identifiers_and_dates():
    dataset = load_dataset()
    assert dataset.students["ST011"]["name"] == "aarav khanna"

    entries = dataset.progress_by_student["ST003"]
    assert len(entries) == 4
    assert entries[0]["log_id"] == "L010"
    assert entries[0]["student_id"] == "ST003"

    entry = next(item for item in dataset.progress_by_student["ST002"] if item["log_id"] == "L006")
    assert entry["date"] == "2026-12-17"
    for entries in dataset.progress_by_student.values():
        assert [item["date"] for item in entries] == sorted(item["date"] for item in entries)


def test_deduplicates_sessions_and_preserves_missing_data():
    dataset = load_dataset()
    assert len(dataset.sessions) == 68
    assert dataset.sessions["S001"]["summary_for_family"] is None
    assert dataset.sessions["S011"]["summary_for_family"] is None
    assert "ST015" not in dataset.roadmaps
    assert "ST015" not in dataset.progress_by_student


def test_stale_session_status_is_normalized_in_working_copy():
    dataset = load_dataset()
    assert dataset.sessions["S006"]["status"] == "completed"
    source = json.loads((DATA_DIR / "sessions.json").read_text(encoding="utf-8"))
    original = next(record for record in source if record["session_id"] == "S006")
    assert original["status"] == "scheduled"


@pytest.mark.parametrize("note,expected_status", [
    ("THE SESSION WAS COMPLETED SUCCESSFULLY; sheet still says scheduled.", "completed"),
    ("Session took place as planned. The sheet is stale.", "completed"),
    ("Session was held; update the status.", "completed"),
    ("The mentor session was conducted as scheduled. Update the sheet.", "completed"),
    ("Status is out of date; the mentor session took place.", "completed"),
    ("Session did not happen; family was unavailable.", "scheduled"),
    ("Session was not completed.", "scheduled"),
    ("Session happened? Awaiting confirmation.", "scheduled"),
    ("Possibly the session was completed.", "scheduled"),
    ("Session happened; session was not completed.", "scheduled"),
    ("Session happened, but it was cancelled.", "scheduled"),
    ("Session took place. However, it wasn't completed.", "scheduled"),
    ("Session happened, but it has not been completed.", "scheduled"),
    ("Session took place; however it hasn't been completed.", "scheduled"),
    ("Session happened; it hasn’t been held.", "scheduled"),
    ("The mentor session was held; it has been canceled.", "scheduled"),
    ("Update the status to completed.", "scheduled"),
])
def test_stale_session_requires_explicit_completion_evidence(tmp_path, note, expected_status):
    data_dir = tmp_path / "data"
    shutil.copytree(DATA_DIR, data_dir)
    sessions_path = data_dir / "sessions.json"
    rows = json.loads(sessions_path.read_text(encoding="utf-8"))
    session = next(row for row in rows if row["session_id"] == "S006")
    session["internal_note"] = note
    sessions_path.write_text(json.dumps(rows), encoding="utf-8")
    assert load_dataset(data_dir).sessions["S006"]["status"] == expected_status


@pytest.mark.parametrize("start,summary", [
    ("2026-12-15T17:00:00+05:30", None),
    ("2026-12-22T17:00:00+05:30", "Family summary"),
])
def test_completion_evidence_requires_a_past_session_and_family_summary(tmp_path, start, summary):
    data_dir = tmp_path / "data"
    shutil.copytree(DATA_DIR, data_dir)
    sessions_path = data_dir / "sessions.json"
    rows = json.loads(sessions_path.read_text(encoding="utf-8"))
    session = next(row for row in rows if row["session_id"] == "S006")
    session["start"] = start
    session["summary_for_family"] = summary
    sessions_path.write_text(json.dumps(rows), encoding="utf-8")
    assert load_dataset(data_dir).sessions["S006"]["status"] == "scheduled"


def test_compares_mixed_timezone_timestamps_by_instant():
    dataset = load_dataset()
    start = parse_timestamp(dataset.sessions["S007"]["start"])
    assert start == datetime.fromisoformat("2026-12-21T11:30:00+05:30")
    assert start > dataset.now
    with pytest.raises(ValueError):
        parse_timestamp("2026-12-21T11:30:00")


def test_fresh_load_restores_original_state():
    source = DATA_DIR / "sessions.json"
    before = source.read_bytes()
    dataset = load_dataset()
    dataset.sessions["S001"]["start"] = "2026-12-27T17:00:00+05:30"

    assert load_dataset().sessions["S001"]["start"] == "2026-12-22T18:00:00+05:30"
    assert source.read_bytes() == before


def test_conflicting_duplicate_records_are_detected(tmp_path):
    path = tmp_path / "records.json"
    path.write_text('[{"id":"A","value":1},{"id":"A","value":2}]', encoding="utf-8")
    with pytest.raises(ValueError, match="Conflicting records"):
        load_index(path, "id")
