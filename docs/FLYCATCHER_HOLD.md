# FlyCatcher (T9/T10) permanent hold and command confirmation

## Hardware results for [issue #20](https://github.com/Kosztyk/resideo_native/issues/20)

The reporter tested one physical T10 Pro on v0.5.2. The same confirmation logic remains in v0.5.3.

| Schedule state | Observed behavior |
| --- | --- |
| [Geofencing active](https://github.com/Kosztyk/resideo_native/issues/20#issuecomment-7632981271) | The explicit preset and the permanent temperature preference both returned Temporary Hold. The integration correctly flagged the requests as unconfirmed. By the next morning the thermostat was following its routine. |
| [Scheduling paused in the app](https://github.com/Kosztyk/resideo_native/issues/20#issuecomment-7778388122) | Permanent Hold appeared when scheduling was turned off. Subsequent mode, temperature and preset commands were confirmed. The hold survived two range changes, five days and a Home Assistant restart. |

Check your schedule state before retrying. Pausing scheduling changes how the thermostat operates. The integration leaves that decision to you. These results cover one device and do not establish persistence across an active timed schedule transition.

## How the integration sends a hold

The [T10 reporter](https://github.com/Kosztyk/resideo_native/issues/20) observed a permanent request that settled on temporary hold. Standalone preset changes use the dedicated Android 6.21.2 route `PUT api/locations/{locationID}/devices/{deviceID}/hold`. This preserves the current setpoints and schedule configuration. The route was also used by the earlier affected version. The improved checks verify the observed result for a limited time.

| Request | Native body |
| --- | --- |
| Permanent preset | `{"Status":"PermanentHold"}` |
| Resume schedule | `{"Status":"NoHold"}` |
| Timed temporary preset | `{"Status":"HoldUntil","HoldUntil":"08:00"}` |
| Geofencing temporary preset | `{"Status":"TemporaryHold"}` |

For timed overrides, the example expiry is illustrative: the integration uses the reported current timed expiry or next period. An unusable time, unknown schedule/hold, active or unknown vacation hold, or ambiguous identity blocks the request. An explicit temporary preset without an active schedule is rejected, rather than silently made permanent. Permanent/None remain explicit requested actions. Already matching hold requests can be no-ops after a fresh preflight.

Temperature requests follow the APK's `y9/w` model-specific hold selection when the configured temperature-change preference is temporary:

| Active schedule/hold | Temperature-change request |
| --- | --- |
| Timed, ordinary override | `thermostatSetpointStatus: HoldUntil`, `holdUntil: HH:mm` from next period |
| Timed, existing timed hold | Preserve its existing expiry |
| Timed, existing PermanentHold | Preserve PermanentHold |
| Active Geofencing | TemporaryHold (even if a previous permanent hold was observed) |
| Paused schedule or schedule type None | PermanentHold |
| Unknown schedule or invalid required expiry | Reject, no write |

The explicit account-level Permanent hold temperature preference still requests PermanentHold. It is an HA option, not an implicit Android temperature change. Vacation is not overwritten. The two native time fields differ in case: `HoldUntil` for preset requests; `holdUntil` for temperature requests. Auto temperature requests use `autoChangeoverActive: true` and carry the observed native direction (`Heat` for AutoHeat, `Cool` for AutoCool, otherwise `Auto` for unresolved Auto), while retaining both setpoints and capability/deadband validation. Jasper normal command payload and refresh behavior are unchanged; stricter fresh-observation safety applies across devices.

## Sequence of actions

Use the native actions in order. Since v0.5.2, each FlyCatcher mode/temperature/preset action waits for fresh confirmation, so the sequence does not need fixed 30–45 second delays between them. The example uses a US thermostat reporting Fahrenheit, as in the issue. Replace the entity ID and choose safe setpoints appropriate for the equipment, supported range and displayed Home Assistant units.

```yaml
sequence:
  - action: climate.set_hvac_mode
    target:
      entity_id: climate.living_room
    data:
      hvac_mode: heat_cool
  - action: climate.set_temperature
    target:
      entity_id: climate.living_room
    data:
      target_temp_low: 63
      target_temp_high: 85
  - action: climate.set_preset_mode
    target:
      entity_id: climate.living_room
    data:
      preset_mode: permanent_hold
```

For a permanent preset or temperature change that requests permanence, Home Assistant waits for two fresh observations of `PermanentHold`, separated by at least 15 seconds. The check also validates mode and active targets. A single matching response is insufficient. Timed holds require the requested expiry. Resume can change the scheduled targets.

Verification has a 75-second budget after acceptance. A permanent request can use up to five verification reads, including a final check for a late first match. Normal polling can supply observations. The integration serializes mode, temperature and preset actions per thermostat. If verification fails, check the device and app before trying again. An accepted write can still take effect. Avoid continuing dependent automation steps after an error.

Alternatively, the existing **Default hold for temperature changes → Permanent hold** option requests permanent hold and temperatures together for subsequent manual temperature changes. This option is account-wide. The standalone preset change remains useful when the account default is Temporary Hold.

## Hardware retest

1. Install v0.5.3 and confirm the integration version. Keep current account, profiles, poll/grace settings and DHW diagnostics preference.
2. Use one T10 initially, choose a safe temperature range, and record its current HVAC mode, active targets, hold status/expiration, schedule type/status, and firmware. Do not change the schedule or room priority during the test.
3. Run the above three actions without fixed inter-action delays. Compare Home Assistant, the thermostat and the Resideo app after 30 and 60 seconds. Confirm that Permanent Hold remains active after the next scheduled period, not merely for the first successful read-back.
4. Change the range again while Permanent Hold is active, then verify both temperatures and hold, accounting for the geofencing behavior above. Retest Heat and Cool separately where supported. Try the isolated preset action and the existing Temporary Hold and None (resume) presets. Test Off only when safe; the action must not enable HVAC.
5. If a call is not confirmed, record its error and the actual `hold_status`, `hold_until`, mode and setpoints from the next observed update. State whether the app can set the same hold with the same scheduling type. Do not post identifiers, passwords, tokens or raw cloud bodies.
6. Repeat on other devices only after the first passes. Restore the owner's intended operating state.

The confirmation is bounded; it is not continuous enforcement of the hold. A later Resideo schedule change, fan/room-priority command, app action or device-side override may still change the state. No schedule mode is silently changed to force a permanent hold, including for Geofencing. For a timed schedule, verify persistence through the next scheduled change on the device you use.
