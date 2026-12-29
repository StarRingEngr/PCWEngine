import QtQuick
import "."

// Help — a shared FloatingPanel listing the current application's keymap (live rows).
// Unlike the old centred modal it never dims or blocks the viewport: drag it aside, collapse
// it or close it like any other floating panel.  Visible whenever backend.helpOpen is true.
Item {
    id: root
    anchors.fill: parent
    z: 690
    visible: typeof backend !== "undefined" && backend.helpOpen

    FloatingPanel {
        id: panel
        panelId: "help"
        title: "帮助 · 当前键位"
        subtitle: "Esc 关闭 · 可拖动 / 折叠"
        minW: 460
        minH: 260
        fallback: ({
            "x": Math.max(20, Math.round((root.width - 660) / 2)),
            "y": Math.max(56, Math.round((root.height - 600) / 2)),
            "w": Math.min(660, Math.max(460, root.width - 40)),
            "h": Math.min(600, Math.max(260, root.height - 80)),
            "collapsed": false, "visible": true, "z": 19, "snap": ""
        })
        onClosed: backend.closeHelp()

        ListView {
            id: helpList
            x: 16; y: 10
            width: parent.width - 32
            height: Math.max(60, parent.height - 10 - 74)
            clip: true
            model: backend.helpRows
            delegate: Rectangle {
                id: row
                required property var modelData
                required property int index
                width: ListView.view.width
                height: 32
                color: index % 2 === 0 ? Theme.inkSunken : "transparent"
                radius: 0
                Rectangle { x: 0; y: parent.height - 1; width: parent.width; height: 1; color: Theme.grid }
                Text {
                    x: 6; anchors.verticalCenter: parent.verticalCenter
                    width: 130
                    text: row.modelData.keys
                    color: Theme.accentBright
                    font.family: Theme.fontNumeric
                    font.pixelSize: 12
                    font.weight: Font.DemiBold
                    elide: Text.ElideRight
                }
                Text {
                    x: 144; anchors.verticalCenter: parent.verticalCenter
                    width: 130
                    text: row.modelData.label
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fsLabel
                    elide: Text.ElideRight
                }
                Text {
                    x: 280; anchors.verticalCenter: parent.verticalCenter
                    width: parent.width - 286
                    text: row.modelData.description
                    color: Theme.textSecondary
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fsCaption
                    elide: Text.ElideRight
                }
            }
        }
        Text {
            x: 16; anchors.bottom: parent.bottom; anchors.bottomMargin: 44
            width: parent.width - 32
            text: backend.mouseHelpNote
            color: Theme.textTertiary
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fsCaption
            wrapMode: Text.WordWrap
        }
        SquareButton {
            anchors.right: parent.right; anchors.bottom: parent.bottom
            anchors.rightMargin: 16; anchors.bottomMargin: 8
            text: "关闭 (Esc)"
            primary: true
            onClicked: backend.closeHelp()
        }
    }

    onVisibleChanged: if (visible) panel.showPanel()
    Connections {
        target: typeof backend !== "undefined" ? backend : null
        function onViewChanged() { if (backend.helpOpen) panel.showPanel() }
    }
}