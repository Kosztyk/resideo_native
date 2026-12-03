"""Calendar summaries for the Resideo 6.21.2 HVAC runtime reports.

The app's kf/b reads coordinates from data.deviceReports. Its y9/f month
view matches calendar days and its year view groups dated values by month.
Report dates label local buckets. Converting a timestamp to UTC could move
an entire day's runtime across a day, week, month or year boundary.
"""

from __future__ import annotations

from calendar import monthrange
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from math import fsum

from .device import number
from .errors import InvalidResponse

_MODES = ("heating", "cooling")


@dataclass(frozen=True)
class RuntimePage:
    """Only observed calendar labels and hours survive in the local cache."""

    values: dict[str, dict[date, float]]

    @property
    def empty(self) -> bool:
        return not any(self.values.values())


@dataclass(frozen=True)
class RuntimePeriod:
    """Hours from observed buckets, with coverage up to the local calendar day.

    Counts and through refer to days, except for the year where they refer
    to months (labelled by the first day). Complete means every expected
    bucket was reported. The current bucket may still accrue more runtime.
    """

    hours: float | None
    complete: bool
    reported: int
    expected: int
    through: date | None
    source: str
    # Distinguish disappearing records from genuine downward corrections.
    covered_days: frozenset[date] = field(default_factory=frozenset, compare=False)
    # A monthly aggregate and two independent coordinates within a month
    # both cover that month. Retain the native dates to spot missing parts.
    annual_points: frozenset[date] = field(default_factory=frozenset, compare=False)

    def reconcile_annual_points(
        self, prior: frozenset[date]
    ) -> tuple[frozenset[date], frozenset[date]]:
        """Return retained and missing dates. Keep provenance during daily fallback."""
        retained = prior
        missing: set[date] = set()
        for month in {d.month for d in self.annual_points}:
            old = {d for d in prior if d.month == month}
            current = {d for d in self.annual_points if d.month == month}
            if len(old) > 1:
                missing.update(old - current)
            retained = (retained - old) | current
        return retained, frozenset(missing)


@dataclass(frozen=True)
class RuntimeReport:
    """Latest daily observation and per-mode calendar totals."""

    latest_date: date | None
    periods: dict[str, dict[str, RuntimePeriod]]


def _report_date(value: object) -> date | None:
    if not isinstance(value, str):
        return None
    try:
        # Accept the APK's local timestamp, ISO offsets and a plain date.
        return datetime.fromisoformat(value).date()
    except ValueError:
        return None


def _hours(row: dict, mode: str) -> float | None:
    # kf/b passes only the hours fields to the chart model. The separate
    # minutes fields have no verified meaning as standalone totals.
    try:
        hours = number(row.get(f"time{mode.title()}InHours"))
    except OverflowError:
        return None
    return hours if hours is not None and hours >= 0 else None


def prepare_runtime_page(payload: dict, today: date, *, monthly: bool) -> RuntimePage:
    """Validate once at fetch time, dropping identifiers and future placeholders.

    The year endpoint contains monthly data. Keeping only observations already
    dated at fetch prevents tomorrow's placeholder becoming a reading at midnight.
    """
    values: dict[str, dict[date, float]] = {mode: {} for mode in _MODES}
    data = payload.get("data") if isinstance(payload, dict) else None
    reports = data.get("deviceReports") if isinstance(data, dict) else None
    if not isinstance(reports, list):
        raise InvalidResponse("Expected a list of Resideo runtime reports")
    for report in reports:
        rows = report.get("coordinates") if isinstance(report, dict) else None
        if not isinstance(rows, list):
            raise InvalidResponse("Expected dated Resideo runtime coordinates")
        for row in rows:
            if not isinstance(row, dict):
                continue
            day = _report_date(row.get("reportDate"))
            if day is None or day > today:
                continue
            # The repeated hour on a DST transition can make a day 25 hours.
            limit = 25 * monthrange(day.year, day.month)[1] if monthly else 25
            for mode in _MODES:
                hours = _hours(row, mode)
                if hours is not None and hours <= limit:
                    # Pages can overlap. Keep the last reported value for each
                    # mode and date, preserving the other mode if it is absent.
                    values[mode][day] = hours
    return RuntimePage(values)


def _observations(
    page: RuntimePage | dict | None, today: date, *, monthly: bool
) -> dict[str, dict[date, float]]:
    if page is None:
        return {mode: {} for mode in _MODES}
    if not isinstance(page, RuntimePage):
        page = prepare_runtime_page(page, today, monthly=monthly)
    return page.values


def _days(values: dict[date, float], start: date, end: date) -> RuntimePeriod:
    selected = {day: value for day, value in values.items() if start <= day <= end}
    expected = (end - start).days + 1
    return RuntimePeriod(
        hours=fsum(selected.values()) if selected else None,
        complete=len(selected) == expected,
        reported=len(selected),
        expected=expected,
        through=max(selected, default=None),
        source="day",
        covered_days=frozenset(selected),
    )


def _year(
    daily: dict[date, float], annual: dict[date, float], today: date
) -> RuntimePeriod:
    """Prefer the year feed for each month, including an explicit zero.

    Only fill a missing month from daily observations. A partial daily
    fallback contributes its known hours and makes year coverage partial.
    """
    totals: dict[date, float] = {}
    covered: set[date] = set()
    used_months = False
    used_days = False
    complete = True
    for month in range(1, today.month + 1):
        start = date(today.year, month, 1)
        end = min(today, start.replace(day=monthrange(today.year, month)[1]))
        reported = [value for day, value in annual.items() if start <= day <= end]
        if reported:
            totals[start] = fsum(reported)
            # Monthly values are authoritative for the elapsed part of that
            # month. A subsequent daily fallback must cover those same dates.
            covered.update(start + timedelta(days=i) for i in range(end.day))
            used_months = True
            continue
        fallback = _days(daily, start, end)
        if fallback.hours is not None:
            totals[start] = fallback.hours
            covered.update(fallback.covered_days)
            used_days = True
        if not fallback.complete:
            complete = False
    source = "month"
    if used_days:
        source = "combined" if used_months else "day"
    return RuntimePeriod(
        hours=fsum(totals.values()) if totals else None,
        complete=complete,
        reported=len(totals),
        expected=today.month,
        through=max(totals, default=None),
        source=source,
        covered_days=frozenset(covered),
        annual_points=frozenset(
            d for d in annual if d.year == today.year and d <= today
        ),
    )


def aggregate_runtime(
    month: RuntimePage | dict | None, year: RuntimePage | dict | None, today: date
) -> RuntimeReport:
    """Summarize the two optional interval responses for a local calendar date."""
    daily = _observations(month, today, monthly=False)
    annual = _observations(year, today, monthly=True)
    yesterday = today - timedelta(days=1)
    monday = today - timedelta(days=today.weekday())
    last_month = today.replace(day=1) - timedelta(days=1)
    periods = {}
    for mode, values in daily.items():
        periods[mode] = {
            "today": _days(values, today, today),
            "yesterday": _days(values, yesterday, yesterday),
            "week": _days(values, monday, today),
            "previous_week": _days(
                values, monday - timedelta(days=7), monday - timedelta(days=1)
            ),
            "month": _days(values, today.replace(day=1), today),
            "previous_month": _days(values, last_month.replace(day=1), last_month),
            "year": _year(values, annual[mode], today),
        }
    latest = max(
        (day for values in daily.values() for day in values if day <= today),
        default=None,
    )
    return RuntimeReport(latest_date=latest, periods=periods)
