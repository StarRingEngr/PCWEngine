import QtQuick
import "."

// Underline tab bar with animated indicator.
Item {
    id: root
    property var tabs: [] // [{ label, count }]
    property int currentIndex: 0
    signal tabSelected(int index)

    implicitHeight: 40
    width: parent ? parent.width : 240

    // baseline
    Rectangle {
        anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
        height: 1
        color: Theme.stroke
    }
    Row {
        id: row
        anchors.fill: parent
        Repeater {
            model: root.tabs
            delegate: Item {
                width: root.width / Math.max(1, root.tabs.length)
                height: root.height
                readonly property bool isCurrent: index === root.currentIndex
                Rectangle {
                    anchors.fill: parent
                    color: tabMouse.containsMouse && !parent.isCurrent ? Qt.rgba(1, 1, 1, 0.035) : "transparent"
                }
                Row {
                    anchors.centerIn: parent
                    spacing: 6
                    Text {
                        text: modelData.label
                        color: parent.parent.isCurrent ? Theme.text : (tabMouse.containsMouse ? Theme.text : Theme.textSecondary)
                        font.family: Theme.fontFamily
                        font.pixelSize: 14
                        font.weight: parent.parent.isCurrent ? Font.DemiBold : Font.Medium
                        anchors.verticalCenter: parent.verticalCenter
                    }
                    Rectangle {
                        visible: modelData.count !== undefined
                        width: Math.max(20, countText.implicitWidth + 12)
                        height: 18
                        radius: 9
                        color: parent.parent.isCurrent ? Theme.accentSoft : Theme.glassSunken
                        anchors.verticalCenter: parent.verticalCenter
                        Text {
                            id: countText
                            anchors.centerIn: parent
                            text: modelData.count !== undefined ? modelData.count : ""
                            color: parent.parent.parent.isCurrent ? Theme.accentBright : Theme.textTertiary
                            font.family: Theme.fontNumeric
                            font.pixelSize: 11
                            font.weight: Font.DemiBold
                        }
                    }
                }
                Rectangle {
                    visible: parent.isCurrent
                    anchors.bottom: parent.bottom
                    height: 2
                    radius: 1
                    width: parent.width * 0.46
                    x: parent.width * 0.27
                    color: Theme.accent
                }
                MouseArea {
                    id: tabMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: root.tabSelected(index)
                }
            }
        }
    }
}