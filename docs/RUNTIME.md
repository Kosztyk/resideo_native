# Heating and cooling runtime

Open **Settings → Devices & services → Resideo Native** and select a thermostat. Each eligible thermostat has its own reports. Wireless room sensors and domestic hot water have no separate runtime here. Thermostats can call for heat at the same time, so adding their hours can overstate the runtime of a shared boiler.

The integration reads the dated reports that Resideo provides for compatible Jasper, FlyCatcher, Focus Pro and Houdini devices. Availability depends on the model, the internal device reference and the reports accessible to the account. A working climate entity alone does not guarantee reports. The sensors do not measure energy consumption.

[Deutsche Anleitung](LAUFZEITEN.md) · [Installation and updates](../README.md#installation)

## Readings

For each supported mode, Home Assistant shows durations in decimal hours. A heating-only thermostat normally has six durations and one shared **Latest runtime report date**. Equipment with cooling also gets cooling durations. The date identifies the newest daily observation, which can be older than the last successful request.

| Sensor period | What the reading covers |
| --- | --- |
| Today | Hours reported so far for the local day |
| Yesterday | The most recent value for the previous calendar day |
| This week | Monday through today. The attribute `previous_week_hours` is available when the preceding week has complete data. |
| This month | The first day of this month through today |
| Last month | The previous calendar month, once all daily observations are available |
| This year | January through the current month. Each elapsed month needs an annual report entry or complete daily data to fill that month. |

Dates use the thermostat location's time zone, falling back to Home Assistant's. Reports normally refresh hourly, independently of the climate polling interval. Enabled sensors share a request for daily readings from the current and previous months. An active yearly sensor adds an annual request. Cloud delays, outages and rate limits can extend the interval.

At midnight **Today** may briefly be unknown. **Yesterday** can still show the last pre-midnight value. The next successful report can revise both. A reported zero is a valid reading. Missing observations do not count as zero. If the cloud omits earlier months, the year can stay unavailable.

## Compare with the app

1. Choose the same thermostat in both applications.
2. In Resideo open **Runtime → Month** and select the previous calendar month.
3. Compare the heating total with **Heating runtime last month**. Repeat for cooling if supported. Compare at the precision shown by the app.
4. Inspect `reported_buckets`, `expected_buckets`, `reported_through` and `coverage_complete` when available. Complete coverage means the expected dates are present. Resideo can still revise their values.

## Plot completed days

With Recorder enabled and recording at least one active duration sensor for that mode, copy the sensor's `history_statistic_id` attribute. Replace the example ID below with that exact value. Each completed report date normally has one point in hours, so the daily mean gives that day's duration. The chart displays a rolling window. Use **Last month** for an exact calendar month.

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

This separate series can backfill late reports and update earlier points within the retrieved months. Ordinary entity history retains what Home Assistant observed at the time. The timestamp labels a calendar day. It does not indicate when the equipment ran. Home Assistant can group points under a different date if its time zone is far from the thermostat's.

## Missing readings and upgrades

- Supported sensors start enabled unless the account disables new entities. Explicit user disables are preserved. Check **Settings → Devices & services → Entities** and enable any desired sensor still disabled after an upgrade. To stop all report requests for one thermostat, disable every runtime entity on it, including the report date.
- Download integration diagnostics and inspect `thermostats → runtime`. Check `status`, `pages`, `last_success`, `retry_at` and `withheld_details`. A runtime request failure can leave climate control working. The integration remembers a report rate limit across reloads.
- When coverage shrinks or a clock change moves the calendar backward, a cumulative total can be withheld until coverage recovers. Complete reports may legitimately correct earlier readings downward.
- Upgrading from 0.4.1b1 directly? Keep the time zone unchanged until the first complete refresh. That build lacked a saved calendar checkpoint. Recovery depends on identifiable Recorder data. Previously duplicated or ambiguous history remains untouched. Check old statistics separately if Home Assistant logs a warning.
- For a discrepancy, report the model, Home Assistant and integration versions, selected month, both readings and coverage. Remove personal information before sharing diagnostics.
