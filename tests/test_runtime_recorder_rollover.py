"""Compile actual Recorder sums across calendar changes and beta upgrades."""

from datetime import UTC, datetime, timedelta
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


async def test_optional_reset_lookup_timeout_keeps_reports_available(
    recorder_mock, enable_custom_integrations, hass, entry, client, clock, fetch, caplog
):
    clock.now = datetime(2026, 1, 1, 9, tzinfo=UTC)
    await discover(hass, entry, client)
    fetch.return_value = page(reading("2026-01-01", 2))
    with patch.object(
        runtime_fixtures.runtime_sensor,
        "_last_recorded_reset",
        side_effect=TimeoutError("private-lookup-details"),
    ) as lookup:
        await enable(hass, entry, "heating_year")
    sensor = entity_id(hass, "heating_year")
    lookup.assert_called_once_with(hass, sensor)
    assert float(hass.states.get(sensor).state) == 2
    assert "private-lookup-details" not in caplog.text
