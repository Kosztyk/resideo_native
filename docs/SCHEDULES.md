# Schedule editor — Resideo Native 0.4.1

After upgrading, hard-refresh the dashboard or reopen the companion app to load the updated editor. For thermostat operating hours, see [Heating and cooling runtime](RUNTIME.md).

## Choose a device

Open **Resideo schedules** from the optional sidebar or go to `/resideo-schedules`. The cards show Resideo entities from this Home Assistant installation. A link containing `config_entry` limits the list to that account. The sidebar panel requires an HA administrator. A device's **Schedule editor** entity links directly to the thermostat, and a configured dashboard card opens its pinned entity. Availability and temperature update automatically for listed devices. Use **Refresh device list** after adding, removing or renaming a device in the registry.

For each eligible thermostat or hot-water zone, open the card to load the cloud routine. Offline devices are marked. The editor displays returned read-only heating periods and makes editing available only for supported routine types. A recognized empty schedule can be created or populated from a compatible backup. A failed read is shown as an error.

## Edit the week

Choose a day to inspect the timeline and period list in the thermostat's local time. Each heating period sets the target until the next period. Each hot-water window has an On start and Off end. The state carries over midnight, including Sunday into Monday. A day without transitions inherits the preceding state.

- Add, edit or remove a period or window. Use the separate hour and minute selectors in browsers and the macOS companion app.
- Copy a day to other days, then review the affected days before saving. An existing day may be cleared. Heating needs at least one populated weekday and one populated weekend day.
- Heating respects the thermostat's reported time increment and uses the app's 15-minute fallback when the legacy Jasper response omits it. The hot-water grid is 10 minutes, with up to three On windows and six transitions per day. Stored values remain visible when reading a routine.
- **Review** shows the proposed changes. Confirming the final save sends one write to Resideo. The integration checks the revision from a fresh read and verifies the result with subsequent reads.
- Returning with pending edits gives a choice to keep editing or discard and return. Reloading gets the stored schedule. Backups export the stored timed week. Import puts a compatible backup into the draft for review.

If a device disappears during the final check **before anything is sent**, use
**Refresh device list** when it returns. The editor checks the account, entity,
device and current cloud revision. If they still match, review the retained
draft and save it yourself. A changed revision requires a reload. The editor
never sends your draft automatically.

## Geofencing, Sleep and schedule status

From the thermostat page, open Geofencing setup to enter Home and Away temperatures. Add, edit or remove optional Sleep and set its start, end and overnight temperature. Saving Sleep in the form stages it for the profile review. A new Sleep profile applies daily. For a known existing Sleep trigger, edits preserve its active days. An unchanged Home, Away or Sleep temperature keeps the exact native value, even when the rounded Celsius display falls just outside a Fahrenheit limit. Phone location permissions and registration are managed in the Resideo app.

To switch back to Timed, use the inactive week returned by Resideo, import your backup or enter the week. Review the values and explicitly confirm a mode change. Export a timed backup before switching if you want to keep a local copy. The cloud may omit an inactive routine.

**Pause schedule** and **Resume schedule** use the native heating schedule status endpoint. The schedule type, its periods and manual holds are separate controls. A sparse routine can be paused or resumed. When status is confirmed but the routine could not be refreshed, reload before editing. The Heating schedule switch reports the observed status. DHW follows its own auto/on/off/boost controls.

## Account settings and device switches

The scheduler and the integration's native **Configure** gear expose the account refresh interval, default hold and sidebar preference. The sidebar is off by default. It remains visible while any configured account enables it. A sidebar-only change applies immediately.

On a supported thermostat, the **Heating schedule**, **Switch to Geofencing** and **Add scheduler to sidebar** switches can also be added to a dashboard. **Switch to Geofencing** opens a reviewed Geofence or Timed setup dialog. The switch reflects the observed cloud mode. Direct switch service calls provide a setup link. Automations can use `set_heating_schedule_mode` with explicit values and confirmation. The integration reads the reported mode at startup, once per minute and on schedule-action readback.

## Readback verification

After PUT, make up to five GET observations, with waits of 1, 2, 4 and 8 seconds
between retries. HTTP time is additional. **Only GET is retried.** Comparisons
allow equivalent time formats, reordered periods and normal temperature
conversion precision. For heating, the integration also checks any fan, room
priority and system switch settings sent with a Timed or Geofence period.
A missing or changed setting can leave a write unconfirmed even if the visible
temperatures match. Room selection order and extra cloud fields can differ.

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
confirm. Blank fields receive no guessed defaults. Returned sleep settings are editable with the shared create/edit/remove controls.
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

Export excludes unsaved changes and account/device IDs. Backups still reveal
household routines. Both heating and hot-water backups must name all seven days.
Use an empty list such as `"Wednesday": []` only if that day should have no
periods. A missing day stops the import and leaves the draft unchanged. This
check applies to backup files. Ordinary edits can still update selected days.

Import validates kind, units and periods and changes only
the draft. It uses the current cloud revision. An older start time outside the
device’s current minute increments can be imported if Resideo still returns
that clock time on the same day. New or moved times must use a supported minute.

Recognized no-schedule responses can open a blank first-time draft. Heating
uses all seven day lists and the day-group minimum; a new DHW routine takes all seven day lists and needs an On/Off window. Days can be empty. A GET error/404/unknown shape is not an empty routine.
First-time creation remains outside current live testing.

## Actions

All schedule actions return data. In Developer Tools → Actions → YAML mode or
scripts, keep `response_variable` aligned with `action`.

| Action | Target | Purpose |
| --- | --- | --- |
| `resideo_native.get_heating_schedule` | climate | Read periods, profile, native enabled status, unit and revision |
| `resideo_native.set_heating_schedule` | climate | Edit/create timed periods |
| `resideo_native.set_heating_schedule_enabled` | climate | Native schedule On/Off |
| `resideo_native.set_heating_schedule_mode` | climate | Confirm Timed/Geofence |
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
It can be used once per day. For an existing Timed schedule, callers can omit it when matching is
unambiguous. Reads and exported backups omit this write-only field.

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
Supported scope is heating-only legacy Jasper/EMEA and its reported DHW zone.
Recognized NA heating routines can be viewed. Cooling and partner schedule writers, phone setup and more than six periods per day are outside this build. New On/Off and retry acceptance still need live testing.
See [VALIDATION.md](../VALIDATION.md).
