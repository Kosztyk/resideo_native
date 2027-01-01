# T6R heating boost and temporary hold

Use one action per request. A boost sets its own temperature and end time. You do not need to set a preset before the boost or add a delay to your script.

| What you want | Action | End time |
| --- | --- | --- |
| Set a target for a specific number of minutes | `resideo_native.boost_heating` | Requested duration, to the minute |
| Keep the current target until the next period | `climate.set_preset_mode` with `temporary_hold` | Next scheduled change reported by Resideo |
| End a hold early | `climate.set_preset_mode` with `none` | Resume the current scheduled target |

## Before you start

The [v0.5.4b5 beta](https://github.com/Kosztyk/resideo_native/releases/tag/v0.5.4b5) targets **heating-only Jasper thermostats**, including compatible T6Rs on the legacy Resideo service. Choose a thermostat that is online, in **Heat** mode and following an active **Timed** schedule. The thermostat can be idle between calls for heat. Check the property, thermostat and display unit in the Resideo app. Home Assistant should report `schedule_status: Resume`. Both timed actions reject a vacation hold or a paused schedule.

The new heating boost does not apply to a dual-mode T6 Pro, a T9/T10 or a water heater. See [hot-water boost](../README.md#domestic-hot-water-jasper--t6r) for the separate domestic hot-water action. Ordinary `climate.set_temperature` calls continue to use your existing hold preference.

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

A request at 18:15 for 120 minutes asks Resideo to hold the target until 20:15 at the thermostat. Resideo accepts hours and minutes, so the end time rounds down to the minute. A very short boost can finish up to 59 seconds early. The integration refuses to send a request if five seconds or less remain before a known expiry. The thermostat can resume its schedule even if Home Assistant restarts. The action sets a target temperature and does not force the boiler to run continuously.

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

The integration compares valid local clocks to the minute. For example, `20:15`, `20:15:32` and `8:15 PM` represent the same expiry minute. A missing, malformed or different expiry keeps the request unconfirmed.

The first check starts immediately. If needed, checks follow after roughly 5, 15, 30, 45 and 60 seconds, plus network time. A regular poll started after the command can confirm the result sooner. Verification lasts at most 105 seconds after the command and stops at a known expiry. Only reads repeat. The integration never automatically resends the timed heating command, even if the connection drops.

An automation can continue as soon as fresh data confirms the hold, even if the original response was lost. A rejection or an unverified outcome still raises an action error and can stop the automation. Check the app before sending anything else.

The same protection against sending a command twice covers operating mode, target temperature and preset changes on heating-only Jasper thermostats. If Resideo rejects the authorization, the integration can still renew the credentials for future requests. Check the thermostat before manually submitting a new command.

## Read the confirmation history

Open **Settings → Devices & services → Resideo Native**. Use **Download diagnostics** on the account entry and find `timed_hold_confirmations`. Download it before reloading the integration or restarting Home Assistant. The history keeps the last ten attempts for this account since it loaded, with the newest entry last. It excludes device and account identifiers, temperatures, clock times and raw responses.

| Field | What it tells you |
| --- | --- |
| `action` | `boost_heating` or `temporary_hold` |
| `delivery` | `accepted` means Resideo acknowledged the write. `unknown` means delivery is uncertain. `rejected` means the service refused the request. `not_sent` and `already_set` indicate no write was needed or sent. |
| `result` | Look for `confirmed` to verify success. For `unconfirmed`, `timeout` or `expired`, check the latest observation and the app. |
| `observations` | Each inner list records the issues found in one check. An empty inner list means that check passed. An empty outer list means no checks were recorded. |
| `elapsed_ms` | Elapsed time in milliseconds, including the command and confirmation checks. |

For example, `[["no_hold", "expiry_missing"], []]` means the first reading did not show a hold or expiry and the next reading confirmed both. If the final list includes `temporary_without_timer`, the device reported a temporary override without an explicit timed status. `expiry_format` means the expiry could not be interpreted. `expiry_mismatch` means the reported end minute differed from the requested one.

## Test on one thermostat

These tests change a real thermostat. Use a comfortable target and make sure you can restore the schedule in the app.

1. In **Developer Tools → States**, find the `climate` entity. Record its target temperature, `schedule_status`, `next_period_time`, `hold_status` and `hold_until`. Begin with Heat mode, an active timed schedule and no hold. Check that the selected thermostat has a future period.
2. Run **Temporary hold** by itself. Verify in the app that the target stayed the same and the hold ends at the next period. Check that Home Assistant reports `temporary_hold` and the expected expiry. Choose **Follow schedule** and wait for the app and Home Assistant to agree.
3. Run **Boost heating** once for 10 minutes at a comfortable target different from the current target. Check the requested target and end time in the app. In Home Assistant, check `hold_status: HoldUntil` and `hold_until`. Allow a boost to expire and confirm the scheduled target returns. If the test crosses a period boundary, compare against the **new** period.
4. For a separate cancellation test, start another short boost and end it early with **Follow schedule**. Confirm that the original weekly schedule, other thermostats and hot water are unchanged.

If you see an error, pause the test. Save the confirmation history, compare the target and expiry in the app, and record the state attributes again after the next normal poll. Avoid another boost while the first one may still be active.

## Troubleshooting

| Symptom | Next step |
| --- | --- |
| Boost heating is missing | Check the installed version in integration diagnostics, restart Home Assistant after upgrading and target a Resideo Native climate entity. |
| Temporary hold cannot determine an end time | Check `next_period_time` and the timed schedule in the app. Wait for a fresh online update after a transition. |
| The action rejects the request | Check the device family, operating mode, schedule, current hold and requested values. Do not remove a vacation setting just to run a test. |
| HTTP 400 | Resideo rejected the request. Check the schedule and values, then share the action and error text. |
| Delivery unknown or accepted but unverified | Check whether the hold is active in the app. Save the [confirmation history](#read-the-confirmation-history) before reloading. |

For [issue #24](https://github.com/Kosztyk/resideo_native/issues/24), share the integration and Home Assistant versions, thermostat model, schedule type, local test time and time zone, action, requested values, actual target and expiry, and error text. Include the matching entry from `timed_hold_confirmations` and the four state attributes from step 1 before and after the action. Remove names, addresses, identifiers, credentials, raw API responses and browser sign-in links.

[Install or roll back the beta](../RELEASE_NOTES_0.5.4b5.md#install-and-roll-back) · [Verification scope](../VALIDATION.md#t6r-temporary-holds-and-heating-boost)
