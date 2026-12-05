"""Exercise persistent profiles through the Home Assistant storage API."""

import asyncio
import json
from pathlib import Path

import pytest
from homeassistant.helpers.storage import Store

from custom_components.resideo_native.profiles import (
    ProfileError,
    async_get_profiles,
    async_remove_profiles,
)

# Keep real disk methods before the HA harness replaces them for most tests.
_REAL_STORE = {
    name: getattr(Store, name)
    for name in ("_async_load", "_async_write_data", "async_remove")
}


async def test_private_disk_round_trip_and_entry_removal(hass, tmp_path, monkeypatch):
    with monkeypatch.context() as isolated:
        await _real_roundtrip(hass, tmp_path, isolated)


async def _real_roundtrip(hass, tmp_path, monkeypatch):
    for name, method in _REAL_STORE.items():
        monkeypatch.setattr(Store, name, method)
    monkeypatch.setattr(hass.config, "config_dir", str(tmp_path))
    store = await async_get_profiles(hass, "one")
    value = {"days": [{"temperature": 69.0, "priority": {"selectedRooms": [5]}}]}
    first = await store.save("t", False, "  Cold weather ", value)
    value["days"].clear()
    path = Path(store._store.path)
    assert path.stat().st_mode & 0o077 == 0
    assert json.loads(path.read_text())["version"] == 1
    assert await async_get_profiles(hass, "one") is store
    hass.data["resideo_native"].pop("profile_stores")
    restarted = await async_get_profiles(hass, "one")
    assert restarted.get("t", False, "COLD WEATHER", first["revision"]) == first
    assert first["snapshot"]["days"][0]["priority"]["selectedRooms"] == [5]
    await async_remove_profiles(hass, "one")
    assert not path.exists()
    with pytest.raises(ProfileError):
        await restarted.save("t", False, "Old callback", {})
    assert not path.exists()


async def test_target_and_account_isolation(hass):
    a, same, b = await asyncio.gather(
        async_get_profiles(hass, "one"),
        async_get_profiles(hass, "one"),
        async_get_profiles(hass, "two"),
    )
    assert a is same
    for index, (store, device, water) in enumerate(
        [(a, "t", False), (a, "t", True), (a, "u", False), (b, "t", False)]
    ):
        await store.save(device, water, "Normal", {"value": index})
    assert a.get("t", False, "Normal")["snapshot"]["value"] == 0
    assert a.get("t", True, "Normal")["snapshot"]["value"] == 1
    assert a.get("u", False, "Normal")["snapshot"]["value"] == 2
    await async_remove_profiles(hass, "one")
    assert b.get("t", False, "Normal")["snapshot"]["value"] == 3
    assert (await async_get_profiles(hass, "one")).list("t", False) == []


@pytest.mark.parametrize(
    "name", ["", "   ", "Custom", " UNKNOWN ", "Unavailable", "a\nb", "a" * 81, None, 1]
)
async def test_invalid_names(hass, name):
    store = await async_get_profiles(hass, "one")
    with pytest.raises(ProfileError):
        await store.save("t", False, name, {})


async def test_optimistic_edits_casefold_and_no_aliasing(hass):
    store = await async_get_profiles(hass, "one")
    first = await store.save("t", False, "Neige é", {"fan": "Auto"})
    with pytest.raises(ProfileError):
        await store.save("t", False, " NEIGE e\u0301", {})
    copy = await store.duplicate("t", False, first["name"], "Copy", first["revision"])
    copy["snapshot"].clear()
    store.list("t", False)[0]["snapshot"].clear()
    assert store.get("t", False, "copy")["snapshot"] == {"fan": "Auto"}
    with pytest.raises(ProfileError):
        await store.rename("t", False, "copy", first["name"], copy["revision"])
    renamed = await store.rename("t", False, "copy", "COPY", copy["revision"])
    updated = await store.save("t", False, "COPY", {"fan": "On"}, renamed["revision"])
    with pytest.raises(ProfileError):
        store.get("t", False, "COPY", renamed["revision"])
    with pytest.raises(ProfileError):
        await store.delete("t", False, "COPY", None)
    await store.delete("t", False, "COPY", updated["revision"])
    await store.save("t", False, "COPY", {"fan": "On"})
    with pytest.raises(ProfileError):
        await store.delete("t", False, "COPY", updated["revision"])
    assert store.get("t", False, first["name"]) == first


async def test_competing_updates_and_cancelled_disk_write(hass, monkeypatch):
    store = await async_get_profiles(hass, "one")
    first = await store.save("t", False, "Cold", {})
    started, release = asyncio.Event(), asyncio.Event()
    original = store._store.async_save

    async def slow_write(data):
        started.set()
        await release.wait()
        await original(data)

    monkeypatch.setattr(store._store, "async_save", slow_write)
    saving = asyncio.create_task(
        store.save("t", False, "Cold", {"new": True}, first["revision"])
    )
    await started.wait()
    saving.cancel()
    await asyncio.sleep(0)
    saving.cancel()
    competing = asyncio.create_task(store.delete("t", False, "Cold", first["revision"]))
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await saving
    with pytest.raises(ProfileError):
        await competing
    assert store.get("t", False, "Cold")["snapshot"] == {"new": True}


async def test_silent_failed_write_never_claims_success(hass, monkeypatch):
    store = await async_get_profiles(hass, "one")
    first = await store.save("t", False, "Cold", {})

    async def discard(_):
        pass

    monkeypatch.setattr(store._store, "async_save", discard)
    with pytest.raises(ProfileError):
        await store.delete("t", False, "Cold", first["revision"])
    assert store.list("t", False) == [first]


async def test_unreadable_storage_cannot_be_overwritten(hass, hass_storage):
    key = "resideo_native.profiles.one"
    original = {"version": 1, "data": {"heat:t": {"cold": {"name": "Cold"}}}}
    hass_storage[key] = original
    with pytest.raises(ProfileError):
        await async_get_profiles(hass, "one")
    assert hass_storage[key] == original


async def test_failed_readback_requires_reloading_committed_data(hass, monkeypatch):
    store = await async_get_profiles(hass, "one")
    old = await store.save("t", False, "Cold", {"old": True})

    async def timeout():
        raise TimeoutError

    with monkeypatch.context() as patch:
        patch.setattr(store._store, "async_load", timeout)
        with pytest.raises(ProfileError):
            await store.save("t", False, "Cold", {"old": False}, old["revision"])
    with pytest.raises(ProfileError):
        await store.delete("t", False, "Cold", old["revision"])
    restored = await async_get_profiles(hass, "one")
    assert restored.get("t", False, "Cold")["snapshot"] == {"old": False}
