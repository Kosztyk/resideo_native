# Resideo Native v0.5.0b8 — Recorder recovery candidate

The installed v0.5.0b7 recovered all runtime totals and preserved the profile and reset metadata across restart, but weekly/monthly totals took approximately 60 seconds after receiving cloud reports. This candidate replaces artificial barrier deadlines with a single in-flight commit operation, splits reset reads into independent jobs (maximum four across all accounts), retains ownership across reloads and uses the same fail-closed lookup policy for all cumulative totals. The local retry sequence is 1, 2, 5, 10, 15 and 30 seconds. A genuinely stalled Recorder can still prevent recovery. No cloud requests are added and no statistics are rewritten by the recovery worker.

## Installation and verification

Back up the complete existing component. Replace `/config/custom_components/resideo_native/` with the complete installation ZIP component and restart Home Assistant. Preserve the config entry, saved profiles, entity registry and Recorder database. Do not remove the integration to update it.

Compare the six runtime duration values, report date, reset timestamps, coverage, diagnostics and profile match before and after the restart. Check `pending_recorder_recovery` and logs. A real Recorder outage can legitimately withhold a total; never delete statistics merely to force availability.

## Validation scope

This is a manual corrective beta, not production-certified. Full real Home Assistant tests, hosted HACS/Hassfest, real browser tests and the physical beta 8 restart remain release gates. See VALIDATION.md for the actual executed results. Earlier beta results are historical, not proof of this build.
