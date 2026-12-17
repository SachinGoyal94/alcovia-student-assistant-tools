import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from app.store import DATA_DIR, load_dataset, load_index, parse_timestamp


class DatasetTests(unittest.TestCase):
    def test_uses_dataset_clock(self):
        dataset = load_dataset()
        self.assertEqual(dataset.now, datetime.fromisoformat("2026-12-21T10:00:00+05:30"))
        self.assertEqual(dataset.timezone, "Asia/Kolkata")

    def test_normalizes_source_identifiers_and_dates(self):
        dataset = load_dataset()
        self.assertEqual(dataset.students["ST011"]["name"], "aarav khanna")

        entries = dataset.progress_by_student["ST003"]
        self.assertEqual(len(entries), 4)
        self.assertEqual(entries[0]["log_id"], "L010")
        self.assertEqual(entries[0]["student_id"], "ST003")

        entry = next(item for item in dataset.progress_by_student["ST002"] if item["log_id"] == "L006")
        self.assertEqual(entry["date"], "2026-12-17")
        for entries in dataset.progress_by_student.values():
            self.assertEqual([item["date"] for item in entries], sorted(item["date"] for item in entries))

    def test_deduplicates_sessions_and_preserves_missing_data(self):
        dataset = load_dataset()
        self.assertEqual(len(dataset.sessions), 68)
        self.assertIsNone(dataset.sessions["S001"]["summary_for_family"])
        self.assertIsNone(dataset.sessions["S011"]["summary_for_family"])
        self.assertNotIn("ST015", dataset.roadmaps)
        self.assertNotIn("ST015", dataset.progress_by_student)

    def test_stale_session_status_is_normalized_in_working_copy(self):
        dataset = load_dataset()
        self.assertEqual(dataset.sessions["S006"]["status"], "completed")
        source = json.loads((DATA_DIR / "sessions.json").read_text(encoding="utf-8"))
        original = next(record for record in source if record["session_id"] == "S006")
        self.assertEqual(original["status"], "scheduled")

    def test_compares_mixed_timezone_timestamps_by_instant(self):
        dataset = load_dataset()
        start = parse_timestamp(dataset.sessions["S007"]["start"])
        self.assertEqual(start, datetime.fromisoformat("2026-12-21T11:30:00+05:30"))
        self.assertGreater(start, dataset.now)
        with self.assertRaises(ValueError):
            parse_timestamp("2026-12-21T11:30:00")

    def test_fresh_load_restores_original_state(self):
        source = DATA_DIR / "sessions.json"
        before = source.read_bytes()
        dataset = load_dataset()
        dataset.sessions["S001"]["start"] = "2026-12-27T17:00:00+05:30"

        self.assertEqual(load_dataset().sessions["S001"]["start"], "2026-12-22T18:00:00+05:30")
        self.assertEqual(source.read_bytes(), before)

    def test_conflicting_duplicate_records_are_detected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "records.json"
            path.write_text('[{"id":"A","value":1},{"id":"A","value":2}]', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Conflicting records"):
                load_index(path, "id")
