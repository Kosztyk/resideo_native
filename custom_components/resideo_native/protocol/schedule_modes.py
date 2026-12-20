"""Per-thermostat Timed/Geofence selection and native schedule On/Off."""

from urllib.parse import quote

from .errors import CommandError, ResideoError
from .schedule_readback import verification_result, verify_readback
from .schedule_rules import (
    DAYS,
    geofence_profile,
    geofence_settings,
    retained_settings_match,
    sleep_readback_matches,
)
from .schedule_target import ScheduleTarget, ScheduleTargetChanged, ScheduleWrite
from .schedules import present, replacement_clocks, time_value, timed_body


class ScheduleModesMixin:
    async def set_schedule_mode(self, device_id, mode, expected_revision, *, confirm_change=False, days=None, geofence=None):
        target = ScheduleTarget(self._schedule_device(device_id, False), False)
        if target.dual:
            raise CommandError("Schedule mode and status controls require a heating-only Jasper thermostat")
        async with self._command_lock:
            try:
                raw = await self._read_schedule(target)
                device = self._current_schedule_device(target)
                target.check_revision(raw, expected_revision)
                if mode not in ("Timed", "Geofence"):
                    raise CommandError("Choose Timed or Geofence; use the schedule On/Off switch to enable or disable it")
                if confirm_change is not True:
                    raise CommandError("Confirm the schedule type change before saving")
                if raw.get("scheduleType") not in ("Timed", "Geofence", "None") or raw.get("scheduleSubType") not in ("EMEA", "None", None):
                    raise CommandError("Only EMEA heating schedules support these controls")
                if mode == "Timed":
                    if geofence is not None:
                        raise CommandError("Geofence temperatures do not belong to a Timed request")
                    if days is None:
                        stored = present(raw, device, False)["days"]
                        if not any(stored.values()):
                            raise CommandError("No stored timed periods returned; enter your routine or import a backup")
                        # Omitting days explicitly restores the stored routine.
                        days = {
                            d: [
                                {**p, "source_time": p["time"]}
                                for p in sorted(stored.get(d, []), key=lambda row: time_value(row["time"]))
                            ]
                            for d in DAYS
                        }
                    if not isinstance(days, dict) or set(days) != set(DAYS):
                        raise CommandError("Switching to Timed requires all seven day lists; empty days are allowed")
                    body = timed_body(raw, days, device)
                    fresh = replacement_clocks(raw, days)
                else:
                    if days is not None:
                        raise CommandError("Timed days do not belong to a Geofence request")
                    settings = geofence_settings(raw, device, geofence)
                    body = {"scheduleType": "Geofence", "deviceIDs": [device_id], "geoFenceSchedule": settings}
            except CommandError as err:
                raise CommandError(f"{err}; no write was sent") from err
            path = f"api/v3/locations/{quote(device.location_id, safe='')}/ThermostatSchedule"
            await self._request("PUT", path, ScheduleWrite(body, target))
            if mode == "Timed":
                return await self._verify_written_schedule(device, body, False, target, previous=raw, fresh=fresh)
            def matches(result):
                return (
                    result.get("scheduleType") == "Geofence"
                    and geofence_profile(body, device, display=False) == geofence_profile(result, device, display=False)
                    and sleep_readback_matches(settings, result.get("geoFenceSchedule"), device)
                    and all(
                        retained_settings_match(settings.get(key), result["geoFenceSchedule"].get(key))
                        for key in ("homePeriod", "awayPeriod", "sleepMode")
                    )
                )
            return await self._verify_written_schedule(device, body, False, target, matches, previous=raw)

    async def set_schedule_enabled(self, device_id, enabled, expected_revision):
        """Use the app's Schedule/Status endpoint, not thermostat hold commands."""
        target = ScheduleTarget(self._schedule_device(device_id, False), False)
        if target.dual:
            raise CommandError("Schedule mode and status controls require a heating-only Jasper thermostat")
        async with self._command_lock:
            try:
                raw = await self._read_schedule(target)
                device = self._current_schedule_device(target)
                target.check_revision(raw, expected_revision)
                if type(enabled) is not bool:
                    raise CommandError("enabled must be a boolean")
                if raw.get("scheduleType") not in ("Timed", "Geofence", "None") or raw.get("scheduleSubType") not in ("EMEA", "None", None):
                    raise CommandError("Load a supported heating schedule status first")
                # A status-only toggle does not edit/create a routine. Do not
                # reject an existing sparse week or a disabled `None` response.
                # Period-edit validation belongs to the timed writer only.
                if not device.location_id.isdecimal():
                    raise CommandError("Resideo did not report a numeric location ID")
            except CommandError as err:
                raise CommandError(f"{err}; no write was sent") from err
            status = "Resume" if enabled else "Pause"
            # Gson's ScheduleOnOffRequestModel serializes its unannotated
            # location field as `a`, plus @SerializedName DeviceIds/ScheduleStatus.
            body = {"a": int(device.location_id), "DeviceIds": [device_id], "ScheduleStatus": status}
            path = f"api/v2/locations/{quote(device.location_id, safe='')}/Schedule/Status"
            await self._request("PUT", path, ScheduleWrite(body, target))

            async def read():
                generation = self.location_generation
                sequence = self.begin_location_read()
                devices = await self._read_command_locations(sequence)
                observed = devices.get(device_id)
                try:
                    if not observed or not observed.online or observed.location_id != device.location_id:
                        raise CommandError("The thermostat is unavailable at the requested location")
                    target.check_device(observed, status_only=True, capabilities=self.capabilities)
                except (ScheduleTargetChanged, CommandError):
                    self.note_location_read(sequence, devices, rejected=device_id)
                    raise
                if generation != self.location_generation:
                    raise CommandError("A newer location update arrived during verification")
                self._current_schedule_device(target)
                # The status response can omit the model even though the
                # refreshed schedule still uses Fahrenheit on the wire.
                self.note_location_read(sequence, devices)
                return observed

            observed, verified, attempts, error = await verify_readback(
                read, lambda current: current.schedule_enabled is enabled,
            )
            refreshed = False
            if verified:
                try:
                    raw = await self._read_schedule(target)
                    refreshed = True
                except (ScheduleTargetChanged, CommandError) as err:
                    verified = False
                    error = str(err)
                except ResideoError:
                    pass
            # Interpret the routine with the units used for its revision. A
            # status-only response can omit the model or display preference.
            actual = present(raw, device, False, target=target)
            if observed:
                actual["schedule_following"] = observed.schedule_following(raw.get("scheduleType"))
            actual["schedule_enabled"] = observed.schedule_enabled if observed else None
            actual["schedule_status"] = observed.raw.get("scheduleStatus") if observed else None
            if observed is None and raw.get("scheduleType") != "None":
                actual["schedule_following"] = None
            result = verification_result(actual, verified, attempts, error)
            result["verification_scope"] = "native_schedule_status"
            result["schedule_content_refreshed"] = refreshed
            if verified and not refreshed:
                result.update(write_supported=False, message="Native schedule On/Off was confirmed, but the routine could not be refreshed. Load from Resideo before editing.")
            return result
