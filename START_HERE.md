# Resideo Native 0.4.1

For a first installation, follow the [setup guide](README.md#installation). To update, back up Home Assistant and use HACS or replace the complete `/config/custom_components/resideo_native/` folder from the installation ZIP. Restart Home Assistant and hard-refresh the dashboard. Keep your existing account and entities.

## Heating and cooling runtime

Open a thermostat under **Settings → Devices & services → Resideo Native**. Compare **Heating runtime last month** with the same thermostat and month in the app. Reports normally refresh hourly. Check disabled entities if a sensor is missing after upgrading. See the [runtime and chart guide](docs/RUNTIME.md), [German instructions](docs/LAUFZEITEN.md) and [release notes](RELEASE_NOTES_0.4.1.md).

## Wireless room sensors

On a supported T9/T10-family (FlyCatcher) thermostat, find **Room priority** on
the thermostat’s device page. Look for paired room sensors under the integration’s
devices. Missing accessory readings may appear as **Unknown** until the sensor
reports them. See the [room sensor guide](docs/ROOM_SENSORS.md),
[release notes](RELEASE_NOTES_0.4.1.md) and [validation evidence](VALIDATION.md).

## Jasper fan control

Open the climate entity and check whether Fan mode is available. The reported
modes determine what appears; `diffuse` means Circulate. Check the current hold,
setpoints and system mode before and after a fan-only change. If the cloud
reports a boolean `fanRunning`, a separate Fan running binary sensor appears. The v0.3.6b1 tester confirmed fan control and Permanent Hold preservation on three Jasper thermostats; fan-running telemetry was not available on those devices. See the [fan test plan](docs/FAN_CONTROL.md) for the device-level checks.

## Schedule editor and hot water

1. After installing the update, restart Home Assistant and refresh the browser.
2. Open **Resideo schedules** and select the thermostat or hot-water card. You can also open a thermostat directly through its **Schedule editor** entity under **Settings → Devices & services → Resideo Native**.
3. Choose a day to edit, or copy it to other days. For heating, enter a time and temperature. For hot water, select the On and Off times. Review the affected days and confirm the save.
4. On a supported thermostat, open Geofencing setup to edit Home, Away and optional Sleep. Returning to Timed requires a week to review. A timed JSON backup is useful if the cloud omits the inactive week.
5. Use Pause/Resume for native heating schedule status. The account settings include the optional sidebar shortcut, refresh interval and default hold.

The device's **Switch to Geofencing** switch opens a setup popup over the current HA page. Phone geofence registration and location permissions are managed in the official app. [Scheduler guide](docs/SCHEDULES.md)
