import QtQuick
import "."

// Compact segmented control (used for the time-multiplier selector).
Item {
    id: root
    property var options: [] // [{ label, value }]
    property var currentValue: undefined
    property int itemWidth: 38
    property int height_: 30
    signal selected(var value)

    implicitWidth: options.length * itemWidth + 4
    implicitHeight: height_
    property int currentIndex: {
        for (var i = 0; i < options.length; i++)
            if (options[i].value === currentValue) return i
        return 0
    }

    Rectangle {
        anchors.fill: parent
        radius: 10
        color: Theme.glassSunken
        border.width: 1
        border.color: Theme.stroke
    }
    Rectangle {
        id: indicator
        height: root.height_ - 6
        width: root.itemWidth - 2
        y: 3
        radius: 8
        color: Theme.accentSoft
        border.width: 1
        border.color: Qt.rgba(0.49, 0.75, 1, 0.42)
        x: 2 + root.currentIndex * root.itemWidth
        Behavior on x { NumberAnimation { duration: Theme.durBase; easing.type: Easing.OutCubic } }
    }
    Row {
        anchors.fill: parent
        anchors.leftMargin: 2
        anchors.rightMargin: 2
        Repeater {
            model: root.options
            delegate: Item {
                width: root.itemWidth
                height: root.height_
                readonly property bool isCurrent: index === root.currentIndex
                Rectangle {
                    anchors.fill: parent
                    anchors.topMargin: 3
                    anchors.bottomMargin: 3
                    radius: 8
                    color: itemMouse.containsMouse && !parent.isCurrent ? Theme.hoverFill : "transparent"
                }
                Text {
                    anchors.centerIn: parent
                    text: modelData.label
                    color: parent.isCurrent ? Theme.accentBright : (itemMouse.containsMouse ? Theme.text : Theme.textSecondary)
                    font.family: Theme.fontNumeric
                    font.pixelSize: 12
                    font.weight: parent.isCurrent ? Font.DemiBold : Font.Medium
                }
                MouseArea {
                    id: itemMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: root.selected(modelData.value)
                }
            }
        }
    }
}