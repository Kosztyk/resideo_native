# Resideo Native v0.5.0b5

Manual beta for named schedule profiles. See the [profile guide and weather automation](docs/PROFILES.md) and [changes since beta 4](CHANGED_FILES.md).

## What changes

- Save the current routine or a draft under a name. Rename, duplicate, edit and delete local copies without programming the device.
- Apply from the scheduler, a per-target select entity or the **Apply schedule profile** action in the Home Assistant automation editor.
- Compare the observed schedule with saved profiles. External changes can produce a different match or **Custom**. A read failure can leave the match unknown.
- Apply only compatible profiles. Matching requests skip the write. Other requests check the cloud result. Heating mode conversions still need explicit setup. Hot-water profiles have their own list.

A profile can replace the entire compatible routine, including captured fan and room settings. Applying via a select entity or automation takes effect without a review screen. Save the original routine first.

## Install or update

1. Finish pending edits and back up Home Assistant, including its local storage.
2. Replace the complete integration directory with the `resideo_native` folder from the installation ZIP. Check `/config/custom_components/resideo_native/manifest.json` for `0.5.0b5`.
3. Restart Home Assistant and hard-refresh the browser. Reopen the companion app and reload schedules. Keep the existing integration entry.
4. Open **Resideo schedules**, select a supported target and use **Save as profile**. The new select appears after the first saved profile for that target.

To roll back, disable profile automations, restore the previous component directory, restart and refresh. Earlier versions cannot use these profiles. Keep a full backup and the same integration entry. Removing the entry deletes its profiles. Restore any cloud schedule changes separately.

## Check on real devices before stable release

- Compare live temperatures, scheduling mode, holds, selected rooms and runtime totals with the official app after upgrade.
- Save the current week as **Normal**. Duplicate it, edit Tuesday in the copy and verify the cloud still has the original week. Restart and check both saved names.
- On a test routine, apply the copy, verify all seven days and any scheduled fan and room settings, then apply again and check `write_skipped`. Return to **Normal**.
- Change a period in the app and reload. Check the displayed match. Exercise the visual automation using a test helper before relying on outdoor readings.
- Where supported, check that cross-mode application is refused, that a same-mode Geofencing change preserves the intended Sleep settings and that overnight hot-water windows survive a round trip. Avoid clearing a live routine just to test.
- Check separate thermostats with the same profile name and inspect an offline failure. Confirm the app state before retrying any interrupted save.

Local tests simulate Resideo. They cannot establish how every account handles defaults, delayed updates or hardware-specific settings. See [validation](VALIDATION.md).
