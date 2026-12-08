"""Regression tests for match age, per-target locks and removal barriers."""

import asyncio
from collections import defaultdict
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from custom_components.resideo_native.profile_manager import (
    MATCH_MAX_AGE_SECONDS, ProfileManager,
)
from custom_components.resideo_native.profiles import (
    ProfileError, async_get_profiles, async_remove_profiles,
)
from custom_components.resideo_native.protocol import CannotConnect, RateLimited
from custom_components.resideo_native.protocol.device import parse_locations
from dhw_fixtures import dhw_locations
from test_schedules import raw  # noqa: F401
from custom_components.resideo_native.protocol import NativeClient

DEVICE = "T6R-parent"


@pytest.fixture
async def profile_env(hass, raw):
    client = NativeClient(None, None)
    client.devices = parse_locations(dhw_locations())
    live = {False: deepcopy(raw), True: {"timedSchedule": {"days": [{
        "day": "Monday", "periods": [
            {"startTime": "07:00:00", "dhwState": "On"},
            {"startTime": "08:00:00", "dhwState": "Off"},
        ]}]}}}
    writes = []

    async def request(method, path, body=None):
        water = "/dhw/" in path.lower()
        if method == "PUT":
            live[water] = deepcopy(dict(body))
            writes.append(water)
            return None
        return deepcopy(live[water])

    client._request = request
    coordinator = SimpleNamespace(
        client=client, data=client.devices, active=True, last_update_success=True,
        schedule_locks=defaultdict(asyncio.Lock), initial_mode_reads={}, ensure_active=Mock(),
        ensure_command_ready=Mock(),
        async_update_listeners=Mock(), async_request_refresh=AsyncMock(),
        async_note_schedule=Mock(), request_reauth=Mock(),
    )
    store = await async_get_profiles(hass, "target-test")
    manager = ProfileManager(coordinator, store)
    for water in (False, True):
        result = await client.get_schedule(DEVICE, hot_water=water)
        await manager.manage(DEVICE, water, "create", new_name="Normal", expected_revision=result["revision"])
    return manager, live, writes


async def test_expired_and_ambiguous_match_never_report_old_profile(profile_env):
    manager, live, _ = profile_env
    key = DEVICE, False
    assert manager.current(*key) == "Normal"
    manager._last_read[key] -= MATCH_MAX_AGE_SECONDS + 1
    assert manager.current(*key) is None
    live[False]["timedSchedule"]["days"][0]["periods"][0]["heatSetPoint"] = 68
    await manager.poll()
    assert manager.current(*key) == "Custom"
    manager.observe(*key, {"profile_fingerprint": None})
    assert manager.current(*key) is None
    assert manager.diagnostics(*key)["match_status"] == "unknown"


@pytest.mark.parametrize("failure", [CannotConnect("offline"), RateLimited(120)])
async def test_failed_observation_never_keeps_stale_match(profile_env, failure, monkeypatch):
    manager, _, writes = profile_env
    manager._last_read[(DEVICE, False)] -= MATCH_MAX_AGE_SECONDS + 1
    monkeypatch.setattr(manager.coordinator.client, "get_schedule", AsyncMock(side_effect=failure))
    await manager.poll()
    assert manager.current(DEVICE, False) is None
    assert not writes


async def test_other_target_local_operations_do_not_wait_for_cloud(profile_env, monkeypatch):
    manager, _, writes = profile_env
    c = manager.coordinator
    started, release = asyncio.Event(), asyncio.Event()
    native = c.client.apply_schedule_profile
    async def blocked(*args, **kwargs):
        started.set()
        await release.wait()
        return await native(*args, **kwargs)
    monkeypatch.setattr(c.client, "apply_schedule_profile", blocked)
    heat_version = manager.store.get(DEVICE, False, "Normal")["revision"]
    water_version = manager.store.get(DEVICE, True, "Normal")["revision"]
    applying = asyncio.create_task(manager.apply(DEVICE, False, "Normal"))
    deleting = None
    try:
        await asyncio.wait_for(started.wait(), 2)
        deleting = asyncio.create_task(manager.manage(DEVICE, False, "delete", profile="Normal", version=heat_version))
        await asyncio.sleep(0)
        assert not deleting.done()
        result = await asyncio.wait_for(manager.manage(DEVICE, True, "rename", profile="Normal", version=water_version, new_name="Weekend"), 2)
        assert result["profiles"]["active"] == "Weekend"
        assert not deleting.done()
    finally:
        release.set()
        await applying
        if deleting is not None:
            await deleting
    assert not writes  # Matching profile skipped, and all other operations local.
    assert not manager.options(DEVICE, False)
    assert manager.options(DEVICE, True) == ["Weekend"]


