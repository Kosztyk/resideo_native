# Resideo Native v0.5.0b6 — hardening candidate

This manual beta is based on the exact v0.5.0b5 archive. It retains all previous controls, profiles, schedule types, and stored data. It has not been published or installed by this audit.

## Changes

- Restore Recorder resets in a cancellable background task instead of delaying sensor attachment. A total remains unavailable until its initial lookup completes; existing reset and coverage logic remains in place. Startup phase durations are included in diagnostics.
- Check saved profile matches every minute, reuse valid reads less than 90 seconds old, and expire matches after 180 seconds without confirmation. Missing fingerprints, failed reads, lost connectivity and changed targets do not report a match. Native heating schedule reads continue to supply observations. No additional profile polling is needed for targets without saved profiles.
- Keep same-target operations serialized across reloads, but allow independent local profile operations while another target is waiting for the cloud. Disk commits still serialize atomically. The native API command lock remains deliberately in place; this does not enable concurrent cloud writes. Permanent account removal waits for in-flight target operations and rejects new ones.
- Serialize native heating schedule switch writes with editor/profile operations. Preserve the existing revision, read-back and no-automatic-write-replay policy.
- Diagnostics report fixed-label HTTP status counts, response-header latency, authorization renewal, cooldown and timeout events. DEBUG logs add those sanitized events without URLs, bodies or tokens. The existing per-entry logging level is not changed. Runtime-report transport has its own existing page diagnostics. Counts reset when the integration reloads.
- HACS is not changed by a manual ZIP installation. Home Assistant's manifest/diagnostics version is authoritative for the running component. Do not edit HACS storage to force its displayed version. HACS will synchronize when a release is published and installed through HACS.

## Installation and safety

Keep the original beta 5 archive and a Home Assistant backup, including `.storage`. Finish schedule edits, replace the entire component folder, restart Home Assistant and hard-refresh the browser. Do not remove the integration entry; that would remove its saved profiles. Treat beta 6 as a test candidate until the full HA and browser validation gate passes. No changes to the cloud schedule are intended on installation.

See [profile guide](docs/PROFILES.md), [beta 5 notes](RELEASE_NOTES_0.5.0b5.md) and [validation](VALIDATION.md) for previous behavior and remaining checks. Hardware results must be confirmed separately.
