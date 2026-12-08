# Resideo Native v0.5.1b2 — Startup and Recorder recovery (manual beta)

Based on v0.5.1b1; issue #19 grace settings and all native protocol payloads are unchanged.

- The first Geofencing switch schedule observation now runs in an entry-owned background task after entity attachment instead of using `update_before_add=True`. The switch remains unavailable until its first observation. Normal polling, per-target locks and profile observation continue. Unload/removal cancels the startup task; overlapping profile polling skips this pending read.
- Restored cumulative runtime sensors wait for Home Assistant's fully-started event before submitting their Recorder commit barrier. HA Recorder deliberately waits for this event before draining its queue. The 30-second genuine-recovery warning starts only when eligible recovery begins, not during unrelated Core startup. An unresolved cycle remains withheld and stored as pending; reset timestamps, coverage, shared commit barriers and reload-safe bounded SQL ownership are unchanged.
- Diagnostics report `waiting_for_home_assistant_start` separately from active recovery, with account-level `recorder_recovery_timing` for completed and pending barriers and reads. Genuine database delay/failure remains visible. Cold-start recovery can still take time until Core starts and Recorder commits prior observations; no stale or guessed totals are published.

The observed beta 1 startup was 27.82 s, with 26.906 s in entity platform initialization and a switch-platform warning. The blocking schedule read is a concrete avoidable path, but the timing alone does not establish how much was due to that path versus concurrent HA startup. Actual beta 2 performance must be measured on the server.

## Upgrade

Replace the complete integration folder with the manual installation archive and restart HA. Keep the existing account, profiles, offline grace configuration and Recorder database. Hard-refresh the scheduler. No new setting or entity is required. See `VALIDATION.md` for test scope and limitations.
