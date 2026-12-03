# Resideo Native v0.4.1 changes since v0.4.0

The beta sections below describe the cumulative changes in the stable release. Compared with beta 4, the component changes are version identifiers and compatibility routes for existing dashboard URLs. The release also updates guides, tests, package metadata and the stable publishing workflow.

## Historical v0.4.1b4 changes since v0.4.1b3

- The schedule editor checks weekday presence before normalizing a backup. Ordinary partial schedule updates are unchanged.
- The frontend serves the previous editor and entity URLs. Versioned resources refresh the editor on upgrade.
- Added import and compatibility tests. Updated package metadata, guides and validation notes.
- Climate, room priority, runtime reporting, Recorder and the cloud protocol are unchanged from beta 3.

## Historical v0.4.1b3 changes since v0.4.1b2

- Schedule editor, protocol writers and frontend routes cover backup compatibility, copying, verification, recovery and older dashboard links.
- Thermostat discovery and update handling retain equipment capabilities and protect room identity.
- Runtime sensors, report parsing and Recorder import protect cumulative totals, rate limits and historical dates.
- Regression fixtures and upgrade guidance accompany the changes. See [validation](VALIDATION.md).

## Historical v0.4.1b2 changes since v0.4.1b1

- `runtime_sensor.py`, `protocol/runtime_report.py` and the new `runtime_history.py` handle defaults, previous-month totals, missing reports, calendar resets and corrected daily statistics.
- `coordinator.py` and `diagnostics.py` distinguish shared thermostats. `protocol/client.py` rejects ambiguous room attribution.
- `sensor.py` and `switch.py` handle offline editors and Geofencing recovery.
- Schedule protocol writers and editor modules distinguish restoring a stored period from replacing it. The picker follows availability, and Geofencing accepts unchanged rounded temperatures at thermostat limits.
- Translations, release metadata, guides and regression tests accompany the changes. See [validation](VALIDATION.md).

## Historical v0.4.0 changes since v0.3.7

- `www/schedule-picker.js`, `schedule-week.js`, `schedule-editor.js` and `schedule-entity.js` implement device discovery, the weekly editor, reviewed changes and dashboard entry points.
- `frontend.py` serves the new modules and bundled logo. Existing cards using the v0.3.7 resource URL have a compatibility route.
- The protocol and Home Assistant entity changes cover heating and DHW schedule validation, Geofencing, schedule status, room-priority polling and automatic heat/cool ranges.
- The test suite, scheduler guide, package metadata and stable-release gate cover v0.4.0.

## Historical v0.3.7 changes

- Manifest: thermostat integration category and version bump.
- Constants, frontend asset versions and package metadata: synchronize v0.3.7.
- Validation and release workflows: current Node.js 24 actions; exact v0.3.7 publication gate.
- Tests: local HTTP client IPv4 loopback; category assertion and packaging check.
- Documentation: published v0.3.6 evidence, current installation instructions, maintenance notes.

No thermostat control, coordinator, authentication, hot-water, room priority or schedule logic changes.

## Historical v0.3.6 changes

- `custom_components/resideo_native/protocol/device.py`: explicit Jasper fallback, conflicting/malformed identifier rejection, reverse fan mapping.
- `custom_components/resideo_native/climate.py`: confirmed fan activity while configured Off, reverse mapping and imports.
- `custom_components/resideo_native/binary_sensor.py`: typed fan sensor property and discovery callback; no entity ID changes.
- `tests/test_protocol.py`, `tests/test_homeassistant.py`, `tests/test_hvac_action.py`, `tests/test_review_evidence.py`: new regressions and release gate checks.
- `custom_components/resideo_native/const.py`, `manifest.json` (in component), `www/schedule-editor.js`, `www/schedule-entity.js`, `package.json`, `package-lock.json`: stable version synchronization only.
- `.github/workflows/release.yml`: exact stable 0.3.6 publication gate; current-main and successful-validation safeguards retained.
- `README.md`, `START_HERE.md`, `CHANGELOG.md`, `VALIDATION.md`, `HACS_PUBLISHING.md`, `docs/SCHEDULES.md`, `docs/FAN_CONTROL.md`, `RELEASE_NOTES_0.3.6b1.md`, `RELEASE_NOTES_0.3.6.md`, `CHANGED_FILES.md`: documentation and reported hardware evidence.

All other files retain the supplied v0.3.6b1 contents, including `protocol/client.py`, `coordinator.py`, authentication, hot-water, room priority and schedule logic. The offline build was subsequently published as v0.3.6.
