import QtQuick
import "."

// Blocking veil for loading / errors; never blocks the normal flight view.
Item {
    id: root
    visible: opacity > 0.001
    opacity: (backend.busy || backend.loadError !== "") ? 1.0 : 0.0
    Behavior on opacity { NumberAnimation { duration: Theme.durBase; easing.type: Easing.OutCubic } }

    Rectangle {
        anchors.fill: parent
        color: "#99040910"
    }

    // ---------------- busy card
    GlassPanel {
        id: busyCard
        visible: backend.busy && backend.loadError === ""
        anchors.centerIn: parent
        width: 340
        height: 156
        padding: 20
        radius: 20
        tint: Theme.glassElevated

        Column {
            anchors.fill: parent
            spacing: 12
            Row {
                anchors.horizontalCenter: parent.horizontalCenter
                spacing: 12
                Item {
                    width: 26; height: 26
                    anchors.verticalCenter: parent.verticalCenter
                    Icon { anchors.centerIn: parent; name: "orbit"; size: 26; color: Theme.accentBright }
                    RotationAnimator on rotation {
                        from: 0; to: 360; duration: 1100
                        loops: Animation.Infinite
                        running: visible
                    }
                }
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: "正在加载载具…"
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: 16
                    font.weight: Font.DemiBold
                }
            }
            Text {
                anchors.horizontalCenter: parent.horizontalCenter
                width: parent.width
                horizontalAlignment: Text.AlignHCenter
                elide: Text.ElideMiddle
                text: backend.busyText
                color: Theme.textSecondary
                font.family: Theme.fontNumeric
                font.pixelSize: 12
            }
            Rectangle {
                anchors.horizontalCenter: parent.horizontalCenter
                width: 200; height: 4; radius: 2
                color: Theme.glassSunken
                Rectangle {
                    id: bar
                    height: parent.height; radius: 2
                    width: 60
                    color: Theme.accent
                    SequentialAnimation on x {
                        loops: Animation.Infinite
                        running: busyCard.visible
                        NumberAnimation { from: 0; to: 140; duration: 850; easing.type: Easing.InOutCubic }
                        NumberAnimation { from: 140; to: 0; duration: 850; easing.type: Easing.InOutCubic }
                    }
                }
            }
        }
    }

    // ---------------- error card
    GlassPanel {
        visible: backend.loadError !== ""
        anchors.centerIn: parent
        width: 440
        height: 228
        padding: 22
        radius: 20
        tint: Theme.glassElevated

        Column {
            anchors.fill: parent
            spacing: 10
            Row {
                spacing: 10
                Rectangle {
                    width: 34; height: 34; radius: 11
                    color: Theme.dangerSoft
                    border.width: 1; border.color: Qt.rgba(1, 0.42, 0.37, 0.4)
                    anchors.verticalCenter: parent.verticalCenter
                    Icon { anchors.centerIn: parent; name: "warning"; size: 18; color: Theme.danger }
                }
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: "无法加载载具"
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: 17
                    font.weight: Font.DemiBold
                }
            }
            Text {
                width: parent.width
                wrapMode: Text.Wrap
                text: backend.loadError
                color: "#FFD0CA"
                font.family: Theme.fontFamily
                font.pixelSize: 12
                lineHeight: 1.3
            }
            Item { width: 1; height: 2 }
            Row {
                spacing: 10
                PillButton { text: "重试"; icon: "reset"; variant: "primary"; onClicked: backend.retryLoad() }
                PillButton { text: "恢复默认载具"; icon: "folder"; variant: "secondary"; onClicked: backend.openDefault() }
            }
        }
    }
}