# Resideo Native v0.5.4b4

This beta addresses [T6R temporary holds returning HTTP 400 in #24](https://github.com/Kosztyk/resideo_native/issues/24). It adds a heating boost for a specific temperature and duration. **Physical T6R confirmation is pending.** v0.5.3 remains the stable release.

## Two ways to hold a temperature

On a compatible heating-only Jasper thermostat in Heat mode with an active timed schedule, choose one of the following.

- **Temporary hold** keeps the current target until the next scheduled change. This preset sends the target and end time together. It takes no duration parameter.
- **Boost heating** sets a target for 1 to 1,439 whole minutes. It requires a valid location time zone from Resideo and protects existing permanent holds. Resideo receives the local end time, so a confirmed boost can expire even if Home Assistant restarts.

For 22 °C for two hours on a Celsius thermostat, replace the entity ID below and run this action once.

```yaml
action: resideo_native.boost_heating
target:
  entity_id: climate.resideo_thermostat
data:
  temperature: 22
  duration: 120
```

Check the target and expiry in the official app. **Follow schedule** (`preset_mode: none`) ends the hold early. If Home Assistant cannot confirm a write, check the device before retrying. Please follow the [T6R test and troubleshooting guide](https://github.com/Kosztyk/resideo_native/blob/v0.5.4b4/docs/HEATING_BOOST.md) and report results in [#24](https://github.com/Kosztyk/resideo_native/issues/24).

## What carries forward

This build includes the v0.5.4b3 runtime clock, `waiting_for_daily_report` attribute and sanitized connection warnings. It retains the shared single recovery GET for transient transport failures and missing thermostats from b1 and b2, along with existing grace settings. The new action leaves domestic hot water, ordinary temperature changes, dual-mode T6 Pro and T9/T10 controls unchanged.

## Install and roll back

1. Back up Home Assistant. Keep the existing integration entry and saved profiles.
2. In HACS, open **Resideo Native → Redownload**, show prereleases if needed and select **v0.5.4b4**. For a manual install, extract [resideo_native-v0.5.4b4-install.zip](https://github.com/Kosztyk/resideo_native/releases/download/v0.5.4b4/resideo_native-v0.5.4b4-install.zip) and replace only `/config/custom_components/resideo_native/`. Keep a copy of the previous folder outside `custom_components`.
3. Restart Home Assistant and refresh the browser. Confirm `integration_version` is `0.5.4b4` in the Resideo Native diagnostics.
4. To roll back, first end any test hold and disable automations that call the new action. Reinstall your previous version in HACS or restore the previous folder, then restart Home Assistant. Changing integration versions does not cancel a hold on the thermostat.
