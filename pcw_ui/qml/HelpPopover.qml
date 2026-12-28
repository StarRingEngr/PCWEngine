import QtQuick
import "."

// Help overlay: shortcuts (camera / flight / files) + view toggles.
Item {
    id: root
    visible: opacity > 0.001
    opacity: backend.helpOpen ? 1.0 : 0.0
    Behavior on opacity { NumberAnimation { duration: Theme.durBase; easing.type: Easing.OutCubic } }

    // scrim
    Rectangle {
        anchors.fill: parent
        color: Theme.scrim
        MouseArea {
            anchors.fill: parent
            acceptedButtons: Qt.AllButtons
            onClicked: backend.toggleHelp()
            onWheel: (wheel) => wheel.accepted = true
        }
    }

    component KeyCap: Rectangle {
        property string label: ""
        width: Math.max(26, labelText.implicitWidth + 14)
        height: 22
        radius: 6
        color: Theme.glassSunken
        border.width: 1
        border.color: Theme.strokeStrong
        Text {
            id: labelText
            anchors.centerIn: parent
            text: parent.label
            color: Theme.text
            font.family: Theme.fontNumeric
            font.pixelSize: 11
            font.weight: Font.DemiBold
        }
    }

    component ShortcutRow: Item {
        property var keys: []
        property string label: ""
        width: parent ? parent.width : 0
        height: 30
        Row {
            anchors.left: parent.left
            anchors.verticalCenter: parent.verticalCenter
            spacing: 4
            Repeater {
                model: parent.parent.keys
                delegate: KeyCap { label: modelData }
            }
        }
        Text {
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            text: parent.label
            color: Theme.textSecondary
            font.family: Theme.fontFamily
            font.pixelSize: 12
        }
    }

    component SectionTitle: Text {
        text: ""
        color: Theme.accentBright
        font.family: Theme.fontFamily
        font.pixelSize: 12
        font.weight: Font.DemiBold
        font.letterSpacing: 1.2
    }

    GlassPanel {
        id: card
        anchors.centerIn: parent
        width: Math.min(720, root.width - 120)
        height: Math.min(600, root.height - 56)
        padding: 0
        radius: 20
        tint: Theme.glassElevated

        // header
        Item {
            id: header
            anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
            anchors.leftMargin: 26; anchors.rightMargin: 18
            height: 74
            Column {
                anchors.left: parent.left
                anchors.verticalCenter: parent.verticalCenter
                spacing: 4
                Text {
                    text: "操作指南"
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: 22
                    font.weight: Font.DemiBold
                }
                Text {
                    text: "PCWEngine 视角控制、飞行操作与文件快捷键"
                    color: Theme.textSecondary
                    font.family: Theme.fontFamily
                    font.pixelSize: 12
                }
            }
            IconButton {
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                icon: "close"
                tip: "关闭 (Esc)"
                onClicked: backend.toggleHelp()
            }
        }
        Rectangle { anchors.left: parent.left; anchors.right: parent.right; anchors.top: header.bottom; anchors.leftMargin: 26; anchors.rightMargin: 26; height: 1; color: Theme.stroke }

        // shortcut columns
        Item {
            id: body
            anchors.left: parent.left; anchors.right: parent.right; anchors.top: header.bottom; anchors.bottom: footer.top
            anchors.leftMargin: 26; anchors.rightMargin: 26; anchors.topMargin: 14; anchors.bottomMargin: 10

            Column {
                id: colA
                x: 0
                width: (parent.width - 40) / 2
                spacing: 6
                SectionTitle { text: "视角" }
                ShortcutRow { keys: ["右键拖拽"]; label: "环绕旋转" }
                ShortcutRow { keys: ["中键拖拽"]; label: "平移视野" }
                ShortcutRow { keys: ["滚轮"]; label: "缩放（朝光标）" }
                ShortcutRow { keys: ["F"]; label: "聚焦选中部件 / 整箭" }
                ShortcutRow { keys: ["R"]; label: "重置视角" }
                ShortcutRow { keys: ["双击"]; label: "重置视角" }
                ShortcutRow { keys: ["右键单击"]; label: "取消选择" }

                Item { width: 1; height: 4 }
                SectionTitle { text: "飞行" }
                ShortcutRow { keys: ["Space"]; label: "点火发射 / 强制关机 / 再点火" }
                ShortcutRow { keys: ["W", "S"]; label: "节流阀 +5% / −5%" }
                ShortcutRow { keys: ["P"]; label: "暂停 / 继续" }
            }

            Column {
                id: colB
                x: (parent.width - 40) / 2 + 40
                width: (parent.width - 40) / 2
                spacing: 6
                SectionTitle { text: "时间与任务" }
                ShortcutRow { keys: ["1", "2", "3"]; label: "时间倍率 0.5× / 1× / 2×" }
                ShortcutRow { keys: ["0"]; label: "重置任务" }
                ShortcutRow { keys: ["Esc"]; label: "关闭浮层 / 取消选择" }

                Item { width: 1; height: 4 }
                SectionTitle { text: "文件与帮助" }
                ShortcutRow { keys: ["Ctrl", "O"]; label: "打开载具…" }
                ShortcutRow { keys: ["Ctrl", "I"]; label: "导入外部 XML（只读桥接）…" }
                ShortcutRow { keys: ["Ctrl", "R"]; label: "重新加载当前载具" }
                ShortcutRow { keys: ["Home"]; label: "回到默认载具" }
                ShortcutRow { keys: ["H", "?"]; label: "打开 / 关闭本指南" }

                Item { width: 1; height: 6 }
                SectionTitle { text: "视角辅助" }
                Row {
                    width: parent.width
                    spacing: 8
                    PillButton {
                        text: "跟随火箭"
                        icon: "follow"
                        variant: backend.followEnabled ? "subtle" : "secondary"
                        tip: ""
                        onClicked: backend.setFollowEnabled(!backend.followEnabled)
                    }
                    PillButton {
                        text: "发射震动"
                        icon: "bolt"
                        variant: backend.shakeEnabled ? "subtle" : "secondary"
                        onClicked: backend.setShakeEnabled(!backend.shakeEnabled)
                    }
                }
            }
        }

        // footer
        Item {
            id: footer
            anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
            anchors.leftMargin: 26; anchors.rightMargin: 26
            height: 46
            Rectangle { anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top; height: 1; color: Theme.stroke }
            Text {
                anchors.left: parent.left
                anchors.verticalCenter: parent.verticalCenter
                anchors.verticalCenterOffset: 4
                text: "提示：把 .pcwcraft.json 或 .xml 文件拖入窗口即可导入"
                color: Theme.textTertiary
                font.family: Theme.fontFamily
                font.pixelSize: 12
            }
            Row {
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                anchors.verticalCenterOffset: 4
                spacing: 6
                Text { text: "按"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 12; anchors.verticalCenter: parent.verticalCenter }
                KeyCap { label: "Esc" }
                Text { text: "关闭"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 12; anchors.verticalCenter: parent.verticalCenter }
            }
        }
    }
}