"""Interpret the legacy CHAPI thermostat model recovered from APK 6.21.1."""

from __future__ import annotations

from dataclasses import dataclass, field
from math import isfinite
from typing import Any

from .errors import CommandError, InvalidResponse
from .hot_water import HotWaterZone
from .rooms import RoomAccessory, RoomPriority

# APK framework/utils/r.java and p373qi/d.java g()/u(): these legacy
# models exchange absolute temperatures in Fahrenheit. thermostat.units is
# the preferred display setting, also retained in outgoing command bodies.
FAHRENHEIT_WIRE_MODELS = frozenset(
    {"flycatcher", "jasper", "storm", "focus pro", "houdini", "blackbeard"}
)


# Android 6.21.2 fan endpoint; FollowSchedule is intentionally not writable
# until its schedule/hold semantics are verified on hardware.
FAN_MODE_MAP = {"Auto": "auto", "On": "on", "Circulate": "diffuse"}
HA_TO_NATIVE_FAN_MODE = {ha: native for native, ha in FAN_MODE_MAP.items()}
COOLING_MODES = frozenset({"Cool", "Auto", "AutoHeat", "AutoCool"})
_HEATING_MODES = frozenset({"Off", "Heat", "EmergencyHeat"})
# Android 6.21.2 hd/B also allows SouthernAway alongside Heat and Cool.
_DUAL_SCHEDULE_MODES = _HEATING_MODES | COOLING_MODES | {"SouthernAway"}
# Additional non-Jasper marketing labels in the app's Na/e thermostat variants.
OTHER_SCHEDULE_MODELS = frozenset({
    "t10+ pro", "d6 pro", "honeybadger", "t6r dh wireless", "m5", "m5 classic",
    "focus pro 7000",
})
_COOLING_SIGNALS = {mode.casefold() for mode in COOLING_MODES} | {"cooling"}
FLYCATCHER_MODEL_NAMES = frozenset({"t9", "t10", "t10 pro"})
_MARKETING_NAMES = FLYCATCHER_MODEL_NAMES | {"t5", "t5+", "t6", "t6r", "t6 pro", "t6h700rw4011"}
GENERIC_DEVICE_TYPES = frozenset({"", "thermostat", "stat", "unknown", "lcc", "tcc"})


