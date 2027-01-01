# Heating and cooling runtime

Open **Settings → Devices & services → Resideo Native** and select a thermostat. Each eligible thermostat has its own reports. Wireless room sensors and domestic hot water have no separate runtime here. Thermostats can call for heat at the same time, so adding their hours can overstate the runtime of a shared boiler.

The integration reads the dated reports that Resideo provides for compatible Jasper, FlyCatcher, Focus Pro and Houdini devices. Availability depends on the model, the internal device reference and the reports accessible to the account. A working climate entity alone does not guarantee reports. The sensors do not measure energy consumption.

[Deutsche Anleitung](LAUFZEITEN.md) · [Installation and updates](../README.md#installation)

## Waiting for today's report

At midnight in the thermostat's time zone, **Heating runtime today** and **Cooling runtime today** start a new day. Resideo may take several hours to supply the first reading. The heating action can already be active during this gap. Reports normally refresh once an hour, independently of thermostat polls.

Open the sensor to see **Waiting for today's report** (`waiting_for_daily_report`). You can also find the attribute under **Developer Tools → States**. A clock icon replaces the usual radiator or snowflake while waiting. A custom icon you set in Home Assistant takes priority.

| Sensor state | Waiting | Meaning |
| --- | --- | --- |
| Unknown | True | A valid daily report page is available, but this mode has no observation for the new day. |
| 0 h or a positive value | False | Resideo supplied a measurement for today. |
| Unavailable | Attribute absent | Check connectivity, report errors, startup recovery or lost coverage. |

**Download diagnostics** lists `waiting_for_daily_report` and `pending_daily_sensors` under each thermostat's `runtime` section. The flag is true if any active Today sensor is waiting. Heating and cooling are independent, so the latest report date can already be today while one mode is still pending. A valid but empty report page keeps its `empty` status. If a previously reported value disappears, the integration withholds the total and records `lost_days`.

Resideo Native leaves a gap in statistics until the first reading arrives. It records zero only when Resideo reports zero hours. To display a message in place of **Unknown** on your dashboard, add a Markdown card and substitute your sensor ID. This only changes the display.

```yaml
type: markdown
title: Heating runtime today
content: >-
  {% set sensor = 'sensor.home_thermostat_heating_runtime_today' %}
  {% if is_state_attr(sensor, 'waiting_for_daily_report', true) %}
    Waiting for today's report
  {% elif has_value(sensor) %}
    {{ states(sensor, with_unit=true) }}
  {% else %}
    {{ states(sensor) | capitalize }}
  {% endif %}
```

## Recovery after a restart or thermostat replacement

Weekly and monthly sensors can reconcile restored coverage with recent Recorder samples when the entity attaches. The `covered_dates` attribute records which dates contributed to the measurement. `runtime_source` is an opaque continuity identifier. Neither field requires another cloud request. Older samples may lack exact dates. In that case the sensor can wait for enough coverage to rule out a misleading subtotal.

Daily and annual recovery also use recorded period and meter information when available. If Recorder recovery fails, daily and yearly totals are withheld until a safe reset lookup succeeds, just like weekly and monthly totals. Without Recorder configured, local restore coverage is still usable. A device swap cannot be inferred when neither source identifies the previous meter. Older sparse reports may leave a total unavailable until the missing dates arrive or the period changes.

When the integration identifies a replacement meter under the same public entity, it starts a new statistics boundary. This protects future sums. Previously recorded incorrect statistics need separate review. Complete cloud corrections for the same meter remain possible.

## Delayed reports and recovery

Cumulative totals can show **Unavailable** while the integration checks the previous reset and the dates covered by Recorder. Leave Recorder data in place. Recovery uses local data and makes no extra cloud requests.

| Diagnostic | Meaning |
| --- | --- |
| `waiting_for_home_assistant_start` | Recovery is waiting for Home Assistant Core to start. This time does not count toward the 30-second recovery warning. |
| `pending_recorder_recovery` | The current recovery phase and attempt count for each pending sensor. A warning after 30 seconds can indicate a delay even when recovery eventually succeeds. |
| `recorder_recovery_timing` | How long it took to commit queued data and read previous samples. This includes time spent waiting for available read slots. |

Once Core starts, sensors share a wait for queued Recorder data to be committed. Up to four independent reads can run at once across accounts. In-flight jobs remain tracked across integration reloads. Failed operations retry after 1, 2, 5, 10, 15 and then 30 seconds. A slow database can take longer. A partial report can leave totals unavailable until coverage recovers.

For [completed-day charts](#plot-completed-days), use the series identified by `history_statistic_id`. The Today sensor can finish a day before Resideo sends its final correction. Chart updates run independently and may arrive later than live totals.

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

At midnight **Today** can stay [unknown until the first reading](#waiting-for-todays-report). **Yesterday** can still show the last pre-midnight value. The next successful report can revise both. A reported zero is a valid reading. Missing observations do not count as zero. If the cloud omits earlier months, the year can stay unavailable.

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
- If Recorder still knows the current reset but the integration has lost its date coverage, a week or month can show `recovering_coverage`. Check the missing dates in diagnostics. The required dates stop at the first recovery report so a delayed feed can catch up. A new period starts normally.
- After an extreme time-zone change, a new period whose UTC midnight would repeat or precede the previous reset uses a reset one second after the previous one. Existing historical statistics are left untouched.
- When coverage shrinks or a clock change moves the calendar backward, a cumulative total can be withheld until coverage recovers. Complete reports may legitimately correct earlier readings downward.
- Upgrading from 0.4.1b1 directly? Keep the time zone unchanged until the first complete refresh. That build lacked a saved calendar checkpoint. Recovery depends on identifiable Recorder data. Previously duplicated or ambiguous history remains untouched. Check old statistics separately if Home Assistant logs a warning.
- For a discrepancy, report the model, Home Assistant and integration versions, selected month, both readings and coverage. Remove personal information before sharing diagnostics.
