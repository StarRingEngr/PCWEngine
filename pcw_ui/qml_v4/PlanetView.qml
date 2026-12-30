import QtQuick
import QtQuick3D
import "../qml"

// PCWEngine v4 Planet view — Earth rendered from core trajectory query only.
// No orbit mechanics are computed here: trajectory points come from backend.trajectory
// and are drawn as position_eci_m / earth_radius_m projections.
Item {
    id: root
    anchors.fill: parent
    property var payload: backend.planetPayload || ({})

    View3D {
        id: view3d
        anchors.fill: parent
        renderMode: View3D.Offscreen

        environment: SceneEnvironment {
            backgroundMode: SceneEnvironment.Color
            clearColor: "#03070D"
            tonemapMode: SceneEnvironment.TonemapModeFilmic
            antialiasingMode: SceneEnvironment.MSAA
            antialiasingQuality: SceneEnvironment.High
        }

        PerspectiveCamera {
            position: backend.planetCameraPos.length === 3
                      ? Qt.vector3d(backend.planetCameraPos[0], backend.planetCameraPos[1], backend.planetCameraPos[2])
                      : Qt.vector3d(0, 1.2, 3.4)
            rotation: backend.planetCameraQuat.length === 4
                      ? Qt.quaternion(backend.planetCameraQuat[0], backend.planetCameraQuat[1], backend.planetCameraQuat[2], backend.planetCameraQuat[3])
                      : Qt.quaternion(1, 0, 0, 0)
            fieldOfView: 40
            clipNear: 0.02
            clipFar: 200
        }

        DirectionalLight {
            eulerRotation: Qt.vector3d(-35, -42, 0)
            brightness: 1.55
            color: "#FFF5E6"
            castsShadow: false
        }
        DirectionalLight {
            eulerRotation: Qt.vector3d(24, 138, 0)
            brightness: 0.20
            color: "#5D95E8"
            castsShadow: false
        }

        // Earth: radius 1.0 in display units (Qt #Sphere is diameter 100 units => scale 0.02)
        Model {
            source: "#Sphere"
            scale: Qt.vector3d(0.02, 0.02, 0.02)
            eulerRotation: Qt.vector3d(0, 140, 23.4)
            castsShadows: false
            receivesShadows: false
            materials: PrincipledMaterial {
                lighting: PrincipledMaterial.NoLighting
                baseColor: "#1B4B73"
                baseColorMap: Texture {
                    source: backend.earthTextureUrl
                    generateMipmaps: false
                    minFilter: Texture.Linear
                    magFilter: Texture.Linear
                }
                roughness: 0.9
                metalness: 0.0
            }
        }
        // atmosphere: transparent unlit shell, never writes depth (anti-flicker rule)
        Model {
            source: "#Sphere"
            scale: Qt.vector3d(0.0207, 0.0207, 0.0207)
            castsShadows: false
            receivesShadows: false
            materials: PrincipledMaterial {
                lighting: PrincipledMaterial.NoLighting
                blendMode: PrincipledMaterial.SourceOver
                cullMode: Material.NoCulling
                depthDrawMode: Material.NeverDepthDraw
                baseColor: "#5DB7FF"
                opacity: 0.15
                alphaMode: PrincipledMaterial.Blend
            }
        }
        // deterministic 3D starfield (static)
        Repeater3D {
            model: 84
            delegate: Model {
                property real th: (index * 137.508) * Math.PI / 180.0
                property real u: (index * 0.61803398875) % 1.0
                property real ph: Math.acos(1.0 - 2.0 * u)
                property real rr: 55.0 + (index % 7) * 1.8
                source: "#Sphere"
                position: Qt.vector3d(rr * Math.sin(ph) * Math.cos(th), rr * Math.cos(ph), rr * Math.sin(ph) * Math.sin(th))
                scale: Qt.vector3d((0.00062 + (index % 5) * 0.00022), (0.00062 + (index % 5) * 0.00022), (0.00062 + (index % 5) * 0.00022))
                castsShadows: false
                receivesShadows: false
                materials: PrincipledMaterial {
                    lighting: PrincipledMaterial.NoLighting
                    baseColor: index % 9 === 0 ? "#FFD9A8" : (index % 4 === 0 ? "#B9D5FF" : "#E8F0FF")
                    opacity: 0.85
                }
            }
        }
    }

    // trajectory / marker overlay — one Canvas repaint per payload change (no timers)
    Canvas {
        id: overlay
        anchors.fill: parent
        antialiasing: true
        onPaint: {
            var ctx = getContext("2d")
            ctx.reset()
            var p = root.payload || {}
            if (!p || p.ready !== true)
                return
            function drawLines(lines, color, width, dash) {
                if (!lines) return
                ctx.strokeStyle = color
                ctx.lineWidth = width
                ctx.setLineDash(dash || [])
                for (var i = 0; i < lines.length; i++) {
                    var ln = lines[i]
                    if (!ln || ln.length < 2) continue
                    ctx.beginPath()
                    ctx.moveTo(ln[0][0], ln[0][1])
                    for (var j = 1; j < ln.length; j++) ctx.lineTo(ln[j][0], ln[j][1])
                    ctx.stroke()
                }
                ctx.setLineDash([])
            }
            drawLines(p.predictedLines, "rgba(255,154,61,0.88)", 1.7, [6, 4])
            drawLines(p.historyLines, "rgba(56,182,255,0.95)", 2.0, [])

            if (p.launch && p.launch.length === 2) {
                var lx = p.launch[0], ly = p.launch[1]
                ctx.strokeStyle = "#3ED39B"; ctx.lineWidth = 1.6
                ctx.strokeRect(lx - 5, ly - 5, 10, 10)
                ctx.fillStyle = "#3ED39B"; ctx.font = Theme.canvasFont(11, true)
                ctx.fillText("发射点（history[0]）", lx + 10, ly + 4)
            }
            if (p.marker && p.marker.length === 2) {
                var mx = p.marker[0], my = p.marker[1]
                ctx.fillStyle = "rgba(124,255,242,0.20)"
                ctx.fillRect(mx - 11, my - 11, 22, 22)
                ctx.strokeStyle = "#7CFFF2"; ctx.lineWidth = 1.8
                ctx.beginPath()
                ctx.moveTo(mx, my - 9); ctx.lineTo(mx + 9, my); ctx.lineTo(mx, my + 9); ctx.lineTo(mx - 9, my); ctx.closePath()
                ctx.stroke()
                ctx.fillStyle = "#DFFBF7"; ctx.font = Theme.canvasFont(12, true)
                var alt = Number(p.markerAltitude || 0).toFixed(1)
                var spd = Number(p.markerSpeed || 0).toFixed(1)
                ctx.fillText("载具  ALT " + alt + " m  V " + spd + " m/s", mx + 14, my - 2)
            }
        }
        Connections {
            target: backend
            function onPlanetChanged() { overlay.requestPaint() }
        }
        onWidthChanged: requestPaint()
        onHeightChanged: requestPaint()
        Component.onCompleted: requestPaint()
    }

    // bottom legend strip (rectilinear)
    Rectangle {
        x: 14; y: parent.height - 78
        width: 520; height: 62
        color: Theme.inkFloat; border.width: 1; border.color: Theme.line; radius: 0
        Rectangle { width: 4; height: parent.height; color: Theme.accent }
        Text { x: 14; y: 7; text: "行星视图 · 地球 / ECI 归一化（position_eci_m ÷ earth_radius_m）"; color: Theme.text; font.family: Theme.fontNumeric; font.pixelSize: 11 }
        Row { x: 14; y: 27; spacing: 16
            Row { spacing: 6
                Rectangle { width: 22; height: 2; color: Theme.accent; anchors.verticalCenter: parent.verticalCenter }
                Text { text: "历史轨迹 history"; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 10 } }
            Row { spacing: 6
                Rectangle { width: 22; height: 2; color: Theme.prop; anchors.verticalCenter: parent.verticalCenter }
                Text { text: "预测轨迹 predicted"; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 10 } }
            Row { spacing: 6
                Rectangle { width: 8; height: 8; color: "transparent"; border.width: 1; border.color: "#7CFFF2"; anchors.verticalCenter: parent.verticalCenter }
                Text { text: "当前载具标记"; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 10 } }
        }
        Text { x: 14; y: 45; text: "左/右键拖拽环绕 · 滚轮缩放 · 双击或 F 复位 · 切回飞船视图恢复质心锁定相机"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 10 }
    }

    // trajectory unavailable notice
    Rectangle {
        visible: backend.trajectoryReady === false
        anchors.horizontalCenter: parent.horizontalCenter
        y: 76
        width: 440; height: 46
        color: Theme.inkFloat; border.width: 1; border.color: Theme.warning; radius: 0
        Rectangle { width: 4; height: parent.height; color: Theme.warning }
        Text { x: 14; anchors.verticalCenter: parent.verticalCenter; text: backend.trajectoryMessage; color: Theme.warning; font.family: Theme.fontFamily; font.pixelSize: 12 }
    }
}