"""Calendar and coverage rules for synthetic 6.21.2 HVAC runtime reports."""

from datetime import date, timedelta

import pytest

from custom_components.resideo_native.protocol.errors import InvalidResponse
from custom_components.resideo_native.protocol.runtime_report import (
    RuntimePeriod,
    aggregate_runtime,
    prepare_runtime_page,
)


def page(*rows):
    return {"data": {"deviceReports": [{"coordinates": list(rows)}]}}


def reading(day, heat=None, cool=None):
    return {
        "reportDate": str(day),
        "timeHeatingInHours": heat,
        "timeCoolingInHours": cool,
    }


def test_hours_only_explicit_zero_and_independent_modes():
    today = date(2026, 6, 1)  # Monday
    payload = page(
        {
            **reading("2026-06-01T00:00:00", "0", "1.25"),
            "timeHeatingInMinutes": 90,
            "timeCoolingInMinutes": 4,
        },
        {
            "reportDate": "2026-05-31",
            "timeHeatingInMinutes": 30,
            "timeCoolingInHours": 2,
        },
    )
    result = aggregate_runtime(payload, None, today)
    heat, cool = result.periods["heating"], result.periods["cooling"]
    assert result.latest_date == today
    for period in ("today", "week", "month"):
        assert heat[period] == RuntimePeriod(0, True, 1, 1, today, "day")
    assert heat["yesterday"].hours is None
    assert cool["today"].hours == 1.25
    assert cool["yesterday"].hours == 2
    assert cool["week"].hours == 1.25


def test_week_crosses_year_boundary_and_overlapping_pages_count_each_day_once():
    today = date(2026, 1, 1)  # Thursday
    payload = page(
        reading("2025-12-28", 12),  # previous Sunday
        reading("2025-12-29", 1),
        reading("2025-12-30", 2),
        reading("2025-12-31", 3, 1),
    )
    payload["data"]["deviceReports"].append(
        {
            "coordinates": [
                reading("2025-12-31T00:00:00", 4),  # correction, no new cooling data
                reading("2026-01-01T00:00:00+14:00", 5),
                reading("2026-01-02", 7),  # future placeholder
            ]
        }
    )
    result = aggregate_runtime(payload, page(reading("2025-12-01", 110)), today)
    heat = result.periods["heating"]
    assert result.latest_date == today
    assert heat["yesterday"].hours == 4
    assert heat["week"] == RuntimePeriod(12, True, 4, 4, today, "day")
    assert heat["month"].hours == 5
    assert heat["year"] == RuntimePeriod(5, True, 1, 1, today, "day")
    assert result.periods["cooling"]["week"] == RuntimePeriod(
        1, False, 1, 4, date(2025, 12, 31), "day"
    )


def test_year_prefers_each_reported_month_even_current_zero_and_fills_gaps_once():
    today = date(2024, 3, 2)
    month = page(
        *(reading(date(2024, 2, d), 1) for d in range(1, 30)),
        reading("2024-03-01", 2, 0.25),
        reading("2024-03-02", 3, 0.5),
    )
    year = page(
        reading("2024-01-01", 100, 7),
        reading("2024-01-01", 100, 7),
        reading("2024-02-01", None, 11),
        reading("2024-03-01", 0),
        reading("2024-04-01", 1, 2),
    )
    result = aggregate_runtime(month, year, today)
    assert result.periods["heating"]["month"].hours == 5
    assert result.periods["heating"]["year"] == RuntimePeriod(
        129, True, 3, 3, date(2024, 3, 1), "combined"
    )
    assert result.periods["cooling"]["year"] == RuntimePeriod(
        18.75, True, 3, 3, date(2024, 3, 1), "combined"
    )


def test_partial_daily_fallback_cannot_claim_complete_year_or_fill_missing_days():
    today = date(2024, 2, 29)
    result = aggregate_runtime(
        page(reading("2024-02-26", 1.25), reading("2024-02-28", 0)),
        page(reading("2024-01-01", 60)),
        today,
    )
    heat = result.periods["heating"]
    latest = date(2024, 2, 28)
    assert result.latest_date == latest
    assert heat["today"].hours is None
    assert heat["yesterday"].hours == 0
    assert heat["week"] == RuntimePeriod(1.25, False, 2, 4, latest, "day")
    assert heat["month"] == RuntimePeriod(1.25, False, 2, 29, latest, "day")
    assert heat["year"] == RuntimePeriod(
        61.25, False, 2, 2, date(2024, 2, 1), "combined"
    )
    assert all(value.hours is None for value in result.periods["cooling"].values())


def test_year_only_groups_distinct_coordinates_without_inventing_a_daily_report():
    result = aggregate_runtime(
        None,
        page(
            reading("2026-01-01", 12),
            reading("2026-01-15", 3.5),
            reading("2026-02-01", 22),
        ),
        date(2026, 3, 12),
    )
    assert result.latest_date is None
    heat = result.periods["heating"]
    assert heat["year"] == RuntimePeriod(37.5, False, 2, 3, date(2026, 2, 1), "month")
    assert all(
        heat[key].hours is None for key in ("today", "yesterday", "week", "month")
    )


