# Optional offline grace period and account poll recovery

If all thermostats briefly go offline together, check the [account connection](#connection-warnings). If one disappears after a successful HTTP response, check the [missing device retry](#account-poll-recovery). Resideo Native v0.5.4 can recover either case before the next regular poll. Recovery also works when the [optional grace period](#configuration) is disabled.

## Connection warnings

Search the Home Assistant Core log for `Resideo transport failure`. The following example indicates a failed DNS lookup before any HTTP response headers arrived.

```text
Resideo transport failure locations GET exception=ClientConnectorDNSError phase=before_headers status=None
```

- **Identify the affected request.** `locations` is the account poll. `sign_in` and `token_refresh` distinguish authorization requests. `runtime_report` identifies an independent runtime read and does not increase account transport counters. A failure during `response_body` can include HTTP 200.
- **Check the outcome.** A warning records one failed attempt. A retry may have succeeded. Check [retry results](#read-the-results) and availability transitions before concluding the thermostat went offline. The two recovery paths still share at most one extra account GET after two seconds. Writes receive no additional retries.
- **Allow for throttling.** Each account logs the first warning for a given request category, HTTP method, exception type and phase, then suppresses matching warnings for 15 minutes. A different failure type can appear immediately. Counters continue to record every tracked failure. Unrecognized exception classes use a generic label. Warnings exclude exception messages, URLs, credentials, device IDs and response bodies.
- **After restarting**, check the retained Core log or previous log file. The current session's log view may omit older entries. How far back you can look depends on the installation's log settings and rotation. Save diagnostics before restarting or reloading because the in-memory counters reset.

## Account poll recovery

An account poll can fail before the response headers arrive or while the integration reads a successful response body. For eligible connection failures, Resideo Native waits two seconds and retries the account locations GET once. See [DNS lookup failures](../README.md#dns-lookup-failures) for `ClientConnectorDNSError`.

An HTTP 200 response can still omit a thermostat. The first time an otherwise valid account poll leaves out a previously healthy online thermostat managed by this entry, Resideo Native waits two seconds and requests the account's locations again. This check also covers any domestic hot water (DHW) attached to the missing thermostat.

**At most one recovery GET per account poll.** A single request covers all eligible missing thermostats. If the poll has already retried a connection failure, it will not retry again for a missing device. If the missing-device check loses its connection, it will not trigger another attempt. The normal polling interval and rate-limit cooldowns stay the same.

| What the integration sees | What happens |
| --- | --- |
| First complete omission of an eligible thermostat | The integration checks the account once more. Until fresh online data returns, commands and schedule reads for the missing thermostat and its DHW are rejected. Other healthy thermostats remain usable. |
| The missing thermostat returns online with valid data | The integration uses the fresh observation. No new grace period is needed for that target. |
| The thermostat stays absent | With grace enabled, the original omission starts the clock. The retry never extends that deadline. With grace disabled, the missing target becomes unavailable. Later polls follow the usual schedule without repeatedly retrying the same absence. |
| A thermostat is explicitly offline, incomplete, filtered or has conflicting identity evidence | The normal availability and identity checks apply. The record does not trigger a missing-device retry. |
| The thermostat is present but its DHW zone is absent | The missing zone is invalidated. There is no missing-thermostat retry. |
| A command read overlaps a poll and the two observations disagree | Last-known values may remain visible. Commands, schedule reads and confirmation for this target wait for a consistent account update, even with grace disabled. Other healthy targets remain usable. |
| The first account request loses its connection | While account connectivity is unconfirmed, commands and schedule reads are blocked for the account. |

Neither recovery path adds retries to writes, sign-in or token refresh, command verification, schedule requests, timeouts, HTTP errors or malformed data. No command is queued for later.

### Install and compare

1. Download your current diagnostics and note the observation period. [Update to v0.5.4](../README.md#updating) and restart Home Assistant.
2. Open **Settings → Devices & services → Resideo Native → ⋮ → Download diagnostics** and check that `integration_version` is `0.5.4`. Observe normal use for **48–72 hours** with the same poll and grace settings as before. No thermostat changes or deliberate outages are needed.
3. Download diagnostics again. Compare `availability_observations.counts.grace_started` per day and any refused actions with the earlier period. Save diagnostics before each restart or reload because the counters reset.
4. With grace enabled, look for `device_missing_from_poll` and `account_poll_failed` in `availability_observations.recent_transitions`. This list keeps the last 32 transitions. A single account failure can start grace on multiple targets. A successful retry can prevent a new grace event, so check the retry counters too.

### Read the results

In `transport_diagnostics`, both retry counters show `attempted`, `succeeded`, `failed` and `cancelled`. They count recovery requests made by the integration. The underlying HTTP library may recover a connection internally. A complete response with a missing thermostat can increase `missing_device_retries` even if `counts` and `recent_failures` are empty.

| Field | What to look for |
| --- | --- |
| `counts` | Failures grouped by request category, method and exception type, such as `locations:GET:ServerDisconnectedError`. The `sign_in` and `token_refresh` categories are separate. |
| `recent_failures` | Last 50 failures with UTC `at`, `category`, `method`, `exception`, `phase`, `status` and `elapsed_ms`. A `before_headers` entry has no HTTP status. A `response_body` failure can show 200 because the headers arrived before the connection dropped. |
| `poll_retries` | Account GET retries caused by a transport failure. A successful response may still report a thermostat offline. |
| `missing_device_retries` | Account GET retries caused by a missing thermostat. A retry succeeds only when all eligible missing thermostats recover. One retry can cover multiple thermostats and their DHW. |

For example, if one thermostat and its hot water disappear together, then return on the extra read, expect one missing-device attempt and one success. A DNS failure on a separate heating schedule read can appear in `counts` without changing either retry counter. See [DNS troubleshooting](../README.md#dns-lookup-failures).

For [issue #22](https://github.com/Kosztyk/resideo_native/issues/22), share only the sanitized `transport_diagnostics`, `availability_observations` and relevant `cloud_api_observations` sections, along with versions, settings, observation duration and UTC times of any refused actions. Keep full logs, identifiers, tokens and raw cloud responses private.

## Configuration

Open **Settings → Devices & services → Resideo Native → Configure**, or **Resideo schedules → Integration settings**. Set **Offline grace period (seconds; 0 = disabled)** to an integer from 0 through 300. Changes to this option reload the account. Start with 90 seconds for a 30-second polling interval, or 120 seconds for a 60-second polling interval. The deadline is measured from the first observed transient failure, not from the unobservable physical Wi-Fi disconnection. Existing entries have a default of 0; they need no migration. Disabling grace disables snapshot retention, not the new requirement for explicit online status and complete essential heating observations. Optional humidity, fan, room and demand telemetry are not required.

| Observation | Result when grace is enabled |
| --- | --- |
| Previously online target reports offline | Retain its last valid display snapshot for the configured window |
| Transient account connection failure/timeout (including GET HTTP 408) or rate limit | Independently retain eligible last-known states, respecting existing cooldown |
| Previously known parent still absent after any eligible retry | Retain eligible previous heating/DHW display snapshots until the deadline measured from the first omission |
| Parent record filtered because its legacy thermostat/class information is absent | Retain only if explicit identity evidence is consistent |
| Connectivity missing, null or malformed | Retain eligible previous snapshots; do not treat as online |
| Heating changeableValues missing, malformed, missing recognized mode or active setpoint(s) | Retain eligible heating snapshot; a valid separate DHW zone remains fresh |
| Previously valid heating temperature units omitted | Retain the previous heating display snapshot; never guess units |
| More offline observations | No deadline extension |
| Confirmed online account observation | Immediately use fresh values and end the grace period |
| Deadline reached even without another poll | Mark the target unavailable |
| Authentication rejected, malformed/terminal response, explicit conflicting identity/ownership, or missing/invalid DHW zone on a published parent | Immediately invalidate the relevant snapshot |
| Restart or integration reload | No persisted grace snapshot; wait for fresh data |

Grace applies to climate and water-heater entities and their DHW state sensors. Each target has its own deadline. Independent devices remain live when only one target is offline. A missing parent can mean a temporary omission or a real removal. Since v0.5.2b1 the integration treats this as unconfirmed connectivity. A prior snapshot expires at the original deadline even if there is no further poll. A record with contradictory location, identity, model or units is not eligible. Missing DHW zone data on a successfully published parent still invalidates that zone, and an account transfer or explicitly readdressed physical device cannot retain the old snapshot. Room sensors, fan-running binary sensors, schedule switch/selector availability and runtime reporting continue to reflect actual raw observations. The scheduler blocks editing stale targets. Retained values cannot authorize cloud writes. There is no automatic command queue. Retaining snapshots adds no cloud requests. An eligible account poll can still retry with grace disabled.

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

## Check the grace period on your devices

1. After [updating](../README.md#updating), confirm the integration version, all existing entities and controls, and the saved grace setting (0 for entries that have never enabled it).
2. Set 90 seconds with the existing 30-second poll interval. Confirm the thermostat reports `data_stale: false` and `cloud_connected: true` when online. Capture sanitized diagnostics and relevant timestamps. Keep raw tokens and account or device IDs private.
3. Observe one natural brief reconnect. Verify the last target, current temperature, mode and action remain displayed with stale metadata. If the device recovers within 90 seconds of the first observation, verify it never transitions to unavailable. A second thermostat should remain fresh. If applicable, check DHW separately.
4. Observe a prolonged outage only if safe to do so. Verify unavailability after the configured deadline even without another successful poll, and no new deadline from repeated offline responses. Check whether actions attempted while stale were rejected. Do not intentionally interrupt heating or safety equipment.
5. After reconnection, verify actual states and commands in the official app. Check fan, room priority, profiles, schedule editor, hot water and runtime statistics as applicable. A restart while a device is offline must not restore a stale cache.
6. Restore your original polling and grace settings. Report the model, HA version, configured grace/poll intervals, expected and actual transitions and sanitized logs.

## Known limitations

During an outage, retained values show the last known state. The equipment can change while disconnected. Enter an explicit zero to disable grace. A blank field cannot be saved.

## Field verification

On December 9 the [issue #19 reporter](https://github.com/Kosztyk/resideo_native/issues/19) observed a successful cloud response that omitted Upstairs. With polling every 30 seconds and 120 seconds of grace, Upstairs remained visible and recovered on the next poll. Downstairs and hot water stayed fresh. A deliberate disconnection also confirmed expiry.

If another interruption occurs, record its timestamp, the affected entity’s availability attributes and whether other zones stayed fresh. Avoid sharing raw cloud responses or credentials. See [validation](../VALIDATION.md).

### Testing v0.5.4b1

The [issue #22 tester](https://github.com/Kosztyk/resideo_native/issues/22#issuecomment-8097201015) reported seven DNS failures on account polls and three on separate heating schedule reads. All seven account retries succeeded. During a later 16-hour period, the tester reported two missing-thermostat events. Every recorded response had status 200 and diagnostics showed no transport errors. Grace covered both until the next regular poll. The report cannot establish the source of the DNS issues or quantify the effect of changing resolvers.

### Testing v0.5.4b2

This build added [recovery for missing thermostats](#account-poll-recovery). The [same tester](https://github.com/Kosztyk/resideo_native/issues/22#issuecomment-8286542021) reported two successful missing-device retries in five and a half hours, with no grace events or connection failures. See [how to compare results on your own installation](#install-and-compare).
