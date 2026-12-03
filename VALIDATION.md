# Resideo Native validation

## v0.4.1 stable

This release promotes the tested beta 4 code. The stable editor uses its own versioned assets and still serves beta 4 dashboard URLs. The validation workflow checks packaging, Python, the editor, HACS and Hassfest before publication. See [GitHub Actions](https://github.com/Kosztyk/resideo_native/actions/workflows/validate.yml) for the results by commit.

During beta 4 testing on Home Assistant Core 2026.12.0, a Jasper heating thermostat reported both heating and idle states. Cloud runtime requests succeeded. The November total matched the sum of 30 recorded days. The weekly, monthly and yearly reset timestamps remained stable across local midnight. Today's value can stay unknown until the next report arrives.

The maintainer's installation did not expose cooling, fan, room sensors or hot water during that check. Those paths have automated coverage. Earlier hardware reports are recorded below. No new physical command test is claimed for the stable build.

## v0.4.1b4 manual beta

The baseline is the original beta 3 source archive. Only version metadata, frontend resource registration and editor import validation changed in the installed component. The beta 3 climate, cloud protocol, room and runtime code is unchanged.

| Offline check | Result |
| --- | --- |
| Home Assistant Core 2026.10.2 test suite | 468 tests and 85 subtests passed. The same 12 loopback warnings occurred on beta 3. |
| JavaScript | 73 passed. The new tests omit each weekday in turn for heating and hot water, check draft preservation and accept explicit empty days. |
| Chromium and Linux WebKit | 63 checks per engine passed. The editor rejected a missing Sunday without sending a write, then accepted the intact backup. |
| Compatibility | Earlier dashboard URLs including beta 3 were served in the Home Assistant tests. Legacy same-day times, Geofencing, Sleep, copy, recovery and account isolation remain covered. |
| Packaging | Local repository metadata, packaging tests, compilation and lint passed. Both archives contain identical integration files. |

The missing-day tests failed on betas 1, 2 and 3. The tests use simulated cloud responses. No beta 4 hardware check or hosted GitHub validation was performed. See the [upgrade guide](RELEASE_NOTES_0.4.1b4.md).

## v0.4.1b3 manual beta

The starting point was the original beta 2 source archive. Tests used synthetic Resideo responses. No beta 3 command was sent to live equipment. The local checks below do not establish physical device compatibility or a hosted HACS or Hassfest result.

| Check | Result |
| --- | --- |
| Pinned Home Assistant Core 2026.10.2 | 468 tests and 85 subtests passed. The same 12 IPv6 loopback warnings occurred on the earlier builds. |
| JavaScript | 69 tests passed, including 25 combinations of interrupted saves, recovery and changed devices or schedules. |
| Scheduler | 62 checks passed in Chromium and another 62 in Linux WebKit. These are desktop browser engines with mobile layouts included. |
| Upgrade and restart | All 24 isolated Core 2026.11.2 boots passed across upgrades from stable 0.4.0, beta 1 and beta 2. SQLite history, renamed entities and manual disable preferences survived. The 385-hour app example used simulated reports. |
| Repository | Local HACS layout, version metadata, packaging, review evidence, compilation, fatal lint and whitespace checks passed. |

### What failed before the fixes

- The editor and protocol rejected an existing 07:07 start on a 15-minute grid during conversion. Tests now distinguish that exact same-day time from a new invalid start. The backup cannot silently inherit unrelated settings from a dormant routine.
- An identical copy could drop the destination's fan and room settings. Tests inspect outgoing data and include an unordered destination alongside a changed day. When readback drops a requested setting, a matching time and temperature no longer suffice for confirmation.
- After a blocked save the draft could remain locked. Recovery checks ownership and the cloud revision. Tests cover Timed, Geofencing with Sleep, restoring a routine, hot water and enabling a schedule. Uncertain delivery cannot trigger an automatic replay.
- When two groups reused accessory 12, an unscoped reading could be assigned to the wrong room. Tests cover missing group declarations, a failed group read, a cold upgrade with registered room IDs and duplicate identifiers. Priority selection remains separate from temperature attribution.
- Missing mode information could remove cooling after reload. Tests cover partial responses, explicit equipment changes, replacement devices, late discovery of cooling and disabled entities.
- Moving Tokyo → Los Angeles → Tokyo duplicated two completed dates in Recorder. Tests check row count, corrected values at original timestamps, extreme offsets and preservation of ambiguous legacy rows.
- On upgrade a 480-hour year could fall to 80 hours with only two months present. Beta 3 withholds that report. Other tests remove a previously observed part of a split month, restore complete data and accept genuine corrections including zero.
- Recorder tests compile cumulative statistics across New Year and a reversed calendar. In a separate upgrade case a 400-hour reading becomes 480 after a time-zone change. The existing sum of 37 becomes 117. A genuine new year still resets normally.
- Reloading during a simulated 24-hour runtime limit could issue another request. Tests check persistence, expiry and isolation of thermostat reports.
- An extra upgrade check found a delay when cooling subscribed first during startup. The first chart import now checks all supported modes against registry enablement and Recorder inclusion, even while heating entities are restoring. The regression test requires both points in the first report.

### Earlier behavior

Earlier suites overlap the new suite. The compatibility runs used the tagged v0.4.0 source and the original beta archives. Older expectations were adjusted in separate test copies only where the intended result changed, including compatibility URLs, release metadata, enablement defaults, incomplete annual reports and acceptance of unchanged legacy times. The original archives remain intact.

| Prior version | Original Python tests passing unchanged | With updated expectations | JavaScript | Browser checks per engine |
| --- | --- | --- | --- | --- |
| Stable 0.4.0 | 318 of 320 | 320 of 320 | 42 unchanged | 57 unchanged |
| Beta 1 | 375 of 382 | 382 of 382 | 42 unchanged | 57 unchanged |
| Beta 2 | 413 of 415 | 415 of 415 | 43 unchanged, 44 with the legacy-time expectation fixed | 59 unchanged |

The beta 1 opt-in tests use Home Assistant’s account preference to reproduce the former default. The retry test uses a complete annual fixture so it can exercise expiry. The backup test still rejects a newly introduced off-grid time. Each older Python suite also ran 85 subtests.

The suite also exercises holds, HVAC actions, fan commands, All Rooms, Follow Me, hot water, Sleep, pause and resume, account ownership, the device picker, backup, discard and mobile time controls. See the [upgrade guide](RELEASE_NOTES_0.4.1b3.md) for limitations.

## v0.4.1b2 manual beta

The comparison baseline was the exact v0.4.1b1 source archive. Local tests exercised synthetic Resideo responses, including missing and delayed reports. The earlier beta retrieved daily and annual cloud reports on the maintainer's Home Assistant 2026.12.0 installation. The issue reporter confirmed that the app shows runtime under the selected thermostat. Their November screenshot is a comparison target. The reporter has yet to verify beta 2 against that thermostat.

| Check | Local result |
| --- | --- |
| Python on the pinned Core 2026.10.2 test environment | 415 tests and 85 subtests passed. The same 12 loopback warnings appeared on beta 1. |
| JavaScript | 44 unit tests passed |
| Scheduler | 59 scenarios each in Chromium and WebKit, including conversion review and live card availability |
| Repository checks | Local HACS packaging, metadata, compilation and fatal lint checks passed |
| Headless Core 2026.11.2 | Account setup, report parsing, reload and unload with Recorder enabled and disabled |
| Upgrade from beta 1 | A persisted registry retained entity IDs, a renamed entity and an explicit user disable. Default-disabled runtime entries became active. |
| Daily statistics | SQLite stored reported zeros, inserted late days and updated an existing day without duplication. The simulated November data totalled 385 h, separate from December. |

Other regressions cover multiple accounts, duplicate device names, shared hardware ownership, ambiguous room groups, startup outages, rate limits, coverage loss, signed corrections and time-zone changes. No commands were sent to physical equipment for this beta. See [installation and comparison](RELEASE_NOTES_0.4.1b2.md).

## v0.4.1b1 manual runtime beta

The offline tests use simulated reports based on the Android 6.21.2 app. They cover explicit zeros, missing readings, calendar boundaries, partial totals, duplicate dates and report failures. Home Assistant tests cover enabling and disabling entities, shared requests, changes to the thermostat time zone and unloading the integration. Thermostat control remained available when the simulated reporting service denied access.

Live cloud access and agreement with the app still need confirmation. See the [beta test instructions](RELEASE_NOTES_0.4.1b1.md) for the values to compare.

## v0.4.0 scheduler redesign

The release workflow records the exact validated commit and hosted run in the release notes. The Python suite exercises Home Assistant services and protocol requests with recorded shapes and synthetic responses. Browser tests operate on the production frontend with a simulated entity registry and cloud service. The Android 6.21.2 comparison covers schedule routes, Geofencing setpoint aliases, the default heating time increment, Celsius display and the hot-water scheduling grid. Physical testing for earlier releases is identified separately below.

An isolated Home Assistant Core 2026.11.3 installation also loaded and unloaded the release against simulated Resideo responses. It served all seven editor resource paths, recovered an offline thermostat and exercised fan Circulate, an automatic temperature range, Follow Me, a 60-minute hot-water boost and account options.

| Workflow | Automated coverage |
| --- | --- |
| Choose a device | Desktop and 320 px layouts, account-scoped links, actual pinned card, disabled/unsupported devices and a registry reassignment while reviewing a write |
| Heating and backups | Add, move, remove, copy, sparse week import, failed/stale writes and lossless 70 °F → 21 °C display → 70 °F copy/restore |
| Geofencing and Sleep | Both mode conversions with confirmation, change Home/Away, keep partial-week Sleep, edit/remove overnight Sleep, pause/resume independently |
| Hot water | Paired windows, empty days, Sunday rollover, midnight carry, out-of-order native events and the write payload after deleting a window |
| Account and dialog controls | Options flow, sidebar preference, cancel, discard, keyboard access and pending write handling |

## v0.3.7 maintenance validation

The thermostat category, CI dependencies and local test networking were updated without changing thermostat command logic. The exact hosted run and commit for v0.3.7 are recorded in the release notes by the release workflow after successful validation. Historical results below refer to their stated versions.

## v0.3.6 Jasper fan control — published production release

- Source: Android APK 6.21.2, `Dd/d.c`, `y9/u.c`, `StatDeviceResponse.settings.fan`; HA Core Lyric 2026.11.0 and aiolyric 2.2.1 conventions.
- Hardware evidence from the issue #13 reporter: v0.3.6b1 on HA 2026.11.0, three Jasper heat/cool thermostats (US account). Supported modes and initial values were correct; mode changes confirmed within 10–20 seconds without warnings. Permanent Hold, Heat and setpoints were preserved, including a raised setpoint and temperature changes while the fan was On. No usable fanRunning telemetry was apparent; no binary sensor was created. The v0.3.6 write endpoint and payload are unchanged.
- The new model fallback and explicit fan action while HVAC is Off are not hardware-tested. Cooling operation, Temporary Hold and following schedule were not explicitly tested by the reporter.
- See [release notes](RELEASE_NOTES_0.3.6.md) for offline checks and [fan protocol/test plan](docs/FAN_CONTROL.md) for details. The [v0.3.6 hosted validation run](https://github.com/Kosztyk/resideo_native/actions/runs/46078667779) passed all five jobs: packaging/Python checks (7 packaging and evidence tests), 305 Python/HA tests and 83 subtests (36 IPv6 loopback warnings), 37 JavaScript unit tests and Playwright browser tests, HACS (10/10 checks, with a missing-category warning), and Hassfest. The [v0.3.6 release](https://github.com/Kosztyk/resideo_native/releases/tag/v0.3.6) was published after validation. No live commands were sent during the offline build.

## v0.3.5 schedule editor and room-sensor checks

Browser regression tests cover the Timed and Geofencing Sleep dropdowns,
the save review flow, and the populated Timed popup at 320 px. The PR author
tested the dropdowns in the Home Assistant macOS app using their branch.
[PR #10 test report](https://github.com/Kosztyk/resideo_native/pull/10#issuecomment-7062811151)

Room-sensor tests replay the issue #11 response shape. They verify missing
measurements, explicit false motion, per-accessory exclusion flags and
malformed accessory entries. The test harness uses synthetic Home Assistant
and Resideo responses. [Issue #11](https://github.com/Kosztyk/resideo_native/issues/11)

The [v0.3.5 release](https://github.com/Kosztyk/resideo_native/releases/tag/v0.3.5)
links to the exact commit and GitHub validation run.

## v0.3.4 FlyCatcher evidence

v0.3.4 was built from the tested 0.3.4b7 install archive. The
runtime component differs from that archive only by its stable version strings.
The [tester’s report](https://github.com/Kosztyk/resideo_native/issues/9#issuecomment-6905093830)
reported no issues on b7 with their FlyCatcher installation. See the
[room sensor guide](docs/ROOM_SENSORS.md#field-evidence) for the sequence of
room-priority, schedule and registry findings.

The release workflow adds the exact commit and validation run to the release
notes. The local and remote suites use synthetic data for protocol tests.



## Historical v0.3.3 package — 12 November 2026

Baseline: maintainer-supplied `resideo_native_v0.3.3_hvac_idle_fix(1).zip`, which
contains the corrected `climate.py` and integration version 0.3.3, based on
v0.3.2. The deployment bundle also corrects two stale visual editor version
references and prepares the surrounding release/documentation metadata.

**Real-device evidence:** the user tested a Jasper/T6 on Home Assistant
2026.11.1 with integration v0.3.2. The diagnostics reported a successful
account update, `mode: Heat` and `operation_status: EquipmentOff`. That confirms
the missing Resideo status value and justifies the mapping, but is **not**
a live test of the updated v0.3.3 code.

**Automated checks:** isolated syntax/packaging verification of the bundle is
recorded in the release notes. The existing repository CI workflow must run
Python/HA tests, JS/browser tests, HACS and Hassfest after upload; a local
archive cannot be cited as proof that remote Actions or post-install tests passed.

**Unchanged:** cloud routes and payloads, command execution, readback delays,
account polling, schedules and authentication.

See [RELEASE_NOTES_0.3.3.md](RELEASE_NOTES_0.3.3.md) and
[docs/HVAC_IDLE_STATUS_v0.3.3.md](docs/HVAC_IDLE_STATUS_v0.3.3.md).

## Historical v0.3.2 build — 2 November 2026

The uploaded `resideo_native.zip` reports version 0.3.1. Every non-cache
integration file was compared byte for byte with the v0.3.1 tag
(`12f6a39a14cdb50746aff1e2d30ff94203de951e`) and matched. That upload is the
runtime baseline for this build. Repository tests and historical documentation
come from the same tag.

The command-readback idea and original three regressions come from
[Alex-ley-scrub's PR #6](https://github.com/Kosztyk/resideo_native/pull/6),
head `fbb22945450843ed2f522a84501379275595fc27`. Corrections keep heating commands
at one refresh, track independent hot-water zones, guard out-of-order service
completion, cancel on unload, require successful post-command reads and reject
offline/unknown modes as confirmation. Rate limits and authentication failures
stop follow-up GETs. No command is replayed.

The new tests run against real Home Assistant 2026.10.2 / Python 3.14.8 with
synthetic devices and responses. They cover early success, delayed success,
bounded failure, heating request counts, rapid commands, two DHW zones,
transient failures, rate limiting, reauthentication, unknown/offline states,
pre-command in-flight reads, unloading and confirmation by a normal poll.

Current automated results are recorded in [the release notes](RELEASE_NOTES_0.3.2.md).
The completed local runs passed 252 Python/HA tests and 55 subtests, 36
JavaScript tests and 49 Chromium browser checks, plus packaging, compilation
and lint checks for the changed modules. The existing 29 restricted IPv6
loopback warnings remain. Browser checks used Chromium Headless Shell
141.0.7390.37 through the existing executable override because the pinned
browser download returned an invalid archive. No project dependency was changed.
No new live hardware commands, Home Assistant deployment or restart were
performed. The contributor's reported hardware timing is evidence for their
original PR build, not an independent hardware test of this corrected package.
The existing availability policy and polling intervals are unchanged.

HACS/Hassfest remote checks remain part of the included validation workflow;
local packaging checks alone are not a claim that those remote jobs passed.
This build has not been pushed or released on GitHub.

## Historical v0.3.1 baseline evidence

This release consolidates the schedule work developed on **27 October 2026**.
The runtime comes from the supplied `resideo-native-0.3.1-sleep-payload-fix.zip`.
[The complete implementation and test summary](docs/TESTING_2026-10-27.md) separates
reported physical tests, local automated checks and remaining gaps.

## Physical-device evidence

| Owner / environment | Hardware | Confirmed scope |
| --- | --- | --- |
| Maintainer | Owner-described Lyric T6 Pro, internally Jasper; owner-reported firmware 6.0.1.50 | HVAC mode, temperature and hold/preset operation; earlier heating schedule edit visible in the official app; later Geofencing use reported in issue #4 |
| ryanpalfrey, UK/EMEA, HA OS 2026.10.4 | Two Honeywell Home Lyric T6R T6H700RW4011 thermostats, Jasper, firmware 6.0.1.50, gas heating, one heat stage / no cooling | Both heating-zone reads; schedule row/day deletion and restoration with whole-week comparison; verified 0.3.1 writes; real HVAC Off accepted/reported on both zones |
| Same requester/account | Actual nested DHW zone on the downstairs system | State and on/off/auto, HA-started boost, schedule time edit on the 10-minute grid, day clearing/restoration and verified 0.3.1 readback |

The exact retail product code is established for the requester's thermostats.
Home Assistant's registry does not expose firmware (`sw_version` was null in the
maintainer inspection); firmware above is owner/app-reported, not invented from
that registry. These reports do not establish behavior on every Jasper variant.

Source comments: [0.3.1 retest](https://github.com/Kosztyk/resideo_native/issues/4#issuecomment-6451958914),
[hardware and DHW evidence](https://github.com/Kosztyk/resideo_native/issues/4#issuecomment-6452463318),
[product code and Off](https://github.com/Kosztyk/resideo_native/issues/4#issuecomment-6454440807),
and [maintainer Geofencing report](https://github.com/Kosztyk/resideo_native/issues/4#issuecomment-6452157609).

The original maintainer command evidence covers `set_mode`, `set_temperature`
and `set_hold`. The requester's later feedback reports that a temperature edit
can replace a permanent hold with a temporary one; their working order is
**temperature first, then Permanent hold**. No new live fix for that observation
is claimed in this release.

## Automated checks

The 0.3.1 source passed **230 Python/HA tests plus 55 subtests**, **36 JavaScript
tests** and **49 Chromium browser checks**. The Python harness is pinned to
Home Assistant 2026.10.2 / Python 3.14; the local run uses Python 3.14.8. There
are 29 existing IPv6 loopback warnings from the restricted test socket fixture.

The protocol tests use synthetic accounts and a localhost HTTP server. Browser
checks run the actual local JavaScript in Chromium against a synthetic HA API
and simulated native entity rows. They do not contact a real thermostat.

Coverage includes OAuth/session handling, Celsius/Fahrenheit conversion,
command validation, exact routes/bodies, parent DHW addressing, entity and
account lifecycle, diagnostics redaction, revision conflicts, untouched-day
preservation, EMEA field filtering, empty-day validation, DHW time increments,
bounded GET readback, no repeated PUT, visible switches, review/cancel flows,
sidebar preferences, backups, sleep creation/edit/removal and mobile layout.

The sleep regression first failed against 0.3.0's flat payload, then passed
against the app's final `sleepMode.triggers` serializer with all seven days.
Day order and time formatting may differ without causing a false mismatch;
missing/subset days or different values cannot confirm a new sleep write.
See [the APK trace](docs/SLEEP_PROTOCOL.md).

## HACS, Hassfest and publication

[Validate Resideo Native](https://github.com/Kosztyk/resideo_native/actions/workflows/validate.yml)
runs five independent jobs: packaging/Python compilation, the Python/HA suite,
JavaScript/browser checks, **HACS Validation** and **Hassfest Validation**.
The workflow runs the full HACS validation. The release workflow publishes its authorized stable version only when all
jobs succeed on a push to the current main commit. Its release body records the
exact validated commit and workflow-run link. The CI checks on that commit are
the authoritative remote result, rather than a local packaging check alone.

## Limits and frost protection

The requester did not test the visual editor or either mode popup, Geofencing,
sleep, or first-time creation/conversion. The maintainer reports Geofencing
works, but specific live sleep acceptance and a complete current popup/Timed
conversion test are not established. Individual boost durations and explicit
boost cancellation were not separately reported. Native schedule On/Off is
separate from HVAC Off and holds; a full hardware Off-to-On cycle is not
established by the requester's HVAC Off test.

Resideo documents integral 5°C frost protection in Off mode for European
T6/T6R. The requester confirms their fixed setting/no app page and real Off
command acceptance. No cooling-to-threshold test or live cloud frost sensor is
claimed. No frost switch or raw-response export is added.

No new live heating commands, Home Assistant installation or restart are part
of publishing this release. Existing owner test reports supply hardware evidence.
