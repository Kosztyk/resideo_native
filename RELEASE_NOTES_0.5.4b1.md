# Resideo Native v0.5.4b1

This opt-in beta builds on [v0.5.3](https://github.com/Kosztyk/resideo_native/releases/tag/v0.5.3) to investigate [short account connection failures in issue #22](https://github.com/Kosztyk/resideo_native/issues/22). It aims to recover before a single dropped connection blocks an automation for a full polling interval. The cause of the reported failures is still unknown.

## What changes

- If the account locations GET loses its connection, the integration waits two seconds and tries once more. This covers selected connection and DNS failures and interrupted successful responses. A valid retry goes through normal device checks. If both attempts fail, the existing availability and grace rules apply.
- Commands and schedule access still require a fresh online observation. An action during recovery can still be refused. The integration does not queue it for later delivery.
- No new retry applies to writes, token refresh, sign-in, session setup, command verification or separate schedule and room reads. HTTP errors, timeouts, certificate failures and invalid JSON do not trigger this retry. Existing authorization renewal and rate-limit cooldowns remain in force.
- Downloaded diagnostics now include `transport_diagnostics`. It keeps counts and the last 50 transport failures in memory with UTC time, request category, method, exception class, phase, HTTP status when available and elapsed time. It excludes URLs, device IDs, credentials, exception text and response bodies.

## Install or roll back

1. Back up Home Assistant. In HACS open **Resideo Native**, choose **Redownload** from the menu, enable beta versions if needed and select **v0.5.4b1**. Restart Home Assistant and confirm the integration version in diagnostics.
2. For manual installation, download [resideo_native-v0.5.4b1-install.zip](https://github.com/Kosztyk/resideo_native/releases/download/v0.5.4b1/resideo_native-v0.5.4b1-install.zip). Replace only the `resideo_native` folder under `/config/custom_components/` with the folder inside the ZIP. Check that `/config/custom_components/resideo_native/manifest.json` exists and restart Home Assistant. Keep the existing integration entry.
3. To roll back, redownload **v0.5.3** in HACS or restore the original component folder and restart. You can turn off beta versions in HACS. This beta requires no configuration or profile migration.

## How to help test

Keep your current polling and grace settings for 48–72 hours. Go to **Settings → Devices & services → Resideo Native** and choose **Download diagnostics** from the entry menu before restarting. Compare `poll_retries` in `transport_diagnostics` with `account_poll_failed` grace events and any missed actions over the same period. A transport error can be followed by a successful retry. HTTP 200 can also appear alongside a failure if the response body was interrupted.

Please share the observation length, polling and grace settings, the sanitized transport section and any missed action times with the time zone in [#22](https://github.com/Kosztyk/resideo_native/issues/22). No account details or raw logs are needed. See the [testing guide](https://github.com/Kosztyk/resideo_native/blob/v0.5.4b1/docs/OFFLINE_GRACE.md).
