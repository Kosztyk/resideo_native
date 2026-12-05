"""Exercise late-report correction through the real HA Recorder queue."""

import asyncio
from datetime import UTC, date, datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
import test_runtime_homeassistant as runtime_fixtures
from homeassistant.components.recorder import statistics
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)
from test_runtime_homeassistant import (
    advance,
    discover,
    enable,
    entity_id,
    page,
    reading,
    settle,
)

from custom_components.resideo_native.const import DOMAIN
from custom_components.resideo_native.protocol.runtime_report import RuntimePage
from custom_components.resideo_native.runtime_history import RuntimeHistory

client = runtime_fixtures.client
entry = runtime_fixtures.entry
clock = runtime_fixtures.clock
fetch = runtime_fixtures.fetch


@pytest.fixture
def history(hass):
    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)
    for mode in ("heating", "cooling"):
        er.async_get(hass).async_get_or_create(
            "sensor",
            DOMAIN,
            f"private-device_runtime_{mode}_today",
            config_entry=entry,
            suggested_object_id=f"office_{mode}",
        )
    return RuntimeHistory(hass, entry.entry_id, "private-device")


async def recorded(hass, recorder, series, period="hour"):
    await async_wait_recording_done(hass)
    return await recorder.async_add_executor_job(
        statistics.statistics_during_period,
        hass,
        datetime(2025, 1, 1, tzinfo=UTC),
        datetime(2027, 1, 1, tzinfo=UTC),
        set(series),
        period,
        None,
        {"mean", "min", "max"},
    )


async def seed_beta2(hass, series, points):
    """Store the exact timestamp/value shape used by beta 2."""
    statistics.async_add_external_statistics(
        hass,
        {
            "statistic_id": series,
            "source": DOMAIN,
            "name": "Office daily heating runtime",
            "unit_of_measurement": "h",
            "unit_class": "duration",
            "mean_type": statistics.StatisticMeanType.ARITHMETIC,
            "has_sum": False,
        },
        [
            {"start": stamp, "mean": value, "min": value, "max": value}
            for stamp, value in points.items()
        ],
    )
    await async_wait_recording_done(hass)


async def hourly_points(hass, recorder, series):
    rows = (await recorded(hass, recorder, [series]))[series]
    return {datetime.fromtimestamp(row["start"], UTC): row["mean"] for row in rows}


async def test_beta2_points_survive_tokyo_to_los_angeles_and_back(
    recorder_mock, hass, history
):
    series = history.statistic_id("heating")
    first = datetime(2026, 3, 28, 3, tzinfo=UTC)  # Tokyo noon
    second = first + timedelta(days=1)
    original = {first: 1, second: 2}
    await seed_beta2(hass, series, original)
    today = date(2026, 3, 31)
    page = RuntimePage({"heating": {first.date(): 1, second.date(): 2}})
    west = ZoneInfo("America/Los_Angeles")
    with patch.object(statistics, "async_add_external_statistics") as enqueue:
        await history.async_sync(page, today, west, {"heating"}, "Office")
        enqueue.assert_not_called()
    assert await hourly_points(hass, recorder_mock, series) == original

    # Correct the original Tokyo point and add a late report in Los Angeles.
    late = datetime(2026, 3, 30, 19, tzinfo=UTC)
    revised = RuntimePage({"heating": {second.date(): 0, late.date(): 3}})
    await history.async_sync(revised, today, west, {"heating"}, "Office")
    expected = {first: 1, second: 0, late: 3}
    assert await hourly_points(hass, recorder_mock, series) == expected

    restarted = RuntimeHistory(hass, history.entry_id, history.device_id)
    assert restarted.statistic_id("heating") == series
    await restarted.async_sync(
        revised, today, ZoneInfo("Asia/Tokyo"), {"heating"}, "Office"
    )
    assert await hourly_points(hass, recorder_mock, series) == expected


async def test_date_line_changes_preserve_report_dates_after_restart(
    recorder_mock, hass, history
):
    east, west = ZoneInfo("Pacific/Kiritimati"), ZoneInfo("Etc/GMT+12")
    series = history.statistic_id("heating")
    today = date(2026, 4, 1)
    first, last = today - timedelta(days=62), today - timedelta(days=1)
    await history.async_sync(
        RuntimePage({"heating": {first: 1}}), today, east, {"heating"}, "Office"
    )
    await history.async_sync(
        RuntimePage({"heating": {last: 2}}), today, west, {"heating"}, "Office"
    )
    before = await hourly_points(hass, recorder_mock, series)
    assert len(before) == 2
    oldest, newest = sorted(before)
    assert oldest.date() == oldest.astimezone(east).date() == first
    assert newest.date() == newest.astimezone(west).date() == last

    restarted = RuntimeHistory(hass, history.entry_id, history.device_id)
    corrected = RuntimePage({"heating": {first: 4, last: 0}})
    for zone in (west, east):
        await restarted.async_sync(corrected, today, zone, {"heating"}, "Office")
        assert await hourly_points(hass, recorder_mock, series) == {
            oldest: 4,
            newest: 0,
        }