async def test_poll_skips_busy_target_and_checks_other(profile_env):
    manager, _, _ = profile_env
    c = manager.coordinator
    for key in manager._last_read:
        manager._last_read[key] -= MATCH_MAX_AGE_SECONDS + 1
    async with c.schedule_locks[DEVICE, False]:
        await asyncio.wait_for(manager.poll(), 2)
        assert manager.current(DEVICE, False) is None
        assert manager.current(DEVICE, True) == "Normal"


async def test_permanent_removal_waits_for_inflight_target_and_rejects_new(hass):
    store = await async_get_profiles(hass, "remove-test")
    await store.save("t", False, "Normal", {})
    async with store.target_operation("t", False):
        removing = asyncio.create_task(async_remove_profiles(hass, "remove-test"))
        await asyncio.sleep(0)
        assert not removing.done()
        with pytest.raises(ProfileError, match="removed"):
            async with store.target_operation("u", False):
                pytest.fail("A removal must not admit another target")
    await removing
    with pytest.raises(ProfileError):
        await store.save("t", False, "Another", {})


async def test_status_only_success_cannot_refresh_an_old_profile_match(profile_env):
    manager, _, _ = profile_env
    key = DEVICE, False
    assert manager.current(*key) == "Normal"
    previous = manager._observed[key]
    manager.observe(*key, {
        "verification_status": "verified",
        "verification_scope": "native_schedule_status",
        "schedule_content_refreshed": False,
        "profile_fingerprint": previous,
    })
    assert manager.current(*key) is None
    await manager.poll()
    assert manager.current(*key) == "Normal"
    manager.coordinator.last_update_success = False
    assert manager.current(*key) is None


async def test_profile_lifecycle_with_reconstructed_store(hass, profile_env):
    """Exercise the full manager path and reload saved data through the Store boundary."""
    from custom_components.resideo_native.const import DOMAIN

    manager, live, writes = profile_env
    c = manager.coordinator
    key = DEVICE, False
    old = manager.store.get(*key, "Normal")
    await manager.manage(*key, "duplicate", profile="Normal", version=old["revision"], new_name="Copy")
    copied = manager.store.get(*key, "Copy")
    await manager.manage(*key, "rename", profile="Copy", version=copied["revision"], new_name="Cold weather")
    renamed = manager.store.get(*key, "Cold weather")
    fields = {"profile": "Cold weather", "version": renamed["revision"]}
    preview = (await manager.manage(*key, "get", **fields))["schedule"]
    await manager.manage(*key, "update", **fields, expected_revision=preview["revision"], days={
        "Monday": [{"time": "06:30", "source_time": "06:30", "temperature": 21},
                   {"time": "22:30", "source_time": "22:30", "temperature": 16}]
    })
    assert not writes
    assert manager.current(*key) == "Normal"
    updated = manager.store.get(*key, "Cold weather")
    assert updated["revision"] != renamed["revision"]
    assert await async_get_profiles(hass, "target-test") is manager.store
    # Drop only the cached repository object, not its persistent data.
    del hass.data[DOMAIN]["profile_stores"]["target-test"]
    reopened = await async_get_profiles(hass, "target-test")
    assert reopened is not manager.store
    assert reopened.get(*key, "Cold weather") == updated
    manager = ProfileManager(c, reopened)
    result = await manager.apply(*key, "Cold weather")
    assert result["verification_status"] == "verified"
    assert manager.current(*key) == "Cold weather"
    assert writes == [False]
    assert live[False]["timedSchedule"]["days"][0]["periods"][0]["heatSetPoint"] == pytest.approx(69.8)
    assert (await manager.apply(*key, "cold WEATHER"))["write_skipped"]
    assert writes == [False]
    await manager.manage(*key, "delete", profile="Cold weather", version=updated["revision"])
    assert manager.options(*key) == ["Normal"]
    assert manager.options(DEVICE, True) == ["Normal"]
    assert writes == [False]


async def test_profile_waiting_for_target_lock_rechecks_connectivity(profile_env):
    """A cached UI selection cannot authorize a profile after a lock wait."""
    from homeassistant.exceptions import HomeAssistantError

    manager, _, writes = profile_env
    c = manager.coordinator
    key = DEVICE, False
    async with c.schedule_locks[key]:
        task = asyncio.create_task(manager.apply(*key, "Normal"))
        await asyncio.sleep(0)
        c.ensure_command_ready.side_effect = HomeAssistantError("Connectivity not confirmed")
    with pytest.raises(HomeAssistantError, match="Connectivity not confirmed"):
        await task
    assert not writes


async def test_profile_poll_defers_only_heating_with_initial_switch_read(profile_env):
    manager, _, writes = profile_env
    c = manager.coordinator
    for key in manager._last_read:
        manager._last_read[key] -= MATCH_MAX_AGE_SECONDS + 1
    c.initial_mode_reads[DEVICE] = object()
    await manager.poll()
    assert manager.current(DEVICE, False) is None
    assert manager.current(DEVICE, True) == "Normal"
    c.initial_mode_reads.clear()
    await manager.poll()
    assert manager.current(DEVICE, False) == "Normal"
    assert not writes
