# Hot-water schedule identity diagnostics (v0.5.2)

A successful HTTP 200 response does not establish that the schedule belongs to the requested thermostat or hot-water zone. The legacy Jasper DHW schedule endpoint continues to use the parent thermostat's device ID. The existing identity validator checks recognized explicit identity fields in the response root, `timedSchedule` and `geoFenceSchedule`.

Ryan reported consistent HTTP 200 schedule reads rejected by identity validation (three attempts at 07:53 UTC on December 9, 2026; 19 occurrences since December 6). Beta 3 restores acceptance of recognized legacy empty/default DHW assignment metadata and known parent/zone internal-ID aliases. Beta 4 preserves that functional correction exactly and makes the additional sanitized diagnostics optional. No route or write payload changes are introduced by the diagnostic option.

On December 9 at 09:02 UTC Ryan reported two rejections of root `deviceID`: nonempty string, no known match, known public DHW zone and parent internal IDs, but missing DHW internal ID. Beta 6 permits this narrow legacy device-scoped response shape when the parent/zone is live and validated, the returned ID cannot be associated with other current or retained discovery identities, and the remaining schedule metadata and DHW rows are compatible. The identifier is opaque schedule metadata, not an authenticated or discovered hardware ID. It is never used in a request address, added to the hardware capability cache, or exposed in diagnostics. It must remain consistent through readback; a saved profile includes a digest binding it to that observation. The entire returned response remains covered by the existing target-bound revision. If the identifier changes, reload before editing; a saved profile from a different identity observation must be recreated from a fresh read. Heating identity checks are unchanged. On b7 the reporter verified two successful reads, changed Sunday’s morning Off time from 08:00 to 08:10 and restored it. The official app reflected both edits. Other days were unchanged. Leave diagnostics disabled unless investigating a new rejection.

## Collect the evidence without changing the schedule

1. Install v0.5.2, restart Home Assistant, and confirm the integration diagnostics show `integration_version: 0.5.2`. Keep the account, saved profiles, poll interval and offline grace setting.
2. In **Settings → Devices & services → Resideo Native → Configure**, enable **Enable hot-water schedule identity diagnostics (optional)** and save. The same option is available in Resideo schedules → Integration settings. It is disabled by default and enabling/disabling it reloads the account. Once enabled, the rejection history is collected without requiring debug logging. Debug logging is optional.
3. Open the **hot-water** schedule card in Resideo schedules. Alternatively, use **Developer Tools → Actions** and run the read-only action below with your actual water heater entity. Do not send a write or change the schedule to reproduce the error.

```yaml
action: resideo_native.get_hot_water_schedule
target:
  entity_id: water_heater.downstairs_hot_water
```

4. If the same error appears, download the integration diagnostics before restarting or reloading. Share the `dhw_schedule_identity` section, the time/time zone and whether the error still occurs after beta 6’s compatibility correction. If debug logging was enabled, disable it and share only relevant sanitized lines containing `Resideo DHW schedule identity rejected`. Do not share raw API responses, tokens, account information or full network captures.

## Interpret the diagnostics

The new section contains counts of accepted and rejected **response identity checks**, and the latest 32 rejections in chronological order. The section includes `enabled: true` or `enabled: false`. When disabled, no DHW identity evidence is computed, counted or logged. These counters and history are in memory for the current client session; disabling, reload or restart clears them. Export before disabling. Existing cloud request counters and availability diagnostics remain unchanged. Successful checks do not clear rejected entries. A successful identity check alone does not mean the complete schedule is valid or writable. Transport failures, malformed schedule structures and failures in separate live-device or write checks are not counted as response-identity rejections.

Illustrative evidence for a non-default unknown device identifier (not captured from the reporter's account). Empty assignment lists on recognized timed DHW schedules are now accepted by beta 3’s fix:

```yaml
dhw_schedule_identity:
  enabled: true
  counts:
    accepted: 4
    rejected: 1
  recent_rejections:
    - at: "2026-12-09T08:30:00+00:00"
      response_container: root
      rejected_field: deviceID
      value_type: string
      value_count: 1
      invalid_identifier_count: 0
      blank_string_count: 0
      zero_identifier_count: 0
      matches_parent: false
      matches_dhw_zone: false
      matches_location: false
      matches_parent_internal_id: false
      matches_dhw_internal_id: false
      matches_known_internal_id: false
      known_dhw_zone_id: true
      known_parent_internal_id: true
      known_dhw_internal_id: true
      schedule_absent: false
      reason: field_mismatch
```

| Field | Meaning |
| --- | --- |
| `at` | UTC time of the rejected response identity check. |
| `response_container` | Fixed label: `root`, `timedSchedule`, `geoFenceSchedule` or `prior_response` for a conflict involving retained identity evidence. |
| `rejected_field` | Canonical recognized field (`deviceID`, `deviceIDs`, `locationID`, `deviceInternalID`), not an arbitrary returned key. |
| `value_type`, `value_count` | JSON value type and number of elements for a list (one for a scalar/object). |
| `invalid_identifier_count`, `blank_string_count`, `zero_identifier_count` | Structural evidence that distinguishes malformed identifiers, empty strings, and numeric/string zero. |
| `matches_*`, `known_*` | Boolean comparisons with known identities; for lists, a match means at least one element matches. Internal comparisons use the existing case-folded identity normalization. They are diagnostic hints, not new authorization rules. |
| `schedule_absent` | Whether the response meets the existing absent-schedule condition. |
| `reason` | `field_mismatch`, `internal_id_mismatch`, `conflicting_internal_ids`, or `dhw_response_id_changed` (the previously accepted opaque root identifier changed or disappeared during verification). |
| `distinct_internal_id_count` | Number of distinct reported internal identifiers in an internal conflict, without including their values. |

An aggregate internal-identity conflict can identify a representative explicit field rather than one independently invalid field. A `prior_response` event only supplies the available retained-evidence summary; unavailable raw-value metadata is omitted. No raw identifiers, hashes, arbitrary field names, response bodies, URLs, credentials or profile names are stored in this new section. The debug entry uses the same sanitized evidence. The observations are intended for diagnosis only and must not be used to circumvent the existing validation.

If the section shows `enabled: false`, enable the option and reproduce the read. If enabled but the rejection history is empty, the relevant response check did not reject in this client session. If the read now succeeds, no further diagnostic evidence is required. Include the exact error text (after checking it contains no private information) and the existing `cloud_api_observations` section when reporting a different failure.