def test_dst_and_midnight_use_the_report_calendar_label_and_expire_stale_periods():
    today = date(2026, 10, 25)
    payload = page(reading("2026-10-25T23:30:00.000-03:00", 25))
    result = aggregate_runtime(payload, None, today)
    assert result.periods["heating"]["today"].hours == 25
    tomorrow = aggregate_runtime(payload, None, today + timedelta(days=1))
    heat = tomorrow.periods["heating"]
    assert heat["today"].hours is None
    assert heat["yesterday"].hours == 25
    assert heat["week"].hours is None  # Monday starts a new week.
    stale = aggregate_runtime(payload, None, date(2027, 1, 20))
    assert stale.latest_date == today
    assert all(value.hours is None for value in stale.periods["heating"].values())


def test_invalid_values_do_not_create_zeros_or_a_false_latest_date():
    today = date(2026, 2, 28)
    payload = page(
        None,
        {},
        reading("2026-02-30", 1),
        reading("not a date", 1),
        reading(today, True, -2),
        reading(today, "NaN", "Infinity"),
        reading(today, [], {}),
        reading(today, 10**400, 26),
        reading("2026-02-01", None, "0"),
    )
    result = aggregate_runtime(payload, None, today)
    assert result.latest_date == date(2026, 2, 1)
    assert result.periods["heating"]["month"].hours is None
    assert result.periods["cooling"]["month"].hours == 0
    assert not result.periods["cooling"]["month"].complete


def test_cached_pages_drop_private_fields_and_future_placeholders_before_midnight():
    today = date(2026, 12, 31)
    tomorrow = today + timedelta(days=1)
    payload = page(
        {**reading(today, 2), "deviceId": "private-device"},
        reading(tomorrow, 0, 0),
    )
    payload["pageInfo"] = {"endCursor": "private-cursor"}
    daily = prepare_runtime_page(payload, today, monthly=False)
    annual = prepare_runtime_page(
        page(reading("2026-12-01", 100), reading(tomorrow, 0)),
        today,
        monthly=True,
    )
    assert daily.values == {"heating": {today: 2}, "cooling": {}}
    assert annual.values == {"heating": {date(2026, 12, 1): 100}, "cooling": {}}
    assert not daily.empty
    assert not prepare_runtime_page(page(reading(today, 0)), today, monthly=False).empty
    assert prepare_runtime_page(page(reading(tomorrow, 0)), today, monthly=False).empty
    assert "private" not in repr(daily)
    result = aggregate_runtime(daily, annual, tomorrow)
    assert result.latest_date == today
    assert result.periods["heating"]["yesterday"].hours == 2
    assert result.periods["heating"]["today"].hours is None
    assert result.periods["heating"]["year"].hours is None
    # A local timezone correction may also move the displayed date backward.
    earlier = aggregate_runtime(daily, annual, today - timedelta(days=1))
    assert earlier.latest_date is None
    assert earlier.periods["heating"]["month"].hours is None


@pytest.mark.parametrize("payload", [None, page(), {"data": {"deviceReports": []}}])
def test_absent_or_empty_reports_are_unknown(payload):
    result = aggregate_runtime(payload, payload, date(2026, 7, 8))
    assert result.latest_date is None
    for periods in result.periods.values():
        for value in periods.values():
            assert value.hours is None and value.through is None
            assert value.reported == 0 and not value.complete


@pytest.mark.parametrize(
    "payload",
    [
        [],
        {},
        {"data": None},
        {"data": {"deviceReports": {}}},
        {"data": {"deviceReports": [{"coordinates": None}]}},
    ],
)
def test_malformed_response_raises_a_body_free_protocol_error(payload):
    with pytest.raises(InvalidResponse, match="Expected"):
        aggregate_runtime(payload, None, date(2026, 7, 8))


@pytest.mark.parametrize(
    ("today", "days"),
    [(date(2024, 3, 1), 29), (date(2025, 3, 1), 28), (date(2026, 1, 1), 31)],
)
def test_previous_closed_month_and_week_follow_calendar(today, days):
    records = [reading(today - timedelta(days=i), 1, 0) for i in range(days + 7)]
    result = aggregate_runtime(page(*records), None, today)
    month = result.periods["heating"]["previous_month"]
    assert month.hours == days and month.complete
    assert month.through == today - timedelta(days=1)
    assert result.periods["cooling"]["previous_month"].hours == 0
    assert result.periods["heating"]["previous_week"].hours == 7
    assert result.periods["heating"]["month"].hours == 1


def test_split_month_provenance_survives_complete_daily_fallback():
    today = date(2026, 2, 1)
    january = [reading(date(2026, 1, d), 1) for d in range(1, 32)]
    february = reading(today, 0)

    def year(*native):
        return aggregate_runtime(
            page(*january), page(*native, february), today
        ).periods["heating"]["year"]

    first = reading("2026-01-01", 20)
    second = reading("2026-01-15", 11)
    original = year(first, second)
    assert original.complete and original.hours == 31
    remembered, lost = original.reconcile_annual_points(frozenset())
    assert not lost
    fallback = year()
    assert fallback.complete and fallback.hours == 31
    assert fallback.reconcile_annual_points(remembered) == (remembered, frozenset())
    assert year(first).reconcile_annual_points(remembered)[1] == {date(2026, 1, 15)}
    assert year(second).reconcile_annual_points(remembered)[1] == {date(2026, 1, 1)}
    revised = year(first, reading("2026-01-15", 0))
    assert revised.hours == 20
    assert revised.reconcile_annual_points(remembered) == (remembered, frozenset())
