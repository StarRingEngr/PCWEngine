import QtQuick
import "."

// Frosted-glass panel surface: soft layered shadow, 1px stroke, top inner highlight.
Item {
    id: root
    default property alias content: inner.data
    property real radius: Theme.rLg
    property real padding: Theme.sp4
    property color tint: Theme.glass
    property color borderColor: Theme.stroke
    property bool shadowEnabled: true
    property bool highlightEnabled: true

    // layered soft shadow (kept subtle; cheap substitute for a blur pass)
    Rectangle {
        visible: root.shadowEnabled
        anchors.fill: parent
        anchors.leftMargin: -3; anchors.rightMargin: -3
        anchors.topMargin: 5; anchors.bottomMargin: -11
        radius: root.radius + 6
        color: Theme.shadow
        opacity: 0.55
    }
    Rectangle {
        visible: root.shadowEnabled
        anchors.fill: parent
        anchors.leftMargin: -1; anchors.rightMargin: -1
        anchors.topMargin: 3; anchors.bottomMargin: -6
        radius: root.radius + 2
        color: Theme.shadow
        opacity: 0.75
    }
    Rectangle {
        id: bg
        anchors.fill: parent
        radius: root.radius
        color: root.tint
        border.width: 1
        border.color: root.borderColor
    }
    Rectangle {
        visible: root.highlightEnabled
        anchors.fill: parent
        anchors.margins: 1
        radius: Math.max(0, root.radius - 1)
        gradient: Gradient {
            GradientStop { position: 0.0; color: Theme.highlight }
            GradientStop { position: 0.10; color: "transparent" }
            GradientStop { position: 0.92; color: "transparent" }
            GradientStop { position: 1.0; color: "#0AFFFFFF" }
        }
    }
    Item {
        id: inner
        anchors.fill: parent
        anchors.margins: root.padding
    }
}