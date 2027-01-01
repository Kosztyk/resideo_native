# Schedule editor — Resideo Native 0.5.4

For a one-off target on a heating-only T6R, use [Boost heating or Temporary hold](HEATING_BOOST.md). Both use the active timed schedule and leave the weekly routine intact.

## North American T6 Pro

The [issue #21 reporter](https://github.com/Kosztyk/resideo_native/issues/21) confirmed scheduling on four T6 Pro thermostats and saved a local profile. They changed one scheduled temperature on one thermostat and restored it, verifying both changes in the Resideo app. The other three thermostats were unaffected. Applying a saved profile to a thermostat has been tested in simulations.

A legacy Jasper thermostat reporting both Heat and Cool can open its schedule regardless of which HVAC mode is currently selected. The integration checks the cloud routine before allowing edits. Devices with the same name show their local Home Assistant entity IDs for easier identification.

- Choose **Heating and cooling** in `/resideo-schedules`. Compare the displayed times and both temperatures with the app. Each property uses the thermostat's own local clock.
- Edit **Wake**, **Away**, **Home** or **Sleep**. Each name occurs at most once per day. Set the heat and cool targets within the device limits, with cooling above heating by at least the reported minimum difference. A conflicting pair must be corrected before saving.
- Remove a period to disable it. Add that name to enable it again. Inactive slots may share start times with active ones. At least one period must remain active in the week. Use the Resideo app to delete a whole schedule.
- New, moved and reactivated slots must use the thermostat's time increment. Existing active periods can keep their original time. Celsius fields use half-degree steps. Automatic changeover devices need a reported minimum gap between heating and cooling before edits are allowed.
- If the service explicitly reports no schedule, **Create timed schedule** can start from the location's weekday and weekend defaults. Review these as suggestions. If no complete template is available, supply all four named slots on each day for the first save. Copy a day to repeat it.
- **Save as profile** stores the routine locally. **Review & apply** writes the profile to that one thermostat. Export a backup before experimenting. A heat/cool backup has kind `heat_cool` and cannot be mixed with a heating-only backup.
- Geofencing, switching schedule type and schedule on/off on these devices remain in the official app. An unsupported or ambiguous routine stays read-only. Check the message in the editor.

### How the integration saves changes

The existing `get_heating_schedule` and `set_heating_schedule` actions also serve these thermostats. Read first and use the fresh revision from the same entity. Each submitted day replaces the list of **active** periods on that day. Include every period you want to keep active. The response supplies `temperature_unit`, `temperature_limits`, `cool_temperature_limits`, `minimum_setpoint_gap`, `time_step_minutes` and `period_types`. A single Fahrenheit period looks like this.

```json
{"time":"06:30:00","period_type":"Wake","temperature":68,"cool_temperature":75}
```

The implementation follows the Jasper paths in Resideo for Android 6.21.2. The editor reads the device schedule through v4. For a new routine it reads the location's v2 default templates, using the reported increment with the app's 15-minute fallback. The app associates 10 minutes with EMEA. A contradictory subtype and increment block the dual-mode writer. An existing timed routine must identify the NA subtype and include all seven days.

The v3 location request contains one target device ID, `scheduleType` set to `Timed`, `scheduleSubType` set to `NA`, and the reviewed week. Named slots carry `startTime`, `heatSetPoint`, `coolSetPoint`, `periodType` and `isCancelled`. The integration preserves the original temperatures of unchanged slots, checks the revision again before writing and compares subsequent reads with the requested week. It keeps existing Home Assistant protections against stale data and uncertain delivery.

## Named profiles

**Save as profile** stores a named copy in Home Assistant for this target. Save the current routine before trying a different week. Review and apply a saved copy from the editor, or choose a profile in the device's select entity for immediate application. Heating profiles cannot switch between Timed and Geofencing. Hot water has a separate list. See [profiles and automation examples](PROFILES.md).

## Upgrade and verification

Reload open schedules after upgrading. A revision is opaque and belongs to the loaded routine and its known target. Always read a fresh revision before an automated edit. Never reuse a revision from another thermostat or hot-water zone. If the target changes, reload and review again.

When a replacement omits an earlier fan or room option, Resideo can retain it or assign a default. The integration checks for evidence of the earlier settings in the returned periods. If they still appear, the result can include `retained_settings_days` and stay unconfirmed. Check the named days in the app before retrying. Reads can be retried without automatically repeating an uncertain write.

The response-only `sleep_edit_days` describes proposed coverage for a Sleep edit. An older flat Sleep profile can lack reported weekdays. Editing it creates a daily trigger, which the review shows explicitly. An unsupported trigger can be kept unchanged while editing Home or Away, or explicitly removed.

## Save and backup behavior

A pending save may already have reached Resideo. If interrupted, check the app and reload before retrying. Explicit device or location conflicts prevent confirmation. An explicit empty disabled hot-water response is accepted only when clearing the last window under compatible conditions.

When the stored routine contains duplicate start times, download a reference copy if needed. It contains household routine data and cannot be imported as a backup. Repair the identified rows, save and reload before exporting a portable backup. Normal backups retain their existing file format.

For a Celsius display on a Fahrenheit protocol device, the editor and writer use the loaded week to recover uniquely identifiable native setpoints. Truly different hidden settings can keep apparently identical days separate.

After upgrading, hard-refresh the dashboard or reopen the companion app to load the updated editor. For thermostat operating hours, see [Heating and cooling runtime](RUNTIME.md).

## Choose a device

Open **Resideo schedules** from the optional sidebar or go to `/resideo-schedules`. The cards show Resideo entities from this Home Assistant installation. A link containing `config_entry` limits the list to that account. The sidebar panel requires an HA administrator. A device's **Schedule editor** entity links directly to the thermostat, and a configured dashboard card opens its pinned entity. Availability and temperature update automatically for listed devices. Use **Refresh device list** after adding, removing or renaming a device in the registry.

For each eligible thermostat or hot-water zone, open the card to load the cloud routine. Offline devices are marked. The editor displays returned read-only heating periods and makes editing available only for supported routine types. A recognized empty schedule can be created or populated from a compatible backup. A failed read is shown as an error.

## Grouped days

The scheduler starts in grouped view for timed heating and hot water. A Monday, Wednesday and Friday routine can form one group even when Tuesday differs. Groups belong to one device. Each day keeps its own periods in Resideo, and opening or changing the view sends no schedule command.

- **Edit together.** Choose a group and check which days are selected before adding, changing or deleting a period. To make an exception, choose **Only** under that day and edit it. To edit one day throughout the week view, choose **Individual days**.
- **Regroup.** Days with matching settings appear together again automatically. When days rejoin, your selection stays limited to the days you were editing. Select the group heading again to edit all its days. Your selection survives a save, a reload of the same schedule and a visit to Backups. Leaving the device editor ends that selection. To keep a day different, give it a different schedule.
- **Different routines.** Use Copy when you intentionally want to replace other days. Review the destination settings before confirming. Two days with the same displayed temperatures may differ in exact values, fan settings or room priority. The editor keeps them separate when it cannot establish a match.
- **Overnight hot water.** A Sunday On at 22:00 and Monday Off at 06:00 belong to separate calendar days. Check the end day when changing a window. Validation checks the repeating week, including empty days and the Sunday boundary. Review lists days submitted and flags changes in the state at midnight, even on days with unchanged transitions.
- **Save.** Inspect each day's before and after values, then confirm once. Returning to the draft lets you adjust the selection. Timed backups still contain individual days. Geofencing and Sleep use their existing controls.

When creating a week or returning from Geofencing, **Enter individual periods manually** opens the original form. This is useful for a hot-water window spanning several days. Finish any incomplete periods before switching back to the weekly editor.

## Repairing an existing schedule

If two periods start at the same time, the editor keeps that day separate. Use the original row number, time and value to identify each entry. Move one to a free time or remove the unwanted row. Review shows which original settings will survive. If the rows look identical and you are unsure which settings to keep, check the official app before saving. A changed cloud revision requires a reload.

For a legacy hot-water routine with repeated On or Off transitions, a move can cross another transition when it repairs the affected sequence. The editor checks the full repeating week before saving. Check both ends of every affected window.

Review also flags possible changes to inherited fan or room settings after midnight, even at the same temperature. These days may be affected without any change to their own period lists.

## Edit the week

Choose a day to inspect the timeline and period list in the thermostat's local time. Each heating period sets the target until the next period. Each hot-water window has an On start and Off end. The state carries over midnight, including Sunday into Monday. A day without transitions inherits the preceding state.

- Add, edit or remove a period or window. Use the separate hour and minute selectors in browsers and the macOS companion app.
- Copy a day to other days, then review the affected days before saving. An existing day may be cleared. EMEA heating needs at least one populated weekday and one populated weekend day.
- Heating respects the thermostat's reported time increment and uses the app's 15-minute fallback when the legacy Jasper response omits it. The hot-water grid is 10 minutes, with up to three On windows and six transitions per day. Stored values remain visible when reading a routine.
- **Review** shows the proposed changes. Confirming the final save sends one write to Resideo. The integration checks the revision from a fresh read and verifies the result with subsequent reads.
- Returning with pending edits gives a choice to keep editing or discard and return. Reloading gets the stored schedule. Backups export the stored timed week. Import puts a compatible backup into the draft for review.

If a device disappears during the final check **before anything is sent**, use
**Refresh device list** when it returns. The editor checks the account, entity,
device and current cloud revision. If they still match, review the retained
draft and save it yourself. A changed revision requires a reload. The editor
never sends your draft automatically.

## Geofencing, Sleep and schedule status

These controls apply to heating-only Jasper thermostats.

From the thermostat page, open Geofencing setup to enter Home and Away temperatures. Add, edit or remove optional Sleep and set its start, end and overnight temperature. Saving Sleep in the form stages it for the profile review. A new Sleep profile applies daily. For a known existing Sleep trigger, edits preserve its active days. An unchanged Home, Away or Sleep temperature keeps the exact native value, even when the rounded Celsius display falls just outside a Fahrenheit limit. Phone location permissions and registration are managed in the Resideo app.

To switch back to Timed, use the inactive week returned by Resideo, import your backup or enter the week. Review the values and explicitly confirm a mode change. Export a timed backup before switching if you want to keep a local copy. The cloud may omit an inactive routine.

**Pause schedule** and **Resume schedule** use the native heating schedule status endpoint. The schedule type, its periods and manual holds are separate controls. A sparse routine can be paused or resumed. When status is confirmed but the routine could not be refreshed, reload before editing. The Heating schedule switch reports the observed status. DHW follows its own auto/on/off/boost controls.

## Account settings and device switches

The scheduler and the integration's native **Configure** gear expose the account refresh interval, default hold and sidebar preference. The sidebar is off by default. It remains visible while any configured account enables it. A sidebar-only change applies immediately.

On a supported thermostat, the **Heating schedule**, **Switch to Geofencing** and **Add scheduler to sidebar** switches can also be added to a dashboard. **Switch to Geofencing** opens a reviewed Geofence or Timed setup dialog. The switch reflects the observed cloud mode. Direct switch service calls provide a setup link. Automations can use `set_heating_schedule_mode` with explicit values and confirmation. The integration reads the reported mode at startup, once per minute and on schedule-action readback.

## Readback verification

After PUT, make up to five GET observations, with waits of 1, 2, 4 and 8 seconds
between retries. HTTP time is additional. **Only GET is retried.** Comparisons
use native setpoints before display rounding and check the returned schedule
format. The integration checks submitted period settings for heating and hot
water, including retained fan and priority options where present. Equivalent
clock formats, known setpoint aliases, reordered rooms and additional cloud
fields are supported. A missing or changed setting can leave a write
unconfirmed even if the displayed temperatures match.

A confirmed result has `verification_status: verified`. If still different:

- `status: readback_unconfirmed`, `write_accepted: true`;
- `verification_status: unconfirmed`, plus attempts;
- the last observed routine/status, if available;
- for period writes, `requested_days` and `mismatched_days`.

Accepted delivery is not proof that the cloud applied the intended values.
The editor shows a warning, keeps the draft and blocks another write until a
reload. Check the app first. An ignored change is not silently marked successful
or retried. A transport failure before delivery is known remains an error.

The tester's 07:05 DHW edit did not apply on 0.2.3. On 0.3.1 the 07:00 → 07:10
edit was applied and verified, while 07:05 was rejected before sending. The
tester reports the earlier immediate readback errors are gone. The week was
restored and compared to baseline. See [the report](TESTING_2026-10-27.md).

## Timed ↔ Geofence and backups

Export the loaded timed routine before changing to Geofence. Select the type,
use returned or owner-entered Home/Away temperatures, review and explicitly
confirm. Blank fields receive no guessed defaults. Supported Sleep settings use the shared create, edit and remove controls.
Phone registration and location permissions stay in the official app.

To return to Timed, use returned inactive periods if present. You can also import
the exported backup or enter your own routine. When converting from Geofencing,
the editor preserves the native settings of restored periods, even after a time
edit. New, copied and imported rows start fresh, including when their times
match inactive periods. Copy skips destinations whose times and precise
temperatures already match, so their native settings stay linked. Supply all seven day lists. Individual heating days
can be empty while retaining both day groups. Review,
confirm, save, then compare app/readback and all other devices. Check the native
On/Off setting separately. Type changes do not explicitly send hold commands.

For a T6 Pro heat/cool backup, load all seven days first. A missing day blocks export. A day with no active periods is valid. If you used v0.5.3b1 to export an incomplete week, reload the full routine and make a new backup. An older backup can represent missing days as empty days and applying it could clear those periods.

Export excludes unsaved changes and account/device IDs. Backups still reveal
household routines. Both heating and hot-water backups must name all seven days.
Use an empty list such as `"Wednesday": []` only if that day should have no
periods. A missing day stops the import and leaves the draft unchanged. This
check applies to backup files. Ordinary edits can still update selected days.

An EMEA heating backup contains times and temperatures. When restoring into an
active Timed schedule, only periods matching the destination weekday and
start time keep that thermostat’s stored fan and room priority settings.
New times start without those settings. Review shows which periods keep or
lose settings when the times differ. To carry settings to a new time, edit
the original period directly instead of replacing it through an import.

A hot-water import also matches existing transitions by weekday and clock. A new clock starts without metadata from a removed transition.

Leaving Backups or starting a newer import cancels the pending result. Save checks that the request still matches the reviewed draft. If it changed, review again.

Import validates kind, units and periods and changes only
the draft. It uses the current cloud revision. An older start time outside the
device’s current minute increments can be imported if Resideo still returns
that clock time on the same day. New or moved times must use a supported minute.

Recognized no-schedule responses can open a blank first-time draft. EMEA heating
uses all seven day lists and the day-group minimum; a new DHW routine takes all seven day lists and needs an On/Off window. Days can be empty. A GET error/404/unknown shape is not an empty routine.
First-time creation remains outside current live testing.

## Actions

For automations that select a saved routine, use [Apply schedule profile](PROFILES.md#apply-from-a-home-assistant-automation). It accepts an optional response. The scheduler uses `manage_schedule_profile` for local profile management and reviewed application.

The lower-level schedule actions below return data. In Developer Tools → Actions → YAML mode or scripts, keep `response_variable` aligned with `action`.

| Action | Target | Purpose |
| --- | --- | --- |
| `resideo_native.get_heating_schedule` | climate | Read periods, profile, native enabled status, unit and revision |
| `resideo_native.set_heating_schedule` | climate | Edit/create timed periods |
| `resideo_native.set_heating_schedule_enabled` | climate | Native schedule On/Off on heating-only Jasper thermostats |
| `resideo_native.set_heating_schedule_mode` | climate | Confirm Timed/Geofence on heating-only Jasper thermostats |
| `resideo_native.get_hot_water_schedule` | water_heater | Read DHW transitions |
| `resideo_native.set_hot_water_schedule` | water_heater | Edit/create DHW transitions |

```yaml
action: resideo_native.get_heating_schedule
target:
  entity_id: climate.replace_with_your_thermostat
response_variable: current_schedule
```

On/Off takes `enabled: true/false` and a fresh `expected_revision`.
Mode takes Timed/Geofence, `confirm_change: true` and a fresh revision.
Geofence accepts `geofence: {home_temperature: NUMBER, away_temperature: NUMBER}`.
For Timed, omit `days` to restore the stored week, or supply all seven day lists.
When converting from Geofence using either heating action, an explicit week
replaces the inactive routine. Supply `source_time` on each row whose native
settings you want to retain. A matching clock time alone does not restore them.
Heating rows take `time` and `temperature` in the thermostat’s selected unit.
The action returns the converted temperature at service precision. For example,
a native 70 °F is returned as 21.111111 °C and displayed as 21 °C in the
scheduler. When moving, copying or backing up periods, keep the returned value.
Supplying exactly 21 °C explicitly programs 69.8 °F.
Hot-water rows take `time` and `state` (`On` or `Off`). Each supplied day
replaces that day's list, so include every row to keep on that day. Omit
untouched days from a partial update.

When moving a period, include its original local start time in the optional
`source_time` field. Home Assistant carries that period's native settings
(such as fan mode and room priority) to its new time. Set `source_time: null`
for a newly inserted row, including when reusing a time freed by a move.
The original time belongs to the same day, target device and loaded revision.
Each original row can be used once. For an existing Timed schedule, callers can omit it when matching is
unambiguous. Reads and exported backups omit this write-only field.

For a day containing duplicate native times, also supply `source_index` for each retained ambiguous row. This is the **zero-based position in that day’s original returned list**, before sorting. The editor displays row numbers starting at one. The index must agree with `source_time` and the loaded revision. A portable backup omits both fields and cannot disambiguate a duplicate destination. Repair the day in the editor first. The response maps `grouping_keys`, `settings_keys` and `precision_keys` are local comparison hints and have no meaning across reads.

For a heating copy where two different native values have the same public temperature, the editor can include `temperature_source: {day: Monday, index: 0}`. The zero-based index refers to the original returned order in the revision being saved. The public temperature must match the referenced value. This copies only the exact setpoint. Destination fan and priority handling still follows the normal row rules. A null temperature source requests conversion without inheriting the original row’s exact value. Ordinary callers can omit the hint. Portable backups omit this reference and cannot distinguish two native values that collapse to the same public temperature.

For example, if the loaded Monday contains just a 06:30 and a 22:30 period,
the following action moves its morning period to 07:15, inserts a new midday
period, and keeps the evening period. Replace the entity and temperatures
with those from your own schedule.

```yaml
action: resideo_native.set_heating_schedule
target:
  entity_id: climate.replace_with_your_thermostat
data:
  expected_revision: "{{ current_schedule['climate.replace_with_your_thermostat']['revision'] }}"
  days:
    Monday:
      - {time: "07:15", temperature: 19.5, source_time: "06:30"}
      - {time: "12:00", temperature: 18, source_time: null}
      - {time: "22:30", temperature: 16}
response_variable: saved_schedule
```

List rows in increasing order with unique start times. Times accept
`HH:MM` or `HH:MM:00` from 00:00 through 23:59 on the device's supported
grid. Fetch a fresh revision before writing because the revision covers
native period metadata as well as visible times and temperatures.

See [per-device actions](ACTION_TEST_PLAN.md), [On/Off test](SCHEDULE_CONTROLS_TEST_PLAN.md)
and [Sunday/DHW retest](READBACK_RETEST.md).

## Optional dashboard editor card

For an embedded editor, register this JavaScript module resource:

```text
/resideo_native/schedule-editor.js
```

```yaml
type: custom:resideo-schedule-card
entity: climate.replace_with_your_thermostat
```

The normal Schedule editor entity needs no manual resource entry.

## Protocol evidence and scope

Legacy schedule routes traced in Resideo Smart Home Android **6.21.1** and checked against **6.21.2**:

| Operation | Method/path | Symbols |
| --- | --- | --- |
| Heating read | GET `api/v4/locations/{location}/devices/{parent}/Schedule` | `ef/c.h0`, `Be/b` |
| Timed/Geofence write | PUT `api/v3/locations/{location}/ThermostatSchedule` | `ef/c.A0`, `y9/p.g/f`, `Y9/a.b` |
| Native heating On/Off | PUT `api/v2/locations/{location}/Schedule/Status` | `base/h.putScheduleOnOffSettings` → `ef/c.y0`; `y9/u.w`, `U9/c` |
| DHW read/write | GET/PUT `api/v3/locations/{location}/devices/{parent}/dhw/schedule` | `Ce/c.Y/K0`, `F9/a.h` |

On/Off uses `DeviceIds: [one selected parent]` and `ScheduleStatus`.
The app's OFF/ON enum serializes the wire values Pause/Resume; those are
schedule-status values, not hold commands. Gson also serializes its unannotated
integer location field as `a`; this build preserves that request shape.
Read state is the root thermostat `scheduleStatus` in locations data.

DHW `O9/d.onClick` calls `wo/m.l4(10)` for both pickers. `l4` builds
selectable minute values with that increment. This is the basis for the DHW grid.

EMEA PUT periods exclude `periodType`/`isCancelled`, as established by earlier
live server errors and successful corrections. One selected parent is addressed.
The separate North American Jasper writer retains both fields and both temperature targets. Partner schedules, other device families and phone setup remain outside this editor.
See [VALIDATION.md](../VALIDATION.md).

## Optional offline grace period (v0.5.1)

The scheduler's Integration settings also exposes the offline grace period. A cached thermostat or hot-water state can remain visible in HA, but the scheduler disables opening or editing stale targets. Wait for a fresh online account update and reload the routine before saving. Sidebar-only option saves preserve the configured grace period. See [offline-grace behavior and testing](OFFLINE_GRACE.md).

In v0.5.2b1 a temporarily missing/incomplete device observation can retain the climate or DHW display, but does not permit schedule/profile edits or commands. The scheduler continues to use live target information. See [offline-grace diagnostics](OFFLINE_GRACE.md).

### Legacy hot-water identity compatibility (v0.5.2b3)

The DHW routine is scoped by the live parent thermostat and nested DHW zone, not by a required shared-schedule assignment list. For a recognized timed DHW response, optional empty/blank/zero assignment metadata is treated as unassigned; an internal identifier alias must match independently known parent or zone evidence. Other non-default identifier mismatches and malformed metadata retain the existing checks. Heating schedule validation, raw revisions, write payloads and cloud readback rules are unchanged. This restores legacy response compatibility without removing live target validation.

### Optional hot-water identity diagnostics (v0.5.2b4)

Enable the optional diagnostics in Integration settings to investigate rejected DHW reads. Disabled by default; enabling or disabling reloads the account and clears the session history. The reporter confirmed a reversible edit in the official app on b7. In b8, conflicting rows cannot verify a schedule status change. See [DHW identity diagnostics](DHW_IDENTITY_DIAGNOSTICS.md).
