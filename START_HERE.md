# Resideo Native 0.5.3b1

Follow the [Marketplace or ZIP installation, test and rollback guide](docs/T6_PRO_BETA.md). For a T6 Pro with Heat and Cool, see [North American schedules](docs/SCHEDULES.md#north-american-t6-pro). The optional [DHW identity diagnostics](docs/DHW_IDENTITY_DIAGNOSTICS.md) are disabled by default. Read the model-specific hold behavior before changing the fan. Keep the existing account, profiles and Recorder history when upgrading.

## FlyCatcher hold and mode sequencing

For T9/T10, see the [hold and command-confirmation guide](docs/FLYCATCHER_HOLD.md). Mode, temperature and preset actions now wait for fresh confirmation before returning success. Standalone preset changes use the APK-backed hold-only endpoint; temperature writes use native schedule-dependent hold semantics. Permanent Hold requires two matching observations. Test through a schedule change before relying on it for unattended use. Jasper normal request payloads and refresh behavior are unchanged; stricter fresh-data safety applies to all models.

## Offline grace period and startup recovery

For brief offline interruptions, enable **Offline grace period** under **Settings → Devices & services → Resideo Native → Configure** (or the scheduler's integration settings). The default is 0 seconds (disabled). Try 90 seconds with a 30-second refresh interval. Retained values are marked stale; commands still require fresh connectivity. This release extends the window to previously known parent records that are temporarily absent or incomplete, including missing temperature units, malformed connectivity and essential heating data. An independently valid DHW zone stays fresh when only heating values are incomplete. Retain your existing account and settings. See the [configuration guide](docs/OFFLINE_GRACE.md). Initial schedule reads no longer block registration; cumulative runtime recovery waits for Core startup and retains its Recorder safety checks.

For a first installation, follow the [setup guide](README.md#installation). To update, back up Home Assistant and replace the complete `/config/custom_components/resideo_native/` folder from the installation ZIP. Restart Home Assistant and hard-refresh the dashboard. Keep your existing account and entities.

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

Beta 6 addresses the reported unmatched root identifier on legacy T6R DHW schedules. First read the schedule and compare with the official app; then make and verify a single reversible change. Keep the existing optional diagnostics preference. See [DHW compatibility and retest](docs/DHW_IDENTITY_DIAGNOSTICS.md).

1. After installing the update, restart Home Assistant and refresh the browser.
2. Open **Resideo schedules** and select the thermostat or hot-water card. You can also open a thermostat directly through its **Schedule editor** entity under **Settings → Devices & services → Resideo Native**.
3. Choose matching days to edit together, select one exception, or copy a routine to different days. For heating, enter a time and temperature. For hot water, select the On and Off times. Review the affected days and confirm the save.
4. On a supported thermostat, open Geofencing setup to edit Home, Away and optional Sleep. Returning to Timed requires a week to review. A timed JSON backup is useful if the cloud omits the inactive week.
5. Use Pause/Resume for native heating schedule status. The account settings include the optional sidebar shortcut, refresh interval and default hold.

The device's **Switch to Geofencing** switch opens a setup popup over the current HA page. Phone geofence registration and location permissions are managed in the official app. [Scheduler guide](docs/SCHEDULES.md)
