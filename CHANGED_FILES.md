# Resideo Native v0.4.0 changes since v0.3.7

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
