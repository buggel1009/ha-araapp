# araApp (arasys) für Home Assistant

Inoffizielle Integration für die **araApp** von arasys Abrechnungssysteme. Sie holt deine monatliche Verbrauchsinformation (uVI) für **Heizung, Warmwasser und Kaltwasser** und legt sie als Sensoren an.

Einrichtung über die Oberfläche: E-Mail und Passwort der araApp eingeben, fertig. Die Wohnung wird automatisch erkannt.

## Installation

### Manuell
1. Den Ordner `custom_components/ara_app` nach `/config/custom_components/ara_app` kopieren, z. B. mit dem Add-on *File editor* oder *Samba share*.
2. Home Assistant neu starten.
3. *Einstellungen → Geräte & Dienste → Integration hinzufügen → „araApp“*.
4. E-Mail und Passwort der araApp eingeben. Bei mehreren Wohnungen fragt die Integration, welche gemeint ist.

### HACS (benutzerdefiniertes Repository)
1. *HACS → ⋮ → Benutzerdefinierte Repositories*
2. URL `https://github.com/buggel1009/ha-araapp` eintragen, Typ **Integration**, hinzufügen.
3. „araApp (arasys)“ in HACS suchen, herunterladen, Home Assistant neu starten.
4. Weiter wie oben ab Schritt 3.

[![In HACS öffnen](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=buggel1009&repository=ha-araapp&category=integration)

## Sensoren

| Sensor | Einheit | Hinweis |
|---|---|---|
| Heizung / Warmwasser / Kaltwasser **Zählerstand** | kWh / m³ | `total_increasing`, fürs Energie-Dashboard |
| … **Monatsverbrauch** | kWh / m³ | letzter abgerechneter Monat |
| Warmwasser Monatsverbrauch Energie | kWh | Umrechnung durch ara |
| … **Vormonat**, … **Vorjahresmonat** | kWh / m³ | Vergleichswerte aus der App |
| … **Durchschnitt Vergleichsnutzer** | kWh | vergleichbare Nutzeinheit |
| Abrechnungsmonat, Letzte Ablesung | – | Diagnose |

Die Zählernummern stehen als Attribut an den Zählerstand-Sensoren.

### Energie-Dashboard
- **Wasserverbrauch:** „Warmwasser Zählerstand“ und „Kaltwasser Zählerstand“
- **Heizung:** Für Fernwärme gibt es keine eigene Kategorie. Den Sensor „Heizung Zählerstand“ unter **Gasverbrauch** eintragen (nimmt kWh an) oder unter **Einzelne Geräte**.

## Gut zu wissen
- ara liefert nur **Monatswerte**. Neue Stände kommen einmal im Monat, meist bis Mitte des Folgemonats. Die Integration fragt alle 6 Stunden nach.
- Die Anmeldung läuft wie im Browser über `login.ara-services.eu`. Danach nutzt die Integration ein Offline-Token, das 30 Tage gültig ist und sich bei jeder Abfrage erneuert. Ist das Passwort geändert oder die Anmeldung abgelaufen, meldet Home Assistant „Neu anmelden erforderlich“.
- Es gibt **keine offizielle Schnittstelle**. Ändert arasys die App oder die Anmeldung, kann die Integration brechen.
- E-Mail, Passwort und Token liegen wie bei anderen Integrationen in `/config/.storage/core.config_entries`.

## Ordner
| Pfad | Inhalt |
|---|---|
| `custom_components/ara_app/` | die Integration |
| `tests/` | Tests (pytest-homeassistant-custom-component) |
| `ara/`, `packages/` | ältere Variante als Skript + `command_line`-Sensor; durch die Integration ersetzt |

## Tests
```bash
pip install pytest-homeassistant-custom-component
pytest            # Live-Test zusätzlich mit ARA_LIVE=1 und ara/.ara_token.json
```
