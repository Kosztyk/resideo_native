# Optional offline grace period (v0.5.1)

[Issue #19](https://github.com/Kosztyk/resideo_native/issues/19) describes brief Wi-Fi reconnects that can cause a thermostat to become unavailable even when the account poll succeeds. The related [issue #5](https://github.com/Kosztyk/resideo_native/issues/5) describes failed account polls affecting several entities. The feature is opt-in; it does not repair Wi-Fi or change the cloud polling interval.

## Configuration

Open **Settings → Devices & services → Resideo Native → Configure**, or **Resideo schedules → Integration settings**. Set **Offline grace period (seconds; 0 = disabled)** to an integer from 0 through 300. Changes to this option reload the account. Start with 90 seconds for a 30-second polling interval, or 120 seconds for a 60-second polling interval. The deadline is measured from the first observed transient failure, not from the unobservable physical Wi-Fi disconnection. Existing entries have a default of 0; they need no migration.

| Observation | Result when grace is enabled |
| --- | --- |
| Previously online target reports offline | Retain its last valid display snapshot for the configured window |
| Transient account connection failure/timeout or rate limit | Independently retain eligible last-known states, respecting existing cooldown |
| More offline observations | No deadline extension |
| Confirmed online account observation | Immediately use fresh values and end the grace period |
| Deadline reached even without another poll | Mark the target unavailable |
| Authentication rejected, malformed/terminal response, device or zone removed, conflicting identity | Immediately invalidate the relevant snapshot |
| Restart or integration reload | No persisted grace snapshot; wait for fresh data |

Grace applies to climate and water-heater entities and their DHW state sensors. Each target has its own deadline. Independent devices remain live when only one target is offline. An absent target in a successful response (including a response that omits its required device or zone structure) is treated as removed/unknown, not as evidence it is still the same device. Room sensors, fan-running binary sensors, schedule switch/selector availability and runtime reporting continue to reflect actual raw observations. The scheduler blocks editing stale targets; a successful retained UI display does not grant cloud writes. There is no automatic command queue. Existing polling and cloud cooldown handling are retained, and this feature adds no cloud requests.

## Distinguishing fresh from retained data

When enabled, climate and DHW entities expose `cloud_connected` (confirmed by the latest account observation, not a real-time ping), `data_stale`, `offline_grace_active`, `offline_grace_seconds`, `offline_duration_seconds`, `last_successful_update` (UTC ISO timestamp) and `offline_reason`. The duration is calculated at state/diagnostic publication, not updated every second. If unavailable, HA may omit state attributes. The raw integration diagnostics still report actual device online status and account poll success separately.

During grace, a Heating or Idle reading is the last report, not a guarantee of current equipment activity. A target temperature may also be stale. Use explicit `from`/`to` state triggers or check the freshness attribute in automations. Attributes (including the timestamp) can change even when the climate state string stays the same. Never use retained readings for safety-critical control.

Example guard for automations that require confirmed current data (replace the entity ID):

```yaml
conditions:
  - condition: template
    value_template: >-
      {{ states('climate.hall_thermostat') not in ['unknown', 'unavailable']
         and state_attr('climate.hall_thermostat', 'cloud_connected') == true
         and state_attr('climate.hall_thermostat', 'data_stale') == false }}
```

This guard intentionally requires the option to be enabled, because disabled entries do not publish those new attributes. A write during grace is rejected by the integration even if the caller omits this guard. Wait for a fresh online account update; verify the thermostat's current state before retrying. Do not automatically replay uncertain writes. A cloud response from an earlier command must never be treated as confirmation from a retained snapshot.

## Physical test plan (issue #19)

1. Install v0.5.1 over v0.5.0 or an earlier beta, retaining the account, profiles and Recorder history. Restart HA and confirm the integration version, all existing entities and controls, and the saved grace setting (0 for entries that have never enabled it).
2. Set 90 seconds with the existing 30-second poll interval. Confirm the thermostat reports `data_stale: false` and `cloud_connected: true` when online. Capture sanitized diagnostics and relevant timestamps; do not share raw tokens or device/account IDs.
3. Observe one natural brief reconnect. Verify the last target, current temperature, mode and action remain displayed with stale metadata. If the device recovers within 90 seconds of the first observation, verify it never transitions to unavailable. A second thermostat should remain fresh. If applicable, check DHW separately.
4. Observe a prolonged outage only if safe to do so. Verify unavailability after the configured deadline even without another successful poll, and no new deadline from repeated offline responses. Test an action in a controlled environment and verify it rejects while stale rather than queueing a command. Do not intentionally interrupt heating or safety equipment.
5. After reconnection, verify actual states and commands in the official app. Check fan, room priority, profiles, schedule editor, hot water and runtime statistics as applicable. A restart while a device is offline must not restore a stale cache.
6. Set 0 and confirm that the original availability policy returns. Report the model, HA version, configured grace/poll intervals, expected and actual transitions and sanitized logs.

## Known limitations

This feature cannot determine the physical equipment state during cloud or Wi-Fi loss. It does not conceal authentication errors, fabricate sensor measurements, bypass rate limits or replace Recorder recovery safeguards. Version 0.5.1 also addresses premature Recorder startup warnings; a slow Recorder can still delay verified totals. The maintainer verified normal online operation and the 30-second configured option on beta 2. A real offline/recovery event on the reporter’s hardware has not yet been confirmed. See [validation scope](../VALIDATION.md).
