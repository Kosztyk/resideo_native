"""Compile actual Recorder sums across calendar changes and beta upgrades."""

from contextlib import nullcontext
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from unittest.mock import patch

import pytest
import test_runtime_homeassistant as runtime_fixtures
from homeassistant.components.recorder import statistics
from homeassistant.components.recorder.db_schema import Statistics, StatisticsShortTerm
from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.components.recorder.tasks import StatisticsTask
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

client = runtime_fixtures.client
entry = runtime_fixtures.entry
clock = runtime_fixtures.clock
fetch = runtime_fixtures.fetch


async def compiled_hour(hass, recorder, sensor, first_update):
    """Compile the actual HA events, whose timestamps differ from the report clock."""
    await async_wait_recording_done(hass)
    start = first_update.replace(
        minute=first_update.minute // 5 * 5, second=0, microsecond=0
    )
    last_update = hass.states.get(sensor).last_updated
    cursor = start
    while cursor <= last_update:
        recorder.queue_task(StatisticsTask(cursor, False))
        cursor += timedelta(minutes=5)
    # HA rolls the short-term points into the chart on the final run of each hour.
    final_run = last_update.replace(minute=55, second=0, microsecond=0)
    if final_run >= cursor:
        recorder.queue_task(StatisticsTask(final_run, False))
    await async_wait_recording_done(hass)
    result = await recorder.async_add_executor_job(
        statistics.statistics_during_period,
        hass,
        start.replace(minute=0),
        final_run + timedelta(minutes=5),
        {sensor},
        "hour",
        None,
        {"state", "sum", "last_reset"},
    )
    return result[sensor][-1]


async def test_daily_report_wait_across_midnight_and_reload(
    recorder_mock, enable_custom_integrations, hass, entry, client, clock, fetch
):
    """Keep the new reset and count the first real observation exactly once."""
    clock.now = datetime(2026, 12, 28, 21, 30, tzinfo=UTC)
    await discover(hass, entry, client)
    fetch.return_value = page(reading("2026-12-28", 1.95))
    await enable(hass, entry, "heating_today")
    sensor = entity_id(hass, "heating_today")
    first = hass.states.get(sensor)
    assert float(first.state) == 1.95
    await advance(hass, entry, clock, 30)
    assert fetch.await_count == 1
    pending = hass.states.get(sensor)
    assert pending.state == "unknown"
    assert pending.attributes["waiting_for_daily_report"] is True
    assert pending.attributes["last_reset"] == "2026-12-28T22:00:00+00:00"
    assert await hass.config_entries.async_reload(entry.entry_id)
    await settle(hass, entry)
    assert hass.states.get(sensor).state == "unknown"
    assert hass.states.get(sensor).attributes["waiting_for_daily_report"] is True
    fetch.return_value = page(reading("2026-12-29", 0.25))
    await advance(hass, entry, clock, 60)
    current = hass.states.get(sensor)
    assert float(current.state) == 0.25
    assert current.attributes["waiting_for_daily_report"] is False
    assert current.attributes["last_reset"] == pending.attributes["last_reset"]
    stats = await compiled_hour(hass, recorder_mock, sensor, first.last_updated)
    assert stats["state"] == stats["sum"] == 0.25


async def test_year_sum_after_timezone_rollback(
    recorder_mock, enable_custom_integrations, hass, entry, client, clock, fetch
):
    clock.now = datetime(2026, 12, 31, 21, 30, tzinfo=UTC)
    device = await discover(hass, entry, client)
    december = page(reading("2026-12-31", 2))
    annual = page(*(reading(f"2026-{month:02d}-01", 100) for month in range(1, 13)))
    january = page(reading("2027-01-01", 1))
    fetch.side_effect = [december, annual, december, annual, january, january]
    await enable(hass, entry, "heating_year")
    sensor = entity_id(hass, "heating_year")
    initial = hass.states.get(sensor)
    assert float(initial.state) == 1200

    # Bucharest reaches January. Switching to Berlin temporarily reopens
    # December on the clock, including through a config entry reload.
    await advance(hass, entry, clock, 30)
    device.location_time_zones = ("Europe/Berlin",)
    entry.runtime_data.async_set_updated_data(client.devices)
    await settle(hass, entry)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await settle(hass, entry)
    await advance(hass, entry, clock, 60)

    # The first 1200-hour reading establishes Recorder's baseline. Only
    # January's one hour should be added, even across multiple reset events.
    result = await compiled_hour(hass, recorder_mock, sensor, initial.last_updated)
    assert result["state"] == 1
    assert result["sum"] == 1
    assert result["last_reset"] == datetime(2026, 12, 31, 22, tzinfo=UTC).timestamp()


