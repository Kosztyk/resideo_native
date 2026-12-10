# Resideo Native v0.5.2b1 — manual beta

Based on the published stable v0.5.1 commit `66f0ea097b63fa2ae0e0025809c0f4072672a6bb`. This is the follow-up to [issue #19](https://github.com/Kosztyk/resideo_native/issues/19), not an automatically published release.

## Changes

- A previously validated thermostat omitted from a successful locations response can now retain its last valid climate/DHW display for the configured grace window. An incomplete legacy parent record or missing heating units can also qualify when explicit identity evidence is consistent.
- Persistent absence expires at the original deadline, even between polls. Repeated/mixed failures do not extend it. No previously unknown device acquires a grace snapshot. Explicit hardware, location, ownership, duplicate-ID, zone or unit conflicts invalidate the old display snapshot. A missing zone on a published parent remains immediately unavailable.
- Raw protocol data and display snapshots remain separate. Writes, command readback and profile application require live evidence. Old observations carried through an overlapping command read cannot qualify as a fresh poll. No extra cloud polling or automatic write replay.
- GET HTTP 408 is a transient timeout; a failed schedule-only read remains isolated from normal account discovery. Existing rate limiting and terminal authentication behavior are preserved.
- Anonymous availability target slots, bounded transition history and reason codes in sanitized diagnostics and debug logs. Current missing targets are included in the availability section.
- Stable v0.5.1 editor URL aliases are retained. Existing scheduling, runtime and startup/Recorder recovery logic is unchanged.

## Reporter evidence and test scope

Ryan reported ten short Downstairs Wi-Fi interruptions without HA availability changes on beta 1; grace was not observed active for these interruptions. A separate Upstairs outage lasted 31.284 seconds despite 120 seconds of grace. A single schedule HTTP 408 was recorded, but no timestamp/target correlation was established. Missing/incomplete discovery is a reproduced possible cause, not proof of what happened on his hardware. The pre-existing hot-water schedule identity error is outside this beta and remains unmodified.

## Installation and verification

Back up Home Assistant, replace the complete `custom_components/resideo_native` directory with this beta, restart and hard-refresh your browser. Do not delete the integration entry, profiles or Recorder database. Keep the reporter's 30-second poll / 120-second grace configuration. Let normal operation continue; use the [offline grace guide](docs/OFFLINE_GRACE.md) for what to capture after a recurrence. See [VALIDATION.md](VALIDATION.md) for local tests and limitations. The full pinned HA, Playwright and hosted HACS/Hassfest checks and live offline test are outstanding for this beta.
