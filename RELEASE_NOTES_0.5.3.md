# Resideo Native v0.5.3 · T6 Pro schedules

North American T6 Pro thermostats that report Jasper, heating and cooling can now open their weekly schedules in Home Assistant. The [issue #21 reporter](https://github.com/Kosztyk/resideo_native/issues/21#issuecomment-7856714088) confirmed that the beta displayed **Open schedule** and the schedule matched the Resideo app. Live schedule writes and profile application on that hardware still await confirmation.

## Using the scheduler

1. Open **Resideo schedules** at `/resideo-schedules`. Use **Show entity IDs** if several properties have the same thermostat name.
2. Select **Open schedule** on a **Heating and cooling** card. Compare the times and both temperatures with the Resideo app.
3. Choose **Save as profile** for a local copy. **Save to Resideo** and applying a profile change the thermostat's routine. Review the selected property and all affected days first.

**Follow schedule** still resumes the existing routine. It needs no additional profile. Use the official app for dual-mode Geofencing, scheduling on/off and deleting the whole routine.

## Corrections since v0.5.3b1

- An incomplete week can no longer turn a missing day into a blank day in a heat/cool backup. If you exported a backup from an incomplete beta view, reload a complete week and export it again.
- Creating the first schedule from a saved profile requires all four named slots per day, including inactive slots. New or reactivated times must respect the thermostat's increment.
- Manual Celsius controls follow the same half-degree steps as the weekly editor. The writer checks both targets after conversion to the thermostat's units.
- Partial device reports preserve conflicting model information. An automatic changeover thermostat with a missing temperature gap keeps its schedule readable and blocks edits until valid limits return.

## Updating

Back up Home Assistant, then install **0.5.3** from Marketplace or HACS. Beta users can turn off **Pre-release** to receive stable offers. For manual installation, extract **resideo_native_v0.5.3_home_assistant.zip** and replace only `/config/custom_components/resideo_native/`. Keep the existing integration entry and saved profiles. Restart Home Assistant and refresh the browser or reopen the companion app.

[Scheduler guide](https://github.com/Kosztyk/resideo_native/blob/v0.5.3/docs/SCHEDULES.md#north-american-t6-pro) · [Profiles and automations](https://github.com/Kosztyk/resideo_native/blob/v0.5.3/docs/PROFILES.md) · [Validation](https://github.com/Kosztyk/resideo_native/blob/v0.5.3/VALIDATION.md)
