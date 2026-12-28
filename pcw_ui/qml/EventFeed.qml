import QtQuick
import "."

// Event timeline (newest at the bottom, auto-scrolls on new events).
Item {
    id: root

    ListView {
        id: list
        anchors.fill: parent
        clip: true
        spacing: 0
        boundsBehavior: Flickable.StopAtBounds
        model: backend.eventsList
        onCountChanged: Qt.callLater(function() { list.positionViewAtEnd() })
        delegate: EventRow {
            width: list.width
            timeText: modelData.timeText
            message: modelData.message
            color: modelData.color
            icon: modelData.icon
            first: index === 0
            last: index === list.count - 1
        }
    }

    // empty state
    Column {
        anchors.centerIn: parent
        width: parent.width - 20
        spacing: 10
        visible: backend.eventsList.length === 0
        Rectangle {
            anchors.horizontalCenter: parent.horizontalCenter
            width: 54; height: 54; radius: 27
            color: Theme.glassSunken
            border.width: 1
            border.color: Theme.stroke
            Icon { anchors.centerIn: parent; name: "clock"; size: 24; color: Theme.textTertiary }
        }
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: "暂无事件"
            color: Theme.textSecondary
            font.family: Theme.fontFamily
            font.pixelSize: 14
            font.weight: Font.Medium
        }
        Text {
            width: parent.width
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.Wrap
            text: "点火之后，发动机工作、离台、关机与着陆等事件会按时间顺序显示在这里。"
            color: Theme.textTertiary
            font.family: Theme.fontFamily
            font.pixelSize: 12
            lineHeight: 1.25
        }
    }
}