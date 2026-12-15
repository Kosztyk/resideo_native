# T6 Pro prerelease v0.5.3b1

See the [tester guide](docs/T6_PRO_BETA.md) for Marketplace, ZIP installation and rollback. On the beta branch the [validation workflow](.github/workflows/validate.yml) publishes this prerelease only after all five checks pass on the current beta commit. It verifies the version and the tested integration tree and leaves the stable release in place. Keep the beta publication job off the main branch. The stable workflow expects exactly five validation jobs.

## Publishing Resideo Native v0.5.2

The source archive is prepared for the stable release. The install archive contains the integration folder only. HACS reads the integration from the tagged source tree.

Before pushing, review the changes against the current main branch. A push to main can publish this release automatically. The [validation workflow](.github/workflows/validate.yml) checks packaging, Python and Home Assistant, the editor and browser, HACS, and Hassfest.

The [release workflow](.github/workflows/release.yml) accepts version 0.5.2 only. It checks all five job conclusions and verifies that the validated commit is still the tip of main. It skips an existing release and rejects an existing tag on a different commit. It uses [the release notes](RELEASE_NOTES_0.5.2.md) and generates source and installation archives with SHA-256 checksums.

After publication, verify the release tag, assets and HACS availability. Keep issue #20 open until hardware evidence establishes whether Permanent Hold survives the next scheduled transition.
