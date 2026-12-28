import QtQuick
import QtQuick.Controls
import "."

Item {
    id: root
    height: metrics.topbarH

    readonly property color phaseColor: {
        switch (backend.phaseKind) {
        case "ignition": return Theme.prop
        case "ascent": return Theme.accent
        case "cutoff": return Theme.warning
        case "landed": return Theme.success
        default: return Theme.textSecondary
        }
    }

    GlassPanel {
        anchors.fill: parent
        radius: 18
        padding: 0
    }

    // ---------------- left cluster: brand, vehicle name, file actions
    Row {
        anchors.left: parent.left
        anchors.leftMargin: metrics.narrow ? 10 : 14
        anchors.verticalCenter: parent.verticalCenter
        spacing: metrics.narrow ? 8 : 10

        Rectangle {
            width: 32; height: 32
            radius: 10
            gradient: Gradient {
                GradientStop { position: 0.0; color: "#6FB6FF" }
                GradientStop { position: 1.0; color: "#2F7BEA" }
            }
            Icon { anchors.centerIn: parent; name: "logo"; size: 21; color: "#FFFFFF" }
            anchors.verticalCenter: parent.verticalCenter
        }
        Column {
            anchors.verticalCenter: parent.verticalCenter
            spacing: 0
            Row {
                spacing: 7
                Text {
                    text: backend.docLabel
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: metrics.narrow ? 15 : 17
                    font.weight: Font.Bold
                    elide: Text.ElideRight
                    width: Math.min(implicitWidth, metrics.narrow ? 96 : 150)
                    anchors.verticalCenter: parent.verticalCenter
                }
                Rectangle {
                    visible: !metrics.narrow
                    width: chipText.implicitWidth + 14
                    height: 19
                    radius: 9.5
                    color: Theme.accentSoft
                    border.width: 1
                    border.color: Qt.rgba(0.49, 0.75, 1, 0.32)
                    anchors.verticalCenter: parent.verticalCenter
                    Text {
                        id: chipText
                        anchors.centerIn: parent
                        text: backend.docSourceChip
                        color: Theme.accentBright
                        font.family: Theme.fontFamily
                        font.pixelSize: 10
                        font.weight: Font.Medium
                    }
                }
            }
            Text {
                visible: !metrics.narrow
                text: backend.docSpecLine
                color: Theme.textTertiary
                font.family: Theme.fontNumeric
                font.pixelSize: 10
            }
        }

        Item { width: metrics.narrow ? 2 : 6; height: 1 }

        PillButton {
            anchors.verticalCenter: parent.verticalCenter
            variant: "secondary"
            icon: "folder"
            text: metrics.narrow ? "打开" : "打开载具"
            fontSize: 12
            height: 34
            tip: "打开载具（Ctrl+O）"
            onClicked: backend.openVehicleDialog()
        }
        IconButton {
            id: moreBtn
            anchors.verticalCenter: parent.verticalCenter
            icon: "more"
            active: moreMenu.opened
            tip: "导入外部存档（临时桥接）…"
            onClicked: moreMenu.opened ? moreMenu.close() : moreMenu.open()
        }
    }

    // ---------------- center: mission clock + phase chip
    Rectangle {
        id: missionPill
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.verticalCenter: parent.verticalCenter
        width: missionRow.implicitWidth + 30
        height: 36
        radius: 18
        color: Theme.glassSunken
        border.width: 1
        border.color: backend.phaseKind === "standby" ? Theme.stroke : Qt.rgba(root.phaseColor.r, root.phaseColor.g, root.phaseColor.b, 0.36)
        Behavior on border.color { ColorAnimation { duration: Theme.durBase } }

        Row {
            id: missionRow
            anchors.centerIn: parent
            spacing: 9
            Item {
                width: 10; height: 10
                anchors.verticalCenter: parent.verticalCenter
                Rectangle {
                    id: dotHalo
                    anchors.centerIn: parent
                    width: 10; height: 10; radius: 5
                    color: root.phaseColor
                    opacity: 0.45
                    visible: backend.phaseKind === "ignition" || backend.phaseKind === "ascent"
                    SequentialAnimation on scale {
                        running: dotHalo.visible
                        loops: Animation.Infinite
                        NumberAnimation { from: 0.8; to: 2.3; duration: 900; easing.type: Easing.OutCubic }
                        NumberAnimation { from: 2.3; to: 0.8; duration: 0; }
                        NumberAnimation { from: 2.3; to: 0.8; duration: 0; }
                    }
                    SequentialAnimation on opacity {
                        running: dotHalo.visible
                        loops: Animation.Infinite
                        NumberAnimation { from: 0.55; to: 0.0; duration: 900 }
                        NumberAnimation { from: 0.0; to: 0.55; duration: 0 }
                    }
                }
                Rectangle {
                    anchors.centerIn: parent
                    width: 8; height: 8; radius: 4
                    color: root.phaseColor
                }
            }
            Text {
                anchors.verticalCenter: parent.verticalCenter
                text: backend.clockText
                color: backend.phaseKind === "standby" ? Theme.textSecondary : Theme.text
                font.family: Theme.fontNumeric
                font.pixelSize: 17
                font.weight: Font.DemiBold
            }
            Rectangle {
                width: 1; height: 16
                color: Theme.stroke
                anchors.verticalCenter: parent.verticalCenter
            }
            Text {
                anchors.verticalCenter: parent.verticalCenter
                text: backend.phaseLabel
                color: root.phaseColor
                font.family: Theme.fontFamily
                font.pixelSize: 12
                font.weight: Font.DemiBold
            }
        }
    }

    // ---------------- right cluster: time scale, pause, reset mission, reset view, help
    Row {
        anchors.right: parent.right
        anchors.rightMargin: metrics.narrow ? 10 : 12
        anchors.verticalCenter: parent.verticalCenter
        spacing: metrics.narrow ? 5 : 7

        SegmentedControl {
            anchors.verticalCenter: parent.verticalCenter
            itemWidth: metrics.narrow ? 34 : 38
            height_: 32
            options: backend.timeScaleOptions
            currentValue: backend.timeScale
            onSelected: (value) => backend.setTimeScale(value)
        }
        Item { width: 2; height: 1 }
        IconButton {
            anchors.verticalCenter: parent.verticalCenter
            icon: backend.paused ? "play" : "pause"
            active: backend.paused
            activeColor: Theme.prop
            tip: backend.paused ? "继续（P）" : "暂停（P）"
            onClicked: backend.togglePause()
        }
        IconButton {
            anchors.verticalCenter: parent.verticalCenter
            icon: "reset"
            tip: "重置任务（0）"
            onClicked: backend.resetMission()
        }
        IconButton {
            anchors.verticalCenter: parent.verticalCenter
            icon: "viewReset"
            tip: "重置视角（R）"
            onClicked: backend.resetView()
        }
        IconButton {
            anchors.verticalCenter: parent.verticalCenter
            icon: "help"
            active: backend.helpOpen
            tip: "操作指南（H）"
            onClicked: backend.toggleHelp()
        }
    }

    // ---------------- overflow menu: external bridge import / reload
    Popup {
        id: moreMenu
        parent: root
        x: Math.min(root.width - width - 14, 250)
        y: root.height + 8
        width: 318
        padding: 6
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        background: Rectangle {
            color: Theme.glassElevated
            radius: 14
            border.width: 1
            border.color: Theme.strokeStrong
        }
        contentItem: Column {
            width: 306
            spacing: 2
            // item 1: external import (temporary bridge)
            Rectangle {
                width: parent.width
                height: 58
                radius: 10
                color: extMouse.containsMouse ? Theme.hoverFill : "transparent"
                Row {
                    anchors.fill: parent
                    anchors.leftMargin: 10
                    anchors.rightMargin: 10
                    spacing: 10
                    Icon {
                        name: "import"
                        size: 18
                        color: backend.externalAvailable ? Theme.accent : Theme.textDisabled
                        anchors.verticalCenter: parent.verticalCenter
                    }
                    Column {
                        anchors.verticalCenter: parent.verticalCenter
                        width: parent.width - 32
                        spacing: 2
                        Row {
                            spacing: 6
                            Text {
                                text: "导入外部存档"
                                color: backend.externalAvailable ? Theme.text : Theme.textDisabled
                                font.family: Theme.fontFamily
                                font.pixelSize: 13
                                font.weight: Font.Medium
                            }
                            Rectangle {
                                width: bridgeTag.implicitWidth + 10; height: 16; radius: 8
                                color: Theme.warningSoft
                                anchors.verticalCenter: parent.verticalCenter
                                Text {
                                    id: bridgeTag
                                    anchors.centerIn: parent
                                    text: "临时桥接 · 只读"
                                    color: Theme.warning
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 10
                                    font.weight: Font.Medium
                                }
                            }
                        }
                        Text {
                            width: parent.width
                            text: backend.externalAvailable ? "读取外部 .xml 存档，不改写、不回存" : "外部桥接模块尚未就绪（pcwformats 不可用）"
                            elide: Text.ElideRight
                            color: Theme.textTertiary
                            font.family: Theme.fontFamily
                            font.pixelSize: 11
                        }
                    }
                }
                MouseArea {
                    id: extMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: { moreMenu.close(); backend.importExternalDialog() }
                }
            }
            Rectangle {
                width: parent.width
                height: 44
                radius: 10
                color: reloadMouse.containsMouse ? Theme.hoverFill : "transparent"
                Row {
                    anchors.fill: parent
                    anchors.leftMargin: 10
                    spacing: 10
                    Icon { name: "reset"; size: 17; color: Theme.textSecondary; anchors.verticalCenter: parent.verticalCenter }
                    Column {
                        anchors.verticalCenter: parent.verticalCenter
                        spacing: 1
                        Text { text: "重新载入当前载具"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 13; font.weight: Font.Medium }
                        Text { text: "从磁盘重新读取并重置任务"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 11 }
                    }
                }
                MouseArea {
                    id: reloadMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: { moreMenu.close(); backend.reloadCurrent() }
                }
            }
            Rectangle {
                width: parent.width
                height: 44
                radius: 10
                color: defMouse.containsMouse ? Theme.hoverFill : "transparent"
                Row {
                    anchors.fill: parent
                    anchors.leftMargin: 10
                    spacing: 10
                    Icon { name: "command"; size: 17; color: Theme.textSecondary; anchors.verticalCenter: parent.verticalCenter }
                    Column {
                        anchors.verticalCenter: parent.verticalCenter
                        spacing: 1
                        Text { text: "打开默认载具 “New”"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 13; font.weight: Font.Medium }
                        Text { text: "原生 pcw.craft/1 示例载具"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 11 }
                    }
                }
                MouseArea {
                    id: defMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: { moreMenu.close(); backend.openDefault() }
                }
            }
        }
    }
}