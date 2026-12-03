# Resideo Native v0.4.1

## Heating and cooling runtime

Open a supported thermostat in Home Assistant to see its Resideo Cloud runtime for today, yesterday, this week, this month, last month and this year. A separate sensor shows the latest daily report date. Cooling appears on compatible equipment.

Each thermostat has its own totals. Wireless room sensors do not measure separate runtime. Adding overlapping thermostat calls can overstate the running time of a shared boiler.

Reports normally refresh hourly. Today's value can remain unknown after midnight until Resideo supplies a reading. The integration distinguishes missing data from a reported zero and withholds incomplete yearly totals. Daily Recorder statistics support charts and late corrections. Existing ambiguous or duplicate historical records are preserved.

Thanks to the reporter of [issue #15](https://github.com/Kosztyk/resideo_native/issues/15) for the suggestion and app screenshot. See the [runtime and chart guide](https://github.com/Kosztyk/resideo_native/blob/v0.4.1/docs/RUNTIME.md) or [Anleitung auf Deutsch](https://github.com/Kosztyk/resideo_native/blob/v0.4.1/docs/LAUFZEITEN.md).

## Scheduler and reliability

- Heating and hot-water imports reject backups missing a weekday. Explicit empty days remain supported. Unchanged legacy start times can be restored.
- Copying matching days preserves their settings. Schedule verification checks retained fan and room priority settings.
- After an interrupted save, the editor checks the device and revision before allowing recovery of an unsent draft. Check the app before retrying an unconfirmed write.
- Shared thermostats keep one owning account. Ambiguous room readings are withheld when group information is incomplete.
- Previously advertised equipment capabilities and runtime rate-limit deadlines survive reloads.

## Upgrade

Update in HACS, restart Home Assistant and hard-refresh the dashboard. Keep the existing integration and entity registry. Eligible runtime sensors start enabled unless disabled by user or account preferences. Review disabled entities after upgrading from an early beta.

For manual installation, extract **resideo_native_v0.4.1_home_assistant.zip** into `/config/custom_components/`, replacing the old `resideo_native` folder. Back up first. The separate source archive includes tests and documentation.

Beta 4 users receive the same thermostat and runtime logic, with updated versioned editor resources and documentation.
