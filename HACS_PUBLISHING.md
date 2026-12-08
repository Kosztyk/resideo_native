# Resideo Native publication

The published [v0.5.0 validation run](https://github.com/Kosztyk/resideo_native/actions/runs/47564656702) passed all five jobs. Its results are historical; v0.5.1 requires its own successful run.

## Publish v0.5.1

The version-specific release workflow is authorized for v0.5.1 only. It does not publish prereleases or replace an existing release. The deployment script supplied with the source archive checks the archive SHA-256, GitHub authentication, expected base commit and exact staged file contents. It pushes without force, watches the push-triggered validation run and then verifies the automatic stable release and its assets. Rerunning the same script can resume a deployment if main already matches the archive. If main has changed unexpectedly, reconcile before trying again; do not force-push.

A push to `main` runs all five jobs in [Validate Resideo Native](https://github.com/Kosztyk/resideo_native/actions/workflows/validate.yml):

- Packaging and Python checks
- Protocol and Home Assistant 2026.10.2 tests
- Visual editor logic and browser tests
- HACS Validation
- Hassfest Validation

After successful validation of a push to the current `main` commit, the [release workflow](https://github.com/Kosztyk/resideo_native/actions/workflows/release.yml) checks the source repository, validated SHA, all five job conclusions, manifest version and existing release, then publishes v0.5.1 as the latest stable release. The notes identify the validated commit and run. Assets include source and manual installation ZIPs with SHA-256 checksums. If a job fails or main advances, publication stops; inspect Actions rather than bypassing the gate.

HACS reads the integration from the release tag. Users with the repository added as a HACS custom integration can download the update and restart Home Assistant after publication. Catalog inclusion is managed by HACS separately.
