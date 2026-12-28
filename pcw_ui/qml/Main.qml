import QtQuick
import QtQuick.Controls
import "."

// PCWEngine shell: 3D viewport (Scene3D) + glass HUD.  The HUD only reads render state
// from `bridge` and mission state / actions from `backend`, so the 3D layer stays replaceable.
Rectangle {
    id: root
    width: 1600
    height: 1000
    color: "#0B1420"

    // ---- introspection for --ui-smoke / tests (read via rootObject().property(...))
    readonly property int qmlPartNodeCount: scene3d.partNodeCount
    readonly property string qmlLoadError: scene3d.loadError
    readonly property bool qmlSceneReady: scene3d.ready

    // ============================================================ 3D scene
    Scene3D {
        id: scene3d
        anchors.fill: parent
        z: 0
    }

    // ============================================================ viewport mouse interaction
    MouseArea {
        id: canvasMouse
        anchors.fill: parent
        z: 1
        hoverEnabled: true
        acceptedButtons: Qt.LeftButton | Qt.RightButton | Qt.MiddleButton

        property bool dragging: false
        property int dragButton: Qt.NoButton
        property real lastX: 0
        property real lastY: 0
        property real pressX: 0
        property real pressY: 0
        property bool movedWhilePressed: false

        onPressed: (mouse) => {
            lastX = mouse.x; lastY = mouse.y
            pressX = mouse.x; pressY = mouse.y
            dragButton = mouse.button
            dragging = true
            movedWhilePressed = false
        }
        onPositionChanged: (mouse) => {
            if (dragging) {
                var dx = mouse.x - lastX
                var dy = mouse.y - lastY
                lastX = mouse.x; lastY = mouse.y
                if (Math.abs(mouse.x - pressX) + Math.abs(mouse.y - pressY) > 4)
                    movedWhilePressed = true
                if (dragButton === Qt.RightButton) {
                    backend.cameraOrbit(-dx * 0.28, dy * 0.24)
                } else if (dragButton === Qt.MiddleButton) {
                    backend.cameraPan(dx, dy)
                }
            } else {
                backend.hoverAt(mouse.x, mouse.y)
            }
        }
        onReleased: (mouse) => {
            if (dragging) {
                if (dragButton === Qt.LeftButton && !movedWhilePressed)
                    backend.clickAt(mouse.x, mouse.y)
                else if (dragButton === Qt.RightButton && !movedWhilePressed)
                    backend.clearSelection()
            }
            dragging = false
            dragButton = Qt.NoButton
        }
        onCanceled: { dragging = false; dragButton = Qt.NoButton }
        onExited: { backend.hoverAt(-1, -1); dragging = false }
        onDoubleClicked: (mouse) => { if (mouse.button === Qt.LeftButton) backend.resetView() }
        onWheel: (wheel) => backend.cameraZoom(wheel.angleDelta.y / 120.0, wheel.x, wheel.y)
    }

    // ============================================================ top / bottom legibility scrims
    Rectangle {
        anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
        height: 130
        z: 2
        gradient: Gradient {
            GradientStop { position: 0.0; color: "#5C081018" }
            GradientStop { position: 1.0; color: "transparent" }
        }
    }
    Rectangle {
        anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
        height: 170
        z: 2
        gradient: Gradient {
            GradientStop { position: 0.0; color: "transparent" }
            GradientStop { position: 1.0; color: "#73081018" }
        }
    }

    // ============================================================ HUD: top bar
    TopBar {
        id: topbar
        z: 10
        x: metrics.edge
        y: metrics.edge
        width: root.width - metrics.edge * 2
        height: metrics.topbarH
    }

    // ============================================================ HUD: left panel (vehicle / telemetry)
    LeftPanel {
        id: leftPanel
        z: 10
        x: metrics.edge
        y: metrics.panelY
        width: metrics.panelW
        height: root.height - metrics.panelY - (metrics.dockBottom + metrics.dockH + 10)
    }

    // ============================================================ HUD: right panel (inspector / events)
    InspectorPanel {
        id: rightPanel
        z: 10
        x: root.width - metrics.edge - metrics.panelW
        y: metrics.panelY
        width: metrics.panelW
        height: leftPanel.height
    }

    // ============================================================ HUD: flight dock
    FlightDock {
        id: dock
        z: 10
        x: (root.width - metrics.dockW) / 2
        y: root.height - metrics.dockBottom - metrics.dockH
        width: metrics.dockW
        height: metrics.dockH
    }

    // ============================================================ HUD: bottom-right status pill (FPS / renderer)
    GlassPanel {
        id: statusPill
        z: 9
        anchors.right: parent.right
        anchors.rightMargin: metrics.edge
        anchors.bottom: parent.bottom
        anchors.bottomMargin: metrics.dockBottom + 14
        height: 30
        width: statusRow.implicitWidth + 24
        radius: 15
        padding: 0
        shadowEnabled: false
        tint: Theme.glass

        Row {
            id: statusRow
            anchors.centerIn: parent
            spacing: 7
            Rectangle {
                width: 7; height: 7; radius: 3.5
                color: backend.fpsValue >= 50 ? Theme.success : (backend.fpsValue >= 30 ? Theme.warning : Theme.danger)
                anchors.verticalCenter: parent.verticalCenter
            }
            Text {
                text: backend.fpsText
                color: Theme.textSecondary
                font.family: Theme.fontNumeric
                font.pixelSize: 11
                font.weight: Font.Medium
                anchors.verticalCenter: parent.verticalCenter
            }
            Rectangle { width: 1; height: 12; color: Theme.stroke; anchors.verticalCenter: parent.verticalCenter }
            Text {
                text: "PCWEngine · HUD v1"
                color: Theme.textTertiary
                font.family: Theme.fontNumeric
                font.pixelSize: 10
                anchors.verticalCenter: parent.verticalCenter
            }
        }
    }

    // ============================================================ 3D callouts
    // hover chip (follows the cursor over a pickable part)
    Rectangle {
        id: hoverTip
        z: 20
        visible: bridge.hoverVisible && bridge.hoveredUid >= 0 && bridge.hoveredUid !== bridge.selectedUid && !canvasMouse.dragging
        width: hoverTipText.implicitWidth + 20
        height: 28
        radius: 9
        color: Theme.glassElevated
        border.width: 1
        border.color: Theme.strokeStrong
        x: Math.max(8, Math.min(root.width - width - 8, bridge.hoverX + 16))
        y: Math.max(8, bridge.hoverY - 36)
        Behavior on opacity { NumberAnimation { duration: Theme.durFast } }
        opacity: visible ? 1.0 : 0.0

        Text {
            id: hoverTipText
            anchors.centerIn: parent
            text: backend.hoverTitle
            color: Theme.text
            font.family: Theme.fontFamily
            font.pixelSize: 12
            font.weight: Font.Medium
        }
    }

    // selected part marker (leader + pill above the part's projected top)
    Item {
        id: callout
        z: 18
        visible: opacity > 0.01
        opacity: bridge.selVisible && bridge.selTitle !== "" ? 1.0 : 0.0
        Behavior on opacity { NumberAnimation { duration: Theme.durFast } }
        width: callRow.implicitWidth + 26
        height: 34
        x: Math.max(8, Math.min(root.width - width - 8, bridge.selX - width / 2))
        y: Math.max(70, bridge.selY - height - 18)

        Rectangle {
            anchors.fill: parent
            radius: 10
            color: Theme.glassElevated
            border.width: 1
            border.color: Theme.tint(Qt.color(bridge.selColor), 0.62)
        }
        // soft halo
        Rectangle {
            anchors.fill: parent
            anchors.margins: -5
            radius: 14
            color: Theme.tint(Qt.color(bridge.selColor), 0.14)
            z: -1
        }
        Row {
            id: callRow
            anchors.centerIn: parent
            spacing: 7
            Rectangle { width: 8; height: 8; radius: 4; color: bridge.selColor; anchors.verticalCenter: parent.verticalCenter }
            Text {
                text: bridge.selTitle
                color: Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: 12
                font.weight: Font.DemiBold
                anchors.verticalCenter: parent.verticalCenter
            }
            Text {
                visible: bridge.selSub !== ""
                text: bridge.selSub
                color: Theme.textSecondary
                font.family: Theme.fontNumeric
                font.pixelSize: 11
                anchors.verticalCenter: parent.verticalCenter
            }
        }
        // stem + anchor dot
        Rectangle {
            width: 1; height: 14
            color: Theme.tint(Qt.color(bridge.selColor), 0.75)
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.top: parent.bottom
        }
        Rectangle {
            width: 7; height: 7; radius: 3.5
            color: bridge.selColor
            border.width: 1
            border.color: "#E6FFFFFF"
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.top: parent.bottom
            anchors.topMargin: 11
        }
    }

    // ============================================================ overlays
    HelpPopover {
        anchors.fill: parent
        z: 90
    }

    ToastStack {
        anchors.horizontalCenter: parent.horizontalCenter
        y: metrics.edge + metrics.topbarH + 12
        z: 95
        topOffset: metrics.edge + metrics.topbarH + 12
    }

    LoadingVeil {
        anchors.fill: parent
        z: 100
    }

    DropOverlay {
        anchors.fill: parent
        z: 110
    }

    DropArea {
        anchors.fill: parent
        z: 5
        onEntered: (drag) => { if (drag.hasUrls) backend.setDragActive(true) }
        onExited: backend.setDragActive(false)
        onDropped: (drop) => {
            backend.setDragActive(false)
            if (drop.hasUrls && drop.urls.length > 0) {
                backend.dropUrls(drop.urls)
                drop.accept()
            }
        }
    }

    // ============================================================ keyboard shortcuts
    Shortcut { sequence: "Space"; onActivated: backend.triggerPrimaryAction() }
    Shortcut { sequence: "W"; onActivated: backend.nudgeThrottle(0.05) }
    Shortcut { sequence: "S"; onActivated: backend.nudgeThrottle(-0.05) }
    Shortcut { sequence: "P"; onActivated: backend.togglePause() }
    Shortcut { sequence: "1"; onActivated: backend.setTimeScale(0.5) }
    Shortcut { sequence: "2"; onActivated: backend.setTimeScale(1.0) }
    Shortcut { sequence: "3"; onActivated: backend.setTimeScale(2.0) }
    Shortcut { sequence: "0"; onActivated: backend.resetMission() }
    Shortcut { sequence: "F"; onActivated: backend.focusSelected() }
    Shortcut { sequence: "R"; onActivated: backend.resetView() }
    Shortcut { sequence: "H"; onActivated: backend.toggleHelp() }
    Shortcut { sequence: "?"; onActivated: backend.toggleHelp() }
    Shortcut { sequence: "Esc"; onActivated: backend.handleEscape() }
    Shortcut { sequence: "Ctrl+O"; onActivated: backend.openVehicleDialog() }
    Shortcut { sequence: "Ctrl+I"; onActivated: backend.importExternalDialog() }
    Shortcut { sequence: "Ctrl+R"; onActivated: backend.reloadCurrent() }
    Shortcut { sequence: "Home"; onActivated: backend.openDefault() }

    // ============================================================ startup pulse (scene fade-in)
    Rectangle {
        id: introVeil
        anchors.fill: parent
        z: 80
        color: "#0B1420"
        opacity: 0.0
        Component.onCompleted: { opacity = 0.9; introAnim.start() }
        SequentialAnimation {
            id: introAnim
            NumberAnimation { target: introVeil; property: "opacity"; from: 0.9; to: 0.0; duration: 520; easing.type: Easing.OutCubic }
        }
        visible: opacity > 0.001
        MouseArea { anchors.fill: parent; enabled: introVeil.opacity > 0.3; acceptedButtons: Qt.AllButtons }
    }
}