async def test_ambiguous_beta2_stamps_and_existing_duplicates_stay_untouched(
    recorder_mock, hass, history, caplog
):
    series = history.statistic_id("heating")
    today = date(2026, 4, 1)
    first = today - timedelta(days=62)
    original = {
        # Both edges sit outside a naive UTC query for the 62 completed dates.
        datetime(2026, 1, 28, 22, tzinfo=UTC): 1,
        datetime(2026, 4, 1, 0, tzinfo=UTC): 2,
        # Either March 5 or March 6 may own this timestamp.
        datetime(2026, 3, 5, 23, tzinfo=UTC): 3,
        # An already duplicated date cannot be repaired safely from its value.
        datetime(2026, 3, 10, 3, tzinfo=UTC): 4,
        datetime(2026, 3, 10, 19, tzinfo=UTC): 4,
    }
    await seed_beta2(hass, series, original)
    updates = {
        first: 5,
        today - timedelta(days=1): 6,
        date(2026, 3, 5): 7,
        date(2026, 3, 6): 8,
        date(2026, 3, 10): 9,
        date(2026, 3, 12): 0,
    }
    for _ in range(2):
        await history.async_sync(
            RuntimePage({"heating": updates}), today, UTC, {"heating"}, "Office"
        )
        assert await hourly_points(hass, recorder_mock, series) == {
            **original,
            datetime(2026, 3, 12, 12, tzinfo=UTC): 0,
        }
    assert caplog.text.count("ambiguous report dates") == 1


async def test_real_recorder_late_days_corrections_and_restart(
    recorder_mock, hass, history
):
    zone = ZoneInfo("Europe/Bucharest")
    today = date(2026, 3, 31)
    saturday, sunday, monday = (today - timedelta(days=n) for n in (3, 2, 1))
    heat = history.statistic_id("heating")
    cool = history.statistic_id("cooling")
    assert heat.startswith("resideo_native:daily_heating_") and "private" not in heat
    assert heat != cool
    page = RuntimePage(
        {
            "heating": {
                saturday: 0,
                monday: 3,
                today: 8,
                today - timedelta(days=63): 8,
            },
            "cooling": {monday: 0.5},
        }
    )
    await history.async_sync(page, today, zone, {"heating"}, "Office")
    saved = await recorded(hass, recorder_mock, [heat, cool])
    assert not saved.get(cool)
    assert [row["mean"] for row in saved[heat]] == [0, 3]

    # The Sunday report arrives late, Monday is corrected and Saturday rolls
    # off this page. Recorder retains the explicitly reported Saturday zero.
    revised = RuntimePage(
        {"heating": {sunday: 1.25, monday: 2}, "cooling": {monday: 0.5}}
    )
    await history.async_sync(revised, today, zone, {"heating", "cooling"}, "Office")
    saved = await recorded(hass, recorder_mock, [heat, cool])
    assert [row["mean"] for row in saved[cool]] == [0.5]
    assert [row["mean"] for row in saved[heat]] == [0, 1.25, 2]
    assert all(row["min"] == row["max"] == row["mean"] for row in saved[heat])
    starts = [datetime.fromtimestamp(row["start"], UTC) for row in saved[heat]]
    assert [start.astimezone(zone).date() for start in starts] == [
        saturday,
        sunday,
        monday,
    ]
    assert starts[1] - starts[0] == timedelta(hours=23)

    restarted = RuntimeHistory(hass, history.entry_id, history.device_id)
    with patch.object(statistics, "async_add_external_statistics") as enqueue:
        await restarted.async_sync(
            revised, today, zone, {"heating", "cooling"}, "Office"
        )
        enqueue.assert_not_called()


async def test_recorder_absent(hass, history):
    assert history.statistic_id("heating") is None
    with patch.object(statistics, "async_add_external_statistics") as enqueue:
        await history.async_sync(
            RuntimePage({"heating": {date(2026, 3, 1): 1}}),
            date(2026, 3, 2),
            UTC,
            {"heating"},
            "Office",
        )
        enqueue.assert_not_called()


