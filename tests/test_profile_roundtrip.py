"""Exercise real entity services, native payloads, storage and automatic matching."""

from copy import deepcopy

import pytest
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from test_hot_water_homeassistant import client, custom_integrations, entry, water_state  # noqa: F401
from test_schedules import raw  # noqa: F401

from custom_components.resideo_native.const import DOMAIN
from custom_components.resideo_native.protocol import CannotConnect, NativeClient

DEVICE = "T6R-parent"


@pytest.fixture
def cloud(client, raw):  # noqa: F811
    raw["timedSchedule"]["days"][0]["periods"][0].update(
        fanSwitch={"position": "On"}, priority={"selectedRooms": [3]}
    )
    live = {
        False: raw,
        True: {
            "timedSchedule": {
                "days": [
                    {
                        "day": "Monday",
                        "periods": [
                            {"startTime": "07:00:00", "dhwState": "On"},
                            {"startTime": "08:00:00", "dhwState": "Off"},
                        ],
                    }
                ]
            }
        },
    }
    writes = []
    native = NativeClient(None, None)
    native.devices = client.devices

    async def request(method, path, body=None):
        hot = "/dhw/" in path.lower()
        if method == "PUT":
            writes.append(deepcopy(body))
            if not live.get("ignore"):
                live[hot] = deepcopy(dict(body))
            return None
        if live.get("fail"):
            raise CannotConnect("Disconnected")
        return deepcopy(live[hot])

    native._request = request
    for method in (
        "get_schedule",
        "present_schedule_profile",
        "save_schedule_profile",
        "apply_schedule_profile",
    ):
        setattr(client, method, getattr(native, method))
    return live, writes


def caller(hass, water=False, device=DEVICE):
    entity = (
        water_state(hass).entity_id
        if water
        else er.async_get(hass).async_get_entity_id("climate", DOMAIN, device)
    )

    async def call(operation, **data):
        if operation == "read":
            service = "get_hot_water_schedule" if water else "get_heating_schedule"
        elif operation == "auto":
            service = "apply_schedule_profile"
        else:
            service = "manage_schedule_profile"
            data["operation"] = operation
        result = await hass.services.async_call(
            DOMAIN,
            service,
            {"entity_id": entity, **data},
            blocking=True,
            return_response=True,
        )
        return result[entity]

    return call


async def test_profile_full_lifecycle(hass, entry, cloud):  # noqa: F811
    live, writes = cloud
    call = caller(hass)
    initial = await call("read")
    assert initial["profiles"] == {"items": [], "active": "Custom"}
    saved = await call(
        "create", new_name="Normal", expected_revision=initial["revision"]
    )
    assert saved["profiles"]["active"] == "Normal"
    version = saved["profiles"]["items"][0]["revision"]
    copied = await call("duplicate", profile="Normal", version=version, new_name="Copy")
    copy_version = copied["profiles"]["items"][0]["revision"]
    renamed = await call(
        "rename", profile="Copy", version=copy_version, new_name="Cold weather"
    )
    cold = renamed["profiles"]["items"][0]
    with pytest.raises(HomeAssistantError):
        await call("delete", profile="Cold weather", version=copy_version)
    fields = {"profile": "Cold weather", "version": cold["revision"]}
    preview = (await call("get", **fields))["schedule"]
    assert preview["revision"] != initial["revision"]
    edited = await call(
        "update",
        **fields,
        expected_revision=preview["revision"],
        days={
            "Monday": [
                {"time": "06:30", "source_time": "06:30", "temperature": 21},
                {"time": "22:30", "source_time": "22:30", "temperature": 16},
            ]
        },
    )
    assert edited["profiles"]["active"] == "Normal"
    with pytest.raises(HomeAssistantError):
        await call("apply", **fields, expected_revision=initial["revision"])
    fields["version"] = edited["profiles"]["items"][0]["revision"]
    assert not writes
    result = await call("apply", **fields, expected_revision=initial["revision"])
    assert result["profiles"]["active"] == "Cold weather"
    assert result["verification_status"] == "verified"
    row = writes[0]["timedSchedule"]["days"][0]["periods"][0]
    assert row["fanSwitch"] == {"position": "On"}
    assert row["priority"] == {"selectedRooms": [3]}
    assert row["heatSetPoint"] == pytest.approx(69.8)
    assert (await call("auto", profile="cold WEATHER"))["write_skipped"]
    assert len(writes) == 1
    await hass.async_block_till_done()
    selector = er.async_get(hass).async_get_entity_id(
        "select", DOMAIN, DEVICE + "_heating_schedule_profile"
    )
    assert hass.states.get(selector).state == "Cold weather"
    live[False]["timedSchedule"]["days"][0]["periods"][0]["heatSetPoint"] = 68
    manager = entry.runtime_data.profiles
    manager._last_read.clear()
    await manager.poll()
    assert hass.states.get(selector).state == "Custom"
    live["fail"] = True
    manager._last_read.clear()
    await manager.poll()
    assert hass.states.get(selector).state == "unknown"
    live["fail"] = False
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": selector, "option": "Normal"},
        blocking=True,
    )
    assert len(writes) == 2
    assert hass.states.get(selector).state == "Normal"
    await call("delete", **fields)
    assert len(writes) == 2
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert (await call("read"))["profiles"] == saved["profiles"]


