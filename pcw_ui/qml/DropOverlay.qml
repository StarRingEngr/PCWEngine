import QtQuick
import "."

// Shown while a file is dragged over the window.
Item {
    id: root
    visible: opacity > 0.001
    opacity: backend.dragActive ? 1.0 : 0.0
    Behavior on opacity { NumberAnimation { duration: Theme.durFast } }

    Rectangle {
        anchors.fill: parent
        color: "#B8051020"
    }
    Rectangle {
        anchors.fill: parent
        anchors.margins: 22
        radius: 22
        color: Qt.rgba(0.30, 0.64, 1.0, 0.10)
        border.width: 2
        border.color: Qt.rgba(0.49, 0.75, 1.0, 0.75)

        Column {
            anchors.centerIn: parent
            spacing: 14
            Rectangle {
                anchors.horizontalCenter: parent.horizontalCenter
                width: 86; height: 86; radius: 43
                color: Theme.accentSoft
                border.width: 1
                border.color: Qt.rgba(0.49, 0.75, 1, 0.45)
                Icon { anchors.centerIn: parent; name: "import"; size: 40; color: Theme.accentBright }
            }
            Text {
                anchors.horizontalCenter: parent.horizontalCenter
                text: "松开以导入载具"
                color: Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: 26
                font.weight: Font.DemiBold
            }
            Text {
                anchors.horizontalCenter: parent.horizontalCenter
                text: "原生 .pcwcraft.json 可直接加载 · 外部 .xml 经 tools/pcwformats 临时只读桥接"
                color: Theme.textSecondary
                font.family: Theme.fontFamily
                font.pixelSize: 14
            }
        }
    }
}