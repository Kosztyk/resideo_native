# T6R heating boost and temporary hold

Use one action per request. A boost sets its own temperature and end time. You do not need to set a preset before the boost or add a delay to your script.

| What you want | Action | End time |
| --- | --- | --- |
| Request a target and duration | `resideo_native.boost_heating` | [Nearest or next supported end minute](#how-the-end-time-is-chosen), within limits |
| Keep the current target until the next period | `climate.set_preset_mode` with `temporary_hold` | Next scheduled change reported by Resideo |
| End a hold early | `climate.set_preset_mode` with `none` | Resume the current scheduled target |

## Before you start

Resideo Native v0.5.4 supports timed heating boosts on **heating-only Jasper thermostats**, including compatible T6Rs on the legacy Resideo service. Choose a thermostat that is online, in **Heat** mode and following an active **Timed** schedule. The thermostat can be idle between calls for heat. Check the property, thermostat and display unit in the Resideo app. Home Assistant should report `schedule_status: Resume`. Both timed actions reject a vacation hold or a paused schedule.

The heating boost does not apply to a dual-mode T6 Pro, a T9/T10 or a water heater. See [hot-water boost](../README.md#domestic-hot-water-jasper--t6r) for the separate domestic hot-water action. Ordinary `climate.set_temperature` calls continue to use your existing hold preference.

## Set 22 °C for two hours

Open **Developer Tools → Actions** and search for `resideo_native.boost_heating`. Select one climate entity. For a Celsius thermostat, enter **22** as the target and **120** as the duration. You can also add this single action to a script or automation. Replace the example entity ID with yours.

```yaml
action: resideo_native.boost_heating
target:
  entity_id: climate.resideo_thermostat
data:
  temperature: 22
  duration: 120
```

| Input | Value |
| --- | --- |
| `temperature` | Target within the thermostat’s heating limits, in **0.5 °C** or **1 °F** steps. Use the thermostat’s display unit even if Home Assistant displays a different one. |
| `duration` | Whole minutes from 1 through 1,439. Use `120` for two hours. |
| `rounding` (optional) | `nearest` (default) or `next`. Omit this field to keep using your existing script. |

Boost heating requires a valid IANA time zone for the thermostat’s location, such as `Europe/London`, supplied by Resideo. If the time is ambiguous during a daylight-saving change, the integration refuses the request. The integration also protects an active permanent hold from a boost.

## How the end time is chosen

Open **Developer Tools → States** and find your climate entity. Heating-only Jasper thermostats show `boost_time_step_minutes`. A value of `10` means the thermostat accepts end times on the hour or at 10, 20, 30, 40 or 50 minutes past it. You still need an active **Timed** schedule. Geofencing cannot start a boost.

The integration drops the seconds from the thermostat’s local start time and adds the requested duration. Then it selects a supported end minute. For example, on a thermostat with 10-minute steps, a 10-minute boost at 20:12 would end at 20:22 before rounding.

| Start | Duration | Before rounding | `nearest` (default) | `next` |
| --- | --- | --- | --- | --- |
| 20:10 | 10 min | 20:20 | 20:20 | 20:20 |
| 20:12 | 10 min | 20:22 | 20:20 | 20:30 |
| 20:15 | 10 min | 20:25 | 20:30 | 20:30 |
| 20:16 | 10 min | 20:26 | 20:30 | 20:30 |
| 20:15 | 20 min | 20:35 | 20:30 | 20:40 |
| 21:51 | 60 min | 22:51 | 22:50 | 23:00 |
| 21:56 | 60 min | 22:56 | 23:00 | 23:00 |

- **Nearest** can move the end earlier or later by at most five minutes and at most half the requested duration. A tie normally goes to the earlier minute. If that would leave only half the requested duration, the later minute wins. The action refuses an earlier end that would cut the duration in half or more.
- **Next** rounds up to the first supported minute at or after the calculated end. It can add up to ten minutes, and the added time must be less than the requested duration. An already supported minute stays unchanged.

To round up on one boost, add `rounding: next` under `data`.

```yaml
action: resideo_native.boost_heating
target:
  entity_id: climate.resideo_thermostat
data:
  temperature: 22.5
  duration: 10
  rounding: next
```

**Check the actual end time in the app.** The time from your request to expiry can be up to 59 seconds shorter than the whole-minute calculation. A boost sets a temperature target. The thermostat decides when to call for heat and can resume the schedule even if Home Assistant restarts.

If the requested time falls outside the limits, use a suggested duration while still in the same starting minute. For example, at 20:12, durations of 8 or 18 minutes end exactly at 20:20 or 20:30. Recalculate if the minute has changed.

If Resideo omits the increment or reports an invalid value, `boost_time_step_minutes` is `null`. An omitted increment keeps the calculated minute for either rounding choice. An invalid increment blocks the command. The scheduler’s 15-minute default does not apply to boosts.

The end time must be less than 24 hours ahead. A boost cannot cross a daylight-saving transition or use an ambiguous local time. At dispatch, at least half the requested duration must remain and expiry must be more than five seconds away.

## Keep the current target until the next period

Select **Temporary hold** on the thermostat or run this action. It preserves the current **target** temperature, which can differ from the measured room temperature. A usable `next_period_time` from Resideo is required. This preset does not need a duration or a location time zone. If the next period starts in 20 minutes, this hold lasts about 20 minutes.

**Selecting Temporary hold can replace an existing permanent hold.** Only choose it when you intend to resume the schedule at the next period.

```yaml
action: climate.set_preset_mode
target:
  entity_id: climate.resideo_thermostat
data:
  preset_mode: temporary_hold
```

## Resume the schedule early

Choose **Follow schedule** in the official app or use the following action in a script or a separate **Cancel boost** button. Check the current scheduled target in the app afterward. Clearing a hold also clears a manual override that someone else may have set since the boost began.

```yaml
action: climate.set_preset_mode
target:
  entity_id: climate.resideo_thermostat
data:
  preset_mode: none
```

## How confirmation works

After **Boost heating** or **Temporary hold**, Home Assistant checks a new account reading from the same online thermostat. It must show the requested heating target, an explicit `HoldUntil` status and the expected expiry. The Home Assistant preset label `temporary_hold` alone cannot distinguish a timed hold from an override without a timer. A native `TemporaryHold` status or the next schedule change alone cannot verify the expiry.

For a boost, the reported end minute must exactly match the minute selected before sending the command. For **Temporary hold**, the next scheduled change supplies that minute. The integration compares valid local clocks to the minute. For example, `20:15`, `20:15:32` and `8:15 PM` represent the same expiry minute. A missing, malformed or different expiry keeps the request unconfirmed.

The first check starts immediately. If needed, checks follow after roughly 5, 15, 30, 45 and 60 seconds, plus network time. A regular poll started after the command can confirm the result sooner. Verification lasts at most 105 seconds after the command and stops at a known expiry. Only reads repeat. The integration never automatically resends the timed heating command, even if the connection drops.

An automation can continue as soon as fresh data confirms the hold, even if the original response was lost. A rejection or an unverified outcome still raises an action error and can stop the automation. Check the app before sending anything else.

The same protection against sending a command twice covers operating mode, target temperature and preset changes on heating-only Jasper thermostats. If Resideo rejects the authorization, the integration can still renew the credentials for future requests. Check the thermostat before manually submitting a new command.

## Read the confirmation history

Open **Settings → Devices & services → Resideo Native**. Use **Download diagnostics** on the account entry and find `timed_hold_confirmations`. Download it before reloading the integration or restarting Home Assistant. The history keeps up to ten entries since the account loaded, newest last. It excludes device and account identifiers, temperatures, clock times and raw responses. The last six fields below appear only for boosts. If input validation stops a request before the command is prepared, you may see an action error without a new history entry.

| Field | What it tells you |
| --- | --- |
| `action` | `boost_heating` or `temporary_hold` |
| `delivery` | `accepted` means Resideo acknowledged the write. `unknown` means delivery is uncertain. `rejected` means the service refused the request. `not_sent` means the integration stopped before sending a command. `already_set` means the requested state was already present. |
| `result` | Look for `confirmed` to verify success. For `unconfirmed`, `timeout` or `expired`, check the latest observation and the app. |
| `observations` | Each inner list records the issues found in one check. An empty inner list means that check passed. An empty outer list means no checks were recorded. |
| `elapsed_ms` | Elapsed time in milliseconds, including the command and confirmation checks. |
| `requested_duration_minutes` | Duration requested for the boost. |
| `rounding` | The selected behavior, `nearest` or `next`. |
| `effective_duration_minutes` | Whole minutes from the start minute to the selected end. Boiler runtime is measured separately. |
| `time_step_minutes` | Increment reported for the boost, or `null` if missing. The separate `schedule_time_step_minutes` field can contain a scheduler default. |
| `expiry_adjustment_minutes` | Selected end minute minus the original calculated end minute. Negative means earlier, positive means later. |
| `expiry_difference_minutes` | The most recent fresh thermostat reading’s `HoldUntil` minute minus the selected minute, using the shortest difference across midnight. A match is `0`. A missing or unusable expiry gives `null`. |

For a 10-minute boost starting at 20:16 on a thermostat with 10-minute steps, the selected end is 20:30. The expected `effective_duration_minutes` is `14`, the adjustment is `4` and a matching expiry gives a difference of `0`. Check `result` too, since the temperature and hold status must also match.

In `observations`, `[["no_hold", "expiry_missing"], []]` means the first reading did not show a hold or expiry and the next reading confirmed both. If the final list includes `temporary_without_timer`, the device reported a temporary override without an explicit timed status. `expiry_format` means the expiry could not be interpreted. `expiry_mismatch` means the thermostat reported a different end minute from the one selected for the command.

## Field results

The [T6R owner in issue #24](https://github.com/Kosztyk/resideo_native/issues/24#issuecomment-8286646190) confirmed **Temporary hold** on v0.5.4b4. On [v0.5.4b7](https://github.com/Kosztyk/resideo_native/issues/24#issuecomment-8292047921), a 60-minute request at 21:51 set the expiry to 22:50. Requests closer to 22:00 showed 23:00. A separate automation using `preset_mode: none` resumed the current schedule.

Automated tests cover both rounding options for 10-minute requests at every starting minute of a normal day on a thermostat with 10-minute steps. The v0.5.4b7 field report did not cover 10-minute requests or `rounding: next`.

## Test on one thermostat

These tests change a real thermostat. Use a comfortable target and make sure you can restore the schedule in the app.

1. In **Developer Tools → States**, check `boost_time_step_minutes` on the climate entity. Record the current target, `schedule_status`, `next_period_time`, `hold_status` and `hold_until`. Begin with Heat mode, an active timed schedule and no hold.
2. On a device reporting 10-minute steps, try one **Boost heating** action at 16 minutes past the hour with a comfortable new target and a duration of 10 minutes. Leave rounding at `nearest`. Expect the hold to end at 30 minutes past the hour. Check the target and expiry in the app, then check `hold_status: HoldUntil` and `hold_until` in Home Assistant. Look for `result: confirmed` in diagnostics.
3. Let the hold expire and check that the scheduled target returns. If you also want to test `next`, wait until 12 minutes past a later hour and use the same duration with `rounding: next`. Expect 30 minutes past that hour. For other increments, use the [timing rules](#how-the-end-time-is-chosen).
4. To check **Temporary hold** separately, start with the regular schedule active. Verify that the target stays the same and the hold ends at the next period. Choose **Follow schedule** to cancel and wait for Home Assistant and the app to agree. Check that the weekly schedule, other thermostats and hot water are unchanged.

If you see an error, pause the test. Save the confirmation history, compare the target and expiry in the app, and record the state attributes again after the next normal poll. Avoid another boost while the first one may still be active.

## Troubleshooting

| Symptom | Next step |
| --- | --- |
| Boost heating is missing | Check the installed version in integration diagnostics, restart Home Assistant after upgrading and target a Resideo Native climate entity. |
| Temporary hold cannot determine an end time | Check `next_period_time` and the timed schedule in the app. Wait for a fresh online update after a transition. |
| No supported end time within the limits | Choose a suggested duration or calculate one ending on a [supported minute](#how-the-end-time-is-chosen). Avoid repeating the same request automatically. |
| The action rejects the request | Check the device family, operating mode, schedule, current hold and requested values. Do not remove a vacation setting just to run a test. |
| HTTP 400 | Resideo rejected the request. Check the schedule and values, then share the action and error text. |
| Delivery unknown or accepted but unverified | Check whether the hold is active in the app. Save the [confirmation history](#read-the-confirmation-history) before reloading. |

For [issue #24](https://github.com/Kosztyk/resideo_native/issues/24), share the integration and Home Assistant versions, thermostat model, schedule type, local test time and time zone, action, requested values, actual target and expiry, and error text. Include the matching entry from `timed_hold_confirmations` and the state attributes from step 1 before and after the action. Remove names, addresses, identifiers, credentials, raw API responses and browser sign-in links.

[Install](../README.md#installation) · [Update or roll back](../README.md#updating) · [Verification scope](../VALIDATION.md)
