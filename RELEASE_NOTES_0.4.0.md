# Resideo Native v0.4.0

## Choose a device, then edit its week

The scheduler opens with cards for the Resideo thermostats and hot-water zones registered in your Home Assistant installation. Select a device to see its schedule. A device link or pinned dashboard card opens that device directly.

- Select a day to add, change, delete or copy heating periods. Hot-water windows have separate On and Off times and can cross midnight or the Sunday/Monday boundary.
- Set Geofencing Home and Away temperatures, create or edit optional Sleep, and switch back to Timed. Editing an existing supported Sleep trigger retains its days. Phone location setup stays in the Resideo app.
- Pause or resume a heating schedule, export or import a timed backup, or change account settings from the device page. An imported week becomes a draft for review.
- Review proposed changes and confirm before saving. Keep editing and Discard and return are separate choices. Cloud readback still verifies writes.

## Compatibility and fixes

- Retain the hour and minute selectors used by the macOS companion app, account-scoped editor links, switch setup popups and embedded dashboard cards. Dashboards using the v0.3.7 editor resource continue to load.
- Display recognized read-only schedules, round Jasper Celsius values for display, and preserve native period precision and metadata when editing other values. Use the Android app's 15-minute default when the legacy heating increment is absent and its 10-minute grid for hot water.
- Copies and backups retain the precise heating temperature. For example, 70 °F displays as 21 °C and still copies or restores as 70 °F. Timed backups from sparse weeks can be imported.
- Accept both known Geofencing setpoint spellings and check the selected device and account again before sending an edit.
- Preserve other devices' room information when verifying a Jasper schedule toggle. Recover room-priority and accessory polling independently, and accept a supported automatic heat/cool range when the cloud reports AutoHeat or AutoCool.

Install through HACS, restart Home Assistant and refresh the browser. The manual installation ZIP contains the integration folder to place under `/config/custom_components/`. Existing account configuration and device links can be reused.

Validation uses Home Assistant, service fixtures and browsers. Previous hardware reports and their firmware versions are recorded separately. [Scheduler guide](https://github.com/Kosztyk/resideo_native/blob/v0.4.0/docs/SCHEDULES.md) · [Validation history](https://github.com/Kosztyk/resideo_native/blob/v0.4.0/VALIDATION.md)
