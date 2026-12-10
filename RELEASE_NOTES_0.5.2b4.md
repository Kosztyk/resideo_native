# Resideo Native v0.5.2b4 (manual beta)

Based on v0.5.2b3, retaining the functional hot-water schedule compatibility fix and all earlier availability improvements. Reintroduces the sanitized response-identity diagnostics from beta 2, now opt-in and disabled by default.

- **Enable hot-water schedule identity diagnostics (optional)** is a per-account boolean option in Home Assistant and the scheduler settings. Changing it uses the usual integration reload. The disabled setting does not gather DHW identity evidence, increment its counters or emit its debug message. Existing request and grace observations continue as before.
- When enabled, count accepted/rejected response identity checks and retain the latest 32 sanitized rejections in memory. Report field/container labels, types, counts and comparisons with known identities, never raw IDs, hashes, tokens or response bodies. Export before reload, restart or disabling.
- No change to beta 3 legacy metadata acceptance, target and revision checks, native write payloads, verification, grace-period behavior, runtime recovery or startup. No additional polling. Previous beta frontend URLs remain available.

## Retest

Install manually over the current component, restart, and keep the existing entry, profiles and Recorder history. Keep Ryan’s 30-second poll and 120-second offline grace period. Enable the optional diagnostics, then execute the read-only `resideo_native.get_hot_water_schedule` action on `water_heater.downstaires_hot_water` (replace the entity ID if needed). If the routine loads, report success; if the same error remains, download the `dhw_schedule_identity` section before disabling or reloading. See [DHW diagnostics](docs/DHW_IDENTITY_DIAGNOSTICS.md).

The precise rejected response on Ryan’s account remains unknown. The beta is for manual testing, not automatic stable publication. Full hosted validation and hardware confirmation are still required.