@pytest.mark.parametrize(
    ("previous_reset", "same_year", "table"),
    [
        (
            datetime(2025, 12, 31, 22, tzinfo=UTC),
            True,
            StatisticsShortTerm,
        ),  # Bucharest midnight
        (
            datetime(2026, 1, 1, tzinfo=UTC),
            True,
            StatisticsShortTerm,
        ),  # location previously used UTC
        (
            datetime(2025, 1, 1, tzinfo=UTC),
            False,
            StatisticsShortTerm,
        ),  # genuinely new annual cycle
        (datetime(2026, 1, 1, tzinfo=UTC), True, Statistics),  # archived only
    ],
)
async def test_upgrade_preserves_existing_year_sum_during_incomplete_report(
    recorder_mock,
    enable_custom_integrations,
    hass,
    entry,
    client,
    clock,
    fetch,
    previous_reset,
    same_year,
    table,
):
    clock.now = datetime(2026, 12, 3, 10, tzinfo=UTC)
    await discover(hass, entry, client)
    sensor = entity_id(hass, "heating_year")

    # Beta 1 left a Recorder measurement but no integration coverage snapshot.
    previous = datetime.now(UTC).replace(minute=0, second=0, microsecond=0) - timedelta(
        minutes=5 if table is StatisticsShortTerm else 60
    )
    recorder_mock.async_import_statistics(
        {
            "statistic_id": sensor,
            "source": "recorder",
            "unit_of_measurement": "h",
            "unit_class": "duration",
            "mean_type": StatisticMeanType.NONE,
            "has_sum": True,
            "name": None,
        },
        [
            {
                "start": previous,
                "state": 400,
                "sum": 37,
                "last_reset": previous_reset,
            }
        ],
        table,
    )
    await async_wait_recording_done(hass)
    daily = page(reading("2026-12-03", 2))
    rows = [reading(f"2026-{month:02d}-01", 40) for month in range(1, 13)]
    fetch.side_effect = [daily, page(*rows[-2:]), daily, page(*rows)]
    await enable(hass, entry, "heating_year")
    incomplete = hass.states.get(sensor)
    assert incomplete.state == "unavailable"

    await advance(hass, entry, clock, 60)
    result = await compiled_hour(hass, recorder_mock, sensor, incomplete.last_updated)
    assert result["state"] == 480
    # Continue from the old sum of 37. Within one year, only the 80-hour
    # difference belongs in the sum. A genuine reset adds all 480 hours.
    if table is StatisticsShortTerm:
        assert result["sum"] == (117 if same_year else 517)
    else:
        # HA calculates deltas from short-term rows only. When they have
        # expired, the native compiler starts a new baseline. Preserve the
        # calendar reset and leave the archived sum untouched.
        assert result["sum"] == 0
        archived = await recorder_mock.async_add_executor_job(
            statistics.statistics_during_period,
            hass,
            previous,
            previous + timedelta(hours=1),
            {sensor},
            "hour",
            None,
            {"sum"},
        )
        assert archived[sensor][0]["sum"] == 37
    reset = previous_reset if same_year else datetime(2025, 12, 31, 22, tzinfo=UTC)
    assert result["last_reset"] == reset.timestamp()


@pytest.mark.parametrize("period", ["today", "year"])
async def test_failed_reset_lookup_withholds_daily_and_yearly_until_recovered(
    recorder_mock, enable_custom_integrations, hass, entry, client, clock, fetch, caplog, period
):
    clock.now = datetime(2026, 1, 1, 9, tzinfo=UTC)
    await discover(hass, entry, client)
    fetch.return_value = page(reading("2026-01-01", 2))
    with patch.object(
        runtime_fixtures.runtime_sensor,
        "_last_recorded_reset",
        side_effect=TimeoutError("private-lookup-details"),
    ) as lookup:
        await enable(hass, entry, f"heating_{period}")
    sensor = entity_id(hass, f"heating_{period}")
    lookup.assert_called_once_with(hass, sensor)
    assert hass.states.get(sensor).state == "unavailable"
    detail = (await runtime_fixtures.diagnostics(hass, entry))["withheld_details"][f"runtime_heating_{period}"]
    assert detail["retry_seconds"] == 1
    await advance(hass, entry, clock, 1)
    assert float(hass.states.get(sensor).state) == 2
    assert "private-lookup-details" not in caplog.text


