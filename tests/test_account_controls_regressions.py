"""Exercise account-level side effects without a Home Assistant installation."""

import unittest
from copy import deepcopy
from unittest.mock import AsyncMock, Mock, patch

from test_protocol import locations

# isort: split
# test_protocol puts the standalone protocol package on the import path.
from protocol import CannotConnect, CommandError, NativeClient
from protocol.device import parse_locations
from protocol.rooms import parse_room_priority
from protocol.schedules import revision

PRIORITY = {"status": "NoHold", "currentPriority": {
    "priorityType": "PickARoom", "selectedRooms": [1], "rooms": [{"id": 1, "roomName": "Office"}],
}}


class AccountControlTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.locations = locations()
        self.jasper = self.locations[0]["devices"][1]
        self.jasper["scheduleStatus"] = "Resume"
        self.t10 = deepcopy(self.jasper)
        self.t10.update(deviceID="T10-test", deviceType="FlyCatcher", deviceModel="FlyCatcher")
        self.locations[0]["devices"].append(self.t10)
        self.client = NativeClient(None, None)
        self.client._initialized = True
        self.client.devices = parse_locations(self.locations)
        self.client._request = AsyncMock()

    async def test_no_routine_and_other_device_priority_survive_jasper_status_readback(self):
        source = {"scheduleType": "None"}
        devices = self.client.devices
        devices["T10-test"].room_priority = parse_room_priority(PRIORITY)
        self.client._request.side_effect = [source, None, deepcopy(self.locations), source, None]
        result = await self.client.set_schedule_enabled("T6-test", True, revision(source, self.client.devices["T6-test"]))
        self.assertIs(result["schedule_enabled"], True)
        self.assertIs(result["schedule_following"], False)
        self.assertEqual(result["verification_status"], "verified")
        self.assertIs(self.client.devices, devices)
        await self.client.set_room_priority("T10-test", "PickARoom", [1])
        self.assertTrue(self.client._request.await_args.args[1].endswith("/T10-test/priority"))

    async def test_failed_group_leaves_priority_and_other_groups_polling(self):
        self.t10["groups"] = [{"id": 0}, {"id": 1}]
        clock = Mock()
        clock.monotonic.return_value = 10
        recovered = False

        async def read(method, path, *, poll=None):
            if path.endswith("/locations"):
                return deepcopy(self.locations)
            if path.endswith("/priority"):
                return deepcopy(PRIORITY)
            if path.endswith("group/0/rooms") and not recovered:
                raise CannotConnect("room group offline")
            return [{"id": 1, "accessories": []}]

        self.client._request.side_effect = read
        with patch("protocol.client.time", clock):
            for _ in range(2):
                device = (await self.client.update())["T10-test"]
                self.assertEqual(device.room_priority.selected_rooms, (1,))
            calls = [c.args[1] for c in self.client._request.await_args_list]
            self.assertEqual(sum(p.endswith("group/0/rooms") for p in calls), 1)
            self.assertEqual(sum(p.endswith("group/1/rooms") for p in calls), 2)
            self.assertEqual(sum(p.endswith("/priority") for p in calls), 2)
            recovered = True
            clock.monotonic.return_value = 911
            await self.client.update()
            self.assertFalse(self.client._room_backoffs)

    async def test_failed_priority_does_not_suppress_fresh_room_telemetry(self):
        reading = {"id": 1, "accessories": [{"accessoryId": 2, "type": "IndoorAirSensor",
                    "accessoryValue": {"indoorTemperature": 68}}]}
        self.client._request.side_effect = [deepcopy(self.locations), [reading], CannotConnect(),
                                           deepcopy(self.locations), [reading]]
        for temp_f, temp_c in [(68, 20), (77, 25)]:
            reading["accessories"][0]["accessoryValue"]["indoorTemperature"] = temp_f
            device = (await self.client.update())["T10-test"]
            self.assertEqual(device.room_accessories["0:2"].temperature, temp_c)
            self.assertIsNone(device.room_priority)

    async def test_directional_auto_states_allow_native_auto_range_only_when_advertised(self):
        device = self.client.devices["T6-test"]
        device.thermostat.update(minCoolSetpoint=60.8, maxCoolSetpoint=95, deadband=2)
        for mode in ("AutoHeat", "AutoCool"):
            with self.subTest(mode=mode):
                device.values.update(mode=mode, coolSetpoint=77)
                device.thermostat["allowedModes"] = ["Off", "Heat", "Cool", "Auto"]
                self.assertTrue(device.supports_temperature_range)
                await self.client.set_temperature(device.device_id, heat=20, cool=24)
                method, _, body = self.client._request.await_args.args
                self.assertEqual((method, body["mode"], body["heatSetPoint"], body["coolSetPoint"]),
                                 ("POST", "Auto", 68, 75.2))
                self.client._request.reset_mock()
                for invalid in ({"heat": 20}, {"heat": 20, "cool": 21}):
                    with self.assertRaises(CommandError):
                        await self.client.set_temperature(device.device_id, **invalid)
                device.thermostat["allowedModes"] = ["Off", "Heat", "Cool"]
                self.assertFalse(device.supports_temperature_range)
                with self.assertRaises(CommandError):
                    await self.client.set_temperature(device.device_id, heat=20, cool=24)
                self.client._request.assert_not_awaited()
