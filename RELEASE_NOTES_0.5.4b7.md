# Resideo Native v0.5.4b7

**Boost heating** now accepts more short requests on heating-only Jasper thermostats, including compatible T6Rs. Existing automations use the nearest supported end time. You can also choose to round up for an individual boost.

The [T6R owner testing b6](https://github.com/Kosztyk/resideo_native/issues/24#issuecomment-8290105069) confirmed a 20-minute boost in 7.2 seconds. That thermostat uses 10-minute steps. The requested end minute moved forward four minutes to 20:40 and the thermostat reported the same expiry. The tester also reported that b6 rejected a 10-minute boost. Physical testing of b7 is pending.

## Choose an end time

On a thermostat with 10-minute steps, a 10-minute request at 20:12 would normally end at 20:22. Pick the behavior you want.

- **Nearest** (`rounding: nearest`, default) selects 20:20. It can move the requested end by up to five minutes and at most half the requested duration.
- **Next** (`rounding: next`) selects 20:30. It can add up to ten minutes, always less than the requested duration. An already supported minute stays unchanged.

In **Developer Tools → States**, look for `boost_time_step_minutes` on your climate entity. Boosts require an active **Timed** schedule even if you see this attribute in Geofencing mode. If the device omits the increment, the integration keeps the calculated minute. If a duration cannot fit, use the suggested duration or choose an end minute supported by your thermostat.

Confirmation still requires the correct target, `HoldUntil` and the selected expiry on a fresh reading. Only reads repeat. **Temporary hold**, dual-mode T6 Pro, T9/T10 and domestic hot water controls retain their existing behavior.

## Install and roll back

Back up Home Assistant first. Keep the existing Resideo Native account and profiles. Use the same installation method you already use.

- **HACS** — Open **HACS → Resideo Native → ⋮** in the top right. Choose **Redownload → Need a different version?** In **Release**, select **v0.5.4b7** and choose **Download**. If the repository is missing, see [adding it to HACS](https://github.com/Kosztyk/resideo_native/blob/v0.5.4b7/README.md#hacs-custom-repository).
- **Home Assistant Marketplace** — In **Settings → Devices & services → Marketplace**, open the Resideo Native device. Enable the **Pre-release** entity if disabled and turn its switch on. Install **0.5.4b7** from **Settings → Updates** when offered. [Marketplace update guide](https://www.home-assistant.io/integrations/marketplace/)
- **Manual installation** — Save the previous folder outside `custom_components`. Extract [resideo_native-v0.5.4b7-install.zip](https://github.com/Kosztyk/resideo_native/releases/download/v0.5.4b7/resideo_native-v0.5.4b7-install.zip) and replace only `/config/custom_components/resideo_native/`. Check that `manifest.json` is directly inside that folder.

**Verify the update.** Restart Home Assistant. Open **Settings → Devices & services → Resideo Native**, then choose **⋮ → Download diagnostics** on the account entry. Look for `"integration_version": "0.5.4b7"` in the file. This reports the version Home Assistant loaded even if you previously copied files manually.

**To roll back**, save diagnostics first and end any test hold with **Follow schedule** in the app. Remove the optional `rounding` field from any boost actions before returning to an earlier version. In HACS, use the same release picker to reinstall the previous version. For Marketplace, restore the pre-update backup. For a manual install, restore the previous folder. Restart Home Assistant. Disable automations using `resideo_native.boost_heating` before reverting to a version older than v0.5.4b4. Changing integration versions does not end an active hold.

## Test one thermostat

Begin in **Heat** mode with an active **Timed** schedule and no hold. For a thermostat reporting 10-minute steps, try one 10-minute boost at 16 minutes past the hour. The expected expiry is 30 minutes past the hour. Check the target and end time in the app and confirm that the schedule resumes when the hold ends.

If an error appears, check the app before sending any further command. Download diagnostics before restarting. The latest `timed_hold_confirmations` entry includes the rounding choice and the selected duration in whole minutes.

See the [examples, test steps and diagnostic fields](https://github.com/Kosztyk/resideo_native/blob/v0.5.4b7/docs/HEATING_BOOST.md).
