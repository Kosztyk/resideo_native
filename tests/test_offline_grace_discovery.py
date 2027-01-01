"""Issue #19 follow-up: HTTP 200 partial discovery and HTTP 408 reads."""

import json
from copy import deepcopy
from datetime import UTC, datetime
from unittest.mock import AsyncMock, Mock

import pytest
from dhw_fixtures import dhw_locations

from custom_components.resideo_native.protocol import (
    CannotConnect,
    CommandError,
    NativeClient,
)
from custom_components.resideo_native.protocol.device import (
    DiscoveryEvidence,
    parse_locations,
)
from custom_components.resideo_native.protocol.offline_grace import OfflineGrace

UP = "T6-test"
DOWN = "T6R-parent"


def response(status, body=None):
    res = AsyncMock(status=status, headers={})
    res.__aenter__.return_value = res
    res.text.return_value = json.dumps(body)
    return res


@pytest.fixture
def scenario():
    payload = dhw_locations()
    payload[0]["devices"][1]["deviceInternalID"] = 111
    payload[0]["devices"][2]["deviceInternalID"] = 222
    payload[0]["devices"][2]["dhwZone"]["deviceInternalID"] = 333
    client = NativeClient(Mock(), Mock())
    client.auth.access_token = AsyncMock(return_value="secret-token")
    client._initialized = True
    clock = [100.0]
    client.poll_clock = lambda: clock[0]
    grace = OfflineGrace(120, clock=client.poll_clock,
                         wall_clock=lambda: datetime(2026, 12, 8, 15, 53, tzinfo=UTC))
    return client, grace, clock, payload


async def poll(client, grace, payload):
    client.session.request.return_value = response(200, deepcopy(payload))
    devices = await client.update()
    grace.observe(client.grace_observation_devices(devices),
                  evidence=client.discovery_evidence, blocked=client.grace_blocked_devices(devices))
    return devices


@pytest.mark.parametrize("change,reason,present", [
    ("missing", "device_missing_from_poll", False),
    ("missing_class", "incomplete_device_data", False),
    ("missing_thermostat", "incomplete_device_data", False),
    ("offline_missing_thermostat", "incomplete_device_data", False),
    ("missing_units", "temperature_units_missing", True),
    ("null_units", "temperature_units_missing", True),
    ("offline", "device_offline", True),
])
async def test_reported_one_poll_gap_preserves_only_display(scenario, change, reason, present):
    client, grace, clock, payload = scenario
    original = deepcopy(payload)
    await poll(client, grace, payload)
    before = grace.attributes(UP, False, connected=True)
    clock[0] = 136
    raw = payload[0]["devices"][1]
    if change == "missing":
        payload[0]["devices"].pop(1)
    elif change == "missing_class":
        raw.pop("deviceClass")
    elif change in ("missing_thermostat", "offline_missing_thermostat"):
        raw.pop("thermostat")
        if change.startswith("offline"):
            raw["isAlive"] = False
    elif change == "missing_units":
        raw["thermostat"].pop("units")
    elif change == "null_units":
        raw["thermostat"]["units"] = None
    elif change == "offline":
        raw["isAlive"] = False
    devices = await poll(client, grace, payload)
    assert (UP in devices) is present
    assert client.devices is devices  # no cache merged into live data
    assert grace.cached(UP).setpoint("heat") == 22
    assert not grace.fresh(UP)
    assert grace.fresh(DOWN) and grace.fresh(DOWN, True)
    attrs = grace.attributes(UP, False, connected=False)
    assert attrs["offline_reason"] == reason
    assert attrs["data_stale"] and not attrs["cloud_connected"]
    assert attrs["availability_target_slot"] == before["availability_target_slot"]
    assert grace.next_deadline() == 256
    # The actual native write gate must reject this target even if raw units
    # were omitted but other command fields survived.
    def ready(device_id, hot_water):
        if not grace.fresh(device_id, hot_water):
            raise CommandError("connectivity unconfirmed")
    client.check_write_ready = ready
    calls = client.session.request.call_count
    with pytest.raises(CommandError):
        await client.set_mode(UP, "Off")
    assert client.session.request.call_count == calls
    clock[0] = 167.284
    assert await poll(client, grace, original)
    assert grace.fresh(UP) and grace.cached(UP) is None
    assert grace.next_deadline() is None
    events = grace.diagnostics()["recent_transitions"]
    assert [row["event"] for row in events] == ["grace_started", "recovered"]
    assert all(row["target_slot"] == before["availability_target_slot"] for row in events)


