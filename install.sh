#!/usr/bin/env bash
# SensGet – Installer für Kubuntu (Plasma 5 und Plasma 6)
# Aufruf:  bash install.sh
set -euo pipefail

SRC="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
DATA_DIR="$HOME/.local/share/sensget"
PLASMOID_DIR="$HOME/.local/share/plasma/plasmoids/sensget"
SERVICE_DIR="$HOME/.config/systemd/user"
SERVICE="$SERVICE_DIR/sensget.service"

echo "=== SensGet wird installiert ==="

if ! command -v python3 >/dev/null 2>&1; then
    echo "FEHLER: python3 ist nicht installiert." >&2
    exit 1
fi

# --- 1) Daemon -----------------------------------------------------------------
mkdir -p "$DATA_DIR"
cp "$SRC/sensget_daemon.py" "$DATA_DIR/sensget_daemon.py"
chmod +x "$DATA_DIR/sensget_daemon.py"

# --- 2) systemd-Benutzer-Service (startet automatisch bei jeder Anmeldung) -----
mkdir -p "$SERVICE_DIR"
cat > "$SERVICE" <<EOF
[Unit]
Description=SensGet Hardware-Monitor Daemon

[Service]
ExecStart=/usr/bin/python3 $DATA_DIR/sensget_daemon.py
Restart=always
RestartSec=2

[Install]
WantedBy=default.target
EOF

systemctl --user daemon-reload
systemctl --user enable --now sensget.service

# --- 3) Plasma-Widget ------------------------------------------------------------
# Version sauber bestimmen (plasmashell schreibt beim Beenden Qt-Rauschen auf stderr)
PLASMA_MAJOR="$(plasmashell --version 2>/dev/null | sed -n 's/^plasmashell \([0-9][0-9]*\).*/\1/p' | head -n1)"
if [ -z "$PLASMA_MAJOR" ]; then
    if command -v kpackagetool6 >/dev/null 2>&1; then PLASMA_MAJOR=6; else PLASMA_MAJOR=5; fi
fi
echo "Erkannte Plasma-Hauptversion: $PLASMA_MAJOR"

STAGE="$(mktemp -d)"
mkdir -p "$STAGE/contents/ui"
if [ "$PLASMA_MAJOR" -ge 6 ]; then
    cp "$SRC/plasmoid/metadata.json" "$STAGE/"
else
    cp "$SRC/plasmoid/metadata_plasma5.json" "$STAGE/metadata.json"
fi
cp "$SRC/plasmoid/contents/ui/common.js" "$STAGE/contents/ui/"
cp "$SRC/plasmoid/contents/ui/Gauge.qml" "$STAGE/contents/ui/"
cp "$SRC/plasmoid/contents/ui/Bar.qml" "$STAGE/contents/ui/"
cp "$SRC/plasmoid/contents/ui/NetGraph.qml" "$STAGE/contents/ui/"
if [ "$PLASMA_MAJOR" -ge 6 ]; then
    cp "$SRC/plasmoid/contents/ui/main_plasma6.qml" "$STAGE/contents/ui/main.qml"
else
    cp "$SRC/plasmoid/contents/ui/main.qml" "$STAGE/contents/ui/main.qml"
fi

if command -v kpackagetool6 >/dev/null 2>&1; then
    kpackagetool6 --type Plasma/Applet --install "$STAGE" 2>/dev/null \
        || kpackagetool6 --type Plasma/Applet --upgrade "$STAGE"
elif command -v kpackagetool5 >/dev/null 2>&1; then
    kpackagetool5 --type Plasma/Applet --install "$STAGE" 2>/dev/null \
        || kpackagetool5 --type Plasma/Applet --upgrade "$STAGE"
else
    mkdir -p "$PLASMOID_DIR/contents/ui"
    cp "$STAGE/metadata.json" "$PLASMOID_DIR/"
    cp "$STAGE/contents/ui/"* "$PLASMOID_DIR/contents/ui/"
fi
rm -rf "$STAGE"

# damit Plasma das Widget sofort in der Widget-Liste findet
if command -v kbuildsycoca6 >/dev/null 2>&1; then
    kbuildsycoca6 >/dev/null 2>&1 || true
elif command -v kbuildsycoca5 >/dev/null 2>&1; then
    kbuildsycoca5 >/dev/null 2>&1 || true
fi

# --- 4) Optional: MangoHud-Konfiguration für die FPS-Anzeige ---------------------
if command -v mangohud >/dev/null 2>&1; then
    MH_DIR="$HOME/.config/MangoHud"
    if [ ! -f "$MH_DIR/MangoHud.conf" ]; then
        mkdir -p "$MH_DIR/logs"
        cat > "$MH_DIR/MangoHud.conf" <<EOF
output_folder=$MH_DIR/logs
log_interval=500
autostart_log=0
EOF
        echo "MangoHud-Konfiguration für FPS-Logging wurde angelegt."
    else
        echo "Es existiert bereits eine MangoHud.conf – FPS-Logging bitte dort eintragen (siehe Anleitung)."
    fi
else
    echo "Hinweis: MangoHud ist nicht installiert."
    echo "Die FPS-Zeile bleibt '–', bis du mangohud installiert hast: sudo apt install mangohud"
fi

echo
echo "=== Fertig ==="
echo "Widget hinzufügen: Rechtsklick auf den Desktop -> 'Widget hinzufügen'"
echo "-> nach 'SensGet' suchen, hinzufügen und auf den zweiten Monitor ziehen."
echo
echo "Funktionstest: http://127.0.0.1:47654/stats.json im Browser öffnen"
echo "(es sollten Messwerte als JSON erscheinen)"