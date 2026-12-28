import QtQuick
import QtQuick3D
import QtQuick3D.Particles3D
import "."

// Qt Quick 3D scene: daytime coastal launch site + glass-HUD product look.
// Everything here is declarative presentation; Python (RenderBridge / primitives.py /
// OrbitCamera) drives shapes, poses, camera, selection and flame level every frame.
View3D {
    id: view
    anchors.fill: parent

    // parsed payloads from RenderBridge (re-evaluated whenever the bridge emits)
    property var parts: {
        var s = bridge.partsJson
        if (!s || s === "[]" || s === "")
            return []
        try { return JSON.parse(s) } catch (e) { return [] }
    }
    property var adapters: {
        var s = bridge.adaptersJson
        if (!s || s === "[]" || s === "")
            return []
        try { return JSON.parse(s) } catch (e) { return [] }
    }
    property var siteData: {
        var s = bridge.siteJson
        if (!s || s === "{}" || s === "")
            return { "ground": [], "pad": [], "tower": [] }
        try { return JSON.parse(s) } catch (e) { return { "ground": [], "pad": [], "tower": [] } }
    }
    readonly property bool ready: bridge.sceneReady && parts.length > 0
    readonly property real f: bridge.flameLevel
    readonly property int partNodeCount: parts.length
    property string loadError: ""
    property int shapeNodeCount: 0
    property bool smokeActive: ready && bridge.engineOn && view.f > 0.02 && (bridge.rocketY - bridge.padTopY) < 26

    // ------------------------------------------------------------ environment
    // NOTE: this Qt build exposes the post effects on SceneEnvironment itself (ao*,
    // tonemap, probe, fog); glow/vignette are emulated by the glass HUD + additive plumes.
    environment: SceneEnvironment {
        backgroundMode: SceneEnvironment.SkyBox
        lightProbe: Texture { source: assetBase + "textures/day_sky.hdr" }
        tonemapMode: SceneEnvironment.TonemapModeFilmic
        antialiasingMode: SceneEnvironment.MSAA
        antialiasingQuality: SceneEnvironment.High
        probeExposure: 1.12

        aoEnabled: true
        aoStrength: 55
        aoDistance: 1.6
        aoSoftness: 0.75
        aoDither: true
        aoSampleRate: 2

        fog: Fog {
            enabled: true
            color: "#C6D9EA"
            density: 0.00034
            depthEnabled: true
            depthNear: 60
            depthFar: 1500
        }
    }

    // ------------------------------------------------------------ camera
    PerspectiveCamera {
        id: camera
        position: Qt.vector3d(bridge.camX, bridge.camY, bridge.camZ)
        rotation: Qt.quaternion(bridge.camQW, bridge.camQX, bridge.camQY, bridge.camQZ)
        fieldOfView: bridge.camFov
        clipNear: 0.15
        clipFar: 3200
    }

    // ------------------------------------------------------------ lighting
    DirectionalLight {
        id: sun
        eulerRotation: Qt.vector3d(-40, 46, 0)
        color: "#FFF1DC"
        brightness: 1.42
        castsShadow: true
        shadowFactor: 48
        shadowBias: 0.03
        shadowMapFar: 110
        shadowMapQuality: Light.ShadowMapQualityHigh
    }
    DirectionalLight {
        // cool sky fill from the opposite side (keeps shadowed hull readable)
        eulerRotation: Qt.vector3d(-18, -132, 0)
        color: "#9FC7FF"
        brightness: 0.46
        castsShadow: false
    }
    DirectionalLight {
        // low warm bounce from the sunlit concrete
        eulerRotation: Qt.vector3d(24, 160, 0)
        color: "#FFE1BC"
        brightness: 0.24
        castsShadow: false
    }

    // ------------------------------------------------------------ launch site
    Node {
        id: siteRoot
        visible: view.ready

        // terrain + distant ridges + water band (local y = 0 is the terrain surface)
        Node {
            position: Qt.vector3d(0, bridge.groundY, 0)
            Repeater3D {
                model: view.siteData.ground || []
                ShapeNode {
                    shape: modelData
                    castShadow: false
                    receiveShadow: true
                }
            }
        }
        // launch pad: local y = 0 is the deck top (matches bridge.padTopY)
        Node {
            position: Qt.vector3d(0, bridge.padTopY, 0)
            Repeater3D {
                model: view.siteData.pad || []
                ShapeNode {
                    shape: modelData
                    castShadow: true
                    receiveShadow: true
                }
            }
        }
        // service tower beside the pad (mirrors scene_builder.TOWER_OFFSET_XZ)
        Node {
            position: Qt.vector3d(-4.35, bridge.groundY, 2.9)
            eulerRotation: Qt.vector3d(0, bridge.towerYawRad * 57.29577951308232, 0)
            Repeater3D {
                model: view.siteData.tower || []
                ShapeNode {
                    shape: modelData
                    castShadow: true
                    receiveShadow: true
                }
            }
        }
    }

    // ------------------------------------------------------------ rocket (uid-identified parts)
    Node {
        id: rocketRoot
        visible: view.ready
        position: Qt.vector3d(bridge.rocketX, bridge.rocketY, bridge.rocketZ)
        rotation: Qt.quaternion(bridge.rocketQW, bridge.rocketQX, bridge.rocketQY, bridge.rocketQZ)

        Repeater3D {
            model: view.parts
            delegate: Node {
                id: partNode
                readonly property var p: modelData
                readonly property bool highlighted: bridge.selectedUid === p.uid || bridge.hoveredUid === p.uid
                readonly property bool selected: bridge.selectedUid === p.uid
                position: Qt.vector3d(p.px, p.py, p.pz)
                rotation: Qt.quaternion(p.qw, p.qx, p.qy, p.qz)

                Repeater3D {
                    model: partNode.p.shapes || []
                    ShapeNode {
                        shape: modelData
                        castShadow: true
                        receiveShadow: true
                    }
                }
                // glowing selection / hover shell (additive screen blend, inflated copy)
                Node {
                    visible: partNode.highlighted
                    scale: Qt.vector3d(1.02, 1.008, 1.02)
                    Repeater3D {
                        model: partNode.highlighted ? (partNode.p.shapes || []) : []
                        ShapeNode {
                            shape: modelData
                            castShadow: false
                            receiveShadow: false
                            materialOverride: PrincipledMaterial {
                                lighting: PrincipledMaterial.NoLighting
                                blendMode: PrincipledMaterial.Screen
                                cullMode: Material.NoCulling
                                depthDrawMode: Material.NeverDepthDraw
                                baseColor: partNode.selected ? partNode.p.color : "#FFFFFF"
                                opacity: partNode.selected ? 0.38 : 0.14
                            }
                        }
                    }
                }
            }
        }

        // inter-stage adapter rings generated from the stack gaps
        Repeater3D {
            model: view.adapters
            delegate: Node {
                position: Qt.vector3d(modelData.px, modelData.py, modelData.pz)
                Repeater3D {
                    model: modelData.shapes || []
                    ShapeNode {
                        shape: modelData
                        castShadow: true
                        receiveShadow: true
                    }
                }
            }
        }
    }

    // ------------------------------------------------------------ engine plume
    Node {
        id: flame
        visible: bridge.engineOn && view.f > 0.01
        position: Qt.vector3d(bridge.exhaustX, bridge.exhaustY, bridge.exhaustZ)
        rotation: Qt.quaternion(bridge.rocketQW, bridge.rocketQX, bridge.rocketQY, bridge.rocketQZ)

        property real pulse: 1.0
        SequentialAnimation on pulse {
            loops: Animation.Infinite
            running: flame.visible
            NumberAnimation { from: 0.94; to: 1.06; duration: 85; easing.type: Easing.InOutSine }
            NumberAnimation { from: 1.06; to: 0.95; duration: 115; easing.type: Easing.InOutSine }
        }
        readonly property real w: 1.9 + 0.42 * view.f
        readonly property real plumeLen: (2.5 + 2.3 * view.f) * flame.pulse

        // layered unlit cones (solid color, no UV texture): the overlap of three Screen-blended
        // shells reads as an incandescent plume; no back-face culling so no wireframe edges.
        Model {
            source: "#Cone"
            position: Qt.vector3d(0, -flame.plumeLen * 0.5, 0)
            scale: Qt.vector3d(flame.w / 100.0, flame.plumeLen / 100.0, flame.w / 100.0)
            castsShadows: false
            receivesShadows: false
            materials: PrincipledMaterial {
                lighting: PrincipledMaterial.NoLighting
                blendMode: PrincipledMaterial.Screen
                depthDrawMode: Material.NeverDepthDraw
                baseColor: "#FF7A33"
                opacity: 0.42 * view.f
            }
        }
        Model {
            source: "#Cone"
            position: Qt.vector3d(0, -(flame.plumeLen * 0.82) * 0.5, 0)
            scale: Qt.vector3d((flame.w * 0.74) / 100.0, (flame.plumeLen * 0.82) / 100.0, (flame.w * 0.74) / 100.0)
            castsShadows: false
            receivesShadows: false
            materials: PrincipledMaterial {
                lighting: PrincipledMaterial.NoLighting
                blendMode: PrincipledMaterial.Screen
                depthDrawMode: Material.NeverDepthDraw
                baseColor: "#FFB259"
                opacity: 0.50 * view.f
            }
        }
        Model {
            source: "#Cone"
            position: Qt.vector3d(0, -(flame.plumeLen * 0.62) * 0.5, 0)
            scale: Qt.vector3d((flame.w * 0.40) / 100.0, (flame.plumeLen * 0.62) / 100.0, (flame.w * 0.40) / 100.0)
            castsShadows: false
            receivesShadows: false
            materials: PrincipledMaterial {
                lighting: PrincipledMaterial.NoLighting
                blendMode: PrincipledMaterial.Screen
                depthDrawMode: Material.NeverDepthDraw
                baseColor: "#FFF2D8"
                opacity: 0.85 * view.f
            }
        }
        // white-hot knot right at the nozzle exit
        Model {
            source: "#Sphere"
            position: Qt.vector3d(0, 0.08, 0)
            scale: Qt.vector3d(flame.w * 0.34 / 100.0, flame.w * 0.20 / 100.0, flame.w * 0.34 / 100.0)
            castsShadows: false
            receivesShadows: false
            materials: PrincipledMaterial {
                lighting: PrincipledMaterial.NoLighting
                blendMode: PrincipledMaterial.Screen
                depthDrawMode: Material.NeverDepthDraw
                baseColor: "#FFE4B0"
                opacity: 0.55 * view.f
            }
        }
    }

    // exhaust glow on pad / lower hull
    PointLight {
        visible: flame.visible
        position: Qt.vector3d(bridge.exhaustX, bridge.exhaustY - 1.3, bridge.exhaustZ)
        color: "#FFB266"
        brightness: 8.0 * view.f
        constantFade: 0.6
        linearFade: 0.2
        quadraticFade: 0.045
        castsShadow: false
    }

    // ------------------------------------------------------------ exhaust ground cloud
    // Deterministic procedural puffs (no particle sub-system): 18 soft unlit spheres that roll
    // outward from the flame trench, swell, rise and fade; staggered so the loop is continuous.
    Node {
        id: groundSmoke
        visible: view.ready
        position: Qt.vector3d(0, bridge.padTopY, 0)
        Repeater3D {
            model: 22
            delegate: Node {
                id: puff
                readonly property real ang: (index * 16.36 + (index % 3) * 7) * Math.PI / 180.0
                readonly property real baseRad: 3.6 + (index % 4) * 0.55
                readonly property real maxRad: 8.2 + (index % 5) * 0.9
                property real rad: baseRad
                property real lift: 1.5 + (index % 4) * 0.7
                property real puffSize: 2.2
                property real fade: 0.0
                x: Math.cos(ang) * rad
                z: Math.sin(ang) * rad
                y: 0.4 + lift
                scale: Qt.vector3d(puffSize / 100.0, puffSize * 0.72 / 100.0, puffSize / 100.0)
                Model {
                    source: "#Sphere"
                    castsShadows: false
                    receivesShadows: false
                    materials: PrincipledMaterial {
                        lighting: PrincipledMaterial.NoLighting
                        baseColor: index % 2 === 0 ? "#FFFFFF" : "#E8EFF8"
                        opacity: puff.fade * Math.min(1.0, view.f * 1.25) * 0.95 * (view.smokeActive ? 1.0 : 0.0)
                    }
                }
                SequentialAnimation {
                    loops: Animation.Infinite
                    running: true
                    PauseAnimation { duration: index * 125 }
                    ParallelAnimation {
                        NumberAnimation { target: puff; property: "rad"; from: puff.baseRad; to: puff.maxRad; duration: 2700; easing.type: Easing.OutCubic }
                        NumberAnimation { target: puff; property: "lift"; from: 1.5 + (index % 4) * 0.7; to: 5.8 + (index % 4) * 1.0; duration: 2700; easing.type: Easing.OutQuad }
                        NumberAnimation { target: puff; property: "puffSize"; from: 2.2; to: 5.2 + (index % 4) * 0.6; duration: 2700; easing.type: Easing.OutCubic }
                        SequentialAnimation {
                            NumberAnimation { target: puff; property: "fade"; from: 0.0; to: 0.85; duration: 160; easing.type: Easing.OutQuad }
                            NumberAnimation { target: puff; property: "fade"; to: 0.0; duration: 2540; easing.type: Easing.InQuad }
                        }
                    }
                }
            }
        }
    }
}