@pytest.mark.parametrize("change", ["location", "internal", "internal_alias", "class", "model", "units", "malformed_units", "duplicate", "device_alias", "malformed_record"])
async def test_explicit_conflict_cannot_be_reinterpreted_as_missing(scenario, change):
    client, grace, _, payload = scenario
    await poll(client, grace, payload)
    raw = payload[0]["devices"][1]
    # Most cases are filtered out by the legacy parser, but explicit identity
    # evidence must still invalidate the cache instead of looking absent.
    if change == "location":
        payload[0]["devices"].remove(raw)
        payload.append({"locationID": 999, "devices": [raw]})
        raw.pop("thermostat")
    elif change == "internal":
        raw.pop("thermostat")
        raw["deviceInternalID"] = 999
    elif change == "internal_alias":
        raw.pop("thermostat")
        raw["deviceInternalId"] = 999
    elif change == "class":
        raw["deviceClass"] = "LeakDetector"
    elif change == "model":
        raw.pop("thermostat")
        raw["deviceModel"] = "FlyCatcher"
    elif change == "units":
        raw.pop("deviceClass")
        raw["thermostat"]["units"] = "Fahrenheit"
    elif change == "malformed_units":
        raw["thermostat"]["units"] = "unsupported"
    elif change == "duplicate":
        duplicate = deepcopy(raw)
        duplicate.pop("thermostat")
        payload[0]["devices"].append(duplicate)
    elif change == "device_alias":
        raw["deviceId"] = "other"
    elif change == "malformed_record":
        raw["thermostat"] = "invalid"
    await poll(client, grace, payload)
    assert not grace.cached(UP) and not grace.fresh(UP)
    assert grace.fresh(DOWN) and grace.fresh(DOWN, True)
    assert grace.diagnostics()["recent_transitions"][-1]["event"] == "invalidated"


async def test_mixed_omission_failures_expire_once_and_never_resurrect(scenario):
    client, grace, clock, payload = scenario
    original = deepcopy(payload)
    await poll(client, grace, payload)
    payload[0]["devices"].pop(1)
    await poll(client, grace, payload)
    assert grace.next_deadline() == 220
    clock[0] = 130
    grace.fail("account_poll_failed")
    assert grace.next_deadline() == 220
    clock[0] = 160
    await poll(client, grace, payload)
    assert grace.next_deadline() == 220
    clock[0] = 220
    grace.expire()
    assert not grace.cached(UP) and UP not in grace.device_ids()
    clock[0] = 230
    await poll(client, grace, payload)
    assert not grace.cached(UP) and grace.next_deadline() is None
    grace.fail("account_poll_failed")
    assert not grace.cached(UP)
    await poll(client, grace, original)
    assert grace.fresh(UP)
    assert grace.diagnostics()["counts"]["grace_expired"] == 1


async def test_missing_parent_retains_dhw_but_explicit_zone_replacement_invalidates(scenario):
    client, grace, _, payload = scenario
    original = deepcopy(payload)
    await poll(client, grace, payload)
    payload[0]["devices"].pop(2)
    await poll(client, grace, payload)
    assert grace.cached(DOWN) and grace.cached(DOWN, True)
    payload = deepcopy(original)
    raw = payload[0]["devices"][2]
    raw.pop("thermostat")
    raw["dhwZone"]["deviceId"] = "replacement"
    await poll(client, grace, payload)
    assert grace.cached(DOWN) and not grace.cached(DOWN, True)
    assert not grace.fresh(DOWN, True)
    assert grace.fresh(UP)


async def test_new_identity_evidence_pinned_through_incomplete_observations(scenario):
    client, grace, _, payload = scenario
    raw = payload[0]["devices"][1]
    raw.pop("deviceInternalID")
    await poll(client, grace, payload)
    raw.pop("thermostat")
    raw["deviceInternalID"] = 111
    await poll(client, grace, payload)
    assert grace.cached(UP)
    raw.pop("deviceInternalID")
    await poll(client, grace, payload)
    assert grace.cached(UP)
    raw["deviceInternalID"] = 999
    await poll(client, grace, payload)
    assert not grace.cached(UP)


async def test_schedule_408_does_not_change_live_discovery_or_grace(scenario):
    client, grace, _, payload = scenario
    devices = await poll(client, grace, payload)
    before = deepcopy(devices[UP].raw)
    client.session.request.return_value = response(408, {"private": "body"})
    calls = client.session.request.call_count
    with pytest.raises(CannotConnect, match="HTTP 408"):
        await client.get_schedule(UP)
    assert client.session.request.call_count == calls + 1
    assert client.devices[UP].raw == before and grace.fresh(UP)
    assert not grace.diagnostics()["recent_transitions"]
    assert client.telemetry.snapshot()["events"]["http_read_timeout"] == 1
    await poll(client, grace, payload)
    assert grace.fresh(UP) and grace.fresh(DOWN)


