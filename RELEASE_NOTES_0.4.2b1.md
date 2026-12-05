# Resideo Native v0.4.2b1

Manual test build for [T9 fan control, issue #16](https://github.com/Kosztyk/resideo_native/issues/16), based on v0.4.1. The reporter confirmed the available modes in diagnostics. Physical T9 and T10 command testing is still pending.

**Changing the fan can change the thermostat hold.** Read the [hold table](docs/FAN_CONTROL.md) before testing. In particular, Geofencing can replace a permanent hold with a temporary hold. Avoid testing if a change to the current hold would be disruptive.

## Install and roll back

1. Back up Home Assistant, finish any unsaved schedule edits and keep the previous component folder outside `custom_components`.
2. Extract the installation ZIP. Replace `/config/custom_components/resideo_native/` with the supplied `resideo_native` folder. Check that `manifest.json` sits directly inside it.
3. Restart Home Assistant, refresh the dashboard and verify version 0.4.2b1. Keep the existing integration entry.
4. To roll back, restore the previous folder and restart. A software rollback leaves cloud settings in place. Restore your original fan mode and hold separately if needed.

## Check one thermostat

- Record the app's fan options, selected mode, temperature targets, HVAC mode, schedule, hold and end time, and room priority. If the app literally offers **Off**, please share a cropped screenshot of the fan menu and the corresponding diagnostics `fan.mode` before trying **On**.
- On the climate entity, try **Auto**, **On**, **Diffuse** (Circulate) and return to the original mode, where available and appropriate. Wait for a fresh reading after each change. Check the app, thermostat and Home Assistant agree.
- Check the hold and expiry against the table. Check that the temperature targets, HVAC mode, stored weekly program and room priority remain as expected. Stop if a setting changes unexpectedly.
- Change the fan in the app and check Home Assistant after polling. Report the schedule type, before and after hold, selected fan mode and any sanitized error. Omit identifiers, locations and credentials.
