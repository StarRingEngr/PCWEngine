import QtQuick
import "."

// Bottom-center flight dock: hero action button (ignite / cutoff / relight) + throttle slider.
Item {
    id: root

    // ---------------- dock card
    GlassPanel {
        anchors.fill: parent
        padding: 12
        radius: Theme.rXl
        tint: Theme.glassElevated

        Item {
            id: inner
            anchors.fill: parent

            PrimaryButton {
                id: action
                anchors.left: parent.left
                anchors.verticalCenter: parent.verticalCenter
                width: 196
                height: inner.height
                text: backend.primaryAction.text
                icon: backend.primaryAction.icon
                kind: backend.primaryAction.kind
                keyHint: backend.primaryAction.keyHint
                enabled: backend.primaryAction.enabled
                onClicked: backend.triggerPrimaryAction()
            }

            Rectangle {
                id: sep
                anchors.left: action.right
                anchors.leftMargin: 14
                anchors.top: parent.top
                anchors.bottom: parent.bottom
                anchors.topMargin: 4
                anchors.bottomMargin: 4
                width: 1
                color: Theme.stroke
            }

            ThrottleSlider {
                id: slider
                anchors.left: sep.right
                anchors.leftMargin: 16
                anchors.right: parent.right
                anchors.rightMargin: 4
                anchors.verticalCenter: parent.verticalCenter
                height: 60
                value: backend.throttle
                enabled: backend.throttleEnabled
                opacity: backend.throttleEnabled ? 1.0 : 0.55
                onEdited: (v) => backend.setThrottle(v)
            }
        }
    }
}