import QtQuick
import "."

// Secondary telemetry row: label left, value + unit right, optional progress bar.
Item {
    id: root
    property string label: ""
    property string value: "—"
    property string unit: ""
    property real bar: -1 // 0..1 draws a progress bar, <0 hides it
    property color barColor: Theme.accent
    property color valueColor: Theme.text
    property string icon: ""

    implicitHeight: bar >= 0 ? 46 : 30
    width: parent ? parent.width : 260

    Icon {
        id: ic
        visible: root.icon !== ""
        name: root.icon
        size: 14
        color: Theme.textTertiary
        anchors.left: parent.left
        anchors.verticalCenter: textLine.verticalCenter
    }
    Item {
        id: textLine
        anchors.left: ic.visible ? ic.right : parent.left
        anchors.leftMargin: ic.visible ? 8 : 0
        anchors.right: parent.right
        anchors.top: parent.top
        height: 30
        Text {
            anchors.left: parent.left
            anchors.verticalCenter: parent.verticalCenter
            text: root.label
            color: Theme.textSecondary
            font.family: Theme.fontFamily
            font.pixelSize: 12
        }
        Text {
            id: unitText
            visible: root.unit !== ""
            anchors.right: parent.right
            anchors.baseline: valText.baseline
            text: root.unit
            color: Theme.textTertiary
            font.family: Theme.fontNumeric
            font.pixelSize: 11
        }
        Text {
            id: valText
            anchors.right: unitText.visible ? unitText.left : parent.right
            anchors.rightMargin: unitText.visible ? 5 : 0
            anchors.verticalCenter: parent.verticalCenter
            text: root.value
            color: root.valueColor
            font.family: Theme.fontNumeric
            font.pixelSize: 14
            font.weight: Font.DemiBold
        }
    }
    Rectangle {
        visible: root.bar >= 0
        anchors.left: parent.left; anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 8
        height: 5
        radius: 2.5
        color: Theme.glassSunken
        Rectangle {
            height: parent.height
            radius: parent.radius
            width: Math.max(0, parent.width * Theme.clamp01(root.bar))
            color: root.barColor
            Behavior on width { NumberAnimation { duration: Theme.durSlow; easing.type: Easing.OutCubic } }
            Behavior on color { ColorAnimation { duration: Theme.durBase } }
        }
    }
}