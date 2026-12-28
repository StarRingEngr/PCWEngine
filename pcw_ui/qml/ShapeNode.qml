import QtQuick
import QtQuick3D
import "."

// One parametric presentation primitive (from pcw_ui/render/primitives.py).
// Built-in Qt Quick 3D primitives are 100 units large; extents are given in metres.
Node {
    id: root
    property var shape: null
    property Material materialOverride: null
    property bool castShadow: true
    property bool receiveShadow: true
    property int glow: 0   // 0 normal, 1 unlit additive (flame/glow sprites)

    readonly property bool valid: shape !== null && shape !== undefined
    readonly property string primName: !valid ? "#Cube" : (shape.k === "cyl" ? "#Cylinder" : shape.k === "cone" ? "#Cone" : shape.k === "sphere" ? "#Sphere" : shape.k === "rect" ? "#Rectangle" : "#Cube")
    readonly property bool hasTexture: valid && shape.t !== "" && shape.t !== undefined

    visible: valid
    position: valid ? Qt.vector3d(shape.p[0], shape.p[1], shape.p[2]) : Qt.vector3d(0, 0, 0)
    eulerRotation: valid ? Qt.vector3d(shape.r[0], shape.r[1], shape.r[2]) : Qt.vector3d(0, 0, 0)
    scale: valid ? Qt.vector3d(shape.s[0] / 100.0, shape.s[1] / 100.0, shape.s[2] / 100.0) : Qt.vector3d(0.001, 0.001, 0.001)

    Model {
        source: root.primName
        castsShadows: root.castShadow
        receivesShadows: root.receiveShadow
        materials: root.materialOverride !== null ? root.materialOverride : surface
    }

    PrincipledMaterial {
        id: surface
        baseColor: root.valid ? root.shape.c : "#FFFFFF"
        metalness: root.valid ? root.shape.m : 0.0
        roughness: root.valid ? root.shape.ro : 0.5
        emissiveFactor: root.valid && root.shape.e > 0 ? Qt.vector3d(root.shape.e, root.shape.e, root.shape.e) : Qt.vector3d(0, 0, 0)
        baseColorMap: root.hasTexture ? tex : null
        Texture {
            id: tex
            // placeholder keeps the Texture valid while unused (avoids empty-source warnings)
            source: root.hasTexture ? assetBase + "textures/" + root.shape.t : assetBase + "textures/glow.png"
            scaleU: root.valid && root.shape.ts ? root.shape.ts[0] : 1.0
            scaleV: root.valid && root.shape.ts ? root.shape.ts[1] : 1.0
            generateMipmaps: true
        }
    }
}