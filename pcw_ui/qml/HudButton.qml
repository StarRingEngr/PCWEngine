import QtQuick

Rectangle {
    id: root
    property string label: ""
    property bool active: false
    property bool danger: false
    signal clicked()

    implicitWidth: Math.max(42, labelText.implicitWidth + 22)
    implicitHeight: 32
    radius: 6
    color: active ? "#1d6ca8"
           : danger ? (hover.hovered ? "#8f3636" : "#5a2626")
           : (hover.hovered ? "#1b3b58" : "#122a40")
    border.width: 1
    border.color: active ? "#67c8ff" : (danger ? "#b45a5a" : "#2c4f6c")
    opacity: enabled ? 1.0 : 0.4

    Text {
        id: labelText
        anchors.centerIn: parent
        text: root.label
        color: root.active ? "#ffffff" : "#d9e9f8"
        font.family: "Microsoft YaHei UI"
        font.pixelSize: 13
        font.bold: root.active
    }

    MouseArea {
        id: hover
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        property bool hovered: containsMouse
        onClicked: root.clicked()
        onWheel: (wheel) => { wheel.accepted = true }
    }
}