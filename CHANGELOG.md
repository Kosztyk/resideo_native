# Changelog

## [0.5.4](RELEASE_NOTES_0.5.4.md) — Stable

- Fix **Temporary hold** on heating-only Jasper thermostats and add [Boost heating](docs/HEATING_BOOST.md) for a target and duration. Choose the nearest or next supported end minute. Cancel with **Follow schedule**. [Issue #24](https://github.com/Kosztyk/resideo_native/issues/24#issuecomment-8292047921) includes the T6R field report.
- Verify timed holds against fresh readings of the target, hold status and expiry. Distinguish rejected commands from unconfirmed results in diagnostics. Never automatically repeat a timed heating write.
- [Retry the account read once](docs/OFFLINE_GRACE.md#account-poll-recovery) for eligible transport failures or the first omission of a previously healthy thermostat. Record DNS and other exception types, retry outcomes and sanitized warnings for [#22](https://github.com/Kosztyk/resideo_native/issues/22).
- Fix a race found during the b7 review. An overlapping command read cannot authorize a write or confirm its result from a retained snapshot when discovery disagrees, even with grace disabled.
- Show [pending daily runtime reports](docs/RUNTIME.md#waiting-for-todays-report) without inventing zero readings. Keep previous schedule dashboard URLs working.
- Add a [controls and entities guide](README.md#find-controls-and-entities), including [fan automation examples](docs/FAN_CONTROL.md) for [#23](https://github.com/Kosztyk/resideo_native/issues/23).

## [0.5.4b7](RELEASE_NOTES_0.5.4b7.md) — beta

- Allow more short [heating boosts](docs/HEATING_BOOST.md#how-the-end-time-is-chosen) on heating-only Jasper thermostats after [T6R feedback on b6](https://github.com/Kosztyk/resideo_native/issues/24#issuecomment-8290105069). The default `nearest` option allows up to five minutes of adjustment within half the requested duration. Use `rounding: next` to round up.
- Show `boost_time_step_minutes` on the climate entity. Suggest compatible durations when the requested timing falls outside the limits.
- Add `rounding` and `effective_duration_minutes` to [boost diagnostics](docs/HEATING_BOOST.md#read-the-confirmation-history). Keep the existing confirmation delays, exact target and expiry checks, read retries and single-write protection.

## [0.5.4b6](RELEASE_NOTES_0.5.4b6.md) — beta

- Use the thermostat’s reported time increment for [heating-only Jasper boosts](docs/HEATING_BOOST.md#how-the-end-time-is-chosen) in [#24](https://github.com/Kosztyk/resideo_native/issues/24#issuecomment-8289514835). Keep minute precision when no increment is available.
- Reject an adjustment greater than five minutes or 25% of the requested duration. Skip the write if less than half the requested duration remains.
- Add the duration, increment, planned adjustment and observed difference to [boost diagnostics](docs/HEATING_BOOST.md#read-the-confirmation-history). Require an exact match for the selected end minute, heating target and timed hold. Keep the existing read retries and single-write protection.
- Preserve **Temporary hold** until the next period, T9/T10 and dual-mode T6 Pro controls, and domestic hot water.

## [0.5.4b5](RELEASE_NOTES_0.5.4b5.md) — beta

- Improve [T6R timed hold confirmation](docs/HEATING_BOOST.md#how-confirmation-works) for [#24](https://github.com/Kosztyk/resideo_native/issues/24). Compare valid 12-hour and 24-hour expiry clocks to the minute and require the requested heating target and explicit timed hold.
- Accept matching fresh account polls promptly and allow two later checks for delayed updates. Never replay a timed heating write after a disconnect.
- Distinguish rejected requests, uncertain delivery and accepted requests that remain unverified. Keep a sanitized history in `timed_hold_confirmations`. An unverified action still raises an error.
- Keep existing account recovery and polling behavior, T9/T10 and dual-mode T6 Pro controls, and domestic hot-water actions.

## [0.5.4b4](RELEASE_NOTES_0.5.4b4.md) — beta

- Address [#24](https://github.com/Kosztyk/resideo_native/issues/24) on heating-only Jasper thermostats. Temporary hold now requests the current heating target until the next period of an active timed schedule.
- Add [`resideo_native.boost_heating`](docs/HEATING_BOOST.md) with a temperature and a duration in minutes. Resideo receives a thermostat-local end time, so ending a confirmed boost does not require a running Home Assistant script.
- Check the target, hold status and expiry against fresh cloud data. An unconfirmed write raises an error without a second write.
- Retain the single account recovery GET, grace behavior, DNS and missing-device diagnostics, pending daily runtime indication and sanitized connection warnings from the previous betas.

## [0.5.4b3](RELEASE_NOTES_0.5.4b3.md) — beta

- Show a clock icon and a translated `waiting_for_daily_report` attribute on today's heating and cooling sensors until Resideo supplies a value for that mode. List pending sensors in thermostat diagnostics.
- Leave missing durations unknown and preserve Recorder history, measured zero hours and existing calendar resets.
- Include sanitized exception types in rate-limited Core warnings. Preserve both account retry paths, the single extra GET limit and all write safeguards.
- Keep the v0.5.4b2 schedule editor and launcher URLs available after upgrading.

## [0.5.4b2](RELEASE_NOTES_0.5.4b2.md) — GitHub prerelease

- Check the account again after two seconds when a successful poll first omits an eligible online thermostat. The [missing-device check](docs/OFFLINE_GRACE.md#testing-v054b2) shares one extra GET per poll with transport recovery and works even with grace disabled.
- Keep healthy thermostats usable. Block commands and schedule reads for missing targets until fresh online data arrives. If recovery fails, count grace from the initial omission. Persistent absences do not cause repeated checks.
- Track `missing_device_retries` separately from transport retries and add [DNS troubleshooting](README.md#dns-lookup-failures) for [issue #22](https://github.com/Kosztyk/resideo_native/issues/22).
- Preserve both schedule editor and launcher URLs from v0.5.4b1.

## [0.5.4b1](RELEASE_NOTES_0.5.4b1.md) — GitHub prerelease

- Retry the account locations GET once after two seconds on a transient connection failure before headers or during a 2xx response body. [Issue #22](https://github.com/Kosztyk/resideo_native/issues/22) describes brief interruptions affecting all targets together.
- Keep commands and schedule reads blocked while recovery is pending or data is stale. No new retries for writes, authorization, command verification, schedule requests, timeouts, HTTP errors or malformed data. Keep existing polling intervals and cooldowns.
- Add [transport diagnostics](docs/OFFLINE_GRACE.md#read-the-results) with exception types, the last 50 failures and account poll retry outcomes. Distinguish sign-in from token refresh.

## [0.5.3](RELEASE_NOTES_0.5.3.md) — Stable

- Add North American timed schedules and profiles for compatible Jasper T6 Pro thermostats. The [issue #21 reporter](https://github.com/Kosztyk/resideo_native/issues/21) confirmed scheduling on four units, saving a profile and a reversible temperature edit on one unit. Both changes appeared in the official app and the other three units were unaffected.
- Prevent missing days becoming blank days in backups and require all four named slots per day when creating a first schedule from a saved profile.
- Check time increments on reactivation, align Celsius controls, verify converted temperatures and block automatic changeover writes when the minimum temperature gap is unknown.
- Preserve conflicting model evidence across partial polls and keep v0.5.3b1 dashboard links working.

## [0.5.3b1](RELEASE_NOTES_0.5.3b1.md) — GitHub prerelease

- Add North American timed schedules and profiles for dual-mode Jasper T6 Pro thermostats in [issue #21](https://github.com/Kosztyk/resideo_native/issues/21).
- Preserve both targets and disabled named slots. Review the selected thermostat by entity ID when multiple properties use the same name.
- Validate one device and location per save, compare the cloud readback and retain existing heating-only and hot-water behavior.

## [0.5.2](RELEASE_NOTES_0.5.2.md) — Stable

- Extend offline grace to incomplete or missing thermostat observations. Restore compatible Jasper hot-water schedules and add optional identity diagnostics.
- Verify FlyCatcher mode, temperature and preset commands. Check Permanent Hold twice. Physical persistence across the next T10 schedule transition remains unverified.
- Reject conflicting identities and stale Auto ranges. Preserve existing settings, profiles and scheduler URLs, including v0.5.2b8.

## [0.5.2b8](RELEASE_NOTES_0.5.2b8.md) — Manual beta

- Verify FlyCatcher Permanent Hold twice. Block ambiguous family changes and stale Auto ranges. Share hold planning across fan and climate commands.
- Reject conflicting discovery records for fan writes and schedule confirmation. Tighten hot-water connectivity, grace identity and editor validation. Preserve earlier frontend URLs.

## 0.5.2b7 — APK-backed hold semantics and incomplete observations (manual beta)

- Restore native FlyCatcher preset-only hold requests; use Timed HoldUntil and HH:mm expiry, Geofencing TemporaryHold, and schedule-aware temperature changes. Carry native AutoHeat/AutoCool direction in range writes. Confirm mode, targets, status and applicable expiry without replay.
- Require literal online status and complete essential heating observations; preserve bounded display grace independently of valid DHW data. Reject commands on incomplete observations even with grace disabled.
- Retain the beta 6 DHW identity fix, optional diagnostics, existing sequencing, startup and Recorder recovery. Hardware confirmation of issue #20 remains pending.

## 0.5.2b6 — Legacy DHW root metadata compatibility (manual beta)

- Address Ryan’s confirmed nonempty, unmatched root deviceID response when only the DHW internal ID is unavailable. Use the existing parent-scoped legacy DHW endpoint and live identity guards; never promote the response identifier to a hardware identity or command address.
- Pin opaque metadata across readback and bind reviewed schedules and profiles to it; reject known foreign identities and contradictory assignment metadata. Retain all beta 5 corrections and opt-in diagnostics. No additional polling.
- Hardware confirmation is pending.

## 0.5.2b5 — FlyCatcher hold and command sequencing (manual beta)

- Request permanent hold with current active setpoints on FlyCatcher, after fresh target and settings validation; preserve existing holds during temperature writes.
- Confirm mode, temperature and preset from fresh discovery before completing the action. Serialize dependent operations per device; reject queued actions after failure; share verification reads and respect account cooldown.
- Retain all beta 4 DHW, optional diagnostic, availability and startup changes; preserve beta 4 editor URLs.
- Hardware confirmation of issue #20 is pending. Jasper command format and refresh behavior are unchanged.

## 0.5.2b4 — Optional DHW identity diagnostics (manual beta)

- Retain beta 3 DHW compatibility, beta 1 availability, command safety and startup corrections.
- Restore opt-in, per-account DHW identity diagnostics; disabled by default, bounded to 32 rejections, no raw identities or additional requests.
- Expose the option in native HA and scheduler settings, preserve it across other option saves, and retain prior frontend URLs.

## 0.5.2b3 — DHW schedule compatibility (manual beta)

- Restore acceptance of unassigned/default DHW response metadata and independently known internal-ID aliases, retaining target-scoped reads, revision and readback validation. Heating checks are unchanged.
- Preserve beta 1 availability fixes; omit beta 2 diagnostic-only DHW instrumentation. Keep older beta editor URLs working.

## 0.5.2b1 — Issue #19 follow-up (manual beta)

- Retain bounded display grace for omitted or incomplete previously observed thermostat records and omitted heating temperature units. Explicit conflicts, terminal failures and ownership changes invalidate the old snapshot.
- Preserve independent heating/DHW availability, reject writes and readback based on retained observations, and classify GET HTTP 408 as a transient timeout without replaying writes.
- Record anonymous per-target availability transitions, bounded diagnostics history and explicit reason codes; add regression tests for missing-device responses and overlapping reads.
- Preserve the v0.5.1 startup, Recorder and schedule logic. Retain the stable editor URLs.

## 0.5.1 — 2026-12-08 (stable release candidate)

- Optional per-target offline grace period (0–300 s, disabled by default) for thermostat and domestic-hot-water display states; explicit stale metadata and bounded deadlines; addresses #19 and the transient availability aspect of #5.
- Preserve real connectivity checks, authentication, rate limiting, device identity, command readback and all existing cloud-write safeguards. No extra polling and no automatic write replay.
- Register Geofencing entities without blocking on the first schedule read. Deduplicate background reads and cancel obsolete work.
- Defer restored runtime recovery until Home Assistant has started; retain Recorder commit synchronization, reset and coverage validation, and genuine post-start warning thresholds. Add detailed timing diagnostics.
- Stable version metadata and backwards-compatible beta editor/launcher URLs. Retain profiles, grouped schedules, fan control, room sensors and existing settings.
- The maintainer’s beta 2 startup was 13.54 s with no operational warnings in the inspected logs; all 13 entities recovered. See validation and release notes for exact scope. Stable publication requires all five hosted jobs to pass on the release commit.

## 0.5.1b2 — Startup and Recorder recovery (manual beta)

- Move the initial Geofencing cloud read out of blocking entity-platform initialization; avoid overlapping initial/poll/profile reads and cancel on removal.
- Defer Recorder recovery and its warning clock until HA Core has started, retain reset/coverage safeguards, and expose separate commit/read timing diagnostics.
- Preserve the offline grace period, native write payloads and all existing entity identities.

## 0.5.1b1 — Optional offline grace period (manual beta)

- Add bounded, per-target last-known display snapshots for brief offline observations and transient account failures (issues #19 and #5). Default disabled.
- Retain raw connectivity for all command, readback, profile and runtime safety checks; expire grace independently of polling.
- Expose stale-state diagnostics and integrate the new option in native HA and scheduler settings. Add regression tests and an offline-grace guide.

## 0.5.0 — Named schedules, automation and FlyCatcher fan control

- Promote v0.5.0b8 without functional changes; synchronize versions and documentation.
- Add compatible T9 fan support, grouped days, local named schedule profiles and automation actions since v0.4.1.
- Retain account, schedule and runtime integrity safeguards; document Recorder startup latency and hardware validation scope.
- Publish only after successful hosted validation of the exact main commit. See [release notes](RELEASE_NOTES_0.5.0.md).

## 0.5.0b8 — Recorder recovery corrective beta

- Retain ownership of running Recorder commit and read jobs across account reloads.
- Dispatch independent sensor reads with a global concurrency cap; retry actual failures quickly.
- Protect all cumulative reset periods consistently. See [release notes](RELEASE_NOTES_0.5.0b8.md).

## 0.5.0b7 — Recorder recovery corrective beta

- Batch local reset reads, cap recovery retry delay at 30 seconds and expose pending recovery diagnostics. Preserve existing coverage and calendar safeguards. See [release notes](RELEASE_NOTES_0.5.0b7.md).

## 0.5.0b6 — Manual hardening candidate

- Defer restored runtime total Recorder lookups without publishing unreconciled totals.
- Expire stale profile matches and reuse recent observed schedules.
- Isolate profile operations by target while retaining atomic storage and native command serialization.
- Synchronize native schedule switch writes and add redacted setup/request diagnostics.
- Clarify manual installation versus HACS version tracking. See [release notes](RELEASE_NOTES_0.5.0b6.md).

## 0.5.0b5 — Named schedule profiles, manual beta

- Store named routines per thermostat or hot-water zone, including supported Geofencing routines. Manage local copies in the scheduler.
- Apply a profile from the editor, a Home Assistant select or `resideo_native.apply_schedule_profile`. Check current device and mode, skip matching writes and verify changes.
- Detect external schedule changes and display **Custom** for an unmatched routine.
- See the [upgrade notes](RELEASE_NOTES_0.5.0b5.md) and [weather automation example](docs/PROFILES.md).

## 0.5.0b4 — Manual corrective beta

- Invalidate retired clients and check the latest device evidence before issuing or confirming commands.
- Bind schedule revisions to their targets, support hot-water ID aliases and tolerate reordered modes.
- Recheck T9 fan settings after renewal. Clarify legacy Sleep edits and verify dropped period settings.
- Reconcile runtime coverage with Recorder and separate replacement meters.
- Retain beta 3 dashboard links. See the [upgrade notes](RELEASE_NOTES_0.5.0b4.md).

## 0.5.0b3 — Manual beta

- Preserve unambiguous copied native temperatures, verify explicit device identity and handle the final empty hot-water schedule.
- Protect heating-only commands, room attribution, runtime recovery and account credentials across partial updates.
- Separate chart processing from sensor refresh, honor setup waiting periods, limit cloud error details and clarify interrupted saves and duplicate-time exports.
- Keep earlier dashboard links. See the [beta guide](RELEASE_NOTES_0.5.0b3.md).

## 0.5.0b2 — Grouped schedule corrections, manual beta

- Keep explicit day selections within the current device session. Regroup matching edited setpoints while retaining original precision when needed.
- Warn about inherited settings across midnight. Allow repairs to legacy water sequences and distinguish original rows with duplicate clocks.
- Ignore obsolete backup reads and check that the outgoing request still matches the review. Verify the returned schedule format, native values and transmitted settings.
- Retain beta 1 dashboard links. See the [test and installation guide](RELEASE_NOTES_0.5.0b2.md).

## 0.5.0b1 — Grouped schedules, manual beta

- Edit matching heating and hot-water days together, select exceptions and switch to individual days. Matching routines regroup automatically.
- Check retained settings when comparing days. Review affected days and changes at midnight before saving. Validate overnight windows across the repeating week.
- Keep v0.4.2b2 dashboard URLs available. See the [beta guide](RELEASE_NOTES_0.5.0b1.md).

## 0.4.2b2 — Manual regression beta

- Skip redundant FlyCatcher fan writes and check delayed reversals.
- Preserve temperature encoding, multi-group evidence and cooling restrictions across incomplete polls.
- Explain retained and removed period settings before restoring a Timed backup.
- Protect weekly and monthly recovery, separate daily resets across date-line changes and retain account retry deadlines.
- See the [upgrade guide](RELEASE_NOTES_0.4.2b2.md).

## 0.4.2b1 — Manual T9 fan beta

- Add conditional FlyCatcher fan commands with schedule-dependent holds. Keep Jasper commands unchanged and serve existing v0.4.1 dashboard URLs. See the [test guide](RELEASE_NOTES_0.4.2b1.md).

## 0.4.1 — 4 December 2026

- Add per-thermostat heating and supported cooling runtime from Resideo Cloud ([#15](https://github.com/Kosztyk/resideo_native/issues/15)). View today, yesterday, this week, this month, last month, this year and the latest report date.
- Add daily Recorder statistics and coverage diagnostics. Protect annual totals from incomplete reports and preserve identifiable dates across time-zone changes.
- Preserve supported equipment modes and runtime retry deadlines across reloads. Avoid ambiguous room readings and conflicting control of shared devices.
- Reject incomplete schedule backups, preserve unchanged legacy times and day settings, verify retained fan and room settings, and recover unsent edits after reconnecting.
- Promote beta 4 with stable versioned assets and compatibility routes. See [release notes](RELEASE_NOTES_0.4.1.md) and [German instructions](docs/LAUFZEITEN.md).

## 0.4.1b4 — Check schedule backups before import

- Require all seven weekday keys in heating and hot-water backups before filling or sorting periods. Keep the current draft on rejection. Explicit empty lists remain valid subject to schedule rules.
- Keep beta 3 dashboard URLs working and test missing weekdays, empty days and normal restore.
- See the [manual upgrade guide](RELEASE_NOTES_0.4.1b4.md).

## 0.4.1b3 — Manual regression beta

- Restore compatible legacy times, retain settings on unchanged day copies, verify fan and room priority, and recover from interrupted editing.
- Keep room readings separate when group information disappears. Remember advertised equipment modes and runtime request cooldowns across reloads.
- Protect annual totals from partial reports and daily statistics from duplicate imports after a time-zone change.
- See the [upgrade notes and limitations](RELEASE_NOTES_0.4.1b3.md).

## 0.4.1b2 — Runtime corrections and scheduler recovery

- Enable supported runtime sensors by default, retain explicit user choices and add last month's readings. Include German runtime labels and a [German comparison guide](docs/LAUFZEITEN.md).
- Protect totals when reports lose coverage, preserve calendar resets across time-zone changes, expire stale readings during rate limits and retain known heat/cool capabilities when a response omits them.
- Reconcile delayed daily observations in separate per-device Recorder statistics for charting. Preserve existing sensor histories.
- Keep one owning account per shared thermostat. Avoid assigning ambiguous room readings to another group when group requests fail.
- Recover the Geofencing switch after startup errors, follow availability in the picker and editor, preserve unchanged Fahrenheit boundaries and distinguish restoring an inactive routine from replacing it.
- Keep earlier dashboard URLs working. See the [manual beta guide](RELEASE_NOTES_0.4.1b2.md).

## 0.4.1b1 — Optional runtime reports

- Add dated Resideo cloud heating and cooling runtime sensors for supported thermostats. Enable individual periods on the device.
- Keep report polling separate from thermostat commands and show report availability in diagnostics.
- Preserve the v0.4.0 dashboard resource URL. [Manual beta guide](RELEASE_NOTES_0.4.1b1.md)

## 0.4.0 — Redesign the scheduler

- Select an installed Resideo thermostat or hot-water zone, then view and edit its week. Geofencing and Sleep, native schedule Pause/Resume, backups and account settings share the device page.
- Preserve sparse backups and native heating period data. Match Jasper time increments, Celsius display and hot-water window authoring to the Android app.
- Fix schedule-status readback in mixed-device accounts, independent T10 room-priority recovery and AutoHeat/AutoCool temperature-range writes.

## 0.3.7 — HACS metadata and CI maintenance

- Add the thermostat integration category and enforce it in packaging checks.
- Update checkout, setup-python and setup-node to supported Node.js 24 releases.
- Use IPv4 loopback in local HTTP test clients to avoid blocked IPv6 connection attempts without relaxing network restrictions.
- Correct published v0.3.6 documentation and synchronize version metadata and the publication gate. No thermostat command behavior changes.

## 0.3.6 — Jasper fan control

- Promote the hardware-tested v0.3.6b1 mode-only native POST and Home Assistant `auto`, `on`, `diffuse` mappings ([issue #13](https://github.com/Kosztyk/resideo_native/issues/13)). The reporter confirmed Permanent Hold, Heat and setpoint preservation across three Jasper thermostats on HA 2026.11.0.
- Allow explicit Jasper model fallback for known generic device types; reject known conflicting families and malformed identifiers. Other model families, FollowSchedule and speed writes remain unsupported.
- When configured HVAC is Off, explicit fan-running telemetry can report HVAC Fan; missing or false telemetry preserves Off. Heating/cooling retain precedence when HVAC is enabled. Fan activity remains optional and was not reported by the three beta devices.
- Add fan-specific delayed, bounded, superseded and independent read-back regression cases, protocol failure/concurrency tests and typed fan sensor discovery. Preserve existing coordinator and native command behavior.
- Synchronize stable version metadata and prepare the v0.3.6-only release workflow. Hosted validation completed successfully and v0.3.6 was published.

## 0.3.5 — Schedule time dropdowns and individual room-sensor readings

- Use hour and minute dropdowns in Timed heating, hot water and Geofencing Sleep schedules. The Timed setup popup stacks fields on narrow screens so both digits stay visible. [PR #10 by Alex-ley-scrub](https://github.com/Kosztyk/resideo_native/pull/10)
- Preserve stored times outside the minute increment, explain how to correct them on save, and handle browsers that emit only a change event for Sleep selections.
- Keep missing room-sensor measurements unknown and preserve explicit motion readings. Read each accessory's priority-exclusion flags from its own record and skip malformed entries. [Issue #11](https://github.com/Kosztyk/resideo_native/issues/11)
- Validate stable and prerelease manifest versions and use the manifest version in browser tests.

## 0.3.4 — FlyCatcher wireless room sensors and priority

- Add available Smart Room Sensor measurements and diagnostics for compatible T9/T10-family thermostats.
- Add single-room, multiple-room, All rooms and Follow Me selection with bounded cloud readback.
- Request a temporary override for scheduled Follow Me and preserve the reported hold type for an existing hold. Suppress transitional FlyCatcher zero targets.
- Use `via_device_id` for room accessory links and support the native Home Assistant 2026.11 climate temperature API.
- Promote the tested b7 component with stable version metadata. See [release notes](RELEASE_NOTES_0.3.4.md) and [issue #9](https://github.com/Kosztyk/resideo_native/issues/9).

## 0.3.3 — Correct Honeywell T6 HVAC Idle reporting

- Map Resideo `operationStatus.mode = EquipmentOff` to `HVACAction.IDLE` when a thermostat is in an enabled heating/cooling mode.
- Prioritize configured HVAC `Off` over a stale equipment status; continue to report actual Heat, Cool, and Fan status without temperature-based inference.
- Leave unknown or missing statuses unknown, and retain all thermostat commands, authentication, schedules, and polling behavior unchanged.
- Align schedule-editor version strings, displayed caption, versioned import URL, root test package version and release workflow gate to 0.3.3.
- Add HVAC mapping regression tests and document the real Jasper/T6 v0.3.2 diagnostic evidence. The v0.3.3 fix is not yet confirmed by post-install physical testing.

Related issue: [#7](https://github.com/Kosztyk/resideo_native/issues/7). Release details: [RELEASE_NOTES_0.3.3.md](RELEASE_NOTES_0.3.3.md).

## 0.3.2 — Confirm hot-water modes after delayed cloud updates

- Incorporate the bounded command readback proposed by Alex-ley-scrub in
  [PR #6](https://github.com/Kosztyk/resideo_native/pull/6): one immediate read,
  then up to three GETs separated by 5, 10 and 15 seconds, stopping on confirmation.
- Keep commands without a confirmation check, including heating temperature,
  HVAC mode and hold commands, at one immediate refresh.
- Track hot-water verification separately per device. Supersede only the same
  zone's accepted command, protect against out-of-order service completion and
  cancel tasks on account unload/reload.
- Require a successful response from a request started after the command,
  plus a known mode on an online DHW zone. Unknown mode cannot confirm boost
  cancellation; failed reads cannot reuse stale data as proof of success.
- Reuse confirmation supplied by a normal poll; stop extra reads on rate
  limiting or reauthentication. Never repeat the write.
- Update integration/editor versions, release metadata, documentation and the
  HA regression suite. The configured account and schedule polling intervals,
  availability behavior, and schedule protocol remain as in 0.3.1.
- Built from the supplied 0.3.1 integration. Local package only; no GitHub
  publication or live heating commands were performed for this build.

## 0.3.1 — Cloud schedules, visual editor and verified Jasper/DHW results

First published release after 0.1.8, consolidating the local schedule builds
developed on 27 October 2026:

- Import/edit heating and hot-water schedules using response actions and a
  visual editor, with per-day merging, backups, copying and reviewed saves.
- Support individual row/day deletion, native schedule On/Off, visible editor
  entities, a Geofencing left/right switch with setup/review popups and an
  optional sidebar switch (Off by default).
- Validate EMEA write fields and the DHW 10-minute grid; retry readback GETs
  without replaying PUTs or treating accepted delivery as confirmed application.
- Record the requester's verified 0.3.1 heating/DHW schedule and Off tests on
  T6H700RW4011 / firmware 6.0.1.50 / HA OS 2026.10.4, plus a working DHW boost.
- Document native Off frost protection without adding a frost control.
- Declare the HTTP component used by the editor's static asset registration,
  correcting the dependency issue detected by the release's Hassfest run.

- Follow the Android app's final legacy serializer: `sleepMode.triggers` contains
  the sleep start/end and all seven native day names. 0.3.0 incorrectly sent the
  internal model's flat start/end fields.
- Check sleep day coverage during readback while allowing harmless day ordering
  and time formatting differences. Uncertain readback never repeats the PUT.
- Add an independent wire fixture for the reported 25/25/23°C, 22:00–09:00 case
  and regression coverage for creation, editing and incomplete readback.
- Include all Python/HA, JavaScript and browser regression tests and gate
  publication on HACS, Hassfest and the full validation workflow. The maintainer
  reports working Geofencing; specific sleep-write acceptance remains unconfirmed.

The entries below describe historical local iterations, not separate published
GitHub releases. Their original testing limitations are superseded where the
0.3.1 evidence matrix records a later successful test.

## 0.3.0 — Geofencing mode switch, popup flows and sleep settings

- Replace the Geofencing Press button with a genuine left/right switch.
- On opens Home/Away setup; Off opens timed-week setup, over the current HA page.
- Both flows have a separate review/confirmation step and Save. Cancel leaves
  the observed cloud mode unchanged; no optimistic mode is published.
- Add create/edit/remove sleep settings to the popup and existing editor, with
  overnight start/end times, temperature validation and native app request shape.
- Read mode at startup, once per minute and after schedule action readback.
- Remove only the obsolete Geofencing button registry entries during upgrade.
- Local archive only; no live deployment or GitHub publication.

## 0.2.9 — Geofencing Press opens the Home/Away form

- Route the native device-page Geofencing Press control to the selected
  thermostat's profile form, using the existing reviewed editor flow.
- Opening setup sends no command and does not invent missing temperatures.
- Direct service calls with no profile create an actionable setup notification
  and expose setup_required instead of raising the old missing-profile error.
- Leave unrelated/disabled button rows unchanged and avoid patching HA services.
- Verify Press → setup → reviewed Save in the local browser harness.
- Local archive only; no live deployment or GitHub publication.

## 0.2.8 — Sidebar and Geofencing controls on thermostat devices

- Add a visible Add scheduler to sidebar switch beside Heating schedule.
  Persist the same account option and synchronize all its thermostat switches.
- Add a native Switch to Geofencing button. Press reuses a returned native
  Home/Away profile with fresh revision checking and bounded readback.
- Do not write when profile values are missing. Clicking the button entity's
  name opens its scoped Geofence draft for owner-entered values and review.
- Handle climate registration/renaming when building the button's editor link.
- Add English/Romanian names, device/service/navigation regression coverage.
- Local archive only; no live deployment or GitHub publication.

## 0.2.7 — Add scheduler to sidebar

- Add a visible **Add scheduler to sidebar** toggle at the top of the editor,
  Off by default, with persisted account state and removal through the same toggle.
- Use fresh HA options to preserve the account's polling/default-hold settings.
- Apply sidebar-only changes without reloading thermostat controls.
- Preserve the shared sidebar lifecycle across accounts and protect unsaved drafts.
- Local archive only; no live deployment or GitHub publication.

## 0.2.6 — Resume inactive routines and expose Geofencing buttons

- Remove timed-period coverage validation from native On/Off; accept recognized
  inactive None responses without creating/replacing a routine.
- Refresh the routine after native status readback, retaining confirmed status
  success if routine refresh fails and requiring reload before editing.
- Add explicit Switch to Geofencing / Switch to timed schedule buttons opening
  the existing reviewed mode-change draft.
- Include bounded server validation details for the native status endpoint.
- Record the live 0.2.5 inspection without claiming an Off → On reproduction.
- Local archive only; full live retest of the correction remains pending.


## 0.2.5 — Visible editor entities, native schedule On/Off and delayed readback

- Add a Schedule editor entity opening the selected thermostat/account.
- Add Heating schedule switches using the app's dedicated Schedule/Status API;
  remove the hold-command substitute. Keep native HA Configure options.
- Derive enabled state from native scheduleStatus; missing status is unknown.
- Retry GET verification after accepted writes; never retry the write.
- Return persistent discrepancies as readback_unconfirmed with observed/requested
  values; retain the draft and require reload before another save.
- Match the app's 10-minute DHW time grid and update the invalid 07:05 test to 07:10.
- Record the requester's 0.2.3 deletion/restoration evidence without claiming
  visual-editor or DHW time-edit success.
- Local-only archive; no GitHub publication. New flows need live acceptance.


## 0.2.4 — Integration access and heating schedule controls

- Open the editor from the integration Configure gear or device configuration
  link, scoped to its account. Hide the sidebar by default; make it optional.
- Keep polling/default-hold settings accessible through HA's native options flow.
- Require a populated weekday and weekend day for heating saves/resume, following
  the maintainer's native-app observation; allow other days to be empty.
- Add reviewed pause/resume using PermanentHold/NoHold without deleting periods
  or changing HVAC mode.
- Add explicit Timed/Geofence selection with user Home/Away temperatures, unit
  conversion, returned sleep preservation, revision checks and readback.
- Require a backup or owner-entered routine when the cloud omits inactive timed
  data; leave phone geofence setup and sleep editing in the official app.
- Add protocol, HA HTTP/options, logic and browser coverage plus device-specific
  Markdown test guides. New controls still require live acceptance.
- Local test build only; no GitHub push or release publication.


## 0.2.3 — Keep empty Timed routines editable and identify the loaded editor

- Treat an existing heating `Timed` routine as editable even when its entire
  week is empty; permit restoring one day without requiring seven filled days.
- Keep explicit no-schedule creation and geofence conversion validation.
- Serve the sidebar module through a versioned filename and use a versioned
  custom-element name so an already-imported older class cannot own the sidebar.
- Show the actual frontend build as **Editor 0.2.3** in the heading.
- Add protocol/UI regressions for the empty-week cycle and an older registered
  editor, and keep local/remote evidence distinct.

## 0.2.2 — Delete the last period of an existing schedule day

- Allow explicit empty day lists when editing an existing heating or DHW routine.
- Preserve all other days, including existing empty days, without adding defaults.
- Show cleared days explicitly in review; sending still requires Save and readback.
- Permit empty days in copied drafts and imported backups of existing routines.
- Retain creation/conversion validation and revision checks; these are deferred
  from current live testing.
- Add protocol and browser regressions for deleting one of several periods,
  deleting the last period, conflicts and failed readback.

## 0.2.1 — Preserve EMEA periods and untouched empty days

- Remove cancellation filtering and whole-week empty-day rejection from EMEA
  serialization; preserve native period data and unchanged empty cloud days.
- Keep edited-day and full-week creation/conversion validation.
- Distinguish pre-write validation errors in the editor from uncertain delivery.
- Add regressions for cancellation metadata, empty days and frontend saves.


## 0.2.0 — Visual editor and explicit schedule creation/conversion

- Add an admin sidebar editor and optional HA dashboard card for heating/DHW.
- Support blank-week creation and explicit, revision-checked geofence conversion.
- Add daily editing, copying, review, backups, local drafts and conflict handling.
- Preserve the live-verified EMEA write-schema correction from 0.1.14.
- Add frontend lifecycle, browser and conversion regression coverage.
- Heating schedule HA/app synchronization was confirmed by the maintainer on
  0.1.14; new DHW schedule/creation/conversion hardware checks remain pending.


## 0.1.9 — Cloud schedule actions (local test build)

- Add heating and DHW schedule GET/SET actions, per-device targeting, partial
  week updates, revision conflict checks and post-write readback.
- Support full-week creation when the cloud reports no timed schedule.
- Validate ordered times, displayed-unit temperatures and limited Jasper scope.
- No automatic schedule writes, default routines or GitHub publication.
- Live schedule import, editing and app synchronization await tester confirmation.


## 0.1.8 — Jasper/T6R domestic hot water

- Discover nested `dhwZone` data and add a hot-water entity plus an on/off state sensor to the parent thermostat device.
- Add follow schedule, permanent on/off and 30/60/90-minute boost/cancel commands traced in Resideo Android 6.21.1.
- Use the parent thermostat ID for the mobile API DHW routes; keep all thermostat climate behavior and shared polling.
- Expose the reported hold, boost, vacation, geo-boost and schedule fields without inventing water temperatures or optimistic command results.
- Disable DHW writes for untraced models; reject missing or offline zones and unsupported durations before sending.
- Restore the earlier protocol/HA regression tests and add DHW protocol, service, discovery and lifecycle tests.
- Align the diagnostic version constant with the manifest.
- User confirms DHW readings and on/off/auto against the app and physical
  Jasper/T6R on HA 2026.10.4; boost and cancellation await hardware testing.

## 0.1.7 — HACS physical-write verification documentation

- Document maintainer-confirmed real-device command acceptance on a physical
  Lyric T6 Pro thermostat (internal model Jasper, owner-reported firmware 6.0.1.50) for HVAC mode, target setpoint and hold/preset controls.
- Explicitly distinguish **Jasper** hardware evidence from unverified other
  devices and firmware builds; firmware 6.0.1.50 is owner-reported and not surfaced by HA.
- Remove obsolete claims that **no** real thermostat command testing exists.
- Preserve existing climate/protocol code; no changes to motor, heating,
  login, setpoint, schedule or other runtime behavior.
- Refresh documentation and version metadata for HACS PR #12444.

## 0.1.6 — HACS publication readiness

- Add HACS and Home Assistant Hassfest validation workflows.
- Add static repository checks and Python packaging tests.
- Add a guarded GitHub release workflow that runs only after the main branch
  has passed validation.
- Correct the HACS display name and link the integration documentation and
  issue tracker to its repository.
- Canonicalize the MIT license file name and clarify README testing scope.
- Keep integration version metadata consistent with the release number.

**Thermostat control, authentication and Resideo network protocol behavior are unchanged.**

## 0.1.5

Previous published release. See the repository's GitHub Releases for its history.
