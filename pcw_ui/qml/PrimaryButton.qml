import QtQuick
import "."

// Hero action button of the flight dock: amber gradient (ignite), danger-neutral (cutoff),
// outline (relight) and disabled (propellant exhausted).
Item {
    id: root
    property string text: "点火发射"
    property string icon: "flame"
    property string kind: "prop" // prop | cutoff | relight | disabled
    property string keyHint: "Space"
    signal clicked()

    readonly property bool hovered: mouse.containsMouse && enabled
    readonly property bool pressed: mouse.pressed && enabled
    readonly property bool isProp: kind === "prop"
    readonly property bool isCutoff: kind === "cutoff"
    readonly property bool isRelight: kind === "relight"

    implicitWidth: 196
    implicitHeight: 56
    opacity: enabled ? 1.0 : 0.45

    function fillA() {
        if (isProp) return pressed ? "#F16F26" : (hovered ? "#FFB35F" : "#FF9A3D")
        if (isCutoff) return pressed ? "#3A2024" : (hovered ? "#3B2529" : "#2A1D22")
        if (isRelight) return pressed ? Qt.rgba(1, 0.6, 0.24, 0.20) : (hovered ? Qt.rgba(1, 0.6, 0.24, 0.16) : Qt.rgba(1, 0.6, 0.24, 0.09))
        return Qt.rgba(1, 1, 1, 0.05)
    }
    function fgColor() {
        if (isProp) return Theme.textOnAccent
        if (isCutoff) return "#FFC9C2"
        if (isRelight) return "#FFD2A0"
        return Theme.textDisabled
    }
    function borderCol() {
        if (isProp) return Qt.rgba(1, 1, 1, 0.28)
        if (isCutoff) return Qt.rgba(1, 0.42, 0.37, 0.55)
        if (isRelight) return Qt.rgba(1, 0.6, 0.24, 0.50)
        return Theme.stroke
    }

    transform: Scale {
        origin.x: root.width / 2
        origin.y: root.height / 2
        xScale: root.pressed ? 0.965 : 1.0
        yScale: root.pressed ? 0.965 : 1.0
        Behavior on xScale { NumberAnimation { duration: Theme.durFast; easing.type: Easing.OutCubic } }
        Behavior on yScale { NumberAnimation { duration: Theme.durFast; easing.type: Easing.OutCubic } }
    }

    // main plate
    Rectangle {
        anchors.fill: parent
        radius: Theme.rLg
        gradient: Gradient {
            GradientStop { position: 0.0; color: root.isProp ? (root.pressed ? "#F16F26" : (root.hovered ? "#FFB35F" : "#FFA549")) : root.fillA() }
            GradientStop { position: 1.0; color: root.isProp ? (root.pressed ? "#D95C1A" : (root.hovered ? "#FF9A3D" : "#FF7A2F")) : root.fillA() }
        }
        border.width: 1
        border.color: root.borderCol()
    }
    // top glass highlight
    Rectangle {
        visible: root.isProp
        anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
        anchors.margins: 1
        height: parent.height * 0.46
        radius: Theme.rLg - 1
        gradient: Gradient {
            GradientStop { position: 0.0; color: "#4DFFFFFF" }
            GradientStop { position: 1.0; color: "transparent" }
        }
    }
    // soft glow under prop button
    Rectangle {
        visible: root.isProp && root.enabled
        anchors.fill: parent
        anchors.margins: -4
        z: -1
        radius: Theme.rLg + 4
        color: Qt.rgba(1.0, 0.55, 0.20, root.hovered ? 0.30 : 0.20)
    }
    Row {
        anchors.centerIn: parent
        spacing: 10
        Icon {
            name: root.icon
            size: 22
            color: root.fgColor()
            anchors.verticalCenter: parent.verticalCenter
        }
        Text {
            text: root.text
            color: root.fgColor()
            font.family: Theme.fontFamily
            font.pixelSize: 17
            font.weight: Font.Bold
            anchors.verticalCenter: parent.verticalCenter
        }
    }
    // key hint chip
    Rectangle {
        visible: root.keyHint !== ""
        anchors.right: parent.right
        anchors.rightMargin: 12
        anchors.verticalCenter: parent.verticalCenter
        width: keyText.implicitWidth + 12
        height: 20
        radius: 6
        color: root.isProp ? "#26000000" : Qt.rgba(1, 1, 1, 0.07)
        border.width: 1
        border.color: root.isProp ? "#22FFFFFF" : Theme.stroke
        Text {
            id: keyText
            anchors.centerIn: parent
            text: root.keyHint
            color: root.isProp ? "#FFF1E3" : Theme.textSecondary
            font.family: Theme.fontNumeric
            font.pixelSize: 10
            font.weight: Font.DemiBold
        }
    }
    MouseArea {
        id: mouse
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: root.enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
        onClicked: if (root.enabled) root.clicked()
    }
}