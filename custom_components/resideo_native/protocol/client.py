"""Asynchronous legacy Resideo / Honeywell Home mobile API client.

Only routes and command bodies recovered from the supplied Android app are used.
GET session initializes the account before discovery; account changes, phone geofence registration,
push registrations, and firmware operations are deliberately outside this client.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from time import perf_counter
from typing import Any
from urllib.parse import quote
from uuid import uuid4

import aiohttp

from .auth import TIMEOUT, USER_AGENT, ResideoAuth, retry_seconds
from .capabilities import DeviceCapabilities
from .control import (
    ControlTarget,
    ControlWrite,
)
from .cooldown import Cooldown
from .device import DiscoveryEvidence, Thermostat, number, parse_locations
from .discovery import missing_parents, reconcile_locations
from .errors import (
    AuthenticationError,
    CannotConnect,
    CommandError,
    InteractionRequired,
    InvalidResponse,
    RateLimited,
    ResideoError,
)
from .fan import FanTarget, FanWrite, PendingFan, RecheckFan, flycatcher_fan_hold
from .hot_water import DHW_BOOST_MINUTES
from .jasper_hold import JasperHold
from .priority_validation import priority_error_evidence
from .profiles import ProfileWrite, RecheckProfile, ScheduleProfilesMixin
from .rooms import (
    ROOM_PRIORITY_HOLDS,
    parse_room_priority,
    parse_room_response,
    room_group_hints,
)
from .schedule_modes import ScheduleModesMixin
from .schedule_target import ScheduleTargetChanged, ScheduleWrite
from .schedules import ScheduleClientMixin
from .telemetry import TRANSIENT_READ_ERRORS, RequestTelemetry, request_category
from .thermostat_hold import auto_setpoint_mode, flycatcher_hold, native_hold_matches
from .validation_error import schedule_validation_detail

_LOGGER = logging.getLogger(__name__)
# A recently accepted fan change may take several polls to appear. Only a
# reversal that still looks like a duplicate needs extra reads.
_FAN_RECHECK_DELAYS = (2, 5, 15)
_FAN_PENDING_SECONDS = 30
POLL_RETRY_DELAY = 2.0
BASE_URL = "https://lyric.alarmnet.com/"
# Public subscription identifier shipped with the Resideo app; not a user's key.
APP_SUBSCRIPTION = "8c9485374bab4b1aa4b3555ac2f032c4"


@dataclass(slots=True)
class _LocationPoll:
    """One initial GET and at most one more, including a 401 replay."""

    generation: int
    remaining: int = 2


class _InterruptedLocationsRead(CannotConnect):
    """First API attempt interrupted before a complete locations response."""


class _InterruptedHoldWrite(aiohttp.ClientConnectionError):
    """Keep the original transport error without triggering aiohttp's PUT retry."""


async def _single_hold_write(request, handler):
    # aiohttp treats PUT as idempotent and can otherwise send the same command
    # twice if the peer disconnects after receiving it but before responding.
    try:
        return await handler(request)
    except (aiohttp.ServerDisconnectedError, aiohttp.ClientOSError) as err:
        raise _InterruptedHoldWrite from err


