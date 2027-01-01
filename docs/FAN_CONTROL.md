# Fan control

## Find fan mode

Fan mode is part of the thermostat’s **climate entity**. A separate `fan` entity is unnecessary.

1. Open **Settings → Devices & services → Resideo Native → Devices** and choose the thermostat. Open its climate entity and look for **Fan mode**.
2. In **Developer Tools → States**, find the same `climate` entity. Check `fan_modes` for the supported options and `fan_mode` for the current selection. Each thermostat offers only the recognized modes Resideo reports.
3. In an automation, choose **Climate → Set fan mode** and target that entity. For a T9 or T10, check [how a fan change can affect the hold](#what-happens-to-the-thermostat-hold) before running the action.

| Resideo | Home Assistant |
| --- | --- |
| Auto | `auto` |
| On | `on` |
| Circulate | `diffuse` |

To select **Circulate** on a thermostat that advertises `diffuse`, replace the example entity ID with yours.

```yaml
action: climate.set_fan_mode
target:
  entity_id: climate.thermostat
data:
  fan_mode: diffuse
```

The optional **Fan running** binary sensor reports motor activity. You can change fan mode even when this sensor is absent if your thermostat advertises the mode.

## T9 and compatible FlyCatcher fan control (issue #16)

The [T9 reporter](https://github.com/Kosztyk/resideo_native/issues/16) confirmed synchronization across the app, thermostat and Home Assistant. The [T10 reporter](https://github.com/Kosztyk/resideo_native/issues/23#issuecomment-8199810866) confirmed fan automations worked. The T10 report does not specify which fan modes or hold transitions were tested.

The Android 6.21.2 fan command supports Auto, On, Circulate and FollowSchedule. It has no fan Off command. A literal FlyCatcher Off appears in `fan.mode` as read-only information. The integration never translates a fan choice into HVAC Off. Fan speed and fan FollowSchedule are not supported for writes.

### What happens to the thermostat hold

For FlyCatcher, requesting the mode already reported by the cloud skips the write. A missing current mode blocks a change. After a command is accepted, the integration remembers the pending target in memory for up to 30 seconds. Repeated requests for that target do not resend it. A rapid reversal may need extra reads while the app and thermostat catch up. If the result remains ambiguous, check the thermostat and retry after the next refresh.

When changing to a different mode, the Android 6.21.2 app includes thermostat hold information with FlyCatcher fan commands. A fan change can therefore override normal scheduled operation. Check the resulting hold in the app.

| Current state | Requested hold |
| --- | --- |
| No schedule or schedule paused | Permanent |
| Timed schedule with permanent hold | Permanent |
| Timed with HoldUntil | Keep the reported expiry |
| Timed with NoHold or TemporaryHold | Hold until the reported next period |
| Active Geofencing | Temporary, even when the previous hold was permanent |
| Active vacation or insufficient information to build a safe request | Command blocked |

The integration reads fresh device data before a FlyCatcher write. It uses the dedicated mobile fan endpoint with `mode`, `HoldStatus` and, for a timed expiry, `HoldUntil` in local HH:MM. It does not edit weekly periods, room priority, temperature targets or vacation settings. Read-back checks the reported fan mode. Verify the resulting hold separately. The integration declines a timed change when it cannot determine the required time.

### Authentication renewal

For a T9 fan change, a rejected authorization can require a fresh check of the thermostat and hold. If the requested mode has already become active, the integration skips another fan command. A changed target or uncertain response requires checking current state before trying again.

## Jasper and shared behavior

Jasper keeps the mode-only request introduced in v0.3.6. Both families use `POST api/v2/locations/{locationId}/devices/{deviceId}/fan/changeableValues` with the existing account. Android 6.21.2 builds the body in `Dd/d.c` and handles model-specific holds in `y9/u.c` and `y9/w`. A stale mode on read-back triggers bounded reads. The integration does not retry a write just because the old mode is still visible.

The optional running sensor needs an explicit boolean `settings.fan.fanRunning`. Circulate describes the selected mode. The motor can be idle during that mode. Demand flags alone cannot establish that the motor is running. When the cloud supplies activity, actual heating or cooling takes precedence while HVAC is enabled.

## Manual test plan for issue #13

Install the current validated stable release through HACS, or use the manual installation ZIP from [GitHub Releases](https://github.com/Kosztyk/resideo_native/releases) after backing up the previous component. Restart HA. Choose one Jasper thermostat initially. Record firmware, fan modes, current fan, HVAC mode, target temperatures, hold status, hold expiration and schedule status. Do not edit the schedule while testing a fan command.

1. With Permanent Hold active, change Auto → On → Circulate (`diffuse`) → Auto via `climate.set_fan_mode`. After each change, wait for fresh polling and verify in the official app and HA that only fan mode changed. Repeat with Temporary Hold/HoldUntil and while following schedule, if safe and appropriate. Test Heat, Cool, Heat/Cool and Off only where supported and appropriate.
2. Change fan mode at the wall and in the app; HA must reflect the new supported mode after a fresh poll. Check that an unsupported or missing fan capability does not create a writable selector.
3. During Circulate, observe actual fan-running indication if the cloud supplies it. Heating/cooling should take precedence over fan action; when HVAC is enabled but idle, or configured HVAC is Off, explicit fanRunning=true should show Fan without changing HVAC mode. Missing status is unknown, never inferred from Circulate or fanRequest.
4. Confirm room priority, individual room readings, setpoints, holds, schedule editor and DHW continue to work on applicable devices. Stop and report if hold or setpoints change unexpectedly. Do not automatically restore a hold because another user may have intentionally changed it.
5. Share sanitized diagnostics and relevant logs. Remove tokens, account identifiers and raw responses. Include the model, firmware, region and test results. See [rollback instructions](../README.md#updating) if needed.

## Hardware evidence (v0.3.6b1, issue #13)

The reporter tested three Jasper heat/cool thermostats on HA 2026.11.0 (Docker, US account). All showed Auto/On/Diffuse correctly. Tested transitions were Auto → On → Diffuse → Auto and Diffuse → On → Diffuse. Confirmation took about 10–20 seconds with no warnings. Permanent Hold, Heat and setpoints remained unchanged; a temporarily raised setpoint was preserved, and setpoint changes with fan On retained Permanent Hold. No fan-running binary sensor appeared and HVAC action did not report Fan during Circulate. This suggests no usable fanRunning telemetry was reported; no raw diagnostics were supplied. The optional sensor is not required for mode control.

The mode-only POST is unchanged in v0.3.6. Cooling operation, Temporary Hold/HoldUntil, scheduled operation, external change propagation after initial discovery, the expanded model fallback and Off-mode positive telemetry behavior are not separately confirmed on hardware. Synthetic tests do not establish those real-world behaviors.
