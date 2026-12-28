import QtQuick
import "."

// One selectable part instance (identity = uid).
Item {
    id: root
    property int uid: -1
    property string title: ""
    property string sub: ""
    property string massText: ""
    property string role: "unknown"
    property string icon: "unknown"
    property string color: Theme.roleUnknown
    property bool selected: false
    property bool crew: false
    signal clicked(int uid)
    signal hovered(int uid, bool entered)

    height: 48
    width: parent ? parent.width : 260

    readonly property bool hovered_: rowMouse.containsMouse

    Rectangle {
        anchors.fill: parent
        radius: Theme.rMd
        color: root.selected ? Theme.accentSoft : (root.hovered_ ? Qt.rgba(1, 1, 1, 0.055) : "transparent")
        border.width: 1
        border.color: root.selected ? Qt.rgba(0.49, 0.75, 1, 0.42) : "transparent"
        Behavior on color { ColorAnimation { duration: Theme.durFast } }
    }
    // selected left accent bar
    Rectangle {
        visible: root.selected
        x: 0; y: 11
        width: 3; height: 26
        radius: 1.5
        color: Theme.accentBright
    }
    Rectangle {
        id: badge
        x: 10; y: 9
        width: 30; height: 30
        radius: 9
        color: Theme.tint(Qt.color(root.color), 0.16)
        border.width: 1
        border.color: Theme.tint(Qt.color(root.color), 0.30)
        Icon {
            anchors.centerIn: parent
            name: root.icon
            size: 17
            color: root.color
        }
    }
    Column {
        anchors.left: badge.right
        anchors.leftMargin: 10
        anchors.right: massCol.left
        anchors.rightMargin: 6
        anchors.verticalCenter: parent.verticalCenter
        spacing: 1
        Text {
            width: parent.width
            text: root.title
            elide: Text.ElideRight
            color: root.selected ? Theme.text : (root.hovered_ ? Theme.text : "#E4ECF7")
            font.family: Theme.fontFamily
            font.pixelSize: 13
            font.weight: Font.Medium
        }
        Text {
            width: parent.width
            text: root.sub
            elide: Text.ElideRight
            color: Theme.textTertiary
            font.family: Theme.fontNumeric
            font.pixelSize: 10
        }
    }
    Column {
        id: massCol
        anchors.right: parent.right
        anchors.rightMargin: 10
        anchors.verticalCenter: parent.verticalCenter
        spacing: 1
        Text {
            anchors.right: parent.right
            text: root.massText
            color: root.selected ? Theme.text : Theme.textSecondary
            font.family: Theme.fontNumeric
            font.pixelSize: 12
            font.weight: Font.DemiBold
        }
        Text {
            anchors.right: parent.right
            visible: root.crew
            text: root.crew ? "不渲染" : ""
            color: Theme.textTertiary
            font.family: Theme.fontFamily
            font.pixelSize: 10
        }
    }
    MouseArea {
        id: rowMouse
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: root.clicked(root.uid)
        onEntered: root.hovered(root.uid, true)
        onExited: root.hovered(root.uid, false)
    }
}