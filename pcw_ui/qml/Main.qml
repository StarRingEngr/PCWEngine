import QtQuick
import QtQuick3D

Rectangle {
    id: root
    width: 1440
    height: 900
    color: "#07111f"
    focus: true

    readonly property string uiFont: "Microsoft YaHei UI"
    readonly property string monoFont: "Consolas"

    // ------------------------------------------------------------------ sky background
    Rectangle {
        anchors.fill: parent
        z: 0
        gradient: Gradient {
            GradientStop { position: 0.0; color: "#06101d" }
            GradientStop { position: 0.50; color: "#10283f" }
            GradientStop { position: 1.0; color: "#37546b" }
        }
    }

    // ------------------------------------------------------------------ 3D scene
    View3D {
        id: view3d
        anchors.fill: parent
        z: 1
        camera: cam
        environment: SceneEnvironment {
            backgroundMode: SceneEnvironment.Transparent
            antialiasingMode: SceneEnvironment.MSAA
            probeExposure: 1.0
            tonemapMode: SceneEnvironment.TonemapModeNone
        }

        PerspectiveCamera {
            id: cam
            position: Qt.vector3d(bridge.cameraX, bridge.cameraY, bridge.cameraZ)
            rotation: Qt.quaternion(bridge.cameraQW, bridge.cameraQX, bridge.cameraQY, bridge.cameraQZ)
            fieldOfView: bridge.cameraFov
            clipNear: 0.05
            clipFar: 250000.0
        }

        DirectionalLight {
            eulerRotation: Qt.vector3d(-40, -32, 0)
            brightness: 1.75
            castsShadow: true
            shadowFactor: 0.55
        }
        DirectionalLight {
            eulerRotation: Qt.vector3d(-18, 145, 0)
            brightness: 0.55
            castsShadow: false
        }

        // Slow launch-mount elevation: the physical entity datum sits 2 m above the
        // reference sphere, so the engine bell (3.26 m below the assembly COM) comes to
        // rest at y = -1.27 m in this local frame.  The raised launch mount deck is put
        // there so the engine bell is visibly clear above the pad, while the terrain
        // slab top is 1.5 m lower (y = -2.77 m).  The coordinate origin is unchanged.
        Model {
            source: "#Cube"
            position: Qt.vector3d(0, -3.52, 0)
            scale: Qt.vector3d(320, 0.015, 320)
            materials: PrincipledMaterial {
                baseColor: "#223c44"
                metalness: 0.0
                roughness: 0.95
            }
        }

        Node { id: staticRoot }

        // Rocket root: data-driven children rebuilt from bridge.partsJson
        Node {
            id: rocketRoot
            position: Qt.vector3d(bridge.rocketX, bridge.rocketY, bridge.rocketZ)
            rotation: Qt.quaternion(bridge.rocketQW, bridge.rocketQX, bridge.rocketQY, bridge.rocketQZ)

            // Exhaust plume: strictly hidden when core reports zero thrust / engine off.
            Node {
                id: flameRoot
                objectName: "flameRoot"
                y: bridge.nozzleY
                visible: bridge.engineOn && bridge.flameLevel > 0.001

                // Outer orange plume (QtQuick3D #Cone pivot is its base and extends +Y, so
                // placing the base at -L gives a cone widening downward from the nozzle.)
                Model {
                    source: "#Cone"
                    position: Qt.vector3d(0, -(2.8 * bridge.flameLevel), 0)
                    scale: Qt.vector3d((1.25 * bridge.flameLevel) / 100.0, (2.8 * bridge.flameLevel) / 100.0, (1.25 * bridge.flameLevel) / 100.0)
                    materials: DefaultMaterial {
                        lighting: DefaultMaterial.NoLighting
                        diffuseColor: "#ff7a1c"
                        opacity: 0.50
                        cullMode: Material.NoCulling
                    }
                }
                // Mid plume
                Model {
                    source: "#Cone"
                    position: Qt.vector3d(0, -(2.1 * bridge.flameLevel), 0)
                    scale: Qt.vector3d((0.80 * bridge.flameLevel) / 100.0, (2.1 * bridge.flameLevel) / 100.0, (0.80 * bridge.flameLevel) / 100.0)
                    materials: DefaultMaterial {
                        lighting: DefaultMaterial.NoLighting
                        diffuseColor: "#ffc247"
                        opacity: 0.82
                        cullMode: Material.NoCulling
                    }
                }
                // Hot core
                Model {
                    source: "#Cone"
                    position: Qt.vector3d(0, -(1.35 * bridge.flameLevel), 0)
                    scale: Qt.vector3d((0.42 * bridge.flameLevel) / 100.0, (1.35 * bridge.flameLevel) / 100.0, (0.42 * bridge.flameLevel) / 100.0)
                    materials: DefaultMaterial {
                        lighting: DefaultMaterial.NoLighting
                        diffuseColor: "#fff4cc"
                        opacity: 1.0
                    }
                }
                // Nozzle glow
                Model {
                    source: "#Sphere"
                    scale: Qt.vector3d((0.55 * bridge.flameLevel) / 100.0, (0.55 * bridge.flameLevel) / 100.0, (0.55 * bridge.flameLevel) / 100.0)
                    materials: DefaultMaterial {
                        lighting: DefaultMaterial.NoLighting
                        diffuseColor: "#ffdd88"
                        opacity: 0.85
                    }
                }
            }
        }

        // Ground smoke puffs near the pad during ignition (optional presentational effect).
        Node {
            id: smokeRoot
            visible: bridge.engineOn && bridge.flameLevel > 0.01 && rocketRoot.position.y < 45
            opacity: 0.30 * bridge.flameLevel
            Model { source: "#Sphere"; position: Qt.vector3d(-1.6, -1.05, 0.8); scale: Qt.vector3d(0.035, 0.03, 0.035); materials: DefaultMaterial { lighting: DefaultMaterial.NoLighting; diffuseColor: "#d5dde5" } }
            Model { source: "#Sphere"; position: Qt.vector3d(1.7, -0.95, -0.7); scale: Qt.vector3d(0.045, 0.032, 0.045); materials: DefaultMaterial { lighting: DefaultMaterial.NoLighting; diffuseColor: "#c5cfd9" } }
            Model { source: "#Sphere"; position: Qt.vector3d(0.6, -0.80, 1.7); scale: Qt.vector3d(0.040, 0.036, 0.040); materials: DefaultMaterial { lighting: DefaultMaterial.NoLighting; diffuseColor: "#bcc7d2" } }
            Model { source: "#Sphere"; position: Qt.vector3d(-0.8, -0.60, -1.8); scale: Qt.vector3d(0.050, 0.042, 0.050); materials: DefaultMaterial { lighting: DefaultMaterial.NoLighting; diffuseColor: "#cbd4dd" } }
        }
    }

    // ------------------------------------------------------------------ QML components used by JS builders
    Component { id: nodeComponent; Node {} }
    Component { id: modelComponent; Model {} }
    Component { id: materialComponent; PrincipledMaterial {} }

    function makeMaterial(parent, color, metallic, roughness) {
        var mat = materialComponent.createObject(parent);
        mat.baseColor = color;
        mat.metalness = metallic;
        mat.roughness = roughness;
        return mat;
    }

    // All dimensions are in metres; built-in QtQuick3D primitives are 100 units -> scale / 100.
    function addModel(parent, source, sx, sy, sz, px, py, pz, color, metallic, roughness) {
        var m = modelComponent.createObject(parent);
        if (!m) return null;
        m.source = source;
        m.scale = Qt.vector3d(sx / 100.0, sy / 100.0, sz / 100.0);
        m.position = Qt.vector3d(px, py, pz);
        var mat = makeMaterial(m, color, metallic, roughness);
        m.materials = [mat];
        return m;
    }

    // ------------------------------------------------------------------ static pad + grid
    // Launch mount deck top; see terrain comment above.
    readonly property real padTopY: -1.27

    function buildPad() {
        var T = padTopY;
        // Concrete launch mount 14 x 14 m, deck top at y = T, hard against terrain top at T - 1.5.
        var bodyH = 1.5;
        var mid = T - bodyH / 2.0;
        var concrete = "#5c6772";
        addModel(staticRoot, "#Cube", 14.0, bodyH, 5.9, 0, mid, -4.05, concrete, 0.05, 0.9);
        addModel(staticRoot, "#Cube", 14.0, bodyH, 5.9, 0, mid, 4.05, concrete, 0.05, 0.9);
        addModel(staticRoot, "#Cube", 5.9, bodyH, 2.2, -4.05, mid, 0, concrete, 0.05, 0.9);
        addModel(staticRoot, "#Cube", 5.9, bodyH, 2.2, 4.05, mid, 0, concrete, 0.05, 0.9);
        // Flame trench floor and dark inner walls beneath the engine bell.
        addModel(staticRoot, "#Cube", 2.2, 0.10, 2.2, 0, T - bodyH + 0.05, 0, "#10161c", 0.0, 1.0);
        // Hazard stripes around the trench opening on the deck.
        var yellow = "#d9a82f";
        addModel(staticRoot, "#Cube", 2.45, 0.05, 0.12, 0, T + 0.02, 1.18, yellow, 0.1, 0.7);
        addModel(staticRoot, "#Cube", 2.45, 0.05, 0.12, 0, T + 0.02, -1.18, yellow, 0.1, 0.7);
        addModel(staticRoot, "#Cube", 0.12, 0.05, 2.2, 1.17, T + 0.02, 0, yellow, 0.1, 0.7);
        addModel(staticRoot, "#Cube", 0.12, 0.05, 2.2, -1.17, T + 0.02, 0, yellow, 0.1, 0.7);
        // Four hold-down posts outside the trench edge.
        var post = "#35424f";
        for (var i = 0; i < 4; i++) {
            var px = (i < 2) ? -1.55 : 1.55;
            var pz = (i % 2 === 0) ? -1.55 : 1.55;
            addModel(staticRoot, "#Cube", 0.24, 0.55, 0.24, px, T + 0.27, pz, post, 0.45, 0.5);
        }
        // Service tower and swing arm on the deck for launch-site reference.
        addModel(staticRoot, "#Cube", 0.42, 8.6, 0.42, -3.3, T + 4.3, -1.7, "#9b7427", 0.45, 0.5);
        addModel(staticRoot, "#Cube", 2.7, 0.24, 0.32, -2.0, T + 8.2, -1.7, "#b58a31", 0.45, 0.5);
        addModel(staticRoot, "#Cube", 0.16, 1.8, 0.16, -0.85, T + 7.3, -1.7, "#8a6828", 0.45, 0.5);
        // Small lightning mast on the opposite corner.
        addModel(staticRoot, "#Cylinder", 0.12, 10.5, 0.12, 4.6, T + 5.25, 3.8, "#7f8c99", 0.6, 0.4);
    }

    function buildGrid() {
        // 480 x 480 m reference grid at 12 m spacing on the terrain around the raised mount.
        var extent = 240.0;
        var step = 12.0;
        var y = padTopY - 1.5 + 0.005;
        var count = Math.round((extent * 2.0) / step);
        for (var i = 0; i <= count; i++) {
            var p = -extent + i * step;
            var major = (i % 4 === 0);
            var c = major ? "#3f647e" : "#2a495d";
            var thick = major ? 0.09 : 0.045;
            addModel(staticRoot, "#Cube", extent * 2.0, 0.03, thick, 0, y, p, c, 0.0, 0.95);
            addModel(staticRoot, "#Cube", thick, 0.03, extent * 2.0, p, y, 0, c, 0.0, 0.95);
        }
    }

    // ------------------------------------------------------------------ data-driven rocket builder
    property var rocketNodes: []
    property var rocketAuxNodes: []
    property int rocketNodeCount: 0
    property int rocketAuxNodeCount: 0

    function rebuildRocket(jsonText) {
        for (var k = 0; k < rocketNodes.length; k++) {
            if (rocketNodes[k]) rocketNodes[k].destroy();
        }
        for (var a = 0; a < rocketAuxNodes.length; a++) {
            if (rocketAuxNodes[a]) rocketAuxNodes[a].destroy();
        }
        rocketNodes = [];
        rocketAuxNodes = [];
        var parts = [];
        try { parts = JSON.parse(jsonText); } catch (e) { parts = []; }
        for (var i = 0; i < parts.length; i++) {
            var p = parts[i];
            var node = nodeComponent.createObject(rocketRoot);
            if (!node) continue;
            node.position = Qt.vector3d(p.x, p.y, p.z);
            buildPart(node, p);
            if (p.shape === "connector") {
                rocketAuxNodes.push(node);
            } else {
                rocketNodes.push(node);
            }
        }
        rocketNodeCount = rocketNodes.length;
        rocketAuxNodeCount = rocketAuxNodes.length;
    }

    function buildPart(node, p) {
        var d = p.sx, h = p.sy, dz = p.sz;
        if (p.shape === "capsule") {
            var bodyH = h * 0.62;
            var noseH = h - bodyH;
            addModel(node, "#Cylinder", d * 0.82, 0.12, dz * 0.82, 0, -h / 2.0 + 0.06, 0, p.secondary, 0.5, 0.5);
            addModel(node, "#Cylinder", d, bodyH, dz, 0, -h / 2.0 + bodyH / 2.0, 0, p.primary, p.metallic, p.roughness);
            addModel(node, "#Cylinder", d + 0.03, 0.14, dz + 0.03, 0, -h / 2.0 + bodyH * 0.36, 0, p.accent, p.metallic, p.roughness);
            // Nose cone: #Cone pivot is the base, so place the base at the top of the body.
            addModel(node, "#Cone", d * 0.92, noseH, dz * 0.92, 0, -h / 2.0 + bodyH, 0, p.accent, p.metallic, p.roughness);
            addModel(node, "#Cylinder", d * 0.24, 0.10, dz * 0.24, 0, h / 2.0 - 0.02, 0, p.secondary, 0.6, 0.4);
        } else if (p.shape === "cylinder") {
            addModel(node, "#Cylinder", d, h, dz, 0, 0, 0, p.primary, p.metallic, p.roughness);
            addModel(node, "#Cylinder", d + 0.025, 0.10, dz + 0.025, 0, h * 0.30, 0, p.accent, p.metallic, p.roughness);
            addModel(node, "#Cylinder", d + 0.025, 0.10, dz + 0.025, 0, -h * 0.30, 0, p.accent, p.metallic, p.roughness);
            addModel(node, "#Cylinder", d * 0.90, 0.06, dz * 0.90, 0, h / 2.0 - 0.03, 0, p.secondary, 0.5, 0.5);
            addModel(node, "#Cylinder", d * 0.90, 0.06, dz * 0.90, 0, -h / 2.0 + 0.03, 0, p.secondary, 0.5, 0.5);
        } else if (p.shape === "engine") {
            var bellH = h * 0.62;
            addModel(node, "#Cylinder", d * 0.78, 0.26, dz * 0.78, 0, h / 2.0 - 0.13, 0, p.primary, 0.6, 0.32);
            addModel(node, "#Cylinder", d * 0.64, 0.36, dz * 0.64, 0, h / 2.0 - 0.34, 0, p.primary, 0.55, 0.35);
            // Nozzle bell: #Cone pivot is its wide base, placed at the engine bottom; apex upward.
            // Rough, low-metal bell so the directional light specular cannot be mistaken
            // for a residual flame when the engine is off (plume is drawn only under flameRoot).
            addModel(node, "#Cone", d, bellH, dz, 0, -h / 2.0, 0, "#c8642f", 0.2, 0.75);
            addModel(node, "#Cylinder", d * 1.02, 0.06, dz * 1.02, 0, -h / 2.0 + 0.03, 0, p.secondary, 0.7, 0.35);
        } else if (p.shape === "connector") {
            addModel(node, "#Cylinder", d, h, dz, 0, 0, 0, p.primary, p.metallic, p.roughness);
            addModel(node, "#Cylinder", d + 0.04, 0.05, dz + 0.04, 0, h * 0.28, 0, p.accent, 0.5, 0.4);
            addModel(node, "#Cylinder", d + 0.04, 0.05, dz + 0.04, 0, -h * 0.28, 0, p.accent, 0.5, 0.4);
        } else {
            // Generic fallback geometry for unknown defs.
            addModel(node, "#Cube", d, h, dz, 0, 0, 0, p.primary, p.metallic, p.roughness);
            addModel(node, "#Cube", d * 0.32, h * 0.32, dz * 1.02, 0, 0, 0, p.accent, 0.4, 0.5);
        }
    }

    Connections {
        target: bridge
        function onPartsChanged() { root.rebuildRocket(bridge.partsJson); }
        function onFlameChanged() {}
    }

    Component.onCompleted: {
        buildGrid();
        buildPad();
        rebuildRocket(bridge.partsJson);
        root.forceActiveFocus();
    }

    // ------------------------------------------------------------------ viewport mouse input
    MouseArea {
        id: viewportArea
        anchors.fill: parent
        z: 2
        acceptedButtons: Qt.LeftButton | Qt.RightButton | Qt.MiddleButton
        hoverEnabled: true

        function buttonCode(b) {
            if (b === Qt.LeftButton) return 1;
            if (b === Qt.RightButton) return 2;
            if (b === Qt.MiddleButton) return 4;
            return 0;
        }
        function maskCode(btns) {
            var m = 0;
            if (btns & Qt.LeftButton) m |= 1;
            if (btns & Qt.RightButton) m |= 2;
            if (btns & Qt.MiddleButton) m |= 4;
            return m;
        }

        onPressed: (mouse) => {
            root.forceActiveFocus();
            viewport.mousePress(mouse.x, mouse.y, width, height, buttonCode(mouse.button));
        }
        onPositionChanged: (mouse) => {
            viewport.mouseMove(mouse.x, mouse.y, width, height, maskCode(mouse.buttons));
        }
        onReleased: (mouse) => {
            viewport.mouseRelease(mouse.x, mouse.y, width, height, buttonCode(mouse.button));
        }
        onDoubleClicked: (mouse) => {
            viewport.doubleClick(mouse.x, mouse.y, width, height);
        }
        onWheel: (wheel) => {
            viewport.wheel(Math.round(wheel.angleDelta.y), wheel.x, wheel.y, width, height);
            wheel.accepted = true;
        }
        onExited: viewport.hoverCleared()
    }

    // ------------------------------------------------------------------ keyboard shortcuts
    Keys.onPressed: (event) => {
        backend.handleKey(event.key, event.modifiers);
        event.accepted = true;
    }

    // ------------------------------------------------------------------ HUD: top bar
    Rectangle {
        z: 10
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        height: 58
        color: Qt.rgba(0.035, 0.075, 0.125, 0.93)
        border.color: "#1d3b56"
        border.width: 1
        MouseArea { anchors.fill: parent; acceptedButtons: Qt.AllButtons; onWheel: (wheel) => { wheel.accepted = true } }

        Row {
            anchors.left: parent.left
            anchors.leftMargin: 18
            anchors.verticalCenter: parent.verticalCenter
            spacing: 12

            Column {
                anchors.verticalCenter: parent.verticalCenter
                spacing: 1
                Text { text: "PCWEngine · 第一次飞行"; color: "#f2f8ff"; font.family: root.uiFont; font.pixelSize: 18; font.bold: true }
                Text { text: "3D 交互演示 · 真实引擎遥测"; color: "#7ea6c8"; font.family: root.uiFont; font.pixelSize: 11 }
            }

            Rectangle {
                width: 148; height: 36; radius: 6; color: "#0a1a2b"; border.color: "#245275"; border.width: 1
                anchors.verticalCenter: parent.verticalCenter
                Text { anchors.centerIn: parent; text: backend.missionTimeText; color: "#7fe0ff"; font.family: root.monoFont; font.pixelSize: 18; font.bold: true }
            }

            Text { text: "倍率"; color: "#8eb2d0"; font.family: root.uiFont; font.pixelSize: 12; anchors.verticalCenter: parent.verticalCenter }

            Repeater {
                model: [1, 2, 5, 10, 50]
                delegate: HudButton {
                    width: 44; height: 32
                    anchors.verticalCenter: parent.verticalCenter
                    label: modelData + "×"
                    active: Math.abs(backend.timeScale - modelData) < 0.01
                    onClicked: backend.setTimeScale(modelData)
                }
            }

            HudButton {
                width: 72; height: 32
                anchors.verticalCenter: parent.verticalCenter
                label: backend.paused ? "▶ 继续" : "暂停"
                active: backend.paused
                onClicked: backend.togglePause()
            }
            HudButton {
                width: 76; height: 32
                anchors.verticalCenter: parent.verticalCenter
                label: "重置任务"
                danger: true
                onClicked: backend.resetMission()
            }
        }

        Row {
            anchors.right: parent.right
            anchors.rightMargin: 18
            anchors.verticalCenter: parent.verticalCenter
            spacing: 10
            Rectangle {
                width: 10; height: 10; radius: 5
                color: backend.engineOnline ? "#4fe08a" : "#ff6262"
                anchors.verticalCenter: parent.verticalCenter
            }
            Text {
                text: backend.statusText
                color: backend.engineOnline ? "#a8e6c0" : "#ffb0b0"
                font.family: root.uiFont
                font.pixelSize: 12
                anchors.verticalCenter: parent.verticalCenter
            }
            Text {
                text: backend.fpsText
                color: "#8fd0ff"
                font.family: root.monoFont
                font.pixelSize: 13
                anchors.verticalCenter: parent.verticalCenter
            }
        }
    }

    // ------------------------------------------------------------------ HUD: telemetry (left)
    Rectangle {
        z: 10
        x: 18; y: 74
        width: 296; height: 500
        radius: 10
        color: Qt.rgba(0.035, 0.075, 0.125, 0.90)
        border.color: "#23445f"
        border.width: 1
        MouseArea { anchors.fill: parent; acceptedButtons: Qt.AllButtons; onWheel: (wheel) => { wheel.accepted = true } }

        Column {
            anchors.fill: parent
            anchors.margins: 16
            spacing: 7

            Row {
                width: parent.width
                Text { text: "遥测 TELEMETRY"; color: "#7fd4ff"; font.family: root.uiFont; font.pixelSize: 13; font.bold: true }
                Item { width: parent.width - 180; height: 1 }
                Text { text: "TICK " + backend.tickText; color: "#7f9db8"; font.family: root.monoFont; font.pixelSize: 11 }
            }
            Rectangle { width: parent.width; height: 1; color: "#1d3b56" }

            Row { width: parent.width; spacing: 8; Text { width: 92; text: "高度"; color: "#9fb9d2"; font.family: root.uiFont; font.pixelSize: 13 } Text { text: backend.altitudeText; color: "#f4f9ff"; font.family: root.monoFont; font.pixelSize: 13; font.bold: true } }
            Row { width: parent.width; spacing: 8; Text { width: 92; text: "垂直速度"; color: "#9fb9d2"; font.family: root.uiFont; font.pixelSize: 13 } Text { text: backend.verticalSpeedText; color: "#f4f9ff"; font.family: root.monoFont; font.pixelSize: 13; font.bold: true } }
            Row { width: parent.width; spacing: 8; Text { width: 92; text: "总速度"; color: "#9fb9d2"; font.family: root.uiFont; font.pixelSize: 13 } Text { text: backend.totalSpeedText; color: "#f4f9ff"; font.family: root.monoFont; font.pixelSize: 13 } }
            Row { width: parent.width; spacing: 8; Text { width: 92; text: "总质量"; color: "#9fb9d2"; font.family: root.uiFont; font.pixelSize: 13 } Text { text: backend.massText; color: "#f4f9ff"; font.family: root.monoFont; font.pixelSize: 13 } }
            Row { width: parent.width; spacing: 8; Text { width: 92; text: "推进剂余量"; color: "#9fb9d2"; font.family: root.uiFont; font.pixelSize: 13 } Text { text: backend.propellantText; color: "#f4f9ff"; font.family: root.monoFont; font.pixelSize: 13 } }

            Rectangle {
                width: parent.width; height: 8; radius: 4; color: "#182d42"
                Rectangle {
                    height: parent.height; radius: 4
                    width: parent.width * Math.max(0.0, Math.min(100.0, backend.propellantPercent)) / 100.0
                    color: backend.propellantPercent < 20 ? "#ff8b52" : "#49d18b"
                }
            }

            Row { width: parent.width; spacing: 8; Text { width: 92; text: "节流阀"; color: "#9fb9d2"; font.family: root.uiFont; font.pixelSize: 13 } Text { text: backend.throttleTelemetryText; color: "#f4f9ff"; font.family: root.monoFont; font.pixelSize: 13 } }
            Row { width: parent.width; spacing: 8; Text { width: 92; text: "推力"; color: "#9fb9d2"; font.family: root.uiFont; font.pixelSize: 13 } Text { text: backend.thrustText; color: "#ffd08a"; font.family: root.monoFont; font.pixelSize: 13; font.bold: true } }
            Row { width: parent.width; spacing: 8; Text { width: 92; text: "推重比"; color: "#9fb9d2"; font.family: root.uiFont; font.pixelSize: 13 } Text { text: backend.twrText; color: "#f4f9ff"; font.family: root.monoFont; font.pixelSize: 13 } }
            Row { width: parent.width; spacing: 8; Text { width: 92; text: "引擎状态"; color: "#9fb9d2"; font.family: root.uiFont; font.pixelSize: 13 } Text { text: backend.engineStateText; color: backend.engineStateText === "工作中" ? "#ffb45c" : "#b7c8d8"; font.family: root.uiFont; font.pixelSize: 13; font.bold: true } }
            Row { width: parent.width; spacing: 8; Text { width: 92; text: "着陆状态"; color: "#9fb9d2"; font.family: root.uiFont; font.pixelSize: 13 } Text { text: backend.landedText; color: "#f4f9ff"; font.family: root.uiFont; font.pixelSize: 13 } }

            Rectangle { width: parent.width; height: 1; color: "#1d3b56" }
            Text { width: parent.width; text: "协议 human:pcw_ui · 引擎往返 " + backend.rttText; color: "#6f8ca7"; font.family: root.monoFont; font.pixelSize: 10; wrapMode: Text.WordWrap }
        }
    }

    // ------------------------------------------------------------------ HUD: event log (right top)
    Rectangle {
        z: 10
        anchors.right: parent.right
        anchors.rightMargin: 18
        y: 74
        width: 330; height: 260
        radius: 10
        color: Qt.rgba(0.035, 0.075, 0.125, 0.90)
        border.color: "#23445f"
        border.width: 1
        MouseArea { anchors.fill: parent; acceptedButtons: Qt.AllButtons; onWheel: (wheel) => { wheel.accepted = true } }

        Column {
            anchors.fill: parent
            anchors.margins: 14
            spacing: 6
            Text { text: "事件日志 EVENTS"; color: "#7fd4ff"; font.family: root.uiFont; font.pixelSize: 13; font.bold: true }
            Rectangle { width: parent.width; height: 1; color: "#1d3b56" }
            Text {
                width: parent.width
                height: parent.height - 38
                text: backend.eventLogText
                color: "#dce9f6"
                font.family: root.monoFont
                font.pixelSize: 12
                wrapMode: Text.WordWrap
                lineHeight: 1.18
                verticalAlignment: Text.AlignBottom
                clip: true
            }
        }
    }

    // ------------------------------------------------------------------ HUD: part info card (right below events)
    Rectangle {
        z: 10
        anchors.right: parent.right
        anchors.rightMargin: 18
        y: 350
        width: 330; height: 226
        radius: 10
        color: Qt.rgba(0.035, 0.075, 0.125, 0.90)
        border.color: backend.selectedVisible ? "#8a6a2e" : "#23445f"
        border.width: 1
        MouseArea { anchors.fill: parent; acceptedButtons: Qt.AllButtons; onWheel: (wheel) => { wheel.accepted = true } }

        Column {
            anchors.fill: parent
            anchors.margins: 14
            spacing: 6
            Text { text: "零件信息 PART"; color: "#7fd4ff"; font.family: root.uiFont; font.pixelSize: 13; font.bold: true }
            Rectangle { width: parent.width; height: 1; color: "#1d3b56" }
            Text { width: parent.width; text: backend.selectedTitle; color: "#ffd166"; font.family: root.uiFont; font.pixelSize: 14; font.bold: true; elide: Text.ElideRight }
            Text {
                width: parent.width
                height: parent.height - 62
                text: backend.selectedInfoText
                color: "#d7e5f2"
                font.family: root.uiFont
                font.pixelSize: 12
                lineHeight: 1.28
                wrapMode: Text.WordWrap
                clip: true
            }
        }
    }

    // ------------------------------------------------------------------ HUD: bottom control bar
    Rectangle {
        z: 10
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.leftMargin: 326
        anchors.rightMargin: 360
        anchors.bottomMargin: 16
        height: 108
        radius: 10
        color: Qt.rgba(0.035, 0.075, 0.125, 0.93)
        border.color: "#23445f"
        border.width: 1
        MouseArea { anchors.fill: parent; acceptedButtons: Qt.AllButtons; onWheel: (wheel) => { wheel.accepted = true } }

        Row {
            anchors.fill: parent
            anchors.margins: 12
            spacing: 14

            Rectangle {
                id: igniteButton
                width: 126; height: 62
                radius: 9
                color: igniteMouse.pressed ? "#b4451b" : (igniteMouse.containsMouse ? "#f07036" : "#dd5b22")
                border.color: "#ffb07a"; border.width: 1
                anchors.verticalCenter: parent.verticalCenter
                Text { anchors.centerIn: parent; text: "点火 / 发射"; color: "#ffffff"; font.family: root.uiFont; font.pixelSize: 18; font.bold: true }
                Text { anchors.horizontalCenter: parent.horizontalCenter; anchors.bottom: parent.bottom; anchors.bottomMargin: 3; text: "空格"; color: "#ffe1cb"; font.family: root.uiFont; font.pixelSize: 10 }
                MouseArea {
                    id: igniteMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: backend.ignite()
                    onWheel: (wheel) => { wheel.accepted = true }
                }
            }

            Column {
                width: parent.width - 126 - 14 - (controlButtons.width + 14)
                anchors.verticalCenter: parent.verticalCenter
                spacing: 5

                Row {
                    width: parent.width
                    spacing: 8
                    Text { text: "节流阀"; color: "#9fb9d2"; font.family: root.uiFont; font.pixelSize: 13; anchors.verticalCenter: parent.verticalCenter }
                    Text { text: backend.throttleTelemetryText; color: "#ffe1a8"; font.family: root.monoFont; font.pixelSize: 13; font.bold: true; anchors.verticalCenter: parent.verticalCenter }
                }

                Rectangle {
                    id: throttleTrack
                    width: parent.width
                    height: 22
                    radius: 11
                    color: "#172b40"
                    border.color: "#2a4a66"; border.width: 1

                    Rectangle {
                        height: parent.height - 4
                        y: 2
                        radius: 9
                        width: Math.max(0, (parent.width - 4) * Math.max(0.0, Math.min(100.0, backend.throttlePercent)) / 100.0)
                        color: "#2f8ce0"
                    }
                    Rectangle {
                        width: 18; height: 18; radius: 9
                        y: 2
                        x: 2 + (throttleTrack.width - 22) * Math.max(0.0, Math.min(100.0, backend.throttlePercent)) / 100.0
                        color: "#e8f4ff"
                        border.color: "#4aa8ff"; border.width: 2
                    }
                    MouseArea {
                        anchors.fill: parent
                        preventStealing: true
                        onPressed: (mouse) => backend.setThrottlePercent(Math.max(0.0, Math.min(100.0, mouse.x / width * 100.0)))
                        onPositionChanged: (mouse) => { if (pressed) backend.setThrottlePercent(Math.max(0.0, Math.min(100.0, mouse.x / width * 100.0))) }
                        onWheel: (wheel) => {
                            backend.nudgeThrottle(wheel.angleDelta.y > 0 ? 0.05 : -0.05);
                            wheel.accepted = true;
                        }
                    }
                }

                Text {
                    width: parent.width
                    text: "X/Shift +10% ・ Z/Ctrl −10% ・ 空格 点火 ・ P 暂停 ・ F 聚焦 ・ H 视角 ・ R 重置 ・ 1–5 倍率"
                    color: "#7794af"
                    font.family: root.uiFont
                    font.pixelSize: 11
                    elide: Text.ElideRight
                }
            }

            Column {
                id: controlButtons
                anchors.verticalCenter: parent.verticalCenter
                spacing: 6
                HudButton { width: 112; height: 30; label: backend.followEnabled ? "跟随视角：开" : "跟随视角：关"; active: backend.followEnabled; onClicked: backend.toggleFollow() }
                HudButton { width: 112; height: 30; label: "视角重置 (H)"; onClicked: backend.resetView() }
            }
        }
    }

    // ------------------------------------------------------------------ error banner
    Rectangle {
        z: 20
        visible: backend.errorText.length > 0
        anchors.horizontalCenter: parent.horizontalCenter
        y: 68
        width: Math.min(parent.width - 720, 720)
        height: visible ? 46 : 0
        radius: 8
        color: Qt.rgba(0.35, 0.08, 0.08, 0.92)
        border.color: "#c95a5a"
        Text {
            anchors.fill: parent
            anchors.margins: 8
            text: backend.errorText
            color: "#ffd6d6"
            font.family: root.uiFont
            font.pixelSize: 12
            wrapMode: Text.WordWrap
            verticalAlignment: Text.AlignVCenter
        }
    }
}