@pytest.mark.parametrize("old_zone", ["Pacific/Honolulu", "Pacific/Pago_Pago"])
@pytest.mark.parametrize("missing", [False, True])
async def test_dateline_daily_reset_advances_and_survives_reload(
    recorder_mock,
    enable_custom_integrations,
    hass,
    entry,
    client,
    clock,
    fetch,
    old_zone,
    missing,
):
    """Successive dates can have identical or reversed UTC midnights."""
    clock.now = datetime(2026, 12, 1, 20, 30, tzinfo=UTC)
    device = await discover(hass, entry, client)
    device.location_time_zones = (old_zone,)
    first = reading("2026-12-01", 8)
    fetch.return_value = page(first)
    await enable(hass, entry, "heating_today")
    sensor = entity_id(hass, "heating_today")
    initial = hass.states.get(sensor)
    assert float(initial.state) == 8

    fetch.return_value = page(first, reading("2026-12-02", 2))
    device.location_time_zones = ("Pacific/Kiritimati",)
    entry.runtime_data.async_set_updated_data(client.devices)
    await settle(hass, entry)
    await advance(hass, entry, clock, 60)
    final = hass.states.get(sensor)
    assert float(final.state) == 2
    reset = datetime.fromisoformat(final.attributes["last_reset"])
    assert reset > datetime.fromisoformat(initial.attributes["last_reset"])

    without_restore = patch.object(
        runtime_fixtures.runtime_sensor.RuntimeSensor,
        "async_get_last_extra_data",
        return_value=None,
    )
    with without_restore if missing else nullcontext():
        assert await hass.config_entries.async_reload(entry.entry_id)
        await settle(hass, entry)
    assert hass.states.get(sensor).attributes["last_reset"] == reset.isoformat()
    result = await compiled_hour(hass, recorder_mock, sensor, initial.last_updated)
    assert result["sum"] == 2
    assert result["last_reset"] == reset.timestamp()


async def _seed_previous_total(hass, recorder, sensor, reset):
    previous = datetime.now(UTC).replace(minute=0, second=0, microsecond=0) - timedelta(
        minutes=5
    )
    recorder.async_import_statistics(
        {
            "statistic_id": sensor,
            "source": "recorder",
            "unit_of_measurement": "h",
            "unit_class": "duration",
            "mean_type": StatisticMeanType.NONE,
            "has_sum": True,
            "name": None,
        },
        [{"start": previous, "state": 40, "sum": 39, "last_reset": reset}],
        StatisticsShortTerm,
    )
    await async_wait_recording_done(hass)


@pytest.mark.parametrize(
    ("period", "start", "rows"),
    [
        (
            "week",
            datetime(2026, 11, 29, 22, tzinfo=UTC),
            [("2026-11-30", 10), ("2026-12-01", 10), ("2026-12-02", 20)],
        ),
        (
            "month",
            datetime(2026, 11, 30, 22, tzinfo=UTC),
            [("2026-12-01", 20), ("2026-12-02", 20)],
        ),
    ],
)
async def test_lost_coverage_waits_for_prior_dates_across_reload(
    recorder_mock,
    enable_custom_integrations,
    hass,
    entry,
    client,
    clock,
    fetch,
    period,
    start,
    rows,
):
    clock.now = datetime(2026, 12, 3, 10, tzinfo=UTC)
    await discover(hass, entry, client)
    key = f"heating_{period}"
    sensor = entity_id(hass, key)
    await _seed_previous_total(hass, recorder_mock, sensor, start)
    latest = reading("2026-12-03", 2)
    fetch.return_value = page(latest)
    await enable(hass, entry, key)
    incomplete = hass.states.get(sensor)
    assert incomplete.state == "unavailable"
    detail = (await runtime_fixtures.diagnostics(hass, entry))["withheld_details"][
        f"runtime_{key}"
    ]
    assert detail["reason"] == "recovering_coverage"
    assert detail["missing_dates"] == [day for day, _ in rows]

    # Tomorrow's report still lags one day. Require only the dates that
    # could have contributed to the old total, even after a reload.
    clock.now += timedelta(days=1)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await settle(hass, entry)
    assert hass.states.get(sensor).state == "unavailable"
    fetch.return_value = page(*(reading(day, hours) for day, hours in rows), latest)
    await advance(hass, entry, clock, 60)
    restored = hass.states.get(sensor)
    assert float(restored.state) == 42
    assert not restored.attributes["coverage_complete"]
    assert restored.attributes["last_reset"] == start.isoformat()
    result = await compiled_hour(hass, recorder_mock, sensor, incomplete.last_updated)
    assert result["sum"] == 41

    # Subsequent corrections can lower a total if the cloud retains the dates.
    fetch.return_value = page(
        *(reading(day, hours) for day, hours in rows), reading("2026-12-03", 1)
    )
    await advance(hass, entry, clock, 60)
    assert float(hass.states.get(sensor).state) == 41


@pytest.mark.parametrize("old_reset", [None, datetime(2026, 10, 31, 22, tzinfo=UTC)])
async def test_first_partial_month_without_same_cycle_history_remains_visible(
    recorder_mock,
    enable_custom_integrations,
    hass,
    entry,
    client,
    clock,
    fetch,
    old_reset,
):
    clock.now = datetime(2026, 12, 3, 10, tzinfo=UTC)
    await discover(hass, entry, client)
    sensor = entity_id(hass, "heating_month")
    if old_reset:
        await _seed_previous_total(hass, recorder_mock, sensor, old_reset)
    fetch.return_value = page(reading("2026-12-03", 2))
    await enable(hass, entry, "heating_month")
    state = hass.states.get(sensor)
    assert float(state.state) == 2
    assert not state.attributes["coverage_complete"]


