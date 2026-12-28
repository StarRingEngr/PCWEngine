import QtQuick
import "."

// Throttle slider: gradient fill, large draggable knob, preset ticks, mouse wheel & keys.
Item {
    id: root
    property real value: 0.0 // 0..1 (source of truth: backend.throttle)
    property bool interactive: true
    signal edited(real value)

    implicitHeight: 60
    implicitWidth: 300
    readonly property real trackX: 12
    readonly property real trackW: Math.max(40, width - 24)
    readonly property real frac: Theme.clamp01(value)
    readonly property bool hovered: area.containsMouse
    readonly property bool dragging: area.pressed

    // label row
    Item {
        id: header
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.leftMargin: 2
        anchors.rightMargin: 2
        height: 20
        Icon {
            id: headerIcon
            anchors.left: parent.left
            anchors.verticalCenter: parent.verticalCenter
            name: "gauge"
            size: 14
            color: Theme.textTertiary
        }
        Text {
            anchors.left: headerIcon.right
            anchors.leftMargin: 6
            anchors.verticalCenter: parent.verticalCenter
            text: "节流阀"
            color: Theme.textSecondary
            font.family: Theme.fontFamily
            font.pixelSize: 12
            font.weight: Font.Medium
        }
        Text {
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            text: Math.round(root.frac * 100) + "%"
            color: root.frac > 0.001 ? Theme.propBright : Theme.textSecondary
            font.family: Theme.fontNumeric
            font.pixelSize: 15
            font.weight: Font.DemiBold
        }
    }
    // scale ticks
    Item {
        id: ticks
        anchors.left: parent.left
        anchors.top: track.bottom
        anchors.topMargin: 3
        x: root.trackX
        width: root.trackW
        height: 14
        Repeater {
            model: [0, 25, 50, 75, 100]
            Text {
                width: 34
                horizontalAlignment: Text.AlignHCenter
                x: (ticks.width) * (modelData / 100) - width / 2
                text: modelData + "%"
                color: Theme.textTertiary
                font.family: Theme.fontNumeric
                font.pixelSize: 10
            }
        }
    }
    // track
    Rectangle {
        id: track
        x: root.trackX
        width: root.trackW
        height: 10
        y: 28
        radius: 5
        color: Theme.glassSunken
        border.width: 1
        border.color: Theme.stroke

        Rectangle {
            height: parent.height - 2
            y: 1
            x: 1
            radius: 4
            width: Math.max(0, (track.width - 2) * root.frac)
            visible: width > 0.5
            gradient: Gradient {
                orientation: Gradient.Horizontal
                GradientStop { position: 0.0; color: "#FFC06A" }
                GradientStop { position: 1.0; color: "#FF7A2F" }
            }
        }
        // subtle tick marks on the track
        Repeater {
            model: [0.25, 0.5, 0.75]
            Rectangle {
                x: track.width * modelData
                y: 2
                width: 1
                height: track.height - 4
                color: Qt.rgba(1, 1, 1, 0.16)
            }
        }
    }
    // knob
    Rectangle {
        id: knob
        width: root.dragging || root.hovered ? 24 : 20
        height: width
        radius: width / 2
        x: root.trackX + (track.width) * root.frac - width / 2
        y: track.y + track.height / 2 - height / 2
        color: "#FFFFFF"
        border.width: 2
        border.color: root.dragging ? Theme.prop : (root.hovered ? Theme.propBright : "#E8EEF6")
        Behavior on width { NumberAnimation { duration: Theme.durFast; easing.type: Easing.OutCubic } }
        Rectangle {
            anchors.centerIn: parent
            width: 7; height: 7; radius: 3.5
            color: Theme.propDeep
        }
        Rectangle {
            anchors.centerIn: parent
            anchors.margins: -7
            width: parent.width + 14; height: width; radius: width / 2
            color: Qt.rgba(1.0, 0.6, 0.24, 0.16)
            z: -1
            visible: root.dragging || root.hovered
        }
    }
    MouseArea {
        id: area
        anchors.fill: parent
        hoverEnabled: true
        enabled: root.enabled && root.interactive
        cursorShape: Qt.PointingHandCursor
        preventStealing: true
        function apply(x) {
            var v = Theme.clamp01((x - root.trackX) / Math.max(1, root.trackW))
            root.edited(v)
        }
        onPressed: (mouse) => apply(mouse.x)
        onPositionChanged: (mouse) => { if (area.pressed) apply(mouse.x) }
        onWheel: (wheel) => {
            var delta = wheel.angleDelta.y > 0 ? 0.05 : -0.05
            root.edited(Theme.clamp01(root.value + delta))
        }
    }
}