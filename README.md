# SensGet

![sensget](docs/sensget-wordmark.png)

Hardware‑Monitor‑Widget für KDE Plasma 5/6 – ein Befehl zur Installation, keine Konfiguration nötig.
Temperaturen, Taktraten, Auslastung, Netzwerk und FPS – dunkel, kompakt und ohne Einrichtung einsatzbereit.

![sensget](docs/sensget.png) ![sensget](docs/Bildschirmfoto_20261206_205504-1.png)

SensGet zeigt dir auf dem Desktop, was deine Hardware gerade macht: CPU und GPU als segmentierte Rundinstrumente, VRAM, RAM als Balken, Netzwerk als Liniendiagramm der letzten 120 Sekunden und FPS über MangoHud. Farbskala von grün bis rot, damit du Probleme auf einen Blick siehst.

Installation: ein Befehl.

```bash
bash install.sh
`

Das war's. install.sh
 erkennt deine Plasma‑Version (5 oder 6) automatisch, legt den Mess‑Daemon an, richtet ihn als systemd‑Benutzerdienst ein (startet künftig von selbst bei jeder Anmeldung) und meldet das Widget bei Plasma an. Right afterwards: Rechtsklick auf den Desktop → „Widget hinzufügen“ → SensGet.

Keine Anpassungen nötig. Kein sudo, keine Daemon‑Konfiguration, keine Treiber‑Settings, keine manuelle JSON‑Datei, keine zusätzlichen Pakete (python3 ist auf jedem Kubuntu/Plasma‑System ohnehin vorhanden). Eine Intel‑iGPU liefert Last, Takt, Temperatur und geteilten GPU‑Speicher ebenfalls ohne Root‑Rechte. Auch mehrere Grafikkarten funktionieren sofort: ein Klick auf GPU … ⇄ schaltet um, die Auswahl merkt sich SensGet selbst.

Alles rückstandsfrei entfernbar mit bash uninstall.sh.



**Version 1.1 – läuft unter Plasma 6 und Plasma 5.**
Der Hinweis „Nicht unterstütztes Miniprogramm … nicht mit Plasma 6 kompatibel“
kam dadurch, dass in der `metadata.json` der Eintrag
`"X-Plasma-API-Minimum-Version": "6.0"` fehlte – ohne ihn lehnt Plasma 6 das
Widget ab. Zusätzlich ist das QML für Plasma 6 umgebaut: Wurzelobjekt ist jetzt
`PlasmoidItem`, der Inhalt hängt in `fullRepresentation` (direkte Kinder des
`PlasmoidItem` rendert Plasma 6 nicht – deshalb war das Widget leer), und der
Datenabruf (XMLHttpRequest) läuft im QML-Kontext statt in der `.pragma library`.
Ab 1.1 zeigt das Widget CPU/GPU/VRAM als segmentierte Rundinstrumente, RAM als Balken
und das Netzwerk als Liniendiagramm (letzten 120 s aus dem Daemon); Farbskala
0–50 % grün, 50–70 % gelb, 70–80 % orange, >80 % rot (zentral in `common.js`).
Ab 1.1 kann man zwischen mehreren Grafikkarten umschalten: der Daemon listet alle Karten
(im JSON als `gpus`), ein Klick auf `GPU … ⇄` in der Kopfzeile (oder `curl -X POST
"http://127.0.0.1:47654/gpu?select=card1"`) wählt die nächste; die Wahl steht in
`~/.config/sensget/config.json`, `select=auto` stellt die Automatik wieder her.

**Intel-iGPU (i915/xe):** GPU-Last, Takt, Temperatur und der gemeinsam genutzte
GPU-Speicher werden ohne Root-Rechte angezeigt. Die Last kommt aus den DRM-Engine-Zeiten
in `/proc/<pid>/fdinfo`, der Speicher aus `drm-total-system0` (bzw. `drm-total-vram0`).
Da eine iGPU keinen eigenen VRAM hat, zeigt das VRAM-Instrument den Shared Memory
(„verwendet / Systemspeicher“). Die Temperatur ist die CPU-Package-Temperatur, weil der
i915-Treiber meist keinen eigenen GPU-Temperatursensor bereitstellt. `intel_gpu_top` und
sudo sind dafür nicht nötig.

Für Plasma 5 liegt die alte Fassung als `contents/ui/main.qml` unverändert bei
(`main_plasma6.qml` wird vom `install.sh` je nach Version ausgewählt).

## Inhalt

| Datei | Zweck |
|---|---|
| `install.sh` | installiert Daemon + Widget (Plasma 5 & 6) |
| `uninstall.sh` | entfernt alles wieder |
| `sensget_daemon.py` | misst die Hardware und liefert Werte über `http://127.0.0.1:47654/stats.json` |
| `plasmoid/` | das eigentliche Desktop-Widget (QML) |
| `sensget_anleitung.html` | komplette Anleitung (deutsch) |

## Schnellstart

```bash
cd sensget
bash install.sh
```

Danach: Rechtsklick auf den Desktop → „Widget hinzufügen“ → **SensGet**.

Details, FPS-Einrichtung (MangoHud) und Fehlerbehebung stehen in
`sensget_anleitung.html`.
