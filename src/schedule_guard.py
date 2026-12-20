"""Daily full-scan freshness, in Prague time, based on the published report.

The caller checks the latest branch after acquiring workflow concurrency. A
successful workflow that skipped scanning cannot satisfy today's freshness.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
from pathlib import Path
from zoneinfo import ZoneInfo

PRAGUE = ZoneInfo("Europe/Prague")


def read_scan_time(report_path: Path) -> dt.datetime | None:
    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
        if not isinstance(report, dict) or report.get("sample_only") is not False:
            return None
        value = report.get("generated_at")
        if not isinstance(value, str):
            return None
        timestamp = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            return None
        return timestamp.astimezone(dt.timezone.utc)
    except (OSError, ValueError, TypeError, OverflowError):
        return None


def decide(event: str, now: dt.datetime, timestamp: dt.datetime | None) -> dict[str, str]:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone aware")
    local = now.astimezone(PRAGUE)
    # Future timestamps cannot suppress a scan. Dates are compared in Prague,
    # including the UTC/date boundary and daylight saving transitions.
    valid = timestamp is not None and timestamp <= now
    fresh = bool(valid and timestamp.astimezone(PRAGUE).date() == local.date())
    due = (local.hour, local.minute) >= (13, 15)
    run = event == "workflow_dispatch" or not fresh
    return {
        "run": "yes" if run else "no",
        "fresh": "yes" if fresh else "no",
        "due": "yes" if due else "no",
        "last_scan": timestamp.isoformat() if valid else "not available",
        "local_date": local.date().isoformat(),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--event", default="schedule")
    parser.add_argument("--report", type=Path, default=Path("docs/report.json"))
    args = parser.parse_args()
    state = decide(args.event, dt.datetime.now(dt.timezone.utc), read_scan_time(args.report))
    print("Scan freshness: " + json.dumps(state))
    if output := os.environ.get("GITHUB_OUTPUT"):
        with Path(output).open("a", encoding="utf-8") as handle:
            for key, value in state.items():
                handle.write(f"{key}={value}\n")


if __name__ == "__main__":
    main()
