"""Thermostat climate entities, with capability-based modes and safe setpoints."""

from __future__ import annotations

import re
from typing import Any

import probatio as vol
from homeassistant.components.climate import (
    PRESET_NONE,
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_platform
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import CONF_DEFAULT_HOLD, DEFAULT_HOLD, DOMAIN, SCHEDULE_EDITOR_PATH
from .coordinator import ResideoCoordinator
from .protocol import CommandError, Thermostat
from .protocol.control import active_setpoints, normalized_mode, temperature_matches
from .protocol.device import FAN_MODE_MAP, HA_TO_NATIVE_FAN_MODE, number
from .protocol.jasper_hold import BOOST_ROUNDING, JasperHold
from .protocol.thermostat_hold import flycatcher_hold, native_hold_matches
from .schedule_entity import ScheduleEntityMixin, register_schedule_actions

MODE_MAP = {
    "Off": HVACMode.OFF,
    "Heat": HVACMode.HEAT,
    "Cool": HVACMode.COOL,
    "Auto": HVACMode.HEAT_COOL,
    "AutoHeat": HVACMode.HEAT_COOL,
    "AutoCool": HVACMode.HEAT_COOL,
    "EmergencyHeat": HVACMode.HEAT,
}
HOLD_MAP = {
    PRESET_NONE: "NoHold",
    "temporary_hold": "TemporaryHold",
    "permanent_hold": "PermanentHold",
}


def _boost_minutes(value: Any) -> int:
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,4}", value):
        value = int(value)
    elif isinstance(value, float) and value.is_integer():
        # HA number selectors can return a float even with step 1.
        value = int(value)
    if type(value) is not int or not 1 <= value <= 1439:
        raise vol.Invalid("Choose 1 to 1439 whole minutes")
    return value


def _boost_temperature(value: Any) -> float:
    temperature = number(value)
    if temperature is None:
        raise vol.Invalid("A numeric heating target is required")
    return temperature


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    register_schedule_actions(False)
    entity_platform.async_get_current_platform().async_register_entity_service(
        "boost_heating",
        {
            vol.Required(ATTR_TEMPERATURE): _boost_temperature,
            vol.Required("duration"): _boost_minutes,
            vol.Optional("rounding"): vol.In(BOOST_ROUNDING),
        },
        "async_boost_heating",
    )
    coordinator: ResideoCoordinator = entry.runtime_data
    known: set[str] = set()

    @callback
    def add_devices() -> None:
        added = []
        for device_id in coordinator.data or {}:
            if device_id not in known:
                known.add(device_id)
                added.append(ResideoThermostat(coordinator, device_id))
        if added:
            async_add_entities(added)

    add_devices()
    entry.async_on_unload(coordinator.async_add_listener(add_devices))


