# Resideo Native v0.5.2

This release improves recovery from incomplete cloud responses, restores hot-water schedule access for affected Jasper installations and strengthens command confirmation on Honeywell Home T9/T10 thermostats. It carries forward the behavior tested in v0.5.2b8.

## Offline grace and hot water

- A thermostat briefly missing from a successful cloud response can now stay visible for the configured grace period. Incomplete readings never extend the original deadline. Home Assistant marks retained data as stale and blocks writes until fresh data returns.
- Grace remains optional and defaults to zero. Configure it under **Settings → Devices & services → Resideo Native → Configure**. Existing settings carry over.
- Hot water can remain available when only heating data is incomplete. Legacy Jasper hot-water schedules accept compatible parent-scoped responses while retaining identity and revision checks. Optional identity diagnostics are off by default.
- The [#19 reporter](https://github.com/Kosztyk/resideo_native/issues/19) confirmed recovery, expiry and a reversible hot-water schedule edit in the official app.

## T9 and T10 commands

Mode, temperature and preset actions run in sequence for each FlyCatcher thermostat and check the cloud response. A Permanent Hold request needs two matching readings at least 15 seconds apart. This adds time to automations. If confirmation fails, the action reports an error and does not repeat the write. Check the actual thermostat before retrying.

Conflicting device records cannot authorize a fan change or confirm a schedule change. Auto range commands reject a concurrent change to either limit. Ambiguous FlyCatcher identification blocks affected commands until the device can be identified reliably.

**Known limitation for [#20](https://github.com/Kosztyk/resideo_native/issues/20).** The new checks detected simulated reversals. Persistence through the next scheduled period remains unverified on the reporter’s T10 Pro. Check that transition before relying on Permanent Hold for an unattended property. See the [T10 verification guide](https://github.com/Kosztyk/resideo_native/blob/v0.5.2/docs/FLYCATCHER_HOLD.md).

## Updating

Back up Home Assistant. Update through HACS when available, or replace the entire `/config/custom_components/resideo_native/` directory with the folder in the installation ZIP. Restart Home Assistant and hard-refresh open dashboards, including kiosk tablets. Verify version 0.5.2 in diagnostics.

Keep the existing integration entry. No re-pairing, profile migration or Recorder reset is required. Earlier scheduler URLs remain available for cached dashboards.