async def test_recorder_pause_exclusions_disabled_entities_and_account_ownership(
    recorder_mock, hass, history, monkeypatch
):
    assert history.statistic_id("heating")
    recorder_mock.set_enable(False)
    assert history.statistic_id("heating") is None
    recorder_mock.set_enable(True)
    monkeypatch.setattr(
        recorder_mock, "entity_filter", lambda entity: entity != "sensor.office_heating"
    )
    assert history.statistic_id("heating") is None
    assert history.statistic_id("cooling")
    other = RuntimeHistory(hass, "another-entry", history.device_id)
    assert other.statistic_id("cooling") is None
    er.async_get(hass).async_update_entity(
        "sensor.office_cooling", disabled_by=er.RegistryEntryDisabler.USER
    )
    assert history.statistic_id("cooling") is None
    with patch.object(statistics, "async_add_external_statistics") as enqueue:
        await history.async_sync(
            RuntimePage(
                {mode: {date(2026, 3, 1): 1} for mode in ("heating", "cooling")}
            ),
            date(2026, 3, 2),
            UTC,
            {"heating", "cooling"},
            "Office",
        )
        enqueue.assert_not_called()


async def test_fractional_offset_and_recorder_failure_retry(
    recorder_mock, hass, history, caplog
):
    zone = ZoneInfo("Asia/Kathmandu")
    day = date(2026, 10, 25)
    page = RuntimePage({"heating": {day: 2.75}})
    args = (page, day + timedelta(days=1), zone, {"heating"}, "Office")
    with patch.object(
        statistics,
        "statistics_during_period",
        side_effect=RuntimeError("private-device"),
    ):
        await history.async_sync(*args)
    assert "private-device" not in caplog.text
    await history.async_sync(*args)
    series = history.statistic_id("heating")
    rows = (await recorded(hass, recorder_mock, [series]))[series]
    assert len(rows) == 1
    stamp = datetime.fromtimestamp(rows[0]["start"], UTC)
    assert stamp.minute == 0 and stamp.astimezone(zone).date() == day
    assert rows[0]["mean"] == 2.75


async def test_runtime_monitor_publishes_chart_id_and_reconciles_late_daily_points(
    recorder_mock, enable_custom_integrations, hass, entry, client, fetch, clock
):
    fetch.return_value = page(reading("2026-03-28", 1.5), reading("2026-03-29", 7))
    await discover(hass, entry, client, auto_enable=True)
    await settle(hass, entry)
    sensor = entity_id(hass, "heating_yesterday")
    state = hass.states.get(sensor)
    series = state.attributes["history_statistic_id"]
    await _finish_history(entry)
    first = await recorded(hass, recorder_mock, [series], "day")
    assert [point["mean"] for point in first[series]] == [1.5]
    fetch.return_value = page(reading("2026-03-27", 0), reading("2026-03-28", 2))
    await advance(hass, entry, clock, 60)
    await _finish_history(entry)
    corrected = await recorded(hass, recorder_mock, [series], "day")
    assert [point["mean"] for point in corrected[series]] == [0, 2]
    assert hass.states.get(sensor).attributes["history_statistic_id"] == series


async def test_previous_month_alone_preserves_existing_entity_statistics(
    recorder_mock, hass, history
):
    registry = er.async_get(hass)
    registry.async_update_entity(
        "sensor.office_heating", disabled_by=er.RegistryEntryDisabler.USER
    )
    previous = registry.async_get_or_create(
        "sensor",
        DOMAIN,
        "private-device_runtime_heating_previous_month",
        config_entry=hass.config_entries.async_get_entry(history.entry_id),
        suggested_object_id="previous_month",
    )
    series = history.statistic_id("heating")
    assert series
    statistics.async_import_statistics(
        hass,
        {
            "statistic_id": previous.entity_id,
            "source": "recorder",
            "name": None,
            "unit_of_measurement": "h",
            "unit_class": "duration",
            "mean_type": statistics.StatisticMeanType.ARITHMETIC,
            "has_sum": False,
        },
        [{"start": datetime(2026, 3, 1, 12, tzinfo=UTC), "mean": 17}],
    )
    await history.async_sync(
        RuntimePage({"heating": {date(2026, 3, 1): 2}}),
        date(2026, 4, 1),
        UTC,
        {"heating"},
        "Office",
    )
    saved = await recorded(hass, recorder_mock, [previous.entity_id, series])
    assert [row["mean"] for row in saved[previous.entity_id]] == [17]
    assert [row["mean"] for row in saved[series]] == [2]


