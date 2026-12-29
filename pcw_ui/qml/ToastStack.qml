import QtQuick
import "."

// Stack of transient notifications (bottom-right, above everything, square cards).
// Never steals focus; each card has its own expiry timer.
Item {
    id: root
    anchors.fill: parent
    z: 900
    property int maxToasts: 4

    ListModel { id: model }

    function push(tone, text) {
        if (model.count >= root.maxToasts)
            model.remove(0)
        model.append({ "tone": String(tone || "info"), "text": String(text || "") })
    }

    Connections {
        target: typeof backend !== "undefined" ? backend : null
        function onToastPosted(tone, text) { root.push(tone, text) }
    }

    Column {
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.rightMargin: 16
        anchors.bottomMargin: 16
        spacing: 6
        Repeater {
            model: model
            delegate: Rectangle {
                id: card
                required property int index
                required property string tone
                required property string text
                width: Math.min(420, Math.max(180, t.implicitWidth + 34))
                height: 30
                radius: 0
                color: Theme.inkElevated
                border.width: 1
                border.color: tone === "error" ? Theme.danger : (tone === "warning" ? Theme.warning : (tone === "success" ? Theme.success : Theme.lineStrong))
                Rectangle {
                    x: 0; y: 0; width: 3; height: parent.height
                    color: card.tone === "error" ? Theme.danger : (card.tone === "warning" ? Theme.warning : (card.tone === "success" ? Theme.success : Theme.accent))
                }
                Text {
                    id: t
                    x: 12
                    anchors.verticalCenter: parent.verticalCenter
                    text: card.text
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fsLabel
                    elide: Text.ElideRight
                    width: Math.min(implicitWidth, 380)
                }
                Timer {
                    interval: 4200
                    running: true
                    onTriggered: {
                        if (card.index >= 0 && card.index < model.count)
                            model.remove(card.index)
                    }
                }
            }
        }
    }
}