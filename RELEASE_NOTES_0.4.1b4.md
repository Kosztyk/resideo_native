# Resideo Native v0.4.1b4

This manual beta includes the [beta 3 corrections](RELEASE_NOTES_0.4.1b3.md) and fixes incomplete backup imports in both schedule editors.

## What changes

Previously, a JSON backup missing Wednesday could propose clearing Wednesday when saved. The editor now rejects a file missing any weekday and leaves your current draft untouched. A complete export remains compatible. An explicitly empty day still means no periods, subject to the device's schedule rules. Check each day in the review before saving.

The check applies only to importing a whole backup. You can still edit and save a single day. Imports do not send a thermostat command. If a day was already cleared by an earlier save, restore it from a known good backup or enter its periods again.

## Install

1. Back up Home Assistant and export any schedules you need. Finish unsaved edits before restarting.
2. Extract the installation ZIP and replace the entire `/config/custom_components/resideo_native/` folder. The manifest belongs directly inside that folder.
3. Restart Home Assistant. Hard-refresh each dashboard or reopen the companion app to load the updated editor.
4. Verify version 0.4.1b4, your schedule and runtime entities. Keep your existing account and entity registry.

To roll back, restore the previous component folder, restart and refresh the dashboard. This leaves cloud schedules and recorded history intact. If upgrading directly from beta 1, keep the time zone unchanged through the first complete report.

The [validation notes](VALIDATION.md) describe offline testing. The [scheduler guide](docs/SCHEDULES.md) covers Geofencing, Sleep, backup and restore. [Deutsch](docs/LAUFZEITEN.md).
