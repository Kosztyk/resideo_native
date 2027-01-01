# Resideo Native v0.5.4

## Install or update

1. For a new installation, use [Marketplace, HACS or the manual ZIP](README.md#installation). If you already use Resideo Native, [update the existing installation](README.md#updating) to keep your account, profiles and Recorder history. You can upgrade directly from v0.5.3 or any v0.5.4 beta.
2. Restart Home Assistant and refresh the browser. Add **Resideo Native** under **Settings → Devices & services** if this is your first installation.
3. Open the integration’s account menu and select **Download diagnostics**. Confirm that `integration_version` is `0.5.4`.

[Find controls and entities](README.md#find-controls-and-entities) · [Release notes](RELEASE_NOTES_0.5.4.md) · [Troubleshooting](README.md#troubleshooting)

## Heating-only T6R

Use **Heat** mode and an active **Timed** schedule. Open **Developer Tools → Actions** and target the thermostat's `climate` entity.

| Goal | Action |
| --- | --- |
| Heat to 22 °C for one hour | **Boost heating** with `temperature: 22` and `duration: 60` on a Celsius thermostat |
| Keep the current target until the next period | **Set preset mode** with `preset_mode: temporary_hold` |
| Cancel a boost or hold | **Set preset mode** with `preset_mode: none` |

Look for `boost_time_step_minutes` in **Developer Tools → States**. The default `nearest` option can shorten or extend a boost to reach a supported end time. Choose `rounding: next` to round up. See the [YAML and timing examples](docs/HEATING_BOOST.md).

If a hold is unconfirmed, check the target and expiry in the app before trying again. Save [confirmation diagnostics](docs/HEATING_BOOST.md#read-the-confirmation-history) before restarting.

## Connection and runtime checks

If an account poll loses its connection or first omits an online thermostat, Resideo Native can check the account once more after two seconds. A missing thermostat needs fresh online data before accepting commands. Check [connection warnings and retry results](docs/OFFLINE_GRACE.md#connection-warnings) or [troubleshoot a DNS failure](README.md#dns-lookup-failures).

If a runtime sensor shows **Unknown** after midnight, check [Waiting for today's report](docs/RUNTIME.md#waiting-for-todays-report). The sensor will show a number when Resideo supplies a reading for that day.

## North American T6 Pro

1. Open **Resideo schedules** at `/resideo-schedules`. Use **Show entity IDs** to check the property, then choose **Open schedule** on a **Heating and cooling** card.
2. Compare the times and both temperatures with the Resideo app. **Save as profile** makes a local copy. You can stop here if you only need a backup or use **Follow schedule** to clear holds.
3. To change the weekly routine, check each affected day before saving. Applying a profile can replace the whole week. Use the official app to change schedule type or switch scheduling on or off.

See [T6 Pro schedules](docs/SCHEDULES.md#north-american-t6-pro).

## T9 and T10 holds

On T9 and T10 thermostats, mode, temperature and preset changes wait for a fresh reading. Permanent Hold requires two matching readings. A T10 Pro tester verified persistence with scheduling paused. The same thermostat returned to Temporary Hold with Geofencing active. See the [confirmation guide](docs/FLYCATCHER_HOLD.md).

## Offline grace period

Open **Settings → Devices & services → Resideo Native → Configure** and set **Offline grace period**. It defaults to 0 seconds (disabled). Try 90 seconds with a 30-second refresh interval. During grace, retained values are marked stale and commands require fresh connectivity. See [configuration and automation checks](docs/OFFLINE_GRACE.md).

## Named schedules and automations

Open **Resideo schedules** and choose the thermostat or hot-water zone. Save the original routine as **Normal** using **Save as profile**. Duplicate it for another season, edit the copy and apply it when needed. The [profile guide](docs/PROFILES.md) includes a weather automation you can build in the visual editor or paste as YAML. Keep the integration entry when upgrading. Removing it deletes the profiles.

## Heating and cooling runtime

Open a thermostat under **Settings → Devices & services → Resideo Native**. Compare **Heating runtime last month** with the same thermostat and month in the app. Reports normally refresh hourly. Check disabled entities if a sensor is missing after upgrading. See the [runtime and chart guide](docs/RUNTIME.md), [German instructions](docs/LAUFZEITEN.md) and [startup recovery](docs/RUNTIME.md#delayed-reports-and-recovery).

## Wireless room sensors

On a supported T9/T10-family (FlyCatcher) thermostat, find **Room priority** on
the thermostat’s device page. Look for paired room sensors under the integration’s
devices. Missing accessory readings may appear as **Unknown** until the sensor
reports them. See the [room sensor guide](docs/ROOM_SENSORS.md) and [validation evidence](VALIDATION.md).

## Jasper and compatible T9/T10 fan control

Open the thermostat’s **climate entity** and look for **Fan mode**. In an automation, use `climate.set_fan_mode` with a value from the entity’s `fan_modes` attribute. Choose `diffuse` for Circulate. On a T9 or T10, changing the fan mode can also change the hold. See the [fan example and hold table](docs/FAN_CONTROL.md).

## Schedule editor and hot water

For legacy T6R hot water, compare the loaded schedule with the Resideo app. Leave optional identity diagnostics disabled unless you need to investigate a rejected schedule. See [DHW compatibility and retest](docs/DHW_IDENTITY_DIAGNOSTICS.md).

1. After installing the update, restart Home Assistant and refresh the browser.
2. Open **Resideo schedules** and select the thermostat or hot-water card. You can also open a thermostat directly through its **Schedule editor** entity under **Settings → Devices & services → Resideo Native**.
3. Choose matching days to edit together, select one exception, or copy a routine to different days. For heating, enter a time and temperature. For hot water, select the On and Off times. Review the affected days and confirm the save.
4. On a heating-only Jasper thermostat, open Geofencing setup to edit Home, Away and optional Sleep. Returning to Timed requires a week to review. A timed JSON backup is useful if the cloud omits the inactive week.
5. Use Pause/Resume on heating-only Jasper thermostats for native scheduling status. The account settings include the optional sidebar shortcut, refresh interval and default hold.

On a heating-only Jasper thermostat, **Switch to Geofencing** opens a setup popup over the current HA page. Phone geofence registration and location permissions are managed in the official app. [Scheduler guide](docs/SCHEDULES.md)
