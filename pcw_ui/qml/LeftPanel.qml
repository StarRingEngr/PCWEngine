import QtQuick
import "."

// Left glass card: morphs between standby (VehiclePanel) and flight (TelemetryPanel).
GlassPanel {
    id: root
    padding: 16

    readonly property bool flying: backend.inFlight

    VehiclePanel {
        anchors.fill: parent
        visible: opacity > 0.01
        opacity: root.flying ? 0.0 : 1.0
        transform: Translate { y: root.flying ? -10 : 0; Behavior on y { NumberAnimation { duration: Theme.durBase; easing.type: Easing.OutCubic } } }
        Behavior on opacity { NumberAnimation { duration: Theme.durBase; easing.type: Easing.OutCubic } }
    }
    TelemetryPanel {
        anchors.fill: parent
        visible: opacity > 0.01
        opacity: root.flying ? 1.0 : 0.0
        transform: Translate { y: root.flying ? 0 : 12; Behavior on y { NumberAnimation { duration: Theme.durBase; easing.type: Easing.OutCubic } } }
        Behavior on opacity { NumberAnimation { duration: Theme.durBase; easing.type: Easing.OutCubic } }
    }
}