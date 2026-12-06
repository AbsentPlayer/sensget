// SensGet – Hardware-Monitor-Widget (Plasma 6 / Qt 6)
import QtQuick
import QtQuick.Layouts
import org.kde.plasma.core as PlasmaCore
import org.kde.plasma.plasmoid
import "common.js" as Stats

PlasmoidItem {
    id: root

    implicitWidth: 404
    implicitHeight: 424

    // eigenes dunkles Aussehen, kein Plasma-Rahmen dahinter
    Plasmoid.backgroundHints: PlasmaCore.Types.NoBackground

    // Plasma 6 rendert den Inhalt über die fullRepresentation
    preferredRepresentation: fullRepresentation

    property var data: null
    property bool online: false

    // Bequeme Zugriffe, auch wenn noch keine Daten da sind
    property var cpu:  (data && data.cpu)  ? data.cpu  : ({ temp: null, mhz: null, load: null })
    property var gpu:  (data && data.gpu)  ? data.gpu  : ({ temp: null, mhz: null, load: null, vram_used: null, vram_total: null })
    property var ram:  (data && data.ram)  ? data.ram  : ({ used_gb: null, total_gb: null, pct: null })
    property var disk: (data && data.disk) ? data.disk : ({ name: null, busy: null, temp: null })
    property var net:  (data && data.net)  ? data.net  : ({ iface: null, down_kbps: null, up_kbps: null, history: [] })
    property var fps:  data ? data.fps : null
    property var gpus: (data && data.gpus) ? data.gpus : []

    // VRAM-Auslastung in Prozent
    readonly property real vramPct: (Stats.isNum(gpu.vram_used) && Stats.isNum(gpu.vram_total) && gpu.vram_total > 0)
                                    ? (100.0 * gpu.vram_used / gpu.vram_total) : -1

    // GPU-Umschaltung: nächste Karte aus der Liste an den Daemon melden
    function cycleGpu() {
        if (gpus.length < 2) return;
        var ids = gpus.map(function (g) { return g.id; });
        var i = ids.indexOf(root.gpu.id);
        var next = ids[(i + 1) % ids.length];
        var xhr = new XMLHttpRequest();
        xhr.open("POST", Stats.GPU_URL + "?select=" + next, true);
        xhr.send();
    }

    // kurzer Name für die Kopfzeile, z. B. „RX 9070“ statt
    // „Advanced Micro Devices [AMD/ATI] Navi 48 [Radeon RX 9070/9070 XT]“
    function gpuName() {
        var n = String(root.gpu.name || "");
        var brackets = n.match(/\[([^\]]+)\]/g);
        if (brackets && brackets.length) {
            var inner = brackets[brackets.length - 1].slice(1, -1);
            var pick = inner.split("/")[0].trim();
            if (/\d/.test(pick)) {
                n = pick.replace(/^Radeon\s+/, "").replace(/^Intel\s+/, "");
            } else {
                n = inner;
            }
        }
        return n.length > 16 ? n.substring(0, 15) + "…" : n;
    }

    // Datenabfrage (XMLHttpRequest gibt es nur im QML-Kontext, nicht in .pragma library)
    function fetchStats() {
        var xhr = new XMLHttpRequest();
        xhr.open("GET", Stats.URL, true);
        xhr.timeout = 3000;
        xhr.onload = function () {
            if (xhr.status === 200) {
                try {
                    root.data = JSON.parse(xhr.responseText);
                    root.online = true;
                    return;
                } catch (e) { /* fällt auf offline */ }
            }
            root.online = false;
        };
        xhr.onerror = function () { root.online = false; };
        xhr.ontimeout = function () { root.online = false; };
        try {
            xhr.send();
        } catch (e) {
            root.online = false;
        }
    }

    Timer {
        interval: 1000
        running: true
        repeat: true
        triggeredOnStart: true
        onTriggered: root.fetchStats()
    }

    fullRepresentation: Rectangle {
        id: panel
        radius: 12
        color: "#14141f"
        opacity: 0.93
        border.color: "#2e2e48"
        border.width: 1

        ColumnLayout {
            anchors.fill: parent
            anchors.margins: 12
            spacing: 8

            // Kopfzeile
            RowLayout {
                spacing: 6
                Text {
                    text: "sensget"
                    color: "#8b93a7"
                    font.pixelSize: 10
                    font.bold: true
                }
                Text {
                    visible: root.gpus.length > 1
                    text: "GPU " + root.gpuName() + "  ⇄"
                    color: root.gpus.length > 1 ? "#8b93a7" : "#8b93a7"
                    font.pixelSize: 9
                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: root.cycleGpu()
                    }
                }
                Item { Layout.fillWidth: true }
                Text {
                    visible: !root.online
                    text: "offline"
                    color: "#ff6b6b"
                    font.pixelSize: 9
                }
                Rectangle {
                    width: 8; height: 8; radius: 4
                    color: root.online ? "#57c778" : "#ff6b6b"
                }
            }

            // Rundinstrumente: CPU / GPU / VRAM
            RowLayout {
                Layout.alignment: Qt.AlignHCenter
                spacing: 12

                Gauge {
                    title: "CPU"
                    value: Stats.isNum(root.cpu.load) ? root.cpu.load : -1
                    topText: Stats.fmtGhz(root.cpu.mhz)
                    bigText: Stats.fmtPct(root.cpu.load)
                    bottomText: Stats.fmtTemp(root.cpu.temp)
                }
                Gauge {
                    title: "GPU"
                    value: Stats.isNum(root.gpu.load) ? root.gpu.load : -1
                    topText: Stats.fmtMhz(root.gpu.mhz)
                    bigText: Stats.fmtPct(root.gpu.load)
                    bottomText: Stats.fmtTemp(root.gpu.temp)
                }
                Gauge {
                    title: "VRAM"
                    value: root.vramPct
                    topText: (Stats.isNum(root.gpu.mem_mhz) ? Stats.fmtMhz(root.gpu.mem_mhz) : "")
                    bigText: (root.vramPct >= 0 ? Math.round(root.vramPct) + " %" : "–")
                    bottomText: (Stats.isNum(root.gpu.vram_used) && Stats.isNum(root.gpu.vram_total))
                                ? root.gpu.vram_used.toFixed(1) + " / " + Math.round(root.gpu.vram_total) + " GB" : "–"
                }
            }

            // RAM als Balken (gleiche Farbskala wie die Instrumente)
            Bar {
                Layout.fillWidth: true
                label: "RAM"
                value: Stats.isNum(root.ram.pct) ? root.ram.pct : -1
                valueText: (Stats.isNum(root.ram.used_gb) ? root.ram.used_gb.toFixed(1) + " / " + root.ram.total_gb.toFixed(1) + " GB" : "–")
                           + "  " + Stats.fmtPct(root.ram.pct)
            }

            // SSD / NVMe
            RowLayout {
                spacing: 8
                Text { text: "SSD"; color: "#8b93a7"; font.pixelSize: 11; font.bold: true; Layout.preferredWidth: 40 }
                Text {
                    text: Stats.fmtTemp(root.disk.temp)
                    color: Stats.tempColor(root.disk.temp)
                    font.pixelSize: 12; font.family: "monospace"
                }
                Text {
                    text: (root.disk.name ? root.disk.name + "  " : "") + "·  " + Stats.fmtPct(root.disk.busy)
                    color: "#dfe3ee"; font.pixelSize: 12; font.family: "monospace"
                }
            }

            // Belegter Speicher auf der SSD (gleiche Farbskala wie beim RAM)
            Bar {
                Layout.fillWidth: true
                label: ""
                value: Stats.isNum(root.disk.pct) ? root.disk.pct : -1
                valueText: (Stats.isNum(root.disk.used_gb) && Stats.isNum(root.disk.total_gb))
                           ? root.disk.used_gb.toFixed(1) + " / " + root.disk.total_gb.toFixed(1) + " GB  "
                             + Stats.fmtPct(root.disk.pct)
                           : "–"
            }

            // Netzwerk
            RowLayout {
                spacing: 8
                Text { text: "NET"; color: "#8b93a7"; font.pixelSize: 11; font.bold: true; Layout.preferredWidth: 40 }
                Text {
                    text: "↓ " + Stats.fmtRate(root.net.down_kbps) + "   ↑ " + Stats.fmtRate(root.net.up_kbps)
                    color: "#dfe3ee"; font.pixelSize: 12; font.family: "monospace"
                }
                Text {
                    text: root.net.iface ? root.net.iface : ""
                    color: "#8b93a7"; font.pixelSize: 10
                    Layout.fillWidth: true
                    horizontalAlignment: Text.AlignRight
                }
            }

            // Netzwerk-Verlauf
            NetGraph {
                Layout.fillWidth: true
                Layout.preferredHeight: 72
                history: root.net.history ? root.net.history : []
            }

            // FPS (aus MangoHud-Logging, wenn ein Spiel läuft)
            RowLayout {
                spacing: 8
                Text { text: "FPS"; color: "#8b93a7"; font.pixelSize: 11; font.bold: true; Layout.preferredWidth: 40 }
                Text {
                    text: (root.fps && Stats.isNum(root.fps.fps))
                          ? Math.round(root.fps.fps) + " FPS"
                            + (Stats.isNum(root.fps.frametime) ? "  (" + root.fps.frametime.toFixed(1) + " ms)" : "")
                          : "–"
                    color: (root.fps && Stats.isNum(root.fps.fps)) ? "#57c778" : "#9aa0a6"
                    font.pixelSize: 12; font.family: "monospace"
                }
                Text {
                    visible: !!(root.fps && root.fps.app)
                    text: (root.fps && root.fps.app) ? root.fps.app : ""
                    color: "#8b93a7"; font.pixelSize: 10
                    elide: Text.ElideRight
                    Layout.fillWidth: true
                }
            }
        }
    }
}
