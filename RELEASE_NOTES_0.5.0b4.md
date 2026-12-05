# Resideo Native v0.5.0b4

Manual corrective beta. Existing account entries, entity IDs, grouped schedules and portable backup format remain in use.

**Finish or record unsaved edits before upgrading. Reload each schedule after the upgrade.** A revision from an older version cannot authorize a new write. Automations must read the current schedule and use the revision returned for that specific target.

## Changes

- A retired connection cannot issue a new command, confirm an old result, replace current capability data or request a sign-in for a superseded session. A request already transmitted can still reach Resideo. Check the app after an interrupted save.
- The client checks all devices in a location poll before waiting for room readings. A reordered list of the same heating modes no longer blocks editing.
- A revision covers the routine and known target identity. A changed thermostat, zone or relevant unit invalidates stale review. Hot-water identity checks recognize both internal ID spellings and reject conflicting evidence.
- Runtime sensors reconcile older restore data with Recorder. Weekly and monthly sensors can withhold a subtotal until coverage recovers. Daily and yearly sensors use recorded meter and period information when available. An identified replacement meter gets a new statistics boundary. No historical records are rewritten.
- T9 fan handling checks identity and current settings again after authentication renewal. A redundant request leaves the hold alone. A genuinely different mode can still change the hold as described in the [fan guide](docs/FAN_CONTROL.md).
- Geofence review distinguishes unknown existing Sleep days from the proposed days. Unsupported legacy triggers cannot be edited accidentally. Home and Away can still be edited while leaving Sleep untouched.
- A replacement that appears to retain omitted fan or room settings can remain unconfirmed. The editor identifies affected days. Check the app before retrying.
- Earlier dashboard resource links remain available, including beta 3.

## Install and verify

1. Back up Home Assistant. Keep a copy of the current component outside custom_components. Finish pending changes.
2. Replace the entire integration directory with the resideo_native folder from the install ZIP. Verify /config/custom_components/resideo_native/manifest.json.
3. Restart Home Assistant. Hard-refresh the browser or reopen the companion app. Check diagnostics for 0.5.0b4 and reload open schedules. Keep the existing account.
4. Compare temperatures, scheduling mode, holds, room selection and runtime totals with the app. On a test routine, check a single-day edit, grouping, backup import and readback. Review the days before saving.
5. Where hardware permits, check T9 fan no-ops and actual changes, legacy Sleep review, overnight hot water and a deliberate final clear. Do not clear a live routine merely to test.
6. To roll back, restore the previous integration folder, restart and refresh. Reload schedules. Undo cloud edits separately if necessary.

## Limits

The integration can compare only identities reported by the cloud or established previously. A device replacement with no distinguishable identity cannot be proved locally. A missing runtime report can keep a total unavailable during recovery. Omitting a period option requests no explicit value for that field. The cloud can supply defaults. Verification cannot guarantee deletion of every undocumented server option.

See [validation](VALIDATION.md), [schedules](docs/SCHEDULES.md), [runtime](docs/RUNTIME.md) and [changed files](CHANGED_FILES.md).
