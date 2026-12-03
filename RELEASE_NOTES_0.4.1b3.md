# Resideo Native v0.4.1b3

Manual test build for [runtime reports](https://github.com/Kosztyk/resideo_native/issues/15) and scheduler compatibility. See [validation](VALIDATION.md) for the tests and their limits. [Anleitung auf Deutsch](docs/LAUFZEITEN.md).

## Upgrade or roll back

1. Make a Home Assistant backup. If upgrading directly from beta 1, keep the time zone unchanged until the first complete refresh. Export any schedules you want to keep and finish or copy any unsaved edits before restarting.
2. Extract the install ZIP. Replace the whole `/config/custom_components/resideo_native/` folder. Check that `manifest.json` sits directly inside it.
3. Restart Home Assistant and hard-refresh the dashboard. Keep the existing integration, account and entities.
4. Check the version, your schedule, room assignments and runtime sensors. To roll back the code, restore the previous component folder, restart and refresh. A code rollback leaves recordings, registry changes and cloud schedules in place.

## What changed since beta 2

| Area | Behavior to check |
| --- | --- |
| Backup import | An unchanged legacy start such as Monday 07:07 can survive import on a thermostat that now requires 15-minute steps. New times still follow device limits. |
| Copy day | Copying matching periods keeps the destination's exact values, fan and room settings. |
| Save confirmation | When a write includes fan or room priority, a matching temperature and time alone cannot confirm those settings. If confirmation fails, check the thermostat before retrying. |
| Connection loss | If the device was offline before sending, use **Refresh device list**. The editor checks the device, account and cloud revision before allowing another review. For uncertain delivery, check the app and use **Discard & reload**. No automatic replay. |
| Room sensors | When group information disappears, an ambiguous reading is withheld. Two rooms can reuse the same accessory number. |
| Cooling | After beta 3 learns a thermostat's supported modes it can reuse them across reloads when the cloud omits them. A new explicit list takes precedence. |
| Calendar changes | Daily chart imports reuse identifiable dates after large time-zone changes. Moving back a local date can temporarily hide totals, even the yearly value, until coverage catches up. |
| Year total | An incomplete first year stays unavailable instead of replacing a previous total with a subtotal. A missing month does not count as zero. |
| Rate limits | A runtime report retry deadline survives reload and restart. Repeated reloads will not make the reports arrive sooner. |

## When information is missing

- The integration remembers previously reported groups and modes for each thermostat. A known multi-group installation cannot use an unscoped priority response to fill missing individual readings. On a fresh installation, if the cloud hides all evidence of another group and supplies one unscoped reading, there is no way to distinguish it from a single-group installation. Verify room names and readings against the app.
- The annual sensor needs coverage for every elapsed month, from the annual report or complete daily substitutes. If the cloud omits months before installation, the year may stay unavailable. Explicit zeros count. Once beta 3 has seen multiple dated entries within a month, it also checks for missing entries in subsequent reports. Earlier builds did not record those individual dates.
- Beta 1 saved no calendar checkpoint. Beta 3 tries to recover an unambiguous prior reset from the same Recorder series. If history is absent, ambiguous or unavailable at startup, it cannot recover that timestamp. Changing zones during that upgrade can then appear as a new meter cycle. If only hourly history remains, Home Assistant can start a new cumulative baseline while keeping archived sums.
- In integration diagnostics, inspect `thermostats → runtime`. The fields `withheld_details` and `retry_at` explain withheld totals and pending rate limits. A deadline issued before beta 3 was installed cannot be recovered from beta 2.

## Runtime checks

Compare the same thermostat and completed month in both apps. In Resideo choose **Laufzeiten → Monat** and go back one month. In Home Assistant open **Heating runtime last month** and inspect the coverage attributes. The example for November 2026 shows 385 hours on the reporter's thermostat. Other thermostats have independent totals. Wireless room sensors have no separate runtime. Simultaneous calls for heat can overlap, so adding thermostat totals can overstate shared boiler runtime.

Check **Settings → Devices & services → Entities** if a desired runtime sensor remains disabled. Explicit user choices and the account setting for new entities matter. On older installations Home Assistant may lack enough information to distinguish an intentional disable from a skipped migration. Enable the desired entity individually.

The [daily chart example](RELEASE_NOTES_0.4.1b2.md) still uses the sensor's `history_statistic_id`. Home Assistant groups points in its own time zone, which can move a displayed label for a distant thermostat. Beta 3 leaves pre-existing duplicate or ambiguous dates untouched. It cannot reconstruct the original time zone of every old point. Review affected dates separately if Home Assistant logs a warning. This upgrade does not repair previously saved cloud schedules or rewrite past entity sums.

For discrepancies, include the model, app period, both readings, coverage and redacted integration diagnostics.
