# Resideo Native v0.4.1b2

Manual beta for [issue #15](https://github.com/Kosztyk/resideo_native/issues/15). Back up the current component first. Replace the entire `/config/custom_components/resideo_native/` directory with the folder from the installation ZIP. Restart Home Assistant and refresh the browser. Keep the existing account and entity registry.

[Deutsch – Installation und Vergleich mit der App](docs/LAUFZEITEN.md)

Supported sensors now start enabled. On upgrade, the integration enables entities that beta 1 disabled by default. Manually disabled entities stay disabled. Home Assistant's account preference to disable new entities is respected. If you prefer no runtime polling, disable all runtime entities for that thermostat.

## Compare a completed month

Open the same thermostat in Home Assistant and in Resideo. In the German app, select **Laufzeiten → Monat** and use the arrow to select the previous calendar month. Compare **Beheizung gesamt** with **Heating runtime last month** (**Heizdauer im Vormonat**). In December 2026 this means November. The reporter's screenshot shows **385 h heating** and **0 h cooling** for that one thermostat. Home Assistant retains decimal hours, so compare at the precision displayed by the app. A different thermostat will normally have different totals.

Check `reported_through`, `reported_buckets`, `expected_buckets` and `coverage_complete`. For a complete November daily report expect 30 of 30 days. The previous-month sensor waits for all daily readings before displaying a total. Check its coverage attributes if the value is unknown. A missing reading is distinct from an explicit zero. Heating-only equipment can omit cooling entities even when the app displays a zero.

## Which devices get reports?

Each eligible thermostat gets its own runtime entities. A heating thermostat has six durations (today, yesterday, this week, this month, last month and this year) plus the latest daily report date. Cooling adds the corresponding durations on supported equipment. Rooms, wireless sensors and hot water do not get a share of that time. Two thermostats can call for heat simultaneously, so adding their readings can overstate a shared boiler's runtime.

The integration uses Resideo's internal device reference for reports. It reads daily data for the two most recent months and, when a yearly sensor is active, the annual report. Enabled entities share these calls, normally once an hour per thermostat. Cloud delays and rate limits can extend the interval. Weeks begin on Monday in the location time zone. The Home Assistant time zone is the fallback.

## Corrections and recovery

- A missing annual report can no longer silently replace a previously covered year with a few days of heating. A real downward correction remains valid when the underlying dates are still present. Rate limits can make expired readings unavailable while the thermostat continues working.
- From the first beta 2 reading, calendar totals remember their reset within a period, including across a time-zone change. Yesterday, previous-week details and last month can reflect later cloud corrections. Older Recorder observations remain intact.
- A device that temporarily omits its supported modes keeps previously discovered runtime capabilities. An explicit capability change still takes effect.
- If two accounts share the same physical thermostat, one account owns the entities. Keep that account loaded. A second account skips the duplicate and reports the count in diagnostics. A temporary outage does not redirect commands to a different account. If the original registration is removed, another account can discover the device on a later refresh. Check any dependent automations.
- A failed room-group refresh no longer assigns ambiguous readings to the first group. Single-group fallback remains available.
- The Geofencing switch retries after an initial read failure. The editor follows the thermostat's availability. Open device cards refresh their state. Use **Refresh device list** to discover newly registered devices.
- Geofence edits preserve unchanged native boundary temperatures. Restoring a stored Timed routine preserves its associated settings. A replacement week no longer silently inherits unrelated fan and room choices from matching inactive times. See the [scheduler guide](docs/SCHEDULES.md).

## Chart corrected daily hours

When Recorder is available and includes an enabled duration sensor for that mode, the integration maintains a separate daily statistics series for that thermostat. It imports completed dates from the two monthly reports already fetched. Late and revised values update the corresponding dates while they remain in that window. Missing dates are gaps. Older dates outside that window cannot be reconstructed from the current reports.

For a bar chart, copy the sensor's `history_statistic_id` attribute into this example in place of the sample ID. Choose the daily mean because each completed day has exactly one reported total. Its timestamp near local noon labels the date and says nothing about the time of heating. Home Assistant groups graph points in its own time zone, which can shift a date label for a distant thermostat. The chart is a rolling view. Use the previous-month sensor for an exact calendar month.

```yaml
type: statistics-graph
title: Daily heating runtime
entities:
  - resideo_native:daily_heating_replace_with_your_id
stat_types:
  - mean
period: day
chart_type: bar
days_to_show: 31
```

Use this separate series for corrected daily charts. Ordinary entity history shows what Home Assistant knew at the time. Existing entity graphs and their historical sums are not rewritten. Disabling all duration sensors for a mode stops new imports for it and leaves existing statistics intact.

## Troubleshooting and rollback

Check the integration diagnostics under `thermostats → runtime`. Inspect the status, report dates, last successful retrieval and `withheld_totals`. Check coverage on the individual sensors. Initial week, month or year readings can be partial. The weekly sensor also gives the previous week in `previous_week_hours` when every day is present. A report denial can affect runtime while ordinary climate controls continue to work. For a discrepancy, include the thermostat model, selected month, both readings and coverage. Remove private details before sharing.

Restore the previous component directory and restart Home Assistant to roll back. Existing registry preferences and recorded data remain in Home Assistant. Review entity enablement after a downgrade.
