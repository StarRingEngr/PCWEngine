import QtQuick
import QtQuick3D
import "."

// One parametric presentation primitive (from pcw_ui/render/primitives.py) — v3.
// Built-in Qt Quick 3D primitives are 100 units large; extents are given in metres.
// Shape keys: k, p, r, s, c, m, ro, e, a (opacity), u (unlit), nc (double sided),
// ns (no shadow), sm (opacity scaled by bridge.smokeOpacity).
// Anti-flicker rules baked in:
//  * unlit (plume / canopy / smoke) materials never write depth and never cast/receive
//    shadows;
//  * no translucent overlay shells: selection emphasis is done by tinting the material
//    in Python (part_shapes(highlighted=True));
Node {
    id: root
    property var shape: null
    property bool castShadow: true
    property bool receiveShadow: true
    property real opacityScale: 1.0
    property var sceneBridge: null
    property int partUid: -1

    readonly property var _bk: sceneBridge ? sceneBridge : ((typeof bridge !== "undefined" && bridge) ? bridge : null)
    readonly property bool valid: shape !== null && shape !== undefined
    // Live highlight from the bridge selection (no full scene rebuild on hover/select).
    readonly property bool partHighlighted: partUid >= 0 && _bk !== null
        && (Number(_bk.selectedUid) === partUid || Number(_bk.hoveredUid) === partUid)
    readonly property bool isMesh: valid && shape.k === "mesh"
    readonly property bool isGLB: isMesh && shape.url !== undefined && shape.url !== ""
    readonly property var meshGeometry: (isMesh && !isGLB && shape.gid !== undefined && shape.gid !== "")
        ? ((typeof meshLab !== "undefined" && meshLab) ? meshLab.geometry(String(shape.gid)) : null)
        : null
    readonly property string primName: !valid ? "#Cube" : (shape.k === "cyl" ? "#Cylinder" : shape.k === "cone" ? "#Cone" : shape.k === "sphere" ? "#Sphere" : shape.k === "rect" ? "#Rectangle" : "#Cube")
    readonly property bool unlit: valid && shape.u === 1
    readonly property bool doubleSided: valid && shape.nc === 1
    readonly property bool noShadow: valid && (shape.ns === 1 || unlit)
    readonly property real baseOpacity: valid ? (shape.a === undefined ? 1.0 : Number(shape.a)) : 1.0
    readonly property real smokeGate: (valid && shape.sm === 1 && _bk && _bk.smokeOpacity !== undefined) ? Number(_bk.smokeOpacity) : 1.0
    readonly property real finalOpacity: Math.max(0, Math.min(1, baseOpacity * smokeGate * opacityScale))
    readonly property bool highlightOn: !(_bk && _bk.layerHighlight === false)

    visible: valid && (isMesh || primName !== "") && finalOpacity > 0.012
    position: valid ? Qt.vector3d(shape.p[0], shape.p[1], shape.p[2]) : Qt.vector3d(0, 0, 0)
    eulerRotation: valid ? Qt.vector3d(shape.r[0], shape.r[1], shape.r[2]) : Qt.vector3d(0, 0, 0)
    scale: valid ? (root.isMesh ? Qt.vector3d(1, 1, 1) : Qt.vector3d(shape.s[0] / 100.0, shape.s[1] / 100.0, shape.s[2] / 100.0)) : Qt.vector3d(0.001, 0.001, 0.001)

    // Built-in primitives are 100 units large; v4 continuous meshes already carry real
    // metre coordinates and are supplied by meshLab.geometry(gid) (no GLB dependency).
    Model {
        source: root.isMesh ? (root.isGLB ? root.shape.url : "") : root.primName
        geometry: (root.isMesh && !root.isGLB) ? root.meshGeometry : null
        visible: root.isMesh ? (root.isGLB || root.meshGeometry !== null) : true
        position: !root.isMesh && root.primName === "#Cone" ? Qt.vector3d(0, -50, 0) : Qt.vector3d(0, 0, 0)
        castsShadows: root.castShadow && !root.noShadow
        receivesShadows: root.receiveShadow && !root.unlit
        materials: root.unlit ? glowSurface : surface
    }

    PrincipledMaterial {
        id: surface
        baseColor: root.valid ? ((!root.highlightOn && root.shape.c0 !== undefined) ? root.shape.c0
            : (root.partHighlighted ? (root.shape.ch !== undefined ? root.shape.ch : root.shape.c) : root.shape.c)) : "#FFFFFF"
        metalness: root.valid ? (root.shape.m === undefined ? 0.0 : root.shape.m) : 0.0
        roughness: root.valid ? (root.shape.ro === undefined ? 0.5 : root.shape.ro) : 0.5
        emissiveFactor: root.valid && root.shape.e > 0 ? Qt.vector3d(root.shape.e, root.shape.e, root.shape.e) : Qt.vector3d(0, 0, 0)
        opacity: root.finalOpacity
        alphaMode: root.finalOpacity < 0.999 ? PrincipledMaterial.Blend : PrincipledMaterial.Opaque
        cullMode: root.doubleSided ? Material.NoCulling : Material.BackFaceCulling
        depthDrawMode: root.finalOpacity < 0.999 ? Material.NeverDepthDraw : Material.OpaqueOnlyDepthDraw
    }

    PrincipledMaterial {
        id: glowSurface
        lighting: PrincipledMaterial.NoLighting
        blendMode: PrincipledMaterial.SourceOver
        cullMode: Material.NoCulling
        depthDrawMode: Material.NeverDepthDraw
        baseColor: root.valid ? ((!root.highlightOn && root.shape.c0 !== undefined) ? root.shape.c0
            : (root.partHighlighted ? (root.shape.ch !== undefined ? root.shape.ch : root.shape.c) : root.shape.c)) : "#FFFFFF"
        opacity: root.finalOpacity
        alphaMode: PrincipledMaterial.Blend
    }
}