@pytest.mark.parametrize(
    ("period", "start", "earlier"),
    [
        (
            "week",
            datetime(2026, 11, 29, 22, tzinfo=UTC),
            [("2026-11-30", 10), ("2026-12-01", 10), ("2026-12-02", 20)],
        ),
        (
            "month",
            datetime(2026, 11, 30, 22, tzinfo=UTC),
            [("2026-12-01", 20), ("2026-12-02", 20)],
        ),
    ],
)
async def test_failed_reset_lookup_never_commits_partial_total(
    recorder_mock,
    enable_custom_integrations,
    hass,
    entry,
    client,
    clock,
    fetch,
    period,
    start,
    earlier,
):
    """Retain Recorder's 40 h baseline through timeouts, retries and reload."""
    clock.now = datetime(2026, 12, 3, 10, tzinfo=UTC)
    await discover(hass, entry, client)
    key = f"heating_{period}"
    sensor = entity_id(hass, key)
    await _seed_previous_total(hass, recorder_mock, sensor, start)
    latest = reading("2026-12-03", 2)
    fetch.return_value = page(latest)
    with patch.object(
        runtime_fixtures.runtime_sensor,
        "_last_recorded_reset",
        side_effect=TimeoutError,
    ):
        await enable(hass, entry, key)
        first = hass.states.get(sensor)
        assert first.state == "unavailable"
        detail = (await runtime_fixtures.diagnostics(hass, entry))["withheld_details"][
            f"runtime_{key}"
        ]
        assert detail["reason"] == "recorder_lookup_pending"
        assert detail["retry_seconds"] == 1
        await advance(hass, entry, clock, 1)
        await _finish_retry(entry, key)
        detail = (await runtime_fixtures.diagnostics(hass, entry))["withheld_details"][
            f"runtime_{key}"
        ]
        assert detail["retry_seconds"] == 2
        assert fetch.await_count == 1
        assert await hass.config_entries.async_reload(entry.entry_id)
        await settle(hass, entry)
        assert hass.states.get(sensor).state == "unavailable"
        assert len(clock.timers) == 2  # Poll and one fresh retry, no stale timer.
    await advance(hass, entry, clock, 1)
    await _finish_retry(entry, key)
    assert len(clock.timers) == 1
    detail = (await runtime_fixtures.diagnostics(hass, entry))["withheld_details"][
        f"runtime_{key}"
    ]
    assert detail["reason"] == "recovering_coverage"
    assert hass.states.get(sensor).state == "unavailable"
    fetch.return_value = page(*(reading(day, hours) for day, hours in earlier), latest)
    await advance(hass, entry, clock, 60)
    result = await compiled_hour(hass, recorder_mock, sensor, first.last_updated)
    assert result["state"] == 42
    assert result["sum"] == 41
    assert result["last_reset"] == start.timestamp()


async def _finish_retry(entry, key):
    monitor = entry.runtime_data.runtime_reports["T6-test"]
    entity = monitor.listeners[f"runtime_{key}"].__self__
    if entity._lookup_task:
        await entity._lookup_task


async def test_lookup_retry_without_history_releases_partial_report_without_cloud_poll(
    recorder_mock,
    enable_custom_integrations,
    hass,
    entry,
    client,
    clock,
    fetch,
):
    await discover(hass, entry, client)
    key = "heating_month"
    sensor = entity_id(hass, key)
    with patch.object(
        runtime_fixtures.runtime_sensor,
        "_last_recorded_reset",
        side_effect=TimeoutError,
    ):
        await enable(hass, entry, key)
        assert hass.states.get(sensor).state == "unavailable"
    await advance(hass, entry, clock, 1)
    await _finish_retry(entry, key)
    assert float(hass.states.get(sensor).state) == 2.5
    assert fetch.await_count == 1
    assert len(clock.timers) == 1


