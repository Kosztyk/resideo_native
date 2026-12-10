"""Android 6.21.2 hold payloads: y9/u.E, y9/u.o, y9/w, Dd/d.f.

The HTTP cloud is mocked; none of these tests asserts physical acceptance.
"""
from copy import deepcopy

import pytest
from test_flycatcher_hold import Cloud, DEVICE
from custom_components.resideo_native.protocol import CommandError
from custom_components.resideo_native.protocol.device import parse_locations
from custom_components.resideo_native.protocol.fan import flycatcher_fan_hold
from custom_components.resideo_native.protocol.thermostat_hold import (
    HoldPlan, flycatcher_hold, native_hold_matches, hold_time,
)


def publish(cloud):
    cloud.client.devices = parse_locations(deepcopy(cloud.payload))
    for device in cloud.client.devices.values():
        cloud.client.capabilities.apply_modes(device)
    return cloud.client.devices[DEVICE]


@pytest.mark.parametrize("kind,state,current,until,wanted,expiry", [
    ("Timed", "Resume", "NoHold", None, "HoldUntil", "08:00"),
    ("Timed", "Resume", "TemporaryHold", None, "HoldUntil", "08:00"),
    ("Timed", "Resume", "HoldUntil", "7:05:00", "HoldUntil", "07:05"),
    ("Timed", "Resume", "HoldUntil", "00:00:00", "HoldUntil", "00:00"),
    ("Timed", "Resume", "PermanentHold", None, "PermanentHold", None),
    ("Geofence", "Resume", "NoHold", None, "TemporaryHold", None),
    ("Geofence", "Resume", "TemporaryHold", None, "TemporaryHold", None),
    ("Geofence", "Resume", "PermanentHold", None, "TemporaryHold", None),
    ("Timed", "Pause", "NoHold", None, "PermanentHold", None),
    ("None", None, "NoHold", None, "PermanentHold", None),
])
@pytest.mark.parametrize("mode,wire_mode", [("Heat", None), ("Cool", None), ("Auto", "Auto"), ("AutoHeat", "Heat"), ("AutoCool", "Cool")])
async def test_temperature_uses_native_schedule_hold_and_direction(kind,state,current,until,wanted,expiry,mode,wire_mode):
    cloud = Cloud(mode, hold=current)
    cloud.raw.update(scheduleType={"scheduleType": kind}, scheduleStatus=state)
    cloud.values["holdUntil"] = until
    device = publish(cloud)
    plan = flycatcher_hold(device, "TemporaryHold", temperature=True)
    assert plan == HoldPlan(wanted, expiry)
    args = {"heat":64,"cool":86} if mode.startswith("Auto") else ({"heat":64} if mode == "Heat" else {"cool":86})
    await cloud.client.set_temperature(DEVICE, **args)
    assert not cloud.reads and len(cloud.writes) == 1
    method, path, body = cloud.writes[0]
    assert body["thermostatSetpointStatus"] == wanted
    assert body.get("holdUntil") == expiry
    assert ("holdUntil" in body) == (expiry is not None)
    assert "HoldUntil" not in body and "Status" not in body
    if wire_mode:
        assert method == "POST" and path.endswith("/thermostat/changeableValues")
        assert body["mode"] == wire_mode and body["autoChangeoverActive"] is True
        assert body["heatSetPoint"] == 64 and body["coolSetPoint"] == 86
    else:
        assert method == "PUT" and path.endswith("/thermostat/HeatSetpoint" if mode == "Heat" else "/thermostat/Coolsetpoint")
        assert body["thermostatSetpoint"] == (64 if mode == "Heat" else 86)


@pytest.mark.parametrize("kind,current,until,expected", [
    ("Timed", "NoHold", None, {"Status":"HoldUntil","HoldUntil":"08:00"}),
    ("Timed", "PermanentHold", None, {"Status":"HoldUntil","HoldUntil":"08:00"}),
    ("Geofence", "PermanentHold", None, {"Status":"TemporaryHold"}),
])
async def test_temporary_preset_is_hold_only(kind,current,until,expected):
    cloud = Cloud(hold=current)
    cloud.raw["scheduleType"] = {"scheduleType":kind}
    cloud.values["holdUntil"] = until
    publish(cloud)
    await cloud.client.set_hold(DEVICE,"TemporaryHold")
    method,path,body = cloud.writes[0]
    assert method == "PUT" and path.endswith("/hold") and body == expected
    assert len(cloud.writes) == len(cloud.reads) == 1


async def test_already_timed_hold_keeps_expiry_no_duplicate_write():
    cloud=Cloud(hold="HoldUntil")
    cloud.values["holdUntil"]="09:30:00"
    publish(cloud)
    await cloud.client.set_hold(DEVICE,"TemporaryHold")
    assert len(cloud.reads)==1 and not cloud.writes


@pytest.mark.parametrize("value",[None,"", "25:00", "08:61", "08:10:15", 0, ["08:00"]])
@pytest.mark.parametrize("existing",[False,True])
async def test_invalid_timed_expiry_never_guessed(value,existing):
    cloud=Cloud(hold="HoldUntil" if existing else "NoHold")
    cloud.values["holdUntil" if existing else "nextPeriodTime"]=value
    publish(cloud)
    with pytest.raises(CommandError,match="expiration"):
        await cloud.client.set_temperature(DEVICE,heat=64,cool=86)
    with pytest.raises(CommandError,match="expiration"):
        await cloud.client.set_hold(DEVICE,"TemporaryHold")
    assert not cloud.writes


