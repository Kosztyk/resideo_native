# Resideo Native v0.5.4

This stable release adds timed heating boosts for compatible T6Rs, improves recovery from brief connection failures and explains pending daily runtime readings.

## Start or cancel a heating boost

On a heating-only Jasper thermostat in **Heat** mode with an active **Timed** schedule, use **Boost heating** to set a target and duration. For example, to request 22 °C for one hour, replace the example entity ID with your thermostat's climate entity.

```yaml
action: resideo_native.boost_heating
target:
  entity_id: climate.resideo_thermostat
data:
  temperature: 22
  duration: 60
```

- **Check the end time.** On a thermostat with `boost_time_step_minutes: 10`, a 21:51 start ends at 22:50 by default. Add `rounding: next` to end at 23:00. The thermostat handles expiry.
- **Cancel early.** Use `climate.set_preset_mode` with `preset_mode: none` to resume the schedule. To keep the current target until the next period, use `temporary_hold`.
- **Verify the result.** Home Assistant checks the reported target, timed hold and end minute. If delivery is uncertain or the cloud has yet to confirm an accepted request, check the app before trying again. Only confirmation reads repeat.

The [T6R owner in #24](https://github.com/Kosztyk/resideo_native/issues/24#issuecomment-8292047921) confirmed 60-minute boosts and cancellation on b7. Automated tests cover the 10-minute and round-up cases. See the [heating guide](https://github.com/Kosztyk/resideo_native/blob/v0.5.4/docs/HEATING_BOOST.md) for limits and examples. T9/T10, dual-mode T6 Pro and hot-water controls keep their existing actions.

## Connectivity and runtime

- After an eligible connection failure or the first omission of a previously healthy thermostat, the integration can retry the account read once after two seconds. Both cases share the same retry limit. No heating command is replayed by this recovery.
- If a command read and an overlapping poll disagree, the integration blocks commands and confirmation for the affected device until a fresh, consistent update arrives. Other healthy thermostats remain usable. This safeguard also applies with offline grace disabled.
- [Connection diagnostics](https://github.com/Kosztyk/resideo_native/blob/v0.5.4/docs/OFFLINE_GRACE.md) identify DNS and other transport errors. Core warnings include the exception type. Diagnostics record retry outcomes.
- The [runtime sensors](https://github.com/Kosztyk/resideo_native/blob/v0.5.4/docs/RUNTIME.md) show a clock and `waiting_for_daily_report: true` while today's reading is pending. A missing report stays unknown. A reported zero remains valid.

## Install and roll back

Back up Home Assistant before updating. In **Marketplace** or **HACS**, select **v0.5.4**. Beta users can disable prereleases. For a manual update, extract **resideo_native_v0.5.4_home_assistant.zip** into `/config/custom_components/`, replacing only the existing `resideo_native` folder. Keep the existing account entry and profiles. Restart Home Assistant, refresh the browser and verify `integration_version` is `0.5.4` in diagnostics.

To roll back, restore your backup or reinstall the previous version using your original installation method. Restart Home Assistant. Automations that use the new boost action need v0.5.4 or a compatible beta.

[Installation and controls](https://github.com/Kosztyk/resideo_native/blob/v0.5.4/README.md) · [Verification](https://github.com/Kosztyk/resideo_native/blob/v0.5.4/VALIDATION.md)
