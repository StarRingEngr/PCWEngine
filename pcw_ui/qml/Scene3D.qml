import QtQuick
import QtQuick3D
import "."

// Shared Qt Quick 3D scene for both PCWEngine apps (flight + design).
// Flight: craft-fixed render frame — rocketRoot stays at the constant anchor, worldRoot is
// shifted by -craft_pos each frame so the launch site / smoke follow the craft through the
// world while the vehicle never moves in render space (zero camera shake).
// Design: neutral studio with the vehicle resting on the calibration floor.
Item {
    id: view

    // ---- bridge payloads (re-evaluated only when sceneVersion changes)
    property var parts: { bridge.sceneVersion; return parseArr(bridge.partsJson) }
    property var adapters: { bridge.sceneVersion; return parseArr(bridge.adaptersJson) }
    property var siteData: { bridge.sceneVersion; return parseObj(bridge.siteJson) }
    property var studioData: { bridge.sceneVersion; return parseObj(bridge.studioJson) }
    property var smokeData: { bridge.sceneVersion; return parseArr(bridge.smokeJson) }
    property var engines: { var k = bridge.enginesJson; return mapEngines(k) }
    property var plumes: { var k = bridge.plumeJson; return parseArr(k) }
    property var canopy: { var k = bridge.canopyJson; return parseArr(k) }
    property var markers: { var k = bridge.markersJson; return parseArr(k) }
    readonly property bool ready: bridge.sceneReady && parts.length > 0
    readonly property bool studio: bridge.studioMode

    signal qmlLoaded()

    function parseArr(s) {
        if (!s || s === "") return []
        try { var v = JSON.parse(s); return Array.isArray(v) ? v : [] } catch (e) { return [] }
    }
    function parseObj(s) {
        if (!s || s === "") return ({})
        try { var v = JSON.parse(s); return (v && typeof v === "object") ? v : ({}) } catch (e) { return ({}) }
    }
    function mapEngines(s) {
        if (!s || s === "") return ({})
        try {
            var arr = JSON.parse(s)
            var m = {}
            for (var i = 0; i < arr.length; i++) m[String(arr[i].uid)] = arr[i]
            return m
        } catch (e) { return ({}) }
    }
    function engineRot(uid) {
        var e = engines[String(uid)]
        if (e && e.rot && e.rot.length === 4)
            return Qt.quaternion(e.rot[0], e.rot[1], e.rot[2], e.rot[3])
        return Qt.quaternion(1, 0, 0, 0)
    }

    Component.onCompleted: qmlLoaded()
    onPartsChanged: {
        if (bridge.sceneReady)
            qmlLoaded()
    }

    View3D {
        id: view3d
        anchors.fill: parent
        renderMode: View3D.Offscreen

        environment: view.studio ? studioEnv : flightEnv

        PerspectiveCamera {
            position: Qt.vector3d(bridge.camX, bridge.camY, bridge.camZ)
            rotation: Qt.quaternion(bridge.camQW, bridge.camQX, bridge.camQY, bridge.camQZ)
            fieldOfView: bridge.camFov
            clipNear: bridge.camNear
            clipFar: bridge.camFar
        }

        // ---------------- environments
        SceneEnvironment {
            id: flightEnv
            backgroundMode: SceneEnvironment.SkyBox
            lightProbe: Texture { source: assetBase + "textures/day_sky.hdr" }
            tonemapMode: SceneEnvironment.TonemapModeFilmic
            antialiasingMode: SceneEnvironment.MSAA
            antialiasingQuality: SceneEnvironment.High
            probeExposure: 1.10
            aoEnabled: true
            aoStrength: 45
            aoDistance: 1.4
            aoSoftness: 0.8
            aoDither: true
            aoSampleRate: 2
        }
        SceneEnvironment {
            id: studioEnv
            backgroundMode: SceneEnvironment.Color
            clearColor: "#14181E"
            tonemapMode: SceneEnvironment.TonemapModeFilmic
            antialiasingMode: SceneEnvironment.MSAA
            antialiasingQuality: SceneEnvironment.High
            aoEnabled: true
            aoStrength: 55
            aoDistance: 1.2
            aoSoftness: 0.7
            aoDither: true
            aoSampleRate: 2
        }

        // ---------------- lights (stable in render space → no shadow swim/flicker)
        DirectionalLight {
            visible: !view.studio
            eulerRotation: Qt.vector3d(-54, 36, 0)
            color: "#FFF4E2"
            brightness: 1.35
            castsShadow: typeof bridge !== "undefined" && bridge ? bridge.layerShadows : true
            shadowFactor: 46
            shadowBias: 0.045
            shadowMapFar: 42
            shadowMapQuality: Light.ShadowMapQualityHigh
        }
        DirectionalLight {
            visible: !view.studio
            eulerRotation: Qt.vector3d(-18, -150, 0)
            color: "#CFE3FF"
            brightness: 0.42
            castsShadow: false
        }
        DirectionalLight {
            visible: view.studio
            eulerRotation: Qt.vector3d(-48, 34, 0)
            color: "#FFFFFF"
            brightness: 1.20
            castsShadow: typeof bridge !== "undefined" && bridge ? bridge.layerShadows : true
            shadowFactor: 52
            shadowBias: 0.045
            shadowMapFar: 36
            shadowMapQuality: Light.ShadowMapQualityHigh
        }
        DirectionalLight {
            visible: view.studio
            eulerRotation: Qt.vector3d(-22, -142, 0)
            color: "#9FC4F0"
            brightness: 0.48
            castsShadow: false
        }
        DirectionalLight {
            visible: view.studio
            eulerRotation: Qt.vector3d(-8, 100, 0)
            color: "#38B6FF"
            brightness: 0.22
            castsShadow: false
        }

        // ---------------- world root: follows the craft in flight (craft-fixed frame)
        Node {
            id: worldRoot
            position: Qt.vector3d(bridge.worldX, bridge.worldY, bridge.worldZ)

            Node {
                id: siteRoot
                visible: view.ready && !view.studio
                Node {
                    y: bridge.groundY
                    Repeater3D {
                        model: view.siteData.ground || []
                        delegate: ShapeNode { shape: modelData; castShadow: false; receiveShadow: true }
                    }
                }
                Node {
                    y: bridge.padTopY
                    Repeater3D {
                        model: view.siteData.pad || []
                        delegate: ShapeNode { shape: modelData; castShadow: true; receiveShadow: true }
                    }
                }
                Node {
                    x: -4.35
                    y: bridge.padTopY
                    z: 2.9
                    eulerRotation: Qt.vector3d(0, bridge.towerYawRad * 57.29578, 0)
                    Repeater3D {
                        model: view.siteData.tower || []
                        delegate: ShapeNode { shape: modelData; castShadow: true; receiveShadow: true }
                    }
                }
            }

            // deterministic pad smoke (opacity gated by bridge.smokeOpacity; unlit, no depth write)
            Node {
                id: smokeRoot
                visible: view.ready && !view.studio && bridge.smokeOpacity > 0.01 && bridge.layerSmoke
                y: bridge.padTopY
                Repeater3D {
                    model: view.smokeData
                    delegate: ShapeNode { shape: modelData; castShadow: false; receiveShadow: false; opacityScale: bridge.layerSmoke ? 1.0 : 0.0 }
                }
            }
        }

        // ---------------- design studio
        Node {
            id: studioRoot
            visible: view.ready && view.studio
            y: bridge.nozzleY - 0.01
            Repeater3D {
                model: view.studioData.floor || []
                delegate: ShapeNode { shape: modelData; castShadow: false; receiveShadow: true }
            }
            Repeater3D {
                model: view.studioData.grid || []
                delegate: ShapeNode { shape: modelData; castShadow: false; receiveShadow: false }
            }
        }

        // ---------------- craft root (render-frame fixed in flight, at origin in design)
        Node {
            id: rocketRoot
            visible: view.ready
            position: Qt.vector3d(bridge.rocketX, bridge.rocketY, bridge.rocketZ)
            rotation: Qt.quaternion(bridge.rocketQW, bridge.rocketQX, bridge.rocketQY, bridge.rocketQZ)

            Repeater3D {
                model: view.parts
                delegate: Node {
                    id: partNode
                    required property var modelData
                    required property int index
                    position: Qt.vector3d(modelData.px, modelData.py, modelData.pz)
                    rotation: Qt.quaternion(modelData.qw, modelData.qx, modelData.qy, modelData.qz)

                    // authored GLB parts (fixed-appearance showcase parts validated by manifest):
                    // rendered from the authored mesh instead of procedural primitive shapes
                    Model {
                        visible: partNode.modelData.authored === true
                        source: partNode.modelData.authored === true ? partNode.modelData.url : ""
                        castsShadows: true
                        receivesShadows: true
                        materials: PrincipledMaterial {
                            baseColor: partNode.modelData.authored === true ? partNode.modelData.color : "#888888"
                            metalness: 0.2
                            roughness: 0.5
                        }
                    }
                    Repeater3D {
                        model: partNode.modelData.authored === true ? [] : partNode.modelData.shapes
                        delegate: ShapeNode {
                            shape: modelData
                            castShadow: true
                            receiveShadow: true
                        }
                    }
                    // gimbal group: swivels around the pivot with the core's gimbal / exhaust dir
                    Node {
                        visible: partNode.modelData.engine === true
                        position: Qt.vector3d(0, partNode.modelData.pivotY, 0)
                        rotation: view.engineRot(partNode.modelData.uid)
                        Repeater3D {
                            model: partNode.modelData.gimbal || []
                            delegate: ShapeNode {
                                shape: modelData
                                castShadow: true
                                receiveShadow: true
                            }
                        }
                    }
                }
            }

            // visual transition rings between parts
            Repeater3D {
                model: view.adapters
                delegate: Node {
                    required property var modelData
                    Repeater3D {
                        model: modelData.shapes || []
                        delegate: ShapeNode { shape: modelData; castShadow: false; receiveShadow: true }
                    }
                }
            }

            // parachute canopy (rocket-local, unlit thin shell, no shadows)
            Repeater3D {
                model: view.canopy
                delegate: ShapeNode { shape: modelData; castShadow: false; receiveShadow: false }
            }

            // designer attachment-node markers (unlit, rocket-local; empty in flight)
            Repeater3D {
                model: view.markers
                delegate: ShapeNode { shape: modelData; castShadow: false; receiveShadow: false }
            }

            // engine plumes: each carries its own rocket-local position + quaternion (gimbal dir)
            Repeater3D {
                model: view.plumes
                delegate: Node {
                    id: plumeNode
                    required property var modelData
                    position: Qt.vector3d(modelData.pos[0], modelData.pos[1], modelData.pos[2])
                    rotation: modelData.rot && modelData.rot.length === 4
                              ? Qt.quaternion(modelData.rot[0], modelData.rot[1], modelData.rot[2], modelData.rot[3])
                              : Qt.quaternion(1, 0, 0, 0)
                    Repeater3D {
                        model: plumeNode.modelData.shapes
                        delegate: ShapeNode {
                            shape: modelData
                            castShadow: false
                            receiveShadow: false
                            opacityScale: bridge.layerPlume ? 1.0 : 0.0
                        }
                    }
                }
            }
        }
    }
}