# Resideo Native v0.5.0b3

Manual beta for testing the grouped scheduler and recovery fixes. Keep your current account and device entities.

## What changes

- Copying a Fahrenheit-derived temperature reuses its exact native value when the loaded week identifies it uniquely. For ambiguous copies the editor identifies the original row within that revision. Distinct native settings still matter when grouping and verifying.
- Clearing the last hot-water window can verify an explicit disabled, empty response. An incomplete or conflicting response still requires review. This alternate cloud response has simulated coverage and needs physical confirmation.
- The scheduler checks explicit target identifiers before preparing a write and during verification. Old responses can omit identifiers.
- Interrupted saves show their status and block another submission while the result is uncertain. Check the app and reload before trying again. Verification retries reads only.
- A stored day with duplicate start times needs repair before a portable backup can be made. You can download a separate reference copy, correct the duplicate rows, save, reload and then export a regular backup.
- Heating-only writes require reliable capabilities. A previously cached permission may need a fresh device report after upgrading. Evidence of cooling survives incomplete responses.
- Room readings with ambiguous group ownership can become unavailable until the scoped reading returns.
- Weekly and monthly runtime recovery retries a failed Recorder lookup before accepting partial totals. A delayed history chart can catch up independently of sensor updates.
- Late authentication callbacks cannot replace the current session's saved credentials. Repeated matching setup attempts respect server waiting periods. New setup waits live in memory per normalized email, token fingerprint or anonymous browser flow. Configured accounts persist their deadlines.
- Validation errors use safe field descriptions. Unreadable error responses retain HTTP status handling.
- Older dashboard resource URLs remain available, including beta 2.

## Install

1. Finish pending edits and back up Home Assistant. Save the previous integration directory outside custom_components.
2. Extract the install ZIP into /config/custom_components/ so the manifest is at /config/custom_components/resideo_native/manifest.json. Replace the previous component directory to avoid mixed files.
3. Restart Home Assistant, refresh the browser or reopen the companion app and check diagnostics for 0.5.0b3. Keep your existing config entry.
4. Compare current settings with the app before making a deliberate test edit. For rollback, restore the previous folder, restart and refresh. Cloud changes and historical statistics are independent of the installed files.

## Physical verification

Use a test device or a backed-up routine for changes. Skip unsupported features.

- Check heating, idle, geofencing, Sleep, temporary and permanent holds. Selecting an already active fan mode should leave the hold unchanged.
- Copy one day containing a Fahrenheit-derived setpoint. Compare the saved day, the other six days, fan and room settings in the app. Check that a one-day selection survives Backups.
- On a compatible hot-water device check overnight windows across Sunday. Test a final clear only if intentionally removing the routine.
- Check room identity after reconnection, then compare late runtime reports with the app. An unavailable total can indicate pending recovery. The patch does not rewrite previously damaged Recorder history.

See [validation](VALIDATION.md), [schedules](docs/SCHEDULES.md) and [runtime](docs/RUNTIME.md).
