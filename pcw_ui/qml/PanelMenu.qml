import QtQuick
import "."

// Rectilinear dropdown listing all floating panels (visibility toggles) plus layout controls.
// `items`: [{ id, title, visible, collapsed }].  The owner connects the signals to its panels.
Item {
    id: root
    property bool open: false
    property var items: []
    signal togglePanel(string id)
    signal showAll()
    signal resetLayout()
    z: 400

    SquareButton {
        id: btn
        text: "窗口 ▾"
        active: root.open
        onClicked: root.open = !root.open
    }

    Rectangle {
        visible: root.open
        x: 0
        y: btn.height + 2
        width: 236
        height: col.implicitHeight + 12
        radius: 0
        color: Theme.ink
        border.width: 1
        border.color: Theme.lineStrong

        Column {
            id: col
            x: 0; y: 6
            width: parent.width
            Repeater {
                model: root.items
                delegate: Rectangle {
                    id: row
                    required property var modelData
                    width: col.width
                    height: 26
                    color: rm.containsMouse ? Theme.hoverFill : "transparent"
                    Rectangle {
                        x: 8; anchors.verticalCenter: parent.verticalCenter
                        width: 12; height: 12
                        color: row.modelData.visible ? Theme.accent : "transparent"
                        border.width: 1
                        border.color: row.modelData.visible ? Theme.accent : Theme.lineBright
                    }
                    Text {
                        x: 28; anchors.verticalCenter: parent.verticalCenter
                        text: row.modelData.title + (row.modelData.visible && row.modelData.collapsed ? "（已折叠）" : "")
                        color: row.modelData.visible ? Theme.text : Theme.textSecondary
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fsLabel
                    }
                    MouseArea {
                        id: rm
                        anchors.fill: parent
                        hoverEnabled: true
                        onClicked: { root.togglePanel(row.modelData.id); root.open = false }
                    }
                }
            }
            Rectangle { width: col.width; height: 1; color: Theme.line; y: 2 }
            Rectangle {
                width: col.width; height: 26
                color: allMouse.containsMouse ? Theme.hoverFill : "transparent"
                Text { x: 28; anchors.verticalCenter: parent.verticalCenter; text: "显示全部面板"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fsLabel }
                MouseArea { id: allMouse; anchors.fill: parent; hoverEnabled: true; onClicked: { root.showAll(); root.open = false } }
            }
            Rectangle {
                width: col.width; height: 26
                color: resetMouse.containsMouse ? Theme.hoverFill : "transparent"
                Text { x: 28; anchors.verticalCenter: parent.verticalCenter; text: "恢复默认布局"; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: Theme.fsLabel }
                MouseArea { id: resetMouse; anchors.fill: parent; hoverEnabled: true; onClicked: { root.resetLayout(); root.open = false } }
            }
        }
    }
}