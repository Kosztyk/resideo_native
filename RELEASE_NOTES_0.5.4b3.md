# Resideo Native v0.5.4b3

This beta builds on [v0.5.4b2](https://github.com/Kosztyk/resideo_native/releases/tag/v0.5.4b2). It adds two ways to tell why a reading is missing.

## Waiting for today's runtime

After midnight the thermostat may be online before Resideo reports any runtime for the new day. **Heating runtime today** and **Cooling runtime today** now show a clock icon while waiting. Open the entity to check **Waiting for today's report**. Heating and cooling can arrive separately.

Home Assistant keeps the duration **Unknown** until the first reading. A measured zero appears as zero. Recorder retains the original daily reset, unit and statistics. See the [runtime guide](docs/RUNTIME.md#waiting-for-todays-report) for a dashboard example.

## Connection warnings

Search Home Assistant's Core logs for `Resideo transport failure`. Each warning identifies the request type and exception class, including DNS errors and timeouts. Repeated warnings for the same failure are limited to one every 15 minutes per account. A warning can appear even when the automatic retry succeeds. Read the [logging guide](docs/OFFLINE_GRACE.md#connection-warnings) for details about log retention.

The [single recovery GET](docs/OFFLINE_GRACE.md#testing-v054b2) still covers both interrupted account reads and missing thermostats. No change to write behavior, polling, runtime refresh intervals or grace settings.

## Install and roll back

1. Back up Home Assistant and keep a copy of the current integration folder outside `custom_components`. Keep your existing account and profiles.
2. Extract `resideo_native-v0.5.4b3-install.zip` and replace only `/config/custom_components/resideo_native/`. Check that the manifest is directly inside that folder.
3. Restart Home Assistant, refresh the browser and verify `integration_version` is `0.5.4b3` in the integration diagnostics.
4. To roll back, restore the previous folder and restart Home Assistant. No account or Recorder migration is needed.
