"""Coordinate local profiles, schedule observations and verified cloud writes."""

from __future__ import annotations

import asyncio
import logging
from datetime import timedelta
from time import monotonic

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_time_interval

from .profiles import ProfileError
from .protocol import AuthenticationError, RateLimited, ResideoError
from .protocol.profiles import profile_fingerprint
from .protocol.schedule_target import ScheduleTarget

_LOGGER = logging.getLogger(__name__)
MATCH_CHECK_SECONDS = 60
MATCH_REUSE_SECONDS = 90
MATCH_MAX_AGE_SECONDS = 180


class ProfileManager:
    """One account. Only observed schedules determine the selected profile."""

    def __init__(self, coordinator, store):
        self.coordinator = coordinator
        self.store = store
        self._catalog = {}
        self._generation = store.generation
        self._observed = {}
        self._scope = {}
        self._preferred = {}
        self._last_read = {}
        self._polling = False

    def _items(self, key):
        if self._generation != self.store.generation:
            self._catalog.clear()
            self._generation = self.store.generation
        if key not in self._catalog:
            items = []
            try:
                rows = self.store.list(*key)
            except ProfileError:
                # An uncertain disk write disables profiles until reload.
                # Keep the ordinary cloud editor and thermostat usable.
                return []
            for row in rows:
                snapshot = row["snapshot"]
                try:
                    mode = snapshot["routine"]["scheduleType"]
                    fingerprint = profile_fingerprint(snapshot)
                except (KeyError, TypeError, ValueError, AttributeError, ResideoError):
                    # Keep damaged or unsupported profiles visible for deletion.
                    mode = fingerprint = None
                items.append(
                    (
                        {
                            "name": row["name"],
                            "revision": row["revision"],
                            "schedule_type": mode,
                        },
                        fingerprint,
                    )
                )
            self._catalog[key] = sorted(items, key=lambda x: x[0]["name"].casefold())
        return self._catalog[key]

    def options(self, device_id, hot_water):
        return [item["name"] for item, _ in self._items((device_id, hot_water))]

    def current(self, device_id, hot_water):
        key = device_id, hot_water
        if (
            key not in self._observed
            or not self._fresh(key)
            or not self.coordinator.last_update_success
            or self._scope.get(key) != self._device_scope(key)
        ):
            return None
        live = self._observed[key]
        matches = [item["name"] for item, fp in self._items(key) if fp and fp == live]
        preferred = self._preferred.get(key)
        if preferred in matches:
            return preferred
        return matches[0] if matches else "Custom"

    def summary(self, device_id, hot_water):
        return {
            "active": self.current(device_id, hot_water),
            "items": [dict(item) for item, _ in self._items((device_id, hot_water))],
        }

    def _device_scope(self, key):
        device_id, water = key
        device = (self.coordinator.data or {}).get(device_id)
        if (
            not device
            or not device.online
            or (water and not (device.hot_water and device.hot_water.online))
        ):
            return None
        try:
            return ScheduleTarget(device, water).scope
        except ResideoError:
            return None

    def _fresh(self, key):
        return (
            monotonic() - self._last_read.get(key, float("-inf"))
            < MATCH_MAX_AGE_SECONDS
        )

    def diagnostics(self, device_id, hot_water):
        """Expose freshness without leaking profile names or schedule contents."""
        key = device_id, hot_water
        age = monotonic() - self._last_read[key] if key in self._last_read else None
        current = self.current(*key)
        return {
            "saved_profiles": len(self._items(key)),
            "match_status": "unknown" if current is None else (
                "custom" if current == "Custom" else "matched"
            ),
            "observation_age_seconds": round(max(0, age), 1) if age is not None else None,
            "maximum_age_seconds": MATCH_MAX_AGE_SECONDS,
        }

    def invalidate_changed_devices(self):
        """Expire matches on age, disappearance, replacement or lost connectivity."""
        changed = False
        for key in tuple(self._observed):
            if (
                not self.coordinator.last_update_success
                or not self._fresh(key)
                or self._scope.get(key) != self._device_scope(key)
            ):
                self._observed.pop(key, None)
                self._last_read.pop(key, None)
                self._preferred.pop(key, None)
                changed = True
        return changed

    def observe(self, device_id, hot_water, result):
        """Never infer success from a requested profile or an uncertain write."""
        key = device_id, hot_water
        self._scope[key] = self._device_scope(key)
        if (
            self._scope[key] is None
            or not self.coordinator.last_update_success
            or result.get("verification_status") == "unconfirmed"
            or (
                result.get("verification_scope") == "native_schedule_status"
                and result.get("schedule_content_refreshed") is not True
            )
            or not isinstance(result.get("profile_fingerprint"), str)
            or not result["profile_fingerprint"]
        ):
            self._observed.pop(key, None)
            self._last_read.pop(key, None)
        else:
            self._observed[key] = result["profile_fingerprint"]
            self._last_read[key] = monotonic()
        if self.current(*key) != self._preferred.get(key):
            self._preferred.pop(key, None)
        if self._items(key):
            self.coordinator.async_update_listeners()

    def start(self):
        c = self.coordinator
        entry = c.config_entry
        entry.async_on_unload(
            async_track_time_interval(
                c.hass, self.poll, timedelta(seconds=MATCH_CHECK_SECONDS)
            )
        )
        entry.async_create_background_task(
            c.hass, self.poll(), "Resideo profile matching"
        )

    async def poll(self, now=None):
        """Reuse recent editor/switch reads. Never delay the main thermostat poll."""
        c = self.coordinator
        if not c.active:
            return
        if self.invalidate_changed_devices():
            c.async_update_listeners()
        if self._polling:
            return
        self._polling = True
        try:
            for device_id in list(c.data or {}):
                for water in (False, True):
                    key = device_id, water
                    if not self._items(key):
                        continue
                    # The geofencing switch publishes its initial fresh read to
                    # this manager. Do not duplicate that request at startup.
                    if not water and device_id in c.initial_mode_reads:
                        continue
                    # Avoid delaying unrelated devices behind an active editor
                    # or automation. The next interval will revisit busy targets.
                    if c.schedule_locks[key].locked():
                        continue
                    async with c.schedule_locks[key]:
                        if not c.active:
                            return
                        if not self._items(key):
                            continue
                        if not c.last_update_success or self._device_scope(key) is None:
                            self.observe(*key, {})
                            continue
                        if (
                            monotonic() - self._last_read.get(key, float("-inf"))
                            < MATCH_REUSE_SECONDS
                        ):
                            continue
                        try:
                            result = await c.client.get_schedule(
                                device_id, hot_water=water
                            )
                        except ResideoError as err:
                            if not c.active:
                                return
                            self.observe(*key, {})
                            _LOGGER.debug(
                                "Profile check unavailable (%s)", type(err).__name__
                            )
                            if isinstance(err, AuthenticationError):
                                c.request_reauth()
                                return
                            if isinstance(err, RateLimited):
                                return
                        else:
                            if not c.active:
                                return
                            self.observe(*key, result)
                            if not water:
                                c.async_note_schedule(device_id, result)
        finally:
            self._polling = False

    async def apply(self, device_id, hot_water, profile):
        """Automations must fail visibly when verification is inconclusive."""
        result = await self._run(device_id, hot_water, "apply", profile=profile)
        if result.get("verification_status") != "verified":
            detail = result.get("message") or "Check Resideo before retrying."
            raise HomeAssistantError(f"Profile application was not confirmed. {detail}")
        return result

    async def manage(self, device_id, hot_water, operation, **fields):
        """The editor must identify the exact profile and cloud draft reviewed."""
        required = {
            "create": {"new_name", "expected_revision"},
            "get": {"profile", "version"},
            "update": {"profile", "version", "expected_revision"},
            "rename": {"profile", "version", "new_name"},
            "duplicate": {"profile", "version", "new_name"},
            "delete": {"profile", "version"},
            "apply": {"profile", "version", "expected_revision"},
        }
        if operation not in required:
            raise HomeAssistantError("Unknown schedule profile operation")
        needed = required[operation].copy()
        if operation == "create" and ("profile" in fields or "version" in fields):
            needed.update(("profile", "version"))
        optional = {"days", "geofence"} if operation in ("create", "update") else set()
        if fields.keys() - needed - optional or any(not fields.get(k) for k in needed):
            raise HomeAssistantError(
                "Missing or unexpected profile fields. Reload the scheduler."
            )
        return await self._run(device_id, hot_water, operation, **fields)

    async def _run(
        self,
        device_id,
        hot_water,
        operation,
        *,
        profile=None,
        new_name=None,
        version=None,
        expected_revision=None,
        days=None,
        geofence=None,
    ):
        key = device_id, hot_water
        c = self.coordinator
        # A rename/delete cannot race the profile chosen by an automation.
        async with self.store.target_operation(*key), c.schedule_locks[key]:
            c.ensure_active()
            if operation in ("create", "update", "apply"):
                c.ensure_command_ready(*key)
            if device_id not in (c.data or {}):
                raise HomeAssistantError("Schedule device is no longer available")
            row = (
                self.store.get(*key, profile, version) if profile is not None else None
            )
            snapshot = row["snapshot"] if row else None
            result = {}
            try:
                if operation == "get":
                    result["schedule"] = c.client.present_schedule_profile(
                        device_id, snapshot, hot_water=hot_water
                    )
                elif operation in ("create", "update"):
                    data, live = await c.client.save_schedule_profile(
                        device_id,
                        expected_revision,
                        hot_water=hot_water,
                        days=days,
                        geofence=geofence,
                        base=snapshot,
                    )
                    c.ensure_active()
                    if live is not None:
                        self.observe(*key, live)
                    if operation == "create":
                        await self.store.save(*key, new_name, data)
                    else:
                        await self.store.save(*key, profile, data, version)
                elif operation == "rename":
                    await self.store.rename(*key, profile, new_name, version)
                    if self._preferred.get(key) == row["name"]:
                        self._preferred[key] = self.store.get(*key, new_name)["name"]
                elif operation == "duplicate":
                    await self.store.duplicate(*key, profile, new_name, version)
                elif operation == "delete":
                    await self.store.delete(*key, profile, version)
                elif operation == "apply":
                    result = await c.client.apply_schedule_profile(
                        device_id,
                        snapshot,
                        hot_water=hot_water,
                        expected_revision=expected_revision,
                    )
                    c.ensure_active()
                    self._preferred[key] = row["name"]
                    self.observe(*key, result)
                    if not hot_water:
                        c.async_note_schedule(device_id, result)
                    if not result.get("write_skipped"):
                        await c.async_request_refresh()
            except asyncio.CancelledError:
                if operation == "apply" and c.active:
                    self.observe(*key, {})
                raise
            except AuthenticationError as err:
                if operation == "apply" and c.active:
                    self.observe(*key, {})
                c.request_reauth()
                raise HomeAssistantError("Sign in to Resideo again") from err
            except ResideoError as err:
                if operation == "apply":
                    self.observe(*key, {})
                raise HomeAssistantError(str(err)) from err
            finally:
                if operation not in ("get", "apply"):
                    self._catalog.pop(key, None)
                    c.async_update_listeners()
            c.ensure_active()
            return {**result, "profiles": self.summary(*key)}
