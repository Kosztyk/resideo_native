# Resideo Native v0.5.4b2

This beta builds directly on [v0.5.4b1](https://github.com/Kosztyk/resideo_native/releases/tag/v0.5.4b1) for [issue #22](https://github.com/Kosztyk/resideo_native/issues/22). A successful account response sometimes leaves out a thermostat. The integration can now check again before the next scheduled poll.

## What changes

- When a previously healthy thermostat disappears from a valid account response, the integration waits two seconds and requests locations once more. One request covers all eligible thermostats and their attached hot water. A device that stays absent does not trigger a retry on each subsequent poll.
- The other thermostats remain usable. Commands and schedule reads for the missing thermostat and its hot water require a fresh online observation. No actions are queued. If recovery fails, the grace clock for an omitted target starts at the original omission. The check works with grace enabled or disabled.
- A poll allows up to two locations requests from the integration, including recovery from a connection failure or replay after authorization renewal. If the second request is the first to receive HTTP 401, the integration can renew credentials for the next poll without sending a third GET. Rate-limit cooldowns remain in force. There are no new retries for writes, authentication or separate schedule requests.
- An explicit offline state, incomplete device, identity conflict or missing hot-water zone on a present thermostat does not trigger this check. Standard identity and availability checks still apply.

## How to test

1. Back up Home Assistant. In HACS, open **Resideo Native → Redownload**, enable beta versions if needed and select **v0.5.4b2**. For a manual installation, [download the install ZIP](https://github.com/Kosztyk/resideo_native/releases/download/v0.5.4b2/resideo_native-v0.5.4b2-install.zip) and replace only the `resideo_native` folder under `/config/custom_components/`. Keep the existing integration entry and profiles. Restart Home Assistant.
2. Keep the existing polling interval, grace and DNS settings for **48–72 hours**. Check **Settings → Devices & services → Resideo Native → Download diagnostics** before a restart or reload clears the counters.
3. In `transport_diagnostics`, compare `missing_device_retries` with `poll_retries` for connection failures. Each group records attempts, successes, failures and cancellations. A missing-device retry succeeds when all eligible omitted thermostats return with valid online data. Check `availability_observations` for remaining grace events.
4. Share the sanitized counters, observation period, settings and times of any refused actions in [#22](https://github.com/Kosztyk/resideo_native/issues/22). Please omit account details, tokens and raw logs.

To roll back, select the previous version in HACS or restore the original component folder and restart. [v0.5.3](https://github.com/Kosztyk/resideo_native/releases/tag/v0.5.3) remains the stable release. This beta requires no data migration.

[Full testing and rollback guide](https://github.com/Kosztyk/resideo_native/blob/v0.5.4b2/docs/OFFLINE_GRACE.md#testing-v054b2) · [DNS troubleshooting](https://github.com/Kosztyk/resideo_native/blob/v0.5.4b2/README.md#dns-lookup-failures)
