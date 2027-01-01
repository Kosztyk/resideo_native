# Publishing Resideo Native v0.5.4

## Before merging

Use [v0.5.4b7](https://github.com/Kosztyk/resideo_native/releases/tag/v0.5.4b7) as the beta baseline. The [release notes](RELEASE_NOTES_0.5.4.md) describe the additional safeguards and [VALIDATION.md](VALIDATION.md) separates hardware reports from automated coverage.

1. Check that the manifest, Python version constant, frontend assets, npm metadata and release workflow use `0.5.4`. Keep previous editor and entity URLs available for existing dashboards.
2. Run the [local checks](README.md#development-and-validation) and test the installer after extraction. Confirm that the install ZIP contains only `resideo_native/` with `manifest.json` directly inside it.
3. Verify that [Validate Resideo Native](.github/workflows/validate.yml) has exactly the five jobs below. Remove the version-specific beta publication job from a stable build. A skipped job would still appear in the job count.

## Release requirements

The [stable publisher](.github/workflows/release.yml) checks the current `main` commit after a successful push validation in this repository. It requires successful results for all five jobs.

- Packaging and Python checks
- Protocol and Home Assistant 2026.10.2 tests
- Visual editor logic and browser tests
- HACS Validation
- Hassfest Validation

The workflow checks the validated commit and version, skips a stale branch tip or an existing release, and rejects an existing tag on a different commit. It tests both archives before uploading them and adds the validation link to the release.

## After publication

Confirm that [v0.5.4](https://github.com/Kosztyk/resideo_native/releases/tag/v0.5.4) is the latest stable release and that the tag resolves to the validated commit. Compare both SHA-256 files with their respective ZIPs.

| Asset | Purpose |
| --- | --- |
| `resideo_native_v0.5.4_home_assistant.zip` | [Manual installation](README.md#manual-installation) in the Home Assistant custom components directory |
| `resideo-native-0.5.4-source.zip` | Repository snapshot with documentation, tests and workflows |

HACS installs the component from the tag. The [update instructions](README.md#updating) also cover upgrades from the beta and rollback. See the [changelog](CHANGELOG.md) for previous releases.
