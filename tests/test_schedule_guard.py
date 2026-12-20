import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from schedule_guard import decide, read_scan_time


def stamp(value):
    return dt.datetime.fromisoformat(value)


class SchedulerTest(unittest.TestCase):
    def test_primary_without_report(self):
        self.assertEqual(decide("schedule", stamp("2026-12-20T08:07:00+00:00"), None)["run"], "yes")

    def test_delayed_first_attempt(self):
        self.assertEqual(decide("schedule", stamp("2026-12-20T14:37:00+00:00"),
                                stamp("2026-12-19T22:19:00+00:00"))["run"], "yes")

    def test_backup_suppressed_after_today_full_scan(self):
        r = decide("schedule", stamp("2026-12-20T11:37:00+00:00"),
                   stamp("2026-12-20T08:31:00+00:00"))
        self.assertEqual((r["run"], r["fresh"]), ("no", "yes"))

    def test_manual_always_runs(self):
        self.assertEqual(decide("workflow_dispatch", stamp("2026-12-20T11:37:00+00:00"),
                                stamp("2026-12-20T08:31:00+00:00"))["run"], "yes")

    def test_prague_day_boundary(self):
        r = decide("schedule", stamp("2026-12-20T08:07:00+00:00"),
                   stamp("2026-12-19T23:10:00+00:00"))
        self.assertEqual((r["run"], r["local_date"]), ("no", "2026-12-20"))

    def test_summer_time(self):
        r = decide("schedule", stamp("2026-07-20T07:07:00+00:00"),
                   stamp("2026-07-19T22:10:00+00:00"))
        self.assertEqual((r["run"], r["local_date"]), ("no", "2026-07-20"))

    def test_future_timestamp_not_fresh(self):
        self.assertEqual(decide("schedule", stamp("2026-12-20T08:07:00+00:00"),
                                stamp("2026-12-20T08:31:00+00:00"))["run"], "yes")

    def test_watchdog_deadline(self):
        for now, expected in (("2026-12-20T12:14:00+00:00", "no"),
                              ("2026-12-20T12:15:00+00:00", "yes"),
                              ("2026-07-20T11:15:00+00:00", "yes")):
            self.assertEqual(decide("schedule", stamp(now), None)["due"], expected)

    def test_report_read(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "report.json"
            p.write_text(json.dumps({"generated_at":"2026-12-20T08:31:00Z","sample_only":False}))
            self.assertEqual(read_scan_time(p), stamp("2026-12-20T08:31:00+00:00"))

    def test_invalid_partial_or_missing_reports(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "report.json"
            self.assertIsNone(read_scan_time(p))
            for data in ("not json", "[]", '{"generated_at":"2026-12-20T08:31:00Z","sample_only":true}',
                         '{"generated_at":"2026-12-20T08:31:00"}',
                         '{"generated_at":"2026-12-20T08:31:00","sample_only":false}'):
                p.write_text(data)
                self.assertIsNone(read_scan_time(p))


if __name__ == "__main__":
    unittest.main()
