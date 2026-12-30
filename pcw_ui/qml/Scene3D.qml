import QtQuick
import QtQuick3D
import "."

// Shared Qt Quick 3D scene for both PCWEngine apps (flight + design).
// v4.1: takes an explicit sceneBridge payload object instead of touching a global
// `bridge`.  During page transitions the bridge/backend may legitimately be null;
// every read is guarded and falls back to inert defaults (never an undefined access).
Item {
    id: view

    property var sceneBridge: null
    readonly property var bk: sceneBridge ? sceneBridge : ((typeof bridge !== "undefined" && bridge) ? bridge : null)

    function num(v, d) {
        if (v === undefined || v === null || v === "" || isNaN(Number(v))) return d
        return Number(v)
    }
    function str(v, d) {
        return (v === undefined || v === null) ? d : String(v)
    }
    function flag(v, d) {
        return (v === undefined || v === null) ? d : (v === true)
    }

    // ---- bridge payloads (re-evaluated only when sceneVersion changes)
    property var parts: { var _ = view.bk ? view.bk.sceneVersion : 0; return parseArr(view.bk ? view.bk.partsJson : "") }
    property var adapters: { var _ = view.bk ? view.bk.sceneVersion : 0; return parseArr(view.bk ? view.bk.adaptersJson : "") }
    property var siteData: { var _ = view.bk ? view.bk.sceneVersion : 0; return parseObj(view.bk ? view.bk.siteJson : "") }
    property var studioData: { var _ = view.bk ? view.bk.sceneVersion : 0; return parseObj(view.bk ? view.bk.studioJson : "") }
    property var smokeData: { var _ = view.bk ? view.bk.sceneVersion : 0; return parseArr(view.bk ? view.bk.smokeJson : "") }
    property var engines: { var _ = view.bk ? view.bk.enginesJson : ""; return mapEngines(_) }
    property var plumes: { var _ = view.bk ? view.bk.plumeJson : ""; return parseArr(_) }
    property var canopy: { var _ = view.bk ? view.bk.canopyJson : ""; return parseArr(_) }
    property var markers: { var _ = view.bk ? view.bk.markersJson : ""; return parseArr(_) }
    readonly property bool ready: bk ? (bk.sceneReady === true && parts.length > 0) : false
    readonly property bool studio: bk ? flag(bk.studioMode, false) : false
    readonly property bool layerSmoke: bk ? flag(bk.layerSmoke, true) : true
    readonly property bool layerPlume: bk ? flag(bk.layerPlume, true) : true
    readonly property bool layerHighlights: bk ? flag(bk.layerHighlight, true) : true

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
        if (bk && bk.sceneReady === true)
            qmlLoaded()
    }

    View3D {
        id: view3d
        anchors.fill: parent
        renderMode: View3D.Offscreen

        environment: view.studio ? studioEnv : flightEnv

        PerspectiveCamera {
            position: Qt.vector3d(
                view.num(view.bk ? view.bk.camX : 0, 0),
                view.num(view.bk ? view.bk.camY : 0, 6),
                view.num(view.bk ? view.bk.camZ : 0, 16))
            rotation: Qt.quaternion(
                view.num(view.bk ? view.bk.camQW : 1, 1),
                view.num(view.bk ? view.bk.camQX : 0, 0),
                view.num(view.bk ? view.bk.camQY : 0, 0),
                view.num(view.bk ? view.bk.camQZ : 0, 0))
            fieldOfView: view.num(view.bk ? view.bk.camFov : 45, 45)
            clipNear: view.num(view.bk ? view.bk.camNear : 0.05, 0.05)
            clipFar: view.num(view.bk ? view.bk.camFar : 1000, 1000)
        }

        // ---------------- environments
        SceneEnvironment {
            id: flightEnv
            backgroundMode: SceneEnvironment.SkyBox
            lightProbe: Texture { source: (typeof assetBase !== "undefined" ? assetBase : "") + "textures/day_sky.hdr" }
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
            castsShadow: view.bk ? flag(view.bk.layerShadows, true) : true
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
            castsShadow: view.bk ? flag(view.bk.layerShadows, true) : true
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
            position: Qt.vector3d(
                view.num(view.bk ? view.bk.worldX : 0, 0),
                view.num(view.bk ? view.bk.worldY : 0, 0),
                view.num(view.bk ? view.bk.worldZ : 0, 0))

            Node {
                id: siteRoot
                visible: view.ready && !view.studio
                Node {
                    y: view.num(view.bk ? view.bk.groundY : 0, 0)
                    Repeater3D {
                        model: view.siteData.ground || []
                        delegate: ShapeNode { shape: modelData; castShadow: false; receiveShadow: true; sceneBridge: view.sceneBridge }
                    }
                }
                Node {
                    y: view.num(view.bk ? view.bk.padTopY : 0, 0)
                    Repeater3D {
                        model: view.siteData.pad || []
                        delegate: ShapeNode { shape: modelData; castShadow: true; receiveShadow: true; sceneBridge: view.sceneBridge }
                    }
                }
                Node {
                    x: -4.35
                    y: view.num(view.bk ? view.bk.padTopY : 0, 0)
                    z: 2.9
                    eulerRotation: Qt.vector3d(0, view.num(view.bk ? view.bk.towerYawRad : 0, 0) * 57.29578, 0)
                    Repeater3D {
                        model: view.siteData.tower || []
                        delegate: ShapeNode { shape: modelData; castShadow: true; receiveShadow: true; sceneBridge: view.sceneBridge }
                    }
                }
            }

            // deterministic pad smoke (opacity gated by bridge payload; unlit, no depth write)
            Node {
                id: smokeRoot
                visible: view.ready && !view.studio && view.num(view.bk ? view.bk.smokeOpacity : 0, 0) > 0.01 && view.layerSmoke
                y: view.num(view.bk ? view.bk.padTopY : 0, 0)
                Repeater3D {
                    model: view.smokeData
                    delegate: ShapeNode { shape: modelData; castShadow: false; receiveShadow: false; opacityScale: view.layerSmoke ? 1.0 : 0.0; sceneBridge: view.sceneBridge }
                }
            }
        }

        // ---------------- design studio
        Node {
            id: studioRoot
            visible: view.ready && view.studio
            y: view.num(view.bk ? view.bk.nozzleY : 0, 0) - 0.01
            Repeater3D {
                model: view.studioData.floor || []
                delegate: ShapeNode { shape: modelData; castShadow: false; receiveShadow: true; sceneBridge: view.sceneBridge }
            }
            Repeater3D {
                model: view.studioData.grid || []
                delegate: ShapeNode { shape: modelData; castShadow: false; receiveShadow: false; sceneBridge: view.sceneBridge }
            }
        }

        // ---------------- craft root (render-frame fixed in flight, at origin in design)
        Node {
            id: rocketRoot
            visible: view.ready
            position: Qt.vector3d(
                view.num(view.bk ? view.bk.rocketX : 0, 0),
                view.num(view.bk ? view.bk.rocketY : 0, 0),
                view.num(view.bk ? view.bk.rocketZ : 0, 0))
            rotation: Qt.quaternion(
                view.num(view.bk ? view.bk.rocketQW : 1, 1),
                view.num(view.bk ? view.bk.rocketQX : 0, 0),
                view.num(view.bk ? view.bk.rocketQY : 0, 0),
                view.num(view.bk ? view.bk.rocketQZ : 0, 0))

            Repeater3D {
                model: view.parts
                delegate: Node {
                    id: partNode
                    required property var modelData
                    required property int index
                    position: Qt.vector3d(modelData.px, modelData.py, modelData.pz)
                    rotation: Qt.quaternion(modelData.qw, modelData.qx, modelData.qy, modelData.qz)

                    // authored GLB parts (fixed-appearance showcase parts validated by manifest)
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
                            partUid: partNode.modelData.uid
                            castShadow: true
                            receiveShadow: true
                            sceneBridge: view.sceneBridge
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
                                partUid: partNode.modelData.uid
                                castShadow: true
                                receiveShadow: true
                                sceneBridge: view.sceneBridge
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
                        delegate: ShapeNode { shape: modelData; castShadow: false; receiveShadow: true; sceneBridge: view.sceneBridge }
                    }
                }
            }

            // parachute canopy (rocket-local, unlit thin shell, no shadows)
            Repeater3D {
                model: view.canopy
                delegate: ShapeNode { shape: modelData; castShadow: false; receiveShadow: false; sceneBridge: view.sceneBridge }
            }

            // designer attachment-node markers (unlit, rocket-local; empty in flight)
            Repeater3D {
                model: view.markers
                delegate: ShapeNode { shape: modelData; castShadow: false; receiveShadow: false; sceneBridge: view.sceneBridge }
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
                            opacityScale: view.layerPlume ? 1.0 : 0.0
                            sceneBridge: view.sceneBridge
                        }
                    }
                }
            }
        }
    }
}