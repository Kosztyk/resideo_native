# Resideo Native v0.5.4b5

**Beta for heating-only Jasper thermostats.** In [issue #24](https://github.com/Kosztyk/resideo_native/issues/24#issuecomment-8286261593), a T6R owner reported that the v0.5.4b4 boost worked while Home Assistant displayed a confirmation error. The logs showed a successful write and four successful reads. They did not show which thermostat values differed. Physical confirmation of v0.5.4b5 is pending.

## What changes

- Keep your existing **Boost heating** and **Temporary hold** actions. The integration compares valid 12-hour and 24-hour end times to the minute, including responses with seconds.
- A fresh account update can confirm the action immediately. Two later checks allow more time for Resideo to report a change.
- A lost response can still lead to success if fresh data confirms the correct thermostat, heating target, explicit timed hold and expiry. The integration never resends the command automatically.
- Heating-only Jasper mode, temperature and preset changes also avoid automatic resubmission after a dropped connection or authorization renewal. Account and schedule reads keep their existing recovery behavior.
- If the service reports a rejection or cannot verify the result, the action still raises an error. Check the official app before trying again. Download diagnostics before restarting and look for `timed_hold_confirmations`.

See the [examples, test steps and diagnostic guide](https://github.com/Kosztyk/resideo_native/blob/v0.5.4b5/docs/HEATING_BOOST.md). This build keeps previous connection recovery, grace periods and runtime reporting. T9/T10, dual-mode T6 Pro and domestic hot-water controls retain their existing behavior.

## Install and roll back

Back up Home Assistant first. Keep the existing Resideo Native account and profiles. Use the same installation method you already use.

- **HACS** — Open **HACS → Resideo Native → ⋮** in the top right. Choose **Redownload → Need a different version?** In **Release**, select **v0.5.4b5** and choose **Download**. If the repository is missing, see [adding it to HACS](https://github.com/Kosztyk/resideo_native/blob/v0.5.4b5/README.md#hacs-custom-repository).
- **Home Assistant Marketplace** — In **Settings → Devices & services → Marketplace**, open the Resideo Native device. Enable the **Pre-release** entity if disabled and turn its switch on. Install **0.5.4b5** from **Settings → Updates** when offered. [Marketplace update guide](https://www.home-assistant.io/integrations/marketplace/)
- **Manual installation** — Save the previous folder outside `custom_components`. Extract [resideo_native-v0.5.4b5-install.zip](https://github.com/Kosztyk/resideo_native/releases/download/v0.5.4b5/resideo_native-v0.5.4b5-install.zip) and replace only `/config/custom_components/resideo_native/`. Check that `manifest.json` is directly inside that folder.

**Verify the update.** Restart Home Assistant. Open **Settings → Devices & services → Resideo Native**, then choose **⋮ → Download diagnostics** on the account entry. Look for `"integration_version": "0.5.4b5"` in the file. This reports the version Home Assistant loaded even if you previously copied files manually.

**To roll back**, save diagnostics first and end any test hold with **Follow schedule** in the app. In HACS, use the same release picker to reinstall the previous version. For Marketplace, restore the pre-update backup. For a manual install, restore the previous folder. Restart Home Assistant. Disable automations using `resideo_native.boost_heating` before reverting to a version older than v0.5.4b4. Changing integration versions does not end an active hold.
