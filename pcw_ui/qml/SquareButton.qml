import QtQuick
import "."

// Rectilinear button (radius 0).  Uses a MouseArea only — never takes keyboard focus,
// so Space / Enter pressed during flight can never re-trigger a focused button.
Item {
    id: root
    property string text: ""
    property bool primary: false
    property bool danger: false
    property bool active: false
    property bool enabled: true
    property string tip: ""
    signal clicked()
    implicitHeight: Theme.btnH
    implicitWidth: Math.max(28, label.implicitWidth + 18)
    opacity: enabled ? 1.0 : 0.45

    Rectangle {
        anchors.fill: parent
        radius: 0
        color: !root.enabled ? Theme.inkSunken
             : (mouse.pressed ? Theme.pressedFill
             : (root.primary ? Theme.accentDim
             : (root.active ? Theme.selectFill : (mouse.containsMouse ? Theme.hoverFill : Theme.inkElevated))))
        border.width: 1
        border.color: root.primary ? Theme.accent : (root.danger ? Qt.rgba(1, 0.365, 0.322, 0.65) : (root.active ? Theme.accent : Theme.line))
    }
    Text {
        id: label
        anchors.centerIn: parent
        text: root.text
        color: !root.enabled ? Theme.textDisabled : (root.primary ? Theme.text : (root.danger ? Theme.danger : Theme.text))
        font.family: Theme.fontFamily
        font.pixelSize: Theme.fsLabel
        font.weight: root.primary || root.active ? Font.DemiBold : Font.Normal
    }
    MouseArea {
        id: mouse
        anchors.fill: parent
        hoverEnabled: true
        enabled: root.enabled
        preventStealing: true
        onClicked: root.clicked()
    }
}