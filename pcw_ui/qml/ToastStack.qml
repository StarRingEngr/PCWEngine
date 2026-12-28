import QtQuick
import "."

// Top-center toast stack fed by backend.toastPosted(kind, text).
Item {
    id: root
    property real topOffset: 84
    anchors.horizontalCenter: parent ? parent.horizontalCenter : undefined
    y: topOffset
    width: 520
    height: column.height
    z: 60

    ListModel { id: toasts }
    Column {
        id: column
        width: parent.width
        spacing: 8
        Repeater {
            model: toasts
            delegate: Item {
                width: column.width
                height: 44
                opacity: 0
                Rectangle {
                    anchors.horizontalCenter: parent.horizontalCenter
                    width: Math.min(column.width, toastRow.implicitWidth + 36)
                    height: 42
                    radius: 12
                    color: Theme.glassElevated
                    border.width: 1
                    border.color: Qt.rgba(Qt.color(model.color).r, Qt.color(model.color).g, Qt.color(model.color).b, 0.45)
                    Row {
                        id: toastRow
                        anchors.centerIn: parent
                        spacing: 9
                        Icon {
                            name: model.icon
                            size: 17
                            color: model.color
                            anchors.verticalCenter: parent.verticalCenter
                        }
                        Text {
                            text: model.text
                            color: Theme.text
                            font.family: Theme.fontFamily
                            font.pixelSize: 13
                            font.weight: Font.Medium
                            anchors.verticalCenter: parent.verticalCenter
                        }
                    }
                }
                SequentialAnimation on opacity {
                    running: true
                    NumberAnimation { to: 1.0; duration: Theme.durBase; easing.type: Easing.OutCubic }
                    PauseAnimation { duration: 3200 + model.long * 1500 }
                    NumberAnimation { to: 0.0; duration: Theme.durSlow }
                    ScriptAction { script: toasts.remove(index) }
                }
            }
        }
    }
    Connections {
        target: typeof backend !== "undefined" ? backend : null
        function onToastPosted(kind, text) {
            if (toasts.count >= 4)
                toasts.remove(0)
            var color = Theme.accent
            var icon = "info"
            if (kind === "success") { color = Theme.success; icon = "check" }
            else if (kind === "warning") { color = Theme.warning; icon = "warning" }
            else if (kind === "error") { color = Theme.danger; icon = "warning" }
            else if (kind === "prop") { color = Theme.prop; icon = "flame" }
            toasts.append({ "text": text, "color": color.toString(), "icon": icon, "long": kind === "error" ? 1 : 0 })
        }
    }
}