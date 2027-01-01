"""Compare the selected calendar month with the app, using synthetic daily rows."""

import json
from datetime import date
from pathlib import Path

from custom_components.resideo_native.protocol.runtime_report import aggregate_runtime


def test_previous_month_matches_selected_app_period_and_revises_late_data():
    # Issue 15 shows November at 385 h. These are synthetic observations,
    # deliberately different from the current month and annual totals.
    rows = [
        {
            "reportDate": f"2026-11-{day:02}",
            "timeHeatingInHours": 12.75,
            "timeCoolingInHours": 0,
        }
        for day in range(1, 31)
    ]
    rows[-1]["timeHeatingInHours"] += 2.5
    rows.append({"reportDate": "2026-12-01", "timeHeatingInHours": 4.25})
    page = {"data": {"deviceReports": [{"coordinates": rows}]}}

    def periods():
        return aggregate_runtime(page, None, date(2026, 12, 3)).periods

    readings = periods()
    previous = readings["heating"]["previous_month"]
    assert previous.hours == 385
    assert previous.complete and previous.expected == previous.reported == 30
    assert previous.through == date(2026, 11, 30)
    assert readings["cooling"]["previous_month"].hours == 0
    assert readings["heating"]["month"].hours == 4.25
    rows[0]["timeHeatingInHours"] += 0.25
    assert periods()["heating"]["previous_month"].hours == 385.25
    rows.pop(0)
    assert not periods()["heating"]["previous_month"].complete


def test_runtime_labels_cover_all_supported_periods_in_each_language():
    root = Path(__file__).resolve().parents[1] / "custom_components" / "resideo_native"
    expected = {
        f"runtime_{mode}_{period}"
        for mode in ("heating", "cooling")
        for period in ("today", "yesterday", "week", "month", "previous_month", "year")
    } | {"runtime_latest_report"}
    for path in [root / "strings.json", *(root / "translations").glob("*.json")]:
        sensors = json.loads(path.read_text(encoding="utf-8"))["entity"]["sensor"]
        names = [sensors[key]["name"] for key in expected]
        assert all(names) and len(set(names)) == len(expected)
        for mode in ("heating", "cooling"):
            attrs = sensors[f"runtime_{mode}_today"]["state_attributes"]
            assert attrs["waiting_for_daily_report"]["name"].strip()
