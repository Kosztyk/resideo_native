# Named schedule profiles and automations (v0.5.3)

Keep several versions of a routine in Home Assistant and apply one when the weather or your plans change. Resideo still runs a single routine for the target. Saving a profile leaves that routine alone. **Applying a profile can replace the whole active routine**, including days you did not recently edit.

## Issue #18 — Ability to automate the schedule

**Implemented in v0.5.0.** [Issue #18](https://github.com/Kosztyk/resideo_native/issues/18) requests weather-based schedule changes.

The new implementation directly addresses this request through:

- Named heating, heat/cool and hot-water schedule profiles.
- Creating, editing, duplicating, renaming and deleting profiles.
- Native Home Assistant automation action.
- A schedule profile selector entity.
- Cloud readback verification and duplicate-write prevention.
- Weather-based automation examples in the documentation.

The requested functionality is available through:

```yaml
action: resideo_native.apply_schedule_profile
target:
  entity_id: climate.hall_thermostat
data:
  profile: Cold weather
```

Save a profile named **Cold weather** for the selected thermostat first, and replace the example entity ID with your actual climate entity. Applying a profile keeps the current schedule type; a manual hold or pause may still override the programmed routine. Actual efficiency depends on the chosen schedule and heating system.

The [weather automation example](#weather-example-in-the-visual-editor) below shows how to select between cold- and mild-weather schedules automatically.

## Make two heating profiles

1. Open **Resideo schedules** and select the thermostat. Start with the schedule you want to return to later.
2. Choose **Save as profile**, enter **Normal** and save. Give the profile a meaningful name because automations use it.
3. Select **Normal** and choose **Duplicate**. Name the copy **Cold weather**. Select the copy, choose **Edit**, change a group or individual days and choose **Save profile**.
4. Make **Mild weather** the same way. You can also save a draft as a new profile without first applying it to the thermostat.
5. Select the profile you want, choose **Review & apply**, inspect the proposed routine and confirm **Apply profile**. Check the result in the Resideo app. To return to your original week, apply **Normal**.

You can rename, duplicate, edit or delete a saved profile. Renaming or deleting a profile leaves the current cloud schedule in place. Update any automation that refers to its old name. Editing a saved profile changes what the next application will use. It does not continuously synchronize the thermostat.

Each Home Assistant integration entry keeps separate lists for each thermostat and hot-water zone. You can reuse **Normal** on several targets. Within a list, names must be unique ignoring case. Use 1 to 80 printable characters. Surrounding spaces are trimmed. **Custom**, **unknown** and **unavailable** are reserved.

## Know which schedule matches

Once you save the first profile, add **Heating schedule profile** or **Hot water schedule profile** to your dashboard. Choosing a saved name in that select entity **applies it immediately**. Use the scheduler when you want to review the change first.

| State | Meaning |
| --- | --- |
| A saved name | The observed routine matches that profile. A hold or pause can still override the routine. |
| Custom | No saved profile matches. Save the current routine if you want to return to it later. Custom cannot restore an earlier unsaved routine. |
| Unknown | Home Assistant cannot yet establish a match, for example after a failed read. |
| Unavailable | Check the device connection and whether any profiles remain for that target. |

An edit in the official app can change the match to another saved name or to **Custom**. It never edits the saved copy. Opening the schedule requests fresh data. With saved profiles, background matching is checked every minute. A valid observation less than 90 seconds old is reused; heating normally uses the existing schedule-mode poll, and hot water is typically read about every two minutes. A match expires to **Unknown** after 180 seconds without confirmation. Connectivity problems, a busy target or cloud rate limits can delay a new observation, but cannot keep an expired match valid. The editor may need a reload to show external changes.

Two names can represent identical schedules, for example just after duplication. When several match, the integration prefers the last name you applied while that match remains current in this session. Otherwise it shows the first match in alphabetical order, ignoring case. A restart may change the displayed name in a tie without changing the thermostat.

## Apply from a Home Assistant automation

Choose **Apply schedule profile** in the visual action picker. Target one specific Resideo climate or water heater entity and enter a saved name for that target. For several devices, add one action per target. Each action checks the current schedule independently. Earlier devices can already have changed if a later action fails.

Use the heating example in the [Issue #18 section](#issue-18--ability-to-automate-the-schedule) above.

For hot water, save the profile on the hot-water card first and target the corresponding water heater.

```yaml
action: resideo_native.apply_schedule_profile
target:
  entity_id: water_heater.hall_hot_water
data:
  profile: Weekend
```

The action reads the live schedule, checks compatibility and skips the write when the requested routine already matches. Otherwise it sends the change and checks the cloud response. No revision input is needed. If you request a response, look under the target entity ID for `write_skipped`. If the cloud substitutes defaults or returns unfamiliar settings, the result can remain unconfirmed. An error during verification can mean the write reached Resideo. Reload the schedule and inspect the app before retrying.

### Weather example in the visual editor

Create two automations under **Settings → Automations & scenes**. In each, choose a **Numeric state** trigger, the outdoor temperature sensor and a duration of 30 minutes. Use the same thermostat target in both actions.

| Trigger for a sensor reporting °C | Apply schedule profile |
| --- | --- |
| Below 2 for 30 continuous minutes | Cold weather |
| Above 7 for 30 continuous minutes | Mild weather |

From 2 through 7 °C inclusive, neither automation acts. For a sensor reporting °F, use 35.6 and 44.6 instead. The gap avoids switching repeatedly near one threshold. A numeric-state trigger requires entering its range. It will not immediately apply a profile just because the sensor is already there when you enable the automation. Home Assistant restarts or automation reloads reset pending duration timers.

If you also use **Holiday**, consider a condition such as a holiday helper being off. Otherwise the next qualifying weather change can replace that schedule.

### Equivalent single automation in YAML

Paste this into the YAML editor for **one automation**. Replace both example entity IDs and save the two named profiles first. Use either this version or the two visual automations to avoid duplicate calls.

```yaml
alias: Choose a heating schedule by outdoor temperature
triggers:
  - trigger: numeric_state
    entity_id: sensor.outdoor_temperature
    below: 2
    for: "00:30:00"
    id: cold
  - trigger: numeric_state
    entity_id: sensor.outdoor_temperature
    above: 7
    for: "00:30:00"
    id: mild
actions:
  - choose:
      - conditions:
          - condition: trigger
            id: cold
        sequence:
          - action: resideo_native.apply_schedule_profile
            target:
              entity_id: climate.hall_thermostat
            data:
              profile: Cold weather
      - conditions:
          - condition: trigger
            id: mild
        sequence:
          - action: resideo_native.apply_schedule_profile
            target:
              entity_id: climate.hall_thermostat
            data:
              profile: Mild weather
mode: single
```

Use **Developer Tools → Actions** to test an individual application. Running only the actions of this example manually supplies no temperature trigger ID, so neither branch is selected.

## What a profile can change

- **North American T6 Pro** profiles retain both targets, named slots, disabled periods and existing period options. You can save the first draft locally before applying it. The editor shows the changes for the selected thermostat. Applying an initial profile creates a Timed routine. For first-time creation, a saved profile must contain Wake, Away, Home and Sleep for every day. Inactive slots count. An older partial profile can still apply to an existing compatible week. Any new or reactivated period must follow the thermostat's current time increment. Each property has its own profile list, even for identical models. See the [T6 Pro guide](SCHEDULES.md#north-american-t6-pro).
- **Timed EMEA heating** uses the same supported heating-only devices as the [schedule editor](SCHEDULES.md). The profile captures the week, native temperature precision and associated period settings such as fan and room priority. Applying it can restore those saved choices over later edits in the app. A new period might have no associated settings.
- **Geofencing** profiles work while Geofencing is the current type. Review Home, Away and optional Sleep, especially when restoring a profile without Sleep. Unsupported legacy rules can restrict edits. Phone registration and location permissions stay in the official app.
- **Mode changes** require the regular scheduler's separate confirmation. Applying a Timed profile during Geofencing or a Geofencing profile during Timed fails. If EMEA heating has no compatible routine yet, set one up in the scheduler first. A profile match describes schedule content. Check scheduling status and holds separately.
- **Hot water** has its own profiles and the usual repeating-week validation. Check both ends of overnight windows, especially Sunday into Monday. An empty week can remove the entire routine. Hot-water operating modes and boost have separate controls.

The integration sends the active routine only, as the regular scheduler does. If Resideo previously showed an inactive routine, verification checks that it is still present and unchanged. A missing or changed inactive routine leaves the write unconfirmed. Check the app before retrying. Home Assistant cannot verify a routine the cloud never exposes. Keep a copy before testing.

The integration checks known target identity on application. If the thermostat, zone or units change, reload and create a compatible profile. If the app changes while you are reviewing, reload before confirming. An automation intentionally applies a whole profile against the latest compatible routine, so it can replace recent manual edits.

## Storage and recovery

Home Assistant stores profiles locally with the integration entry. Keep that entry when upgrading or reloading. Include Home Assistant configuration and its storage in your backups. **Removing the integration entry deletes its saved profiles.** Another Home Assistant instance signed into the same cloud account does not automatically receive those names.

The existing timed JSON export remains useful for portable schedule data. It does not export the profile collection. Keep a Home Assistant backup if you need to restore all names and device-specific settings together.

## Offline grace period

Since v0.5.1, the [optional grace period](OFFLINE_GRACE.md) can retain a climate or hot-water display state during a transient outage. It does not authorize applying a saved profile or editing a schedule on stale data. Wait for a fresh observation; do not automatically replay an uncertain write.

In v0.5.2b1 a temporarily missing/incomplete device observation can retain the climate or DHW display, but does not permit schedule/profile edits or commands. The scheduler continues to use live target information. See [offline-grace diagnostics](OFFLINE_GRACE.md).
