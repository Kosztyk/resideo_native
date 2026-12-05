# Resideo Native v0.5.0b1

This manual beta builds on [v0.4.2b2](RELEASE_NOTES_0.4.2b2.md) and addresses [combined schedule days, issue #17](https://github.com/Kosztyk/resideo_native/issues/17).

## Try a shared week

Open a thermostat's timed schedule. If all seven days match, edit the morning temperature once. Review should list all seven days. Go back to the draft and change only Saturday. Saturday should now appear separately. Restore the same settings and it should rejoin the group. You can discard the draft without writing anything.

Use the individual view to work one day at a time. Use Copy to replace a different day's routine deliberately. Check any fan and room priority notices before confirming. Groups are calculated for the selected device and never stored as links between days. See the [schedule guide](docs/SCHEDULES.md).

For hot water, try a Sunday evening window ending on Monday. Check both days in review and inspect any following days affected overnight. Invalid combinations should leave the existing draft intact.

## Install or roll back

1. Finish pending edits, export important schedules and back up Home Assistant. Keep the old component folder outside `custom_components`.
2. Extract the install ZIP. Replace the complete `/config/custom_components/resideo_native/` folder. Its top level should contain `manifest.json`.
3. Restart Home Assistant and hard-refresh each browser or reopen the companion app. Keep your current account and entities. Check version **0.5.0b1** in diagnostics.
4. If you choose to save a test edit, compare the readback with the official app, including the other days. Check any fan and room settings on supported equipment.
5. To downgrade, restore the previous folder, restart and refresh. A downgrade leaves cloud changes in place. Restore those separately if needed.

This is an offline-tested beta. Physical thermostat and hot-water confirmation are pending. Hosted release checks have not run for this archive.
