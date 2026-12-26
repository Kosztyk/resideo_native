# Publishing Resideo Native

## v0.5.4b2 prerelease

Start from [v0.5.4b1](https://github.com/Kosztyk/resideo_native/releases/tag/v0.5.4b1). Confirm the publication job references v0.5.4b2 and the tested `custom_components` tree before pushing to `beta`. The [validation workflow](.github/workflows/validate.yml) checks packaging, Python and Home Assistant, the editor and browser, HACS, and Hassfest. Verify that all five jobs passed on the same commit before accepting the `beta-release` job's result.

Confirm the [GitHub prerelease](https://github.com/Kosztyk/resideo_native/releases/tag/v0.5.4b2) points to the validated beta commit, includes the [beta notes](RELEASE_NOTES_0.5.4b2.md) and leaves v0.5.3 as the latest stable release. Verify `resideo_native-v0.5.4b2-install.zip` and `resideo-native-0.5.4b2-source.zip` against their `.sha256` files. The install archive should contain `resideo_native/manifest.json` with version `0.5.4b2`. HACS uses the integration from the tag.

For [issue #22](https://github.com/Kosztyk/resideo_native/issues/22), see the [beta installation, comparison and rollback guide](docs/OFFLINE_GRACE.md#testing-v054b2).

## v0.5.3 stable release

The [validation workflow](.github/workflows/validate.yml) checks packaging, Python and Home Assistant, the editor and browser, HACS, and Hassfest. The [stable release workflow](.github/workflows/release.yml) accepts version 0.5.3 only. It requires all five jobs to pass on the current main commit. It skips an existing release and rejects an existing tag on a different commit.

The stable workflow uses the [v0.5.3 release notes](RELEASE_NOTES_0.5.3.md) and attaches the validated commit and run. It produces a source ZIP and `resideo_native_v0.5.3_home_assistant.zip` with SHA-256 checksums. The install ZIP starts with the `resideo_native/` folder. HACS uses the integration from the tag.

After publishing, compare the main and tag commits, verify the release is stable, download both assets and check their contents and checksums. See [updating](README.md#updating) for Marketplace, HACS and manual upgrades.

The [issue #21 reporter](https://github.com/Kosztyk/resideo_native/issues/21) verified scheduling on four T6 Pro thermostats, saving a local profile and a reversible edit on one unit. Profile application remains simulation-tested. The [T10 results](docs/FLYCATCHER_HOLD.md) cover Geofencing and paused scheduling. Timed transitions remain unverified.
