# Resideo Native v0.5.0b2

This manual beta addresses the seven findings from the [grouped scheduler](https://github.com/Kosztyk/resideo_native/issues/17) review. It includes the previous T9, runtime and scheduler changes.

## Changes to test

1. **Selected days.** Choose Only under Tuesday, edit it and save. Restore the matching routine and save again. Tuesday stays selected when the group rejoins and when you return from Backups. Select the group heading to edit all matching days.
2. **Overnight review.** Removing the last period can affect the next morning even when the temperature stays the same. Review now flags possible inherited setting changes, including fan and room priority, across empty days and the Sunday boundary.
3. **Legacy hot water.** You can move a misplaced transition to repair a repeated On or Off sequence. Ordinary edits still protect existing windows and the complete week must pass validation before saving.
4. **Temperature precision.** Changing a Fahrenheit-derived value can immediately reunite matching days. Untouched exact setpoints and distinct native settings remain separate when needed.
5. **Backup safety.** Leaving Backups or selecting another file invalidates the earlier read. A changed request requires a fresh review. Changing schedule type also requires confirmation.
6. **Cloud verification.** A conflicting schedule format, changed native setpoint or missing submitted period setting can leave a save unconfirmed. Check the official app and reload before retrying. The integration retries reads only.
7. **Duplicate start times.** Use the original row labels to move or remove the intended entry. Check the review before saving. Repair ambiguous times directly on the device's schedule before importing a portable backup. If you cannot distinguish two rows, check the official app first.

See the [scheduler guide](docs/SCHEDULES.md) for details.

## Manual installation and rollback

1. Finish pending edits. Back up Home Assistant and export important schedules. Keep the previous integration folder outside `custom_components`.
2. Extract the install ZIP and replace `/config/custom_components/resideo_native/`. Check that `manifest.json` is directly inside that folder.
3. Restart Home Assistant. Hard-refresh each browser or reopen the companion app. Keep your existing account and entities. Check version **0.5.0b2** in diagnostics.
4. Compare a deliberate test save with the same device in the official app. Check the other days and any fan or priority settings.
5. To roll back, restore the old folder, restart and refresh. Restore any cloud schedule edits separately.

This build has local automated coverage. Physical heating and hot-water confirmation and hosted release checks remain pending.
