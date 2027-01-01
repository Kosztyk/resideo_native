"""Whitelisted diagnostics without tokens, addresses, names, or identifiers."""

from copy import deepcopy

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import VERSION
from .protocol import NativeClient
from .runtime_sensor import runtime_diagnostics


def _hold_status(device):
    status = device.values.get("thermostatSetpointStatus")
    if status in ("NoHold", "TemporaryHold", "PermanentHold", "HoldUntil", "VacationHold"):
        return status
    return None if status is None else "unknown"


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: ConfigEntry):
    coordinator = entry.runtime_data
    return {
        "integration_version": VERSION,
        "protocol_source": "Resideo Android 6.21.1 / 6.21.2",
        "last_update_success": coordinator.last_update_success,
        "offline_grace_period": coordinator.offline_grace.seconds,
        "availability_observations": coordinator.offline_grace.diagnostics(),
        "timed_hold_confirmations": deepcopy(list(coordinator.timed_hold_confirmations)),
        "setup_durations_ms": dict(coordinator.setup_durations_ms),
        "initial_schedule_reads_pending": len(coordinator.initial_mode_reads),
        "cloud_api_observations": (
            coordinator.client.telemetry.snapshot()
            if isinstance(coordinator.client, NativeClient) else None
        ),
        "transport_diagnostics": (
            coordinator.client.telemetry.transport_snapshot()
            if isinstance(coordinator.client, NativeClient) else None
        ),
        "dhw_schedule_identity": (
            coordinator.client.telemetry.dhw_identity_snapshot()
            if isinstance(coordinator.client, NativeClient) else None
        ),
        "shared_thermostats_skipped": len(coordinator.shared_thermostats_skipped),
        "thermostats": [
            {
                "model": device.model,
                "online": device.online,
                "offline_grace": coordinator.grace_attributes(device.device_id),
                "units": device.unit,
                "api_temperature_units": device.wire_unit,
                "allowed_modes": device.allowed_modes,
                "mode": device.mode,
                "operation_status": device.operation,
                "runtime": runtime_diagnostics(coordinator, device),
                "schedule_profiles": {
                    kind: coordinator.profiles.diagnostics(device.device_id, water)
                    for kind, water in (("heating", False), ("hot_water", True))
                    if not water or device.hot_water
                } if coordinator.profiles is not None else {},
                "fan": {
                    "allowed_modes": device.allowed_fan_modes,
                    "mode": device.fan_mode,
                    "control_supported": device.can_control_fan,
                    "running": device.fan_running,
                    "fan_request": device.fan_request,
                    "circulation_fan_request": device.circulation_fan_request,
                },
                "hold_status": _hold_status(device),
                "schedule_enabled": device.schedule_enabled,
                "schedule_time_step_minutes": device.schedule_time_step,
                "temperature_limits_heat": device.temperature_limits("heat"),
                "temperature_limits_cool": device.temperature_limits("cool"),
                # Counts only: never include accessory names, MACs, serials,
                # locations, room names, or raw cloud response data.
                "wireless_room_sensor_count": len(device.room_accessories),
                "room_priority_mode": (
                    device.room_priority.priority_type if device.room_priority else None
                ),
                "wireless_room_metrics": {
                    "temperature": sum(a.temperature is not None for a in device.room_accessories.values()),
                    "humidity": sum(a.humidity is not None for a in device.room_accessories.values()),
                    "motion": sum(a.motion is not None for a in device.room_accessories.values()),
                    "occupancy": sum(a.occupancy is not None for a in device.room_accessories.values()),
                },
                "hot_water": (
                    {
                        **device.hot_water.attributes,
                        "online": device.hot_water.online,
                        "offline_grace": coordinator.grace_attributes(device.device_id, True),
                        "control_supported": device.hot_water.can_control,
                    }
                    if device.hot_water
                    else None
                ),
            }
            for device in (coordinator.data or {}).values()
        ],
    }
