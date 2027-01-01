# Resideo Native 0.5.4b7 (beta)

[Install or roll back the beta](RELEASE_NOTES_0.5.4b7.md#install-and-roll-back) using HACS, Marketplace or the installation ZIP. Restart Home Assistant and check for `"integration_version": "0.5.4b7"` in the integration diagnostics.

For a heating-only Jasper T6R, check `boost_time_step_minutes` on your climate entity in **Developer Tools → States**. **Boost heating** uses the nearest supported end minute by default. Choose `rounding: next` to round up. See the [examples and limits](docs/HEATING_BOOST.md#how-the-end-time-is-chosen) before testing a short boost.

If Home Assistant reports an unconfirmed hold, check the target and expiry in the official app before retrying. Download diagnostics before restarting and see [how to read the confirmation history](docs/HEATING_BOOST.md#read-the-confirmation-history).

## Heating actions introduced in v0.5.4b4

For a heating-only T6R in Heat mode with an active timed schedule, choose **Boost heating** for a specified duration. To keep the current target until the next period, use **Temporary hold**. See the [two-hour example, cancellation and test steps](docs/HEATING_BOOST.md).

## Runtime and connection diagnostics from v0.5.4b3

If today's heating or cooling duration shows a clock and **Unknown**, open the entity and check [Waiting for today's report](docs/RUNTIME.md#waiting-for-todays-report). For connection problems, search the retained Core logs for [Resideo transport failure](docs/OFFLINE_GRACE.md#connection-warnings).

## Account recovery introduced in v0.5.4b2

If a successful account poll unexpectedly omits an online thermostat, this beta checks once more after two seconds. The check shares a single retry with [v0.5.4b1 connection recovery](docs/OFFLINE_GRACE.md#testing-v054b1). Healthy thermostats remain usable. Commands for a missing thermostat require fresh online data.

For [issue #22](https://github.com/Kosztyk/resideo_native/issues/22), follow the [installation, comparison and rollback guide](docs/OFFLINE_GRACE.md#testing-v054b2). Keep your existing polling and grace settings for 48–72 hours. Save diagnostics before restarting. See the [release notes](RELEASE_NOTES_0.5.4b2.md) and [DNS troubleshooting](README.md#dns-lookup-failures).

## Stable v0.5.3

For a new installation, follow [Setup](README.md#installation). For an existing installation, follow [Updating](README.md#updating). Keep your account, stored profiles and Recorder history. Restart Home Assistant and refresh the browser after the update.

## North American T6 Pro

1. Open **Resideo schedules** at `/resideo-schedules`. Use **Show entity IDs** to check the property, then choose **Open schedule** on a **Heating and cooling** card.
2. Compare the times and both temperatures with the Resideo app. **Save as profile** makes a local copy. You can stop here if you only need a backup or use **Follow schedule** to clear holds.
3. To change the weekly routine, check each affected day before saving. Applying a profile can replace the whole week. Use the official app to change schedule type or switch scheduling on or off.

See [T6 Pro schedules](docs/SCHEDULES.md#north-american-t6-pro) and [release notes](RELEASE_NOTES_0.5.3.md).

## FlyCatcher hold and mode sequencing

For T9/T10, see the [hold and command-confirmation guide](docs/FLYCATCHER_HOLD.md). Mode, temperature and preset actions now wait for fresh confirmation before returning success. Standalone preset changes use the APK-backed hold-only endpoint; temperature writes use native schedule-dependent hold semantics. Permanent Hold requires two matching observations. A T10 Pro tester verified persistence with scheduling paused. Active Geofencing returned Temporary Hold on that device. For a timed schedule, test through a schedule change before relying on it for unattended use. See the [T6R guide](docs/HEATING_BOOST.md) for the separate Jasper heating changes.

## Offline grace period and startup recovery

For brief offline interruptions, enable **Offline grace period** under **Settings → Devices & services → Resideo Native → Configure** (or the scheduler's integration settings). The default is 0 seconds (disabled). Try 90 seconds with a 30-second refresh interval. Retained values are marked stale; commands still require fresh connectivity. The window also covers previously known parent records that are temporarily absent or incomplete, including missing temperature units, malformed connectivity and essential heating data. An independently valid DHW zone stays fresh when only heating values are incomplete. Retain your existing account and settings. See the [configuration guide](docs/OFFLINE_GRACE.md). Initial schedule reads no longer block registration; cumulative runtime recovery waits for Core startup and retains its Recorder safety checks.

## Named schedules and automations

Open **Resideo schedules** and choose the thermostat or hot-water zone. Save the original routine as **Normal** using **Save as profile**. Duplicate it for another season, edit the copy and apply it when needed. The [profile guide](docs/PROFILES.md) includes a weather automation you can build in the visual editor or paste as YAML. Keep the integration entry when upgrading. Removing it deletes the profiles.

## Heating and cooling runtime

Open a thermostat under **Settings → Devices & services → Resideo Native**. Compare **Heating runtime last month** with the same thermostat and month in the app. Reports normally refresh hourly. Check disabled entities if a sensor is missing after upgrading. See the [runtime and chart guide](docs/RUNTIME.md), [German instructions](docs/LAUFZEITEN.md) and [release notes](RELEASE_NOTES_0.4.1.md).

## Wireless room sensors

On a supported T9/T10-family (FlyCatcher) thermostat, find **Room priority** on
the thermostat’s device page. Look for paired room sensors under the integration’s
devices. Missing accessory readings may appear as **Unknown** until the sensor
reports them. See the [room sensor guide](docs/ROOM_SENSORS.md),
[release notes](RELEASE_NOTES_0.4.1.md) and [validation evidence](VALIDATION.md).

## Jasper and compatible T9/T10 fan control

Open the climate entity and check whether Fan mode is available. The reported
modes determine what appears; `diffuse` means Circulate. Check the current hold,
setpoints and system mode before and after a fan-only change. If the cloud
reports a boolean `fanRunning`, a separate Fan running binary sensor appears. The v0.3.6b1 tester confirmed fan control and Permanent Hold preservation on three Jasper thermostats; fan-running telemetry was not available on those devices. The T9 reporter confirmed fan mode synchronization on v0.4.2b1; changing a FlyCatcher fan mode can change its hold, and T10 physical fan writes remain unverified. See the [fan guide](docs/FAN_CONTROL.md) for model-specific behavior and test scope.

## Schedule editor and hot water

For legacy T6R hot water, compare the loaded schedule with the Resideo app. Leave optional identity diagnostics disabled unless you need to investigate a rejected schedule. See [DHW compatibility and retest](docs/DHW_IDENTITY_DIAGNOSTICS.md).

1. After installing the update, restart Home Assistant and refresh the browser.
2. Open **Resideo schedules** and select the thermostat or hot-water card. You can also open a thermostat directly through its **Schedule editor** entity under **Settings → Devices & services → Resideo Native**.
3. Choose matching days to edit together, select one exception, or copy a routine to different days. For heating, enter a time and temperature. For hot water, select the On and Off times. Review the affected days and confirm the save.
4. On a heating-only Jasper thermostat, open Geofencing setup to edit Home, Away and optional Sleep. Returning to Timed requires a week to review. A timed JSON backup is useful if the cloud omits the inactive week.
5. Use Pause/Resume on heating-only Jasper thermostats for native scheduling status. The account settings include the optional sidebar shortcut, refresh interval and default hold.

On a heating-only Jasper thermostat, **Switch to Geofencing** opens a setup popup over the current HA page. Phone geofence registration and location permissions are managed in the official app. [Scheduler guide](docs/SCHEDULES.md)