def _mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _reported_bool(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None


def number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        result = float(value)
        return result if isfinite(result) else None
    except (TypeError, ValueError, OverflowError):
        return None


@dataclass
class Thermostat:
    location_id: str
    location_name: str
    device_id: str
    raw: dict[str, Any]
    room_accessories: dict[str, RoomAccessory] = field(default_factory=dict)
    room_priority: RoomPriority | None = None
    location_time_zones: tuple[str, ...] = ()
    retained_modes: tuple[str, ...] = ()
    observed_cooling: bool = False
    retained_fahrenheit_wire: bool = False
    uncertain_wire: bool = False
    trusted_retained_modes: bool = False
    retained_internal_hash: str | None = None
    retained_zone_internal_hash: str | None = None
    retained_control_family: str | None = None
    retained_dual_conflict: bool = False

    @property
    def supports_rooms(self) -> bool:
        """The Android application exposes rooms for FlyCatcher-family models."""
        return any(
            str(self.raw.get(field) or "").strip().casefold().startswith("flycatcher")
            for field in ("deviceType", "deviceModel")
        )

    @property
    def name(self) -> str:
        settings = self.raw.get("deviceSettings") or {}
        return str(
            self.raw.get("userDefinedDeviceName")
            or settings.get("userDefinedName")
            or self.raw.get("name")
            or "Thermostat"
        )

    @property
    def model(self) -> str:
        return str(
            self.raw.get("deviceModel") or self.raw.get("deviceType") or "Honeywell Home thermostat"
        )

    @property
    def thermostat(self) -> dict[str, Any]:
        return self.raw.get("thermostat") or {}

    @property
    def values(self) -> dict[str, Any]:
        return _mapping(self.thermostat.get("changeableValues"))

    @property
    def unit(self) -> str | None:
        """Preferred display unit, not necessarily the API's numeric unit."""
        units = self.thermostat.get("units")
        return units if units in ("Celsius", "Fahrenheit") else None

    @property
    def model_identifiers(self) -> tuple[str, ...]:
        """Only specific identifiers provide evidence about wire encoding."""
        values = (self.raw.get("deviceType"), self.raw.get("deviceModel"))
        return tuple(
            name
            for value in values
            if isinstance(value, str)
            and (name := value.strip().casefold()) not in GENERIC_DEVICE_TYPES
        )

    @property
    def reports_fahrenheit_family(self) -> bool:
        return any(
            name in FAHRENHEIT_WIRE_MODELS or name.startswith("flycatcher")
            for name in self.model_identifiers
        )

    @property
    def wire_unit(self) -> str | None:
        """Resolve encoding independently of the user's display preference."""
        if self.unit != "Celsius":
            return self.unit
        if self.reports_fahrenheit_family or self.retained_fahrenheit_wire:
            return "Fahrenheit"
        if self.uncertain_wire:
            return None
        # Without any family evidence, assuming the display unit can turn
        # 69.8 °F into a bogus 69.8 °C reading and corrupt command bounds.
        if any(name not in _MARKETING_NAMES for name in self.model_identifiers):
            return "Celsius"
        return None

    def _temperature_from_wire(self, value: Any) -> float | None:
        temperature = number(value)
        wire = self.wire_unit
        if temperature is None or wire is None:
            return None
        if wire == "Fahrenheit" and self.unit == "Celsius":
            return round((temperature - 32) * 5 / 9, 6)
        return temperature

    def temperature_to_wire(self, value: float) -> float:
        """Encode a validated setpoint in the same way as the official app."""
        wire = self.wire_unit
        if wire is None:
            raise CommandError("Cannot determine the thermostat temperature encoding")
        if wire == "Fahrenheit" and self.unit == "Celsius":
            return round(value * 9 / 5 + 32, 6)
        return value

    @property
    def online(self) -> bool:
        # Android DeviceResponse defaults isAlive to false. Only a literal
        # true is evidence of connectivity; null, missing and malformed are not.
        return self.raw.get("isAlive") is True

    @property
    def heating_observation_reason(self) -> str | None:
        """Classify a heating observation without inventing missing values.

        The DHW zone has its own data and must not become stale merely because
        the parent's *heating* setpoints are missing. Optional room, humidity,
        demand and fan telemetry do not participate in this check.
        """
        alive = self.raw.get("isAlive")
        if alive is not True:
            return "device_offline" if alive is False else "connectivity_unconfirmed"
        if self.unit is None:
            return "temperature_units_missing"
        raw_mode = self.values.get("mode")
        if not isinstance(raw_mode, str) or raw_mode not in _HEATING_MODES | COOLING_MODES:
            return "incomplete_device_data"
        mode = self.mode
        if mode in ("Heat", "EmergencyHeat", "Auto", "AutoHeat", "AutoCool") and self.setpoint("heat") is None:
            return "incomplete_device_data"
        if mode in ("Cool", "Auto", "AutoHeat", "AutoCool") and self.setpoint("cool") is None:
            return "incomplete_device_data"
        return None

    @property
    def hot_water(self) -> HotWaterZone | None:
        """Expose a nested DHW zone without adding it to the thermostat list."""
        zone = self.raw.get("dhwZone")
        if not isinstance(zone, dict) or not isinstance(zone.get("dhw"), dict):
            return None
        identifier = zone.get("deviceId") or zone.get("deviceID")
        if not isinstance(identifier, str) or not identifier.strip():
            return None
        if str(zone.get("deviceClass", "DHW")).casefold() != "dhw":
            return None
        return HotWaterZone(self, zone)

    @property
    def current_temperature(self) -> float | None:
        return self._temperature_from_wire(self.thermostat.get("indoorTemperature"))

    def setpoint(self, kind: str) -> float | None:
        value = self.values.get(f"{kind}Setpoint")
        # FlyCatcher can briefly report 0 °F while applying a priority change.
        if self.supports_rooms and number(value) == 0:
            return None
        return self._temperature_from_wire(value)

    @property
    def humidity(self) -> float | None:
        if self.raw.get("displayIndoorHumidity") is False:
            return None
        value = number(self.thermostat.get("indoorHumidity"))
        return value if value is not None and 0 <= value <= 100 else None

    @property
    def mode(self) -> str | None:
        if self.values.get("autoChangeoverActive") is True:
            return "Auto"
        value = self.values.get("mode")
        return value if isinstance(value, str) else None

    @property
    def declared_modes(self) -> tuple[str, ...]:
        modes = self.thermostat.get("allowedModes")
        # Filtering out invalid members could turn a truncated dual-system
        # declaration into a trusted heat-only one, including after reload.
        if not isinstance(modes, list) or not all(
            isinstance(mode, str) and mode and mode.strip() == mode for mode in modes
        ):
            return ()
        return tuple(modes)

    @property
    def malformed_modes(self) -> bool:
        modes = self.thermostat.get("allowedModes")
        return modes is not None and modes != [] and not self.declared_modes

    @property
    def cooling_evidence(self) -> bool:
        """Operating evidence can veto a schedule but never grant a mode."""
        modes = self.thermostat.get("allowedModes")
        signals = [self.mode, self.values.get("heatCoolMode"), self.operation]
        signals.extend(modes if isinstance(modes, list) else [modes])
        if any(
            isinstance(value, str) and value.strip().casefold() in _COOLING_SIGNALS
            for value in signals
        ):
            return True
        if self.declared_modes:
            return False
        # Some heat-only devices report placeholder zero cooling limits.
        # A usable range with a real setpoint on a partial poll is different.
        low = number(self.thermostat.get("minCoolSetpoint"))
        high = number(self.thermostat.get("maxCoolSetpoint"))
        target = number(self.values.get("coolSetpoint"))
        return (
            low is not None and high is not None and low < high
            and target is not None and target != 0 and low <= target <= high
        )

    @property
    def effective_modes(self) -> tuple[str, ...]:
        """Only capabilities reported for this device, independent of current mode."""
        return self.declared_modes or self.retained_modes

    @property
    def allowed_modes(self) -> list[str]:
        modes = self.effective_modes
        raw = self.thermostat.get("allowedModes")
        if isinstance(raw, list) and raw and not self.declared_modes:
            # Individual valid members remain visible to manual controls.
            # They do not replace the last complete capability declaration.
            reported = (mode for mode in raw if isinstance(mode, str) and mode)
            modes = tuple(dict.fromkeys((*modes, *reported)))
        if modes:
            # Preserve the current manual control on an incomplete poll, but
            # never promote an automatic operating state to a writable Auto.
            mode = self.mode
            if not self.declared_modes and mode in ("Heat", "Cool") and mode not in modes:
                return [*modes, mode]
            return list(modes)
        # Keep the legacy fallback only when there was no list at all.
        if isinstance(self.thermostat.get("allowedModes"), list):
            return []
        return [self.mode] if self.mode else []

    @property
    def heating_only(self) -> bool:
        """A partial poll with cooling evidence cannot prove heat-only support."""
        # A current Heat selection alone is sufficient for manual controls,
        # but cannot authorize a write that would omit a cooling schedule.
        modes = self.effective_modes
        return (
            (bool(self.declared_modes) or self.trusted_retained_modes)
            and not self.malformed_modes
            and "Heat" in modes
            and _HEATING_MODES.issuperset(modes)
            and not self.observed_cooling
            and not self.cooling_evidence
        )

    @property
    def dual_schedule(self) -> bool:
        """A known Jasper with declared Heat and Cool can query its schedule.

        Current operation, setpoints and a marketing name alone cannot establish
        support. Reuse the family check used by the fan API, which also handles
        generic device types with an explicit Jasper model. No fan is required.
        The schedule response determines whether the routine can be edited.
        """
        modes = self.effective_modes
        return (
            (bool(self.declared_modes) or self.trusted_retained_modes)
            and not self.malformed_modes
            and "Heat" in modes
            and "Cool" in modes
            and _DUAL_SCHEDULE_MODES.issuperset(modes)
            and self.fan_family == "jasper"
            and self.model.strip().casefold() not in OTHER_SCHEDULE_MODELS
            and self.retained_control_family != "flycatcher"
            and not self.retained_dual_conflict
        )

    @property
    def schedule_supported(self) -> bool:
        """Allow the editor to load a schedule independently of mode controls."""
        return self.dual_schedule or (
            str(self.raw.get("deviceType") or self.model).casefold() == "jasper"
            and self.heating_only
        )

    @property
    def in_auto_mode(self) -> bool:
        return self.mode in ("Auto", "AutoHeat", "AutoCool")

    @property
    def supports_temperature_range(self) -> bool:
        # HA Auto capability must be advertised even when the native
        # combined-setpoint request carries the current direction.
        return self.in_auto_mode and "Auto" in self.allowed_modes

    @property
    def operation(self) -> str | None:
        status = _mapping(self.thermostat.get("operationStatus"))
        mode = status.get("mode")
        return mode if isinstance(mode, str) else None

    @property
    def fan_settings(self) -> dict[str, Any]:
        """Legacy StatDeviceResponse.settings.fan (APK 6.21.2)."""
        return _mapping(_mapping(self.raw.get("settings")).get("fan"))

    @property
    def allowed_fan_modes(self) -> list[str]:
        modes = self.fan_settings.get("allowedModes")
        if not isinstance(modes, list):
            return []
        return list(dict.fromkeys(
            mode for mode in modes if isinstance(mode, str) and mode in FAN_MODE_MAP
        ))

    @property
    def fan_mode(self) -> str | None:
        mode = _mapping(self.fan_settings.get("changeableValues")).get("mode")
        # Keep a literal cloud Off visible in diagnostics while the writable
        # modes and Home Assistant selector remain limited to FAN_MODE_MAP.
        if mode == "Off" and self.fan_family == "flycatcher":
            return mode
        return mode if isinstance(mode, str) and mode in (*FAN_MODE_MAP, "FollowSchedule") else None

    @property
    def fan_family(self) -> str | None:
        """Select a verified command format only for unambiguous device families."""
        raw_type = self.raw.get("deviceType")
        raw_model = self.raw.get("deviceModel")
        if any(value is not None and not isinstance(value, str) for value in (raw_type, raw_model)):
            return None
        device_type = (raw_type or "").strip().casefold()
        model = (raw_model or "").strip().casefold()
        if device_type in GENERIC_DEVICE_TYPES:
            return model if model in ("jasper", "flycatcher") else None
        if device_type == "jasper":
            # Preserve Jasper's model fallback and conflicting-family safeguards.
            if (
                (model in FAHRENHEIT_WIRE_MODELS and model != "jasper")
                or model.startswith("flycatcher")
                or model in FLYCATCHER_MODEL_NAMES
            ):
                return None
            return "jasper"
        if device_type == "flycatcher" and (
            model in GENERIC_DEVICE_TYPES or model == "flycatcher" or model in FLYCATCHER_MODEL_NAMES
        ):
            return "flycatcher"
        return None

    @property
    def has_flycatcher_evidence(self) -> bool:
        """A marketing label alone can veto legacy writes but cannot enable T10 controls."""
        return self.supports_rooms or any(
            name in FLYCATCHER_MODEL_NAMES for name in self.model_identifiers
        )

    @property
    def climate_family_confirmed(self) -> bool:
        """A missing or inconsistent T9/T10 label must never select legacy writes."""
        if self.fan_family == "flycatcher":
            return True
        if self.retained_control_family == "flycatcher" or self.has_flycatcher_evidence:
            return False
        if any(
            self.raw.get(key) is not None and not isinstance(self.raw[key], str)
            for key in ("deviceType", "deviceModel")
        ):
            return False
        # Older Jasper and other legacy models can omit both labels on a
        # partial poll. Preserve their existing route only with identity evidence.
        return bool(self.model_identifiers or self.retained_control_family == "legacy")

    @property
    def can_control_fan(self) -> bool:
        """Advertise family capability. Validate live hold state at command time."""
        return self.fan_family is not None and bool(self.allowed_fan_modes)

    @property
    def fan_running(self) -> bool | None:
        """Actual reported activity, not the configured mode or a demand flag."""
        return _reported_bool(self.fan_settings.get("fanRunning"))

    @property
    def fan_request(self) -> bool | None:
        return _reported_bool(_mapping(self.thermostat.get("operationStatus")).get("fanRequest"))

    @property
    def circulation_fan_request(self) -> bool | None:
        return _reported_bool(_mapping(self.thermostat.get("operationStatus")).get("circulationFanRequest"))

    @property
    def schedule_enabled(self) -> bool | None:
        """Native schedule status is separate from the thermostat's hold."""
        status = self.raw.get("scheduleStatus")
        return {"Resume": True, "Pause": False}.get(status)

    def schedule_following(self, schedule_type: str | None) -> bool | None:
        if schedule_type == "None" or self.schedule_enabled is False:
            return False
        if schedule_type not in ("Timed", "Geofence"):
            return None
        hold = self.values.get("thermostatSetpointStatus")
        if self.schedule_enabled is True and hold in (
            "NoHold", "PermanentHold", "TemporaryHold", "HoldUntil",
        ):
            return hold == "NoHold"
        return None

    @property
    def advertised_time_step(self) -> int | None:
        """Return a valid increment actually reported by this thermostat."""
        value = self.raw.get("allowedTimeIncrements")
        if type(value) is int and 1 <= value <= 60 and 60 % value == 0:
            return value
        return None

    @property
    def schedule_time_step(self) -> int | None:
        """Only the schedule editor has a default when the increment is absent."""
        if self.raw.get("allowedTimeIncrements") is None:
            return 15
        return self.advertised_time_step

    def temperature_limits(self, kind: str) -> tuple[float | None, float | None]:
        prefix = "Heat" if kind == "heat" else "Cool"
        return self._temperature_from_wire(
            self.thermostat.get(f"min{prefix}Setpoint")
        ), self._temperature_from_wire(self.thermostat.get(f"max{prefix}Setpoint"))

    def validate_temperature(self, temperature: Any, kind: str) -> float:
        value = number(temperature)
        if value is None or self.wire_unit is None:
            raise CommandError("A valid temperature and thermostat temperature unit are required")
        low, high = self.temperature_limits(kind)
        # Refuse commands when a server schema change removes safety bounds.
        if low is None or high is None or low > high:
            raise CommandError("Resideo did not report valid temperature limits")
        if not low <= value <= high:
            raise CommandError("Requested temperature is outside the thermostat's limits")
        if not self.online:
            raise CommandError("The thermostat is offline")
        return value


@dataclass
class DiscoveryEvidence:
    """Identity-only use of filtered records from one full discovery response.

    Never publish these as devices, and never use them for commands. Keep
    explicit contradictions distinct from a genuinely absent record.
    """

    rejected: dict[str, tuple[str | None, dict[str, Any]]] = field(default_factory=dict)
    conflicts: set[str] = field(default_factory=set)
    # Anchor grace to the initial omission even if a supplemental read is slow.
    missing_since: dict[str, float] = field(default_factory=dict)


def _discovery_identifier(value: Any) -> str | None:
    if isinstance(value, str):
        return value.strip() or None
    return str(value) if type(value) is int else None


def parse_locations(
    payload: Any, *, evidence: DiscoveryEvidence | None = None,
) -> dict[str, Thermostat]:
    """Parse api/v4/locations (a top-level array), ignoring other products."""
    if not isinstance(payload, list):
        raise InvalidResponse("Resideo returned an unexpected locations response")
    result: dict[str, Thermostat] = {}
    seen: dict[str, tuple[str | None, dict[str, Any]]] = {}
    conflicts: set[str] = set()
    for location in payload:
        if not isinstance(location, dict):
            raise InvalidResponse("Resideo returned an invalid location")
        devices = location.get("devices", [])
        if not isinstance(devices, list):
            raise InvalidResponse("Resideo returned an invalid device list")
        location_id = location.get("locationID")
        zone = location.get("timeZone")
        if isinstance(zone, dict):
            zone = zone.get("ianaTimeZone") or zone.get("ianaTimeZoneId") or zone.get("id")
        for raw in devices:
            if not isinstance(raw, dict):
                continue
            if evidence is not None:
                aliases = {
                    _discovery_identifier(value) for key, value in raw.items()
                    if key.casefold() == "deviceid" and value is not None
                }
                identifiers = aliases - {None}
                for identifier in identifiers:
                    if (identifier in seen or len(aliases) > 1
                        or (location_id is not None and _discovery_identifier(location_id) is None)):
                        conflicts.add(identifier)
                    seen[identifier] = (_discovery_identifier(location_id), raw)
            if str(raw.get("deviceClass", "")).lower() != "thermostat":
                continue
            device_id = raw.get("deviceID")
            thermostat = raw.get("thermostat")
            if location_id is None or not device_id or not isinstance(thermostat, dict):
                # Do not expose devices routed to the newer Titan schema.
                continue
            # A null/truncated/malformed changeableValues record is incomplete
            # for this thermostat only. Keep the identity and independent DHW
            # data, but never treat it as a valid heating observation.
            identifier = str(device_id)
            result[identifier] = Thermostat(
                str(location_id), str(location.get("name", "")), identifier, raw,
                location_time_zones=tuple(
                    value for value in (location.get("ianaTimeZone"), zone) if isinstance(value, str) and value
                ),
            )
    if evidence is not None:
        evidence.rejected = {key: value for key, value in seen.items() if key not in result}
        evidence.conflicts = conflicts
        # Never use conflicting rows for discovery, command dispatch or confirmation.
        for key in conflicts:
            result.pop(key, None)
    return result
