# Resideo Native v0.5.2b7 — APK-backed corrections (manual beta)

Based on v0.5.2b6. Issues #19 and #20, using the supplied Android 6.21.2 APK. No new settings, no new polling loop, no automatic repeat writes. Keep the existing account, profiles, runtime history and poll/grace/diagnostic preferences.

## FlyCatcher (T9/T10)

- Standalone preset changes use the native hold-only PUT `/hold`, superseding beta 5's combined temperature workaround. `Status` and `HoldUntil` are case-sensitive. PermanentHold and NoHold are explicit choices. Timed temporary overrides use HoldUntil and a known local HH:mm expiry. Geofencing uses TemporaryHold without expiry. Temporary preset with no active schedule is rejected instead of forcing permanence. Unknown required metadata and active or unknown vacation state are rejected.
- Temperature changes use native schedule-aware hold selection: timed holds preserve expiry and timed PermanentHold, geofencing requests TemporaryHold, disabled/absent schedule requests PermanentHold. The existing explicit HA permanent temperature preference remains supported. Native temperature fields are `thermostatSetpointStatus` and `holdUntil`. Auto range commands preserve both targets and use the native heating/cooling direction while keeping auto-changeover enabled.
- Retain bounded per-device sequencing and confirmation. A permanent request observed as temporary, or a timed request with the wrong expiry, fails without replay. Do not silently pause or convert schedules to force a hold. The original reporter's cloud still needs testing: returning to the native endpoint alone cannot guarantee successful permanence.
- Normal Jasper payloads and refresh behavior are retained. The stricter connectivity/freshness checks apply to all models.

## Offline grace (issue #19)

Only literal `isAlive: true` is fresh connectivity. Missing/null/malformed connectivity and incomplete essential heating observations (including missing mode or active setpoints) can activate the existing bounded display grace. A prior snapshot is required; repeated failures do not extend the deadline. The raw discovery data remain separate. A valid independently reported DHW zone is not invalidated by missing heating values alone. Optional telemetry is not a required field. When grace is disabled, incomplete targets are unavailable and commands require fresh confirmed data. Explicit conflicts, terminal auth failures and existing expiry/ownership checks remain protected.

## Hot water

Beta 6's legacy Jasper DHW root metadata compatibility and optional sanitized diagnostics are unchanged. The APK's dedicated parent-scoped DHW endpoint and response consumer support this approach. Actual Ryan account read/modify verification remains outstanding. Compare all seven days against the app before a small reversible edit.

## Install and test

Back up Home Assistant, replace the entire custom component folder with the manual ZIP contents, restart and hard-refresh the browser. Confirm version in diagnostics. Do not remove the integration or historical statistics. Retain the existing options. See [hold retest](docs/FLYCATCHER_HOLD.md), [grace guide](docs/OFFLINE_GRACE.md), [DHW guide](docs/DHW_IDENTITY_DIAGNOSTICS.md) and [validation](VALIDATION.md). This is a manual beta, not a stable release. Actual hardware, hosted checks and full HA/browser harness remain required before production promotion.