@pytest.mark.parametrize("rename", [False, True])
async def test_pending_recovery_survives_rename_or_recorder_exclusion(
    recorder_mock, enable_custom_integrations, hass, entry, client, clock, fetch, rename
):
    from homeassistant.helpers import entity_registry as er

    clock.now = datetime(2026, 12, 3, 10, tzinfo=UTC)
    await discover(hass, entry, client)
    key = "heating_month"
    sensor = entity_id(hass, key)
    await _seed_previous_total(
        hass, recorder_mock, sensor, datetime(2026, 11, 30, 22, tzinfo=UTC)
    )
    fetch.return_value = page(reading("2026-12-03", 2))
    with patch.object(
        runtime_fixtures.runtime_sensor,
        "_last_recorded_reset",
        side_effect=TimeoutError,
    ):
        await enable(hass, entry, key)
        assert hass.states.get(sensor).state == "unavailable"
    if rename:
        renamed = "sensor.renamed_runtime_month"
        er.async_get(hass).async_update_entity(sensor, new_entity_id=renamed)
        sensor = renamed
        await settle(hass, entry)
        # Recorder can hold its database lock while migrating metadata.
        # Drain that queue before driving the next retry.
        await async_wait_recording_done(hass)
        await advance(hass, entry, clock, 2)
        await _finish_retry(entry, key)
    else:
        with patch(
            "homeassistant.components.recorder.is_entity_recorded", return_value=False
        ):
            assert await hass.config_entries.async_reload(entry.entry_id)
            await settle(hass, entry)
    assert hass.states.get(sensor).state == "unavailable"
    detail = (await runtime_fixtures.diagnostics(hass, entry))["withheld_details"][
        f"runtime_{key}"
    ]
    assert detail["reason"] == "recovering_coverage"
    assert len(clock.timers) == 1
    fetch.return_value = page(
        reading("2026-12-01", 20), reading("2026-12-02", 20), reading("2026-12-03", 2)
    )
    await advance(hass, entry, clock, 60)
    assert float(hass.states.get(sensor).state) == 42


async def test_unload_cancels_inflight_reset_retry(
    recorder_mock, enable_custom_integrations, hass, entry, client, clock, fetch
):
    import asyncio

    await discover(hass, entry, client)
    with patch.object(
        runtime_fixtures.runtime_sensor,
        "_last_recorded_reset",
        side_effect=TimeoutError,
    ):
        await enable(hass, entry, "heating_month")
    started = asyncio.Event()
    finished = asyncio.Event()
    release = asyncio.Event()
    real = type(recorder_mock).async_add_executor_job

    async def block_retry(self, fn, *args, **kwargs):
        if fn is runtime_fixtures.runtime_sensor._last_recorded_reset:
            started.set()
            await release.wait()
            try:
                return await real(self, fn, *args, **kwargs)
            finally:
                finished.set()
        return await real(self, fn, *args, **kwargs)

    with patch.object(type(recorder_mock), "async_add_executor_job", block_retry):
        # Fire the retry without settle(), which intentionally waits for the
        # very background lookup we need to cancel during unload.
        clock.now += timedelta(minutes=1)
        for timer, when in list(clock.timers.items()):
            if when <= clock.now:
                timer(clock.now)
        await asyncio.wait_for(started.wait(), 3)
        try:
            assert await hass.config_entries.async_unload(entry.entry_id)
            assert not finished.is_set()
            assert not clock.timers
        finally:
            release.set()
        await asyncio.wait_for(finished.wait(), 3)


@pytest.mark.parametrize("recording", ["excluded", "disabled", "absent"])
async def test_existing_reset_survives_first_start_without_recording(
    recorder_mock,
    enable_custom_integrations,
    hass,
    entry,
    client,
    clock,
    fetch,
    recording,
):
    clock.now = datetime(2026, 12, 3, 10, tzinfo=UTC)
    await discover(hass, entry, client)
    key = "heating_month"
    sensor = entity_id(hass, key)
    await _seed_previous_total(
        hass, recorder_mock, sensor, datetime(2026, 11, 30, 22, tzinfo=UTC)
    )
    fetch.return_value = page(reading("2026-12-03", 2))
    if recording != "absent":
        restriction = (
            patch(
                "homeassistant.components.recorder.is_entity_recorded",
                return_value=False,
            )
            if recording == "excluded"
            else patch.object(recorder_mock, "enabled", False)
        )
        with restriction:
            await enable(hass, entry, key)
            assert hass.states.get(sensor).state == "unavailable"
    else:
        # Simulate an installation without Recorder. HA still stores local coverage.
        hass.config.components.remove("recorder")
        try:
            await enable(hass, entry, key)
            assert float(hass.states.get(sensor).state) == 2
            assert await hass.config_entries.async_unload(entry.entry_id)
        finally:
            hass.config.components.add("recorder")
    if recording != "absent":
        assert await hass.config_entries.async_reload(entry.entry_id)
    else:
        assert await hass.config_entries.async_setup(entry.entry_id)
    await settle(hass, entry)
    assert hass.states.get(sensor).state == "unavailable"
    detail = (await runtime_fixtures.diagnostics(hass, entry))["withheld_details"][
        f"runtime_{key}"
    ]
    assert detail["reason"] == "recovering_coverage"


