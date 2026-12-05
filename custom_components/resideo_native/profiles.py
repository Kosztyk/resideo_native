"""Persistent per-entry schedule profiles, isolated by thermostat and schedule type."""

from __future__ import annotations

import asyncio
import unicodedata
from contextlib import AsyncExitStack, asynccontextmanager
from copy import deepcopy
from uuid import uuid4

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store

from .const import DOMAIN


class ProfileError(HomeAssistantError):
    """A profile operation could not be completed safely."""


def _name(value: str) -> str:
    if isinstance(value, str):
        value = unicodedata.normalize("NFC", value.strip())
        if 1 <= len(value) <= 80 and value.isprintable():
            if value.casefold() in {"custom", STATE_UNKNOWN, STATE_UNAVAILABLE}:
                raise ProfileError("Custom, unknown and unavailable are reserved names")
            return value
    raise ProfileError("Use 1 to 80 printable characters for the profile name")


def _scope(device_id: str, hot_water: bool) -> str:
    if (
        not isinstance(device_id, str)
        or not device_id
        or not isinstance(hot_water, bool)
    ):
        raise ProfileError("Invalid schedule target")
    return ("water:" if hot_water else "heat:") + device_id


def _validate(data: dict) -> None:
    """Refuse to overwrite unreadable records. Protocol checks snapshot contents."""
    invalid = ProfileError("Invalid schedule profile storage. Check the backup")
    if not isinstance(data, dict):
        raise invalid
    for scope, records in data.items():
        if not isinstance(scope, str) or not scope.startswith(("heat:", "water:")):
            raise invalid
        if not isinstance(records, dict):
            raise invalid
        for key, record in records.items():
            if (
                not isinstance(record, dict)
                or _name(record.get("name")).casefold() != key
                or not isinstance(record.get("revision"), str)
                or not record["revision"]
                or not isinstance(record.get("snapshot"), dict)
            ):
                raise invalid


