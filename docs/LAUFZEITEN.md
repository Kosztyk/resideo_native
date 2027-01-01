# Heiz- und Kühllaufzeiten in Home Assistant

Resideo Native ab Version 0.4.1 liest die Laufzeiten für jedes unterstützte Thermostat getrennt aus der Resideo Cloud. Zusätzliche Raumfühler bekommen keine eigenen Laufzeiten. Bei einer gemeinsamen Heizung können mehrere Thermostate gleichzeitig Wärme anfordern. Die Summe ihrer Laufzeiten entspricht deshalb nicht unbedingt der Brennerlaufzeit.

Für Heizung und gegebenenfalls Kühlung gibt es Werte für heute, gestern, diese Woche, diesen Monat, den Vormonat und dieses Jahr. **Datum des letzten Laufzeitberichts** zeigt den jüngsten gemeldeten Tag. Die Werte werden in Stunden angezeigt.

## Warten auf den heutigen Bericht

Ab v0.5.4b3 zeigt ein Uhrsymbol bei **Heizdauer heute** oder **Kühldauer heute** an, dass der erste Messwert des Tages noch fehlt. Im Attribut **Warten auf den heutigen Bericht** (`waiting_for_daily_report`) steht dann `true`. Die Dauer bleibt **Unbekannt**, bis Resideo einen Wert liefert. Auch eine gemeldete Null ist gültig. Heizung und Kühlung können zu unterschiedlichen Zeiten aktualisiert werden.

In den Diagnosedaten stehen die betroffenen Sensoren unter `runtime.pending_daily_sensors`. Bei **Nicht verfügbar** die Verbindung, den Berichtsstatus und die Wiederherstellung der Recorder-Daten prüfen.

## Neuerungen in Version 0.5.1

Die optionale [Offline-Kulanzzeit](OFFLINE_GRACE.md) (0–300 Sekunden, standardmäßig deaktiviert) kann bei kurzen Verbindungsunterbrechungen den letzten bestätigten Zustand des Thermostats anzeigen. Die Laufzeitsensoren verwenden weiterhin ihre eigenen Prüfungen für vollständige Berichte und historische Daten. Nach einem Neustart wartet die Wiederherstellung kumulierter Werte zunächst auf den vollständigen Start von Home Assistant und anschließend auf die Recorder-Synchronisierung. Die Warnung bei einer tatsächlich länger als 30 Sekunden dauernden Wiederherstellung bleibt erhalten. Bitte keine Recorder-Daten löschen, um die Verfügbarkeit zu erzwingen.

## Installation

