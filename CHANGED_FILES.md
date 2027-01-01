# Resideo Native v0.5.4 changes since v0.5.3

See the [release notes](RELEASE_NOTES_0.5.4.md), [verification results](VALIDATION.md) and [full comparison](https://github.com/Kosztyk/resideo_native/compare/v0.5.3...v0.5.4). The 74 changed files include all seven sets of beta notes.

## Integration

- `custom_components/resideo_native/climate.py`
- `custom_components/resideo_native/const.py`
- `custom_components/resideo_native/coordinator.py`
- `custom_components/resideo_native/diagnostics.py`
- `custom_components/resideo_native/frontend.py`
- `custom_components/resideo_native/manifest.json`
- `custom_components/resideo_native/protocol/auth.py`
- `custom_components/resideo_native/protocol/client.py`
- `custom_components/resideo_native/protocol/control.py`
- `custom_components/resideo_native/protocol/device.py`
- `custom_components/resideo_native/protocol/discovery.py`
- `custom_components/resideo_native/protocol/jasper_clock.py`
- `custom_components/resideo_native/protocol/jasper_hold.py`
- `custom_components/resideo_native/protocol/offline_grace.py`
- `custom_components/resideo_native/protocol/runtime_api.py`
- `custom_components/resideo_native/protocol/telemetry.py`
- `custom_components/resideo_native/protocol/thermostat_hold.py`
- `custom_components/resideo_native/runtime_sensor.py`
- `custom_components/resideo_native/services.yaml`
- `custom_components/resideo_native/strings.json`
- `custom_components/resideo_native/translations/de.json`
- `custom_components/resideo_native/translations/en.json`
- `custom_components/resideo_native/translations/ro.json`
- `custom_components/resideo_native/www/schedule-editor.js`
- `custom_components/resideo_native/www/schedule-entity.js`

## Tests and dependencies

- `package-lock.json`
- `package.json`
- `requirements-test.txt`
- `tests/test_account_controls_regressions.py`
- `tests/test_account_poll_recovery.py`
- `tests/test_boost_metadata.py`
- `tests/test_capability_recovery.py`
- `tests/test_jasper_clock.py`
- `tests/test_jasper_heating_homeassistant.py`
- `tests/test_jasper_hold.py`
- `tests/test_jasper_hold_confirmation.py`
- `tests/test_jasper_write_once.py`
- `tests/test_location_staging.py`
- `tests/test_missing_device_recovery.py`
- `tests/test_missing_poll_protocol.py`
- `tests/test_offline_grace_discovery.py`
- `tests/test_poll_transport.py`
- `tests/test_protocol.py`
- `tests/test_review_evidence.py`
- `tests/test_runtime_api.py`
- `tests/test_runtime_homeassistant.py`
- `tests/test_runtime_month_comparison.py`
- `tests/test_runtime_recorder_rollover.py`
- `tests/test_schedule_frontend.py`

## Release workflow and documentation

- `.github/workflows/release.yml`
- `CHANGED_FILES.md`
- `CHANGELOG.md`
- `HACS_PUBLISHING.md`
- `README.md`
- `RELEASE_NOTES_0.5.4.md`
- `RELEASE_NOTES_0.5.4b1.md`
- `RELEASE_NOTES_0.5.4b2.md`
- `RELEASE_NOTES_0.5.4b3.md`
- `RELEASE_NOTES_0.5.4b4.md`
- `RELEASE_NOTES_0.5.4b5.md`
- `RELEASE_NOTES_0.5.4b6.md`
- `RELEASE_NOTES_0.5.4b7.md`
- `START_HERE.md`
- `VALIDATION.md`
- `docs/DHW_IDENTITY_DIAGNOSTICS.md`
- `docs/FAN_CONTROL.md`
- `docs/FLYCATCHER_HOLD.md`
- `docs/HEATING_BOOST.md`
- `docs/LAUFZEITEN.md`
- `docs/OFFLINE_GRACE.md`
- `docs/PROFILES.md`
- `docs/RUNTIME.md`
- `docs/SCHEDULES.md`
- `docs/T6_PRO_BETA.md`
