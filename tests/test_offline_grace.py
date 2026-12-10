"""Pure protocol/cache tests for issue #19 (no HA runtime or cloud account)."""

from copy import deepcopy
from datetime import UTC, datetime
from unittest.mock import AsyncMock, Mock

import pytest
from dhw_fixtures import dhw_locations

from custom_components.resideo_native.protocol import CommandError, NativeClient
from custom_components.resideo_native.protocol.control import ControlTarget, ControlWrite
from custom_components.resideo_native.protocol.device import parse_locations
from custom_components.resideo_native.protocol.fan import FanTarget, FanWrite
from custom_components.resideo_native.protocol.offline_grace import OfflineGrace
from custom_components.resideo_native.protocol.schedule_target import ScheduleTarget, ScheduleWrite
from custom_components.resideo_native.protocol.profiles import ProfileWrite

HEAT = "T6-test"
WATER = "T6R-parent"


@pytest.fixture
def observations():
    devices = parse_locations(dhw_locations())
    devices[HEAT].raw["deviceInternalID"] = 111
    devices[WATER].raw["deviceInternalID"] = 222
    devices[WATER].hot_water.raw["deviceInternalID"] = 333
    return devices


@pytest.fixture
def cache():
    now = [100.0]
    grace = OfflineGrace(
        90, clock=lambda: now[0],
        wall_clock=lambda: datetime(2026, 12, 8, 12, tzinfo=UTC),
    )
    return grace, now


def test_disabled_keeps_no_state(observations):
    grace = OfflineGrace(0)
    grace.observe(observations)
    grace.fail("account_poll_failed")
    assert grace.cached(HEAT) is None
    assert grace.next_deadline() is None
    assert grace.attributes(HEAT, False, connected=False) == {}


def test_cold_start_offline_never_restores_a_snapshot(cache, observations):
    grace, _ = cache
    observations[HEAT].raw["isAlive"] = False
    grace.observe(observations)
    assert grace.cached(HEAT) is None
    assert not grace.fresh(HEAT)
    assert grace.fresh(WATER, True)


def test_independent_offline_states_keep_original_snapshot(cache, observations):
    grace, now = cache
    grace.observe(observations)
    original = observations[HEAT].setpoint("heat")
    observations[HEAT].raw["isAlive"] = False
    observations[HEAT].values["heatSetpoint"] = 32
    observations[HEAT].thermostat["operationStatus"]["mode"] = "EquipmentOff"
    grace.observe(observations)
    retained = grace.cached(HEAT)
    assert retained is not observations[HEAT]
    assert retained.setpoint("heat") == original
    assert retained.operation == "Heat"
    assert not observations[HEAT].online  # protocol remains truthful
    assert grace.fresh(WATER)
    assert grace.fresh(WATER, True)
    assert grace.next_deadline() == 190
    now[0] = 138
    attrs = grace.attributes(HEAT, False, connected=False)
    assert attrs["data_stale"] and not attrs["cloud_connected"]
    assert attrs["offline_duration_seconds"] == 38
    assert attrs["last_successful_update"] == "2026-12-08T12:00:00+00:00"
    assert attrs["offline_reason"] == "device_offline"


def test_repeated_failures_do_not_extend_deadline_or_resurrect(cache, observations):
    grace, now = cache
    grace.observe(observations)
    grace.fail("account_poll_failed")
    now[0] = 129
    grace.fail("rate_limited")
    observations[HEAT].raw["isAlive"] = False
    grace.observe(observations)
    assert grace.next_deadline() == 190
    now[0] = 189.999
    assert grace.cached(HEAT)
    now[0] = 190
    assert grace.cached(HEAT) is None
    assert not grace.fresh(HEAT)
    grace.observe(observations)
    grace.fail("account_poll_failed")
    assert grace.cached(HEAT) is None
    assert grace.cached(WATER)
    assert grace.next_deadline() == 280


def test_new_online_sample_renews_snapshot_and_only_then_new_deadline(cache, observations):
    grace, now = cache
    grace.observe(observations)
    grace.fail("account_poll_failed")
    now[0] = 139
    observations[HEAT].values["heatSetpoint"] = 77
    grace.observe(observations)
    assert grace.fresh(HEAT)
    assert grace.cached(HEAT) is None
    assert grace.next_deadline() is None
    now[0] = 145
    grace.fail("account_poll_failed")
    assert grace.next_deadline() == 235
    assert grace.cached(HEAT).setpoint("heat") == 25


def test_water_zone_independent_and_parent_offline(cache, observations):
    grace, now = cache
    grace.observe(observations)
    device = observations[WATER]
    device.hot_water.raw["isAlive"] = False
    device.hot_water.values["dhwState"] = "On"
    grace.observe(observations)
    assert grace.fresh(WATER)
    assert grace.cached(WATER, True).hot_water.state == "Off"
    assert grace.next_deadline() == 190
    now[0] = 130
    device.raw["isAlive"] = False
    grace.observe(observations)
    assert grace.cached(WATER) and grace.cached(WATER, True)
    now[0] = 190
    assert grace.cached(WATER, True) is None
    assert grace.cached(WATER) is not None
    assert grace.next_deadline() == 220


