#!/usr/bin/env bash
# SensGet – Deinstallation
# Aufruf:  bash uninstall.sh
set -euo pipefail

echo "=== SensGet wird entfernt ==="

systemctl --user disable --now sensget.service 2>/dev/null || true
rm -f "$HOME/.config/systemd/user/sensget.service"
systemctl --user daemon-reload

rm -rf "$HOME/.local/share/sensget"

if command -v kpackagetool6 >/dev/null 2>&1; then
    kpackagetool6 --type Plasma/Applet --remove sensget 2>/dev/null || true
elif command -v kpackagetool5 >/dev/null 2>&1; then
    kpackagetool5 --type Plasma/Applet --remove sensget 2>/dev/null || true
fi
rm -rf "$HOME/.local/share/plasma/plasmoids/sensget"
rm -rf "$HOME/.cache/sensget"

echo "Fertig. Falls das Widget noch auf dem Desktop zu sehen ist:"
echo "ab- und wieder anmelden, oder 'systemctl --user restart plasma-plasmashell' ausführen."