async def test_first_cooling_poll_imports_registered_heat_while_listeners_restore(
    recorder_mock, enable_custom_integrations, hass, entry, client, fetch, clock
):
    """An existing enabled mode can subscribe after a newly discovered mode."""
    monitor_type = runtime_fixtures.runtime_sensor.RuntimeMonitor
    subscribe = monitor_type.subscribe

    def cooling_first(monitor, key, listener):
        if key.startswith("runtime_heating_"):
            return lambda: None
        return subscribe(monitor, key, listener)

    er.async_get(hass).async_get_or_create(
        "sensor", DOMAIN, "T6-test_runtime_heating_yesterday", config_entry=entry
    )
    fetch.return_value = page(reading("2026-03-28", 2.75, 0))
    with patch.object(monitor_type, "subscribe", cooling_first):
        await discover(hass, entry, client, cooling=True, auto_enable=True)
        await settle(hass, entry)
    monitor = entry.runtime_data.runtime_reports["T6-test"]
    assert not any(key.startswith("runtime_heating_") for key in monitor.active)
    heat = monitor.history.statistic_id("heating")
    cool = monitor.history.statistic_id("cooling")
    assert heat and cool
    await _finish_history(entry)
    rows = await recorded(hass, recorder_mock, [heat, cool])
    assert [point["mean"] for point in rows[cool]] == [0]
    assert [point["mean"] for point in rows[heat]] == [2.75]


async def _finish_history(entry):
    monitor = entry.runtime_data.runtime_reports["T6-test"]
    if monitor._history_task:
        await monitor._history_task


async def test_slow_chart_does_not_delay_publication_annual_page_or_next_refresh(
    recorder_mock, enable_custom_integrations, hass, entry, client, clock, fetch
):
    await discover(hass, entry, client)
    fetch.return_value = page(reading("2026-03-28", 2))
    started, release = asyncio.Event(), asyncio.Event()
    real = type(recorder_mock).async_add_executor_job
    reads = 0

    async def delay_chart(self, fn, *args, **kwargs):
        nonlocal reads
        if fn is statistics.statistics_during_period:
            reads += 1
            started.set()
            await release.wait()
        return await real(self, fn, *args, **kwargs)

    with patch.object(type(recorder_mock), "async_add_executor_job", delay_chart):
        try:
            await enable(hass, entry, "heating_yesterday", "heating_year")
            await asyncio.wait_for(started.wait(), 3)
            monitor = entry.runtime_data.runtime_reports["T6-test"]
            assert (
                float(hass.states.get(entity_id(hass, "heating_yesterday")).state) == 2
            )
            assert monitor._timer
            assert [call.args[-1] for call in fetch.await_args_list] == [
                "month",
                "year",
            ]
            for hours in (3, 4):
                fetch.return_value = page(reading("2026-03-28", hours))
                await advance(hass, entry, clock, 60)
            assert reads == 1
            assert fetch.await_count == 6
        finally:
            release.set()
        await _finish_history(entry)
        assert reads == 2
    series = monitor.history.statistic_id("heating")
    rows = await recorded(hass, recorder_mock, [series], "day")
    assert [row["mean"] for row in rows[series]] == [4]


async def test_unload_cancels_pending_history(
    enable_custom_integrations, hass, entry, client, clock, fetch
):
    await discover(hass, entry, client)
    started = asyncio.Event()

    async def blocked(*args):
        started.set()
        await asyncio.Event().wait()

    with patch.object(RuntimeHistory, "async_sync", blocked):
        await enable(hass, entry, "heating_today")
        await asyncio.wait_for(started.wait(), 3)
        monitor = entry.runtime_data.runtime_reports["T6-test"]
        task = monitor._history_task
        await advance(hass, entry, clock, 60)
        assert monitor._pending_history
        assert await hass.config_entries.async_unload(entry.entry_id)
        assert task.cancelled()
        assert monitor._pending_history is None
        assert monitor._history_task is None
        assert not clock.timers


async def test_chart_timeout_is_bounded_and_retries_next_report(
    recorder_mock, hass, history, caplog
):
    series = history.statistic_id("heating")
    args = (
        RuntimePage({"heating": {date(2026, 3, 1): 2}}),
        date(2026, 3, 2),
        UTC,
        {"heating"},
        "Office",
    )
    with (
        patch("custom_components.resideo_native.runtime_history._READ_TIMEOUT", 0),
        patch.object(
            type(recorder_mock),
            "async_add_executor_job",
            return_value=asyncio.get_running_loop().create_future(),
        ),
        patch.object(statistics, "async_add_external_statistics") as enqueue,
    ):
        await asyncio.wait_for(history.async_sync(*args), 3)
        enqueue.assert_not_called()
    assert "TimeoutError" in caplog.text
    await history.async_sync(*args)
    rows = await recorded(hass, recorder_mock, [series])
    assert [row["mean"] for row in rows[series]] == [2]