class ResideoThermostat(ScheduleEntityMixin, CoordinatorEntity[ResideoCoordinator], ClimateEntity):
    _attr_has_entity_name = True
    _attr_name = None
    _attr_translation_key = "thermostat"
    _enable_turn_on_off_backwards_compatibility = False

    def __init__(self, coordinator: ResideoCoordinator, device_id: str) -> None:
        super().__init__(coordinator)
        self.device_id = device_id
        device = self.device
        self._attr_unique_id = device_id
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device_id)},
            name=device.name,
            manufacturer="Resideo / Honeywell Home",
            model=device.model,
            sw_version=device.raw.get("firmwareVersion") or device.raw.get("thermostatVersion"),
            configuration_url=f"homeassistant:/{SCHEDULE_EDITOR_PATH}?config_entry={coordinator.config_entry.entry_id}",
        )

    @property
    def device(self) -> Thermostat | None:
        return self.coordinator.display_device(self.device_id)

    @property
    def available(self) -> bool:
        device = self.device
        return bool(
            (
                (self.coordinator.target_connected(self.device_id)
                 or self.coordinator.grace_active(self.device_id))
                if self.coordinator.offline_grace.seconds else super().available
            )
            and device and device.heating_observation_reason is None
        )

    @property
    def supported_features(self) -> ClimateEntityFeature:
        features = ClimateEntityFeature.PRESET_MODE
        if self.hvac_mode == HVACMode.HEAT_COOL:
            if self.device.supports_temperature_range:
                features |= ClimateEntityFeature.TARGET_TEMPERATURE_RANGE
        else:
            features |= ClimateEntityFeature.TARGET_TEMPERATURE
        if HVACMode.OFF in self.hvac_modes:
            features |= ClimateEntityFeature.TURN_OFF
        if HVACMode.HEAT in self.hvac_modes or HVACMode.COOL in self.hvac_modes:
            features |= ClimateEntityFeature.TURN_ON
        if self.fan_modes:
            features |= ClimateEntityFeature.FAN_MODE
        return features

    @property
    def native_temperature_unit(self) -> str:
        return (
            UnitOfTemperature.FAHRENHEIT
            if self.device and self.device.unit == "Fahrenheit"
            else UnitOfTemperature.CELSIUS
        )

    @property
    def target_temperature_step(self) -> float:
        return 1 if self.native_temperature_unit == UnitOfTemperature.FAHRENHEIT else 0.5

    @property
    def native_current_temperature(self) -> float | None:
        return self.device.current_temperature if self.device and self.device.unit else None

    @property
    def current_humidity(self) -> int | None:
        humidity = self.device.humidity if self.device else None
        return round(humidity) if humidity is not None else None

    @property
    def hvac_mode(self) -> HVACMode | None:
        return MODE_MAP.get(self.device.mode) if self.device else None

    @property
    def hvac_modes(self) -> list[HVACMode]:
        if not self.device:
            return []
        return list(
            dict.fromkeys(
                MODE_MAP[mode]
                for mode in self.device.allowed_modes
                if mode in ("Off", "Heat", "Cool", "Auto")
            )
        )

    @property
    def fan_modes(self) -> list[str] | None:
        device = self.device
        if not device or not device.can_control_fan:
            return None
        return [FAN_MODE_MAP[mode] for mode in device.allowed_fan_modes]

    @property
    def fan_mode(self) -> str | None:
        device = self.device
        if not device or not device.can_control_fan:
            return None
        mode = device.fan_mode
        return FAN_MODE_MAP.get(mode) if mode in device.allowed_fan_modes else None

    @property
    def hvac_action(self) -> HVACAction | None:
        if not self.device:
            return None
        # The configured HVAC mode and active equipment status are different.
        # Off suppresses potentially stale heating/cooling demand, but the
        # independent, explicitly reported fan activity can still be active.
        if self.hvac_mode == HVACMode.OFF:
            return HVACAction.FAN if self.device.fan_running is True else HVACAction.OFF
        # Use the thermostat's operationStatus, not a temperature comparison:
        # T6 equipment demand can cycle independently of the room/setpoint gap.
        operation = (self.device.operation or "").strip().lower()
        if operation in ("equipmentoff", "idle", "off", "none") and self.device.fan_running is True:
            return HVACAction.FAN
        return {
            "heat": HVACAction.HEATING,
            "heating": HVACAction.HEATING,
            "cool": HVACAction.COOLING,
            "cooling": HVACAction.COOLING,
            "fan": HVACAction.FAN,
            "equipmentoff": HVACAction.IDLE,
            "idle": HVACAction.IDLE,
            "off": HVACAction.IDLE,
            "none": HVACAction.IDLE,
        }.get(operation)

    def _temperature_kind(self) -> str | None:
        if not self.device:
            return None
        if self.hvac_mode == HVACMode.COOL:
            return "cool"
        if self.hvac_mode == HVACMode.HEAT:
            return "heat"
        if self.hvac_mode == HVACMode.OFF:
            previous = self.device.values.get("heatCoolMode")
            if previous == "Cool":
                return "cool"
            if previous == "Heat" or self.device.heating_only:
                return "heat"
        return None

    @property
    def native_target_temperature(self) -> float | None:
        kind = self._temperature_kind()
        return self.device.setpoint(kind) if kind and self.device else None

    @property
    def native_target_temperature_low(self) -> float | None:
        return (
            self.device.setpoint("heat")
            if self.device and self.hvac_mode == HVACMode.HEAT_COOL
            else None
        )

    @property
    def native_target_temperature_high(self) -> float | None:
        return (
            self.device.setpoint("cool")
            if self.device and self.hvac_mode == HVACMode.HEAT_COOL
            else None
        )

    # Home Assistant 2026.11 introduced the native_ API. Provide legacy
    # names *only* on 2026.10, where ClimateEntity does not yet expose the
    # new methods. Defining legacy overrides on 2026.11 causes warnings.
    if not hasattr(ClimateEntity, "native_temperature_unit"):
        temperature_unit = native_temperature_unit
        current_temperature = native_current_temperature
        target_temperature = native_target_temperature
        target_temperature_low = native_target_temperature_low
        target_temperature_high = native_target_temperature_high

    @property
    def min_temp(self) -> float:
        kind = self._temperature_kind() or "heat"
        low = self.device.temperature_limits(kind)[0] if self.device else None
        return low if low is not None else super().min_temp

    @property
    def max_temp(self) -> float:
        kind = (
            "cool" if self.hvac_mode == HVACMode.HEAT_COOL else self._temperature_kind() or "heat"
        )
        high = self.device.temperature_limits(kind)[1] if self.device else None
        return high if high is not None else super().max_temp

    @property
    def preset_mode(self) -> str | None:
        if not self.device:
            return None
        status = self.device.values.get("thermostatSetpointStatus")
        if status == "HoldUntil":
            return "temporary_hold"
        return next((preset for preset, value in HOLD_MAP.items() if value == status), None)

    @property
    def preset_modes(self) -> list[str]:
        return list(HOLD_MAP)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        device = self.device
        if not device:
            return {}
        attributes = {
            "resideo_mode": device.mode,
            "operation_status": device.operation,
            "hold_status": device.values.get("thermostatSetpointStatus"),
            "hold_until": device.values.get("holdUntil"),
            "schedule_status": device.raw.get("scheduleStatus"),
            "schedule_supported": device.schedule_supported,
            "next_period_time": device.values.get("nextPeriodTime"),
            **self.coordinator.grace_attributes(self.device_id),
        }
        if device.fan_family == "jasper" and device.climate_family_confirmed and device.heating_only:
            attributes["boost_time_step_minutes"] = device.advertised_time_step
        return attributes

    async def async_set_fan_mode(self, fan_mode: str) -> None:
        self.coordinator.ensure_command_ready(self.device_id)
        device = self.device
        if not self.available or not device:
            raise HomeAssistantError("The thermostat is unavailable")
        native = HA_TO_NATIVE_FAN_MODE.get(fan_mode)
        if native is None or not device.can_control_fan or native not in device.allowed_fan_modes:
            raise HomeAssistantError("This fan mode is not supported by the thermostat")
        device_id = self.device_id
        await self.coordinator.async_command(
            self.coordinator.client.set_fan_mode(device_id, native),
            confirmed=lambda data: (
                (current := data.get(device_id)) is not None
                and current.online and current.fan_mode == native
                and (not self.coordinator.offline_grace.seconds
                     or self.coordinator.target_connected(device_id))
            ),
            read_back_key=f"{device_id}:fan_mode",
            unconfirmed_warning="Resideo fan command was accepted but the requested mode was not confirmed",
        )

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        async with self.coordinator.async_climate_sequence(self.device_id) as target:
            if not self.device:
                raise HomeAssistantError("The thermostat is unavailable")
            native = {
                HVACMode.OFF: "Off",
                HVACMode.HEAT: "Heat",
                HVACMode.COOL: "Cool",
                HVACMode.HEAT_COOL: "Auto",
            }.get(hvac_mode)
            if native not in self.device.allowed_modes:
                raise HomeAssistantError("This operating mode is not supported by the thermostat")
            command = self.coordinator.client.set_mode(self.device_id, native)
            if target is None:
                await self.coordinator.async_command(command)
                return
            await self.coordinator.async_climate_command(
                command,
                target, lambda current: normalized_mode(current) == native,
                "HVAC mode",
            )

    async def async_set_temperature(self, **kwargs: Any) -> None:
        async with self.coordinator.async_climate_sequence(self.device_id) as target:
            device = self.device
            if not device:
                raise HomeAssistantError("The thermostat is unavailable")
            requested_mode = kwargs.get("hvac_mode")
            if requested_mode is not None and requested_mode != self.hvac_mode:
                raise HomeAssistantError(
                    "Set the thermostat's HVAC mode before changing its temperature"
                )
            hold = self.coordinator.config_entry.options.get(CONF_DEFAULT_HOLD, DEFAULT_HOLD)
            if self.hvac_mode == HVACMode.HEAT_COOL:
                heat = kwargs.get("target_temp_low", self.native_target_temperature_low)
                cool = kwargs.get("target_temp_high", self.native_target_temperature_high)
                if ATTR_TEMPERATURE in kwargs:
                    raise HomeAssistantError("Set the low and high temperatures in automatic mode")
                values = {"heat": heat, "cool": cool}
            else:
                temperature = kwargs.get(ATTR_TEMPERATURE)
                kind = self._temperature_kind()
                if temperature is None or kind is None:
                    raise HomeAssistantError("Set a temperature in heating or cooling mode")
                values = {kind: temperature}

            if target is None:
                if self.preset_mode == "permanent_hold":
                    hold = "PermanentHold"
                await self.coordinator.async_command(
                    self.coordinator.client.set_temperature(self.device_id, **values, hold=hold)
                )
                return
            try:
                expected = flycatcher_hold(device, hold, temperature=True)
            except CommandError as err:
                raise HomeAssistantError(str(err)) from err
            mode = normalized_mode(device)

            def confirmed(current):
                return native_hold_matches(current, expected) and temperature_matches(
                    current, mode=mode, **values
                )

            await self.coordinator.async_climate_command(
                self.coordinator.client.set_temperature(self.device_id, **values, hold=hold),
                target, confirmed, "temperature and hold",
                verify_persistence=expected.status == "PermanentHold",
            )

    async def async_boost_heating(
        self, temperature: float, duration: int, rounding: str = "nearest"
    ) -> None:
        """Set a native timed override without creating a Home Assistant timer."""
        async with self.coordinator.async_climate_sequence(self.device_id, timed_jasper=True) as target:
            if target is None or target.family != "jasper":
                raise HomeAssistantError("Heating boost requires a heating-only Jasper thermostat")
            await self._async_timed_heating(
                target, temperature=temperature, duration=duration, rounding=rounding
            )

    async def _async_timed_heating(
        self, target, *, temperature=None, duration=None, rounding="nearest"
    ) -> None:
        device = self.device
        if device is None:
            raise HomeAssistantError("The thermostat is unavailable")
        # A Resideo account may include locations in different time zones.
        # The Home Assistant clock cannot safely substitute for the device clock.
        zone = None
        for name in device.location_time_zones:
            if re.fullmatch(r"[A-Za-z0-9_+-]+(?:/[A-Za-z0-9_+-]+)*", name):
                zone = await dt_util.async_get_time_zone(name)
                if zone:
                    break
        try:
            hold = JasperHold(
                device, zone=zone, temperature=temperature, duration=duration, rounding=rounding
            )
        except CommandError as err:
            raise HomeAssistantError(str(err)) from err
        await self.coordinator.async_timed_heating(target, hold)

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        async with self.coordinator.async_climate_sequence(
            self.device_id, timed_jasper=preset_mode == "temporary_hold"
        ) as target:
            if preset_mode not in HOLD_MAP:
                raise HomeAssistantError("Unsupported thermostat preset")
            device = self.device
            if not device:
                raise HomeAssistantError("The thermostat is unavailable")
            status = HOLD_MAP[preset_mode]
            if target is not None and target.family == "jasper":
                await self._async_timed_heating(target)
                return
            if target is None:
                await self.coordinator.async_command(
                    self.coordinator.client.set_hold(self.device_id, status)
                )
                return
            mode = normalized_mode(device)
            heat, cool = active_setpoints(device)
            try:
                expected = flycatcher_hold(device, status, temperature=False)
            except CommandError as err:
                raise HomeAssistantError(str(err)) from err

            def confirmed(current):
                if not native_hold_matches(current, expected):
                    return False
                # Resume may apply the scheduled targets; a hold-only override
                # must leave mode and active setpoints untouched.
                return status == "NoHold" or temperature_matches(
                    current, mode=mode, heat=heat, cool=cool,
                )

            await self.coordinator.async_climate_command(
                self.coordinator.client.set_hold(self.device_id, status),
                target, confirmed, "preset/hold",
                verify_persistence=expected.status == "PermanentHold",
            )

    async def async_turn_off(self) -> None:
        await self.async_set_hvac_mode(HVACMode.OFF)

    async def async_turn_on(self) -> None:
        self.coordinator.ensure_command_ready(self.device_id)
        if self.hvac_mode in self.hvac_modes and self.hvac_mode != HVACMode.OFF:
            return
        preferred = HVACMode.COOL if self._temperature_kind() == "cool" else HVACMode.HEAT
        for mode in (preferred, HVACMode.HEAT, HVACMode.COOL):
            if mode in self.hvac_modes:
                await self.async_set_hvac_mode(mode)
                return
        raise HomeAssistantError("No supported heating or cooling mode is available")
