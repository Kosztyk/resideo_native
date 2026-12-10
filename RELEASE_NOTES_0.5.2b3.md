# Resideo Native v0.5.2b3 — functional DHW compatibility fix

Manual beta based on the verified v0.5.2b1 source. This supersedes the diagnostic-only v0.5.2b2; its DHW diagnostic instrumentation is not included.

## Correction

The reporter confirmed working DHW reads and Sunday-only edits with v0.3.1 (issue #4). The v0.3.1 and v0.4.1 implementations used the parent-scoped `api/v3/locations/{location}/devices/{parent}/dhw/schedule` endpoint and required a recognized schedule, not populated assignment metadata. v0.5.0 added stricter response-identity validation. A valid legacy timed DHW response can be rejected when optional assignment fields are empty/default or contain a known internal-ID alias.

For recognized device-scoped timed DHW responses, accept empty assignment lists and blank/zero optional identifier defaults, and recognize aliases matching independently known parent or DHW internal identities. The compatibility fallback does not authorize unknown populated identifiers or malformed metadata. Existing accepted assignment-list behavior is retained. The heating validator is unchanged. No new diagnostics, extra polling, command routes or payloads. Live device/zone checks, hardware replacement and ownership protection, revision checks, profile isolation, and write/readback verification remain in place.

The reporter's precise rejected response is not available; the legacy variants are synthetic reproductions. Physical T6R verification of this beta remains necessary.

## Installation and retest

Replace the full integration directory, restart Home Assistant and hard-refresh the frontend. Keep the existing config entry, profiles and Recorder history. First open the hot-water schedule editor (read only). Confirm the routine matches the official app; only then test a reversible ten-minute edit and restore, checking the entire week and the other heating zones. No changes to availability settings are required. See VALIDATION.md for local test evidence and remaining limits.
