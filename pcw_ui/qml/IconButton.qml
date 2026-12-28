import QtQuick
import "."

// 36px icon-only button with hover ring and delayed tooltip.
Item {
    id: root
    property string icon: "unknown"
    property string tip: ""
    property bool active: false
    property color activeColor: Theme.accent
    property int iconSize: 18
    property real buttonSize: 36
    signal clicked()

    implicitWidth: buttonSize
    implicitHeight: buttonSize
    opacity: enabled ? 1.0 : 0.4
    activeFocusOnTab: enabled

    readonly property bool hovered: mouse.containsMouse && enabled
    readonly property bool pressed: mouse.pressed && enabled

    Rectangle {
        anchors.fill: parent
        radius: Theme.rMd
        color: root.active
               ? Theme.tint(root.activeColor, root.hovered ? 0.26 : 0.18)
               : (root.pressed ? Theme.pressedFill : (root.hovered ? Theme.hoverFill : "transparent"))
        border.width: 1
        border.color: root.active ? Qt.rgba(root.activeColor.r, root.activeColor.g, root.activeColor.b, 0.55)
                                   : (root.activeFocus ? Qt.rgba(0.49, 0.75, 1, 0.8) : (root.hovered ? Theme.stroke : "transparent"))
        Behavior on color { ColorAnimation { duration: Theme.durFast } }
    }
    Icon {
        anchors.centerIn: parent
        name: root.icon
        size: root.iconSize
        color: root.active ? Theme.accentBright : (root.hovered ? Theme.text : Theme.textSecondary)
    }
    MouseArea {
        id: mouse
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: root.enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
        onClicked: if (root.enabled) root.clicked()
        onExited: tipTimer.stop()
        onEntered: if (root.tip !== "") tipTimer.restart()
    }
    Timer { id: tipTimer; interval: 380 }
    onHoveredChanged: if (!hovered) { tipTimer.stop(); tip.visible = false }

    Rectangle {
        id: tip
        visible: false
        z: 200
        anchors.horizontalCenter: parent.horizontalCenter
        y: root.height + 8
        width: tipText.implicitWidth + 18
        height: 28
        radius: 9
        color: Theme.glassElevated
        border.width: 1
        border.color: Theme.strokeStrong
        Text {
            id: tipText
            anchors.centerIn: parent
            text: root.tip
            color: Theme.text
            font.family: Theme.fontFamily
            font.pixelSize: 12
        }
        Connections {
            target: tipTimer
            function onTriggered() { tip.visible = root.hovered && root.tip !== "" }
        }
    }
}