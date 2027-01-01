# Publishing Resideo Native

## v0.5.4b7 beta

This build starts from the [published v0.5.4b6 commit](https://github.com/Kosztyk/resideo_native/commit/fe4ffbd24a87f17e2a7d3a2923fbfb088f2cf4cd). The [validation workflow](.github/workflows/validate.yml) publishes only the current `beta` commit after all five checks pass. Confirm the [v0.5.4b7 tag](https://github.com/Kosztyk/resideo_native/releases/tag/v0.5.4b7) points to the tested commit, the release is a prerelease and v0.5.3 remains the latest stable version.

HACS installs from the tag. Verify `resideo_native-v0.5.4b7-install.zip` and `resideo-native-0.5.4b7-source.zip` against their SHA-256 files. The install ZIP should contain `resideo_native/manifest.json` with version `0.5.4b7`.

See the [installation and rollback guide](RELEASE_NOTES_0.5.4b7.md#install-and-roll-back) and [T6R test steps](docs/HEATING_BOOST.md#test-on-one-thermostat). Physical confirmation of b7 is pending.

## v0.5.4b6 prerelease

The [v0.5.4b6 workflow](https://github.com/Kosztyk/resideo_native/actions/runs/53192686916) published the [beta](https://github.com/Kosztyk/resideo_native/releases/tag/v0.5.4b6) after all five checks passed. The [T6R follow-up](https://github.com/Kosztyk/resideo_native/issues/24#issuecomment-8290105069) confirmed the adjusted expiry of a 20-minute boost and identified a rejected 10-minute request. See the [b6 release notes](RELEASE_NOTES_0.5.4b6.md).

## v0.5.4b5 prerelease

The [v0.5.4b5 workflow](https://github.com/Kosztyk/resideo_native/actions/runs/53186275460) published the [beta](https://github.com/Kosztyk/resideo_native/releases/tag/v0.5.4b5) from v0.5.4b4 after all five checks passed. The [T6R follow-up](https://github.com/Kosztyk/resideo_native/issues/24#issuecomment-8289514835) identified an expiry mismatch during a boost. See [the b5 release notes](RELEASE_NOTES_0.5.4b5.md).

## v0.5.4b4 prerelease

The v0.5.4b4 source starts from the local [v0.5.4b3 build](RELEASE_NOTES_0.5.4b3.md), which includes [v0.5.4b2](https://github.com/Kosztyk/resideo_native/releases/tag/v0.5.4b2). See the [v0.5.4b4 validation and publication run](https://github.com/Kosztyk/resideo_native/actions/runs/53162205813) for that version’s packaging, Python, Home Assistant, browser, HACS and Hassfest results.

Confirm the [GitHub prerelease](https://github.com/Kosztyk/resideo_native/releases/tag/v0.5.4b4) points to the validated beta commit, includes the [beta notes](RELEASE_NOTES_0.5.4b4.md) and leaves v0.5.3 as the latest stable release. Verify `resideo_native-v0.5.4b4-install.zip` and `resideo-native-0.5.4b4-source.zip` against their `.sha256` files. The install archive should contain `resideo_native/manifest.json` with version `0.5.4b4`. HACS uses the integration from the tag.

See the [installation and rollback guide](RELEASE_NOTES_0.5.4b4.md#install-and-roll-back), [T6R acceptance test](docs/HEATING_BOOST.md#test-on-one-thermostat), [runtime checks](docs/RUNTIME.md#waiting-for-todays-report) and [connection warnings](docs/OFFLINE_GRACE.md#connection-warnings).

## v0.5.3 stable release

The [validation workflow](.github/workflows/validate.yml) checks packaging, Python and Home Assistant, the editor and browser, HACS, and Hassfest. The [stable release workflow](.github/workflows/release.yml) accepts version 0.5.3 only. It requires all five jobs to pass on the current main commit. It skips an existing release and rejects an existing tag on a different commit.

The stable workflow uses the [v0.5.3 release notes](RELEASE_NOTES_0.5.3.md) and attaches the validated commit and run. It produces a source ZIP and `resideo_native_v0.5.3_home_assistant.zip` with SHA-256 checksums. The install ZIP starts with the `resideo_native/` folder. HACS uses the integration from the tag.

After publishing, compare the main and tag commits, verify the release is stable, download both assets and check their contents and checksums. See [updating](README.md#updating) for Marketplace, HACS and manual upgrades.

The [issue #21 reporter](https://github.com/Kosztyk/resideo_native/issues/21) verified scheduling on four T6 Pro thermostats, saving a local profile and a reversible edit on one unit. Profile application remains simulation-tested. The [T10 results](docs/FLYCATCHER_HOLD.md) cover Geofencing and paused scheduling. Timed transitions remain unverified.
