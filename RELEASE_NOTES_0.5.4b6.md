# Resideo Native v0.5.4b6

This beta changes **Boost heating** on heating-only Jasper thermostats, including compatible T6Rs. Keep your existing action and YAML. Home Assistant now chooses an end time using the thermostat’s reported time increment before sending a command.

In [issue #24](https://github.com/Kosztyk/resideo_native/issues/24#issuecomment-8289514835), a T6R accepted a boost on b5. The 10-minute request implied an end time of 19:52. The thermostat showed 19:50. The log flagged an expiry mismatch. The device’s increment and how Resideo chose that minute are still unknown. Physical T6R testing of b6 is pending.

## What changes

- A 10-minute boost at 19:42 on a thermostat with 10-minute increments now requests 19:50. The nearest supported minute can be earlier or later. A tie goes to the earlier minute.
- An adjustment beyond five minutes or 25% of the requested duration stops the action before any write. For example, at 19:44 a 10-minute boost would require a four-minute adjustment on that thermostat. Choose a duration that ends at a supported minute instead.
- If the thermostat supplies no increment, boosts keep minute precision. Invalid increments, unsafe clock changes and requests with less than half the duration remaining block the write.
- Confirmation still requires a fresh reading from the same thermostat with the correct target, `HoldUntil` status and exact selected end minute. Only reads repeat. If an error appears, check the app and save `timed_hold_confirmations` from diagnostics before restarting.

**Temporary hold** still keeps the current target until the next period. T9/T10, dual-mode T6 Pro and hot-water controls, account recovery, grace periods and runtime reporting retain their previous behavior.

In `timed_hold_confirmations`, boost entries now include the requested duration, the thermostat’s time increment, the adjustment made before sending and the difference observed afterward. A difference of zero means the end minute matched.

## Install and roll back

Back up Home Assistant first. Keep the existing Resideo Native account and profiles. Use the same installation method you already use.

- **HACS** — Open **HACS → Resideo Native → ⋮** in the top right. Choose **Redownload → Need a different version?** In **Release**, select **v0.5.4b6** and choose **Download**. If the repository is missing, see [adding it to HACS](https://github.com/Kosztyk/resideo_native/blob/v0.5.4b6/README.md#hacs-custom-repository).
- **Home Assistant Marketplace** — In **Settings → Devices & services → Marketplace**, open the Resideo Native device. Enable the **Pre-release** entity if disabled and turn its switch on. Install **0.5.4b6** from **Settings → Updates** when offered. [Marketplace update guide](https://www.home-assistant.io/integrations/marketplace/)
- **Manual installation** — Save the previous folder outside `custom_components`. Extract [resideo_native-v0.5.4b6-install.zip](https://github.com/Kosztyk/resideo_native/releases/download/v0.5.4b6/resideo_native-v0.5.4b6-install.zip) and replace only `/config/custom_components/resideo_native/`. Check that `manifest.json` is directly inside that folder.

**Verify the update.** Restart Home Assistant. Open **Settings → Devices & services → Resideo Native**, then choose **⋮ → Download diagnostics** on the account entry. Look for `"integration_version": "0.5.4b6"` in the file. This reports the version Home Assistant loaded even if you previously copied files manually.

**To roll back**, save diagnostics first and end any test hold with **Follow schedule** in the app. In HACS, use the same release picker to reinstall the previous version. For Marketplace, restore the pre-update backup. For a manual install, restore the previous folder. Restart Home Assistant. Disable automations using `resideo_native.boost_heating` before reverting to a version older than v0.5.4b4. Changing integration versions does not end an active hold.

## Test one thermostat

With the thermostat in **Heat** mode, an active timed schedule and no hold, try one short boost at a comfortable temperature. For a 10-minute increment, try a 10-minute boost at 19:40. After the schedule resumes, try another at 20:42. Expect end times of 19:50 and 20:50 respectively. You can use any two hours. Stop if an error appears and check the app before another command.

See the [examples, test steps and diagnostic fields](https://github.com/Kosztyk/resideo_native/blob/v0.5.4b6/docs/HEATING_BOOST.md).