async def test_malformed_restore_data_still_recovers_recorder_reset(
    recorder_mock, enable_custom_integrations, hass, entry, client, clock, fetch
):
    from types import SimpleNamespace

    clock.now = datetime(2026, 12, 3, 10, tzinfo=UTC)
    await discover(hass, entry, client)
    key = "heating_month"
    sensor = entity_id(hass, key)
    await _seed_previous_total(
        hass, recorder_mock, sensor, datetime(2026, 11, 30, 22, tzinfo=UTC)
    )
    fetch.return_value = page(reading("2026-12-03", 2))
    with patch.object(
        runtime_fixtures.runtime_sensor.RuntimeSensor,
        "async_get_last_extra_data",
        return_value=SimpleNamespace(as_dict=lambda: ["corrupt"]),
    ):
        await enable(hass, entry, key)
    assert hass.states.get(sensor).state == "unavailable"
    detail = (await runtime_fixtures.diagnostics(hass, entry))["withheld_details"][
        f"runtime_{key}"
    ]
    assert detail["reason"] == "recovering_coverage"


async def test_replaced_identity_same_public_id(
    recorder_mock, enable_custom_integrations, hass, entry, client, clock, fetch
):
    clock.now = datetime(2026, 12, 3, 10, tzinfo=UTC)
    device = await discover(hass, entry, client)
    sensor = entity_id(hass, "heating_month")
    fetch.return_value = page(reading("2026-12-01", 20), reading("2026-12-02", 20))
    await enable(hass, entry, "heating_month")
    first = hass.states.get(sensor)
    assert float(first.state) == 40
    device.raw["deviceInternalID"] = "another-thermostat"
    fetch.return_value = page(reading("2026-12-03", 2))
    entry.runtime_data.async_set_updated_data(client.devices)
    await settle(hass, entry)
    second = hass.states.get(sensor)
    assert float(second.state) == 2
    assert second.attributes["last_reset"] != first.attributes["last_reset"]
    assert await hass.config_entries.async_reload(entry.entry_id)
    await settle(hass, entry)
    assert (
        hass.states.get(sensor).attributes["last_reset"]
        == second.attributes["last_reset"]
    )
    result = await compiled_hour(hass, recorder_mock, sensor, first.last_updated)
    assert result["sum"] == 2


@pytest.mark.parametrize(
    "period,reset,covered",
    [
        ("month", datetime(2026, 11, 30, 22, tzinfo=UTC), [date(2026, 12, 1)]),
        ("week", datetime(2026, 11, 29, 22, tzinfo=UTC), [date(2026, 11, 30)]),
    ],
)
async def test_stale_restore(
    recorder_mock,
    enable_custom_integrations,
    hass,
    entry,
    client,
    clock,
    fetch,
    period,
    reset,
    covered,
):
    clock.now = datetime(2026, 12, 3, 10, tzinfo=UTC)
    device = await discover(hass, entry, client)
    key = "heating_" + period
    sensor = entity_id(hass, key)
    await _seed_previous_total(hass, recorder_mock, sensor, reset)
    uid = device.device_id + "_runtime_" + key
    # Older valid snapshot has only the first day. Recorder already saw subsequent days.
    stored = runtime_fixtures.runtime_sensor._Cycle(
        uid,
        sha256(device.raw["deviceInternalID"].encode()).hexdigest(),
        covered[0],
        reset,
        frozenset(covered),
    )
    fetch.return_value = page(reading(covered[0].isoformat(), 2))
    with patch.object(
        runtime_fixtures.runtime_sensor.RuntimeSensor,
        "async_get_last_extra_data",
        return_value=stored,
    ):
        await enable(hass, entry, key)
    first = hass.states.get(sensor)
    assert first.state == "unavailable"
    fetch.return_value = page(
        *(
            reading((covered[0] + timedelta(days=i)).isoformat(), hours)
            for i, hours in enumerate(([0] if period == "week" else []) + [20, 20, 2])
        )
    )
    await advance(hass, entry, clock, 60)
    result = await compiled_hour(hass, recorder_mock, sensor, first.last_updated)
    assert result["state"] == 42
    assert result["sum"] == 41