async def test_separate_water_and_uncertain_application(hass, entry, cloud):  # noqa: F811
    live, writes = cloud
    heat, water = caller(hass), caller(hass, True)
    for call in (heat, water):
        await call(
            "create",
            new_name="Normal",
            expected_revision=(await call("read"))["revision"],
        )
    assert (await water("auto", profile="Normal"))["write_skipped"]
    live[True]["timedSchedule"]["days"][0]["periods"][0]["startTime"] = "06:00:00"
    live["ignore"] = True
    with pytest.raises(HomeAssistantError, match="not confirmed"):
        await water("auto", profile="Normal")
    assert len(writes) == 1
    assert entry.runtime_data.profiles.current(DEVICE, True) is None
    assert (await heat("auto", profile="Normal"))["write_skipped"]
    live["ignore"] = False
    assert (await water("auto", profile="Normal"))["profiles"]["active"] == "Normal"
    assert len(writes) == 2
    assert all("deviceIDs" not in body for body in writes)


async def test_review_conflict_concurrent_automation_and_replacement(
    hass, entry, cloud  # noqa: F811
):
    import asyncio

    live, writes = cloud
    call = caller(hass)
    current = await call("read")
    saved = await call(
        "create", new_name="Original", expected_revision=current["revision"]
    )
    version = saved["profiles"]["items"][0]["revision"]
    await call("duplicate", profile="Original", version=version, new_name="Another")
    live[False]["timedSchedule"]["days"][0]["periods"][0]["heatSetPoint"] = 68
    with pytest.raises(HomeAssistantError):
        await call(
            "apply",
            profile="Original",
            version=version,
            expected_revision=current["revision"],
        )
    assert not writes
    first, second = await asyncio.gather(
        *(call("auto", profile="Original") for _ in range(2))
    )
    assert sorted([first["write_skipped"], second["write_skipped"]]) == [False, True]
    assert len(writes) == 1
    assert (await call("read"))["profiles"]["active"] == "Original"
    coordinator = entry.runtime_data
    device = coordinator.data[DEVICE]
    device.raw["deviceInternalID"] = "replacement"
    coordinator.async_update_listeners()
    assert coordinator.profiles.current(DEVICE, False) is None
    with pytest.raises(HomeAssistantError):
        await call("auto", profile="Original")
    assert len(writes) == 1


async def test_no_background_reads_for_unused_or_recent_targets(
    hass, entry, cloud, client  # noqa: F811
):
    from unittest.mock import patch

    manager = entry.runtime_data.profiles
    call = caller(hass)
    with patch.object(client, "get_schedule", wraps=client.get_schedule) as read:
        await manager.poll()
        read.assert_not_called()
        current = await call("read")
        await call("create", new_name="Normal", expected_revision=current["revision"])
        read.reset_mock()
        await manager.poll()
        read.assert_not_called()
        manager._last_read.clear()
        await manager.poll()
        read.assert_awaited_once_with(DEVICE, hot_water=False)
