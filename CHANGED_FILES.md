# v0.5.1 production promotion

Relative to v0.5.1b2: version metadata and frontend version/cache identifiers updated, legacy beta 1/2 editor and launcher aliases retained, compatibility tests updated, current documentation refreshed and stable publication workflow advanced to v0.5.1 with an explicit five-job validation gate. No changes to the protocol, grace-state engine, command paths, runtime aggregation or startup recovery logic. The prior beta change inventory follows.

# v0.5.1b2 changes relative to v0.5.1b1

- `switch.py`, `coordinator.py`, `profile_manager.py`: nonblocking initial mode read, ownership, cancellation and profile-read reuse.
- `runtime_sensor.py`, `runtime_recovery.py`: Core-start gate and distinct recovery timing, preserving existing reset and coverage logic.
- `diagnostics.py`: pending startup schedule-read count.
- `const.py`, `manifest.json`, `www/schedule-editor.js`, `www/schedule-entity.js`, `package.json`, `package-lock.json`: current beta version.
- Regression tests: schedule startup/unload, profile matching, Recorder cold-start/real-delay separation and timing. Existing HA fixtures wait explicitly for optional initial mode reads where they require an observed state.
- README, START_HERE, changelog, release notes, runtime/offline-grace guides and validation record updated.

Historical beta 1 change record follows.

# Resideo Native v0.5.1b1 changes

Compared with GitHub main commit `80bcda3d7c25a66a2b9f7e79d22aede4eb9a1c1e` (released v0.5.0 plus documentation updates).

## Changed and added installed files

- `custom_components/resideo_native/__init__.py`
- `custom_components/resideo_native/climate.py`
- `custom_components/resideo_native/config_flow.py`
- `custom_components/resideo_native/const.py`
- `custom_components/resideo_native/coordinator.py`
- `custom_components/resideo_native/dhw_entity.py`
- `custom_components/resideo_native/diagnostics.py`
- `custom_components/resideo_native/frontend.py`
- `custom_components/resideo_native/manifest.json`
- `custom_components/resideo_native/profile_manager.py`
- `custom_components/resideo_native/protocol/client.py`
- `custom_components/resideo_native/protocol/offline_grace.py`
- `custom_components/resideo_native/schedule_entity.py`
- `custom_components/resideo_native/strings.json`
- `custom_components/resideo_native/switch.py`
- `custom_components/resideo_native/translations/de.json`
- `custom_components/resideo_native/translations/en.json`
- `custom_components/resideo_native/translations/ro.json`
- `custom_components/resideo_native/water_heater.py`
- `custom_components/resideo_native/www/schedule-editor.js`
- `custom_components/resideo_native/www/schedule-entity.js`
- `custom_components/resideo_native/www/schedule-picker.js`

## Changed and added repository files

- `CHANGED_FILES.md`
- `CHANGELOG.md`
- `README.md`
- `RELEASE_NOTES_0.5.1b1.md`
- `START_HERE.md`
- `VALIDATION.md`
- `docs/OFFLINE_GRACE.md`
- `docs/PROFILES.md`
- `docs/SCHEDULES.md`
- `package-lock.json`
- `package.json`
- `tests/frontend-account.test.mjs`
- `tests/frontend-browser.mjs`
- `tests/frontend-picker.test.mjs`
- `tests/test_offline_grace.py`
- `tests/test_offline_grace_homeassistant.py`
- `tests/test_profile_target_concurrency.py`
- `tests/test_schedule_options_http.py`

No files removed. Runtime recovery/aggregation, native command bodies, room parsing and stored profile format are unchanged.
