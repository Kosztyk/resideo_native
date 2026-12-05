# Resideo Native v0.4.2b2

Manual beta based on v0.4.2b1. The [T9 tester](https://github.com/Kosztyk/resideo_native/issues/16) confirmed fan synchronization in beta 1. Beta 2 still needs testing on physical thermostats.

## What changed

1. **Repeated T9 fan commands.** When the cloud already reports the requested mode, the integration skips the write so a repeating automation does not change the hold. A genuinely different selection can still change the hold, including under Geofencing. See the [fan guide](docs/FAN_CONTROL.md).
2. **Temperature units.** A partial cloud reply can reuse verified Fahrenheit encoding for the same thermostat. When the integration cannot determine the encoding, it withholds ambiguous readings and rejects temperature writes.
3. **Room temperatures.** A generic device label no longer clears the evidence that a thermostat has multiple room groups. Missing readings may be unavailable when the cloud cannot identify the correct room.
4. **Cooling protection.** Observed cooling blocks heating-only schedule writes even when the cloud omits the mode list. Schedule commands check eligibility again after loading the cloud routine. The schedule switches become unavailable if the thermostat loses eligibility.
5. **Schedule imports.** For an active Timed heating schedule, matching weekday and clock retain the destination period's settings. New clocks start without inherited settings. Review the affected periods before saving. Backups contain times and temperatures and cannot reconstruct hidden fan or room choices from another installation.
6. **Weekly and monthly totals.** If Home Assistant can recover the prior period reset but has lost the covered dates, incomplete reports are withheld until coverage recovers or the period changes.
7. **Rate limits.** An existing account keeps the API and authentication retry deadlines across reloads. Setup can wait while a deadline is active. Runtime reports keep their separate retry handling.
8. **Time zones.** New local calendar periods get distinct reset timestamps even if crossing the date line makes their UTC midnights coincide.

These safeguards apply going forward. They do not rewrite existing Recorder history, restore previously overwritten schedules or change existing holds on installation.

## Manual installation

1. Back up Home Assistant and keep the previous component folder outside `custom_components`. Finish any unsaved editor changes and export important schedules.
2. Extract the **install** ZIP and replace the entire `/config/custom_components/resideo_native/` folder. Check that `manifest.json` sits directly inside it.
3. Restart Home Assistant, refresh the browser or reopen the companion app, and verify version **0.4.2b2** in integration diagnostics. Keep the existing account and entity registry.
4. To roll back, restore your previous component folder and restart. Check any settings you changed during testing separately.

## Suggested checks

- On a T9, note the current fan mode, hold and expiry. Request the same mode through Home Assistant. Confirm the hold stays unchanged. If appropriate, try another mode and compare the resulting hold with the app. Wait for confirmation before reversing the change.
- Check room readings and temperature units after reload. Verify that a heating-only Jasper still offers its schedule and that a cooling thermostat cannot edit a heating-only schedule.
- Import a backup into a draft. Review matching and new times, then discard without saving if you only want to inspect the result.
- Compare runtime totals with the same thermostat and calendar period in Resideo. If a total is unavailable, inspect the [runtime diagnostics](docs/RUNTIME.md) before changing any statistics.
