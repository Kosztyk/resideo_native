# Resideo Native v0.4.1b1

This manual beta adds optional cloud runtime sensors for [issue #15](https://github.com/Kosztyk/resideo_native/issues/15). It builds on v0.4.0. The Android 6.21.2 app exposes runtime reports for Jasper, FlyCatcher and Focus Pro. Individual accounts can differ in report availability and delivery time.

## Install and enable

1. Back up `/config/custom_components/resideo_native/`. Extract the installation ZIP into `/config/custom_components/`, replacing the complete `resideo_native` folder. Check that `manifest.json` is directly inside it.
2. Restart Home Assistant and refresh your browser. Keep your existing Resideo account.
3. Open **Settings → Devices & services → Resideo Native** and select your thermostat. Expand the disabled entities. Enable **Heating runtime yesterday** and **Latest runtime report date** first. You can also filter **Settings → Devices & services → Entities** by integration and disabled status.
4. Enable the other periods you want. Each thermostat starts fetching reports when a runtime entity is enabled. Allow Home Assistant to finish enabling the entities and loading the first report.

To roll back, restore the v0.4.0 component folder or download v0.4.0 through HACS, then restart Home Assistant.

## Read the values

Heating and, on cooling-capable thermostats, cooling have separate sensors for today, yesterday, this week, this month and this year. Values are decimal hours. For example, 1.5 h means 1 h 30 min. Weeks begin on Monday. The latest report date identifies the most recent daily record available to the integration.

The beta reads the same cloud report used by the Android app. It uses the reported hours directly. A reported zero is valid. A day with no reading has no numeric value. Cloud data may arrive late, and a value for today may still change. Check coverage on longer periods before treating them as complete.

Each thermostat shares one request for the latest two months of daily readings, normally once per hour. Enabling a yearly sensor adds a request for the year report. Rate limits can extend the wait. Periods use the Resideo location time zone where available, with the Home Assistant time zone as fallback.

| Attribute | Meaning |
| --- | --- |
| `reported_through` | Latest included day, or first day of the latest included month for a yearly total |
| `reported_buckets` / `expected_buckets` | Number of days or months with readings compared with elapsed calendar periods |
| `coverage_complete` | Every expected period has data. The current period can still change. |
| `source` | Daily values, monthly report values, or a combination |

Yearly totals use the year report for each month. If a month is absent, available daily readings can fill that month. Each month contributes once. A partial total includes only reported time. If the annual request fails, the yearly sensor becomes unavailable to avoid presenting two months of data as the annual total. If only the daily request fails, the yearly sensor can still show a complete annual report.

Home Assistant starts recording these sensors when you enable them. Current day, week, month and year totals support long-term statistics with local calendar resets. Yesterday and the latest date are snapshots. Historical dates already in the app can contribute to a total, but the beta does not backfill old graph points. Late reports and corrections may change the totals. Compare the displayed period value with the app.

## Check against the app

Compare yesterday and the latest available date with **Runtime / Laufzeit** in the Resideo app. Compare the same thermostat and calendar date. Check the month after allowing for any missing days.

If the sensors are missing or values differ, download diagnostics from the Resideo integration entry and look under `thermostats → runtime`. The integration needs the internal report identifier from the device record. A missing identifier prevents report discovery. A report access denial can leave these sensors unavailable while regular thermostat controls continue working.

| Diagnostic result | Meaning |
| --- | --- |
| `disabled` | Enable at least one runtime entity on the thermostat. |
| `missing_internal_id` | The account response lacks the identifier needed for reports. |
| `unsupported_model` | The thermostat family is outside the beta's supported models. |
| `empty` | Resideo returned a report with no usable observations. |
| `http_401` or `http_403` in `pages` | The reporting service rejected access. |
| `http_404` in `pages` | The requested report resource was unavailable. |

For feedback, include the thermostat model, Home Assistant version, runtime diagnostic status, report date and the two readings. Remove personal information from screenshots.

The beta was tested with simulated Resideo reports. Live account access, report latency and agreement with the app still need confirmation.