@pytest.mark.parametrize("change", ["location", "identity", "alias_conflict", "units", "model", "invalid_online_units"])
def test_removal_or_incompatible_identity_never_preserves_old_target(cache, observations, change):
    grace, _ = cache
    grace.observe(observations)
    device = observations[HEAT]
    device.raw["isAlive"] = False
    if change == "location":
        device.location_id = "other"
    elif change == "identity":
        device.raw["deviceInternalID"] = 444
    elif change == "alias_conflict":
        device.raw["deviceInternalId"] = 444
    elif change == "units":
        device.thermostat["units"] = "Fahrenheit"
    elif change == "model":
        device.raw.update(deviceType="FlyCatcher", deviceModel="FlyCatcher")
    else:
        device.raw["isAlive"] = True
        device.thermostat["units"] = "invalid"
    grace.observe(observations)
    assert grace.cached(HEAT) is None
    assert not grace.fresh(HEAT)
    assert grace.fresh(WATER)


@pytest.mark.parametrize("change", ["removed", "zone_id", "zone_internal"])
def test_zone_removal_or_replacement_invalidates_only_zone(cache, observations, change):
    grace, _ = cache
    grace.observe(observations)
    device = observations[WATER]
    device.hot_water.raw["isAlive"] = False
    if change == "removed":
        device.raw.pop("dhwZone")
    elif change == "zone_id":
        device.hot_water.raw["deviceId"] = "replacement"
    else:
        device.hot_water.raw["deviceInternalID"] = 444
    grace.observe(observations)
    assert grace.cached(WATER, True) is None
    assert grace.fresh(WATER)


def test_partial_offline_units_and_identity_omission_safe(cache, observations):
    grace, _ = cache
    grace.observe(observations)
    device = observations[HEAT]
    device.raw["isAlive"] = False
    device.raw.pop("deviceInternalID")
    device.raw.pop("thermostat")
    grace.observe(observations)
    assert grace.cached(HEAT).unit == "Celsius"
    device.raw["deviceInternalID"] = 777
    grace.observe(observations)
    assert grace.cached(HEAT) is None


def test_terminal_invalidation_and_new_instance_do_not_retain(cache, observations):
    grace, _ = cache
    grace.observe(observations)
    grace.fail("account_poll_failed")
    grace.clear()
    assert grace.cached(HEAT) is None
    assert grace.next_deadline() is None
    grace.fail("rate_limited")
    assert not grace.cached(HEAT)
    assert not OfflineGrace(90).cached(HEAT)


def test_superseded_device_is_not_fresh_grace_evidence(cache, observations):
    grace, _ = cache
    api = NativeClient(None, None)
    api.devices = observations
    grace.observe(observations)
    grace.fail("account_poll_failed")
    newer = deepcopy(observations[HEAT])
    newer.raw["isAlive"] = False
    api._command_observations[HEAT] = (1, newer)
    grace.observe(api.grace_observation_devices(observations),
                  blocked=api.grace_blocked_devices(observations))
    assert grace.cached(HEAT) is None
    assert not grace.fresh(HEAT)
    assert grace.fresh(WATER)


def _body(api, device, kind):
    if kind == "heat":
        return ControlWrite({"mode": "Heat"}, ControlTarget(device, "mode"))
    if kind == "dhw":
        return ControlWrite({}, ControlTarget(device, "water"))
    if kind == "fan":
        return FanWrite({"mode": "Auto"}, FanTarget(device.location_id, device.device_id, "Auto"), api.location_generation, api.auth.token, False)
    if kind == "schedule":
        return ScheduleWrite({}, ScheduleTarget(device, False))
    return ProfileWrite({}, ScheduleTarget(device, True), api, False)


@pytest.mark.parametrize("kind", ["heat", "dhw", "fan", "schedule", "profile"])
@pytest.mark.parametrize("fails_during_token", [True, False])
async def test_transport_gate_checks_before_and_after_authorization(observations, kind, fails_during_token):
    session = Mock()
    auth = Mock(token=object())
    api = NativeClient(session, auth)
    device = observations[WATER]
    api.devices = observations
    ready = fails_during_token
    checked = []

    def check(device_id, hot_water):
        checked.append((device_id, hot_water))
        if not ready:
            raise CommandError("Resideo connectivity is not confirmed")

    async def token():
        nonlocal ready
        ready = False
        return "token"

    api.check_write_ready = check
    auth.access_token = AsyncMock(side_effect=token)
    # Other target/encoding guards are covered by the native protocol suite;
    # isolate the additional gate at the actual HTTP dispatch boundary.
    api._check_control = Mock()
    api._check_fan_target = Mock()
    api._current_schedule_device = Mock()
    with pytest.raises(CommandError, match="connectivity"):
        await api._request("PUT", "api/test", _body(api, device, kind))
    assert checked == [(WATER, kind in ("dhw", "profile"))] * (2 if fails_during_token else 1)
    assert auth.access_token.await_count == int(fails_during_token)
    session.request.assert_not_called()
