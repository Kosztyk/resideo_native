# Resideo Native v0.5.0

Promotes the exact v0.5.0b8 implementation with version metadata, documentation and release-workflow updates. No functional integration code changes are introduced in this promotion. The release workflow publishes only after all five checks pass on the current main commit.

## New since v0.4.1

- Capability-gated T9 / compatible FlyCatcher fan modes (`auto`, `on`, `diffuse`), fresh target validation and duplicate-write avoidance. A different mode can change the hold, unlike the Jasper mode-only request. The T9 reporter confirmed synchronization on v0.4.2b1 ([#16](https://github.com/Kosztyk/resideo_native/issues/16)); no independent physical T10 confirmation. [Fan guide](docs/FAN_CONTROL.md).
- Grouped weekly heating and domestic-hot-water schedule days, individual exceptions, midnight/overnight review, native precision and preservation of known period settings ([#17](https://github.com/Kosztyk/resideo_native/issues/17)). [Scheduler guide](docs/SCHEDULES.md).
- Named profiles per thermostat or hot-water zone: save, edit, duplicate, rename, delete, review and apply. Profile selection and `resideo_native.apply_schedule_profile` support native Home Assistant automations. Matching writes are skipped; incompatible schedule types are refused; write read-back is verified. [Profiles and weather automation](docs/PROFILES.md).
- Target-bound schedule revisions, current device and capability checks, room attribution and unit safeguards, account rate-limit persistence and safer renewal/reload behavior. Per-target locks serialize competing profile/schedule operations without changing the existing cloud-write serialization.
- Runtime statistics continuity: shared Recorder commit synchronization, bounded independent reads, cross-reload job ownership, consistent reset and coverage validation, short local retries for failed reads and sanitized diagnostics. Existing entity IDs and stored profiles are retained.

## Upgrade

Back up Home Assistant including configuration storage and Recorder. Finish pending schedule edits and disable any profile automations during upgrade. Install through HACS, or replace the entire `/config/custom_components/resideo_native/` folder with the installation ZIP's component and restart. Hard-refresh the browser or reopen the companion app. Do not remove the integration entry: doing so deletes its local profiles. Check the actual version in integration diagnostics; a manual installation does not update HACS's recorded version.

## Known limitations and validation scope

On the maintainer's Jasper system (Home Assistant 2026.12.0), beta 8 loaded in 9.17 seconds, all 13 entities were available after recovery, all ten integration actions were registered, the saved profile survived, and reset timestamps and coverage were preserved. All four cumulative runtime totals were temporarily withheld and recovered about 44 seconds after cloud reports arrived; four prolonged-recovery warnings were logged. Slow or unavailable Recorder data can legitimately delay cumulative totals. Do not delete statistics to force availability. This release does not claim that delay is eliminated.

Hardware write evidence is model- and version-specific. The complete CI suite uses simulated cloud responses and a real-browser synthetic HA interface; it is not a test of every thermostat, account, firmware or physical command. See [VALIDATION.md](VALIDATION.md) for historical results and limitations. Publication requires all five hosted checks to pass.
