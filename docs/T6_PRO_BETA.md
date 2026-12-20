# Testing Resideo Native v0.5.3b1 on a T6 Pro

> **Archived beta instructions.** Use [v0.5.3](../RELEASE_NOTES_0.5.3.md) and follow [the stable upgrade instructions](../README.md#updating). The steps below describe the original beta test.

If you installed Resideo Native through **Marketplace**, use option A. You can try the beta without opening a ZIP or editing files. Option B is for manual installs. Choose one method.

This beta addresses [issue #21](https://github.com/Kosztyk/resideo_native/issues/21) on North American T6 Pro thermostats with heating and cooling. **Follow schedule** resumes the existing routine. You can keep using that automation without creating a profile. The beta lets you view and edit the weekly routine itself. A read-only comparison is enough for the first test.

[GitHub prerelease](https://github.com/Kosztyk/resideo_native/releases/tag/v0.5.3b1) · [Beta branch](https://github.com/Kosztyk/resideo_native/tree/beta) · [Manual install ZIP](https://github.com/Kosztyk/resideo_native/releases/download/v0.5.3b1/resideo_native-v0.5.3b1-install.zip)

## Before you start

1. Sign in as a Home Assistant administrator. Keep the existing Resideo Native integration and account configured.
2. Open **Settings → System → Backups → Backup now → Manual backup**. Include **Home Assistant settings**. Select **Next**, name it **Before Resideo beta**, choose the location and select **Create backup**. Wait for it to finish. Download a copy and keep your backup emergency kit or encryption key safe.
3. Take screenshots of the current week in the official Resideo app. Home Assistant backups cannot restore a schedule you change in the Resideo cloud.

## Option A · Marketplace on Home Assistant 2026.12.2

1. Go to **Settings → Devices & services → Marketplace** and open the device for the **Resideo Native** repository. Look for **Pre-release**. If it is disabled, show the disabled entities, open **Pre-release**, enable the entity in its settings and save. Then turn its switch **on**.
2. Go to **Settings → Marketplace**, search for **Resideo Native** and open its page. Select **⋮ → Install another version**, pick **v0.5.3b1** (it may appear as **0.5.3b1**) and confirm the installation. If **Settings → Updates** already offers that exact beta, you can install it there instead.
3. If the beta is missing, allow time for Marketplace to refresh. Check the version before installing. You can stay on v0.5.2 while you wait.
4. Restart Home Assistant when prompted. If needed, use **Settings → System → power icon → Restart Home Assistant**. Refresh the browser or close and reopen the companion app.

## Option B · Manual ZIP

Use this route if you already manage the integration files yourself or prefer a manual test. You need access to the Home Assistant configuration folder, for example through a Samba share. If you have never opened that folder, option A is easier.

1. Download [resideo_native-v0.5.3b1-install.zip](https://github.com/Kosztyk/resideo_native/releases/download/v0.5.3b1/resideo_native-v0.5.3b1-install.zip) to your computer. Skip the **Source code** downloads. Extract the ZIP and open the **resideo_native** folder. It should contain **manifest.json**.
2. In your Home Assistant configuration folder, open **custom_components**. Copy the existing **resideo_native** folder to your computer and label the copy **v0.5.2**. Keep the copy outside **custom_components**.
3. After checking that copy, replace only the old **resideo_native** folder with the extracted **resideo_native** folder. Leave every other integration alone. The finished path should be `/config/custom_components/resideo_native/manifest.json`. If you see **resideo_native** twice in the path, move the inner folder up one level.
4. Restart Home Assistant and refresh the browser or reopen the companion app. Leave your existing devices and integration entry in place.

## Confirm the running version

If you want to check which version loaded after restarting, go to **Settings → Devices & services → Resideo Native**. On the integration entry, select **⋮ → Download diagnostics**. Open the file locally and search for `"integration_version": "0.5.3b1"`. You can keep the file private.

## First test · No changes to the thermostat

1. Open **Resideo schedules** at `/resideo-schedules`. Installing the integration updates all properties in that Home Assistant instance. Turn on **Show entity IDs** to identify one property by its `climate.` entity.
2. Look for **Heating and cooling** in place of **Scheduling unsupported**. Select **Open schedule**. Compare the enabled periods, local times, heating targets and cooling targets with the official app. You can stop here.
3. Optionally use **Save as profile**, give it a name and choose **Save profile** to keep a local copy. Avoid **Review & apply**, **Save to Resideo** and selecting a profile from the thermostat's profile selector during this test. They can change the schedule on the thermostat.
4. Please report whether the schedule opens and both sets of temperatures match in [issue #21](https://github.com/Kosztyk/resideo_native/issues/21). If it stays read-only, include the exact message and version. Hide addresses, property names, account details and device IDs in screenshots.

## How to go back to v0.5.2

- **Marketplace** — Use **Settings → System → Backups → Show all backups**. Choose **Before Resideo beta**, select **Settings** or **Settings and history**, then **Restore** and confirm. Home Assistant restarts. Restoring also rolls back other changes to the selected settings since the backup. Home Assistant recommends restoring a backup for a downgrade. Reserve **Install another version** for installing the beta.
- **Manual ZIP** — Replace the beta folder with your saved **v0.5.2** folder, restart Home Assistant and refresh the browser. If you need a fresh copy, extract [the v0.5.2 install ZIP](https://github.com/Kosztyk/resideo_native/releases/download/v0.5.2/resideo_native_v0.5.2_home_assistant.zip) the same way. Use the backup above if you need to restore Home Assistant settings too.

The older version cannot edit these dual-temperature profiles. If you changed a live routine, check it in the official Resideo app and restore the desired times and temperatures there.

## Will Marketplace overwrite the beta?

**Yes, when you install a newer stable version through Marketplace.** Once you finish testing, turn the **Pre-release** switch off to return to stable offers. Switching it off leaves the installed version in place. When v0.5.3 or a later stable release appears in **Settings → Updates**, install it and restart Home Assistant. Publishing a release on GitHub alone does not install it. An update automation can install it for you if you set one up.

A ZIP copied over a Marketplace installation can leave Marketplace showing the previous version. A subsequent managed install replaces the integration files. A ZIP alone does not enroll a manual installation in Marketplace. For a manual-only installation, update manually or install the stable release through Marketplace when available.

[Home Assistant Marketplace instructions](https://www.home-assistant.io/integrations/marketplace/) · [Home Assistant backups and restore](https://www.home-assistant.io/common-tasks/general/backups/) · [Detailed T6 Pro scheduling guide](SCHEDULES.md#north-american-t6-pro)
