// SensGet – Netz-Verlauf als Liniendiagramm (Abstieg/Anstieg der letzten Sekunden)
import QtQuick
import "common.js" as Stats

Item {
    id: net

    // Liste von [down_kbps, up_kbps] – kommt vom Daemon
    property var history: []
    property int maxPoints: 120

    implicitWidth: 380
    implicitHeight: 72

    Canvas {
        id: chart
        anchors.fill: parent

        // folgt dem Verlauf des Eltern-Items und malt neu, wenn er sich ändert
        property var src: net.history
        onSrcChanged: requestPaint()

        onPaint: {
            var ctx = getContext("2d");
            ctx.reset();

            var w = width, h = height;
            var pad = 2;

            // Hintergrund mit dezentem Raster
            ctx.fillStyle = "#101019";
            ctx.fillRect(0, 0, w, h);
            ctx.strokeStyle = "#23232f";
            ctx.lineWidth = 1;
            for (var g = 1; g < 4; g++) {
                var gy = Math.round(h * g / 4) + 0.5;
                ctx.beginPath();
                ctx.moveTo(0, gy);
                ctx.lineTo(w, gy);
                ctx.stroke();
            }

            var hist = net.history || [];
            var n = hist.length;
            if (n < 2) {
                ctx.fillStyle = "#5a5f72";
                ctx.font = "10px monospace";
                ctx.fillText("Verlauf wird gesammelt …", 6, h / 2);
                return;
            }

            var peak = 1;
            for (var i = 0; i < n; i++) {
                var d = hist[i][0], u = hist[i][1];
                if (Stats.isNum(d) && d > peak) peak = d;
                if (Stats.isNum(u) && u > peak) peak = u;
            }

            function drawSeries(idx, color, fill) {
                ctx.beginPath();
                var started = false;
                for (var k = 0; k < n; k++) {
                    var v = hist[k][idx];
                    if (!Stats.isNum(v)) v = 0;
                    var x = pad + (w - 2 * pad) * k / (n - 1);
                    var y = h - pad - (h - 2 * pad) * (v / peak);
                    if (!started) { ctx.moveTo(x, y); started = true; }
                    else { ctx.lineTo(x, y); }
                }
                ctx.strokeStyle = color;
                ctx.lineWidth = 1.5;
                ctx.stroke();
                if (fill) {
                    ctx.lineTo(w - pad, h - pad);
                    ctx.lineTo(pad, h - pad);
                    ctx.closePath();
                    ctx.globalAlpha = 0.18;
                    ctx.fillStyle = color;
                    ctx.fill();
                    ctx.globalAlpha = 1.0;
                }
            }

            drawSeries(0, "#57c778", true);   // Download
            drawSeries(1, "#5aa9e8", false);  // Upload

            // Spitze rechts als Beschriftung
            ctx.fillStyle = "#8b93a7";
            ctx.font = "9px monospace";
            ctx.fillText(Stats.fmtRate(peak), w - 62, 11);
        }
    }

    // Legende
    Row {
        anchors.left: parent.left
        anchors.bottom: parent.bottom
        anchors.leftMargin: 4
        anchors.bottomMargin: 2
        spacing: 10

        Repeater {
            model: [{ c: "#57c778", t: "Download" }, { c: "#5aa9e8", t: "Upload" }]
            Row {
                spacing: 4
                Rectangle { width: 8; height: 2; radius: 1; color: modelData.c; anchors.verticalCenter: parent.verticalCenter }
                Text { text: modelData.t; color: "#8b93a7"; font.pixelSize: 9 }
            }
        }
    }
}
