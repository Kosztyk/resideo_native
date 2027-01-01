# Publishing Resideo Native

## v0.5.4b5 beta

This build starts from the [published v0.5.4b4 tag](https://github.com/Kosztyk/resideo_native/releases/tag/v0.5.4b4). See the [installation and rollback guide](RELEASE_NOTES_0.5.4b5.md#install-and-roll-back) and [T6R acceptance test](docs/HEATING_BOOST.md#test-on-one-thermostat). Physical confirmation is pending.

The [validation workflow](.github/workflows/validate.yml) publishes [v0.5.4b5](https://github.com/Kosztyk/resideo_native/releases/tag/v0.5.4b5) only from the current `beta` commit after all five checks pass. Confirm the tag matches that commit and the release is marked as a prerelease. Verify the install and source ZIPs against the accompanying SHA-256 files. HACS installs from the tag. The latest stable release remains v0.5.3.

## v0.5.4b4 prerelease

The v0.5.4b4 source starts from the local [v0.5.4b3 build](RELEASE_NOTES_0.5.4b3.md), which includes [v0.5.4b2](https://github.com/Kosztyk/resideo_native/releases/tag/v0.5.4b2). See the [v0.5.4b4 validation and publication run](https://github.com/Kosztyk/resideo_native/actions/runs/53162205813) for that version’s packaging, Python, Home Assistant, browser, HACS and Hassfest results.

Confirm the [GitHub prerelease](https://github.com/Kosztyk/resideo_native/releases/tag/v0.5.4b4) points to the validated beta commit, includes the [beta notes](RELEASE_NOTES_0.5.4b4.md) and leaves v0.5.3 as the latest stable release. Verify `resideo_native-v0.5.4b4-install.zip` and `resideo-native-0.5.4b4-source.zip` against their `.sha256` files. The install archive should contain `resideo_native/manifest.json` with version `0.5.4b4`. HACS uses the integration from the tag.

See the [installation and rollback guide](RELEASE_NOTES_0.5.4b4.md#install-and-roll-back), [T6R acceptance test](docs/HEATING_BOOST.md#test-on-one-thermostat), [runtime checks](docs/RUNTIME.md#waiting-for-todays-report) and [connection warnings](docs/OFFLINE_GRACE.md#connection-warnings).

## v0.5.3 stable release

The [validation workflow](.github/workflows/validate.yml) checks packaging, Python and Home Assistant, the editor and browser, HACS, and Hassfest. The [stable release workflow](.github/workflows/release.yml) accepts version 0.5.3 only. It requires all five jobs to pass on the current main commit. It skips an existing release and rejects an existing tag on a different commit.

The stable workflow uses the [v0.5.3 release notes](RELEASE_NOTES_0.5.3.md) and attaches the validated commit and run. It produces a source ZIP and `resideo_native_v0.5.3_home_assistant.zip` with SHA-256 checksums. The install ZIP starts with the `resideo_native/` folder. HACS uses the integration from the tag.

After publishing, compare the main and tag commits, verify the release is stable, download both assets and check their contents and checksums. See [updating](README.md#updating) for Marketplace, HACS and manual upgrades.

The [issue #21 reporter](https://github.com/Kosztyk/resideo_native/issues/21) verified scheduling on four T6 Pro thermostats, saving a local profile and a reversible edit on one unit. Profile application remains simulation-tested. The [T10 results](docs/FLYCATCHER_HOLD.md) cover Geofencing and paused scheduling. Timed transitions remain unverified.
