"""Share one account poll across all thermostats and serialize commands."""

from __future__ import annotations

import asyncio
import logging
from collections import defaultdict, deque
from collections.abc import Callable, Coroutine
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    CONF_OFFLINE_GRACE_PERIOD,
    CONF_POLL_INTERVAL,
    DEFAULT_OFFLINE_GRACE_PERIOD,
    DEFAULT_POLL_INTERVAL,
    DOMAIN,
    MAX_OFFLINE_GRACE_PERIOD,
    NAME,
)
from .protocol import (
    AuthenticationError,
    CannotConnect,
    CommandError,
    InvalidResponse,
    NativeClient,
    RateLimited,
    ResideoError,
    Thermostat,
)
from .protocol.capabilities import DeviceCapabilities
from .protocol.jasper_hold import JasperHold
from .protocol.offline_grace import OfflineGrace
from .protocol.schedule_target import ScheduleTarget, ScheduleTargetChanged

if TYPE_CHECKING:
    from .runtime_sensor import RuntimeMonitor

_LOGGER = logging.getLogger(__name__)

# Resideo can accept a command before its account response shows the change.
# Wait 5, then 10, then 15 seconds between follow-up reads (roughly 5/15/30
# seconds after the immediate read). Only GETs are repeated, never commands.
READ_BACK_DELAYS = (5, 10, 15)
CLIMATE_CONFIRMATION_TIMEOUT = 75
# Only timed Jasper holds get two additional observation windows, at about
# 45 and 60 seconds. Never use a cached entity or repeat the command.
JASPER_READ_BACK_DELAYS = (*READ_BACK_DELAYS, 15, 15)
JASPER_CONFIRMATION_TIMEOUT = 105
PERMANENT_HOLD_CHECK_DELAY = 15
CommandConfirmation = Callable[[dict[str, Thermostat]], bool]


class _ClimateTarget(ScheduleTarget):
    """Keep the original family and location clock through command verification."""

    def __init__(self, device: Thermostat) -> None:
        super().__init__(device, False)
        self.family = device.fan_family
        self.zones = device.location_time_zones

    def accepts(self, device: Thermostat) -> bool:
        return device.fan_family == self.family and (
            self.family == "flycatcher"
            or (device.heating_only and device.climate_family_confirmed
                and device.location_time_zones == self.zones)
        )