@pytest.mark.parametrize("period", ["month", "week"])
async def test_replay_actual_restore_snapshot(
    recorder_mock, enable_custom_integrations, hass, entry, client, clock, fetch, period
):
    # The sole simulated crash effect is to return HA's prior integration-generated
    # coverage snapshot. Cloud pages, timers and Recorder follow real HA paths.
    clock.now = datetime(2026, 12, 3, 10, tzinfo=UTC)
    await discover(hass, entry, client)
    key = "heating_" + period
    sensor = entity_id(hass, key)
    partial = page(reading("2026-12-03", 2))
    fetch.return_value = partial
    await enable(hass, entry, key)
    first = hass.states.get(sensor)
    monitor = entry.runtime_data.runtime_reports["T6-test"]
    earlier = monitor.listeners["runtime_" + key].__self__.extra_restore_state_data
    assert float(first.state) == 2
    fetch.return_value = page(
        reading("2026-11-30", 0),
        reading("2026-12-01", 20),
        reading("2026-12-02", 18),
        reading("2026-12-03", 2),
    )
    await advance(hass, entry, clock, 60)
    assert float(hass.states.get(sensor).state) == 40
    fetch.return_value = partial
    with patch.object(
        runtime_fixtures.runtime_sensor.RuntimeSensor,
        "async_get_last_extra_data",
        return_value=earlier,
    ):
        assert await hass.config_entries.async_reload(entry.entry_id)
        await settle(hass, entry)
    after = hass.states.get(sensor)
    stats = await compiled_hour(hass, recorder_mock, sensor, first.last_updated)
    assert after.state == "unavailable"
    assert stats["state"] == 40
    assert stats["sum"] == 38
    # Accept an actual downward correction once all previously seen days return.
    fetch.return_value = page(
        reading("2026-11-30", 0),
        reading("2026-12-01", 19),
        reading("2026-12-02", 18),
        reading("2026-12-03", 2),
    )
    await advance(hass, entry, clock, 60)
    assert float(hass.states.get(sensor).state) == 39


@pytest.mark.parametrize("legacy", [False, True])
async def test_sparse_correction_after_reload_uses_recorded_dates(
    recorder_mock, enable_custom_integrations, hass, entry, client, clock, fetch, legacy
):
    """A real correction for the same incomplete set is still meaningful."""
    clock.now = datetime(2026, 12, 3, 10, tzinfo=UTC)
    await discover(hass, entry, client)
    sensor = entity_id(hass, "heating_month")
    fetch.return_value = page(reading("2026-12-03", 3))
    cls = runtime_fixtures.runtime_sensor.RuntimeSensor
    read_attrs = cls.extra_state_attributes.fget

    def old_attrs(entity):
        attrs = read_attrs(entity)
        for key in ("covered_dates", "runtime_source", "runtime_period_start"):
            attrs.pop(key, None)
        return attrs

    old_format = patch.object(cls, "extra_state_attributes", property(old_attrs))
    with old_format if legacy else nullcontext():
        await enable(hass, entry, "heating_month")
    first = hass.states.get(sensor)
    assert first.attributes.get("covered_dates") == (None if legacy else ["2026-12-03"])
    assert "private-runtime-id" not in str(first.attributes)
    fetch.return_value = page(reading("2026-12-03", 2))
    missing = patch.object(
        runtime_fixtures.runtime_sensor.RuntimeSensor,
        "async_get_last_extra_data",
        return_value=None,
    )
    with nullcontext() if legacy else missing:
        assert await hass.config_entries.async_reload(entry.entry_id)
        await settle(hass, entry)
    after = hass.states.get(sensor)
    assert float(after.state) == 2
    assert after.attributes["last_reset"] == first.attributes["last_reset"]


@pytest.mark.parametrize("period", ["today", "week", "month", "year"])
async def test_replacement_during_restart_without_restore_data(
    recorder_mock, enable_custom_integrations, hass, entry, client, clock, fetch, period
):
    """The last numeric Recorder observation can identify a different meter."""
    clock.now = datetime(2026, 1, 1, 10, tzinfo=UTC)
    device = await discover(hass, entry, client)
    key = "heating_" + period
    sensor = entity_id(hass, key)
    fetch.return_value = page(reading("2026-01-01", 10))
    await enable(hass, entry, key)
    first = hass.states.get(sensor)
    assert float(first.state) == 10
    device.raw["deviceInternalID"] = "replacement"
    fetch.return_value = page(reading("2026-01-01", 2))
    with patch.object(
        runtime_fixtures.runtime_sensor.RuntimeSensor,
        "async_get_last_extra_data",
        return_value=None,
    ):
        assert await hass.config_entries.async_reload(entry.entry_id)
        await settle(hass, entry)
    after = hass.states.get(sensor)
    assert float(after.state) == 2
    assert after.attributes["last_reset"] != first.attributes["last_reset"]
    assert after.attributes["runtime_source"] != first.attributes["runtime_source"]
    stats = await compiled_hour(hass, recorder_mock, sensor, first.last_updated)
    assert stats["sum"] == 2


