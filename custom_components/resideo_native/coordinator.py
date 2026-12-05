"""Share one account poll across all thermostats and serialize commands."""

from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from collections.abc import Callable, Coroutine
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import CONF_POLL_INTERVAL, DEFAULT_POLL_INTERVAL, DOMAIN, NAME
from .protocol import (
    AuthenticationError,
    CommandError,
    NativeClient,
    RateLimited,
    ResideoError,
    Thermostat,
)
from .protocol.capabilities import DeviceCapabilities

if TYPE_CHECKING:
    from .runtime_sensor import RuntimeMonitor

_LOGGER = logging.getLogger(__name__)

# Resideo can accept a command before its account response shows the change.
# Wait 5, then 10, then 15 seconds between follow-up reads (roughly 5/15/30
# seconds after the immediate read). Only GETs are repeated, never commands.
READ_BACK_DELAYS = (5, 10, 15)
CommandConfirmation = Callable[[dict[str, Thermostat]], bool]


class ResideoCoordinator(DataUpdateCoordinator[dict[str, Thermostat]]):
    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, client: NativeClient,
        current_credentials: Callable[[], bool],
    ) -> None:
        self.client = client
        self._current_credentials = current_credentials
        client.check_active = self._check_client
        client.persist_capabilities = self._persist_capabilities
        self._capabilities = DeviceCapabilities(entry.data.get("device_capabilities"))
        registered: dict[str, set[int]] = {}
        for entity in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id):
            if entity.platform != DOMAIN or entity.domain not in {"sensor", "binary_sensor"}:
                continue
            # Room unique IDs contain the thermostat ID and group:accessory.
            device_id, _, suffix = entity.unique_id.rpartition("_room_sensor_")
            group, separator, _ = suffix.partition(":")
            if device_id and separator and group.isdecimal() and len(group) <= 5:
                registered.setdefault(device_id, set()).add(int(group))
        for device_id, groups in registered.items():
            self._capabilities.note_registered_groups(device_id, groups)
        client.capabilities = self._capabilities
        self.profiles = None
        self.setup_durations_ms: dict[str, float] = {}
        self.schedule_locks = defaultdict(asyncio.Lock)
        self.schedule_modes: dict[str, str] = {}
        self.shared_thermostats_skipped: set[str] = set()
        self._owners: dict[str, str] = hass.data.setdefault(DOMAIN, {}).setdefault("device_owners", {})
        self.runtime_reports: dict[str, RuntimeMonitor] = {}
        self.configured_options = dict(entry.options)
        self._read_back_tasks: dict[str, asyncio.Task[None]] = {}
        self._read_back_requests: dict[str, object] = {}
        self._read_back_closed = False
        self._refresh_generation = 0
        self._successful_refresh_generation = 0
        interval = int(entry.options.get(CONF_POLL_INTERVAL, DEFAULT_POLL_INTERVAL))
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=NAME,
            update_interval=timedelta(seconds=max(30, min(600, interval))),
        )
        entry.async_on_unload(self._async_cancel_read_backs)
        entry.async_on_unload(self._release_devices)

    @property
    def active(self) -> bool:
        """Only the current entry incarnation can issue commands or publish data."""
        entry = self.config_entry
        return (
            not self._read_back_closed
            and entry.state is not ConfigEntryState.UNLOAD_IN_PROGRESS
            and getattr(entry, "runtime_data", None) is self
            and self.hass.config_entries.async_get_entry(entry.entry_id) is entry
            and self._current_credentials()
        )

    @callback
    def _check_client(self) -> None:
        if not self.active:
            raise CommandError(
                "The Resideo connection changed. Check the app and reload before retrying."
            )

    @callback
    def ensure_active(self) -> None:
        try:
            self._check_client()
        except CommandError as err:
            raise HomeAssistantError(str(err)) from err

    @callback
    def request_reauth(self) -> None:
        self.ensure_active()
        self.config_entry.async_start_reauth(self.hass)

    @callback
    def _release_devices(self) -> None:
        if getattr(self.config_entry, "runtime_data", self) is not self:
            return
        for key, owner in list(self._owners.items()):
            if owner == self.config_entry.entry_id:
                del self._owners[key]

    @callback
    def _owned_devices(self, devices: dict[str, Thermostat]) -> dict[str, Thermostat]:
        """Keep one account per physical thermostat across all platforms.

        The climate registry preserves ownership across reloads and restarts.
        Claim new devices synchronously, before concurrent account setups can
        register the same IDs. Never reroute commands on an owner's outage.
        """
        registry = er.async_get(self.hass)
        entry_id = self.config_entry.entry_id
        owned = {}
        for key, device in devices.items():
            entity_id = registry.async_get_entity_id("climate", DOMAIN, key)
            entity = registry.async_get(entity_id) if entity_id else None
            owner = entity.config_entry_id if entity else None
            if (
                owner and owner != entry_id
                and self.hass.config_entries.async_get_entry(owner) is not None
            ):
                continue
            if self._owners.setdefault(key, entry_id) == entry_id:
                owned[key] = device
        skipped = devices.keys() - owned.keys()
        if skipped - self.shared_thermostats_skipped:
            _LOGGER.warning(
                "Skipped %d shared thermostat(s) already managed by another Resideo "
                "account. Keep the owning account loaded to use their entities",
                len(skipped),
            )
        if acquired := self.shared_thermostats_skipped & owned.keys():
            _LOGGER.warning(
                "This Resideo account now manages %d previously shared thermostat(s) "
                "after their previous registration was removed. Check the entities "
                "and any automations using them",
                len(acquired),
            )
        self.shared_thermostats_skipped = skipped
        return owned if skipped else devices

    @callback
    def async_update_listeners(self) -> None:
        # HA may notify listeners after an obsolete refresh ends in an error.
        if self.active:
            if self.profiles is not None:
                self.profiles.invalidate_changed_devices()
            super().async_update_listeners()

    @callback
    def async_note_schedule(self, device_id, result):
        if not self.active:
            return
        mode = result.get("schedule_type")
        previous = self.schedule_modes.get(device_id)
        if mode in ("Timed", "Geofence", "None"):
            self.schedule_modes[device_id] = mode
        else:
            self.schedule_modes.pop(device_id, None)
        if previous != self.schedule_modes.get(device_id):
            self.async_update_listeners()

    @callback
    def _apply_capabilities(self, devices: dict[str, Thermostat]) -> None:
        for device in devices.values():
            self._capabilities.apply_modes(device)
        self._persist_capabilities()

    @callback
    def _persist_capabilities(self) -> None:
        if not self.active:
            return
        snapshot = self._capabilities.snapshot()
        entry = self.config_entry
        if snapshot != entry.data.get("device_capabilities", {}):
            # Merge against the current data so concurrent refresh-token and
            # report backoff updates survive. This does not change options.
            self.hass.config_entries.async_update_entry(
                entry, data={**entry.data, "device_capabilities": snapshot}
            )

    @callback
    def async_set_updated_data(self, data: dict[str, Thermostat]) -> None:
        if not self.active:
            return
        self._apply_capabilities(data)
        super().async_set_updated_data(data)

    async def _async_update_data(self) -> dict[str, Thermostat]:
        self._refresh_generation += 1
        generation = self._refresh_generation
        try:
            data = await self.client.update()
        except AuthenticationError as err:
            if not self.active:
                raise UpdateFailed("Resideo connection changed") from err
            raise ConfigEntryAuthFailed(str(err)) from err
        except ResideoError as err:
            raise UpdateFailed(str(err)) from err
        if not self.active:
            raise UpdateFailed("Resideo connection changed")
        # Native discovery already staged all devices before optional room reads.
        # Replaying the old snapshot here can erase newer capability evidence.
        if not isinstance(self.client, NativeClient) or not self.client.location_generation:
            self._apply_capabilities(data)
        self._successful_refresh_generation = generation
        return self._owned_devices(data)

    async def async_command(
        self,
        command: Coroutine[Any, Any, None],
        confirmed: CommandConfirmation | None = None,
        *,
        read_back_key: str = "command",
        unconfirmed_warning: str | None = None,
    ) -> None:
        """Send once, then optionally wait for a fresh cloud confirmation.

        Commands without a confirmation keep their single immediate refresh.
        A newer accepted command replaces verification only for the same key.
        """
        try:
            await command
        except AuthenticationError as err:
            self.request_reauth()
            raise HomeAssistantError("Sign in to Resideo again") from err
        except ResideoError as err:
            raise HomeAssistantError(str(err)) from err
        self.ensure_active()
        marker = None
        minimum_generation = self._refresh_generation + 1
        if confirmed is not None:
            # Register before awaiting the refresh: a newer command can finish
            # while this command's refresh is still queued by HA's debouncer.
            marker = object()
            self._read_back_requests[read_back_key] = marker
            if previous := self._read_back_tasks.pop(read_back_key, None):
                previous.cancel()
        try:
            # Read back from the server instead of inventing an optimistic state.
            await self.async_request_refresh()
            self.ensure_active()
            if confirmed is None:
                return
            if (
                self._read_back_closed
                or self._read_back_requests.get(read_back_key) is not marker
                or self._read_back_confirmed(confirmed, minimum_generation)
                or self._read_back_terminal_error(minimum_generation)
            ):
                return
            if self.config_entry:
                self._read_back_tasks[read_back_key] = (
                    self.config_entry.async_create_background_task(
                        self.hass,
                        self._async_read_back(
                            read_back_key, marker, confirmed, minimum_generation,
                            unconfirmed_warning,
                        ),
                        f"{NAME} command read-back",
                        eager_start=False,
                    )
                )
        finally:
            if (
                marker is not None
                and self._read_back_requests.get(read_back_key) is marker
                and read_back_key not in self._read_back_tasks
            ):
                self._read_back_requests.pop(read_back_key, None)

    def _read_back_confirmed(
        self, confirmed: CommandConfirmation, minimum_generation: int
    ) -> bool:
        # A failed/debounced refresh retains self.data. A request which started
        # before the command also cannot confirm that command's result.
        return bool(
            self.last_update_success
            and self._successful_refresh_generation >= minimum_generation
            and self.data
            and confirmed(self.data)
        )

    def _read_back_terminal_error(self, minimum_generation: int) -> bool:
        if self.last_update_success or self._refresh_generation < minimum_generation:
            return False
        error = self.last_exception
        return isinstance(error, ConfigEntryAuthFailed) or isinstance(
            getattr(error, "__cause__", None), (AuthenticationError, RateLimited)
        )

    async def _async_read_back(
        self,
        key: str,
        marker: object,
        confirmed: CommandConfirmation,
        minimum_generation: int,
        unconfirmed_warning: str | None,
    ) -> None:
        try:
            for delay in READ_BACK_DELAYS:
                await asyncio.sleep(delay)
                if self._read_back_requests.get(key) is not marker:
                    return
                # A normal account poll or another zone's command may already
                # have provided fresh confirmation; do not issue another GET.
                if self._read_back_confirmed(confirmed, minimum_generation):
                    return
                if self._read_back_terminal_error(minimum_generation):
                    return
                await self.async_refresh()
                if self._read_back_confirmed(confirmed, minimum_generation):
                    return
                if self._read_back_terminal_error(minimum_generation):
                    return
            if unconfirmed_warning:
                _LOGGER.warning(unconfirmed_warning)
            else:
                _LOGGER.debug("Command read-back ended without cloud confirmation")
        finally:
            if self._read_back_requests.get(key) is marker:
                self._read_back_requests.pop(key, None)
            if self._read_back_tasks.get(key) is asyncio.current_task():
                self._read_back_tasks.pop(key, None)

    @callback
    def _async_cancel_read_backs(self) -> None:
        """Stop verification when the account is unloaded or reloaded."""
        self._read_back_closed = True
        self._read_back_requests.clear()
        for task in self._read_back_tasks.values():
            task.cancel()
        self._read_back_tasks.clear()
