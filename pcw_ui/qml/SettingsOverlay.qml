import QtQuick
import "."

// Settings — a shared FloatingPanel (draggable / resizable / collapsible / snappable).
// The controller suspends game keys while it is open and captures the next raw key press for
// the selected action (Esc cancels).  Visibility is driven by backend.settingsOpen, so the
// panel can be re-opened from the top bar ("设置") or the keymap at any time.
Item {
    id: root
    anchors.fill: parent
    z: 700
    visible: typeof backend !== "undefined" && backend.settingsOpen

    FloatingPanel {
        id: panel
        panelId: "settings"
        title: "设置 · 键位与视角"
        subtitle: typeof backend !== "undefined" ? backend.settingsPathText : ""
        minW: 460
        minH: 280
        fallback: ({
            "x": Math.max(20, Math.round((root.width - 620) / 2)),
            "y": Math.max(56, Math.round((root.height - 560) / 2)),
            "w": Math.min(620, Math.max(460, root.width - 40)),
            "h": Math.min(560, Math.max(280, root.height - 80)),
            "collapsed": false, "visible": true, "z": 20, "snap": ""
        })
        onClosed: backend.closeSettings()

        // capture banner
        Rectangle {
            id: banner
            x: 16; y: 10; width: parent.width - 32; height: 34
            color: Theme.selectFill
            border.width: 1
            border.color: backend.rebindAction !== "" ? Theme.accent : Theme.line
            radius: 0
            Text {
                x: 10; anchors.verticalCenter: parent.verticalCenter
                text: backend.rebindAction !== ""
                      ? ("按下新按键以绑定…（Esc 取消）  " + (backend.rebindMessage || ""))
                      : (backend.rebindMessage || "点击右侧“改键”后按下新按键；冲突会被拒绝并提示。")
                color: backend.rebindAction !== "" ? Theme.accentBright : Theme.textSecondary
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fsLabel
                elide: Text.ElideRight
                width: parent.width - 20
            }
        }

        ListView {
            id: list
            x: 16; y: 50
            width: parent.width - 32
            height: Math.max(40, parent.height - 50 - 46)
            clip: true
            model: backend.bindingsRows
            spacing: 0
            delegate: Rectangle {
                id: row
                required property var modelData
                required property int index
                width: ListView.view.width
                height: 30
                color: index % 2 === 0 ? Theme.inkSunken : "transparent"
                radius: 0
                Rectangle { x: 0; y: parent.height - 1; width: parent.width; height: 1; color: Theme.grid }
                Text {
                    x: 8; anchors.verticalCenter: parent.verticalCenter
                    width: 190
                    text: row.modelData.label
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fsLabel
                    elide: Text.ElideRight
                }
                Text {
                    x: 204; anchors.verticalCenter: parent.verticalCenter
                    width: 150
                    text: row.modelData.key
                    color: row.modelData.action === backend.rebindAction ? Theme.accentBright : Theme.textSecondary
                    font.family: Theme.fontNumeric
                    font.pixelSize: 12
                }
                SquareButton {
                    anchors.right: parent.right
                    anchors.rightMargin: 8
                    anchors.verticalCenter: parent.verticalCenter
                    width: 72
                    height: 22
                    text: row.modelData.action === backend.rebindAction ? "等待按键" : "改键"
                    active: row.modelData.action === backend.rebindAction
                    onClicked: backend.beginRebind(row.modelData.action)
                }
            }
        }

        Row {
            anchors.left: parent.left; anchors.bottom: parent.bottom
            anchors.leftMargin: 16; anchors.bottomMargin: 8
            spacing: 8
            SquareButton { text: "恢复默认键位"; onClicked: backend.resetBindings() }
            SquareButton {
                text: backend.ringsVisible ? "姿态双环：显示" : "姿态双环：隐藏"
                active: backend.ringsVisible
                onClicked: backend.toggleRings()
            }
        }
        SquareButton {
            anchors.right: parent.right; anchors.bottom: parent.bottom
            anchors.rightMargin: 16; anchors.bottomMargin: 8
            text: "关闭"
            primary: true
            onClicked: backend.closeSettings()
        }
    }

    onVisibleChanged: if (visible) panel.showPanel()
    Connections {
        target: typeof backend !== "undefined" ? backend : null
        function onSettingsChanged() { if (backend.settingsOpen) panel.showPanel() }
    }
}