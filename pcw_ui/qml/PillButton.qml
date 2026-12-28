import QtQuick
import "."

// Text + optional icon button with hover / pressed / focus / disabled states.
Item {
    id: root
    property string text: ""
    property string icon: ""
    property string variant: "secondary" // primary | secondary | ghost | danger | subtle
    property int fontSize: Theme.fsLabel
    property int fontWeight: Font.Medium
    property int iconSize: 16
    property real hPadding: 12
    property real radius: Theme.rMd
    property int spacing: 6
    property string tip: ""
    signal clicked()

    implicitWidth: row.implicitWidth + hPadding * 2
    implicitHeight: 36
    opacity: enabled ? 1.0 : 0.42
    focus: false
    activeFocusOnTab: enabled

    readonly property bool hovered: mouse.containsMouse && enabled
    readonly property bool pressed: mouse.pressed && enabled

    transform: Scale {
        origin.x: root.width / 2
        origin.y: root.height / 2
        xScale: root.pressed ? 0.97 : 1.0
        yScale: root.pressed ? 0.97 : 1.0
        Behavior on xScale { NumberAnimation { duration: Theme.durFast; easing.type: Easing.OutCubic } }
        Behavior on yScale { NumberAnimation { duration: Theme.durFast; easing.type: Easing.OutCubic } }
    }

    function bgColor() {
        if (variant === "primary" || variant === "prop")
            return pressed ? "#F06E24" : (hovered ? Theme.propBright : Theme.prop)
        if (variant === "danger")
            return pressed ? Qt.rgba(1, 0.42, 0.37, 0.30) : (hovered ? Qt.rgba(1, 0.42, 0.37, 0.22) : Theme.dangerSoft)
        if (variant === "subtle")
            return pressed ? Qt.rgba(0.30, 0.64, 1, 0.26) : (hovered ? Qt.rgba(0.30, 0.64, 1, 0.22) : Theme.accentSoft)
        if (variant === "ghost")
            return pressed ? Theme.pressedFill : (hovered ? Theme.hoverFill : "transparent")
        return pressed ? Theme.pressedFill : (hovered ? Qt.rgba(1, 1, 1, 0.11) : Qt.rgba(1, 1, 1, 0.06))
    }
    function fgColor() {
        if (variant === "primary" || variant === "prop") return Theme.textOnAccent
        if (variant === "danger") return "#FFD9D4"
        if (variant === "subtle") return Theme.accentBright
        if (variant === "ghost") return hovered ? Theme.text : Theme.textSecondary
        return Theme.text
    }
    function borderColor() {
        if (variant === "primary" || variant === "prop") return Qt.rgba(1, 1, 1, 0.20)
        if (variant === "danger") return Qt.rgba(1, 0.42, 0.37, 0.42)
        if (variant === "subtle") return Qt.rgba(0.49, 0.75, 1, 0.45)
        if (root.activeFocus) return Qt.rgba(0.49, 0.75, 1, 0.85)
        return root.hovered ? Theme.strokeStrong : Theme.stroke
    }

    Rectangle {
        anchors.fill: parent
        radius: root.radius
        color: root.bgColor()
        border.width: 1
        border.color: root.borderColor()
        Behavior on color { ColorAnimation { duration: Theme.durFast } }
        // top highlight on filled buttons
        Rectangle {
            visible: root.variant === "primary" || root.variant === "prop" || root.variant === "secondary"
            anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
            anchors.margins: 1
            height: parent.height * 0.48
            radius: Math.max(0, root.radius - 1)
            gradient: Gradient {
                GradientStop { position: 0.0; color: root.variant === "primary" || root.variant === "prop" ? "#38FFFFFF" : "#14FFFFFF" }
                GradientStop { position: 1.0; color: "transparent" }
            }
        }
    }
    Row {
        id: row
        anchors.centerIn: parent
        spacing: root.text !== "" && root.icon !== "" ? root.spacing : 0
        Icon {
            visible: root.icon !== ""
            name: root.icon
            size: root.iconSize
            color: root.fgColor()
            anchors.verticalCenter: parent.verticalCenter
        }
        Text {
            visible: root.text !== ""
            text: root.text
            color: root.fgColor()
            font.family: Theme.fontFamily
            font.pixelSize: root.fontSize
            font.weight: root.fontWeight
            anchors.verticalCenter: parent.verticalCenter
        }
    }
    MouseArea {
        id: mouse
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: root.enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
        onClicked: if (root.enabled) root.clicked()
    }
    Keys.onReturnPressed: if (root.enabled) root.clicked()
    Keys.onSpacePressed: if (root.enabled) root.clicked()
}