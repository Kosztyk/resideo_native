# Resideo Native v0.5.0b7 — Recorder recovery corrective beta

Based on v0.5.0b6. The observed beta 6 weekly/monthly sensors recovered 190 seconds after cloud reports arrived. The former independent three-second Recorder barriers and 60/120/240-second retries are consistent with that delay; the exact timeout events were not logged.

- Share one local Recorder queue barrier and deduplicated database read wave per account. Requests arriving after a wave starts use a fresh barrier. No stale reset cache across reloads.
- Allow up to 15 seconds for the shared queue barrier; keep only one batch SQL read in flight per active worker. A stalled database can still delay availability. Retry failed weekly/monthly recovery locally after 2, 5, 10, 15, then at most 30 seconds; no extra cloud polls.
- Keep existing coverage, physical meter identity, calendar reset and signed-correction rules. Do not invent missing observations, alter statistics, or skip ownership checks.
- Add pending recovery diagnostics (phase, attempts, start time, retry delay when applicable) and one sanitized warning per prolonged lookup after 30 seconds. Cancel warning timers and pending consumers on removal.
- Preserve schedule profiles, cloud requests, heating/cooling controls, fan, room priority, DHW and scheduler functionality. Frontend edits are version strings only.

## Install and verify

Back up Home Assistant and the existing component directory. Replace the complete `custom_components/resideo_native` directory with the beta 7 archive contents, preserving the config entry, `.storage`, and Recorder database. Restart Core once. Refresh the browser. Confirm version 0.5.0b7 in integration diagnostics.

Check weekly/monthly states immediately after the first cloud report, then at 10, 30 and 60 seconds. Compare all seven runtime sensors, calendar reset timestamps, `covered_dates`, profile selection, and thermostat state against pre-restart values. Runtime may legitimately increase with new heating. Confirm `pending_recorder_recovery` and `withheld_details` empty after successful recovery. Never delete or reset statistics to force availability. If Recorder remains stalled, inspect the pending phase and Recorder logs. Roll back to beta 6 if necessary, preserving storage.

The full Home Assistant suite, actual beta 7 server restart, hosted HACS/Hassfest and browser validation remain release gates. This is a manual test candidate, not a production-certified release.