class NativeClient(ScheduleClientMixin, ScheduleModesMixin, ScheduleProfilesMixin):
    def __init__(self, session: aiohttp.ClientSession, auth: ResideoAuth) -> None:
        self.session = session
        self.check_active: Callable[[], None] = lambda: None
        self.check_write_ready: Callable[[str, bool], None] = lambda _id, _water: None
        self.poll_clock: Callable[[], float] = time.monotonic
        self.can_retry_missing: Callable[[str], bool] = lambda _id: True
        self.auth = auth
        self.account_id: str | None = None
        self.username: str | None = None
        self.devices: dict[str, Thermostat] = {}
        self.capabilities = DeviceCapabilities()
        self.persist_capabilities: Callable[[], None] = lambda: None
        self._poll_sequence = 0
        self._interrupted_poll = 0
        self._command_observations: dict[str, tuple[int, Thermostat | None]] = {}
        self.location_generation = 0
        self._staged_devices: dict[str, Thermostat] | None = None
        self.discovery_evidence = DiscoveryEvidence()
        self._retained_poll_devices: set[str] = set()
        self._initialized = False
        self._session_lock = asyncio.Lock()
        self._command_lock = asyncio.Lock()
        self._fan_locks: dict[str, asyncio.Lock] = {}
        self._pending_fan: dict[tuple[str, str], PendingFan] = {}
        self.api_limit = auth.api_limit if isinstance(auth, ResideoAuth) else Cooldown()
        self._room_backoffs: dict[tuple[str, str], tuple[float, str]] = {}
        self.telemetry = RequestTelemetry()
        if isinstance(auth, ResideoAuth):
            # Token ownership can outlive a client across entry reloads. Bind
            # fresh diagnostics without carrying over the previous session.
            auth.telemetry = self.telemetry

    @property
    def _retry_at(self) -> float:
        return self.api_limit.deadline

    async def initialize(self) -> None:
        async with self._session_lock:
            if self._initialized:
                return
            data = await self._request("GET", "api/v2/session")
            user = data.get("user") if isinstance(data, dict) else None
            if not isinstance(user, dict) or user.get("userID") is None:
                raise InvalidResponse("Resideo did not return the expected legacy account session")
            self.account_id = str(user["userID"])
            self.username = user.get("username")
            self._initialized = True

    def begin_location_read(self) -> int:
        """Order requests by dispatch so a late response cannot roll back evidence."""
        self._poll_sequence += 1
        return self._poll_sequence

    async def _read_command_locations(self, sequence: int) -> dict[str, Thermostat]:
        """Reject ambiguous identities even when a command reads only one target."""
        evidence = DiscoveryEvidence()
        devices = parse_locations(
            await self._request("GET", "api/v4/locations"), evidence=evidence,
        )
        # parse_locations removes conflicting rows. Record the rejection too,
        # so an older published device cannot authorize another command.
        for key in evidence.conflicts:
            self.note_location_read(sequence, {}, rejected=key)
        return devices

    def note_location_read(
        self, sequence: int, devices: dict[str, Thermostat], *, rejected: str | None = None
    ) -> None:
        """Learn explicit evidence from a command read without publishing a partial poll.

        A status or fan read may omit unrelated thermostats. Only supersede
        an overlapping poll for the devices actually present in this response.
        """
        self.check_active()
        if sequence < self.location_generation:
            return
        for key, device in devices.items():
            if key not in self.devices and key not in (self._staged_devices or {}):
                continue
            previous = self._command_observations.get(key)
            if previous and previous[0] > sequence:
                continue
            if key == rejected or (previous and previous[1] is None):
                # Do not apply a conflicting identity to the published hardware.
                # Only a newer full discovery can re-establish this target.
                if key == rejected:
                    self._command_observations[key] = (sequence, None)
                continue
            self.capabilities.apply_modes(device)
            self._command_observations[key] = (sequence, device)
        if rejected is not None and rejected not in devices and (
            rejected in self.devices or rejected in (self._staged_devices or {})
        ):
            previous = self._command_observations.get(rejected)
            if previous is None or previous[0] <= sequence:
                self._command_observations[rejected] = (sequence, None)
        self.persist_capabilities()

    def _superseded_device(self, device: Thermostat) -> bool:
        """An identical observation does not invalidate a pending room read."""
        recent = self._command_observations.get(device.device_id)
        return bool(recent and (
            recent[1] is None
            or recent[1].location_id != device.location_id or recent[1].raw != device.raw
        ))

    def _missing_or_superseded(self, devices: dict[str, Thermostat], key: str) -> bool:
        device = devices.get(key)
        return device is None or self._superseded_device(device)

    def grace_blocked_devices(self, devices: dict[str, Thermostat]) -> set[str]:
        """Explicit conflicts are not missing devices eligible for grace."""
        return self.discovery_evidence.conflicts | self._retained_poll_devices | {
            key for key in self._command_observations
            if self._missing_or_superseded(devices, key)
        }

    def grace_observation_devices(self, devices: dict[str, Thermostat]) -> dict[str, Thermostat]:
        """Exclude snapshots retained after a conflicting newer command read."""
        blocked = self.grace_blocked_devices(devices)
        return {key: device for key, device in devices.items() if key not in blocked}

    def observed_device(self, device_id: str) -> Thermostat:
        """Validate commands against discovery even while room reads are pending."""
        # A command read can overlap the missing-device retry. If the reads
        # disagree, the old snapshot is for display only, even without grace.
        # Apply the same rule while optional room reads delay publication.
        if device_id in self._retained_poll_devices or (
            self._staged_devices is not None
            and self._missing_or_superseded(self._staged_devices, device_id)
        ):
            raise CommandError("Resideo connectivity is not confirmed; wait for a fresh online update")
        if recent := self._command_observations.get(device_id):
            current = recent[1]
            if current is None:
                raise CommandError("Thermostat information changed. Refresh before retrying")
        elif self._staged_devices is None:
            return self._device(device_id)
        else:
            current = self._staged_devices.get(device_id)
        if not current or not current.online:
            raise CommandError("The thermostat is offline or no longer in this account")
        return current

    def _superseded_poll(self) -> dict[str, Thermostat]:
        """Never overwrite a newer snapshot with a delayed response."""
        if self._staged_devices is not None:
            raise InvalidResponse("A newer location update is still in progress")
        return self.devices

    @property
    def awaiting_poll_recovery(self) -> bool:
        """A transport failure invalidates control evidence until a fresh poll arrives."""
        return self._interrupted_poll > self.location_generation

    async def _poll_locations(
        self, poll: _LocationPoll, evidence: DiscoveryEvidence,
    ) -> dict[str, Thermostat]:
        """Retry only discovery, preserving the original ordering against commands."""
        generation = poll.generation
        try:
            payload = await self._request("GET", "api/v4/locations", poll=poll)
        except _InterruptedLocationsRead:
            self.check_active()
            if generation < self.location_generation:
                return self._superseded_poll()
            self._interrupted_poll = max(self._interrupted_poll, generation)
        else:
            devices = parse_locations(payload, evidence=evidence)
            if poll.remaining and self.location_generation and generation > self.location_generation:
                missing = missing_parents(
                    self.devices, devices, evidence, self.grace_blocked_devices(self.devices),
                )
                eligible = {key for key in missing if self.can_retry_missing(key)}
                if eligible:
                    return await self._recover_missing(poll, devices, evidence, eligible)
            return devices

        # A transport retry spends this poll's single recovery attempt, even
        # if the fresh response is itself missing a previously seen parent.
        await asyncio.sleep(POLL_RETRY_DELAY)
        self.check_active()
        if generation < self.location_generation:
            return self._superseded_poll()
        self._check_api_limit()
        self.telemetry.poll_retry("attempted")
        try:
            payload = await self._request("GET", "api/v4/locations", poll=poll)
            devices = parse_locations(payload, evidence=evidence)
        except asyncio.CancelledError:
            self.telemetry.poll_retry("cancelled")
            raise
        except ResideoError:
            self.telemetry.poll_retry("failed")
            raise
        self.telemetry.poll_retry("succeeded")
        return devices

    def _stage_locations(self, generation: int, devices: dict[str, Thermostat]) -> None:
        """Gate commands against the latest response before any further await."""
        self.location_generation = generation
        self._command_observations = {
            key: seen for key, seen in self._command_observations.items()
            if seen[0] > generation
        }
        self._staged_devices = devices
        for device in devices.values():
            if not self._superseded_device(device):
                self.capabilities.apply_modes(device)
        self.persist_capabilities()

    async def _recover_missing(
        self, poll: _LocationPoll, devices: dict[str, Thermostat],
        evidence: DiscoveryEvidence, missing: set[str],
    ) -> dict[str, Thermostat]:
        """One account GET for all omissions. A failed extra read cannot erase siblings."""
        generation = poll.generation
        self.check_active()
        evidence.missing_since = dict.fromkeys(missing, self.poll_clock())
        self._stage_locations(generation, devices)
        await asyncio.sleep(POLL_RETRY_DELAY)
        self.check_active()
        if generation != self.location_generation:
            return self._superseded_poll()
        if not any(self.can_retry_missing(key) for key in missing):
            return devices
        try:
            self._check_api_limit()
        except RateLimited:
            return devices
        self.telemetry.poll_retry("attempted", missing=True)
        outcome = "failed"
        try:
            try:
                payload = await self._request("GET", "api/v4/locations", poll=poll)
                extra = DiscoveryEvidence()
                second = parse_locations(payload, evidence=extra)
            except (CannotConnect, InvalidResponse, RateLimited):
                # Respect cooldowns, but keep the first successful response.
                # Authentication and lifecycle failures must still propagate.
                return devices
            self.check_active()
            if generation != self.location_generation:
                outcome = "cancelled"
                return self._superseded_poll()
            merged = reconcile_locations(self.devices, devices, evidence, second, extra)
            self._stage_locations(generation, merged)
            if all(
                key in merged and merged[key].heating_observation_reason is None
                and not self._superseded_device(merged[key]) and self.can_retry_missing(key)
                for key in missing
            ):
                outcome = "succeeded"
            return merged
        except asyncio.CancelledError:
            outcome = "cancelled"
            raise
        finally:
            self.telemetry.poll_retry(outcome, missing=True)

    async def update(self) -> dict[str, Thermostat]:
        await self.initialize()
        generation = self.begin_location_read()
        pending = self._pending_fan.copy()
        evidence = DiscoveryEvidence()
        devices = await self._poll_locations(_LocationPoll(generation), evidence)
        self.check_active()
        if generation < self.location_generation:
            return self._superseded_poll()
        # Publish safety evidence for every device before any optional I/O.
        # Keep the UI snapshot intact until the accessories have arrived.
        if self._staged_devices is not devices:
            self._stage_locations(generation, devices)
        # A poll started before a command cannot acknowledge that command.
        for key, request in pending.items():
            location, device_id = key
            current = devices.get(device_id)
            if current and self._superseded_device(current):
                continue
            if self._pending_fan.get(key) is request and (
                time.monotonic() >= request.expires
                or (
                    current and current.online and current.location_id == location
                    and current.fan_family == "flycatcher" and current.fan_mode == request.mode
                )
            ):
                self._pending_fan.pop(key)
        # Fetch only FlyCatcher-family room accessories. Optional room API
        # failures cannot take working climate entities offline.
        for device in devices.values():
            if (
                not self._superseded_device(device)
                and device.supports_rooms and device.online
            ):
                await self._update_flycatcher_rooms(device)
                self.check_active()
                if generation != self.location_generation:
                    return self._superseded_poll()
        # A newer command read has no complete room data. Preserve the last
        # published entities until the next full poll, without granting writes.
        retained = set()
        for key in self._command_observations:
            if not self._missing_or_superseded(devices, key):
                continue
            if key in self.devices:
                retained.add(key)
                devices[key] = self.devices[key]
            else:
                devices.pop(key, None)
        self.devices = devices
        self.discovery_evidence = evidence
        self._retained_poll_devices = retained
        self._staged_devices = None
        self.persist_capabilities()
        return devices

    async def _update_flycatcher_rooms(self, device: Thermostat) -> None:
        """Read the Android app's group/rooms API, with priority fallback.

        The API is observed in Android 6.21.2. No pairing, priority, or
        configuration writes are made. Avoid logging cloud body or IDs.
        """
        generation = self.location_generation
        group_ids, allow_priority_fallback = self.capabilities.room_groups(device)

        def add_rooms(payload: Any, group_id: int) -> None:
            readings = parse_room_response(
                payload, group_id=group_id, convert_temperature=device._temperature_from_wire,
            )
            if readings:
                self.capabilities.note_room_group(device, group_id)
                device.room_accessories.update(readings)

        for group_id in group_ids:
            await self._poll_room_endpoint(
                device, f"group/{group_id}/rooms",
                lambda payload, group_id=group_id: add_rooms(payload, group_id),
            )
            if generation != self.location_generation or self._superseded_device(device):
                return

        def apply_priority(payload: Any) -> None:
            device.room_priority = parse_room_priority(payload)
            # Priority has no reliable group identity. Assigning its readings
            # to the first of several groups can overwrite another accessory.
            if (
                allow_priority_fallback
                and not device.room_accessories
                and self.capabilities.allows_room_fallback(device, group_ids[0])
            ):
                add_rooms(payload, group_ids[0])

        await self._poll_room_endpoint(device, "priority", apply_priority)

    async def _poll_room_endpoint(
        self, device: Thermostat, suffix: str, apply: Callable[[Any], None],
    ) -> None:
        # A failed group must not suppress healthy groups or /priority. Leave
        # unavailable readings absent rather than borrowing a previous poll.
        key = (device.device_id, suffix)
        backoff = self._room_backoffs.get(key)
        if backoff and time.monotonic() < backoff[0]:
            return
        category = "priority" if suffix == "priority" else "rooms"
        generation = self.location_generation
        try:
            async with asyncio.timeout(12):
                payload = await self._request("GET", self._path(device, suffix, "v1/"))
            self.check_active()
            if generation != self.location_generation or self._superseded_device(device):
                return
            for group in room_group_hints(payload):
                self.capabilities.note_room_group(device, group)
            apply(payload)
        except (AuthenticationError, CannotConnect, InvalidResponse, RateLimited, TimeoutError) as err:
            if generation != self.location_generation or self._superseded_device(device):
                return
            error_class = type(err).__name__
            retry_in = err.retry_after if isinstance(err, RateLimited) else 900
            self._room_backoffs[key] = (time.monotonic() + retry_in, error_class)
            if not backoff or backoff[1] != error_class:
                _LOGGER.warning("FlyCatcher %s read unavailable (%s)", category, error_class)
        else:
            if self._room_backoffs.pop(key, None):
                _LOGGER.info("FlyCatcher %s read recovered", category)

    def _check_api_limit(self) -> None:
        try:
            self.api_limit.check()
        except RateLimited:
            self.telemetry.event("api_cooldown")
            raise

    def _check_grace_write(self, body: dict[str, Any] | None) -> None:
        # All existing device mutations carry a locally pinned target. A
        # grace-period snapshot must never be treated as control evidence.
        if isinstance(body, ScheduleWrite):
            self.check_write_ready(body.target.parent, body.target.hot_water)
        elif isinstance(body, ControlWrite):
            self.check_write_ready(body.target.device_id, body.target.kind == "water")
        elif isinstance(body, FanWrite):
            self.check_write_ready(body.target.device_id, False)

    async def _request(
        self, method: str, path: str, body: dict[str, Any] | None = None,
        *, poll: _LocationPoll | None = None,
    ) -> Any:
        category = request_category(path)
        timed = (
            body.target
            if isinstance(body, ControlWrite) and isinstance(body.target, JasperHold)
            else None
        )
        request_options = {}
        heating = isinstance(body, ControlWrite) and body.target.single_heating_write
        if heating and isinstance(self.session, aiohttp.ClientSession):
            # Per-request middleware replaces the session chain. Retain HA's
            # protections without changing the shared session or any GET.
            request_options["middlewares"] = (*self.session._middlewares, _single_hold_write)
        for attempt in range(2):
            self.check_active()
            self._check_grace_write(body)
            self._check_api_limit()
            try:
                token = await self.auth.access_token()
            except ResideoError:
                self.telemetry.event("authorization_unavailable")
                raise
            self.check_active()
            # A concurrent request may have been throttled during token refresh.
            self._check_api_limit()
            headers = {
                "Authorization": f"Bearer {token}",
                "Ocp-Apim-Subscription-Key": APP_SUBSCRIPTION,
                "ActivityId": str(uuid4()),
                "AppVer": "6.21.1",
                "User-Agent": USER_AGENT,
                "MobileClientTime": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S"),
                "Accept": "application/json",
                "Content-Type": "application/json; charset=utf-8",
            }
            payload = body
            timeout = TIMEOUT
            if isinstance(body, ScheduleWrite):
                # Token acquisition (also after 401) can yield to discovery.
                # Recheck the exact request before every transmission.
                self._current_schedule_device(body.target)
                if body.target.scope != body.reviewed_scope:
                    raise CommandError("Device identity changed. Reload the schedule")
                if isinstance(body, ProfileWrite) and (
                    body.token is not getattr(self.auth, "token", None)
                    or body.generation != self.location_generation
                ):
                    raise RecheckProfile()
                payload = dict(body)
            elif isinstance(body, ControlWrite):
                self._check_control(body.target)
                if timed:
                    timeout = aiohttp.ClientTimeout(total=timed.write_budget(TIMEOUT.total))
                if body.generation is not None and (
                    body.generation != self.location_generation
                    or body.token is not getattr(self.auth, "token", None)
                ):
                    raise CommandError("Thermostat information changed. Refresh before retrying")
                payload = dict(body)
            elif isinstance(body, FanWrite):
                self._check_fan_target(body.target)
                if (
                    body.generation != self.location_generation
                    or body.token is not getattr(self.auth, "token", None)
                ):
                    raise RecheckFan()
                payload = dict(body)
            status = None
            started = perf_counter()
            try:
                self.check_active()
                self._check_grace_write(body)
                if poll is not None:
                    if poll.generation < self.location_generation:
                        raise InvalidResponse("A newer location update has superseded this poll")
                    poll.remaining -= 1
                if timed:
                    timed.delivery = "unknown"
                async with self.session.request(
                    method,
                    BASE_URL + path,
                    headers=headers,
                    json=payload,
                    timeout=timeout,
                    allow_redirects=False,
                    **request_options,
                ) as response:
                    status = response.status
                    if timed:
                        if 200 <= status < 300:
                            timed.delivery = "accepted"
                        elif 300 <= status < 500 and status != 408:
                            timed.delivery = "rejected"
                    self.telemetry.response(category, method, status, perf_counter() - started)
                    # A late 429 still applies to the account across reloads.
                    if response.status != 429:
                        self.check_active()
                    if response.status == 401:
                        if attempt or (isinstance(body, (FanWrite, ProfileWrite)) and body.renewed):
                            raise AuthenticationError("Resideo rejected the renewed authorization")
                        self.telemetry.event("authorization_renewal")
                        try:
                            await self.auth.access_token(rejected_token=token)
                        except ResideoError:
                            self.telemetry.event("authorization_unavailable")
                            raise
                        if poll is not None and not poll.remaining:
                            # Keep the renewed token for the next poll. No third GET.
                            raise CannotConnect("Authorization renewed. Waiting for the next account poll")
                        if isinstance(body, ProfileWrite):
                            raise RecheckProfile(unauthorized=True)
                        if heating and not timed:
                            # Renew credentials for future requests but never
                            # automatically send a heating command a second time.
                            self._check_control(body.target)
                            raise CommandError("Authorization renewed. Check the thermostat before retrying")
                        if isinstance(body, ControlWrite) and body.generation is not None:
                            # The hold plan is bound to a specific authorized
                            # read. Do not replay it after token renewal.
                            raise CommandError("Authorization renewed. Refresh before retrying the hold")
                        if isinstance(body, FanWrite):
                            # A fan payload includes hold information. Re-read it
                            # before deciding whether any command is still needed.
                            raise RecheckFan(unauthorized=True)
                        continue
                    if response.status == 429:
                        pause = retry_seconds(response.headers.get("Retry-After"))
                        self.telemetry.event("rate_limited")
                        raise self.api_limit.limited(pause)
                    if response.status == 403:
                        # Terms must be accepted by the user in the official app.
                        raise InteractionRequired(
                            "Resideo denied access; check sign-in and pending terms in the app"
                        )
                    if response.status == 408 and method == "GET":
                        # An HTTP request timeout is transient for a read only.
                        # Do not replay a possibly delivered write.
                        self.telemetry.event("http_read_timeout")
                        raise CannotConnect("Resideo API request timed out (HTTP 408)")
                    if response.status >= 500:
                        raise CannotConnect("Resideo API is temporarily unavailable")
                    if timed:
                        if status == 408:
                            raise CannotConnect("Heating hold delivery is unknown (HTTP 408)")
                        if timed.delivery == "rejected":
                            raise CommandError(f"Resideo rejected the command (HTTP {status})")
                        # The PUT response is an acknowledgment only. Do not
                        # mistake a malformed body or an echo for device state.
                        if timed.delivery == "accepted":
                            return None
                    try:
                        text = await response.text()
                        self.check_active()
                    except UnicodeError:
                        # Error status and retry policy remain authoritative even
                        # when the optional validation body cannot be decoded.
                        if 200 <= response.status < 300:
                            message = "Resideo returned an unreadable API response"
                            if method != "GET":
                                message += "; command delivery may be unknown"
                            raise InvalidResponse(message) from None
                        text = ""
                    if not 200 <= response.status < 300:
                        if method != "GET":
                            message = f"Resideo rejected the command (HTTP {response.status})"
                            if path.endswith(("/ThermostatSchedule", "/dhw/schedule", "/Schedule/Status")):
                                message += ": " + schedule_validation_detail(text)
                            # Priority 400: preserve only finite allowlisted hints. Never
                            # expose server-controlled message text or codes to HA/logs.
                            if method == "PUT" and path.endswith("/priority") and response.status in (400, 422):
                                fmt, reason, field = priority_error_evidence(text)
                                err = CommandError(message)
                                err.priority_response_format = fmt
                                err.priority_validation_reason = reason
                                err.priority_validation_field = field
                                raise err
                            raise CommandError(message)
                        raise InvalidResponse(f"Resideo API returned HTTP {response.status}")
                    if not text.strip():
                        if method == "GET":
                            raise InvalidResponse("Resideo returned an empty API response")
                        return None
                    try:
                        return json.loads(text)
                    except (ValueError, RecursionError):
                        raise InvalidResponse("Resideo returned an invalid JSON response") from None
            except (TimeoutError, aiohttp.ClientError) as exc:
                err = exc.__cause__ if isinstance(exc, _InterruptedHoldWrite) else exc
                self.telemetry.event("timeout" if isinstance(err, TimeoutError) else "transport_error")
                self.telemetry.transport_failure(category, method, err, status, perf_counter() - started)
                if (
                    not attempt and method == "GET" and category == "locations"
                    and (status is None or 200 <= status < 300)
                    and type(err) in TRANSIENT_READ_ERRORS
                ):
                    raise _InterruptedLocationsRead("Cannot reach Resideo") from err
                # A timed-out write may already have executed. Never replay it.
                message = "Cannot reach Resideo"
                if method != "GET":
                    message += "; command delivery may be unknown"
                raise CannotConnect(message) from err
        raise AuthenticationError("Sign in to Resideo again")

    async def set_room_priority(
        self, device_id: str, priority_type: str, selected_rooms: list[int],
    ) -> None:
        """Send one validated FlyCatcher priority write, never auto-retry.

        "All rooms" is a PickARoom command with every reported room ID.
        The standalone WholeHouse legacy command returned HTTP 400 and is
        deliberately unavailable. The FollowMe write follows APK 6.21.2
        Gson SerializedName annotations: SetPriorityRequest.priority is
        "currentPriority" and Priority.type is "priorityType". The app's
        null selectedRooms value is omitted by its default Gson serializer.
        A manual change while following the schedule uses a temporary hold.
        """
        if priority_type not in ("FollowMe", "PickARoom"):
            raise CommandError("Unsupported priority write; use PickARoom for All rooms")
        if (not isinstance(selected_rooms, list)
                or any(type(r) is not int for r in selected_rooms)
                or len(set(selected_rooms)) != len(selected_rooms)):
            raise CommandError("Room selection must contain distinct room IDs")
        target = ControlTarget(self._device(device_id), "priority")
        async with self._command_lock:
            device = self._device(device_id)
            if not device.supports_rooms or device.room_priority is None:
                raise CommandError("FlyCatcher room priority has not been discovered")
            valid_ids = {rid for rid, _ in device.room_priority.room_names}
            if priority_type == "PickARoom":
                if not selected_rooms or any(r not in valid_ids for r in selected_rooms):
                    raise CommandError("Choose one or more rooms reported by the thermostat")
                # This exact body has been verified with real FlyCatcher
                # single-room and multi-room selections. Do not alter it.
                shape = "currentPriority_pick"
                status_label = status_origin = "none"
                body: dict[str, Any] = {
                    "currentPriority": {
                        "priorityType": "PickARoom",
                        "selectedRooms": sorted(selected_rooms),
                    }
                }
            else:
                if selected_rooms:
                    raise CommandError("Follow Me does not accept a room selection")
                # Android 6.21.2 DEX: Ly9/u.F constructs SetPriorityRequest.
                # Gson @SerializedName on SetPriorityRequest.priority is
                # "currentPriority"; Priority.type is "priorityType".
                # Loa/d.c returns null for FollowMe and the app constructs
                # a default Gson, which omits null object fields. So omit
                # selectedRooms; don't send the old "priority" / "type" keys.
                shape = "currentPriority_follow_me"
                status = device.room_priority.hold_status
                status_origin = "priority_get"
                thermostat_status = device.values.get("thermostatSetpointStatus")
                if status is None or (
                    status == "NoHold" and thermostat_status in ROOM_PRIORITY_HOLDS
                ):
                    status = thermostat_status
                    status_origin = "thermostat_fallback"
                if status == "NoHold" and device.schedule_enabled is not False:
                    # The running schedule can immediately restore its own room priority.
                    status = "TemporaryHold"
                    status_origin = "schedule_override"
                if status not in ("NoHold", *ROOM_PRIORITY_HOLDS):
                    raise CommandError(
                        "Resideo priority hold status is unknown; Follow Me was not sent"
                    )
                status_label = status
                body = {
                    "currentPriority": {"priorityType": "FollowMe"},
                    "status": status,
                }
                if status == "HoldUntil":
                    until = device.room_priority.hold_until
                    if status_origin == "thermostat_fallback" or not until:
                        until = device.values.get("holdUntil") or until
                    if not isinstance(until, str) or not until.strip():
                        raise CommandError(
                            "HoldUntil expiration is unknown; Follow Me was not sent"
                        )
                    body["holdUntil"] = until
            try:
                await self._write_control(
                    target,
                    "PUT", self._path(device, "priority", "v1/"), body,
                )
            except (CommandError, CannotConnect, RateLimited, AuthenticationError,
                    InteractionRequired) as err:
                # Never log server response text, request bodies, secret IDs,
                # authentication data or room names.
                match = re.search(r"HTTP (\d{3})", str(err)) if isinstance(err, CommandError) else None
                _LOGGER.warning(
                    "FlyCatcher room priority write failed "
                    "(mode=%s, room_count=%d, http=%s, category=%s, "
                    "request_shape=%s, hold_status=%s, status_source=%s, "
                    "response_format=%s, validation_hint=%s, field_hint=%s)",
                    priority_type, len(selected_rooms),
                    match.group(1) if match else "none", type(err).__name__,
                    shape, status_label, status_origin,
                    getattr(err, "priority_response_format", "unknown"),
                    getattr(err, "priority_validation_reason", "unknown"),
                    getattr(err, "priority_validation_field", "none"),
                )
                raise
            _LOGGER.debug(
                "FlyCatcher room priority request accepted "
                "(mode=%s, hold_status=%s, status_source=%s)",
                priority_type, status_label, status_origin,
            )

    def _device(self, device_id: str) -> Thermostat:
        device = self.devices.get(device_id)
        if device is None:
            raise CommandError("The thermostat is no longer in this Resideo account")
        if not device.online:
            raise CommandError("The thermostat is offline")
        return device

    @staticmethod
    def _path(device: Thermostat, suffix: str, version: str = "") -> str:
        return f"api/{version}locations/{quote(device.location_id, safe='')}/devices/{quote(device.device_id, safe='')}/{suffix}"

    def _check_control(self, target: ControlTarget) -> None:
        self.check_active()
        target.check(
            self._device(target.device_id), self.observed_device(target.device_id), self.capabilities
        )

    async def _write_control(self, target: ControlTarget, method: str, path: str, body: dict) -> None:
        self._check_control(target)
        await self._request(method, path, ControlWrite(body, target))

    async def set_mode(self, device_id: str, mode: str) -> None:
        target = ControlTarget(self._device(device_id), "mode")
        async with self._command_lock:
            device = self._device(device_id)
            if mode not in device.allowed_modes:
                raise CommandError("This operating mode is not supported by the thermostat")
            await self._write_control(
                target,
                "PUT", self._path(device, "thermostat/Mode"), {"thermostatMode": mode}
            )

    async def set_fan_mode(self, device_id: str, mode: str) -> None:
        """Serialize reversals per thermostat without blocking other units during waits."""
        device = self._device(device_id)
        location = device.location_id
        family = device.fan_family
        control = ControlTarget(device, "fan") if family == "jasper" else None
        target = None
        if family == "flycatcher":
            target = FanTarget(location, device_id, mode)
            target.check(device, self.capabilities.internal_hash(device_id))
        async with self._fan_locks.setdefault(device_id, asyncio.Lock()):
            # Expiry permits a later command to start afresh. It cannot prove
            # that a reversal already being checked has taken effect. Keep
            # this snapshot across all retries, even if a poll clears it.
            key = (location, device_id)
            pending = self._pending_fan.get(key)
            if pending and time.monotonic() >= pending.expires:
                self._pending_fan.pop(key)
                pending = None
            for delay in (0, *_FAN_RECHECK_DELAYS):
                if delay:
                    await asyncio.sleep(delay)
                async with self._command_lock:
                    device = self._device(device_id)
                    if (
                        device.location_id != location or device.fan_family != family
                        or not device.can_control_fan or mode not in device.allowed_fan_modes
                    ):
                        raise CommandError("This fan mode is not supported by the thermostat")
                    path = self._path(device, "fan/changeableValues", "v2/")
                    if family == "jasper":
                        await self._write_control(control, "POST", path, {"mode": mode})
                        return
                    if target and await self._set_flycatcher_fan(target, path, pending):
                        return
            raise CommandError(
                "The previous fan change is still unconfirmed. Check the thermostat "
                "and retry after the next refresh. No new command was sent."
            )

    def _check_fan_target(self, target: FanTarget) -> None:
        target.check(
            self.observed_device(target.device_id),
            self.capabilities.internal_hash(target.device_id),
        )

    async def _set_flycatcher_fan(
        self, target: FanTarget, path: str, pending: PendingFan | None
    ) -> bool:
        """Return False only when a rapid reversal needs another cloud observation."""
        key = (target.location, target.device_id)
        renewed = False
        # Bound preflight retries if discovery keeps overtaking the fan request.
        # Never replay an ambiguous write. Only a definite 401 permits a retry.
        for _ in range(3):
            self._check_fan_target(target)
            generation = self.location_generation
            sequence = self.begin_location_read()
            token = getattr(self.auth, "token", None)
            devices = await self._read_command_locations(sequence)
            self._check_fan_target(target)
            try:
                current = target.check(
                    devices.get(target.device_id),
                    self.capabilities.internal_hash(target.device_id),
                )
            except (CommandError, InvalidResponse):
                self.note_location_read(sequence, devices, rejected=target.device_id)
                raise
            if generation != self.location_generation or token is not getattr(self.auth, "token", None):
                continue
            self.note_location_read(sequence, devices)
            observed = current.fan_mode
            if observed is None:
                raise CommandError("Cannot confirm the current fan mode. No write was sent.")
            if pending and pending.mode == observed:
                self._pending_fan.pop(key, None)
                pending = None

            # Android skips unchanged selections. During a rapid reversal a
            # stale response can still show the selection before the first write.
            if observed == target.mode:
                return pending is None
            if pending and pending.mode == target.mode:
                return True
            body = FanWrite(
                {"mode": target.mode, **flycatcher_fan_hold(current)},
                target,
                generation,
                token,
                renewed,
            )
            try:
                await self._request("POST", path, body)
            except RecheckFan as err:
                renewed = renewed or err.unauthorized
                continue
            # Do not attach a delayed acknowledgement to a replacement device.
            self._check_fan_target(target)
            self._pending_fan[key] = PendingFan(
                target.mode, time.monotonic() + _FAN_PENDING_SECONDS
            )
            return True
        raise CommandError("Thermostat data changed during the fan request. Refresh and retry.")

    async def set_temperature(
        self,
        device_id: str,
        *,
        heat: float | None = None,
        cool: float | None = None,
        hold: str = "TemporaryHold",
    ) -> None:
        target = ControlTarget(self._device(device_id), "temperature")
        async with self._command_lock:
            device = self._device(device_id)
            method, path, body = self._temperature_command(device, heat, cool, hold)
            await self._write_control(target, method, path, body)

    def _temperature_command(self, device, heat, cool, hold):
        """Build the validated temperature request; FlyCatcher uses native holds."""
        if hold not in ("TemporaryHold", "PermanentHold"):
            raise CommandError("Unsupported temperature hold type")
        flycatcher = device.fan_family == "flycatcher"
        plan = flycatcher_hold(device, hold, temperature=True) if flycatcher else None
        hold_fields = plan.fields(temperature=True) if plan is not None else {"thermostatSetpointStatus": hold}
        if heat is None and cool is None:
            raise CommandError("A temperature is required")
        if heat is not None:
            heat = device.validate_temperature(heat, "heat")
            if not any(mode in device.allowed_modes for mode in ("Heat", "Auto", "AutoHeat")):
                raise CommandError("The thermostat does not support heating")
        if cool is not None:
            cool = device.validate_temperature(cool, "cool")
            if not any(mode in device.allowed_modes for mode in ("Cool", "Auto", "AutoCool")):
                raise CommandError("The thermostat does not support cooling")
        if device.in_auto_mode and (heat is None or cool is None):
            raise CommandError("Both temperature limits are required in automatic mode")
        if heat is not None and cool is not None:
            if not device.supports_temperature_range:
                raise CommandError(
                    "A temperature range requires automatic heating/cooling mode"
                )
            gap = number(device.thermostat.get("deadband"))
            if gap is None or gap < 0:
                raise CommandError("Resideo did not report a valid heating/cooling deadband")
            if heat >= cool or cool - heat < gap:
                raise CommandError(
                    "Heating and cooling limits violate the thermostat's deadband"
                )
            body = {
                "autoChangeoverActive": True,
                "heatSetPoint": device.temperature_to_wire(heat),
                "coolSetPoint": device.temperature_to_wire(cool),
                "mode": auto_setpoint_mode(device) if flycatcher else "Auto",
                **hold_fields,
                "unit": device.unit,
            }
            return "POST", self._path(device, "thermostat/changeableValues"), body
        body = {
            "thermostatSetpoint": device.temperature_to_wire(
                heat if heat is not None else cool
            ),
            **hold_fields,
            "unit": device.unit,
        }
        suffix = "thermostat/HeatSetpoint" if heat is not None else "thermostat/Coolsetpoint"
        return "PUT", self._path(device, suffix, "v2/"), body

    async def set_hold(self, device_id: str, status: str) -> None:
        device = self._device(device_id)
        if status == "TemporaryHold" and device.fan_family == "jasper" and device.heating_only:
            await self.set_heating_hold(JasperHold(device))
            return
        flycatcher = device.fan_family == "flycatcher"
        target = ControlTarget(device, "flycatcher_hold" if flycatcher else "hold")
        async with self._command_lock:
            if status not in ("NoHold", "PermanentHold", "TemporaryHold"):
                raise CommandError("Unsupported hold status")
            device = self._device(device_id)
            if flycatcher:
                await self._set_flycatcher_hold(target, status)
                return
            body = {"Status": status}
            next_period = device.values.get("nextPeriodTime")
            if status == "TemporaryHold" and isinstance(next_period, str) and next_period:
                body["HoldUntil"] = next_period
            await self._write_control(target, "PUT", self._path(device, "hold"), body)

    async def _hold_preflight(self, target: ControlTarget) -> tuple[Thermostat, int]:
        """Bind one hold request to an independent, fresh account observation."""
        self._check_control(target)
        self.check_write_ready(target.device_id, False)
        generation = self.location_generation
        sequence = self.begin_location_read()
        devices = await self._read_command_locations(sequence)
        self.check_active()
        if generation != self.location_generation:
            raise CommandError("Thermostat information changed. Refresh before retrying")
        current = devices.get(target.device_id)
        try:
            if (
                current is None or current.heating_observation_reason is not None
                or current.fan_family != target.family
            ):
                raise CommandError("Cannot confirm the thermostat for hold change")
            target.target.check_device(current, capabilities=self.capabilities)
        except (CommandError, ScheduleTargetChanged):
            self.note_location_read(sequence, {}, rejected=target.device_id)
            raise CommandError("Thermostat information changed. Refresh before retrying") from None
        self.note_location_read(sequence, {target.device_id: current})
        self._check_control(target)
        return current, generation

    async def set_heating_hold(self, target: JasperHold) -> None:
        """Android y9/u.E routes legacy Jasper to y9/w.i, not the T10 /hold PUT."""
        async with self._command_lock:
            current, generation = await self._hold_preflight(target)
            if target.verify_schedule:
                schedule = await self._read_schedule(target.target)
                if schedule.get("scheduleType") != "Timed":
                    raise CommandError("A temporary heating hold requires an active timed schedule")
            if target.matches(current):
                target.delivery = "already_set"
                return
            # Reuse the normal setpoint bounds, unit conversion and Heat endpoint.
            method, path, body = self._temperature_command(current, target.heat, None, "TemporaryHold")
            body.update(target.plan.fields(temperature=True))
            await self._request(method, path, ControlWrite(
                body, target, generation=generation, token=getattr(self.auth, "token", None),
            ))

    async def _set_flycatcher_hold(self, target: ControlTarget, status: str) -> None:
        """Use the APK's dedicated FlyCatcher hold-only route."""
        current, generation = await self._hold_preflight(target)
        plan = flycatcher_hold(current, status, temperature=False)
        if native_hold_matches(current, plan):
            return
        # Never resend setpoints, turn on HVAC or modify the schedule for a
        # preset. Recheck the authorization/discovery generation at dispatch.
        await self._request("PUT", self._path(current, "hold"), ControlWrite(
            plan.fields(temperature=False), target, generation=generation,
            token=getattr(self.auth, "token", None),
        ))

    def _hot_water_device(self, device_id: str) -> Thermostat:
        device = self._device(device_id)
        zone = device.hot_water
        if zone is None:
            raise CommandError("This thermostat has no hot-water zone")
        if not zone.online:
            raise CommandError("The hot-water zone is offline")
        if not zone.can_control:
            raise CommandError("Hot-water control is supported only for legacy Jasper thermostats")
        return device

    async def set_hot_water_mode(self, device_id: str, mode: str) -> None:
        """Use the app's permanent switch or resume-schedule command.

        The path uses the PARENT thermostat ID, not dhwZone.deviceId.
        APK 6.21.1: Ce/c.Q0, Ce/c.m, ta/h.N3 and ta/h.onActivityResult.
        """
        target = ControlTarget(self._device(device_id), "water")
        async with self._command_lock:
            if mode not in ("auto", "on", "off"):
                raise CommandError("Unsupported hot-water operating mode")
            device = self._hot_water_device(device_id)
            if mode == "auto":
                suffix, body = "dhw/scheduleStatus", {"scheduleStatus": "Resume"}
            else:
                suffix = "dhw/systemSwitch"
                body = {"systemSwitch": "Heat" if mode == "on" else "Off"}
            await self._write_control(target, "PUT", self._path(device, suffix, "v3/"), body)

    async def boost_hot_water(self, device_id: str, duration: int = 30) -> None:
        """Start a timed boost; minutes are encoded as boostTime, not boostDuration."""
        target = ControlTarget(self._device(device_id), "water")
        async with self._command_lock:
            if type(duration) is not int or duration not in DHW_BOOST_MINUTES:
                raise CommandError("Hot-water boost duration must be 30, 60 or 90 minutes")
            device = self._hot_water_device(device_id)
            await self._write_control(
                target,
                "PUT", self._path(device, "dhw/state", "v3/"),
                {"dhwState": "On", "boostTime": duration},
            )

    async def cancel_hot_water_boost(self, device_id: str) -> None:
        """Send the app's turnHotWaterOff request, distinct from permanent off."""
        target = ControlTarget(self._device(device_id), "water")
        async with self._command_lock:
            device = self._hot_water_device(device_id)
            await self._write_control(
                target,
                "PUT", self._path(device, "dhw/state", "v3/"), {"dhwState": "Off"}
            )
