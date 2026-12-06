// SensGet – horizontaler Balken (RAM, SSD …) mit derselben Farbskala wie die Instrumente
import QtQuick
import QtQuick.Layouts
import "common.js" as Stats

RowLayout {
    id: bar

    property string label: ""
    property real value: -1          // 0..100
    property string valueText: ""

    spacing: 8

    Text {
        text: bar.label
        color: "#8b93a7"
        font.pixelSize: 11
        font.bold: true
        Layout.preferredWidth: 40
    }

    Rectangle {
        Layout.fillWidth: true
        Layout.preferredHeight: 16
        radius: 4
        color: "#1d1d2b"
        border.color: "#2b2b3a"
        border.width: 1

        Rectangle {
            anchors.left: parent.left
            anchors.top: parent.top
            anchors.bottom: parent.bottom
            anchors.margins: 2
            width: Math.max(0, Math.min(1, bar.value / 100.0)) * (parent.width - 4)
            radius: 3
            color: Stats.scaleColor(bar.value)
            Behavior on width { NumberAnimation { duration: 300 } }
        }
    }

    Text {
        text: bar.valueText
        color: "#dfe3ee"
        font.pixelSize: 11
        font.family: "monospace"
    }
}
