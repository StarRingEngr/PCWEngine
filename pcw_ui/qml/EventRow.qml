import QtQuick
import "."

// Timeline entry: coloured role dot + message + timestamp.
Item {
    id: root
    property string timeText: ""
    property string message: ""
    property string color: Theme.accent
    property string icon: "info"
    property bool first: false
    property bool last: false

    width: parent ? parent.width : 260
    height: Math.max(46, msg.implicitHeight + timeText_.implicitHeight + 22)

    // timeline rail
    Rectangle {
        visible: !root.last
        x: 12
        y: root.height / 2
        width: 1.5
        height: root.height / 2 + (root.last ? 0 : 6)
        color: Theme.stroke
    }
    Rectangle {
        visible: !root.first
        x: 12
        y: -6
        width: 1.5
        height: root.height / 2 + 6
        color: Theme.stroke
    }
    Rectangle {
        x: 3; y: (root.height - 20) / 2
        width: 20; height: 20
        radius: 10
        color: Theme.tint(Qt.color(root.color), 0.18)
        border.width: 1
        border.color: Theme.tint(Qt.color(root.color), 0.45)
        Icon {
            anchors.centerIn: parent
            name: root.icon
            size: 11
            color: root.color
        }
    }
    Text {
        id: msg
        anchors.left: parent.left
        anchors.leftMargin: 32
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.topMargin: 8
        text: root.message
        wrapMode: Text.Wrap
        color: Theme.text
        font.family: Theme.fontFamily
        font.pixelSize: 12
        lineHeight: 1.15
    }
    Text {
        id: timeText_
        anchors.left: parent.left
        anchors.leftMargin: 32
        anchors.top: msg.bottom
        anchors.topMargin: 3
        text: root.timeText
        color: Theme.textTertiary
        font.family: Theme.fontNumeric
        font.pixelSize: 10
    }
}