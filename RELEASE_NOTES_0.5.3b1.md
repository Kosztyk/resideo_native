# Resideo Native v0.5.3b1 · T6 Pro scheduling

This prerelease adds North American timed schedules for Jasper T6 Pro thermostats with heating and cooling. It builds on v0.5.2 and addresses [issue #21](https://github.com/Kosztyk/resideo_native/issues/21). Testing so far used simulated thermostats. Physical T6 Pro verification is still pending.

**[Step-by-step installation, rollback and stable updates](https://github.com/Kosztyk/resideo_native/blob/v0.5.3b1/docs/T6_PRO_BETA.md)**

1. Back up Home Assistant, including settings. Keep a copy of your schedule in the Resideo app.
2. In Marketplace, enable the Resideo Native **Pre-release** switch and choose **v0.5.3b1** from **⋮ → Install another version**. For a manual installation, use [resideo_native-v0.5.3b1-install.zip](https://github.com/Kosztyk/resideo_native/releases/download/v0.5.3b1/resideo_native-v0.5.3b1-install.zip). Restart Home Assistant and refresh your browser.
3. Open **Resideo schedules** at `/resideo-schedules`. On one **Heating and cooling** card, compare the times and both temperatures with the app. No live changes are needed. Please report the result in [issue #21](https://github.com/Kosztyk/resideo_native/issues/21).

## What you can test

- View or edit Wake, Away, Home and Sleep periods. Removing a named period disables it. Reuse its name to reactivate it.
- Save a routine locally with **Save as profile**. Applying a profile can replace that thermostat's entire week. Check the entity ID and location first.
- Keep using **Follow schedule** to resume an existing routine without creating any profiles. Use the official app for dual-mode Geofencing, schedule on/off and deleting the entire routine. Incomplete or conflicting data can keep editing disabled.

To revert, restore your pre-test Home Assistant backup or your original folder for a manual installation. A rollback leaves cloud schedule edits in place. When you finish testing, turn off **Pre-release** and install the next stable update when offered.

[Schedule editor](https://github.com/Kosztyk/resideo_native/blob/v0.5.3b1/docs/SCHEDULES.md#north-american-t6-pro) · [Validation record](https://github.com/Kosztyk/resideo_native/blob/v0.5.3b1/VALIDATION.md)
