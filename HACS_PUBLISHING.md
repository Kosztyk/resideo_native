# Publishing Resideo Native v0.5.3

The [validation workflow](.github/workflows/validate.yml) checks packaging, Python and Home Assistant, the editor and browser, HACS, and Hassfest. The [stable release workflow](.github/workflows/release.yml) accepts version 0.5.3 only. It requires all five jobs to pass on the current main commit. It skips an existing release and rejects an existing tag on a different commit.

The v0.5.3b1 publication job remains on the beta branch. The stable workflow uses the [v0.5.3 release notes](RELEASE_NOTES_0.5.3.md) and attaches the validated commit and run. It produces a source ZIP and `resideo_native_v0.5.3_home_assistant.zip` with SHA-256 checksums. The install ZIP starts with the `resideo_native/` folder. HACS uses the integration from the tag.

After publishing, compare the main and tag commits, verify the release is stable, download both assets and check their contents and checksums. See [updating](README.md#updating) for Marketplace, HACS and manual upgrades.

Keep [issue #21](https://github.com/Kosztyk/resideo_native/issues/21) feedback on schedule display separate from physical write verification. The [T10 results](docs/FLYCATCHER_HOLD.md) cover Geofencing and paused scheduling. Timed transitions remain unverified.