async def test_slow_initial_reset_lookup_does_not_block_entity_setup(
    recorder_mock, enable_custom_integrations, hass, entry, client, clock, fetch
):
    """A blocked Recorder lookup must not block setup or publish a stale total."""
    import asyncio

    await discover(hass, entry, client)
    key = "heating_today"
    started, release = asyncio.Event(), asyncio.Event()
    original = runtime_fixtures.runtime_sensor.RuntimeSensor._restore_recorded_reset

    async def delayed(entity):
        started.set()
        await release.wait()
        await original(entity)

    fetch.return_value = page(reading(clock.now.date().isoformat(), 3))
    with patch.object(runtime_fixtures.runtime_sensor.RuntimeSensor, "_restore_recorded_reset", delayed):
        try:
            await asyncio.wait_for(enable(hass, entry, key, wait=False), 5)
            await asyncio.wait_for(started.wait(), 2)
            sensor = entity_id(hass, key)
            assert hass.states.get(sensor).state == "unavailable"
        finally:
            release.set()
        await settle(hass, entry)
        assert hass.states.get(sensor).state != "unavailable"


async def test_slow_shared_recorder_flush_recovers_week_and_month_without_cloud_poll(
    recorder_mock, enable_custom_integrations, hass, entry, client, clock, fetch
):
    """The actual HA entities keep coverage and recover from a slow local barrier."""
    import asyncio

    clock.now = datetime(2026, 12, 3, 10, tzinfo=UTC)
    await discover(hass, entry, client)
    fetch.return_value = page(
        reading("2026-11-30", 10), reading("2026-12-01", 10),
        reading("2026-12-02", 20), reading("2026-12-03", 2),
    )
    await enable(hass, entry, "heating_week", "heating_month")
    before = {key: hass.states.get(entity_id(hass, key)) for key in ("heating_week", "heating_month")}
    started, release = asyncio.Event(), asyncio.Event()
    original = runtime_fixtures.runtime_sensor._account_reset_reader

    def reader(coordinator):
        batch = original(coordinator)
        if not getattr(batch, "_test_gated", False):
            batch._test_gated = True
            flush = batch._flush

            async def gated():
                started.set()
                await release.wait()
                await flush()

            batch._flush = gated
        return batch

    with patch.object(runtime_fixtures.runtime_sensor, "_account_reset_reader", reader):
        try:
            assert await hass.config_entries.async_reload(entry.entry_id)
            await asyncio.wait_for(started.wait(), 3)
            monitor = entry.runtime_data.runtime_reports["T6-test"]
            for key in before:
                assert not monitor.listeners["runtime_" + key].__self__.available
            diag = await runtime_fixtures.diagnostics(hass, entry)
            assert set(diag["pending_recorder_recovery"]) == {"runtime_heating_week", "runtime_heating_month"}
        finally:
            release.set()
        await settle(hass, entry)
    for key, old in before.items():
        new = hass.states.get(entity_id(hass, key))
        assert new.state == old.state
        assert new.attributes["last_reset"] == old.attributes["last_reset"]
        assert new.attributes["covered_dates"] == old.attributes["covered_dates"]
    assert (await runtime_fixtures.diagnostics(hass, entry))["pending_recorder_recovery"] == {}


async def test_cold_start_recovery_waits_for_core_started_without_false_warning(
    recorder_mock, enable_custom_integrations, hass, entry, client, clock, fetch, caplog
):
    """Keep the old reset and coverage while the Recorder thread cannot drain."""
    from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
    from homeassistant.core import CoreState

    clock.now = datetime(2026, 12, 3, 10, tzinfo=UTC)
    await discover(hass, entry, client)
    fetch.return_value = page(reading("2026-11-30", 10), reading("2026-12-01", 10), reading("2026-12-02", 20), reading("2026-12-03", 2))
    await enable(hass, entry, "heating_week", "heating_month")
    before = {key: hass.states.get(entity_id(hass, key)) for key in ("heating_week", "heating_month")}
    assert all(s.state != "unavailable" for s in before.values())
    # Recorder is running in this fixture; model the real Core lifecycle gate
    # without stopping the actual Recorder thread used by the test.
    hass.set_state(CoreState.starting)
    try:
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        monitor = entry.runtime_data.runtime_reports["T6-test"]
        for key in before:
            sensor = monitor.listeners["runtime_" + key].__self__
            assert sensor._lookup_task is None and sensor._lookup_warning is None
            assert sensor._lookup_since is None and not sensor.available
            assert sensor.extra_restore_state_data.as_dict()["pending_reset"] is True
        diag = await runtime_fixtures.diagnostics(hass, entry)
        assert all(d["phase"] == "waiting_for_home_assistant_start" for d in diag["pending_recorder_recovery"].values())
        assert diag["recorder_recovery_timing"]["completed_barriers"] == 0
    finally:
        hass.set_state(CoreState.running)
        hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    await settle(hass, entry)
    for key, old in before.items():
        new = hass.states.get(entity_id(hass, key))
        assert new.state == old.state
        assert new.attributes["last_reset"] == old.attributes["last_reset"]
        assert new.attributes["covered_dates"] == old.attributes["covered_dates"]
    assert not (await runtime_fixtures.diagnostics(hass, entry))["pending_recorder_recovery"]
    assert "Recorder recovery is still pending" not in caplog.text
