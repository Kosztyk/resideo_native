"""Synthetic fixtures for a four-property North American Jasper account."""

from copy import deepcopy
from unittest.mock import AsyncMock

import pytest
from test_protocol import locations

from custom_components.resideo_native.protocol import NativeClient
from custom_components.resideo_native.protocol.device import parse_locations
from custom_components.resideo_native.protocol.schedule_rules import DAYS


def _property(index=1, mode="Heat"):
    location = locations()[0]
    location["locationID"] = index
    device = location["devices"][1]
    device.update(deviceID=f"thermostat-{index}", deviceModel="T6 Pro")
    thermostat = device["thermostat"]
    thermostat.update(
        units="Fahrenheit",
        allowedModes=["Off", "Heat", "Cool", "Auto"],
        minCoolSetpoint=50,
        maxCoolSetpoint=99,
        deadband=3,
    )
    thermostat["changeableValues"].update(mode=mode, heatSetpoint=68, coolSetpoint=76)
    return location


def _week():
    slots = [
        {
            "periodType": name,
            "startTime": time,
            "heatSetPoint": heat,
            "coolSetPoint": cool,
            "isCancelled": name == "Away",
            "fanSwitch": "Auto",
        }
        for name, time, heat, cool in (
            ("Wake", "06:30:00", 68, 75),
            ("Away", "08:15:00", 60, 82),
            ("Home", "17:45:00", 69, 76),
            ("Sleep", "22:30:00", 66, 72),
        )
    ]
    return {
        "scheduleType": "Timed",
        "scheduleSubType": "NA",
        "timedSchedule": {
            "days": [{"day": day, "periods": deepcopy(slots)} for day in DAYS]
        },
    }


def _monday(raw):
    days = raw["timedSchedule"]["days"]
    return next(d["periods"] for d in days if d["day"] == "Monday")


@pytest.fixture
def api():
    native = NativeClient(None, None)
    native.devices = parse_locations([_property(i) for i in range(1, 5)])
    native._request = AsyncMock(return_value=_week())
    return native
