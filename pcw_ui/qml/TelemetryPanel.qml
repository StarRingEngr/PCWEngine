import QtQuick
import "."

// Flight-mode left card: live telemetry straight from core snapshots.
Item {
    id: root

    // ---------------- header
    Item {
        id: header
        anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
        height: 22
        Text {
            anchors.left: parent.left
            anchors.verticalCenter: parent.verticalCenter
            text: "飞行遥测"
            color: Theme.text
            font.family: Theme.fontFamily
            font.pixelSize: 14
            font.weight: Font.DemiBold
        }
        Rectangle {
            id: liveChip
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            width: liveRow.implicitWidth + 16
            height: 20
            radius: 10
            color: Theme.propSoft
            border.width: 1
            border.color: Qt.rgba(1, 0.6, 0.24, 0.36)
            Row {
                id: liveRow
                anchors.centerIn: parent
                spacing: 5
                Rectangle {
                    width: 6; height: 6; radius: 3
                    color: Theme.prop
                    anchors.verticalCenter: parent.verticalCenter
                }
                Text {
                    text: backend.engineOn ? "实时" : "快照"
                    color: Theme.propBright
                    font.family: Theme.fontFamily
                    font.pixelSize: 10
                    font.weight: Font.Medium
                }
            }
        }
    }

    // ---------------- hero 1: clearance / altitude
    Item {
        id: heroAlt
        anchors.left: parent.left; anchors.right: parent.right; anchors.top: header.bottom
        anchors.topMargin: 16
        height: 74
        Text {
            anchors.left: parent.left; anchors.top: parent.top
            text: "离地高度"
            color: Theme.textSecondary
            font.family: Theme.fontFamily
            font.pixelSize: 12
        }
        Text {
            anchors.right: parent.right; anchors.top: parent.top
            anchors.topMargin: 2
            text: backend.telemetry.altSourceNote
            color: Theme.textTertiary
            font.family: Theme.fontNumeric
            font.pixelSize: 10
        }
        Row {
            anchors.left: parent.left
            anchors.bottom: parent.bottom
            spacing: 7
            Text {
                id: altValue
                text: backend.telemetry.altValue
                color: Theme.text
                font.family: Theme.fontNumeric
                font.pixelSize: 40
                font.weight: Font.DemiBold
                anchors.bottom: parent.bottom
            }
            Text {
                text: "m"
                color: Theme.textTertiary
                font.family: Theme.fontNumeric
                font.pixelSize: 15
                font.weight: Font.Medium
                anchors.bottom: parent.bottom
                anchors.bottomMargin: 7
            }
        }
    }

    Rectangle { id: div1; anchors.left: parent.left; anchors.right: parent.right; anchors.top: heroAlt.bottom; anchors.topMargin: 10; height: 1; color: Theme.stroke }

    // ---------------- hero 2: vertical speed
    Item {
        id: heroVs
        anchors.left: parent.left; anchors.right: parent.right; anchors.top: div1.bottom
        anchors.topMargin: 12
        height: 62
        Text {
            anchors.left: parent.left; anchors.top: parent.top
            text: "垂直速度"
            color: Theme.textSecondary
            font.family: Theme.fontFamily
            font.pixelSize: 12
        }
        Row {
            anchors.left: parent.left
            anchors.bottom: parent.bottom
            spacing: 7
            Text {
                id: vsValue
                text: backend.telemetry.vsText
                color: backend.telemetry.vsPositive ? Theme.success : Theme.text
                font.family: Theme.fontNumeric
                font.pixelSize: 32
                font.weight: Font.DemiBold
                anchors.bottom: parent.bottom
            }
            Text {
                text: "m/s"
                color: Theme.textTertiary
                font.family: Theme.fontNumeric
                font.pixelSize: 13
                font.weight: Font.Medium
                anchors.bottom: parent.bottom
                anchors.bottomMargin: 5
            }
        }
        Rectangle {
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            anchors.bottomMargin: 6
            width: landRow.implicitWidth + 16
            height: 22
            radius: 11
            color: backend.telemetry.landed ? Theme.successSoft : Theme.glassSunken
            border.width: 1
            border.color: backend.telemetry.landed ? Qt.rgba(0.25, 0.82, 0.60, 0.45) : Theme.stroke
            Row {
                id: landRow
                anchors.centerIn: parent
                spacing: 5
                Icon { name: backend.telemetry.landed ? "check" : "orbit"; size: 12; color: backend.telemetry.landed ? Theme.success : Theme.textTertiary; anchors.verticalCenter: parent.verticalCenter }
                Text {
                    text: backend.telemetry.landedText
                    color: backend.telemetry.landed ? Theme.success : Theme.textSecondary
                    font.family: Theme.fontFamily
                    font.pixelSize: 11
                    font.weight: Font.Medium
                }
            }
        }
    }

    Rectangle { id: div2; anchors.left: parent.left; anchors.right: parent.right; anchors.top: heroVs.bottom; anchors.topMargin: 10; height: 1; color: Theme.stroke }

    // ---------------- secondary rows
    Column {
        id: stats
        anchors.left: parent.left; anchors.right: parent.right; anchors.top: div2.bottom
        anchors.topMargin: 10
        spacing: 2
        TelemetryStat { label: "总速度"; value: backend.telemetry.speedText; unit: "m/s"; icon: "speed" }
        TelemetryStat { label: "总质量"; value: backend.telemetry.massText; unit: "kg"; icon: "mass" }
        TelemetryStat {
            label: "推进剂余量"
            value: backend.telemetry.propText
            unit: backend.telemetry.propNote
            icon: "drop"
            bar: backend.telemetry.propFrac
            barColor: backend.telemetry.propFrac < 0.2 ? Theme.danger : (backend.telemetry.propFrac < 0.45 ? Theme.warning : Theme.accent)
        }
        TelemetryStat { label: "推力"; value: backend.telemetry.thrustText; icon: "bolt" }
        TelemetryStat { label: "推重比"; value: backend.telemetry.twrText; icon: "gauge" }
        TelemetryStat { label: "质量流率"; value: backend.telemetry.flowText; unit: "kg/s"; icon: "layers" }
    }

    // ---------------- engine state pill
    Rectangle {
        id: engPill
        anchors.left: parent.left; anchors.right: parent.right; anchors.top: stats.bottom
        anchors.topMargin: 12
        height: 40
        radius: 11
        color: backend.telemetry.engineStateKind === "on" ? Theme.propSoft : (backend.telemetry.engineStateKind === "empty" ? Theme.dangerSoft : Theme.glassSunken)
        border.width: 1
        border.color: backend.telemetry.engineStateKind === "on" ? Qt.rgba(1, 0.6, 0.24, 0.38) : (backend.telemetry.engineStateKind === "empty" ? Qt.rgba(1, 0.42, 0.37, 0.40) : Theme.stroke)
        Icon {
            id: engIcon
            name: "flame"
            size: 16
            color: backend.telemetry.engineStateKind === "on" ? Theme.prop : (backend.telemetry.engineStateKind === "empty" ? Theme.danger : Theme.textTertiary)
            anchors.left: parent.left
            anchors.leftMargin: 12
            anchors.verticalCenter: parent.verticalCenter
        }
        Text {
            anchors.left: engIcon.right
            anchors.leftMargin: 8
            anchors.verticalCenter: parent.verticalCenter
            text: "发动机状态"
            color: Theme.textSecondary
            font.family: Theme.fontFamily
            font.pixelSize: 12
        }
        Text {
            anchors.right: parent.right
            anchors.rightMargin: 12
            anchors.verticalCenter: parent.verticalCenter
            text: backend.telemetry.engineStateText
            color: backend.telemetry.engineStateKind === "on" ? Theme.propBright : (backend.telemetry.engineStateKind === "empty" ? Theme.danger : Theme.text)
            font.family: Theme.fontFamily
            font.pixelSize: 13
            font.weight: Font.DemiBold
        }
    }

    // ---------------- footer: source note
    Text {
        anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
        text: "数据来源：核心遥测快照 · 每帧更新"
        color: Theme.textTertiary
        font.family: Theme.fontFamily
        font.pixelSize: 10
    }
}