1. Home Assistant sichern. In HACS **Resideo Native** auf Version 0.4.1 oder neuer aktualisieren. Bei manueller Installation den gesamten Ordner `/config/custom_components/resideo_native/` durch den gleichnamigen Ordner aus dem [Installationsarchiv](https://github.com/Kosztyk/resideo_native/releases/latest) ersetzen.
2. Home Assistant neu starten und die Seite neu laden. Das bestehende Konto behalten.
3. Unter **Einstellungen → Geräte & Dienste → Resideo Native** das Thermostat öffnen. Unterstützte Laufzeitsensoren sind standardmäßig aktiviert, sofern für das Konto neue Entitäten zugelassen sind. Manuell deaktivierte Entitäten bleiben deaktiviert.
4. Fehlende Sensoren unter **Einstellungen → Geräte & Dienste → Entitäten** suchen und bei Bedarf aktivieren. Um die Berichtsabfragen für ein Thermostat zu beenden, alle zugehörigen Laufzeitentitäten einschließlich des Berichtsdatums deaktivieren.

## Abgleich mit der App

1. In der Resideo-App dasselbe Thermostat auswählen und **Laufzeiten → Monat** öffnen.
2. Mit dem Pfeil zum abgeschlossenen Vormonat wechseln.
3. **Beheizung gesamt** mit **Heizdauer im Vormonat** vergleichen. Im Dezember 2026 ist das der November 2026. Im Beispiel aus [GitHub #15](https://github.com/Kosztyk/resideo_native/issues/15) zeigt die App 385 Stunden an. Home Assistant kann Nachkommastellen anzeigen.
4. Bei Geräten mit Kühlfunktion auch **Kühlung gesamt** mit **Kühldauer im Vormonat** vergleichen. Bei einem reinen Heizgerät kann der Kühlsensor fehlen, auch wenn die App 0 Stunden anzeigt.
5. In den Attributen den Zeitraum und die Vollständigkeit prüfen. Für den November sollten 30 von 30 Tagen vorliegen. Die Cloud kann Werte nachträglich ergänzen oder korrigieren. Die Integration fragt die Berichte normalerweise stündlich ab.

Die laufende Woche beginnt am Montag. Die Tageswerte richten sich nach der Zeitzone des Standorts, ersatzweise nach der Zeitzone von Home Assistant.

Direkt nach Mitternacht kann **Heizdauer heute** noch unbekannt sein und der gestrige Wert dem letzten Stand vor Mitternacht entsprechen. Die nächste erfolgreiche Abfrage kann beide Werte aktualisieren. Ein ausdrücklich gemeldeter Wert von null Stunden ist gültig.

## Tageswerte als Balkendiagramm

Wenn der Recorder mindestens einen aktivierten Laufzeitsensor für die jeweilige Betriebsart erfasst, speichert die Integration die abgeschlossenen Tageswerte in einer eigenen Statistik. Verspätete Meldungen und Korrekturen werden berücksichtigt, solange der Tag noch in den beiden abgerufenen Monatsberichten enthalten ist. Die bisherige Sensorhistorie bleibt erhalten.

Für eine Statistikdiagramm-Karte die Beispiel-ID durch den vollständigen Wert des Attributs `history_statistic_id` ersetzen. Für jeden eindeutig zugeordneten abgeschlossenen Berichtstag wird ein Wert in Stunden importiert. Deshalb zeigt der Tagesmittelwert die Laufzeit dieses Tages. Der Zeitstempel um die Mittagszeit dient nur der Zuordnung zum Kalendertag. Bei stark abweichenden Zeitzonen kann Home Assistant einen anderen Kalendertag anzeigen.

```yaml
type: statistics-graph
title: Heizdauer pro Tag
entities:
  - resideo_native:daily_heating_beispiel
stat_types:
  - mean
period: day
chart_type: bar
days_to_show: 31
```

## Hinweise zum Upgrade

Bei unvollständigen Berichten kann der Jahreswert vorübergehend fehlen. Fehlende Monate zählen nicht als null Stunden. Falls die Cloud frühere Monate dauerhaft auslässt, kann der Jahreswert weiterhin fehlen. Die Integrationsdiagnose zeigt unter `thermostats → runtime → withheld_details`, welche Angaben fehlen. Nach einer Zeitumstellung über eine Datumsgrenze können Summen vorübergehend fehlen, bis die Daten wieder eindeutig sind. Bereits vorhandene doppelte Statistikwerte werden nicht automatisch gelöscht.

Beim direkten Wechsel von Version 0.4.1b1 die Zeitzone bis zur ersten vollständigen Aktualisierung unverändert lassen. Ohne eindeutige alte Statistikdaten kann ein Wechsel sonst als neuer Zählzeitraum erscheinen.

Bei Verzögerungen helfen die Angaben `last_success`, `pages` und `retry_at` in der Integrationsdiagnose. Weitere Hinweise enthält die [englische Anleitung](RUNTIME.md).

## Rückmeldung

Bitte Thermostatmodell, Home-Assistant-Version, Vergleichsmonat und beide angezeigten Werte angeben. Bei fehlenden Daten helfen der Status unter `thermostats → runtime` in der Integrationsdiagnose sowie die Anzahl der gemeldeten und erwarteten Tage. Persönliche Angaben vor dem Teilen entfernen.
