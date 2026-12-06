// SensGet – Rundinstrument (segmentierter Bogen, 270°)
import QtQuick
import "common.js" as Stats

Item {
    id: gauge

    property string title: ""
    property real value: -1          // Füllgrad 0..100
    property string bigText: "–"
    property string topText: ""
    property string bottomText: ""

    implicitWidth: 118
    implicitHeight: 158

    // Überschrift
    Text {
        id: head
        anchors.top: parent.top
        anchors.horizontalCenter: parent.horizontalCenter
        text: gauge.title
        color: "#aeb6c8"
        font.pixelSize: 13
        font.bold: true
    }

    Rectangle {
        anchors.top: head.bottom
        anchors.topMargin: 3
        anchors.horizontalCenter: parent.horizontalCenter
        width: Math.max(34, head.implicitWidth + 10)
        height: 2
        radius: 1
        color: Stats.scaleColor(gauge.value)
    }

    Canvas {
        id: ring
        width: 106
        height: 106
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.top: head.bottom
        anchors.topMargin: 10

        property int segments: 22
        property real frac: Math.max(0, Math.min(100, gauge.value)) / 100.0
        onFracChanged: requestPaint()

        onPaint: {
            var ctx = getContext("2d");
            ctx.reset();

            var cx = width / 2, cy = height / 2;
            var r = Math.min(cx, cy) - 7;
            var start = Math.PI * 0.75;          // links unten
            var span = Math.PI * 1.5;            // 270°
            var gap = 0.06;                      // Abstand zwischen Segmenten
            var lit = frac * segments;
            var litColor = Stats.scaleColor(gauge.value);

            for (var i = 0; i < segments; i++) {
                var a0 = start + span * i / segments + gap / 2;
                var a1 = start + span * (i + 1) / segments - gap / 2;
                ctx.beginPath();
                ctx.lineWidth = 9;
                ctx.lineCap = "butt";
                ctx.strokeStyle = (i < lit) ? litColor : "#2b2b3a";
                ctx.arc(cx, cy, r, a0, a1);
                ctx.stroke();
            }
        }

        // dunkle Scheibe in der Mitte
        Rectangle {
            anchors.centerIn: parent
            width: parent.width - 34
            height: parent.height - 34
            radius: width / 2
            color: "#101019"
            border.color: "#2b2b3a"
            border.width: 1
        }

        // kleiner Wert oben in der Scheibe
        Text {
            visible: gauge.topText !== ""
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.top: parent.top
            anchors.topMargin: 26
            text: gauge.topText
            color: "#cfd5e4"
            font.pixelSize: 10
            font.family: "monospace"
        }

        // große Zahl
        Text {
            anchors.centerIn: parent
            text: gauge.bigText
            color: Stats.scaleColor(gauge.value)
            font.pixelSize: 22
            font.bold: true
            font.family: "monospace"
        }
    }

    // Beschriftung unten (z. B. Temperatur)
    Text {
        anchors.top: ring.bottom
        anchors.topMargin: 8
        anchors.horizontalCenter: parent.horizontalCenter
        text: gauge.bottomText
        color: "#9aa3b5"
        font.pixelSize: 10
        font.family: "monospace"
    }
}