async def test_locations_408_is_transient_but_write_408_is_not_replayed(scenario):
    client, grace, _, payload = scenario
    await poll(client, grace, payload)
    client.session.request.return_value = response(408, {})
    with pytest.raises(CannotConnect, match="HTTP 408"):
        await client.update()
    grace.fail("account_poll_failed")
    assert grace.cached(UP) and grace.cached(DOWN, True)
    calls = client.session.request.call_count
    with pytest.raises(CommandError, match="HTTP 408"):
        await client._request("PUT", "api/test", {})
    assert client.session.request.call_count == calls + 1


async def test_blocked_targets_not_cached_as_omissions(scenario):
    client, grace, _, payload = scenario
    devices = await poll(client, grace, payload)
    client._command_observations[UP] = (client.location_generation + 1, None)
    grace.observe(client.grace_observation_devices(devices), blocked=client.grace_blocked_devices(devices))
    assert not grace.cached(UP) and not grace.fresh(UP)
    assert grace.fresh(DOWN)


def test_diagnostic_history_bounded_and_no_identifiers(scenario, caplog):
    _, grace, clock, payload = scenario
    caplog.set_level("DEBUG", logger="custom_components.resideo_native.protocol.offline_grace")
    for _ in range(45):
        grace.observe(parse_locations(deepcopy(payload)))
        clock[0] += 1
        grace.observe({})
        clock[0] += 1
    diag = grace.diagnostics()
    assert len(diag["recent_transitions"]) == 32
    assert diag["counts"]["grace_started"] == 45 * 3
    assert all(not grace.fresh(key) for key in (UP, DOWN))
    serialized = json.dumps(diag) + caplog.text
    for secret in (UP, DOWN, "DHW-zone-not-the-command-address", "Test thermostat", "secret-token"):
        assert secret not in serialized
    grace.clear()
    assert not grace.diagnostics()["targets"]


def test_filtered_evidence_does_not_change_default_parser_acceptance():
    payload = dhw_locations()
    payload[0]["devices"][1].pop("thermostat")
    evidence = DiscoveryEvidence()
    assert parse_locations(payload).keys() == parse_locations(payload, evidence=evidence).keys()
    assert UP in evidence.rejected
    assert UP not in parse_locations(payload, evidence=evidence)


async def test_same_physical_id_at_new_cloud_address_invalidates_old_snapshot(scenario):
    client, grace, _, payload = scenario
    await poll(client, grace, payload)
    payload[0]["devices"][1]["deviceID"] = "new-address"
    await poll(client, grace, payload)
    assert not grace.cached(UP) and not grace.fresh(UP)
    assert grace.fresh("new-address") and grace.fresh(DOWN)


async def test_explicit_rejected_command_target_is_not_grace_eligible(scenario):
    client, grace, _, payload = scenario
    devices = await poll(client, grace, payload)
    # A targeted read can return other devices, not the requested one.
    client.note_location_read(client.begin_location_read(), {DOWN: devices[DOWN]}, rejected=UP)
    assert UP in client.grace_blocked_devices(devices)
    grace.observe(client.grace_observation_devices(devices), blocked=client.grace_blocked_devices(devices))
    assert not grace.cached(UP) and not grace.fresh(UP)
    assert grace.fresh(DOWN)


async def test_retained_poll_data_is_not_fresh_when_newer_read_matches_previous_snapshot(scenario):
    client, grace, _, payload = scenario
    devices = await poll(client, grace, payload)
    previous = deepcopy(devices[UP])
    payload[0]["devices"].pop(1)
    async def get_locations(method, path, *, poll=None):
        # Simulate a newer targeted read completing before this delayed full poll.
        client.note_location_read(client.begin_location_read(), {UP: previous})
        return deepcopy(payload)
    client._request = get_locations
    data = await client.update()
    assert UP in data  # compatibility snapshot kept by native discovery
    assert UP in client.grace_blocked_devices(data)
    grace.observe(client.grace_observation_devices(data), evidence=client.discovery_evidence,
                  blocked=client.grace_blocked_devices(data))
    assert not grace.fresh(UP) and not grace.cached(UP)
    assert grace.fresh(DOWN)


async def test_missing_during_disabled_grace_and_cold_start(scenario):
    client, _, _, payload = scenario
    original = deepcopy(payload)
    payload[0]["devices"].pop(1)
    grace = OfflineGrace(120)
    await poll(client, grace, payload)
    assert not grace.cached(UP) and not grace.fresh(UP)
    disabled = OfflineGrace(0)
    await poll(client, disabled, original)
    await poll(client, disabled, payload)
    assert not disabled.cached(UP) and not disabled.diagnostics()["targets"]


