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

    readonly property bool valid: shape !== null && shape !== undefined
    readonly property string primName: !valid ? "#Cube" : (shape.k === "cyl" ? "#Cylinder" : shape.k === "cone" ? "#Cone" : shape.k === "sphere" ? "#Sphere" : shape.k === "rect" ? "#Rectangle" : "#Cube")
    readonly property bool unlit: valid && shape.u === 1
    readonly property bool doubleSided: valid && shape.nc === 1
    readonly property bool noShadow: valid && (shape.ns === 1 || unlit)
    readonly property real baseOpacity: valid ? (shape.a === undefined ? 1.0 : Number(shape.a)) : 1.0
    readonly property real smokeGate: (valid && shape.sm === 1) ? bridge.smokeOpacity : 1.0
    readonly property real finalOpacity: Math.max(0, Math.min(1, baseOpacity * smokeGate * opacityScale))

    visible: valid && finalOpacity > 0.012
    position: valid ? Qt.vector3d(shape.p[0], shape.p[1], shape.p[2]) : Qt.vector3d(0, 0, 0)
    eulerRotation: valid ? Qt.vector3d(shape.r[0], shape.r[1], shape.r[2]) : Qt.vector3d(0, 0, 0)
    scale: valid ? Qt.vector3d(shape.s[0] / 100.0, shape.s[1] / 100.0, shape.s[2] / 100.0) : Qt.vector3d(0.001, 0.001, 0.001)

    // Qt's built-in #Cone is anchored at its BASE (apex at +100 units), while primitives
    // describe every shape around its centre.  Shift the mesh down by half its unscaled
    // height so the centre lands on `position`.
    Model {
        source: root.primName
        position: root.primName === "#Cone" ? Qt.vector3d(0, -50, 0) : Qt.vector3d(0, 0, 0)
        castsShadows: root.castShadow && !root.noShadow
        receivesShadows: root.receiveShadow && !root.unlit
        materials: root.unlit ? glowSurface : surface
    }

    PrincipledMaterial {
        id: surface
        baseColor: root.valid ? ((typeof bridge !== "undefined" && bridge && bridge.layerHighlight === false && root.shape.c0 !== undefined) ? root.shape.c0 : root.shape.c) : "#FFFFFF"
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
        baseColor: root.valid ? ((typeof bridge !== "undefined" && bridge && bridge.layerHighlight === false && root.shape.c0 !== undefined) ? root.shape.c0 : root.shape.c) : "#FFFFFF"
        opacity: root.finalOpacity
        alphaMode: PrincipledMaterial.Blend
    }
}