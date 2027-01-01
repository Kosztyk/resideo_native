# Resideo Native v0.5.4 verification

The starting tree matched the [published v0.5.4b7 commit](https://github.com/Kosztyk/resideo_native/commit/6b1d207f27dd608045eaa2e12deaf93120580df3). All 1,777 original Python tests and 133 subtests passed on Home Assistant 2026.10.2 before the production review. See the [release notes](RELEASE_NOTES_0.5.4.md) and [changed files](CHANGED_FILES.md).

## Regression found during review

During the delay before a missing-device retry, a separate command read could still see a thermostat online. If the retry reported the device offline, incomplete, missing or under a conflicting identity, the older display snapshot could authorize a command with grace disabled. Five new protocol cases reproduced the issue on b7, including a retry where room data was still loading. A Home Assistant test also demonstrated that retained data could confirm a result with grace disabled.

The client now blocks control and schedule access for that target while observations disagree. The coordinator excludes retained snapshots from confirmation for every grace setting. Regression tests exercise both zero and 120 seconds of grace, verify that a healthy sibling stays usable and check recovery on the next consistent account poll.

## Field evidence

- [Issue #24](https://github.com/Kosztyk/resideo_native/issues/24#issuecomment-8292047921) reports consistent T6R boosts on b7. A 60-minute request at 21:51 set the expiry to 22:50. Requests closer to the hour selected 23:00. An automation using `preset_mode: none` resumed the current schedule. The report does not establish automatic expiry or a physical 10-minute or `rounding: next` test.
- [Issue #22 on b1](https://github.com/Kosztyk/resideo_native/issues/22#issuecomment-8097201015) reports seven successful retries after account DNS failures. [The b2 follow-up](https://github.com/Kosztyk/resideo_native/issues/22#issuecomment-8286542021) reports two successful missing-device retries in 5.5 hours. A DNS change and a gap in the counters limit comparisons over time.
- The [T10 user in #23](https://github.com/Kosztyk/resideo_native/issues/23#issuecomment-8199810866) confirmed fan control through automations. The [fan guide](docs/FAN_CONTROL.md) shows where to find the action and advertised modes.

## Production build tests

| Local check | Result |
| --- | --- |
| Python 3.14 and Home Assistant 2026.10.2 | 1,790 tests and 133 subtests passed |
| Python 3.14 and Home Assistant 2026.12.4 | 1,790 tests and 133 subtests passed |
| JavaScript editor logic | 137 passed |
| Chromium browser scenarios | 99 passed |
| Repository packaging, Python compilation and Ruff on the integration and changed tests | Passed |

Six new Home Assistant cases exercise confirmed 60-minute and 10-minute boosts followed by cancellation. Seven new cases exercise overlapping reads, access checks and recovery. No local test sent a command to a physical thermostat. The additional 2026.12.4 environment uses the fixture adjustment described under b5. Pytest reported an assertion-rewriting warning for the preloaded `anyio` module in this environment.

The [stable workflow](.github/workflows/release.yml) checks all five hosted job results including HACS and Hassfest. The [published release](https://github.com/Kosztyk/resideo_native/releases/tag/v0.5.4) links to the validated commit and run.

---

# Resideo Native v0.5.4b7 verification

The working tree initially matched [v0.5.4b6](https://github.com/Kosztyk/resideo_native/commit/fe4ffbd24a87f17e2a7d3a2923fbfb088f2cf4cd). The [b7 test guide](docs/HEATING_BOOST.md#test-on-one-thermostat) covers the two rounding choices.

## Short heating boosts on T6R

The [physical b6 report in issue #24](https://github.com/Kosztyk/resideo_native/issues/24#issuecomment-8290105069) identified a 10-minute increment. A 20-minute boost at approximately 20:16:58 sent one PUT and confirmed on the second observation in 7.2 seconds. The selected end was four minutes later than the calculated minute, and the reported difference was zero. The log ended before expiry. The tester also reported a rejected 10-minute request.

- The b7 service tests reproduce the successful 20-minute request and confirm a 10-minute request at the same starting minute. The latter selects 20:30, sends one PUT and requires an exact target, timer status and expiry on a fresh read.
- Both rounding choices were checked at every starting minute of a 24-hour day on a simulated 10-minute thermostat. The tests include hour and day boundaries, aligned minutes, ties, different time zones, missing and malformed increments, clock changes, upper duration limits and suggestions after refusals. An excessively delayed command still stops before dispatch.
- The Home Assistant tests cover the visual action selector, English, German and Romanian labels, omission of the optional field, invalid options and the climate attribute. A different expiry or next period alone cannot confirm a boost. The suite also checks blocked geofencing, other thermostat families, hot water, read retries and single-write behavior.
- A [subsequent T6R test on b7](https://github.com/Kosztyk/resideo_native/issues/24#issuecomment-8292047921) confirmed 60-minute boosts and cancellation. The automated tests used synthetic responses.

## Local results for v0.5.4b7

| Check | Result |
| --- | --- |
| Python 3.14 and Home Assistant 2026.10.2, pinned dependencies | 1,777 tests and 133 subtests passed |
| Python 3.14 and Home Assistant 2026.12.4, additional test environment | 1,777 tests and 133 subtests passed |
| JavaScript and Chromium editor tests | 137 tests and 99 browser scenarios passed |
| Packaging, Python compilation and Ruff on the integration and changed tests | Passed |

The 2026.12.4 environment uses the local fixture adjustment described under b5. Pytest reported a warning about assertion rewriting for the preloaded `anyio` module. Test harness changes stay outside the release. The [beta workflow](https://github.com/Kosztyk/resideo_native/actions/workflows/validate.yml?query=branch%3Abeta) requires all five hosted checks including HACS and Hassfest to pass before publication.

# Resideo Native v0.5.4b6 verification

This beta starts from the [v0.5.4b5 tag](https://github.com/Kosztyk/resideo_native/commit/3dc9fb012f95838b2c3585b05de70f10c6505121). Its baseline Git tree matched the published tag before edits.

## T6R expiry selection for issue #24

The [b5 trace](https://github.com/Kosztyk/resideo_native/issues/24#issuecomment-8289514835) records a single successful PUT at 19:42:49 and six observations. Replaying a 10-minute, 22.5 °C request in b5 yielded an expected end of 19:52. The previous temperature and no hold on the first observation, followed by a hold ending at 19:50, reproduced all six mismatch lists. The original log does not include the step or the outgoing clock.

The Android 6.21.2 legacy reader maps `allowedTimeIncrements` to the minute picker used for a specific hold time. The app establishes which times can be selected. In b6, choosing the nearest supported end time, breaking ties toward the earlier minute and limiting the adjustment to five minutes and 25% of the requested duration are integration decisions. The T6R’s own rounding behavior remains unverified.

- With a simulated 5- or 10-minute increment, the same request sends one PUT for 19:50 and completes on the second observation. Both cases report an adjustment of −2 minutes and a difference of zero.
- Without an advertised increment, the request keeps 19:52. A 19:50 response remains unconfirmed and reports a difference of −2. The scheduler fallback is never used to authorize an adjusted boost.
- Tests cover expiry differences in both directions, a missing or malformed clock, incorrect hold status or target, a late failed read, a lost write response and protection against resubmission. Tests also cover local midnight, fractional time zones, clock changes, unsupported increments, oversized adjustments, delayed dispatch and a step change during authorization.
- The [T6R test guide](docs/HEATING_BOOST.md#test-on-one-thermostat) describes aligned and adjusted tests. A [later physical b6 test](https://github.com/Kosztyk/resideo_native/issues/24#issuecomment-8290105069) confirmed the adjusted 20-minute request and identified a limit on shorter requests. Local tests used synthetic responses and sent no commands to physical equipment.

## Local results for v0.5.4b6

| Check | Result |
| --- | --- |
| Python 3.14 and Home Assistant 2026.10.2, pinned dependencies | 1,734 tests and 133 subtests passed |
| Python 3.14 and Home Assistant 2026.12.4, additional test environment | 1,734 tests and 133 subtests passed |
| JavaScript and Chromium editor tests | 137 tests and 99 browser scenarios passed |
| Local HACS packaging, Python compilation and Ruff checks on integration and changed tests | Passed |

The 2026.12.4 test environment uses the b5 fixture adjustment described below. Pytest reported one warning about assertion rewriting for the preloaded `anyio` module. Test harness changes stay outside the release. The [beta workflow](https://github.com/Kosztyk/resideo_native/actions/workflows/validate.yml?query=branch%3Abeta) requires all five hosted checks including HACS and Hassfest to pass before publication.

# Resideo Native v0.5.4b5 verification

This beta starts from the [published v0.5.4b4 commit](https://github.com/Kosztyk/resideo_native/commit/84fe0a53448f94bef246dc0533952aae2a036bff). Its original source tree matched the tagged tree before changes.

## T6R temporary holds and heating boost

The [issue #24 follow-up](https://github.com/Kosztyk/resideo_native/issues/24#issuecomment-8286261593) confirmed that a T6R applied a boost on b4. The attached log recorded one HTTP 200 write and four successful account reads during the next 32 seconds. It contained no returned hold fields. The precise reason Home Assistant failed to confirm that particular request remains unknown.

The legacy Android 6.21.2 location reader passes `thermostatSetpointStatus` and `holdUntil` to `y9/w.k` separately from `nextPeriodTime`. The app's LyricTime reader uses hours and minutes and recognizes AM and PM. The Jasper reader validates clock fields before comparing local minutes. A different minute, malformed value, bare `TemporaryHold` or coincident schedule transition cannot confirm a timed hold. A fresh matching `HoldUntil` observation from the same thermostat can confirm a request even after a lost response.

The local HTTP test server received two complete b4 timed commands when it dropped a connection after reading the body. Under b5 it received one. The test verifies that session middleware and GET recovery still work. Heating-only Jasper mode, target and preset changes are also protected from automatic replay on disconnect or authorization renewal. The dual-mode tests retain the previous authorization behavior.

The Home Assistant script tests run the next action on a delayed matching observation and stop on a wrong expiry. Additional scenarios cover terminal read failures, late updates, cancellation, privacy, stale snapshots and the account poll completing after a local verification timeout. See [the testing and diagnostics guide](docs/HEATING_BOOST.md#test-on-one-thermostat).

**Follow-up** — The [physical T6R test on b5](https://github.com/Kosztyk/resideo_native/issues/24#issuecomment-8289514835) later reproduced an expiry mismatch. No live thermostat requests were made during local validation. The table below reports local checks. The [beta workflow](https://github.com/Kosztyk/resideo_native/actions/workflows/validate.yml?query=branch%3Abeta) requires all five hosted checks, including HACS and Hassfest, to pass before publication.

## Local results for v0.5.4b5

| Check | Result |
| --- | --- |
| Python 3.14 and Home Assistant 2026.10.2, pinned dependencies | 1,679 tests and 133 subtests passed |
| Python 3.14 and Home Assistant 2026.12.4, local test harness | 1,679 tests and 133 subtests passed |
| Node.js 24 and Chromium 158 | 137 editor tests and 99 browser checks passed |
| Local HACS packaging, version and release metadata, Python compilation | Passed |
| Ruff on the integration and changed tests | Passed |

The additional 2026.12.4 environment uses the same local adjustment to the test harness as b4. It loads Home Assistant first for its HTTP client aliases and updates a removed test fixture logger helper. Pytest reported an assertion-rewriting warning for the already loaded `anyio` module. The adjustment does not ship with the integration.

## Previous v0.5.4b4 verification

The starting point is the local v0.5.4b3 source archive. Its `custom_components` Git tree matched the v0.5.4b3 workflow pin, `d6bfea1c21cb2b97269c53c4571398dcdf6e54ab`. That build includes the v0.5.4b2 recovery changes.

### Original v0.5.4b4 implementation

[Issue #24](https://github.com/Kosztyk/resideo_native/issues/24) reports HTTP 400 on a T6R with v0.5.3. A loopback check of the v0.5.3 and v0.5.4b3 clients showed that both sent `TemporaryHold` to the hold endpoint with an unformatted next-period string when present. The simulated HTTP 400 checked error handling only. It does not establish which field the cloud rejected.

In the legacy Jasper branch of Resideo Android 6.21.2, the hold-time picker selects `HOLD_UNTIL`. The heating path in `y9/u.E` and `y9/w.i` passes the heating target, `HoldUntil` status and local `HH:mm` expiry to `SetpointWithStatus`. The app uses the v2 heating setpoint endpoint. The hold-only route in the same dispatcher serves FlyCatcher and Storm.

The [validation workflow](.github/workflows/validate.yml) covers packaging, Python and Home Assistant, editor and browser tests, HACS and Hassfest. See the [beta runs](https://github.com/Kosztyk/resideo_native/actions/workflows/validate.yml?query=branch%3Abeta) for results by commit. Previous beta results below refer only to their named versions.

The [acceptance test](docs/HEATING_BOOST.md#test-on-one-thermostat) checks the preset, the two-hour boost, expiry and early cancellation. The later T6R report confirmed a working boost with a confirmation error. It did not establish the preset, expiry and cancellation results.

## Local results for v0.5.4b4

| Check | Result |
| --- | --- |
| Python 3.14 and Home Assistant 2026.10.2 with the pinned test dependencies | 1,592 tests and 133 subtests passed |
| Python 3.14 and Home Assistant 2026.12.4 with a local test fixture adjustment | 1,592 tests and 133 subtests passed |
| Node.js 24 and Chromium 158 | 137 editor tests and 99 browser checks passed |
| HACS packaging, version and release metadata, Python compilation | Passed |
| Ruff on the integration and changed tests | Passed |

The 61 new cases exercise the HTTP request and the Home Assistant actions with a simulated Resideo account. They cover delayed or mismatched readback, rejected writes without replay, changes while commands wait, thermostat units and limits, expiration across midnight, daylight saving transitions and very short boosts.

The additional 2026.12.4 run used Home Assistant’s own dependencies and the 0.13.373 test fixtures with a local update for the removed logger cleanup helper. Home Assistant loaded first to initialize its HTTP client aliases. Pytest reported one warning about assertion rewriting for the already loaded `anyio` module. This test environment change is outside the integration and the pinned CI setup.

## Previous v0.5.4b3 verification

This local build starts from [v0.5.4b2](https://github.com/Kosztyk/resideo_native/commit/d8fb3b0283b62c99bb85ec5f18c4c47614a89085). The original integration tree matched the b2 workflow's pinned Git tree. The v0.5.4b3 workflow pins the new integration tree and retains all five validation jobs.

## Local results for v0.5.4b3

| Check | Result |
| --- | --- |
| Python 3.14 and Home Assistant 2026.10.2 | 1,531 tests and 133 subtests passed |
| Python 3.14 and Home Assistant 2026.12.2 | 1,531 tests and 133 subtests passed |
| Node.js 24 and Chromium 158 | 137 editor tests and 99 browser checks passed |
| HACS packaging, version and release metadata, Python compilation | Passed |
| Ruff on the integration and changed tests | Passed |

The December compatibility run uses the existing October test harness with Home Assistant loaded before pytest. Pytest reported an assertion rewriting warning for the previously imported anyio module. A wider Ruff scan found 165 existing findings in unchanged tests and tooling, down from 167 on the same scan of b2. It found no new issues.

### What the checks cover

- In a Bucharest midnight rollover, the simulated cloud omitted the new day's reading. The Today sensor kept its new reset across an entry reload and remained unknown. Home Assistant Recorder then counted the first 0.25 h exactly once. A separate test covered a real zero and different arrival times for heating and cooling. The tests also cover unavailable devices, report errors, missing previously reported data and the existing shared GET retry limit.
- In both Home Assistant versions the translated pending labels loaded in English, German and Romanian. The [Markdown card](docs/RUNTIME.md#waiting-for-todays-report) rendered a pending message, 0 h, a positive reading and the unavailable state.
- Two local processes used Home Assistant's file logger with the same log path. Three simulated DNS errors produced one sanitized warning. The second process found the exception class in the rotated log. Home Assistant OS uses its own log retention. The integration does not create its own log file.
- These local tests use simulated devices and cloud responses. The hosted HACS and Hassfest jobs and live thermostat testing are separate checks.

## Previous v0.5.4b2 verification

The beta starts at [v0.5.4b1](https://github.com/Kosztyk/resideo_native/releases/tag/v0.5.4b1). The [field report for issue #22](https://github.com/Kosztyk/resideo_native/issues/22) describes seven successful retries after DNS failures on account polls in beta 1. The tester also recorded missing thermostats while all HTTP statuses were 200. Those are separate observations. A DNS change and a gap in the counters prevent attributing the entire improvement to the integration.

## Missing thermostat recovery

- The Home Assistant tests cover two thermostats, one with hot water. They check a successful recovery, persistent absence, and a disconnect during the supplemental GET, each with grace set to 120 seconds and disabled. Affected controls and schedule reads are blocked while the other thermostat can still read its schedule. A listener refresh during the wait keeps the display available.
- Protocol cases cover multiple missing devices, different omissions on successive responses, failed and interrupted reads, identity conflicts, location and model changes, rate limits, superseded observations, cancellation, ownership and authentication renewal. A transport retry or a replay after HTTP 401 uses the same one extra account GET. Separate schedule requests and writes have no new retry.
- A local aiohttp 3.14.5 HTTP server served five account polls with seven GETs. The two delays measured 2.004 and 2.003 seconds. The first retry recovered the missing parent. The second left it absent. The following regular poll still omitted it without another retry. The final poll restored both thermostats. The new counters recorded two attempts, one success and one failure.
- The previous beta's frontend URLs are still served. The scheduler, profile, room sensor, authentication, offline grace and command tests run alongside the new cases.

The [first hosted run](https://github.com/Kosztyk/resideo_native/actions/runs/52021449204) exposed a clock mismatch in two grace tests. The client timestamp used runner uptime while the tests used a simulated grace clock. Both now share a single monotonic clock. The tests retain their original deadlines and check the exact simulated time of the first omission.

## Local verification

| Check | Result |
| --- | --- |
| Python 3.14.11 and pinned Home Assistant 2026.10.2 | 1,527 tests and 133 subtests passed |
| Python 3.14.11 and Home Assistant 2026.12.3 | 1,527 tests and 133 subtests passed |
| Node.js 24 editor logic | 137 passed |
| Chromium 158 with simulated Home Assistant | 99 passed |
| Component and changed test lint, compilation, repository packaging | Passed |

The December compatibility run uses unmodified Home Assistant core and the previously described October test plugin with a deferred import for its obsolete logger helper. Home Assistant loads before pytest. Pytest reports one warning about assertion rewriting for the already loaded anyio module.

The checks use synthetic data and a loopback server. They do not measure recovery on a physical installation. The [beta test guide](docs/OFFLINE_GRACE.md#testing-v054b2) covers a 48–72 hour comparison. The [prerelease](https://github.com/Kosztyk/resideo_native/releases/tag/v0.5.4b2) links to the exact GitHub validation run, including HACS and Hassfest.

---

# Resideo Native v0.5.4b1 verification

This beta is based on [v0.5.3](https://github.com/Kosztyk/resideo_native/releases/tag/v0.5.3). The tests simulate the account in [issue #22](https://github.com/Kosztyk/resideo_native/issues/22). They do not establish why the reporter's connections drop or how many failures will recover on a live installation.

## Local checks

| Environment | Result |
| --- | --- |
| Python 3.14.11 and pinned Home Assistant 2026.10.2 | 1,482 tests and 133 subtests passed |
| Python 3.14.11 and Home Assistant 2026.12.3 | 1,482 tests and 133 subtests passed |
| Node.js 24 editor logic | 137 passed |
| Chromium 158 with simulated Home Assistant | 99 passed |
| Ruff on the integration and changed tests, compilation and repository packaging | Passed |

The [first hosted run](https://github.com/Kosztyk/resideo_native/actions/runs/51479381585) installed habluetooth 10.0.1. The Home Assistant test fixture could not patch `habluetooth.util.recover_adapter`, so setup failed before any test ran. The test requirements now pin habluetooth 9.0.0, matching the passing local environment. This only affects the test harness. The integration has no new runtime dependency.

The December compatibility run uses unmodified Home Assistant core with the October test plugin. The harness defers an obsolete private logger import in an unused helper and loads Home Assistant before pytest. Pytest reported one warning about assertion rewriting for the already loaded anyio module.

## Account poll recovery

- Forty new cases cover recovery and failure, timeout and HTTP exclusions, rate limiting, authorization, privacy, cancellation, reloads and overlapping reads. The Home Assistant cases exercise two thermostats and hot water with grace at both 0 and 120 seconds. During retry, listener updates keep the entities available while temperature commands and schedule reads are blocked. The tests check the actual readings, diagnostics, subsequent recovery and actions.
- A separate local HTTP server running with aiohttp 3.14.5 dropped real connections and cut bodies short after HTTP 200. One disconnect on a reused connection recovered inside aiohttp. After two drops, the integration saw a disconnect and recovered about two seconds later. An incomplete body also recovered after two seconds. Two consecutive incomplete bodies exhausted the retry, and the next poll succeeded.
- Counters reflect integration attempts. The HTTP library can retry internally. No shared Home Assistant connection settings changed. The tests contacted no Resideo account and sent no physical commands.

The [beta workflow](https://github.com/Kosztyk/resideo_native/actions/workflows/validate.yml?query=branch%3Abeta) requires packaging, runtime, browser, HACS and Hassfest checks before publication. See the [prerelease](https://github.com/Kosztyk/resideo_native/releases/tag/v0.5.4b1) for the exact run and the [test guide](docs/OFFLINE_GRACE.md#testing-v054b1) for a 48–72 hour comparison.

---

# Resideo Native v0.5.3 verification

## What the tester confirmed

The [issue #21 reporter](https://github.com/Kosztyk/resideo_native/issues/21) confirmed scheduling on all four North American T6 Pro thermostats, agreement with the app and saving a local profile. They edited one period on one unit, confirmed it in the app, restored the original temperature and checked the app again. The other three units were unaffected. Live profile application and scheduled transitions remain unverified. The release tests used simulated devices and sent no commands to an installed thermostat.

The [issue #20 follow-up](https://github.com/Kosztyk/resideo_native/issues/20#issuecomment-7778388122) documented five days of Permanent Hold on one T10 Pro with scheduling paused, including a restart. The [Geofencing test](https://github.com/Kosztyk/resideo_native/issues/20#issuecomment-7632981271) returned Temporary Hold. This supersedes the earlier open-status notes in the historical validation records. The test did not cover an active timed transition.

## Release candidate checks

| Local check | Result |
| --- | --- |
| Python 3.14.11, pinned Home Assistant 2026.10.2 | 1,442 tests and 133 subtests passed |
| Python 3.14.11, Home Assistant 2026.12.2 compatibility run | 1,442 tests and 133 subtests passed |
| Node.js 24 editor logic | 137 passed |
| Chromium 158, simulated Home Assistant | 99 passed |
| Component and changed Python test lint, compilation and repository packaging | Passed |

The unchanged beta also passed 1,419 Python tests, 133 subtests, 135 editor tests and 99 browser checks. Additional regression cases cover incomplete backups, first-week profile creation, missing or conflicting device labels, automatic changeover limits, reactivated periods, target rounding and the Celsius input grid. Home Assistant HTTP tests cover the previous beta and stable editor URLs.

The login test server now allows both IPv4 and IPv6 loopback. This resolves the 12 warnings seen when the beta's local login client tried IPv6. The separately installed December environment uses the October test plugin with the obsolete private logger import deferred until the unused logger helper is called. Home Assistant loads before pytest for compatibility with the December HTTP and schema modules. Pytest reported an assertion-rewriting warning for the already loaded anyio module. The compatibility run used the same tests and unmodified Home Assistant core.

The [GitHub validation workflow](https://github.com/Kosztyk/resideo_native/actions/workflows/validate.yml?query=branch%3Amain) runs packaging, Python, editor and browser tests, HACS and Hassfest. The [v0.5.3 release](https://github.com/Kosztyk/resideo_native/releases/tag/v0.5.3) links the exact run and commit. See the [release notes](RELEASE_NOTES_0.5.3.md) for user-facing changes.

## T6 Pro evidence

The comparison used the supplied Resideo Android 6.21.2 APK, SHA-256 `07ebff6f684f49df74c3ffe5dfd86ecbdfd820674b06a3eb3cb1d5a5a9d2b6b8`. Neither the app nor its extracted files are included.

| Android reference | Behavior checked |
| --- | --- |
| `y9/p.onData`, `y9/p.i`, `y9/p.h` | Read the existing subtype and serialize a Timed NA week for the selected thermostat |
| `y9/w.l`, `la/c.t`, `ca/c.a` and `ca/c.b` | Default missing increments to 15 minutes, distinguish the 10-minute EMEA path, expand first-week templates |
| `V9/a`, `Y9/a.a`, `Y9/a.c`, `Ja/f.F`, `ga/a` | Jasper named slots, active and cancelled periods, both setpoints and no free-form custom slot creation |
| `ef/c.S` and `ef/c.A0` | Location template GET and thermostat schedule PUT |

Automated coverage includes changing only cooling, mixed heating and cooling edits, time changes, disabled periods, Fahrenheit and Celsius conversions, device limits, template changes, profile persistence, identical names across properties, backups, stale revisions, mismatched readback, inactive routine preservation and existing T6R, T9/T10 and domestic hot-water behavior.

The integration uses the Home Assistant editor. It requires a user to resolve conflicting targets before saving and keeps complete schedule deletion, dual-mode geofencing and status changes in the Resideo app. It cannot establish exact live payload compatibility without the affected device data.

## Previous v0.5.2 verification

The stable package retains the thermostat, scheduling, availability and Recorder logic of v0.5.2b8. Changes for promotion cover version identifiers, frontend compatibility, tests, documentation and the release workflow.

- The local Python 3.14 and Home Assistant 2026.10.2 suite passed 1,337 tests and 133 subtests, including the FlyCatcher reversal tests. The socket harness reported 12 IPv6 loopback warnings. Local packaging, compilation and component Ruff checks passed.
- All 127 JavaScript tests and 94 Chromium checks passed using simulated Home Assistant responses.
- A read-only check on a Jasper installation running b8 and Home Assistant 2026.12.1 found fresh readings and healthy runtime recovery. The [#19 reporter](https://github.com/Kosztyk/resideo_native/issues/19) separately verified grace and hot-water behavior on b7.
- [Issue #20](https://github.com/Kosztyk/resideo_native/issues/20) still needs a physical T10 test through a schedule change. No physical T10 claim follows from the Jasper check or simulated responses.

Hosted HACS and Hassfest results belong to the exact GitHub commit. Check the validation run linked from the published release. The sections below document earlier builds.

---

# Resideo Native v0.5.2b8 verification

10 December 2026 · Manual beta based on the supplied b7 source (SHA-256 `36509c2522ad76332d79311286d75ebfd5c68fad2d64eb52e70478a4a37a8b31`).

| Local check | Result |
| --- | --- |
| Python 3.14.10, Home Assistant 2026.10.2, pinned custom-component harness | 1,337 tests and 133 subtests passed |
| JavaScript | 127 tests passed |
| Chromium 153, simulated Home Assistant | 94 checks passed |
| Ruff 0.17.2 on the installed integration | Passed |
| Compilation, local packaging and metadata | Passed |

The Python suite emitted 12 loopback warnings. The socket test harness blocked IPv6 localhost attempts while permitting IPv4 localhost. The two b7 failures are covered. An unavailable entity with grace disabled can be skipped by Home Assistant. Tests assert that no write occurs and that direct authorization fails. Frontend tests include the older b6 and b7 aliases.

Additional timing checks used the actual 15-second delay in the Home Assistant harness with simulated T10 responses. After Auto and a 63–85°F range, a stable permanent request passed. A reversal on the second observation raised a service error without repeating the write. Regression tests also cover an intervening downgrade, late first match, missing family evidence, Auto limit changes during authorization, conflicting records in either order, zone connectivity, readdressed identities and grace input validation.

Reproduce the automated checks with the pinned requirements, `python -m pytest -q`, `ruff check custom_components`, `python tools/check_repository.py`, `npm ci`, `npm test`, `npx playwright install chromium` and `npm run test:browser`.

## Remaining verification

The [#19 reporter](https://github.com/Kosztyk/resideo_native/issues/19) verified the b7 grace and hot-water behavior. No physical device was changed during this b8 build. [Issue #20](https://github.com/Kosztyk/resideo_native/issues/20) remains open pending the [T10 hardware retest](docs/FLYCATCHER_HOLD.md), including the next scheduled transition. Hosted HACS and Hassfest have not run for this manual beta. Earlier results below describe their respective builds.

---

# Resideo Native v0.5.2b7 — Verification

Baseline: exact v0.5.2b6 source ZIP SHA-256 `048643acfdcbae01eb67894cd80161e0bdd993bc8217bc8ee3d3f332dca6ead8`. Supplied Android 6.21.2 APK SHA-256 `07ebff6f684f49df74c3ffe5dfd86ecbdfd820674b06a3eb3cb1d5a5a9d2b6b8`.

- Direct DEX inspection of `y9/u.E`, `y9/u.o`, `y9/w.a,d,f,g,i,j`, `Dd/d.f`, `DeviceResponse.<init>` and the DHW response model/consumer informed the request and observation changes. Preset-only commands use the dedicated native route; the HA explicit permanent temperature preference and bounded verification are integration-specific. Ambiguous expiration, vacation, schedule, identity or connectivity is rejected, not fabricated. No claim that the original cloud failure is fixed on hardware.
- Local offline regression: 916 Python tests and 133 subtests passed; 127 JavaScript tests passed. 13 command-sequencing scenarios and 6 grace lifecycle scenarios passed with actual component code and simulated HA boundaries. Permanent-to-temporary downgrade and wrong expiry produce errors without write replay. Updated earlier combined-request tests reflect the superseding APK-backed protocol; valid Auto fixtures now report both existing setpoints. Existing deadband and capability assertions are retained.
- Beta 6 DHW identity handling, optional diagnostics, startup, runtime and Recorder modules unchanged. Strict connectivity and heating completeness now apply even when grace is disabled. Normal Jasper command payload and refresh logic remain unchanged.
- Full pinned HA/Recorder/browser harness and hosted HACS/Hassfest are not validated here. Permanent hold still requires T10 hardware testing and verification after the next schedule transition; DHW requires reporter comparison. No server or GitHub changes.

---

# Resideo Native v0.5.2b6 — Verification

Baseline: exact v0.5.2b5 full-source archive (SHA-256 `457dfcc50a373609647ae0778e805a601d58f8481b95702afc1472d4de1a6718`). No files or services changed on GitHub or Home Assistant.

## Reported symptom and correction

Ryan's beta 4 diagnostic for issue #19 at 09:02 UTC shows a populated response rejected on root deviceID, nonblank nonzero string, no known match; known parent internal ID and public DHW zone ID, missing DHW internal ID. The real value and remaining response were not supplied. Earlier hardware-tested v0.3.1/v0.4.1 accepted the device-scoped legacy DHW route without interpreting root metadata as a hardware assignment. The new compatibility rule treats the unmatched root value as opaque response metadata, not a discovered module identity, and only allows it for compatible timed Jasper DHW responses, with pinned live target and no current/retained identity conflict. No write routing or payload changes. Raw revisions cover the response, the same opaque value is required through readback, and saved profiles bind a digest of it. Explicit conflicts and stale commands remain blocked. If the cloud actually misroutes an unknown device ID, the identifier alone cannot independently prove identity. The real account still needs read-only comparison with the official app before a reversible write test. Optional diagnostics remain unchanged and opt-in. No new settings, extra polls, or automatic write retries. An old saved profile from a different identity observation may require recreation from a fresh read rather than being silently re-bound.

## Executed local tests

- Exact beta 5 fails the new reporter-shaped HTTP 200 reproduction with the same ScheduleTargetChanged exception. Expected baseline failure only; beta 6 passes the identical test with diagnostics on and off.
- 809 pure Python tests, 133 subtests passed (39 new cases). 166 focused DHW tests passed, including full real-client mocked read/modify/readback, known foreign identities, conflicting nested metadata, revision/profile changes, token-boundary conflicts, explicit empty schedule and opt-in privacy.
- 127 JavaScript tests passed. Ten retained FlyCatcher sequence scenarios passed; six retained grace lifecycle scenarios passed with simulated Home Assistant boundaries and real asyncio. These are not physical hardware tests.
- Nine packaging/evidence unittest cases and standalone packaging validation passed. Python compilation, JSON/YAML, frontend syntax, versioned editor aliases, archive CRC and exact source/install entry consistency checked.
- Three functional installed files changed; five version/asset compatibility files changed; 55 of 63 component files byte-for-byte unchanged. No change to beta 5 set_mode, set_temperature, set_hold, grace, optional diagnostic instrumentation, native command bodies, startup or Recorder logic.
- The full pinned HA harness, browser automation, hosted HACS/Hassfest and real T6R/T10 tests remain unexecuted. No assertion about actual cloud acceptance or the identity of the DHW module is made.

See the historical validation notes for the maintainer's Jasper / Lyric T6 Pro firmware 6.0.1.50 and blank sw_version evidence. Prior hardware and simulated results are not fresh beta 6 hardware validation.

---

# Resideo Native v0.5.2b5 — Verification

Baseline: exact v0.5.2b4 source archive, SHA-256 `f410acb5b3f6b11a35b5958d26eee4d6018b9d6426bff241feadd14ba4e92b8b`.

## Scope

Functional candidate for issue #20. FlyCatcher Permanent Hold in Heat/Cool/Auto is sent with the current active setpoint(s) via the already implemented native temperature endpoint. A fresh discovery read, pinned identity/units/settings and authorization/generation checks protect against stale setpoint replay; original wire temperatures are preserved. Off keeps the standalone hold route. The client preserves an existing PermanentHold on temperature changes. Jasper payloads and refresh behavior are unchanged. No new setting or diagnostic subsystem. The original FlyCatcher APK's standalone hold logic was not available for independent reinspection. The alternative command is not hardware-confirmed; no claim that the actual T10 backend accepts it is made.

FlyCatcher mode, temperature and preset commands wait for actual post-write observations. They share per-target sequence locks, reuse account readback observations, reject queued calls following failure, and report unconfirmed outcomes as errors. No automatic replay of accepted writes, no cached readback, no recurring enforcement or forced schedule mode changes. The verification budget is 75 seconds after acceptance, with up to four full account reads; permanent hold adds a fresh preflight. Existing cooldown and global native write lock remain. Other controls and app-side operations can still independently change a hold after confirmation.

## Local validation

- 770 Python tests and 133 subtests passed (48 new protocol/matching cases, retained all 722 previous pure tests). Runner bypasses the HA-dependent initializer and selects pure modules; synthetic HTTP and existing loopback fixtures, not a physical thermostat.
- 127 JavaScript tests passed.
- Ten isolated real coordinator/climate/client scenarios passed with simulated HA boundaries and delayed/ignored cloud observations. Includes the issue #20 sequence, preservation of permanent hold, all three ignored actions, rejection of queued dependencies, independent thermostats, replacement, stale grace display, rate limits and matching but non-fresh data.
- Six previous coordinator grace lifecycle scenarios passed.
- Nine packaging/evidence unittest cases and standalone packaging validation passed. Python compilation, JSON/YAML, frontend syntax and versioned editor aliases checked.
- The intermediate packaging test detected missing beta 5 release notes; after adding them, the final suite is green.

## Outstanding

Four new pinned Home Assistant service regression tests are included, but the pinned HA harness is unavailable in this container; these and all other HA-dependent tests, browser tests, hosted HACS/Hassfest and real T10 tests remain unexecuted. In particular, actual PermanentHold acceptance and persistence across a scheduled transition remain unverified. DHW reporter confirmation remains pending. No changes were made to GitHub or the user's Home Assistant server.

---

# Resideo Native v0.5.2b4 — Opt-in DHW identity diagnostics

Based on the exact beta 3 source archive (`56c164215719daa8c38b2ee1f222fb25ba8908d1534e806c6b45380e9324bbf7`). Restored the sanitized identity evidence from beta 2, using beta 3's existing validator logic. New per-account option `dhw_identity_diagnostics` defaults to false. Both native and scheduler settings expose it; ordinary account reload applies the change, discarding the old in-memory history. With diagnostics off, the DHW evidence helper is not called, no identity observations are counted or logged, and the previous regular request and availability observations remain intact.

## Executed locally

- 722 offline Python tests, including 44 restored/adapted/new opt-in diagnostic tests and all 83 beta 3 legacy compatibility cases, plus 133 subtests. Focused DHW run: 127 passed.
- 127 JavaScript tests, including settings persistence and disabling the diagnostic toggle.
- 9,744 direct comparisons against the exact beta 3 validator: both opt-in settings yield identical acceptance/rejection, exception messages, target evidence and revisions for the tested responses and sequential reads. No matching conditions changed.
- Six isolated coordinator/client lifecycle scenarios; grace expiry, recovery and command protection preserved.
- Local HACS packaging checks, 9 packaging/evidence unittest cases, Python compilation, JavaScript syntax, JSON/YAML parsing. No actual hosted check executed.

The local runner bypasses the HA-dependent initializer and uses the existing mock HTTP response helper without loading HA fixtures. The isolated coordinator probes use minimal simulated HA boundaries. The full pinned HA harness, native options-flow/diagnostics-export tests, Playwright browser, and hosted HACS/Hassfest have not run here. Hardware confirmation of Ryan's persistent DHW read failure is pending. No changes were made to GitHub or the user's server.

---

# Resideo Native v0.5.2b3 — DHW functional compatibility correction

## Baseline and comparison

Based on v0.5.2b1 source (SHA-256 `62bdf118567a9311690f8eabe7d37b87895eb4a44f0ce59444ee0bc838a70f11`). The actual v0.3.1 and v0.4.1 tagged `protocol/schedules.py` were inspected: both use the same parent-scoped DHW endpoint and validate schedule structure without requiring assignment metadata. Ryan reported successful real DHW reads, Sunday edits, restoration and ten-minute granularity in [issue #4](https://github.com/Kosztyk/resideo_native/issues/4#issuecomment-6451958914). This does not establish which response metadata is currently rejected on his account.

## Correction and evidence

A synthetic populated DHW routine with `deviceIDs: []` reproduced the exact ScheduleTargetChanged error on beta 1 before the fix. For recognized DHW timed responses only, the functional patch allows absent/default assignment metadata and internal-ID aliases independently known from the parent/zone. Existing accepted assignment-list behavior remains; the new fallback does not accept a foreign non-default identifier. Heating validation is unchanged. The live parent/zone checks, target revision, exact GET/PUT address, payload construction and bounded readback are unchanged. No diagnostic-only DHW additions from beta 2, no extra requests, no new control paths.

- 83 new parameterized regression cases (root/nested metadata, read/edit/readback, known aliases, malformed/foreign scope, profile application, replacement and heating isolation).
- 149 focused tests passed, including existing schedule-scope tests. The before/after failure/pass logs are included.
- 678 offline Python tests and 133 subtests passed; 126 JavaScript tests passed. Six isolated coordinator/client lifecycle scenarios passed using real asyncio timers and simulated HA boundaries.
- Local HACS packaging checker and nine packaging/evidence unittest cases passed; Python compilation and JSON/YAML syntax validation passed. Archive integrity and source/install consistency checked.

The local runner bypasses the HA-dependent package initializer and loads the original mock HTTP response helper without importing HA fixtures; it does not execute the full pinned Home Assistant harness. The physical T6R, Playwright browser, and hosted HACS/Hassfest checks remain outstanding. Ryan's exact response is unknown, so the patch corrects the reproduced compatibility failures, not an independently verified hardware incident. No changes were made to GitHub or the user's server.

---

# Resideo Native v0.5.2b1 — issue #19 follow-up validation

- Baseline: published v0.5.1 commit `66f0ea097b63fa2ae0e0025809c0f4072672a6bb`. The extracted full-source archive's 205 Git blob hashes/path set match the retrieved Git tree fingerprint (`d40cf2ef`).
- Locally executed 595 pure/offline Python tests and 133 unittest subtests, plus 126 JavaScript tests. The local pure-test runner skips the HA-dependent package initializer, uses the original mock HTTP response helper without importing its HA fixtures, and does not install the pinned HA harness. Loopback protocol tests execute real local HTTP calls; other protocol tests use simulated responses.
- Six isolated coordinator/client lifecycle scenarios passed using real asyncio timers and a minimal HA publication/registry boundary double. Covered missing parent, no stale writes, independent devices, expiry without polling, filtered identity conflict, missing units, GET 408, terminal authentication and registry ownership changes. This is not a full HA runtime test.
- Added permanent Home Assistant lifecycle tests for omission/expiry/recovery/diagnostic slots and omitted units, updated the previous immediate-removal expectation, and retained the existing test for absent DHW zones. These HA-dependent tests have not executed locally because the pinned Python 3.14/HA harness is unavailable. The actual Playwright browser suite and hosted HACS/Hassfest are also outstanding. No live hardware test was performed for this beta.
- The original reporter's 31-second outage has not been conclusively attributed to a particular response. The corrected paths are synthetic reproductions; no physical success claim is made. Startup and Recorder logic from beta 2 is unchanged. The separate hot-water identity issue is not fixed.

# Resideo Native v0.5.1 validation — December 8, 2026

The production source is derived from the exact v0.5.1b2 full-source archive (SHA-256 `31d28113b9303b6db5f789d2efd14e2eb38b2c7390b1842af3a59d7a19363362`). It includes the v0.5.0 published baseline and subsequent documentation changes through main commit `80bcda3d7c25a66a2b9f7e79d22aede4eb9a1c1e`. The promotion changes only release/version metadata, frontend asset version identifiers and legacy beta aliases, documentation, release automation and compatibility tests. The native protocol, offline cache, command guards, Recorder recovery and startup lifecycle implementation are unchanged from beta 2.

## Live beta 2 verification (not a new stable installation)

| Observation | Result |
| --- | --- |
| Config entry | Loaded; 13/13 entities available |
| Main account update | Successful; 11/11 observed session/location/schedule requests HTTP 200 |
| Grace period | 30 s; online, fresh, no active grace or offline reason |
| Saved profile | Matched |
| Initial schedule reads pending | 0 |
| Setup time | 13.536 s vs 27.815 s on the previous beta 1 restart |
| Entity platforms | 11.046 s vs 26.906 s |
| Recorder commit barrier | 1 completed, 16.410 s |
| Recorder reads | 4 completed; last 17.8 ms, maximum 17.9 ms |
| Recorder recovery pending / withheld totals | None |
| Heating durations | Today 2.65083 h; yesterday 3.90917 h; week 6.56 h; month 27.07333 h; last month 61.11194 h; year 241.04583 h — unchanged across restart |
| Observed operational warnings | No switch-platform or Recorder-recovery warnings in the inspected session; standard custom-component loader warnings only |

These measurements describe one observed restart, not a controlled benchmark. Commit synchronization remains necessary and can delay totals. No actual offline interval, T9/T10 write, room sensor operation or DHW operation was exercised in this beta 2 session. Physical reporter confirmation for issue #19 is pending.

## Production candidate local validation

- 567 offline Python tests and 133 subtests passed (including 9 packaging/evidence tests and the added beta asset alias check).
- 126 JavaScript tests passed.
- 10 isolated profile storage/manager tests, 4 coordinator/entity grace-period boundary scenarios and 6 startup lifecycle scenarios passed using the actual integration implementation with simulated HA boundaries.
- Local HACS packaging metadata validation, JSON/YAML, Python compilation and JavaScript syntax passed. This is not the hosted HACS action.
- The actual embedded release gate accepted all five successful jobs and rejected failed, skipped, missing, duplicate and still-running job results (six offline gate scenarios).

The full pinned HA 2026.10.2 / Recorder suite requires Python 3.14 and the pinned test harness, unavailable in the preparation environment. Browser tests require Playwright/Chromium. Hosted HACS, Hassfest and complete CI have not yet been executed for this candidate. All five hosted jobs must pass on the exact current main commit before publication. The release workflow and deployment script enforce this. No GitHub push, tag or release is claimed here; the release notes will be augmented with the actual successful run at publication. See [publication instructions](HACS_PUBLISHING.md).

Historical validation follows.

# v0.5.1b2 validation — December 8, 2026

Baseline: exact v0.5.1b1 full-source archive (SHA-256 `793360d074858e3916e27a0c2a1d1d00c94fc47609600e35f26dcf6832eb8671`). No live changes. HA Recorder startup contract reviewed against Core 2026.10.2 and 2026.12.1 (`async_at_started`, `_wait_startup_or_shutdown`, `async_block_till_done`). The initial schedule read no longer runs in `update_before_add`; only verified mode observations are exposed. A Recorder barrier is still mandatory for restored recorded totals.

Executed locally: 566 offline Python tests, 133 subtests, 126 JavaScript tests, 10 isolated profile storage/manager tests, 4 coordinator/grace boundary scenarios and 6 new startup lifecycle boundary scenarios (actual implementation with simulated HA registration, bus and I/O; real asyncio tasks/timers). Compilation, packaging, version synchronization and archives verified. The pinned real HA/Recorder suite and hosted HACS/Hassfest require separate validation. Browser tests are not claimed for this beta. Real startup performance and post-start Recorder latency must be measured after installation. No assertion of zero bugs or guaranteed warning elimination. See release notes and accompanying validation evidence.

Historical validation follows.

# Resideo Native validation

## v0.5.1b1 manual beta — issue #19

The starting repository is exactly GitHub main commit `80bcda3d7c25a66a2b9f7e79d22aede4eb9a1c1e` (Git tree `58f7b145b08fc422cc053ab5719a8009a38ab3d5`, reproduced using Git's content-addressed tree hashing on all 198 baseline files). It contains the released v0.5.0 commit `abc80192419630a8bfd46bc74960749494b46017` plus the two documentation commits. The published v0.5.0 had all five hosted jobs pass; those historical results are not beta 1 results.

| Current candidate check | Result |
| --- | --- |
| Offline Python protocol/recovery/cache/metadata subset | 565 passed, 133 subtests passed (29 new grace tests) |
| JavaScript unit tests | 126 passed (2 new tests) |
| Isolated profile manager/store boundary | 9 passed |
| Isolated coordinator and actual entity methods with simulated HA boundary | 4 scenarios passed; real asyncio expiry timer, raw state, offline commands, reconnect, auth and unload |
| Packaging, version consistency, compileall, JS syntax, JSON/YAML/PNG integrity | Passed |
| Full pinned Home Assistant regression suite, including new lifecycle and options tests | Blocked: Python 3.14/HA/pytest-homeassistant-custom-component unavailable; collection errors, not executed assertions |
| Real browser acceptance suite | Attempted with installed Playwright core 1.57 and Chromium 144; local navigation blocked (`ERR_BLOCKED_BY_ADMINISTRATOR`), no browser acceptance results |
| Hosted HACS/Hassfest and production release | Not run or published |
| Physical beta installation/restart and reporter's brief Wi-Fi outage | Not tested |

Protocol subset uses the existing offline runner, with the HA package bootstrap and unrelated HA fixture imports replaced only for the protocol tests. The isolated coordinator runner models HA listener semantics and uses actual integration methods and asyncio timers, not real HA. New actual HA tests are included for default policy, independent targets, stale command rejection, expiry between polls, auth after transient failure, unload/reload, explicit removal and options preservation. They remain to be executed in the pinned harness.

Scope is availability presentation and write gating, settings and associated frontend guards, diagnostics and documentation. No thermostat command payload or runtime aggregation/recovery logic was changed. Do not remove the integration entry to test. See [offline-grace physical test plan](docs/OFFLINE_GRACE.md).

## v0.5.0 release validation

The production-version source promotes v0.5.0b8 without changes to functional code. On the maintainer’s Jasper thermostat running beta 8 with Home Assistant 2026.12.0, the integration loaded in 9.17 s, 13 entities and 10 actions were present, the saved profile matched, and cumulative runtime reset timestamps and reported coverage survived the restart. The four cumulative totals recovered about 44 s after receiving the cloud reports; four recovery-delay warnings were recorded. This known limitation remains. Earlier beta results below are historical. Hosted packaging, full Python/HA tests, editor/browser tests, HACS and Hassfest must pass on the exact release commit before publication. The release workflow appends the actual successful run and SHA to the GitHub release notes.

## v0.5.0b8 corrective beta — 2026-12-05

The original beta 7 archive is the baseline. Beta 8 changes Recorder recovery only, plus version metadata and related tests/documentation. Executed locally under Python 3.13: **535 Python tests and 133 subtests passed**, including 13 recovery-worker tests; **124 JavaScript tests passed**; **8 isolated profile tests passed**. Local packaging checks and compilation passed. The full Home Assistant suite could not collect because Home Assistant and the pinned test harness are not installed (49 collection errors). The browser suite could not start because Playwright is unavailable. Hosted HACS/Hassfest and a physical beta 8 restart were not run. The three-pass manual semantic review of every file remains incomplete; the file-level comparison and structural checks are not equivalent to a complete review. This candidate is not production-certified.


## v0.5.0b7 corrective beta — 2026-12-05

The beta 6 source archive is the baseline. Beta 7 changes only runtime recovery and version metadata in the installed component. Added shared-worker tests and a Home Assistant Recorder lifecycle regression. Actual beta 7 installation and restart are not performed; the available server connection permits read-only component inspection. Python 3.14 and the pinned Home Assistant harness are unavailable here. The prior beta 6 test results below are historical. See the accompanying beta 7 verification report for executed checks and limitations.

## v0.5.0b6 candidate validation — 2026-12-05

**Not production-certified.** The offline candidate is based on the verified original beta 5 archives. No running thermostat or GitHub repository was changed.

| Check | Result |
| --- | --- |
| Protocol-only Python regression subset (31 modules) | 522 passed, 133 subtests passed |
| Isolated profile manager/store boundary probes | 8 passed (including lifecycle, re-opened storage, freshness, concurrency, rate-limit and removal checks) |
| JavaScript unit tests | 124 passed |
| Local repository metadata, packaging and compilation | Passed |
| Full Home Assistant Python test suite | Blocked: Python 3.14 and the pinned Home Assistant test harness unavailable in this environment |
| Playwright browser suite | Blocked: Chromium refused local HTTP navigation (`ERR_BLOCKED_BY_ADMINISTRATOR`) |
| Hosted HACS and Hassfest jobs | Not run; no repository changes or candidate release published |
| Physical restart, runtime recovery and actual cloud writes on beta 6 | Not performed |

The protocol subset uses the repository's original tests under Python 3.13, bypassing only the HA package bootstrap and reusing the original HTTP test fixture. It is not a full HA regression run. Profile probes use actual manager, store and protocol code with a simulated HA Store boundary, not a physical HA restart. The new Recorder recovery test is included but requires the real HA harness. Native command serialization and no automatic write replay remain intact. Historical beta 5 results below must not be attributed to beta 6.

Before stable release, run all jobs in `.github/workflows/validate.yml` on the exact candidate commit, including the full pinned HA suite and browser suite. Repeat with HA 2026.12.0, then measure startup and verify entity availability, runtime totals and profiles after an actual HA restart. Do not remove the integration entry to test reloads. A manually installed beta does not update HACS's version bookkeeping.

## v0.5.0b5 profile validation

Run the full backend, JavaScript, browser and packaging checks described below. Include storage across reload, separation of devices and hot water, action targeting, select discovery, external schedule edits, identical applications, incompatible modes, stale review and verification failures. Exercise ordinary schedule editing, backups and grouped days with no saved profiles as well.

The Home Assistant automation engine runs the YAML example from the [profile guide](docs/PROFILES.md) in `tests/test_profile_documentation.py`. A simulated sensor crosses each threshold, interrupts the timer, returns to the middle band and stays beyond each threshold long enough to trigger the action. A test receiver records both calls without touching a live device. Follow the [beta 5 physical checks](RELEASE_NOTES_0.5.0b5.md) on suitable hardware before stable release. Earlier device reports cover their stated versions only.

## v0.5.0b4 regression coverage

New cases exercise pending services and polls across reload, stale authentication failures, delayed room reads, reversed capability order, identity changes across separate schedule calls, hot-water aliases, T9 fan renewal, stale Recorder snapshots, replacement meters, legacy Sleep review and period replacement readback. The tests use simulated cloud responses. Recorder cases use the Home Assistant database test harness. Review the [physical checks](RELEASE_NOTES_0.5.0b4.md) before stable release.

The beta 3 reproduction commands below still apply. For the current build use the tests and versioned assets bundled together. Tests that construct an old unbound revision must fetch the current target's revision instead.

## v0.5.0b3 regression coverage

New tests cover account setup throttling, stale credential callbacks, nested errors, room identity, capability loss, Recorder recovery, stalled history, schedule verification and interrupted saves. With Node installed, pytest also sends all 127 nonempty weekday selections through the JavaScript editor and Python payload builder for three edits and both schedule types. The frontend suite independently exercises overnight boundaries. A separate sweep checks 541 Fahrenheit values between 41 and 95 °F. Chained copies test two native values that look identical after conversion.

For a local run use Python 3.14, the packages in `requirements-test.txt` and Node 24. Run `python -m pytest -q`, `ruff check custom_components`, `python tools/check_repository.py`, `npm ci`, `npm test`, `npx playwright install chromium` and `npm run test:browser`. Missing Node skips the cross-language pytest cases. Check the skip count.

For additional compatibility testing on Core 2026.11.2 and 2026.12.0, use an isolated environment with the selected Core wheel and matching runtime dependencies. The pinned pytest plugin targets 2026.10.2. In the isolated plugin copy only, import `_clear_logger_overwrites` from `homeassistant.components.logger.helpers` in `common.py` and leave the other imports unchanged. Import Home Assistant before starting pytest so the Core HTTP modules initialize first. No changes to Home Assistant itself are required.

Cloud responses in these checks are simulated. Follow the [physical test plan](RELEASE_NOTES_0.5.0b3.md) before stable release.

## v0.5.0b2 regression beta

The suite includes the seven beta 1 audit cases. It checks selection after saving, delayed imports and confirmation, overnight metadata, precision, legacy water repair, duplicate row identities and incompatible or incomplete cloud readback. Tests use synthetic service responses. See the [manual checks](RELEASE_NOTES_0.5.0b2.md). Hosted checks and physical confirmation are pending.

## v0.5.0b1 grouped schedules

Static inspection of Android 6.21.2 showed local grouping and separate day records for timed heating and hot water. The editor retains this per-day representation. Group labels can differ when hidden settings or overnight context are ambiguous. Automated checks use simulated services. See the [physical test plan](RELEASE_NOTES_0.5.0b1.md).

Local checks for this beta include the following.

- Core 2026.10.2 ran 533 Python tests and 133 subtests. Twelve existing warnings concern the test sandbox blocking IPv6 localhost. Core 2026.11.2 coverage comprises platform imports and 56 protocol tests.
- The editor suite ran 91 JavaScript tests and 74 Chromium acceptance checks. Coverage includes nonconsecutive selections, retained period settings, reconnects, the 320 px popup, Geofence conversion, blank weeks and overnight hot water.
- The local HACS packaging check and archive comparison passed. Hosted HACS and Hassfest were outside this manual build.
- Ruff passed on changed Python files. The full component and test directories have the same 157 findings as v0.4.2b2 when compared by file, rule and message.

## v0.4.2b2 regression beta

This build uses the beta 1 archive as its baseline. The [issue #16 reporter](https://github.com/Kosztyk/resideo_native/issues/16) confirmed T9 fan synchronization on beta 1. Physical beta 2 tests are pending. See the [manual test guide](RELEASE_NOTES_0.4.2b2.md).

The regression suite checks duplicate requests, stale fan reversals across the pending timeout, label changes during partial polls, replacement devices, room-group attribution, cooling eligibility during an in-flight schedule read, reviewed backup imports, account cooldown restoration, lost runtime coverage and date-line resets.

Local verification uses the pinned Home Assistant Core 2026.10.2 test environment, local HTTP responses, real Recorder compilation and Chromium with simulated Home Assistant services. Core 2026.11.2 received separate platform import and protocol checks. The packaging check runs locally. This manual build does not trigger hosted HACS, Hassfest or publication.

The original audit probes needed two fixture adjustments. A withheld monthly total has no new statistics row to print, so the probe checks the unavailable state directly. Group recovery now requests both known groups, so the mock supplies a failure for both endpoints before returning unscoped priority data. The previously accepted unsafe heating write is now expected to raise a command error.

## v0.4.2b1 manual fan beta

The issue #16 diagnostics identify FlyCatcher and three recognized fan modes. Android 6.21.2 supplies the command format. Synthetic tests cover per-device selection, fresh hold data, command payloads, blocked writes, room priority retention and read-only Off reporting. Jasper still uses mode-only writes. A contradictory Jasper identifier paired with a T9/T10 model now blocks commands.

Local validation used Home Assistant Core 2026.10.2, the repository packaging checker, JavaScript tests and Chromium scheduler checks. The first browser run hit a navigation timeout. All 63 checks passed on rerun with a renderer process limit. No live T9 command or hosted validation is claimed. See the [hardware test steps](RELEASE_NOTES_0.4.2b1.md).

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
