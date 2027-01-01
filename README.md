<img width="1176" height="269" alt="dark_logo@2x" src="https://github.com/user-attachments/assets/f92124ae-9edb-4260-914d-d42453e9e2c1" />

# Resideo Native for Home Assistant

Control Honeywell Home / Resideo **Lyric T6/T6R, T6 Pro** and compatible **T9/T10 (FlyCatcher)** thermostats from Home Assistant using your normal **Resideo Smart Home** account.

**No Resideo developer account, consumer key, consumer secret, SmartThings connection, or HomeKit pairing is required.**

This independent community integration connects to the legacy Resideo / Honeywell Home cloud service. Home Assistant needs internet access and an available Resideo service.

[Install](#installation) · [Update to v0.5.4](#updating) · [Quick start](START_HERE.md) · [Troubleshooting](#troubleshooting) · [Hardware verification](VALIDATION.md)

## What's new in v0.5.4

- **T6R temporary holds and heating boosts.** On a heating-only Jasper thermostat in Heat mode with an active Timed schedule, choose **Temporary hold** to keep the target until the next period. Use **Boost heating** to set a temperature and duration. [See the examples below](#t6r-heating-actions).
- **Recovery from brief polling failures.** If the connection drops or a successful poll first omits a previously online thermostat, the integration can [check the account once more](docs/OFFLINE_GRACE.md#account-poll-recovery) after two seconds. Both cases share one extra read per poll. This recovery never retries a write. If overlapping reads disagree, the affected thermostat needs a fresh update before the integration can send a command or confirm a result. This also applies with grace disabled.
- **Clearer diagnostics.** Search the retained Core log for [`Resideo transport failure`](docs/OFFLINE_GRACE.md#connection-warnings) to see the exception type. See [DNS troubleshooting](#dns-lookup-failures) for lookup failures. When today’s runtime is **Unknown**, check [`waiting_for_daily_report`](docs/RUNTIME.md#waiting-for-todays-report). Missing readings stay out of statistics until Resideo supplies a value.

[Release notes](RELEASE_NOTES_0.5.4.md) · [Version history](CHANGELOG.md)

## Find controls and entities

Open **Settings → Devices & services → Resideo Native** and select the thermostat under **Devices**. Use **Developer Tools → States** to inspect its `climate` entity and **Developer Tools → Actions** to try an action. Available controls depend on the model and the capabilities reported by Resideo.

| Task | Where to look |
| --- | --- |
| [Set a hold or resume a schedule](#using-the-thermostat) | Climate entity → Preset, or `climate.set_preset_mode` |
| [Start or cancel a T6R boost](docs/HEATING_BOOST.md) | `resideo_native.boost_heating` to start, **Follow schedule** to cancel |
| [Change fan mode](docs/FAN_CONTROL.md) | Climate entity → Fan mode, or `climate.set_fan_mode`. Check `fan_modes` for available options. |
| [Select a room or follow occupied rooms](#wireless-room-sensors-and-room-priority) | **Room priority** on the thermostat device. Paired room sensors appear as separate devices. |
| [Edit a weekly schedule](#schedule-entities-and-editor) | **Schedule editor** or **Resideo schedules** at `/resideo-schedules` |
| [Apply a saved profile](#schedule-profiles-and-home-assistant-automations) | **Heating schedule profile**, **Hot water schedule profile** or `resideo_native.apply_schedule_profile` |
| [Control domestic hot water](#domestic-hot-water-jasper--t6r) | The thermostat’s separate `water_heater` entity when supported |
| [View runtime and charts](docs/RUNTIME.md) | Heating and cooling runtime sensors on the thermostat device |

### T6R heating actions

To request 22 °C for one hour, select **Boost heating** in **Developer Tools → Actions**. Replace the entity ID with your heating-only Jasper thermostat and use its display unit.

```yaml
action: resideo_native.boost_heating
target:
  entity_id: climate.resideo_thermostat
data:
  temperature: 22
  duration: 60
```

Check `boost_time_step_minutes` on the climate entity. With 10-minute steps, a request at 21:51 ends at 22:50 by default. Add `rounding: next` under `data` to end it at 23:00. Choose **Follow schedule** (`preset_mode: none`) to cancel early. See [timing limits, cancellation YAML and confirmation checks](docs/HEATING_BOOST.md).

The [T6R reporter for issue #24](https://github.com/Kosztyk/resideo_native/issues/24#issuecomment-8292047921) confirmed a 60-minute request and cancellation on v0.5.4b7. Automated tests cover the 10-minute rounding cases. The report did not cover a 10-minute boost on that build.

## Compatibility

| Device or service | Support |
| --- | --- |
| Honeywell Home Lyric T6 Pro (internally `Jasper`), firmware `6.0.1.50` | Maintainer reports successful physical operation of mode, setpoint and hold commands |
| North American T6 Pro, legacy Jasper with Heat and Cool | Supports [timed schedules and profiles](docs/SCHEDULES.md#north-american-t6-pro). The [reporter](https://github.com/Kosztyk/resideo_native/issues/21) verified scheduling on four thermostats, saving a local profile and a reversible edit on one unit. Applying a saved profile has been tested in simulations. |
| Honeywell Home Lyric T6R `T6H700RW4011` (internally `Jasper`), firmware `6.0.1.50`, UK/EMEA | Requester confirms heating/DHW schedule reads, edits, deletion/restoration, DHW boost and real HVAC Off on HA OS 2026.10.4; see [testing evidence](docs/TESTING_2026-10-27.md) |
| Other European Lyric T6 / T6R variants on the legacy Resideo Smart Home backend | Discovered/supported by code; device/firmware write behavior requires separate verification |
| Honeywell Home T9/T10 family reported by the legacy cloud as `FlyCatcher` | Wireless Smart Room Sensor entities and room priority when reported by the cloud. Room support was tested in [issue #9](https://github.com/Kosztyk/resideo_native/issues/9). Users confirmed [T9 fan synchronization](https://github.com/Kosztyk/resideo_native/issues/16) and [T10 fan automations](https://github.com/Kosztyk/resideo_native/issues/23#issuecomment-8199810866). See [model scope](docs/ROOM_SENSORS.md#supported-devices) and [fan behavior](docs/FAN_CONTROL.md). |
| Other thermostats using the same legacy API | May work; not individually verified |
| First Alert / Auth0 / Titan-only accounts or devices | Not supported |
| Total Connect Comfort or Total Connect security systems | Not supported |

The integration is based on the protocol used by Resideo Smart Home Android **6.21.1**, with FlyCatcher room support and the scheduler also checked against **6.21.2**. An Android phone is not required for setup.

## Features

- One `climate` entity per supported thermostat.
- [Cloud runtime reports and daily charts](docs/RUNTIME.md) for eligible thermostats, with German sensor names available.
- [Jasper and compatible FlyCatcher fan controls](docs/FAN_CONTROL.md) for advertised modes (`auto`, `on`, `diffuse`). An optional read-only **Fan running** sensor appears when the device reports motor activity.
- Jasper/T6R domestic hot water: reported on/off state, follow schedule, always on/off, and 30/60/90-minute boost controls when a nested `dhwZone` is present.
- Bounded follow-up reads after hot-water commands, stopping when a fresh cloud response confirms the requested mode.
- Current temperature, target temperature, and device-reported temperature limits.
- Celsius/Fahrenheit handling, including the Jasper/T6 API conversion corrected in version 0.1.2.
- Heating, cooling, off, and automatic heat/cool modes when reported by the device. Heating-only models are not given cooling controls.
- Heating/cooling activity when the reported operating status can be interpreted.
- Report `EquipmentOff` as HVAC Idle while Heat/Cool mode is still enabled (v0.3.3).
- Indoor humidity when the device exposes a valid, enabled reading.
- FlyCatcher wireless room temperature, humidity, motion, occupancy and sensor diagnostics when available.
- FlyCatcher Room priority with individual or multiple rooms, All rooms, and Follow Me.
- **Follow schedule**, **Temporary hold**, and **Permanent hold** presets.
- [Boost heating](docs/HEATING_BOOST.md) with a target and duration on heating-only Jasper thermostats running a timed schedule.
- Shared account polling, automatic discovery of newly returned thermostats, and unavailable status for offline devices.
- Automatic token refresh and reauthentication support.
- English and Romanian setup text, plus light/dark brand icons and logos.
- Read and edit supported heating, dual heat/cool and hot-water schedules through actions or the visual editor, with backups, revision checks and bounded readback.
- Visible schedule On/Off, Geofencing setup and optional sidebar controls on supported thermostat devices.

## Wireless room sensors and room priority

On compatible FlyCatcher thermostats, paired wireless sensors appear as Home Assistant
devices linked to the thermostat. Each exposes the measurements and diagnostics
the cloud provides for that accessory. Existing measurement entities can show
**Unknown** when the cloud omits a reading. Manage pairing, naming and room
assignments in the Resideo app.

Use the thermostat’s **Room priority** selector to choose one or more rooms,
**All rooms**, or **Follow Me**, which the Resideo app calls **Active Rooms**.
Changing the priority while the normal schedule is running can start a temporary
hold. **Follow schedule** in the thermostat’s presets restores the rooms set
for the current schedule period.

See the [room sensor and priority guide](docs/ROOM_SENSORS.md) for available
entities, supported models, hold behavior and testing evidence.

## HVAC activity and Idle state (0.3.3)

The configured thermostat mode and the current equipment action are different:
`Heat` means heating is enabled; `Heating` means the equipment is actively heating;
`Idle` means the configured system is not currently requesting heat.

As of **0.3.3**, the integration recognizes Resideo's `operationStatus.mode`
value `EquipmentOff`, displaying `Idle` in Home Assistant when Heat/Cool mode is
enabled. The thermostat's configured **Off** mode remains displayed as `Off`.
Unknown or missing equipment statuses stay unknown rather than being estimated
by comparing room temperature with the setpoint. This is important for T6
cycling/TPI control.

The fix was identified from real v0.3.2 Jasper/T6 diagnostics showing
`mode: Heat` and `operation_status: EquipmentOff`. A successful v0.3.3
post-install hardware retest has not yet been reported. This is a Home Assistant
status presentation change, not a modification to the physical thermostat display,
boiler operation, cloud commands, schedules, or network traffic.

See [v0.3.3 release notes](RELEASE_NOTES_0.3.3.md) and the
[HVAC activity explanation](docs/HVAC_IDLE_STATUS_v0.3.3.md).

## Command readback (0.3.2)

Resideo can accept a hot-water command before its account response shows the
new mode. After the immediate refresh, the integration waits 5 seconds before
reading again, then 10 seconds, then 15 seconds if still needed. With short
requests these reads occur roughly 5, 15 and 30 seconds after the immediate
read. The loop stops as soon as a successful fresh response confirms a known
mode on an online zone. It repeats GETs only; the command is sent once.

Jasper [timed heating holds and boosts](docs/HEATING_BOOST.md) require fresh confirmation of the target, hold status and expiry. Other Jasper heating commands retain their single immediate refresh. FlyCatcher mode, temperature and preset actions use [separate confirmation checks](docs/FLYCATCHER_HOLD.md). The configured account
poll interval and the once-per-minute schedule-mode reads remain unchanged.
An accepted newer command replaces verification for that hot-water zone only;
another zone's commands do not cancel it. A normal poll can also provide the
confirmation and avoid an extra GET. Each hot-water command adds at most three
follow-up account reads; account unload cancels pending verification.

Failed or pre-command responses cannot confirm success. Rate limiting and
reauthentication stop follow-up reads, leaving the existing client cooldown
and reauthentication flows in charge. Ordinary transient failures still use
the bounded remaining GET attempts. No optimistic state is published. If the
cloud never confirms, the last reported state remains and normal polling
continues. This change addresses delayed post-command updates; it does not
change the integration's availability policy after a failed poll.

Based on [Alex-ley-scrub's contribution, PR #6](https://github.com/Kosztyk/resideo_native/pull/6),
with fresh-response checks, per-zone cancellation and lifecycle regressions.
See [release notes](RELEASE_NOTES_0.3.2.md) and [validation](VALIDATION.md).

## Schedule entities and editor

Open **Settings → Devices & services → Resideo Native → your thermostat**.

| Entity | Purpose |
| --- | --- |
| **Heating schedule** (`switch`) | Native schedule On/Off for heating-only Jasper thermostats, independent of manual holds |
| **Switch to Geofencing** (`switch`) | Opens Geofencing or timed setup on heating-only Jasper thermostats |
| **Add scheduler to sidebar** (`switch`) | Optional shared shortcut, Off by default; saved per account |
| **Schedule editor** (`sensor`) | Opens the full schedule page for this thermostat |
| **Heating schedule profile** or **Hot water schedule profile** (`select`) | Appears after the first saved profile for the target. Choosing a saved name immediately applies the routine. See the [profile guide](docs/PROFILES.md). |

For a [North American T6 Pro](docs/SCHEDULES.md#north-american-t6-pro) with heating and cooling, select **Open schedule** on the **Heating and cooling** card. If you have several properties, use **Show entity IDs** to check the thermostat before saving. Choose **Save as profile** for a local copy.

The picker reads the Resideo entities in the Home Assistant registry. An account-scoped link limits discovery to that config entry. Eligible heating devices and hot-water zones open their own schedules. A recognized read-only heating schedule shows its reported periods.

On heating-only Jasper devices, **Switch to Geofencing** opens setup over the current HA page. Enter Home and Away temperatures, optionally set Sleep, then review and confirm the change. To return to Timed, use the stored week, a saved backup or your own periods. Opening the form, editing a draft and cancelling it send no schedule write. Heating schedule On/Off uses its own native action.

Sleep supports overnight start and end times. New Sleep settings apply daily. Editing a returned Sleep profile with known day coverage keeps that coverage. Phone registration and location permissions belong to the Resideo app. [Sleep protocol](docs/SLEEP_PROTOCOL.md)

After updating, restart HA and refresh the browser. Periods and Sleep use separate hour and minute selectors, including in the macOS companion app. Sidebar visibility is saved per Resideo account. The optional dashboard resource can use the stable path `/resideo_native/schedule-editor.js`.

Mode is read at startup and once per minute for each supported thermostat, as
well as after schedule action readback. Phone registration/location permissions
remain in the official app. Direct switch services have no interactive browser;
they provide a setup link and leave the cloud mode unchanged. Automations can
use `set_heating_schedule_mode` with explicit values, revision and confirmation.

Existing heating/DHW period editing, backups, revision checks and bounded GET
readback are retained. No PUT is automatically replayed. DHW times follow the
app's 10-minute grid. EMEA heating period edits retain a populated weekday and weekend
day. North American heat/cool routines keep at least one active period in the week. Use the official app to pause, resume or change scheduling mode on these dual-mode thermostats.

See [editor guide](docs/SCHEDULES.md), [switch and sleep tests](docs/MODE_SWITCH_TEST_PLAN.md),
[sleep protocol](docs/SLEEP_PROTOCOL.md), and [validation](VALIDATION.md).
The requester verified heating/DHW schedule actions on 0.3.1 and the maintainer
reports successful Geofencing use. The requester's visual-editor/popup and
Geofencing/sleep paths were not tested; specific live sleep acceptance remains
unconfirmed. See [the evidence matrix](docs/TESTING_2026-10-27.md).

## Schedule profiles and Home Assistant automations

### Issue #18 — Ability to automate the schedule

**Implemented in v0.5.0.** [Issue #18](https://github.com/Kosztyk/resideo_native/issues/18) requests the ability to automatically change a heating schedule according to outdoor temperature, helping users optimize heat pump efficiency.

The new implementation directly addresses this request through:

- Named heating and hot-water schedule profiles.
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

See the [complete profile guide](docs/PROFILES.md#weather-example-in-the-visual-editor) for outdoor-temperature triggers and a complete automation.

### Create and manage schedule profiles

Open **Resideo schedules** from the sidebar (enable the optional shortcut if needed), or open the thermostat's **Schedule editor** entity. Select a supported thermostat or hot-water zone. Save the original routine using **Save as profile** before making changes.

| Example profile | Intended use |
| --- | --- |
| Normal | Your usual schedule and a known return point |
| Cold weather | A different routine for low outdoor temperatures |
| Mild weather | A different routine for warmer conditions |
| Holiday | A separately saved absence routine |
| Weekend | An alternative compatible weekly routine |

Use **Duplicate**, **Edit**, **Rename** and **Delete** to manage local copies. Saving or editing a profile does not program the thermostat. Select **Review & apply** in the scheduler to review a proposed cloud change before confirming. The **Heating schedule profile** or **Hot water schedule profile** select entity appears after saving the first profile for its target; selecting a name there applies the routine immediately.

The selector reports a matching profile name, **Custom** for an unmatched routine, or **Unknown** if the match cannot be verified. An observation older than 180 seconds is not treated as a confirmed match. A match describes the stored routine, not whether a manual hold or pause is active.

### Apply a profile using the visual automation editor

1. Save the named profiles in the scheduler first.
2. Go to **Settings → Automations & scenes**, create an automation and select a trigger (time, outdoor temperature, presence or a helper).
3. Add the **Apply schedule profile** action under Resideo Native. Target exactly one Resideo climate or water heater entity and enter the saved profile name.
4. Save the automation. Test the action on a suitable routine before relying on unattended changes. Use separate actions for multiple devices.

The equivalent YAML action is shown in the [Issue #18 example](#issue-18--ability-to-automate-the-schedule) above.

Replace the example entity ID with your actual thermostat. The action fetches the latest cloud routine, validates the profile and target, skips an identical write, applies a compatible routine and verifies the result. It does not silently convert between Timed and Geofencing. Applying a profile can replace the **whole active routine**, including stored fan or room settings. Check the official app before retrying an unconfirmed write.

### Example: weather-based profile switching

| Outdoor temperature trigger (°C) | Duration | Apply profile |
| --- | --- | --- |
| Below 2°C | 30 continuous minutes | Cold weather |
| Above 7°C | 30 continuous minutes | Mild weather |
| 2–7°C inclusive | — | Keep current routine |

Use a gap between thresholds and a duration to avoid repeated changes. These are illustrative thresholds, not a heating recommendation. Add a holiday or manual-override condition if needed. Numeric-state triggers fire on entering a range; they do not automatically apply a profile when an automation is enabled inside that range. See the [complete YAML and visual editor example](docs/PROFILES.md#weather-example-in-the-visual-editor), including restart behavior and a hot-water action example.

**Keep your configuration entry:** profiles are stored locally in Home Assistant and survive ordinary reloads and upgrades. Removing the integration entry deletes them. Include the Home Assistant configuration and storage in backups. A portable timed schedule JSON backup is not a backup of the entire profile collection.

## Domestic hot water (Jasper / T6R)

Version **0.1.8** adds support for the nested `dhwZone` returned by the legacy
`api/v4/locations` response, as requested in issue #2. Only thermostats that
actually report this zone receive the additional entities. They are attached to
the existing thermostat device and use its shared account refresh.

- **Hot water** (`water_heater`): operating mode and control.
- **Hot water state** (`sensor`): the API's actual `dhwState` (`on` or `off`),
  including when a schedule is selected.

| Hot-water mode | Meaning |
| --- | --- |
| Follow schedule (`auto`) | Explicitly resume the existing hot-water schedule |
| Always on (`on`) | Permanent hot-water on command |
| Always off (`off`) | Permanent hot-water off command |
| Boost (`boost`) | Selecting this mode starts a 30-minute timed boost |

**Follow schedule is a mode, not an on/off reading.** For example, the water
heater can be in `auto` while the separate state sensor reports `off`. The state
sensor reports the cloud's hot-water state; it does not independently measure
whether the boiler is firing. Both entities expose `status`, `boost_duration`,
`vacation_hold_enabled`, `geo_boost_enabled`, `next_period_time`,
`schedule_day`, and `schedule_period` when the API supplies them. `boost_duration`
is the reported API field, not a locally calculated remaining-time countdown.
Unknown or vacation hold modes are not guessed; their reported status remains
visible in the attributes.

For a different boost duration, use **Developer Tools → Actions → Resideo Native:
Boost hot water**, target the hot-water entity and select **30, 60 or 90 minutes**.
The same action can be used in automations:

```yaml
action: resideo_native.boost_hot_water
target:
  entity_id: water_heater.your_thermostat_hot_water
data:
  duration: 60
```

Use your actual entity ID. **Cancel hot-water boost** sends the app's temporary
off command:

```yaml
action: resideo_native.cancel_hot_water_boost
target:
  entity_id: water_heater.your_thermostat_hot_water
```

To explicitly return to the schedule, choose **Follow schedule** in the entity,
or call:

```yaml
action: water_heater.set_operation_mode
target:
  entity_id: water_heater.your_thermostat_hot_water
data:
  operation_mode: auto
```

Turning the water-heater entity off sends **permanent off**, which is distinct
from canceling a boost. No DHW temperature reading, setpoint,
or vacation/geo-boost configuration is implemented: those measurements or
commands have not been established for this zone.

Commands were traced in the supplied Resideo Android **6.21.1** app; request
routes, JSON bodies, parent-device addressing and symbol references are in
[docs/HOT_WATER_PROTOCOL.md](docs/HOT_WATER_PROTOCOL.md). The requester confirmed DHW readings and on/off/auto against the app and
physical Jasper/T6R on HA 2026.10.4 with 0.1.8. The 0.3.1 report additionally
confirms a boost started from HA, auto/off and DHW schedule changes including
07:00 → 07:10, day clearing and restoration. Individual 30/60/90-minute durations
and explicit boost cancellation were not separately reported. Other model types
with a compatible nested zone are exposed for reading, with control disabled.
No commands are sent merely by installing this update or discovering a zone.

## Requirements

| Requirement | Details |
| --- | --- |
| Home Assistant | 2026.10.0 or newer per HACS metadata. See [validation](VALIDATION.md) for the 2026.10.2 and 2026.12.4 test environments |
| Resideo account | The account that already controls the thermostat in the official Resideo Smart Home app |
| Thermostat | Registered to that account and visible in the official app |
| Internet | Home Assistant must be able to reach Resideo's authentication and device services |
| Browser sign-in | A desktop browser; the instructions below use Google Chrome |

### Real-thermostat write verification

The maintainer verified HVAC mode changes (`set_mode`), setpoint changes (`set_temperature`) and hold commands (`set_hold`) on a physical **Honeywell Home Lyric T6 Pro** using Resideo Native. The thermostat displayed firmware **6.0.1.50**. Home Assistant listed the model as **Jasper** and left `sw_version` blank.

The [T6R field report](docs/HEATING_BOOST.md#field-results) covers timed heating holds separately. Results apply to the tested devices. See [VALIDATION.md](VALIDATION.md) for hardware coverage, automated tests and limitations.

## Installation

Already configured? Follow [Updating](#updating) to keep your account and saved profiles.

### Home Assistant Marketplace

1. In **Settings → Marketplace**, search for **Resideo Native**. If needed, choose **Add from link**, enter `https://github.com/Kosztyk/resideo_native` and select **Add**. Connect GitHub if prompted.
2. Open **Resideo Native**, install the stable release and restart Home Assistant.
3. Under **Settings → Devices & services → Add integration**, choose **Resideo Native** and sign in.

See the [Marketplace guide](https://www.home-assistant.io/integrations/marketplace/) for repository discovery and updates.

### Manual installation

1. Download and extract [resideo_native_v0.5.4_home_assistant.zip](https://github.com/Kosztyk/resideo_native/releases/download/v0.5.4/resideo_native_v0.5.4_home_assistant.zip).
2. Copy the extracted `resideo_native` folder into Home Assistant’s `custom_components` directory. If you downloaded the source ZIP, the integration is under `custom_components/resideo_native`.
3. Confirm the location of the manifest.

   ```text
   /config/custom_components/resideo_native/manifest.json
   ```

4. Restart Home Assistant.
5. Open **Settings → Devices & services → Add integration** and search for **Resideo Native**.
6. Continue with one of the sign-in methods below.

Keep the integration's complete folder, including `protocol`, `translations`, and `brand`.

### HACS custom repository

Search **HACS** for **Resideo Native**. If it appears, download the stable release and continue at step 4. Otherwise, add the repository manually.

1. Open **HACS**, then its three-dot menu → **Custom repositories**.
2. Enter `https://github.com/Kosztyk/resideo_native` and select **Integration** as the type.
3. Add the repository and download **Resideo Native**.
4. Restart Home Assistant and add the integration under **Settings → Devices & services**.

See the [HACS custom repository guide](https://www.hacs.xyz/docs/faq/custom_repositories/) for help.

## Sign-in

### Option 1: Email and password

1. Choose **Email and password**.
2. Enter the email address and password used in the official Resideo app.
3. Enter the app's two-letter country code, for example **RO** for Romania or **GB** for the United Kingdom.
4. Submit the form.

The integration uses the password for this sign-in request and does not save it. After successful setup, it stores access/refresh tokens and the country code.

If Resideo needs an additional interactive step, setup automatically continues to the browser form. This can happen even when the same credentials already work in the official app.

### Browser sign-in

Choose **Sign in in your browser**, or continue to this form when the email/password method redirects you there.

**You must copy the final app callback after signing in, not the initial HTTPS sign-in link.** Keep the Home Assistant setup form open throughout these steps.

#### A. Open the sign-in page and start recording

1. Open the **Resideo sign-in** link displayed in the current Home Assistant setup form. Use a separate desktop-browser tab and keep the Home Assistant tab open.
2. In the **Resideo sign-in tab**, open Chrome Developer Tools: press **Command + Option + J** on macOS, or **Ctrl + Shift + J** on Windows/Linux.
3. Select **Network**, choose **All** request types, and enable **Preserve log**. Do this **before signing in**. Developer Tools must stay attached to the tab where you sign in.
4. Sign in with your normal Resideo account and complete any verification or agreement prompts.
5. At the end, Chrome may report that it cannot open an application link or that no handler is registered. This is expected: the final link is intended for the native Resideo app.

#### B. Copy the final URL from Network

1. In **Network**, filter for:

   ```text
   oauth2redirect
   ```

2. Select the final request beginning with:

   ```text
   com.honeywell.acs.lyric.enterprise://oauth2redirect
   ```

   The request may be marked failed or blocked because Chrome cannot open the native app.

3. Open **Headers → General → Request URL** and copy the **entire URL**. You can also right-click the request and use **Copy → Copy URL** where available.
4. Return to the open Home Assistant form, paste it into **Complete Resideo redirect URL**, and click **Submit**.

Copy only the URL. Do not include the **Request URL** label, **Referrer policy**, surrounding quotes, or an error message. The URL can be very long; copy it completely without adding spaces or line breaks.

#### C. If the request is missing: use Console

Some browsers show the final app link only in **Console**:

1. Stay in the same Resideo tab and select **Console** in Developer Tools.
2. Find the message about failing to launch or open `com.honeywell.acs.lyric.enterprise://oauth2redirect`.
3. Copy the complete URL contained in that message, including its `state` and `code` query parameters. Exclude the surrounding message and quotes.
4. Paste that URL into Home Assistant's **Complete Resideo redirect URL** field and submit.

If neither panel contains it, repeat browser sign-in with the current setup link, opening Developer Tools and enabling **Preserve log** before submitting the login form.

Chrome's [Network panel guide](https://developer.chrome.com/docs/devtools/network) explains how to record requests and inspect their headers.

#### Which URL belongs in which place?

| URL | What to do with it |
| --- | --- |
| `https://lyricprod.b2clogin.com/.../authorize?...` | Open this link to start signing in. It is **not** the callback to paste into Home Assistant. |
| `com.honeywell.acs.lyric.enterprise://oauth2redirect/?state=...&code=...` | Copy this final URL after signing in and paste it into Home Assistant. |

Example callback shape — **the values below are placeholders**:

```text
com.honeywell.acs.lyric.enterprise://oauth2redirect/?state=EXAMPLE_STATE&code=EXAMPLE_CODE
```

A URL without the slash before `?` is also accepted:

```text
com.honeywell.acs.lyric.enterprise://oauth2redirect?state=EXAMPLE_STATE&code=EXAMPLE_CODE
```

The `code=` parameter is required. A starting sign-in link containing `code_challenge=` is not a substitute for the final callback.

#### Keep the same setup attempt

- Always use the sign-in link displayed by the **currently open** Home Assistant setup form.
- The callback contains a short-lived, single-use authorization code tied to that setup attempt.
- If setup displays a new sign-in link after a failed code exchange, sign in again using that new link.
- If Home Assistant restarts during an unfinished setup, start a new sign-in attempt.
- A locally rejected, malformed or mismatched callback does not change the current link; check that you copied the full callback from the matching attempt.
- Do not publish sign-in links, callback URLs, tokens, passwords, or authentication HAR captures in GitHub issues or logs.

After successful setup, tokens refresh automatically. You do not normally need Developer Tools again after each restart or routine integration update.

Browser sign-in uses the country selected in the email/password form when reached from that form. When opened directly from the menu, it uses Home Assistant's configured country, with **RO** as the fallback.

### Advanced: Existing refresh token

The **Refresh token (advanced)** method accepts an existing token issued to the specific legacy Resideo app client used by this integration. First Alert and developer-API tokens are not interchangeable with it. This option is not needed for normal setup.

## Using the thermostat

Each discovered thermostat appears as a Home Assistant `climate` entity. Its name comes from the Resideo account.

| Preset | Behavior |
| --- | --- |
| Follow schedule | Clears the hold so the existing thermostat schedule can resume |
| Temporary hold | Requests a temporary manual temperature override |
| Permanent hold | Requests a manual override that remains until cleared |

For a heating-only Jasper with an active timed schedule, `climate.set_preset_mode` with `temporary_hold` uses the existing heating target until the next period. For a specific temperature and duration, use [Boost heating](docs/HEATING_BOOST.md). Choose **Follow schedule** (`preset_mode: none`) to end a hold early.

The default temperature-change preference is **Temporary hold**. Ordinary Jasper `climate.set_temperature` calls retain the existing default-hold behavior. FlyCatcher uses the native schedule-dependent hold type: timed holds use an actual expiration and retain an existing timed/permanent override, geofencing uses TemporaryHold, and paused schedules or an explicit `None` schedule type use PermanentHold. If required schedule information is missing, the integration rejects the request. Selecting an explicit permanent temperature-change preference still requests PermanentHold. See the [FlyCatcher hold guide](docs/FLYCATCHER_HOLD.md).

In automatic heat/cool mode, set the low and high targets together. The integration validates device limits and deadband before sending them. When changing both HVAC mode and temperature, set the mode first, then set the temperature in a separate action.

### Temperature conversion

Jasper/T6 devices return Fahrenheit numeric values on their API even when their preferred display unit is Celsius. Version **0.1.2** converts readings, targets, and bounds to the preferred unit and converts commands back to the device's API encoding.

For example, API values of `78.8` and `73.4` correspond to **26 °C current temperature** and a **23 °C target**. Conversion follows the app's model-specific rules; it is not inferred from how large a reading looks.

### Options

Open **Settings → Devices & services → Resideo Native → Configure**, or
**Integration settings** on the editor page. These are Home Assistant account
options; saving them does not send a Resideo schedule command.

| Option | Default | Allowed values |
| --- | --- | --- |
| Refresh interval | 60 seconds | 30–600 seconds |
| Offline grace period (v0.5.1) | 0 seconds (disabled) | 0–300 seconds |
| Default hold for temperature changes | Temporary hold | Temporary or permanent hold |
| Show Resideo schedules in the sidebar | Off | On/off; also available through **Add scheduler to sidebar** in the editor |

Sidebar-only changes apply immediately without an integration reload. With
multiple accounts, one shared shortcut is visible while any account enables it.
The setting applies to Home Assistant users; it is not a per-browser preference.

One account poll serves all its thermostats for climate updates. Runtime reports have a separate hourly interval per thermostat. After a command, the integration requests a fresh server update rather than assuming that the command succeeded.

## Updating

Use the same steps to upgrade from **v0.5.3** or a **v0.5.4 beta**. Back up Home Assistant including settings, finish unsaved edits and keep the existing integration entry. Removing the entry deletes its local profiles.

| Installation method | How to install stable v0.5.4 |
| --- | --- |
| HACS | Open **Resideo Native** and install the update. If needed, use **Redownload** and select **v0.5.4**. Disable beta versions for future stable updates. |
| Marketplace | Turn off **Pre-release** if enabled, then install **v0.5.4** from **Settings → Updates**. Changing the switch alone leaves the installed files in place. |
| Manual | Extract the [installation ZIP](#manual-installation). Replace only `/config/custom_components/resideo_native/` with the extracted `resideo_native` folder. Keep the previous copy outside `custom_components`. |

Restart Home Assistant and refresh your browser or reopen the companion app. Open **Settings → Devices & services → Resideo Native** and select **Download diagnostics** on the account menu. Verify that `integration_version` is `0.5.4` and check your schedules against the Resideo app.

If you need to revert, restore your pre-update Home Assistant backup. Restoring settings also rolls back other changes made since the backup. Any live routine changes remain in the Resideo cloud. See [Home Assistant backups](https://www.home-assistant.io/common-tasks/general/backups/) and [runtime upgrade notes](docs/RUNTIME.md#missing-readings-and-upgrades).

## Troubleshooting

| Problem | What to check |
| --- | --- |
| Runtime is missing or delayed | Check [waiting_for_daily_report](docs/RUNTIME.md#waiting-for-todays-report) on the Today sensor. For unavailable totals, see [runtime diagnostics](docs/RUNTIME.md#missing-readings-and-upgrades). |
| The official app works, but setup asks for browser sign-in | Continue with the browser method. An interactive step does not by itself mean that the password is incorrect. |
| Callback rejected as incomplete or belonging to another attempt | Copy the complete native-app URL from the current setup's sign-in link, including `state` and `code`. |
| Authorization rejected or expired | Use the new sign-in link displayed by setup and retrieve a fresh callback. Authorization codes cannot be reused. |
| Cannot find `oauth2redirect` | Check Console, select all Network request types, clear unrelated filters, and keep Developer Tools open before signing in. |
| Sign-in succeeds but no thermostat is found | Confirm that the device is visible in the legacy Resideo Smart Home account. First Alert/Titan-only devices are outside this integration's scope. |
| Temperatures appear as `78.8 °C` or `73.4 °C` | Install version 0.1.2 or newer, replace the complete integration folder, and restart Home Assistant. |
| Cannot find a fan entity | Open the [climate entity’s fan controls](docs/FAN_CONTROL.md). In **Developer Tools → States**, check `fan_modes`. |
| Paired wireless room sensors are missing | Confirm the thermostat uses the FlyCatcher family on the legacy account and the sensor is visible in the Resideo app. Check [entity availability and reporting](docs/ROOM_SENSORS.md#troubleshooting). |
| Room Priority returns to the scheduled rooms | Check the active hold and the selected rooms in the Resideo app. See [room priority readback](docs/ROOM_SENSORS.md#troubleshooting). |
| Thermostat is unavailable | Check the device in the official app, its connection, and Resideo service availability. For short interruptions, consider the [optional offline grace period](docs/OFFLINE_GRACE.md). |
| All targets briefly enter grace together | Match `account_poll_failed` to [connection warnings](docs/OFFLINE_GRACE.md#connection-warnings) and [retry results](docs/OFFLINE_GRACE.md#read-the-results). |
| One thermostat disappears despite HTTP 200 | Check for `device_missing_from_poll`. Compare `missing_device_retries` with [availability transitions](docs/OFFLINE_GRACE.md#read-the-results). |
| Diagnostics show `ClientConnectorDNSError` | Check the [DNS lookup steps](#dns-lookup-failures) before changing any network settings. |
| Thermostat displays a retained reading or a command is refused | Check `cloud_connected` and `data_stale` (when grace is enabled). Wait for a fresh observation; do not assume cached activity is current. |
| Runtime totals are temporarily unavailable during startup | Wait for Core startup and Recorder commit recovery. Check `recorder_recovery_timing` and `pending_recorder_recovery`; do not clear historical statistics. |
| Requests are rate limited | Wait for the server's retry period. Reloading an existing account preserves API and authentication deadlines. |
| A heating boost would end too early or too late | Use the suggested duration or choose one ending on a supported minute. See [boost timing examples](docs/HEATING_BOOST.md#how-the-end-time-is-chosen). |
| T6R temporary hold fails or a boost is unconfirmed | Check the target and expiry in the app before retrying. Save [timed hold diagnostics](docs/HEATING_BOOST.md#read-the-confirmation-history) before restarting. |
| T9/T10 Permanent Hold is unconfirmed | Check the schedule type, preset and both targets in the app. Active Geofencing can cause a permanent request to come back as Temporary Hold. See the [T10 verification guide](docs/FLYCATCHER_HOLD.md). |
| Hot-water schedule identity is rejected | Enable [optional identity diagnostics](docs/DHW_IDENTITY_DIAGNOSTICS.md), repeat the read and disable diagnostics after collecting the result. |
| A command times out | Check the thermostat or official app before repeating it; a timed-out write may already have reached the device. |

For an issue report, include the integration version, Home Assistant version, thermostat model, country code, and the error text. Use **Download diagnostics** from the integration's menu when available. The diagnostic report deliberately omits account details, tokens, device/location names, addresses, MAC addresses, and device IDs.

### DNS lookup failures

`ClientConnectorDNSError` means Home Assistant could not resolve the service name to an address. The lookup can fail before the server sends any HTTP response. This alone cannot tell you whether the cause was the local network, the DNS resolver, the ISP or the service's DNS records.

1. Open **Settings → Devices & services → Resideo Native → ⋮ → Download diagnostics**. In `transport_diagnostics.recent_failures`, check the UTC time, request category and phase. A DNS failure typically has `phase` set to `before_headers` and `status` set to `null`.
2. Compare those times with router outages, local DNS or filtering logs and other Home Assistant connections. If possible, test name resolution from the Home Assistant host. A phone on mobile data can use a different resolver.
3. For an optional comparison, save the existing DNS settings and a way to restore them first. If your network permits public DNS, try an approved resolver such as Cloudflare (`1.1.1.1`) or Google (`8.8.8.8`). Changing resolvers can bypass filtering or break local hostnames. Keep the existing resolver if your network depends on it.
4. Keep polling and grace settings unchanged. Compare failures over similar periods and restore the original settings after the test. Save diagnostics before restarting Home Assistant or reloading the integration, as both clear the counters.

Resideo Native uses the Home Assistant network configuration. It never sets a DNS server. A successful response that omits a thermostat is a [separate case](docs/OFFLINE_GRACE.md#account-poll-recovery).

## Current limitations

- Cloud polling; SignalR push updates are not implemented.
- No vacation creation, phone geofence setup, hot-water temperature controls, fan speed controls, fan `FollowSchedule` writes, or installer settings. Fan mode writes are limited to explicitly identified Jasper and compatible FlyCatcher devices with reported capabilities; other model families have no fan-mode writes.
- No automatic browser callback helper or extension is included in the current release.
- Check the [validation evidence](VALIDATION.md) for the firmware and hardware configurations covered by device testing.
- Resideo service or authentication changes can require integration updates.

## Jasper/T6R hot-water hardware verification (user report)

The issue #2 requester reports installing **0.1.8 over 0.1.7**, restarting
**Home Assistant 2026.10.4**, and testing on **Jasper/T6R**. The integration
loaded without log errors. Both hot-water entities appeared, and state and
hold/boost/schedule attributes matched the raw `dhwZone` data.

| Command | User-confirmed result in Resideo app and physical thermostat |
| --- | --- |
| `on` | Hot water On, `PermanentHold`; always on |
| `off` | Hot water Off, `PermanentHold`; permanently off |
| `auto` | `NoHold`; schedule mode restored |

Home Assistant read each change back within a few seconds. This is the
requester's first-hand hardware report, supplied by the maintainer; it is
separate from automated tests. A later schedule report lists thermostat firmware
**6.0.1.50** and product code **T6H700RW4011**. On **0.3.1**, the same requester
confirmed a hot-water boost started from HA and ran normally, auto/off mode
changes, DHW schedule read/edit/clear/restore with verified readback, and real
HVAC Off on both heating zones. The reported boost duration was not specified;
the individual duration choices and explicit cancellation remain outside that
report. See the [full evidence matrix and source comments](docs/TESTING_2026-10-27.md).

## Frost protection

Resideo documents integral **5°C frost protection in Off mode** for European
T6/T6R thermostats. The T6H700RW4011 requester reports a fixed threshold, no
frost settings page in the app, and successful real Off commands on both zones.
The integration keeps the native Off command; it does not replace it with a
5°C heat hold or add a frost switch. No live frost-threshold reading or
activation test is claimed. See [Resideo's specification](https://homecomfort.resideo.com/sites/Romania/ro-RO/Pages/ProductGroup.aspx?cat=HW-TOEM&catpath=1.2.1.6.1&pid=Lyric+T6+Smart+Thermostat-18717%28HW-TOEM%29)
and [the requester's confirmation](https://github.com/Kosztyk/resideo_native/issues/4#issuecomment-6454440807).

## Development and validation

The included regression suite uses Home Assistant **2026.10.2** and Python
**3.14**. Editor logic and real-browser tests use Node **24** and Playwright
with a **synthetic** local HA API, without real thermostat commands.

```sh
python -m pip install -r requirements-test.txt
python -m pytest -q
python tools/check_repository.py
python -m compileall -q custom_components
npm ci
npm test
npx playwright install --with-deps chromium
npm run test:browser
```

See [VALIDATION.md](VALIDATION.md) and [the 27 October test summary](docs/TESTING_2026-10-27.md)
for local results and separately attributed physical evidence. The
[validation workflow](https://github.com/Kosztyk/resideo_native/actions/workflows/validate.yml)
runs packaging, Python/HA, JavaScript/browser, HACS and Hassfest checks.
The release workflow publishes only after successful validation of the current
main commit. The published release links the exact run and commit.

## License and attribution

See [LICENSE](LICENSE). Maintained by **Kosztyk**.

This project is not affiliated with Resideo or Honeywell. Product and brand names belong to their respective owners.