class ResideoCoordinator(DataUpdateCoordinator[dict[str, Thermostat]]):
    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, client: NativeClient,
        current_credentials: Callable[[], bool],
    ) -> None:
        self.client = client
        self._current_credentials = current_credentials
        client.check_active = self._check_client
        client.check_write_ready = self._check_write_ready
        client.can_retry_missing = self._can_retry_missing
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
        self.climate_command_locks = defaultdict(asyncio.Lock)
        self._climate_readback_lock = asyncio.Lock()
        self._climate_failure_generation = defaultdict(int)
        self.timed_hold_confirmations: deque[dict] = deque(maxlen=10)
        self.schedule_modes: dict[str, str] = {}
        # Initial schedule reads are entry-owned background work, not platform setup.
        self.initial_mode_reads: dict[str, asyncio.Task[None]] = {}
        self.shared_thermostats_skipped: set[str] = set()
        self._owners: dict[str, str] = hass.data.setdefault(DOMAIN, {}).setdefault("device_owners", {})
        self.runtime_reports: dict[str, RuntimeMonitor] = {}
        self.configured_options = dict(entry.options)
        grace_seconds = entry.options.get(CONF_OFFLINE_GRACE_PERIOD, DEFAULT_OFFLINE_GRACE_PERIOD)
        # Do not enable grace for malformed, unvalidated stored options.
        if (
            type(grace_seconds) is not int
            or not 0 <= grace_seconds <= MAX_OFFLINE_GRACE_PERIOD
        ):
            grace_seconds = DEFAULT_OFFLINE_GRACE_PERIOD
        # Omission timestamps and grace deadlines must use the same time origin.
        client.poll_clock = hass.loop.time
        self.offline_grace = OfflineGrace(grace_seconds, clock=client.poll_clock)
        self._grace_timer: asyncio.TimerHandle | None = None
        self._read_back_tasks: dict[str, asyncio.Task[None]] = {}
        self._read_back_requests: dict[str, object] = {}
        self._read_back_closed = False
        self._refresh_generation = 0
        self._completed_refresh_generation = 0
        self._successful_refresh_generation = 0
        self._successful_refresh_started = 0.0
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
        entry.async_on_unload(self._clear_grace)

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
    def _clear_grace(self) -> None:
        if self._grace_timer is not None:
            self._grace_timer.cancel()
            self._grace_timer = None
        self.offline_grace.clear()

    @callback
    def _schedule_grace_expiry(self) -> None:
        if self._grace_timer is not None:
            self._grace_timer.cancel()
            self._grace_timer = None
        if self.active and (deadline := self.offline_grace.next_deadline()) is not None:
            self._grace_timer = self.hass.loop.call_at(deadline, self._grace_expired)

    @callback
    def _grace_expired(self) -> None:
        self._grace_timer = None
        if self.active:
            # The deadline is independent of poll duration and rate limits.
            # A late callback still expires the cache by elapsed time.
            self.offline_grace.expire()
            self.async_update_listeners()
            self._schedule_grace_expiry()

    @callback
    def _owns_device(self, key: str) -> bool:
        """Verify both live ownership and the registry without claiming a device."""
        entry_id = self.config_entry.entry_id
        registry = er.async_get(self.hass)
        entity_id = registry.async_get_entity_id("climate", DOMAIN, key)
        entity = registry.async_get(entity_id) if entity_id else None
        owner = entity.config_entry_id if entity else None
        return self._owners.get(key, entry_id) == entry_id and not (
            owner and owner != entry_id and self.hass.config_entries.async_get_entry(owner) is not None
        )

    @callback
    def _can_retry_missing(self, key: str) -> bool:
        return self.target_connected(key) and self._owns_device(key)

    @callback
    def _observe_grace(self, data: dict[str, Thermostat]) -> None:
        if self.offline_grace.seconds:
            blocked = set(self.shared_thermostats_skipped)
            evidence = None
            observed = data
            if isinstance(self.client, NativeClient):
                blocked.update(self.client.grace_blocked_devices(data))
                evidence = self.client.discovery_evidence
                observed = self.client.grace_observation_devices(data)
            # Missing is not equivalent to losing ownership. Registry moves
            # must invalidate the old account's cache even during an omission.
            blocked.update(key for key in self.offline_grace.device_ids() if not self._owns_device(key))
            self.offline_grace.observe(observed, evidence=evidence, blocked=blocked)
            self._schedule_grace_expiry()

    @callback
    def _observe_grace_failure(self, error: BaseException) -> None:
        if not self.offline_grace.seconds or not self.active:
            return
        # The existing protocol already maps transport errors and timeouts
        # to CannotConnect. Do not hide authentication or malformed data.
        cause = error.__cause__ if isinstance(error, UpdateFailed) else error
        if isinstance(cause, (CannotConnect, TimeoutError, RateLimited)):
            self.offline_grace.fail(
                "rate_limited" if isinstance(cause, RateLimited) else "account_poll_failed"
            )
            self._schedule_grace_expiry()
        else:
            self._clear_grace()
        # HA suppresses listeners on consecutive failed polls. A terminal
        # error following a transient one must still invalidate stale state.
        if not self.last_update_success:
            self.async_update_listeners()

    @callback
    def display_device(self, device_id: str, hot_water: bool = False) -> Thermostat | None:
        """Use a snapshot only for climate/DHW entity presentation."""
        if (
            self.offline_grace.seconds
            and self.active
            and (cached := self.offline_grace.cached(device_id, hot_water)) is not None
        ):
            return cached
        return (self.data or {}).get(device_id)

    @callback
    def grace_active(self, device_id: str, hot_water: bool = False) -> bool:
        return bool(
            self.offline_grace.seconds
            and self.active
            and self.offline_grace.cached(device_id, hot_water)
        )

    @callback
    def target_connected(self, device_id: str, hot_water: bool = False) -> bool:
        device = (self.data or {}).get(device_id)
        if self.offline_grace.seconds and not self.offline_grace.fresh(device_id, hot_water):
            return False
        if (
            not self.active or not self.last_update_success
            or not device or not device.online
        ):
            return False
        if hot_water:
            zone = device.hot_water
            return bool(zone and zone.online)
        return device.heating_observation_reason is None

    @callback
    def grace_attributes(self, device_id: str, hot_water: bool = False) -> dict:
        if not self.offline_grace.seconds:
            return {}
        return self.offline_grace.attributes(
            device_id, hot_water, connected=self.target_connected(device_id, hot_water)
        )

    @callback
    def _check_write_ready(self, device_id: str, hot_water: bool = False) -> None:
        """Cached display availability never authorizes a cloud write."""
        message = "Resideo connectivity is not confirmed; wait for a fresh online update"
        if not self.target_connected(device_id, hot_water):
            raise CommandError(message)
        if isinstance(self.client, NativeClient):
            # A pending retry blocks actions without changing entity availability.
            if self.client.awaiting_poll_recovery:
                raise CommandError(message)
            # During optional room reads a newer discovery snapshot may already
            # be staged while the entity still shows the previous full poll.
            # Recheck at dispatch, including when display grace is disabled.
            current = self.client.observed_device(device_id)
            if hot_water:
                zone = current.hot_water
                if not zone or not zone.online:
                    raise CommandError(message)
            elif current.heating_observation_reason is not None:
                raise CommandError(message)

    @callback
    def ensure_command_ready(self, device_id: str, hot_water: bool = False) -> None:
        try:
            self._check_write_ready(device_id, hot_water)
        except CommandError as err:
            raise HomeAssistantError(str(err)) from err

    @callback
    def request_reauth(self) -> None:
        self.ensure_active()
        if self.offline_grace.seconds:
            # A terminal auth error can come from an action or optional read
            # rather than the account poll. Never retain a displayed cache.
            self.async_set_update_error(ConfigEntryAuthFailed("Sign in to Resideo again"))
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
        entry_id = self.config_entry.entry_id
        owned = {}
        for key, device in devices.items():
            if self._owns_device(key):
                self._owners.setdefault(key, entry_id)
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
        self._observe_grace(data)
        super().async_set_updated_data(data)

    @callback
    def async_set_update_error(self, err: Exception) -> None:
        if self.offline_grace.seconds:
            if not self.active:
                return
            self._observe_grace_failure(err)
        super().async_set_update_error(err)

    async def _async_update_data(self) -> dict[str, Thermostat]:
        self._refresh_generation += 1
        generation = self._refresh_generation
        started = self.hass.loop.time()
        try:
            data = await self.client.update()
        except AuthenticationError as err:
            self._observe_grace_failure(err)
            if not self.active:
                raise UpdateFailed("Resideo connection changed") from err
            raise ConfigEntryAuthFailed(str(err)) from err
        except ResideoError as err:
            self._observe_grace_failure(err)
            raise UpdateFailed(str(err)) from err
        except (Exception, asyncio.CancelledError) as err:
            # Unexpected errors must not accidentally leave an earlier grace
            # snapshot visible. Let HA keep its own exception/cancel behavior.
            self._observe_grace_failure(err)
            raise
        finally:
            self._completed_refresh_generation = generation
        if not self.active:
            raise UpdateFailed("Resideo connection changed")
        # Native discovery already staged all devices before optional room reads.
        # Replaying the old snapshot here can erase newer capability evidence.
        if not isinstance(self.client, NativeClient) or not self.client.location_generation:
            self._apply_capabilities(data)
        self._successful_refresh_generation = generation
        self._successful_refresh_started = started
        owned = self._owned_devices(data)
        self._observe_grace(owned)
        return owned

    def _live_climate_device(self, target: _ClimateTarget) -> Thermostat | None:
        """Use raw, current account data even when display grace is disabled."""
        device_id = target.parent
        if not self.target_connected(device_id):
            return None
        current = (self.data or {}).get(device_id)
        if current is None:
            return None
        try:
            target.check_device(current, capabilities=self._capabilities)
            if not target.accepts(current):
                raise CommandError("Thermostat family changed")
            if isinstance(self.client, NativeClient):
                if self.client.awaiting_poll_recovery:
                    return None
                if device_id not in self.client.grace_observation_devices(self.data):
                    return None
                observed = self.client.observed_device(device_id)
                target.check_device(observed, capabilities=self._capabilities)
                if not target.accepts(observed) or observed.raw != current.raw:
                    return None
        except (CommandError, ScheduleTargetChanged) as err:
            raise HomeAssistantError("Thermostat information changed. Refresh before retrying") from err
        return current

    @asynccontextmanager
    async def async_climate_sequence(self, device_id: str, *, timed_jasper: bool = False):
        """Serialize climate actions while a timed override is being confirmed.

        The lock covers validation and read-back, not just HTTP transmission.
        Ordinary Jasper commands retain their single refresh.
        """
        self.ensure_active()
        self.ensure_command_ready(device_id)
        device = (self.data or {}).get(device_id)
        if device is not None and not device.climate_family_confirmed:
            raise HomeAssistantError(
                "Cannot confirm thermostat family. Wait for a complete update before retrying"
            )
        jasper = device is not None and device.fan_family == "jasper" and device.heating_only
        if device is None or (not jasper and device.fan_family != "flycatcher"):
            yield None
            return
        try:
            target = _ClimateTarget(device)
        except (CommandError, ScheduleTargetChanged) as err:
            raise HomeAssistantError("Cannot confirm thermostat identity") from err
        failure_generation = self._climate_failure_generation[device_id]
        async with self.climate_command_locks[device_id]:
            self.ensure_active()
            if self._climate_failure_generation[device_id] != failure_generation:
                raise HomeAssistantError(
                    "A previous thermostat command failed or was not confirmed. "
                    "Check the thermostat before retrying."
                )
            self.ensure_command_ready(device_id)
            if jasper and not timed_jasper:
                # Prevent a mode or setpoint write racing a boost read-back.
                current = (self.data or {}).get(device_id)
                if current is None or not target.accepts(current):
                    raise HomeAssistantError("Thermostat information changed. Refresh before retrying")
                try:
                    target.check_device(current, capabilities=self._capabilities)
                except (CommandError, ScheduleTargetChanged) as err:
                    raise HomeAssistantError(
                        "Thermostat information changed. Refresh before retrying"
                    ) from err
                yield None
                return
            if self._live_climate_device(target) is None:
                raise HomeAssistantError("Thermostat data is not confirmed. Wait for a fresh update")
            try:
                yield target
            except BaseException:
                # A queued call must not proceed after an uncertain earlier
                # mutation. A separately submitted later call may try again.
                self._climate_failure_generation[device_id] += 1
                raise

    async def async_timed_heating(self, target: _ClimateTarget, hold: JasperHold) -> None:
        """Dispatch once. Acknowledgment and independently observed state are distinct."""
        observations: deque[list[str]] = deque(maxlen=6)
        result = "interrupted"
        started = self.hass.loop.time()
        try:
            try:
                await self.client.set_heating_hold(hold)
            except AuthenticationError as err:
                self.request_reauth()
                raise HomeAssistantError("Sign in to Resideo again") from err
            except (CannotConnect, InvalidResponse) as err:
                # The connection may close after the device applied the PUT.
                # Only a new account observation can resolve that uncertainty.
                if hold.delivery not in ("unknown", "accepted"):
                    raise HomeAssistantError(str(err)) from err
            except ResideoError as err:
                raise HomeAssistantError(str(err)) from err

            self.ensure_active()
            result = await self._verify_timed_heating(target, hold, observations)
            if result == "confirmed":
                return
            details = (
                ", ".join(observations[-1])
                if observations and result == "unconfirmed"
                else result
            )
            message = {
                "accepted": "Resideo accepted the timed heating hold",
                "already_set": "The timed heating hold was already set",
                "unknown": "Delivery of the timed heating hold is uncertain",
            }.get(hold.delivery, "The timed heating hold could not be verified")
            raise HomeAssistantError(
                f"{message} but the requested state was not confirmed ({details}). "
                "Check the thermostat or app before retrying."
            )
        except HomeAssistantError:
            if result == "interrupted" and hold.delivery in ("not_sent", "rejected"):
                result = hold.delivery
            raise
        except asyncio.CancelledError:
            result = "cancelled"
            raise
        finally:
            # A bounded, account-local history without IDs, setpoints, clocks,
            # exception text, URLs, response values or account information.
            report = {
                "action": hold.action,
                "delivery": hold.delivery,
                "result": result,
                "observations": list(observations),
                "elapsed_ms": round((self.hass.loop.time() - started) * 1000),
            }
            if hold.duration is not None:
                report.update(
                    requested_duration_minutes=hold.duration,
                    rounding=hold.rounding,
                    effective_duration_minutes=hold.duration + hold.adjustment,
                    time_step_minutes=hold.step,
                    expiry_adjustment_minutes=hold.adjustment,
                    expiry_difference_minutes=hold.expiry_difference,
                )
            self.timed_hold_confirmations.append(report)
            _LOGGER.debug("Resideo timed heating confirmation %s", report)

    async def _verify_timed_heating(
        self, target: _ClimateTarget, hold: JasperHold, observations: deque[list[str]]
    ) -> str:
        """Use only a complete poll begun after dispatch, including parallel polls."""
        minimum = self._refresh_generation + 1
        checked = minimum - 1
        updated = asyncio.Event()

        def inspect() -> str | None:
            nonlocal checked
            self.ensure_active()
            if not hold.time_remaining(1):
                return "expired"
            if self._completed_refresh_generation <= checked:
                return None
            checked = self._completed_refresh_generation
            # A failed or unavailable observation supersedes any earlier delta.
            hold.expiry_difference = None
            if self._read_back_terminal_error(minimum):
                if isinstance(getattr(self.last_exception, "__cause__", None), RateLimited):
                    return "read_rate_limited"
                return "read_auth_failed"
            if not self.last_update_success:
                # A failed poll cannot confirm a write using a retained snapshot.
                observations.append(["read_failed"])
                return None
            if self._successful_refresh_generation != checked:
                return None
            try:
                current = self._live_climate_device(target)
            except HomeAssistantError:
                return "device_changed"
            issues = hold.observe(current) if current else ["device_unavailable"]
            observations.append(issues)
            if not issues:
                return "confirmed"
            if "expired" in issues:
                return "expired"
            return None

        unsubscribe = self.async_add_listener(updated.set)
        try:
            async with asyncio.timeout(hold.time_remaining(JASPER_CONFIRMATION_TIMEOUT)):
                for delay in (0, *JASPER_READ_BACK_DELAYS):
                    floor = self._refresh_generation + 1
                    if delay:
                        # A normal poll or another thermostat's confirmation
                        # can supply proof before the next scheduled GET.
                        try:
                            async with asyncio.timeout(delay):
                                while True:
                                    await updated.wait()
                                    updated.clear()
                                    if result := inspect():
                                        return result
                        except TimeoutError:
                            pass
                    async with self._climate_readback_lock:
                        if result := inspect():
                            return result
                        if self._successful_refresh_generation < floor:
                            # The deadline belongs to this action only. Don't
                            # cancel a shared poll and put siblings into grace.
                            poll = self.config_entry.async_create_background_task(
                                self.hass, self.async_refresh(), f"{NAME} heating confirmation"
                            )
                            await asyncio.shield(poll)
                        updated.clear()
                        if result := inspect():
                            return result
        except TimeoutError:
            return inspect() or "timeout"
        finally:
            unsubscribe()
        return "unconfirmed"

    async def async_climate_command(
        self,
        command: Coroutine[Any, Any, None],
        target: _ClimateTarget,
        confirmed: Callable[[Thermostat], bool],
        description: str,
        *,
        verify_persistence: bool = False,
    ) -> None:
        """Return success only after fresh climate command read-back.

        No second mutation is sent if the cloud does not apply the command.
        An ordinary HA automation sequence stops on the raised service error.
        """
        try:
            await command
        except AuthenticationError as err:
            self.request_reauth()
            raise HomeAssistantError("Sign in to Resideo again") from err
        except ResideoError as err:
            raise HomeAssistantError(str(err)) from err
        self.ensure_active()
        minimum_generation = self._refresh_generation + 1
        message = (
            f"Resideo accepted the {description} request but the requested state was not confirmed. "
            "Check the thermostat or app before retrying."
        )

        def matches() -> bool:
            if self._successful_refresh_generation < minimum_generation:
                return False
            current = self._live_climate_device(target)
            return current is not None and confirmed(current)

        def check_terminal() -> None:
            if self._read_back_terminal_error(minimum_generation):
                raise HomeAssistantError(message)

        async def refresh(floor: int) -> None:
            # Different thermostats share account discovery. Reuse an adequate
            # observation rather than starting duplicate verification polls.
            async with self._climate_readback_lock:
                self.ensure_active()
                check_terminal()
                if matches() or (
                    self.last_update_success and self._successful_refresh_generation >= floor
                ):
                    return
                await self.async_refresh()

        async def verify_again() -> None:
            # A delayed temperature write can undo an initially visible hold.
            # Remember any intervening reversal, even if another account poll
            # restores PermanentHold before our final observation.
            generation = self._successful_refresh_generation
            earliest = self.hass.loop.time() + PERMANENT_HOLD_CHECK_DELAY
            lost_match = False

            @callback
            def observe() -> None:
                nonlocal lost_match
                try:
                    lost_match = lost_match or not matches()
                except HomeAssistantError:
                    lost_match = True

            def fresh_enough() -> bool:
                return (
                    self._successful_refresh_generation > generation
                    and self._successful_refresh_started >= earliest
                )

            unsubscribe = self.async_add_listener(observe)
            try:
                await asyncio.sleep(PERMANENT_HOLD_CHECK_DELAY)
                async with self._climate_readback_lock:
                    self.ensure_active()
                    check_terminal()
                    if lost_match:
                        raise HomeAssistantError(message)
                    # A different thermostat's verification may have already
                    # supplied an independent account read after the delay.
                    if not fresh_enough():
                        await self.async_refresh()
                    self.ensure_active()
                    if lost_match or not fresh_enough() or not matches():
                        raise HomeAssistantError(message)
            finally:
                unsubscribe()

        try:
            async with asyncio.timeout(CLIMATE_CONFIRMATION_TIMEOUT):
                await refresh(minimum_generation)
                for delay in (*READ_BACK_DELAYS, None):
                    self.ensure_active()
                    check_terminal()
                    if matches():
                        if verify_persistence:
                            await verify_again()
                        return
                    if delay is None:
                        break
                    floor = self._refresh_generation + 1
                    await asyncio.sleep(delay)
                    await refresh(floor)
        except TimeoutError as err:
            raise HomeAssistantError(message) from err
        raise HomeAssistantError(message)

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
        # Conflicting observations are display-only regardless of grace.
        return bool(
            self.last_update_success
            and self._successful_refresh_generation >= minimum_generation
            and self.data
            and confirmed(
                self.client.grace_observation_devices(self.data)
                if isinstance(self.client, NativeClient)
                else self.data
            )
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
