# Tylö Dampfdusche Lokal

Diese eigenständige Home-Assistant-Integration verbindet sich direkt im Heimnetz mit deinem Tylö Elite. Sie bringt die Steuerung, die Sensoren des Dampferzeugers und beide Licht-Blaupausen in einem Paket mit.

## Installation

1. Entpacke `tylo-dampfdusche-lokal-0.1.0.zip`. Kopiere `custom_components/tylo_elite_steam` nach `/config/custom_components/` und `blueprints/automation/tylo-dampfdusche` nach `/config/blueprints/automation/`.
2. Deaktiviere unter **Einstellungen → Geräte & Dienste** den bisherigen Eintrag **Tylo Sauna**, damit nur eine Integration mit dem Elite kommuniziert. Falls du die bisherige Automation zur Farbübernahme der Deckenspots eingerichtet hast, deaktiviere sie vor dem Aktivieren der neuen Automation.
3. Starte Home Assistant neu. Wähle **Einstellungen → Geräte & Dienste → Integration hinzufügen → Tylö Dampfdusche Lokal**. Wähle dein gefundenes Elite aus der Liste oder gib seine lokale IP-Adresse ein. Wenn die automatische Erkennung scheitert, kannst du für die Einrichtung den aktuell wirksamen `control_port` aus der alten Diagnose zusammen mit der IP-Adresse nutzen.
4. Öffne am neuen Eintrag **Konfigurieren**. Wähle unter **LED-Treiber für das Zusatzlicht** die tatsächliche Home-Assistant-Entität des Treibers, bei dir voraussichtlich `light.dusche_zusatzbeleuchtung`. Gib bei Bedarf das **Wartungsintervall (Tage)** ein und speichere.

Durch den neuen Integrationseintrag erhält das Elite eigene Entitäts-IDs. Wähle für Dashboards, vorhandene Automationen und die folgenden Blaupausen die Entitäten des neuen Geräts.

## Steuerung und Sensoren

| Funktion | Anzeige in Home Assistant |
| --- | --- |
| Dampfbetrieb | Klimaentität mit Ist- und Solltemperatur der Kabine, Betriebsmodus und Restlaufzeit |
| Licht | **Hauptlicht** und **Zusatzbeleuchtung** am Elite. Der zugeordnete HA-Treiber ist als **Zusatzlicht LED-Treiber** am Gerät schaltbar. |
| Panel und Verbindung | Binärsensoren **Zusatzlicht am Panel** und **Online** |
| Dampferzeuger | **Tankwassertemperatur**, **Gesamtbetriebszeit** in Minuten, **Tankfüllstand**, **Betriebszustand** und **Reinigungszähler** |
| Diagnose | Letzter Fehler und **Fehlerprotokoll** mit Einträgen in den Sensorattributen. **0** steht für ein vollständig empfangenes, leeres Protokoll. |
| Wartung | **Nächste Wartung**, **Wartung fällig** und die Taste **Wartung durchgeführt** |

Die Tanksensoren erscheinen, sobald das Elite den jeweiligen Wert gesendet hat. Die aufgezeichneten Meldungen deiner Dampfdusche weisen keinen Luftfeuchtesensor aus.

Die Wartungsfrist beginnt beim ersten Aktivieren. Drücke nach der Wartung **Wartung durchgeführt**, um die Frist ab dem aktuellen Kalendertag neu zu starten. Wenn du das Intervall änderst, wird das nächste Datum anhand des gespeicherten Startdatums neu berechnet. Mit einem leeren Intervall oder `0` schaltest du die Wartungsanzeige aus.

## Temperatur als LED-Farbe anzeigen

Öffne **Einstellungen → Automatisierungen & Szenen → Blaupausen → Tylö Dampfdusche – Temperaturlicht** und erstelle eine Automation. Wähle die neue Klimaentität, ihren **Online**-Sensor, **Zusatzlicht am Panel** und direkt den farbfähigen LED-Treiber.

Während des Dampfens zeigt die eingeschaltete LED standardmäßig unter 30 °C Blau, ab 30 °C Gelb, ab 40 °C Orange und ab 45 °C Rot. Die drei Schwellen lassen sich in der Automation einstellen. Panel und Treiber müssen eingeschaltet sein. Eine abweichende manuelle Farbwahl hat während des Dampfens Vorrang.

## Duschlichtfarbe auf die Deckenspots übernehmen

Erstelle aus **Tylö Dampfdusche – Duschlicht auf Deckenspots übertragen** eine zweite Automation. Wähle **Zusatzlicht am Panel** vom neuen Tylö-Gerät, den tatsächlichen Farbtreiber (`light.dusche_zusatzbeleuchtung`) und die Gruppe der Deckenspots (`light.og_bad_spots`), sofern die Entitäts-IDs in deinem Bad noch so lauten. Die Gruppe muss die einzelnen Spots direkt enthalten.

Beim Einschalten sichert die Automation Farbe, Helligkeit und Schaltzustand jedes Spots und übernimmt die vom Treiber gemeldete Farbe. Beim Ausschalten am Panel oder direkt am Treiber stellt sie die einzelnen Spots wieder her. Die Sicherung gilt für den laufenden Betrieb von Home Assistant und geht bei einem Neustart verloren.

## Grundlage und Prüfung

Die lokale Elite-Anbindung basiert auf der Community-Integration [Tylo Sauna von skyer](https://github.com/skyer/home-assistant-tylo-sauna). Dieses Paket ist für deine lokale Installation gebaut.

Geprüft mit Home Assistant 2026.12, aufgezeichneten Zustandsmeldungen deiner Dampfdusche und simulierten Lichtbefehlen und Automationsabläufen. Der Test fand in einer separaten Instanz statt.