@pytest.mark.parametrize("change",["missing", "conflict", "unsupported", "unknown_status", "unknown_hold", "vacation", "bad_vacation"])
async def test_ambiguous_schedule_or_vacation_never_guesses(change):
    cloud=Cloud(hold="NoHold")
    if change=="missing": cloud.raw.pop("scheduleType")
    elif change=="conflict": cloud.raw["schedule"]={"scheduleType":"Geofence"}
    elif change=="unsupported": cloud.raw["scheduleType"]={"scheduleType":"Unknown"}
    elif change=="unknown_status": cloud.raw["scheduleStatus"]=None
    elif change=="unknown_hold": cloud.values.pop("thermostatSetpointStatus")
    elif change=="vacation": cloud.values["thermostatSetpointStatus"]="VacationHold"
    elif change=="bad_vacation": cloud.raw["vacationHold"]={"enabled":"false"}
    publish(cloud)
    with pytest.raises(CommandError):
        await cloud.client.set_temperature(DEVICE,heat=64,cool=86)
    with pytest.raises(CommandError):
        await cloud.client.set_hold(DEVICE,"TemporaryHold")
    assert not cloud.writes


@pytest.mark.parametrize("kind,state",[("Timed","Pause"),("None",None)])
async def test_explicit_temporary_cannot_silently_become_permanent(kind,state):
    cloud=Cloud(hold="NoHold")
    cloud.raw.update(scheduleType={"scheduleType":kind},scheduleStatus=state)
    publish(cloud)
    with pytest.raises(CommandError,match="active thermostat schedule"):
        await cloud.client.set_hold(DEVICE,"TemporaryHold")
    assert not cloud.writes


async def test_explicit_ha_permanent_preference_not_rewritten_by_geofence():
    cloud=Cloud(hold="TemporaryHold")
    cloud.raw["scheduleType"]={"scheduleType":"Geofence"}
    publish(cloud)
    await cloud.client.set_temperature(DEVICE,heat=64,cool=86,hold="PermanentHold")
    assert cloud.writes[0][2]["thermostatSetpointStatus"]=="PermanentHold"
    assert "holdUntil" not in cloud.writes[0][2]


@pytest.mark.parametrize("status,expiry,expected",[("HoldUntil","08:00:00",True),("HoldUntil","8:00",True),("HoldUntil","08:10",False),("TemporaryHold","08:00",False),("PermanentHold","08:00",False),("HoldUntil",None,False)])
def test_readback_requires_actual_native_status_and_expiry(status,expiry,expected):
    cloud=Cloud(hold=status)
    cloud.values["holdUntil"]=expiry
    assert native_hold_matches(publish(cloud),HoldPlan("HoldUntil","08:00")) is expected


@pytest.mark.parametrize("changed",["schedule_kind","schedule_status","expiry","next_period","direction","vacation"])
async def test_temperature_plan_cannot_cross_new_discovery_during_authorization(changed):
    cloud=Cloud(mode="AutoHeat",hold="HoldUntil")
    cloud.values["holdUntil"]="08:30:00"
    publish(cloud)
    async def token(rejected_token=None):
        raw=cloud.raw; values=cloud.values
        if changed=="schedule_kind": raw["scheduleType"]={"scheduleType":"Geofence"}
        elif changed=="schedule_status": raw["scheduleStatus"]="Pause"
        elif changed=="expiry": values["holdUntil"]="09:00:00"
        elif changed=="next_period": values["nextPeriodTime"]="10:00:00"
        elif changed=="direction": values["mode"]="AutoCool"
        elif changed=="vacation": raw["vacationHold"]={"enabled":True}
        publish(cloud)
        return "token"
    cloud.auth.access_token.side_effect=token
    with pytest.raises(CommandError,match="changed"):
        await cloud.client.set_temperature(DEVICE,heat=64,cool=86)
    assert not cloud.writes


def test_fan_temperature_and_explicit_preset_keep_distinct_wire_contracts():
    cloud = Cloud(hold="PermanentHold")
    device = publish(cloud)

    assert flycatcher_fan_hold(device) == {"HoldStatus": "PermanentHold"}
    implicit = flycatcher_hold(device, "TemporaryHold", temperature=True)
    assert implicit.fields(temperature=True) == {"thermostatSetpointStatus": "PermanentHold"}
    explicit = flycatcher_hold(device, "TemporaryHold", temperature=False)
    assert explicit.fields(temperature=False) == {"Status": "HoldUntil", "HoldUntil": "08:00"}

    cloud.values.update(thermostatSetpointStatus="HoldUntil", holdUntil="0:00:00")
    device = publish(cloud)
    assert flycatcher_fan_hold(device) == {"HoldStatus": "HoldUntil", "HoldUntil": "00:00"}
    implicit = flycatcher_hold(device, "TemporaryHold", temperature=True)
    assert implicit.fields(temperature=True) == {
        "thermostatSetpointStatus": "HoldUntil",
        "holdUntil": "00:00",
    }
