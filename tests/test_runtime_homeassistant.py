"""Per-device report entities, independent failures and local calendar boundaries."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from test_homeassistant import client, custom_integrations, entry
from test_protocol import locations

from custom_components.resideo_native import runtime_sensor
from custom_components.resideo_native.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.resideo_native.protocol import RateLimited
from custom_components.resideo_native.protocol.device import parse_locations
from custom_components.resideo_native.protocol.runtime_api import RuntimeHTTPError

# Pytest discovers the shared HA fixtures by name in this module.
__all__ = ["client", "custom_integrations", "entry"]


def page(*rows):
    return {"data": {"deviceReports": [{"coordinates": list(rows)}]}}


def reading(day, heat=None, cool=None):
    return {"reportDate": day, "timeHeatingInHours": heat, "timeCoolingInHours": cool}


@pytest.fixture
def fetch():
    with patch.object(
        runtime_sensor, "fetch_runtime", new_callable=AsyncMock
    ) as request:
        request.return_value = page(reading("2026-03-29", 2.5, 0))
        yield request


@pytest.fixture
def clock(monkeypatch):
    # Drive the actual registered timer without advancing unrelated HA account polls.
    clock = SimpleNamespace(now=datetime(2026, 3, 29, 20, 30, tzinfo=UTC), timers={})
    monkeypatch.setattr(
        runtime_sensor,
        "dt_util",
        SimpleNamespace(
            DEFAULT_TIME_ZONE=dt_util.DEFAULT_TIME_ZONE,
            async_get_time_zone=dt_util.async_get_time_zone,
            utcnow=lambda: clock.now,
            now=lambda zone: clock.now.astimezone(zone),
        ),
    )

    def schedule(hass, callback, when):
        clock.timers[callback] = when
        return lambda: clock.timers.pop(callback, None)

    monkeypatch.setattr(runtime_sensor, "async_track_point_in_utc_time", schedule)
    return clock


def entity_id(hass, key, device="T6-test"):
    return er.async_get(hass).async_get_entity_id(
        "sensor", "resideo_native", f"{device}_runtime_{key}"
    )


async def discover(hass, entry, client, *, cooling=False, auto_enable=False):
    if not auto_enable:
        # Most tests enable selected sensors via HA's opt-out preference.
        hass.config_entries.async_update_entry(entry, pref_disable_new_entities=True)
    device = client.devices["T6-test"]
    device.raw["deviceInternalID"] = "private-runtime-id"
    device.location_time_zones = ("Europe/Bucharest",)
    if cooling:
        device.thermostat["allowedModes"] = ["Heat", "Cool", "Off"]
    entry.runtime_data.async_set_updated_data(client.devices)
    await hass.async_block_till_done()
    return device


async def settle(hass, entry):
    await hass.async_block_till_done()
    for monitor in entry.runtime_data.runtime_reports.values():
        if monitor._task:
            await monitor._task
        # Restored totals recover Recorder history in background now. Tests
        # that require stable readings explicitly wait for these local tasks.
        for listener in tuple(monitor.listeners.values()):
            task = listener.__self__._lookup_task
            if task:
                await task
    await hass.async_block_till_done()


async def enable(hass, entry, *keys, wait=True):
    registry = er.async_get(hass)
    for key in keys:
        registry.async_update_entity(entity_id(hass, key), disabled_by=None)
    await hass.config_entries.async_reload(entry.entry_id)
    if wait:
        await settle(hass, entry)


async def advance(hass, entry, clock, minutes):
    clock.now += timedelta(minutes=minutes)
    for timer, when in list(clock.timers.items()):
        if when <= clock.now:
            timer(clock.now)
    await settle(hass, entry)


async def diagnostics(hass, entry):
    return (await async_get_config_entry_diagnostics(hass, entry))["thermostats"][0][
        "runtime"
    ]


async def test_account_preference_and_capabilities_change(
    hass, entry, client, fetch, clock
):
    assert (await diagnostics(hass, entry))["status"] == "missing_internal_id"
    assert entity_id(hass, "heating_today") is None
    device = await discover(hass, entry, client)
    registry = er.async_get(hass)
    heat = entity_id(hass, "heating_today")
    assert registry.async_get(heat).disabled_by in (
        er.RegistryEntryDisabler.CONFIG_ENTRY,
        er.RegistryEntryDisabler.INTEGRATION,
    )
    assert hass.states.get(heat) is None
    assert entity_id(hass, "cooling_today") is None
    await discover(hass, entry, client, cooling=True)
    assert entity_id(hass, "cooling_today")
    assert (await diagnostics(hass, entry))["status"] == "disabled"
    device.raw["deviceInternalID"] = "../invalid"
    entry.runtime_data.async_set_updated_data(client.devices)
    assert (await diagnostics(hass, entry))["status"] == "invalid_internal_id"
    fetch.assert_not_awaited()
    assert not clock.timers


@pytest.mark.parametrize(
    ("family", "eligible"),
    [
        ("Jasper", True),
        ("FlyCatcher T10", True),
        ("Focus Pro", True),
        ("HOUDINI", True),
        ("Storm", False),
        ("unknown-next-generation", False),
    ],
)
def test_native_families_and_location_timezone_order(family, eligible):
    payload = locations()
    payload[0].update(ianaTimeZone="Europe/Bucharest", timeZone="America/Chicago")
    payload[0]["devices"][1].update(deviceType=family, deviceInternalID=123)
    device = parse_locations(payload)["T6-test"]
    assert device.location_time_zones == ("Europe/Bucharest", "America/Chicago")
    assert (runtime_sensor._eligibility(device) == "eligible") is eligible


async def test_shared_fetch_durations_date_and_dst_rollover(
    hass, entry, client, fetch, clock
):
    await discover(hass, entry, client, cooling=True)
    fetch.return_value = page(
        reading("2026-03-29", 2.5, 0), reading("2026-03-30", 0, 0)
    )
    await enable(
        hass,
        entry,
        "heating_today",
        "heating_yesterday",
        "heating_week",
        "heating_month",
        "cooling_today",
        "latest_report",
    )

    def state(key):
        return hass.states.get(entity_id(hass, key))

    fetch.assert_awaited_once_with(client, "private-runtime-id", "month")
    assert len(clock.timers) == 1
    assert float(state("heating_today").state) == 2.5
    assert float(state("cooling_today").state) == 0
    assert state("cooling_today").attributes["waiting_for_daily_report"] is False
    assert state("cooling_today").attributes["icon"] == "mdi:snowflake"
    assert (await diagnostics(hass, entry))["waiting_for_daily_report"] is False
    assert state("heating_today").attributes["unit_of_measurement"] == "h"
    assert state("heating_today").attributes["state_class"] == "total"
    assert (
        state("heating_today").attributes["last_reset"] == "2026-03-28T22:00:00+00:00"
    )
    assert (
        state("heating_month").attributes["last_reset"] == "2026-02-28T22:00:00+00:00"
    )
    assert state("heating_week").attributes["last_reset"] == "2026-03-22T22:00:00+00:00"
    assert state("heating_week").attributes["coverage_complete"] is False
    assert state("heating_week").attributes["reported_buckets"] == 1
    assert state("heating_week").attributes["expected_buckets"] == 7
    assert state("heating_yesterday").state == "unknown"
    assert state("latest_report").state == "2026-03-29"
    assert "state_class" not in state("latest_report").attributes
    await advance(hass, entry, clock, 30)
    assert state("heating_today").state == "unknown"
    for mode in ("heating", "cooling"):
        attrs = state(f"{mode}_today").attributes
        assert attrs["waiting_for_daily_report"] is True
        assert attrs["icon"] == "mdi:clock-outline"
        assert attrs["reported_buckets"] == 0
        assert attrs["coverage_complete"] is False
    for key in ("heating_yesterday", "heating_week", "heating_month", "latest_report"):
        assert "waiting_for_daily_report" not in state(key).attributes
    diag = await diagnostics(hass, entry)
    assert diag["waiting_for_daily_report"] is True
    assert diag["pending_daily_sensors"] == ["runtime_cooling_today", "runtime_heating_today"]
    assert diag["status"] == "ok"
    assert (
        state("heating_today").attributes["last_reset"] == "2026-03-29T21:00:00+00:00"
    )
    assert state("heating_week").state == "unknown"
    assert state("heating_week").attributes["last_reset"] == "2026-03-29T21:00:00+00:00"
    assert float(state("heating_yesterday").state) == 2.5
    assert "state_class" not in state("heating_yesterday").attributes
    assert "last_reset" not in state("heating_yesterday").attributes
    assert state("latest_report").state == "2026-03-29"
    assert fetch.await_count == 1
    fetch.return_value = page(reading("2026-03-30", 1))
    await advance(hass, entry, clock, 30)
    assert fetch.await_count == 2
    assert float(state("heating_today").state) == 1
    assert state("heating_today").attributes["waiting_for_daily_report"] is False
    assert state("heating_today").attributes["icon"] == "mdi:radiator"
    assert state("cooling_today").state == "unknown"
    assert state("cooling_today").attributes["waiting_for_daily_report"] is True
    assert (await diagnostics(hass, entry))["pending_daily_sensors"] == ["runtime_cooling_today"]
    assert state("latest_report").state == "2026-03-30"
    fetch.return_value = page(reading("2026-03-30", 1, 0))
    await advance(hass, entry, clock, 60)
    assert fetch.await_count == 3
    assert float(state("cooling_today").state) == 0
    assert state("cooling_today").attributes["icon"] == "mdi:snowflake"
    assert state("cooling_today").attributes["waiting_for_daily_report"] is False
    assert (await diagnostics(hass, entry))["pending_daily_sensors"] == []


async def test_failed_year_never_replaces_total_with_daily_subtotal(
    hass, entry, client, fetch, clock
):
    clock.now = clock.now.replace(hour=12)
    await discover(hass, entry, client)
    daily = page(reading("2026-03-29", 2))
    yearly = page(
        reading("2026-01-01", 120), reading("2026-02-01", 80), reading("2026-03-01", 50)
    )
    fetch.side_effect = [daily, yearly, daily, RuntimeHTTPError(403), {}, yearly]
    await enable(hass, entry, "heating_today", "heating_year")
    year = entity_id(hass, "heating_year")
    today = entity_id(hass, "heating_today")
    assert float(hass.states.get(year).state) == 250
    assert hass.states.get(year).attributes["last_reset"] == "2025-12-31T22:00:00+00:00"
    assert [call.args[-1] for call in fetch.await_args_list] == ["month", "year"]
    await advance(hass, entry, clock, 60)
    assert hass.states.get(year).state == "unavailable"
    assert float(hass.states.get(today).state) == 2
    diag = await diagnostics(hass, entry)
    assert diag["status"] == "partial" and diag["pages"]["year"] == "http_403"
    assert diag["last_success"]["year"] == "2026-03-29T12:30:00+00:00"
    assert "private-runtime-id" not in json.dumps(diag)
    assert entry.runtime_data.last_update_success
    assert hass.states.async_all("climate")[0].state == "heat"
    await advance(hass, entry, clock, 60)
    assert hass.states.get(today).state == "unavailable"
    assert float(hass.states.get(year).state) == 250


async def test_report_only_backoff_empty_recovery_and_identity_change(
    hass, entry, client, fetch, clock
):
    device = await discover(hass, entry, client)
    fetch.side_effect = [RateLimited(7200), page(), page(reading("2026-03-30", 1.25))]
    await enable(hass, entry, "heating_today")
    entity = entity_id(hass, "heating_today")
    assert hass.states.get(entity).state == "unavailable"
    assert (await diagnostics(hass, entry))["waiting_for_daily_report"] is False
    assert hass.states.get(entity).attributes.get("waiting_for_daily_report") is not True
    await advance(hass, entry, clock, 60)
    assert fetch.await_count == 1
    await advance(hass, entry, clock, 60)
    assert hass.states.get(entity).state == "unknown"
    assert (await diagnostics(hass, entry))["status"] == "empty"
    assert hass.states.get(entity).attributes["waiting_for_daily_report"] is True
    device.raw["deviceInternalID"] = "replacement"
    entry.runtime_data.async_set_updated_data(client.devices)
    await settle(hass, entry)
    assert float(hass.states.get(entity).state) == 1.25
    assert fetch.await_args.args[1] == "replacement"
    device.raw["isAlive"] = False
    entry.runtime_data.async_set_updated_data(client.devices)
    assert hass.states.get(entity).state == "unavailable"
    assert not clock.timers
    device.raw["isAlive"] = True
    entry.runtime_data.async_set_updated_data(client.devices)
    await settle(hass, entry)
    assert float(hass.states.get(entity).state) == 1.25
    assert fetch.await_count == 3
    entry.runtime_data.async_set_updated_data({})
    assert hass.states.get(entity).state == "unavailable"
    assert not clock.timers


async def test_pending_daily_report_distinguishes_outage_and_missing_coverage(
    hass, entry, client, fetch, clock
):
    clock.now = clock.now.replace(hour=10)
    device = await discover(hass, entry, client)
    yesterday = page(reading("2026-03-28", 2))
    today = page(reading("2026-03-29", 1))
    fetch.side_effect = [yesterday, RuntimeHTTPError(403), today, yesterday]
    await enable(hass, entry, "heating_today")
    sensor = entity_id(hass, "heating_today")
    assert hass.states.get(sensor).attributes["waiting_for_daily_report"] is True
    device.raw["isAlive"] = False
    entry.runtime_data.async_set_updated_data(client.devices)
    assert hass.states.get(sensor).state == "unavailable"
    assert (await diagnostics(hass, entry))["pending_daily_sensors"] == []
    device.raw["isAlive"] = True
    entry.runtime_data.async_set_updated_data(client.devices)
    await settle(hass, entry)
    assert hass.states.get(sensor).attributes["waiting_for_daily_report"] is True
    assert fetch.await_count == 1
    await advance(hass, entry, clock, 60)
    assert hass.states.get(sensor).state == "unavailable"
    assert (await diagnostics(hass, entry))["waiting_for_daily_report"] is False
    await advance(hass, entry, clock, 60)
    assert float(hass.states.get(sensor).state) == 1
    await advance(hass, entry, clock, 60)
    assert hass.states.get(sensor).state == "unavailable"
    diag = await diagnostics(hass, entry)
    assert diag["waiting_for_daily_report"] is False
    assert diag["withheld_details"]["runtime_heating_today"]["reason"] == "lost_days"


async def test_location_changes_during_fetch_and_last_sensor_unload(
    hass, entry, client, fetch, clock
):
    device = await discover(hass, entry, client)
    device.location_time_zones = ("Pacific/Honolulu",)
    started, finish = asyncio.Event(), asyncio.Event()

    async def delayed(*args):
        started.set()
        await finish.wait()
        return page(reading("2026-03-30", 3))

    fetch.side_effect = delayed
    await enable(hass, entry, "heating_today", wait=False)
    await asyncio.wait_for(started.wait(), 2)
    device.location_time_zones = ("Invalid zone", "Pacific/Kiritimati")
    entry.runtime_data.async_set_updated_data(client.devices)
    finish.set()
    await settle(hass, entry)
    state = hass.states.get(entity_id(hass, "heating_today"))
    assert float(state.state) == 3
    assert state.attributes["time_zone"] == "Pacific/Kiritimati"
    assert fetch.await_count == 1
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert not clock.timers


async def test_unload_cancels_in_flight_report(hass, entry, client, fetch, clock):
    await discover(hass, entry, client)
    started = asyncio.Event()

    async def blocked(*args):
        started.set()
        await asyncio.Event().wait()

    fetch.side_effect = blocked
    await enable(hass, entry, "heating_today", wait=False)
    await asyncio.wait_for(started.wait(), 2)
    task = entry.runtime_data.runtime_reports["T6-test"]._task
    assert await hass.config_entries.async_unload(entry.entry_id)
    await asyncio.gather(task, return_exceptions=True)
    assert task.cancelled()
    assert not clock.timers


async def test_retry_after_suppresses_expired_year_and_uses_ha_timezone(
    hass, entry, client, fetch, clock
):
    device = await discover(hass, entry, client)
    device.location_time_zones = ("not/a/real/zone",)
    daily = page(reading("2026-03-29", 1.5))
    annual = page(
        reading("2026-01-01", 110), reading("2026-02-01", 0), reading("2026-03-01", 1.5)
    )
    fetch.side_effect = [daily, annual, RateLimited(7200)]
    await enable(hass, entry, "heating_year")
    entity = entity_id(hass, "heating_year")
    assert float(hass.states.get(entity).state) == 111.5
    assert hass.states.get(entity).attributes["time_zone"] == hass.config.time_zone
    assert hass.states.get(entity).attributes["time_zone_source"] == "home_assistant"
    await advance(hass, entry, clock, 60)
    assert hass.states.get(entity).state == "unavailable"
    assert fetch.await_count == 3
    assert (await diagnostics(hass, entry))["pages"]["year"] == "RateLimited"


async def test_correction_retains_reset_and_permission_errors_stay_local(
    hass, entry, client, fetch, clock
):
    clock.now = clock.now.replace(hour=10)
    await discover(hass, entry, client)
    fetch.side_effect = [
        page(reading("2026-03-29", 2)),
        page(reading("2026-03-29", 1.5)),
        RuntimeHTTPError(401),
        RuntimeHTTPError(404),
        RuntimeHTTPError(500),
    ]
    await enable(hass, entry, "heating_today")
    entity = entity_id(hass, "heating_today")
    reset = hass.states.get(entity).attributes["last_reset"]
    await advance(hass, entry, clock, 60)
    assert float(hass.states.get(entity).state) == 1.5
    assert hass.states.get(entity).attributes["last_reset"] == reset
    for reason in ("http_401", "http_404", "http_error"):
        await advance(hass, entry, clock, 60)
        assert hass.states.get(entity).state == "unavailable"
        diag = await diagnostics(hass, entry)
        assert diag["pages"]["month"] == reason
        assert diag["latest_report_date"] == "2026-03-29"
        assert "private-runtime-id" not in json.dumps(diag)
        assert not hass.config_entries.flow.async_progress()
        assert hass.states.async_all("climate")[0].state == "heat"


async def test_new_devices_default_enabled_and_legacy_migration_respects_user(
    hass, entry, client, fetch, clock
):
    await discover(hass, entry, client, auto_enable=True)
    await settle(hass, entry)
    assert (await diagnostics(hass, entry))["enabled_sensors"] == 7
    assert [call.args[-1] for call in fetch.await_args_list] == ["month", "year"]
    registry = er.async_get(hass)
    today = entity_id(hass, "heating_today")
    week = entity_id(hass, "heating_week")
    previous = entity_id(hass, "heating_previous_month")
    assert await hass.config_entries.async_unload(entry.entry_id)
    # Recreate the b1 registry, which lacked previous_month.
    registry.async_remove(previous)
    registry.async_update_entity(
        today, disabled_by=er.RegistryEntryDisabler.INTEGRATION
    )
    registry.async_update_entity(week, disabled_by=er.RegistryEntryDisabler.USER)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await settle(hass, entry)
    assert registry.async_get(today).disabled_by is None
    assert float(hass.states.get(today).state) == 2.5
    assert registry.async_get(week).disabled_by == er.RegistryEntryDisabler.USER
    assert (
        "runtime_heating_week"
        not in entry.runtime_data.runtime_reports["T6-test"].active
    )


async def test_preference_remains_respected_on_reload(
    hass, entry, client, fetch, clock
):
    await discover(hass, entry, client)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await settle(hass, entry)
    assert (await diagnostics(hass, entry))["status"] == "disabled"
    fetch.assert_not_awaited()


async def test_year_loss_empty_wrong_mode_reload_and_recovery(
    hass, entry, client, fetch, clock
):
    clock.now = clock.now.replace(hour=10)
    await discover(hass, entry, client)
    daily = page(reading("2026-03-29", 2))
    year = page(
        reading("2026-01-01", 120), reading("2026-02-01", 80), reading("2026-03-01", 50)
    )
    reduced = page(
        reading("2026-01-01", 119), reading("2026-02-01", 80), reading("2026-03-01", 50)
    )
    fetch.side_effect = [
        daily,
        year,
        daily,
        page(),
        daily,
        page(reading("2026-03-01", None, 10)),
        daily,
        page(reading("2026-03-01", 50)),
        daily,
        reduced,
    ]
    await enable(hass, entry, "heating_year", "heating_today")
    annual = entity_id(hass, "heating_year")
    assert float(hass.states.get(annual).state) == 250
    for _ in range(2):
        await advance(hass, entry, clock, 60)
        assert hass.states.get(annual).state == "unavailable"
        assert (await diagnostics(hass, entry))["withheld_totals"] == [
            "runtime_heating_year"
        ]
        assert float(hass.states.get(entity_id(hass, "heating_today")).state) == 2
    assert await hass.config_entries.async_reload(entry.entry_id)
    await settle(hass, entry)
    assert hass.states.get(annual).state == "unavailable"
    await advance(hass, entry, clock, 60)
    assert float(hass.states.get(annual).state) == 249
    assert (await diagnostics(hass, entry))["withheld_totals"] == []


async def test_rate_limit_expires_staggered_page_without_request(
    hass, entry, client, fetch, clock
):
    clock.now = clock.now.replace(hour=10)
    await discover(hass, entry, client)

    async def staggered(_client, _id, interval):
        if interval == "year":
            clock.now += timedelta(seconds=1)
            return page(*(reading(f"2026-0{m}-01", 10) for m in (1, 2, 3)))
        if fetch.await_count > 2:
            raise RateLimited(7200)
        return page(reading("2026-03-29", 2))

    fetch.side_effect = staggered
    await enable(hass, entry, "heating_year")
    annual = entity_id(hass, "heating_year")
    assert float(hass.states.get(annual).state) == 30
    clock.now -= timedelta(seconds=1)
    await advance(hass, entry, clock, 60)
    assert list(clock.timers.values()) == [clock.now + timedelta(seconds=1)]
    await advance(hass, entry, clock, 1)
    assert hass.states.get(annual).state == "unavailable"
    assert (await diagnostics(hass, entry))["pages"]["year"] == "RateLimited"
    assert fetch.await_count == 3
    assert list(clock.timers.values()) == [clock.now + timedelta(minutes=119)]


async def test_zone_change_keeps_cycle_after_reload_and_new_identity_clears_coverage(
    hass, entry, client, fetch, clock
):
    clock.now = clock.now.replace(hour=10)
    device = await discover(hass, entry, client)
    initial = page(reading("2026-03-28", 1), reading("2026-03-29", 2))
    changed = page(reading("2026-03-29", 2))
    fetch.side_effect = [initial, initial, changed, changed]
    await enable(hass, entry, "heating_month")
    entity = entity_id(hass, "heating_month")
    reset = hass.states.get(entity).attributes["last_reset"]
    device.location_time_zones = ("Europe/Berlin",)
    entry.runtime_data.async_set_updated_data(client.devices)
    await settle(hass, entry)
    assert hass.states.get(entity).attributes["last_reset"] == reset
    assert await hass.config_entries.async_reload(entry.entry_id)
    await settle(hass, entry)
    assert hass.states.get(entity).attributes["last_reset"] == reset
    await advance(hass, entry, clock, 60)
    assert hass.states.get(entity).state == "unavailable"
    device.raw["deviceInternalID"] = "replacement"
    entry.runtime_data.async_set_updated_data(client.devices)
    await settle(hass, entry)
    assert float(hass.states.get(entity).state) == 2


async def test_previous_month_january_partial_and_late_correction(
    hass, entry, client, fetch, clock
):
    clock.now = datetime(2026, 1, 1, 10, tzinfo=UTC)
    await discover(hass, entry, client, cooling=True)
    days = [reading(f"2025-12-{i:02d}", 1, 0) for i in range(1, 32)]
    fetch.side_effect = [
        page(*days[:-1]),
        page(*days),
        page(*days[:-1], reading("2025-12-31", 1.5, 0)),
    ]
    await enable(
        hass,
        entry,
        "heating_previous_month",
        "cooling_previous_month",
        "heating_yesterday",
        "heating_week",
    )
    entity = entity_id(hass, "heating_previous_month")
    partial = hass.states.get(entity)
    assert partial.state == "unknown"
    assert partial.attributes["reported_buckets"] == 30
    assert partial.attributes["expected_buckets"] == 31
    assert partial.attributes["period_start"] == "2025-12-01"
    assert partial.attributes["period_end"] == "2025-12-31"
    assert (await diagnostics(hass, entry))["status"] == "partial"
    await advance(hass, entry, clock, 60)
    assert float(hass.states.get(entity).state) == 31
    assert "state_class" not in hass.states.get(entity).attributes
    assert float(hass.states.get(entity_id(hass, "cooling_previous_month")).state) == 0
    await advance(hass, entry, clock, 60)
    assert float(hass.states.get(entity).state) == 31.5
    assert float(hass.states.get(entity_id(hass, "heating_yesterday")).state) == 1.5
    assert (
        hass.states.get(entity_id(hass, "heating_week")).attributes[
            "previous_week_hours"
        ]
        == 7
    )
    assert all(c.args[-1] == "month" for c in fetch.await_args_list)


async def test_completed_days_sent_to_history_once_per_fresh_month_page(
    hass, entry, client, fetch, clock
):
    await discover(hass, entry, client, cooling=True)
    fetch.return_value = page(reading("2026-03-28", 1, 0), reading("2026-03-29", 2, 1))
    with patch.object(
        runtime_sensor.RuntimeHistory, "async_sync", new_callable=AsyncMock
    ) as sync:
        await enable(hass, entry, "heating_previous_month", "cooling_year")
        sync.assert_awaited_once()
        report, day, zone, modes, _ = sync.await_args.args
        assert str(day) == "2026-03-29"
        assert str(zone) == "Europe/Bucharest"
        assert modes == {"heating", "cooling"}
        assert len(report.values["heating"]) == 2
        await advance(hass, entry, clock, 30)
        assert sync.await_count == 1
        await advance(hass, entry, clock, 30)
        assert sync.await_count == 2
        assert str(sync.await_args.args[1]) == "2026-03-30"


async def test_complete_daily_year_fallback_preserves_zero(
    hass, entry, client, fetch, clock
):
    clock.now = datetime(2026, 1, 2, 10, tzinfo=UTC)
    await discover(hass, entry, client)
    fetch.side_effect = [
        page(reading("2026-01-01", 0), reading("2026-01-02", 0)),
        page(),
    ]
    await enable(hass, entry, "heating_year")
    state = hass.states.get(entity_id(hass, "heating_year"))
    assert float(state.state) == 0
    assert state.attributes["coverage_complete"]
    assert state.attributes["source"] == "day"


async def test_first_year_after_upgrade_rejects_incomplete_months(
    hass, entry, client, fetch, clock
):
    """Beta 1 provided no persisted coverage to compare with the first reply."""
    clock.now = datetime(2026, 12, 3, 10, tzinfo=UTC)
    await discover(hass, entry, client)
    daily = page(reading("2026-12-03", 2))
    annual = [reading(f"2026-{month:02d}-01", 40) for month in range(1, 13)]
    fetch.side_effect = [daily, page(*annual[-2:]), daily, page(*annual)]
    await enable(hass, entry, "heating_year", "heating_today")
    entity = entity_id(hass, "heating_year")
    assert hass.states.get(entity).state == "unavailable"
    assert (await diagnostics(hass, entry))["withheld_totals"] == [
        "runtime_heating_year"
    ]
    detail = (await diagnostics(hass, entry))["withheld_details"][
        "runtime_heating_year"
    ]
    assert detail["reason"] == "incomplete_year"
    assert detail["incomplete_months"] == [f"2026-{m:02d}" for m in range(1, 11)]
    assert detail["reported_buckets"] == 2 and detail["expected_buckets"] == 12
    assert float(hass.states.get(entity_id(hass, "heating_today")).state) == 2
    await advance(hass, entry, clock, 60)
    assert float(hass.states.get(entity).state) == 480
    assert (await diagnostics(hass, entry))["withheld_details"] == {}


async def test_annual_loss_within_month_survives_reload_and_accepts_zero_correction(
    hass, entry, client, fetch, clock
):
    clock.now = clock.now.replace(hour=10)
    await discover(hass, entry, client)
    daily = page(reading("2026-03-29", 2))
    rows = [reading(f"2026-0{month}-01", 10) for month in (1, 2, 3)]
    fetch.side_effect = [
        daily,
        page(*rows, reading("2026-01-15", 25)),
        daily,
        page(*rows),
        daily,
        page(*rows, reading("2026-01-15", 0)),
    ]
    await enable(hass, entry, "heating_year")
    entity = entity_id(hass, "heating_year")
    assert float(hass.states.get(entity).state) == 55
    reset = hass.states.get(entity).attributes["last_reset"]
    assert await hass.config_entries.async_reload(entry.entry_id)
    await settle(hass, entry)
    assert hass.states.get(entity).state == "unavailable"
    detail = (await diagnostics(hass, entry))["withheld_details"][
        "runtime_heating_year"
    ]
    assert detail["reason"] == "lost_annual_points"
    assert detail["missing_dates"] == ["2026-01-15"]
    await advance(hass, entry, clock, 60)
    assert float(hass.states.get(entity).state) == 30
    assert hass.states.get(entity).attributes["last_reset"] == reset


async def test_zone_rollback_cannot_reopen_a_closed_statistics_period(
    hass, entry, client, fetch, clock
):
    clock.now = datetime(2026, 12, 31, 21, 30, tzinfo=UTC)
    device = await discover(hass, entry, client)
    daily = page(reading("2026-12-31", 2))
    annual = page(*(reading(f"2026-{m:02d}-01", 100) for m in range(1, 13)))
    january = page(reading("2027-01-01", 1))
    fetch.side_effect = [daily, annual, daily, annual, january, january]
    await enable(hass, entry, "heating_year", "heating_today")
    entity = entity_id(hass, "heating_year")
    assert float(hass.states.get(entity).state) == 1200
    await advance(hass, entry, clock, 30)
    # It is January in Bucharest, but falling back west would revisit December.
    device.location_time_zones = ("Europe/Berlin",)
    entry.runtime_data.async_set_updated_data(client.devices)
    await settle(hass, entry)
    assert hass.states.get(entity).state == "unavailable"
    assert hass.states.get(entity_id(hass, "heating_today")).state == "unavailable"
    detail = (await diagnostics(hass, entry))["withheld_details"][
        "runtime_heating_year"
    ]
    assert detail["reason"] == "calendar_rollback"
    assert detail["retained_start"] == "2027-01-01"
    assert await hass.config_entries.async_reload(entry.entry_id)
    await settle(hass, entry)
    assert hass.states.get(entity).state == "unavailable"
    await advance(hass, entry, clock, 60)
    assert float(hass.states.get(entity).state) == 1
    assert (
        hass.states.get(entity).attributes["last_reset"] == "2026-12-31T22:00:00+00:00"
    )


async def test_report_retry_deadline_survives_reload_and_expires(
    hass, entry, client, fetch, clock
):
    clock.now = clock.now.replace(hour=10)
    await discover(hass, entry, client)
    fetch.side_effect = [RateLimited(7200), page(reading("2026-03-29", 1))]
    await enable(hass, entry, "heating_today")
    assert fetch.await_count == 1
    await advance(hass, entry, clock, 1)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await settle(hass, entry)
    assert fetch.await_count == 1
    assert (await diagnostics(hass, entry))["pages"]["month"] == "RateLimited"
    assert "private-runtime-id" not in json.dumps(dict(entry.data))
    await advance(hass, entry, clock, 118)
    assert fetch.await_count == 1
    await advance(hass, entry, clock, 1)
    assert float(hass.states.get(entity_id(hass, "heating_today")).state) == 1
    assert fetch.await_count == 2


async def test_late_cooling_discovery_migrates_only_legacy_defaults(
    hass, entry, client, fetch, clock
):
    device = await discover(hass, entry, client, cooling=True, auto_enable=True)
    await settle(hass, entry)
    registry = er.async_get(hass)
    assert await hass.config_entries.async_unload(entry.entry_id)
    for mode in ("heating", "cooling"):
        registry.async_remove(entity_id(hass, mode + "_previous_month"))
    cool = entity_id(hass, "cooling_today")
    hidden = entity_id(hass, "cooling_week")
    registry.async_update_entity(cool, disabled_by=er.RegistryEntryDisabler.INTEGRATION)
    registry.async_update_entity(hidden, disabled_by=er.RegistryEntryDisabler.USER)
    device.thermostat["allowedModes"] = ["Heat", "Off"]
    assert await hass.config_entries.async_setup(entry.entry_id)
    await settle(hass, entry)
    assert entity_id(hass, "heating_previous_month")
    device.thermostat["allowedModes"] = ["Heat", "Cool", "Off"]
    entry.runtime_data.async_set_updated_data(client.devices)
    await settle(hass, entry)
    assert entity_id(hass, "cooling_previous_month")
    assert registry.async_get(cool).disabled_by is None
    assert registry.async_get(hidden).disabled_by == er.RegistryEntryDisabler.USER


@pytest.mark.parametrize("upgrade", [False, True])
async def test_explicit_off_only_retains_historical_reports_across_reload(
    hass, entry, client, fetch, clock, upgrade
):
    device = await discover(hass, entry, client, cooling=True)
    await enable(hass, entry, "heating_today", "cooling_today")
    entities = [entity_id(hass, mode + "_today") for mode in ("heating", "cooling")]
    expected = [hass.states.get(entity).state for entity in entities]
    assert all(value != "unavailable" for value in expected)
    device.thermostat["allowedModes"] = ["Off"]
    device.values["mode"] = "Off"
    entry.runtime_data.async_set_updated_data(client.devices)
    await settle(hass, entry)
    assert [hass.states.get(entity).state for entity in entities] == expected
    if upgrade:
        data = dict(entry.data)
        data.pop("runtime_modes")
        hass.config_entries.async_update_entry(entry, data=data)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await settle(hass, entry)
    assert [hass.states.get(entity).state for entity in entities] == expected
    device.thermostat["allowedModes"] = ["Heat", "Off"]
    entry.runtime_data.async_set_updated_data(client.devices)
    await settle(hass, entry)
    assert hass.states.get(entities[1]).state == "unavailable"
    device.thermostat["allowedModes"] = ["Off"]
    entry.runtime_data.async_set_updated_data(client.devices)
    await settle(hass, entry)
    assert hass.states.get(entities[1]).state == "unavailable"


async def test_omitted_modes_can_add_observed_runtime_until_explicit_change(
    hass, entry, client, fetch, clock
):
    device = await discover(hass, entry, client)
    assert entity_id(hass, "cooling_today") is None
    device.thermostat.pop("allowedModes", None)
    device.values["mode"] = "Cool"
    entry.runtime_data.async_set_updated_data(client.devices)
    await settle(hass, entry)
    device.values["mode"] = "Off"
    await enable(hass, entry, "heating_today", "cooling_today")
    cool = entity_id(hass, "cooling_today")
    assert float(hass.states.get(cool).state) == 0
    device.thermostat["allowedModes"] = ["Heat", "Off"]
    entry.runtime_data.async_set_updated_data(client.devices)
    await settle(hass, entry)
    assert hass.states.get(cool).state == "unavailable"


@pytest.mark.parametrize(
    ("stamp", "period", "expected"),
    [
        ("2026-01-01T00:00:00+00:00", "year", "2026-01-01"),
        ("2025-12-31T22:00:00+00:00", "month", "2026-01-01"),
        ("2026-01-04T22:00:00+00:00", "week", "2026-01-05"),
        ("2026-01-01T11:00:00+00:00", "today", None),
        ("2026-01-01T10:00:00+00:00", "today", None),
        ("2026-01-01T13:00:00+00:00", "today", "2026-01-02"),
        ("2026-01-02T00:00:00+00:00", "month", None),
    ],
)
def test_legacy_period_requires_unambiguous_local_midnight(stamp, period, expected):
    start = runtime_sensor._legacy_boundary(datetime.fromisoformat(stamp), period)
    assert (start.isoformat() if start else None) == expected
