# Resideo Native v0.5.2b8

Manual beta · 10 December 2026

## What changes for T9 and T10 owners

A Permanent Hold request now waits for two matching cloud readings at least 15 seconds apart. This applies to the preset and to temperature changes that request Permanent Hold. A reversal during verification raises an error. The integration sends no extra write to force the setting. If an action fails, check the app and thermostat before retrying.

If a known FlyCatcher loses its identifying fields, the integration blocks ambiguous commands until reliable identification returns. An unidentified device with no prior family evidence also needs a complete update. If either Auto range limit changes while a command waits, check both limits and retry. This applies even when you supplied both values.

[Issue #20](https://github.com/Kosztyk/resideo_native/issues/20) remains open. Follow the [T10 test sequence](docs/FLYCATCHER_HOLD.md) and check the next scheduled transition. Two matching readings cannot guarantee that a later cloud update will preserve the hold.

## Other changes

- Fan commands reject conflicting device records. Schedule changes cannot be verified using conflicting records.
- Fan and thermostat commands share schedule, expiry and vacation checks while retaining their separate request formats.
- An omitted hot-water connectivity flag still inherits the parent state. When supplied, the flag must be explicitly true for a fresh online reading.
- Grace drops an old display snapshot when the same physical device appears under a new ID. Clearing the editor field prompts for a value. Enter zero to disable grace.
- Existing frontend URLs remain available after upgrading. The [#19 reporter](https://github.com/Kosztyk/resideo_native/issues/19) confirmed recovery, expiration and reversible hot-water editing on b7.

## Upgrade

1. Back up Home Assistant and the existing integration folder.
2. Extract the installation ZIP. Replace the complete `/config/custom_components/resideo_native/` directory with the included `resideo_native` folder. Avoid nesting two folders with the same name.
3. Restart Home Assistant and hard-refresh any open dashboard or kiosk. Confirm version 0.5.2b8 in diagnostics.
4. Keep the existing integration entry, settings, profiles and Recorder history. No reconfiguration is required. Leave optional DHW diagnostics off unless investigating a rejection.

To roll back, restore the previous component folder, restart and hard-refresh. See [validation](VALIDATION.md) for the scope of testing.