@pytest.mark.parametrize("change,reason", [
    ("missing_alive", "connectivity_unconfirmed"),
    ("null_alive", "connectivity_unconfirmed"),
    ("string_alive", "connectivity_unconfirmed"),
    ("numeric_alive", "connectivity_unconfirmed"),
    ("missing_values", "incomplete_device_data"),
    ("null_values", "incomplete_device_data"),
    ("empty_values", "incomplete_device_data"),
    ("malformed_values", "incomplete_device_data"),
    ("missing_mode", "incomplete_device_data"),
    ("missing_setpoint", "incomplete_device_data"),
])
async def test_apk_partial_heating_observations_do_not_poison_grace(scenario,change,reason):
    client,grace,clock,payload=scenario
    original=deepcopy(payload)
    await poll(client,grace,payload)
    raw=payload[0]["devices"][1]; t=raw["thermostat"]
    if change=="missing_alive": raw.pop("isAlive")
    elif change=="null_alive": raw["isAlive"]=None
    elif change=="string_alive": raw["isAlive"]="false"
    elif change=="numeric_alive": raw["isAlive"]=1
    elif change=="missing_values": t.pop("changeableValues")
    elif change=="null_values": t["changeableValues"]=None
    elif change=="empty_values": t["changeableValues"]={}
    elif change=="malformed_values": t["changeableValues"]=["bad"]
    elif change=="missing_mode": t["changeableValues"].pop("mode")
    elif change=="missing_setpoint": t["changeableValues"].pop("heatSetpoint")
    clock[0]=131
    devices=await poll(client,grace,payload)
    assert devices[UP].heating_observation_reason==reason
    assert not grace.fresh(UP) and grace.cached(UP).setpoint("heat")==22
    assert grace.attributes(UP,False,connected=False)["offline_reason"]==reason
    assert grace.fresh(DOWN) and grace.fresh(DOWN,True)
    deadline=grace.next_deadline()
    count=client.session.request.call_count
    with pytest.raises(CommandError):
        await client.set_mode(UP,"Off")
    assert client.session.request.call_count==count
    clock[0]=161
    await poll(client,grace,payload)
    assert grace.next_deadline()==deadline
    clock[0]=190
    await poll(client,grace,original)
    assert grace.fresh(UP) and not grace.cached(UP)


async def test_missing_parent_heating_values_do_not_hide_independent_water(scenario):
    client, grace, _, payload = scenario
    await poll(client,grace,payload)
    payload[0]["devices"][2]["thermostat"]["changeableValues"]=None
    await poll(client,grace,payload)
    assert grace.cached(DOWN) and not grace.fresh(DOWN)
    assert grace.fresh(DOWN,True) and not grace.cached(DOWN,True)
    assert grace.fresh(UP)


@pytest.mark.parametrize("value",[None,False,"true","false",0,1])
async def test_unconfirmed_connectivity_never_seeds_cold_start_cache(scenario,value):
    client, grace, _, payload = scenario
    payload[0]["devices"][1]["isAlive"]=value
    data=await poll(client,grace,payload)
    assert not data[UP].online and not grace.fresh(UP) and not grace.cached(UP)
    assert grace.fresh(DOWN)


@pytest.mark.parametrize("old_state", ["offline", "incomplete", "omitted"])
async def test_readdressed_parent_invalidates_old_display(scenario, old_state):
    client, grace, _, payload = scenario
    await poll(client, grace, payload)
    rows = payload[0]["devices"]
    old = rows[2]
    new = deepcopy(old)
    new["deviceID"] = "new-parent"
    rows.append(new)
    if old_state == "offline":
        old["isAlive"] = False
    elif old_state == "incomplete":
        old.pop("isAlive")
    else:
        rows.remove(old)

    await poll(client, grace, payload)
    for water in (False, True):
        assert grace.fresh("new-parent", water)
        assert not grace.fresh(DOWN, water)
        assert grace.cached(DOWN, water) is None
    assert grace.fresh(UP)
    assert grace.next_deadline() is None


async def test_zone_connectivity_only_inherits_when_omitted(scenario):
    client, grace, _, payload = scenario
    zone = payload[0]["devices"][2]["dhwZone"]
    assert "isAlive" not in zone
    await poll(client, grace, payload)
    assert grace.fresh(DOWN, True)
    for invalid in ("false", None, 0, 1):
        zone["isAlive"] = invalid
        await poll(client, grace, payload)
        assert grace.fresh(DOWN)
        assert not grace.fresh(DOWN, True)
        assert grace.cached(DOWN, True) is not None
    zone["isAlive"] = True
    await poll(client, grace, payload)
    assert grace.fresh(DOWN, True)
    assert grace.cached(DOWN, True) is None
