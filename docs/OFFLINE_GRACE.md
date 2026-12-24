# Optional offline grace period and account poll recovery

[Issue #19](https://github.com/Kosztyk/resideo_native/issues/19) describes brief Wi-Fi reconnects that can cause a thermostat to become unavailable even when the account poll succeeds. [Issue #5](https://github.com/Kosztyk/resideo_native/issues/5) and [issue #22](https://github.com/Kosztyk/resideo_native/issues/22) describe failed account polls affecting several entities. The optional grace period retains the last display values. The [v0.5.4b1 beta](../RELEASE_NOTES_0.5.4b1.md) also tries to recover an interrupted account poll, even when grace is disabled.

## Testing v0.5.4b1

The integration waits two seconds and retries the account locations GET **once** for eligible transient failures before response headers arrive or while reading a 2xx response body. A successful retry can provide fresh data before grace starts. If the poll still fails, the existing availability and grace rules apply. Commands and schedule reads stay blocked while recovery is pending or data is stale. No command is queued for later.

This retry leaves the normal polling interval and cooldowns unchanged. It excludes writes, authorization, command verification, schedule requests, timeouts, HTTP errors and malformed data. A successful poll that reports an offline or missing thermostat also follows the existing rules without a retry.

### Install and compare

1. Save your current diagnostics and note the observation period. Back up Home Assistant including settings. Keep the existing integration entry and profiles.
2. Use your existing installation method. In **HACS**, open Resideo Native, choose **Redownload**, enable beta versions if needed and select **v0.5.4b1**. In **Marketplace**, enable **Pre-release** for Resideo Native and select **Install another version → v0.5.4b1**. For a manual installation, keep a copy of the old folder outside `custom_components`, extract [resideo_native-v0.5.4b1-install.zip](https://github.com/Kosztyk/resideo_native/releases/download/v0.5.4b1/resideo_native-v0.5.4b1-install.zip) and replace only `/config/custom_components/resideo_native/`.
3. Restart Home Assistant. Open **Settings → Devices & services → Resideo Native → ⋮ → Download diagnostics** and check that `integration_version` is `0.5.4b1`. Observe normal use for **48–72 hours** with the same poll and grace settings as before. No thermostat changes or deliberate outages are needed.
4. Download diagnostics again. Compare `availability_observations.counts.grace_started` per day and any refused actions with the earlier period. Note restarts or integration reloads because counters are held in memory. A single account failure can start grace on multiple targets. Look for `account_poll_failed` events around the same time in `availability_observations.recent_transitions`. Only the last 32 transitions are retained.

### Read the results

The top-level `transport_diagnostics` section records transport failures even when a retry succeeds. It counts integration requests. The underlying HTTP library may recover a connection internally before the integration sees a failure. The two-second delay begins when the first eligible request fails. An active grace deadline is never reset by another retry.

| Field | What to look for |
| --- | --- |
| `counts` | Failures grouped by request category, method and exception type, such as `locations:GET:ServerDisconnectedError`. The `sign_in` and `token_refresh` categories are separate. |
| `recent_failures` | Last 50 failures with UTC `at`, `category`, `method`, `exception`, `phase`, `status` and `elapsed_ms`. A `before_headers` entry has no HTTP status. A `response_body` failure can show 200 because the headers arrived before the connection dropped. |
| `poll_retries` | Counts of account poll retries `attempted`, `succeeded`, `failed` and `cancelled`. A successful retry can still report an individual device offline. |

For [issue #22](https://github.com/Kosztyk/resideo_native/issues/22), share only the sanitized `transport_diagnostics`, `availability_observations` and relevant `cloud_api_observations` sections, along with versions, settings, observation duration and UTC times of any refused actions. Keep full logs, identifiers, tokens and raw cloud responses private.

### Return to stable v0.5.3

- **HACS** — Redownload **v0.5.3** and restart Home Assistant.
- **Marketplace** — Turn off **Pre-release** to stop future beta offers. This leaves the installed version in place. To revert immediately, restore your pre-test backup, which also rolls back other selected settings.
- **Manual** — Restore the saved integration folder or use the [stable installation ZIP](../README.md#updating) and restart Home Assistant.

## Configuration

Open **Settings → Devices & services → Resideo Native → Configure**, or **Resideo schedules → Integration settings**. Set **Offline grace period (seconds; 0 = disabled)** to an integer from 0 through 300. Changes to this option reload the account. Start with 90 seconds for a 30-second polling interval, or 120 seconds for a 60-second polling interval. The deadline is measured from the first observed transient failure, not from the unobservable physical Wi-Fi disconnection. Existing entries have a default of 0; they need no migration. Disabling grace disables snapshot retention, not the new requirement for explicit online status and complete essential heating observations. Optional humidity, fan, room and demand telemetry are not required.

| Observation | Result when grace is enabled |
| --- | --- |
| Previously online target reports offline | Retain its last valid display snapshot for the configured window |
| Transient account connection failure/timeout (including GET HTTP 408) or rate limit | Independently retain eligible last-known states, respecting existing cooldown |
| Previously known parent omitted from a successful poll | Retain eligible previous heating/DHW display snapshots until the original deadline |
| Parent record filtered because its legacy thermostat/class information is absent | Retain only if explicit identity evidence is consistent |
| Connectivity missing, null or malformed | Retain eligible previous snapshots; do not treat as online |
| Heating changeableValues missing, malformed, missing recognized mode or active setpoint(s) | Retain eligible heating snapshot; a valid separate DHW zone remains fresh |
| Previously valid heating temperature units omitted | Retain the previous heating display snapshot; never guess units |
| More offline observations | No deadline extension |
| Confirmed online account observation | Immediately use fresh values and end the grace period |
| Deadline reached even without another poll | Mark the target unavailable |
| Authentication rejected, malformed/terminal response, explicit conflicting identity/ownership, or missing/invalid DHW zone on a published parent | Immediately invalidate the relevant snapshot |
| Restart or integration reload | No persisted grace snapshot; wait for fresh data |

Grace applies to climate and water-heater entities and their DHW state sensors. Each target has its own deadline. Independent devices remain live when only one target is offline. Starting with v0.5.2b1, an omitted parent in a successful poll is treated as unconfirmed rather than immediately removed: it may be a temporary omission or a real removal. A prior snapshot is retained only for the existing bounded grace window; a persistent omission expires without any additional poll. A record with contradictory location, identity, model or units is not eligible. Missing DHW zone data on a successfully published parent still invalidates that zone, and an account transfer or explicitly readdressed physical device cannot retain the old snapshot. Room sensors, fan-running binary sensors, schedule switch/selector availability and runtime reporting continue to reflect actual raw observations. The scheduler blocks editing stale targets; a successful retained UI display does not grant cloud writes. There is no automatic command queue. Retaining snapshots adds no cloud requests. The beta’s extra GET is independent of this setting.

## Distinguishing fresh from retained data

When enabled, climate and DHW entities expose `cloud_connected` (confirmed by the latest account observation, not a real-time ping), `data_stale`, `offline_grace_active`, `offline_grace_seconds`, `offline_duration_seconds`, `last_successful_update` (UTC ISO timestamp) and `offline_reason`. The duration is calculated at state/diagnostic publication, not updated every second. If unavailable, HA may omit state attributes. The raw integration diagnostics still report actual device online status and account poll success separately.

With grace enabled, `availability_target_slot` is an anonymous number for that observed heating or hot-water target, scoped to this integration instance. Slots are not persistent identifiers and can change after expiry, replacement or reload. The integration diagnostics section `availability_observations` lists current tracked targets (including temporarily absent devices), counts of transitions, and the most recent 32 transitions with UTC timestamps, anonymous slots, target kind, event and reason. Debug logging emits the same bounded transition details without names, IDs, response bodies or tokens. Reasons include `device_missing_from_poll`, `incomplete_device_data`, `temperature_units_missing`, `connectivity_unconfirmed`, `device_offline`, `account_poll_failed` and `rate_limited`. A separately reported schedule GET timeout is not a reason to mark an otherwise healthy climate target offline.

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

1. Install v0.5.3 over your current version, retaining the account, profiles and Recorder history. Restart HA and confirm the integration version, all existing entities and controls, and the saved grace setting (0 for entries that have never enabled it).
2. Set 90 seconds with the existing 30-second poll interval. Confirm the thermostat reports `data_stale: false` and `cloud_connected: true` when online. Capture sanitized diagnostics and relevant timestamps; do not share raw tokens or device/account IDs.
3. Observe one natural brief reconnect. Verify the last target, current temperature, mode and action remain displayed with stale metadata. If the device recovers within 90 seconds of the first observation, verify it never transitions to unavailable. A second thermostat should remain fresh. If applicable, check DHW separately.
4. Observe a prolonged outage only if safe to do so. Verify unavailability after the configured deadline even without another successful poll, and no new deadline from repeated offline responses. Test an action in a controlled environment and verify it rejects while stale rather than queueing a command. Do not intentionally interrupt heating or safety equipment.
5. After reconnection, verify actual states and commands in the official app. Check fan, room priority, profiles, schedule editor, hot water and runtime statistics as applicable. A restart while a device is offline must not restore a stale cache.
6. Set 0 and confirm that the original availability policy returns. Report the model, HA version, configured grace/poll intervals, expected and actual transitions and sanitized logs.

## Known limitations

During an outage, retained values show the last known state. The equipment can change while disconnected. Enter an explicit zero to disable grace. A blank field cannot be saved.

## Field verification

On December 9 the [issue #19 reporter](https://github.com/Kosztyk/resideo_native/issues/19) observed a successful cloud response that omitted Upstairs. With b7, polling every 30 seconds and 120 seconds of grace, Upstairs remained visible and recovered on the next poll. Downstairs and hot water stayed fresh. A deliberate disconnection also confirmed expiry.

If another interruption occurs, record its timestamp, the affected entity’s availability attributes and whether other zones stayed fresh. Avoid sharing raw cloud responses or credentials. See [validation](../VALIDATION.md).