class ProfileStore:
    """Share one repository during overlapping reloads and serialized writes."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        self._hass = hass
        self._store = Store(
            hass,
            1,
            f"{DOMAIN}.profiles.{entry_id}",
            private=True,
            atomic_writes=True,
            serialize_in_event_loop=False,
        )
        # A profile operation owns only its target, including across reloads.
        # The account-wide storage lock protects short, verified disk commits.
        self._target_locks: dict[str, asyncio.Lock] = {}
        self._removal_lock = asyncio.Lock()
        self._removing = False
        self._storage_lock = asyncio.Lock()
        self._data: dict | None = None
        self._removed = False
        self.generation = 0

    @asynccontextmanager
    async def target_operation(self, device_id, hot_water):
        """Keep the chosen profile revision stable without locking other targets."""
        if self._removing or self._removed:
            raise ProfileError("This profile store is being removed")
        lock = self._target_locks.setdefault(_scope(device_id, hot_water), asyncio.Lock())
        async with lock:
            if self._removing or self._removed:
                raise ProfileError("This profile store is being removed")
            yield

    async def _load(self) -> None:
        async with self._storage_lock:
            if self._removed:
                raise ProfileError("This profile store was removed")
            if self._data is None:
                try:
                    data = await self._store.async_load()
                except (
                    HomeAssistantError,
                    OSError,
                    ValueError,
                    TypeError,
                    KeyError,
                ) as err:
                    raise ProfileError("Unable to load schedule profiles") from err
                if data is None:
                    data = {}
                _validate(data)
                self._data = data
                self.generation += 1

    @property
    def _records(self) -> dict:
        if self._data is None or self._removed:
            raise ProfileError("Schedule profiles are unavailable")
        return self._data

    def list(self, device_id, hot_water):
        """Return independent records in deterministic order."""
        group = self._records.get(_scope(device_id, hot_water), {})
        return [deepcopy(group[key]) for key in sorted(group)]

    def get(self, device_id, hot_water, name, revision=None):
        group = self._records.get(_scope(device_id, hot_water), {})
        record = group.get(_name(name).casefold())
        if record is None:
            raise ProfileError("Schedule profile not found for this device")
        if revision is not None and record["revision"] != revision:
            raise ProfileError("Schedule profile changed. Reload it before continuing")
        return deepcopy(record)

    async def save(self, device_id, hot_water, name, snapshot, revision=None):
        """Create, or update only the exact version that was reviewed."""
        return await self._change(
            device_id, hot_water, name, revision, "save", name, deepcopy(snapshot)
        )

    async def rename(self, device_id, hot_water, name, new_name, revision):
        return await self._change(
            device_id, hot_water, name, revision, "rename", new_name
        )

    async def duplicate(self, device_id, hot_water, name, new_name, revision):
        return await self._change(
            device_id, hot_water, name, revision, "duplicate", new_name
        )

    async def delete(self, device_id, hot_water, name, revision):
        await self._change(device_id, hot_water, name, revision, "delete", None)

    async def _change(
        self, device_id, hot_water, name, revision, action, new_name, snapshot=None
    ):
        async with self._storage_lock:
            scope = _scope(device_id, hot_water)
            data = self._records.copy()
            group = data.get(scope, {}).copy()
            if action != "save" or revision is not None:
                if not revision:
                    raise ProfileError("Reload the profile before changing it")
                old = self.get(device_id, hot_water, name, revision)
                if action != "save":
                    snapshot = old["snapshot"]
                if action != "duplicate":
                    del group[_name(name).casefold()]
            record = None
            if action != "delete":
                label = _name(new_name)
                if label.casefold() in group:
                    raise ProfileError(
                        "A schedule profile with this name already exists"
                    )
                if not isinstance(snapshot, dict):
                    raise ProfileError("Invalid schedule profile")
                record = {"name": label, "revision": uuid4().hex, "snapshot": snapshot}
                group[label.casefold()] = record
            if group:
                data[scope] = group
            else:
                data.pop(scope, None)
            # A disconnected browser must not release the lock halfway through
            # an executor write. Finish publishing or rejecting it first.
            task = asyncio.create_task(self._commit(data))
            cancelled = False
            while not task.done():
                try:
                    await asyncio.shield(task)
                except asyncio.CancelledError:
                    cancelled = True
            task.result()
            if cancelled:
                raise asyncio.CancelledError
            return deepcopy(record)

    async def _commit(self, data: dict) -> None:
        try:
            await self._write_verified(data)
        finally:
            self.generation += 1

    async def _write_verified(self, data: dict) -> None:
        if self._hass.state == CoreState.stopping:
            raise ProfileError("Home Assistant is stopping. Try again after startup")
        try:
            await self._store.async_save(data)
            # HA Store can log a failed disk write without raising. Read back
            # before publishing success or replacing the last known good copy.
            saved = await self._store.async_load()
        except (HomeAssistantError, OSError, ValueError, TypeError) as err:
            # The disk write might have completed. Never use an older in-memory
            # revision to authorize another operation until the store reloads.
            self._data = None
            raise ProfileError(
                "Unable to verify profiles. Reload the integration"
            ) from err
        if saved != data:
            if saved != self._data and not (saved is None and self._data == {}):
                self._data = None
            raise ProfileError(
                "Could not verify saved profiles. Check Home Assistant storage"
            )
        self._data = data


def _stores(hass):
    return hass.data.setdefault(DOMAIN, {}).setdefault("profile_stores", {})


def _store(hass, entry_id):
    stores = _stores(hass)
    if entry_id not in stores:
        stores[entry_id] = ProfileStore(hass, entry_id)
    return stores[entry_id]


async def async_get_profiles(hass: HomeAssistant, entry_id: str) -> ProfileStore:
    """Load once per entry, keeping the same locks across integration reloads."""
    store = _store(hass, entry_id)
    await store._load()
    return store


async def async_remove_profiles(hass: HomeAssistant, entry_id: str) -> None:
    """Delete local data only when the configuration entry is permanently removed."""
    store = _store(hass, entry_id)
    async with store._removal_lock:
        # Stop admitting new operations before waiting for existing targets.
        # No account lock is held during normal cloud reads or writes.
        store._removing = True
        try:
            async with AsyncExitStack() as stack:
                for lock in store._target_locks.values():
                    await stack.enter_async_context(lock)
                async with store._storage_lock:
                    store._removed = True
                    store.generation += 1
                    store._data = None
                    await store._store.async_remove()
                    if _stores(hass).get(entry_id) is store:
                        del _stores(hass)[entry_id]
        finally:
            store._removing = False
