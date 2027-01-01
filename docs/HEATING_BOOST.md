# T6R heating boost and temporary hold

Use one action per request. A boost sets its own temperature and end time. You do not need to set a preset before the boost or add a delay to your script.

| What you want | Action | End time |
| --- | --- | --- |
| Request a target and duration | `resideo_native.boost_heating` | [Nearest supported end minute](#how-the-end-time-is-chosen), within limits |
| Keep the current target until the next period | `climate.set_preset_mode` with `temporary_hold` | Next scheduled change reported by Resideo |
| End a hold early | `climate.set_preset_mode` with `none` | Resume the current scheduled target |

## Before you start

The [v0.5.4b6 beta](https://github.com/Kosztyk/resideo_native/releases/tag/v0.5.4b6) targets **heating-only Jasper thermostats**, including compatible T6Rs on the legacy Resideo service. Choose a thermostat that is online, in **Heat** mode and following an active **Timed** schedule. The thermostat can be idle between calls for heat. Check the property, thermostat and display unit in the Resideo app. Home Assistant should report `schedule_status: Resume`. Both timed actions reject a vacation hold or a paused schedule.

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

| Required input | Value |
| --- | --- |
| `temperature` | Target within the thermostat’s heating limits, in **0.5 °C** or **1 °F** steps. Use the thermostat’s display unit even if Home Assistant displays a different one. |
| `duration` | Whole minutes from 1 through 1,439. Use `120` for two hours. |

Boost heating requires a valid IANA time zone for the thermostat’s location, such as `Europe/London`, supplied by Resideo. If the time is ambiguous during a daylight-saving change, the integration refuses the request. The integration also protects an active permanent hold from a boost.

## How the end time is chosen

A boost sets a temperature target. The thermostat decides when to call for heat and can resume the schedule even if Home Assistant restarts.

Resideo accepts a local clock time in hours and minutes. The integration drops the seconds from the start time, adds the requested duration, then checks the increment the thermostat reports in `allowedTimeIncrements`. With 10-minute increments, you can end a boost on the hour or at 10, 20, 30, 40 or 50 minutes past the hour.

The integration picks the nearest supported end minute. If two are equally close, it chooses the earlier one. **The adjustment cannot exceed five minutes or 25% of the requested duration.** Both limits apply to the difference between whole minutes. Dropping the initial seconds can shorten the actual hold by up to 59 additional seconds.

| Start at the thermostat | Requested duration | End before adjustment | Result with a 10-minute increment |
| --- | --- | --- | --- |
| 19:40:00 | 10 min | 19:50 | Ends at 19:50, unchanged |
| 19:42:49 | 10 min | 19:52 | Ends at 19:50, about 7 min 11 s after the start |
| 19:44:00 | 10 min | 19:54 | No command sent. A four-minute adjustment exceeds the 25% limit. |
| 19:48:00 | 10 min | 19:58 | Ends at 20:00, two minutes later |
| 19:55:00 | 30 min | 20:25 | Ends at 20:20, the earlier of two equally close options |

If Resideo omits the increment, the integration keeps the calculated end minute. The scheduler’s 15-minute default does not apply to boosts. An invalid increment blocks the command. The end time must be less than 24 hours ahead. The boost cannot cross a daylight-saving transition or use an ambiguous local time. The integration also checks the remaining time before sending. It stops if less than half the requested duration remains or if the end time is five seconds away or closer.

For a short boost, choose a duration that ends at a supported minute. For example, at 19:44 with a 10-minute increment, a request for 16 minutes ends at 20:00.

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

Choose **Follow schedule** in the official app or run the action below. Check the current scheduled target in the app afterward. Clearing a hold also clears a manual override that someone else may have set since the boost began.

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

Open **Settings → Devices & services → Resideo Native**. Use **Download diagnostics** on the account entry and find `timed_hold_confirmations`. Download it before reloading the integration or restarting Home Assistant. The history keeps up to ten entries since the account loaded, newest last. It excludes device and account identifiers, temperatures, clock times and raw responses. The last four fields below appear only for boosts. If input validation stops a request before the command is prepared, you may see an action error without a new history entry.

| Field | What it tells you |
| --- | --- |
| `action` | `boost_heating` or `temporary_hold` |
| `delivery` | `accepted` means Resideo acknowledged the write. `unknown` means delivery is uncertain. `rejected` means the service refused the request. `not_sent` means the integration stopped before sending a command. `already_set` means the requested state was already present. |
| `result` | Look for `confirmed` to verify success. For `unconfirmed`, `timeout` or `expired`, check the latest observation and the app. |
| `observations` | Each inner list records the issues found in one check. An empty inner list means that check passed. An empty outer list means no checks were recorded. |
| `elapsed_ms` | Elapsed time in milliseconds, including the command and confirmation checks. |
| `requested_duration_minutes` | Duration requested for the boost. |
| `time_step_minutes` | Increment reported for the boost, or `null` if missing. The separate `schedule_time_step_minutes` field can contain a scheduler default. |
| `expiry_adjustment_minutes` | Selected end minute minus the original calculated end minute. Negative means earlier, positive means later. |
| `expiry_difference_minutes` | The most recent fresh thermostat reading’s `HoldUntil` minute minus the selected minute, using the shortest difference across midnight. A match is `0`. A missing or unusable expiry gives `null`. |

For a 10-minute boost at 19:42 with a 10-minute increment, an adjustment of `-2` means the integration selected 19:50. A difference of `0` means the thermostat reported that same minute. Check `result` too, since the temperature and hold status must also match.

In `observations`, `[["no_hold", "expiry_missing"], []]` means the first reading did not show a hold or expiry and the next reading confirmed both. If the final list includes `temporary_without_timer`, the device reported a temporary override without an explicit timed status. `expiry_format` means the expiry could not be interpreted. `expiry_mismatch` means the thermostat reported a different end minute from the one selected for the command.

## Test on one thermostat

These tests change a real thermostat. Use a comfortable target and make sure you can restore the schedule in the app.

1. In **Developer Tools → States**, find the `climate` entity. Record its target temperature, `schedule_status`, `next_period_time`, `hold_status` and `hold_until`. Begin with Heat mode, an active timed schedule and no hold. Check that the selected thermostat has a future period.
2. For a thermostat with 10-minute increments, try one **Boost heating** action at 19:40 for 10 minutes, or 40 minutes past any hour. Pick a comfortable target different from the current target. Expect the hold to end at 19:50 or the equivalent in your chosen hour. Check the target and end time in the app, then check `hold_status: HoldUntil` and `hold_until` in Home Assistant. Let the hold expire and check that the scheduled target returns.
3. In a **different hour**, with the schedule active and no hold, try the [issue #24 example](https://github.com/Kosztyk/resideo_native/issues/24#issuecomment-8289514835). Start 42 minutes past the hour for 10 minutes. With a 10-minute increment, expect the hold to end 50 minutes past that hour. Look for an adjustment of `-2`, a difference of `0` and a result of `confirmed` in the latest diagnostic entry. If the device reports another increment or none, use the [timing rules](#how-the-end-time-is-chosen) for that device.
4. To check **Temporary hold** separately, start with the regular schedule active. Verify that the target stays the same and the hold ends at the next period. Choose **Follow schedule** to cancel and wait for Home Assistant and the app to agree. Check that the weekly schedule, other thermostats and hot water are unchanged.

If you see an error, pause the test. Save the confirmation history, compare the target and expiry in the app, and record the state attributes again after the next normal poll. Avoid another boost while the first one may still be active.

## Troubleshooting

| Symptom | Next step |
| --- | --- |
| Boost heating is missing | Check the installed version in integration diagnostics, restart Home Assistant after upgrading and target a Resideo Native climate entity. |
| Temporary hold cannot determine an end time | Check `next_period_time` and the timed schedule in the app. Wait for a fresh online update after a transition. |
| No supported end time within the limits | Choose a duration that ends on a [supported minute](#how-the-end-time-is-chosen). Avoid repeating the same request automatically. |
| The action rejects the request | Check the device family, operating mode, schedule, current hold and requested values. Do not remove a vacation setting just to run a test. |
| HTTP 400 | Resideo rejected the request. Check the schedule and values, then share the action and error text. |
| Delivery unknown or accepted but unverified | Check whether the hold is active in the app. Save the [confirmation history](#read-the-confirmation-history) before reloading. |

For [issue #24](https://github.com/Kosztyk/resideo_native/issues/24), share the integration and Home Assistant versions, thermostat model, schedule type, local test time and time zone, action, requested values, actual target and expiry, and error text. Include the matching entry from `timed_hold_confirmations` and the four state attributes from step 1 before and after the action. Remove names, addresses, identifiers, credentials, raw API responses and browser sign-in links.

[Install or roll back the beta](../RELEASE_NOTES_0.5.4b6.md#install-and-roll-back) · [Verification scope](../VALIDATION.md)
