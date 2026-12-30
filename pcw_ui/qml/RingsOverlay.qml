import QtQuick
import "."

// v3 attitude gizmo overlay: orange heading ring (horizontal 3D circle) + blue elevation ring
// (true vertical 3D circle in the heading plane; NOT a billboard — it rotates with azimuth).
// All projected geometry is computed in Python (render/attitude_gizmo.py) with the same camera
// as the 3D scene.  The canvas only repaints when the ring payload / size actually changes and
// uses the default cooperative renderer (no Canvas.Immediate, no timers, no pulse animations).
Item {
    id: root
    anchors.fill: parent
    property var sceneBridge: null
    readonly property var _bk: sceneBridge ? sceneBridge : ((typeof bridge !== "undefined" && bridge) ? bridge : null)
    visible: _bk ? (_bk.layerRings !== false) : true
    property string hoverRing: ""
    property string dragRing: ""

    property var ringData: ({ "visible": false, "alpha": 0, "orange": [], "blue": [], "blueBack": [] })
    property string _lastRaw: ""

    function refresh() {
        var s = root._bk ? root._bk.ringJson : ""
        if (s === root._lastRaw)
            return
        root._lastRaw = s
        if (!s || s === "{}") {
            root.ringData = ({ "visible": false, "alpha": 0, "orange": [], "blue": [], "blueBack": [] })
            return
        }
        try { root.ringData = JSON.parse(s) } catch (e) { root.ringData = ({ "visible": false, "alpha": 0, "orange": [], "blue": [], "blueBack": [] }) }
    }

    Connections {
        target: root._bk
        function onFxChanged() { root.refresh() }
    }
    Component.onCompleted: refresh()
    onRingDataChanged: canvas.requestPaint()
    onHoverRingChanged: canvas.requestPaint()
    onDragRingChanged: canvas.requestPaint()
    onWidthChanged: canvas.requestPaint()
    onHeightChanged: canvas.requestPaint()

    readonly property var ring: ringData
    readonly property bool shown: ringData.visible === true && Number(ringData.alpha) > 0.02
    readonly property real alpha: Number(ringData.alpha || 0)
    readonly property string hover: hoverRing
    readonly property string drag: dragRing

    Canvas {
        id: canvas
        anchors.fill: parent
        visible: root.shown
        antialiasing: true

        function poly(ctx, pts, close) {
            if (!pts || pts.length < 4) return
            ctx.beginPath()
            ctx.moveTo(pts[0], pts[1])
            for (var i = 2; i < pts.length - 1; i += 2) ctx.lineTo(pts[i], pts[i + 1])
            if (close) ctx.closePath()
            ctx.stroke()
        }

        onPaint: {
            var ctx = getContext("2d")
            ctx.reset()
            if (!root.shown) return
            var r = root.ring
            var a = root.alpha
            var hoverO = (root.hover === "orange" || root.drag === "orange")
            var hoverB = (root.hover === "blue" || root.drag === "blue")
            ctx.lineJoin = "miter"
            ctx.lineCap = "butt"

            // ---- blue ring: back half (subtle, full 3D circle continuity) then front half
            if (r.blueBack && r.blueBack.length >= 4) {
                ctx.strokeStyle = "rgba(56,182,255," + (0.30 * a) + ")"
                ctx.lineWidth = 1.25
                poly(ctx, r.blueBack, false)
            }
            if (r.blue && r.blue.length >= 4) {
                ctx.strokeStyle = "rgba(56,182,255," + ((hoverB ? 0.28 : 0.16) * a) + ")"
                ctx.lineWidth = hoverB ? 9 : 6
                poly(ctx, r.blue, false)
                ctx.strokeStyle = "rgba(56,182,255," + ((hoverB ? 1.0 : 0.86) * a) + ")"
                ctx.lineWidth = hoverB ? 2.6 : 1.8
                poly(ctx, r.blue, false)
            }
            // ---- orange ring: orange horizontal 3D circle
            if (r.orange && r.orange.length >= 4) {
                ctx.strokeStyle = "rgba(255,154,61," + ((hoverO ? 0.28 : 0.16) * a) + ")"
                ctx.lineWidth = hoverO ? 9 : 6
                poly(ctx, r.orange, true)
                ctx.strokeStyle = "rgba(255,154,61," + ((hoverO ? 1.0 : 0.86) * a) + ")"
                ctx.lineWidth = hoverO ? 2.6 : 1.8
                poly(ctx, r.orange, true)
            }

            // ---- target arrow (centre → blue handle)
            if (r.arrow && r.arrow.length === 4) {
                var x0 = r.arrow[0], y0 = r.arrow[1], x1 = r.arrow[2], y1 = r.arrow[3]
                var ang = Math.atan2(y1 - y0, x1 - x0)
                ctx.strokeStyle = "rgba(124,255,242," + (0.92 * a) + ")"
                ctx.lineWidth = 2.0
                ctx.beginPath()
                ctx.moveTo(x0, y0)
                ctx.lineTo(x1, y1)
                ctx.stroke()
                var hl = 10
                ctx.beginPath()
                ctx.moveTo(x1, y1)
                ctx.lineTo(x1 - hl * Math.cos(ang - 0.42), y1 - hl * Math.sin(ang - 0.42))
                ctx.lineTo(x1 - hl * Math.cos(ang + 0.42), y1 - hl * Math.sin(ang + 0.42))
                ctx.closePath()
                ctx.fillStyle = "rgba(124,255,242," + (0.95 * a) + ")"
                ctx.fill()
            }
            // ---- current nose direction (dashed white)
            if (r.nose && r.nose.length === 4) {
                ctx.save()
                ctx.setLineDash([5, 5])
                ctx.strokeStyle = "rgba(255,255,255," + (0.55 * a) + ")"
                ctx.lineWidth = 1.2
                ctx.beginPath()
                ctx.moveTo(r.nose[0], r.nose[1])
                ctx.lineTo(r.nose[2], r.nose[3])
                ctx.stroke()
                ctx.restore()
            }
            // ---- handles (square knobs to match the rectilinear UI)
            if (r.oh && r.oh.length === 2) {
                var ox = r.oh[0], oy = r.oh[1]
                ctx.fillStyle = "rgba(255,154,61," + (0.22 * a) + ")"
                ctx.fillRect(ox - 13, oy - 13, 26, 26)
                ctx.fillStyle = "rgba(255,178,102," + (1.0 * a) + ")"
                ctx.strokeStyle = "rgba(255,255,255," + (0.92 * a) + ")"
                ctx.lineWidth = 1.4
                ctx.beginPath()
                ctx.moveTo(ox, oy - 8)
                ctx.lineTo(ox + 8, oy)
                ctx.lineTo(ox, oy + 8)
                ctx.lineTo(ox - 8, oy)
                ctx.closePath()
                ctx.fill()
                ctx.stroke()
            }
            if (r.bh && r.bh.length === 2) {
                var bx = r.bh[0], by = r.bh[1]
                ctx.fillStyle = "rgba(56,182,255," + (0.22 * a) + ")"
                ctx.fillRect(bx - 13, by - 13, 26, 26)
                ctx.fillStyle = "rgba(142,216,255," + (1.0 * a) + ")"
                ctx.strokeStyle = "rgba(255,255,255," + (0.92 * a) + ")"
                ctx.lineWidth = 1.4
                ctx.beginPath()
                ctx.arc(bx, by, 6.5, 0, Math.PI * 2)
                ctx.fill()
                ctx.stroke()
            }
            // ---- centre reticle (anchor point of the rings)
            if (r.cx !== undefined && r.r_px > 6) {
                var cx = r.cx, cy = r.cy
                ctx.strokeStyle = "rgba(255,255,255," + (0.42 * a) + ")"
                ctx.lineWidth = 1.0
                ctx.beginPath()
                ctx.moveTo(cx - 5, cy); ctx.lineTo(cx + 5, cy)
                ctx.moveTo(cx, cy - 5); ctx.lineTo(cx, cy + 5)
                ctx.stroke()
            }
        }
    }

    // square readout chip while hovering / dragging a ring
    Rectangle {
        visible: root.shown && (root.hover !== "" || root.drag !== "")
        width: label.implicitWidth + 18
        height: 24
        radius: 0
        color: Theme.inkFloat
        border.width: 1
        border.color: (root.drag === "orange" || (root.drag === "" && root.hover === "orange")) ? Theme.ringOrange : Theme.ringBlue
        x: Math.max(8, Math.min(root.width - width - 8, Number(root.ring.cx || 0) - width / 2))
        y: Math.max(60, Math.min(root.height - 100, Number(root.ring.cy || 0) + Number(root.ring.r_px || 0) + 12))
        Text {
            id: label
            anchors.centerIn: parent
            text: (root.drag === "orange" || (root.drag === "" && root.hover === "orange"))
                  ? ("橙环 · 方位 Az " + Number(root.ring.az || 0).toFixed(1) + "°")
                  : ("蓝环 · 仰角 El " + Number(root.ring.el || 0).toFixed(1) + "°")
            color: Theme.text
            font.family: Theme.fontNumeric
            font.pixelSize: 11
        }
    }
}