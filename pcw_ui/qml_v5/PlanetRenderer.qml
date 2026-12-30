import QtQuick
import "../qml"

// PCWEngine v5 shared procedural PlanetRenderer + LOD.
// One component draws the globe / horizon for both ship view (compact context, LOD by altitude)
// and planet view (full screen + core trajectory overlay). No orbit computation here.
Item {
    id: root
    property string mode: "planet"           // "planet" | "ship"
    property var payload: ({})
    property string lod: "low"               // "low" | "high" | "space" (from backend, altitude based)
    property var backendRef: null
    signal repaintRequested()

    function requestPaint() { cv.requestPaint() }
    function _hash(i) { var x = Math.sin(i * 127.1 + 311.7) * 43758.5453; return x - Math.floor(x) }

    Canvas {
        id: cv
        anchors.fill: parent
        antialiasing: true
        renderStrategy: Canvas.Cooperative
        onPaint: {
            var ctx = getContext("2d")
            ctx.reset()
            var w = width, h = height
            var planetMode = root.mode === "planet"
            var p = root.payload || {}
            var lod = String(root.lod || p.lod || "low")
            if (planetMode) {
                ctx.fillStyle = "#03070D"
                ctx.fillRect(0, 0, w, h)
                // stars (deterministic, static)
                for (var s = 0; s < 110; s++) {
                    var sx = root._hash(s * 3.1) * w
                    var sy = root._hash(s * 7.7 + 1.0) * h
                    var sr = (s % 9 === 0) ? 1.5 : 0.85
                    ctx.fillStyle = s % 9 === 0 ? "#FFE0B0" : (s % 4 === 0 ? "#B9D5FF" : "#E7EFFF")
                    ctx.fillRect(sx, sy, sr, sr)
                }
            }
            // Planet geometry
            var cx = w * 0.5, cy = h * 0.5, R = Math.min(w, h) * (planetMode ? 0.25 : 0.20)
            if (!planetMode) {
                if (lod === "l0" || lod === "l1" || lod === "low") {
                    cx = w * 0.5; cy = h * (lod === "l0" ? 1.18 : 1.32) + R * 0.55
                    R = Math.max(w, h) * (lod === "l0" ? 0.98 : 0.88)
                } else if (lod === "l2" || lod === "high") {
                    cx = w * 0.5; cy = h * 0.80; R = Math.min(w, h) * 0.48
                } else {
                    cx = w * 0.72; cy = h * 0.34; R = Math.min(w, h) * 0.22
                    for (var st = 0; st < 26; st++) {
                        ctx.fillStyle = "#DCE8FF"
                        ctx.fillRect(root._hash(st * 2.2) * w, root._hash(st * 5.1) * h, 1.2, 1.2)
                    }
                }
            }
            // atmosphere halo
            ctx.save()
            var halo = ctx.createRadialGradient(cx, cy, R * 0.90, cx, cy, R * 1.18)
            halo.addColorStop(0.0, "rgba(90,180,255,0.00)")
            halo.addColorStop(0.55, "rgba(90,180,255,0.34)")
            halo.addColorStop(1.0, "rgba(90,180,255,0.00)")
            ctx.fillStyle = halo
            ctx.beginPath(); ctx.arc(cx, cy, R * 1.18, 0, Math.PI * 2.0); ctx.fill()
            ctx.restore()
            // globe body with day/night shading
            ctx.save()
            ctx.beginPath(); ctx.arc(cx, cy, R, 0, Math.PI * 2.0); ctx.clip()
            var ocean = ctx.createRadialGradient(cx - R * 0.34, cy - R * 0.38, R * 0.08, cx, cy, R * 1.12)
            ocean.addColorStop(0.0, "#4A9BD8")
            ocean.addColorStop(0.45, "#1D5C93")
            ocean.addColorStop(1.0, "#07192E")
            ctx.fillStyle = ocean
            ctx.fillRect(cx - R, cy - R, R * 2, R * 2)
            // deterministic procedural continents (no external image dependency)
            for (var k = 0; k < 34; k++) {
                var a = root._hash(k * 2.7) * Math.PI * 2.0
                var rr = root._hash(k * 4.3 + 0.7) * R * 0.78
                var px = cx + Math.cos(a) * rr
                var py = cy + Math.sin(a) * rr * 0.78
                var landW = R * (0.10 + root._hash(k * 9.1) * 0.16)
                var landH = R * (0.06 + root._hash(k * 5.9 + 2.0) * 0.13)
                var land = root._hash(k * 11.3)
                ctx.fillStyle = land > 0.72 ? "#A08B59" : (land > 0.34 ? "#3C8B52" : "#2F7448")
                ctx.beginPath(); ctx.ellipse(px, py, landW, landH, a * 0.7, 0, Math.PI * 2.0); ctx.fill()
            }
            // polar ice caps
            ctx.fillStyle = "rgba(225,238,248,0.86)"
            ctx.beginPath(); ctx.ellipse(cx, cy - R * 0.98, R * 0.46, R * 0.13, 0, 0, Math.PI * 2.0); ctx.fill()
            ctx.beginPath(); ctx.ellipse(cx, cy + R * 0.98, R * 0.42, R * 0.12, 0, 0, Math.PI * 2.0); ctx.fill()
            // clouds
            ctx.fillStyle = "rgba(240,247,255,0.26)"
            for (var c2 = 0; c2 < 14; c2++) {
                var ca = root._hash(c2 * 6.3 + 3.4) * Math.PI * 2.0
                var cr2 = root._hash(c2 * 8.9 + 1.9) * R * 0.72
                ctx.beginPath()
                ctx.ellipse(cx + Math.cos(ca) * cr2, cy + Math.sin(ca) * cr2 * 0.7, R * 0.24, R * 0.06, ca, 0, Math.PI * 2.0)
                ctx.fill()
            }
            // terminator: night side + soft limb
            var shade = ctx.createLinearGradient(cx - R, cy - R * 0.4, cx + R, cy + R * 0.5)
            shade.addColorStop(0.0, "rgba(255,255,255,0.06)")
            shade.addColorStop(0.45, "rgba(0,0,0,0.0)")
            shade.addColorStop(0.72, "rgba(0,5,14,0.58)")
            shade.addColorStop(1.0, "rgba(0,3,10,0.88)")
            ctx.fillStyle = shade
            ctx.fillRect(cx - R, cy - R, R * 2, R * 2)
            ctx.restore()
            // bright limb line
            ctx.strokeStyle = "rgba(126,206,255,0.72)"
            ctx.lineWidth = Math.max(1.0, R * 0.012)
            ctx.beginPath(); ctx.arc(cx, cy, R, 0, Math.PI * 2.0); ctx.stroke()

            if (planetMode) {
                if (p.trajectoryMode === "low_local" && p.inset && p.inset.w) {
                    var ins = p.inset
                    ctx.fillStyle = "rgba(6,12,19,0.88)"
                    ctx.fillRect(Number(ins.x), Number(ins.y), Number(ins.w), Number(ins.h))
                    ctx.strokeStyle = "#3A6E8C"; ctx.lineWidth = 1
                    ctx.strokeRect(Number(ins.x), Number(ins.y), Number(ins.w), Number(ins.h))
                    ctx.fillStyle = "#7CFFF2"; ctx.font = Theme.canvasFont(9, true)
                    ctx.fillText("低空局部放大 · 高度夸张 ×" + String(p.heightExaggeration || 1) + "（非真实比例）", Number(ins.x) + 8, Number(ins.y) + 17)
                } else if (p.ready === true && p.trajectoryRows && p.trajectoryRows.length === 0) {
                    ctx.fillStyle = "#9DB0C6"; ctx.font = Theme.canvasFont(9, true)
                    ctx.fillText("trajectory 无数据", 14, 72)
                }
                if (p.ready === true) {
                    function drawLines(lines, color, width, dash) {
                        if (!lines) return
                        ctx.strokeStyle = color; ctx.lineWidth = width; ctx.setLineDash(dash || [])
                        for (var i = 0; i < lines.length; i++) {
                            var ln = lines[i]
                            if (!ln || ln.length < 2) continue
                            ctx.beginPath(); ctx.moveTo(ln[0][0], ln[0][1])
                            for (var j = 1; j < ln.length; j++) ctx.lineTo(ln[j][0], ln[j][1])
                            ctx.stroke()
                        }
                        ctx.setLineDash([])
                    }
                    drawLines(p.predictedLines, "rgba(255,154,61,0.92)", 1.8, [6, 4])
                    drawLines(p.historyLines, "rgba(56,182,255,0.96)", 2.1, [])
                }
                var labels = p.labels || []
                for (var li = 0; li < labels.length; li++) {
                    var lb = labels[li]
                    ctx.fillStyle = "rgba(8,13,19,0.88)"
                    ctx.fillRect(Number(lb.x) - 4, Number(lb.y) - 11, Math.min(340, 8 + String(lb.text).length * 7.2), 16)
                    ctx.strokeStyle = lb.key === "launch" ? "#3ED39B" : "#7CFFF2"
                    ctx.lineWidth = 1; ctx.strokeRect(Number(lb.x) - 4, Number(lb.y) - 11, Math.min(340, 8 + String(lb.text).length * 7.2), 16)
                    ctx.fillStyle = lb.key === "launch" ? "#3ED39B" : "#DFFBF7"
                    ctx.font = Theme.canvasFont(10, true)
                    ctx.fillText(String(lb.text), Number(lb.x), Number(lb.y))
                }
                if (p.marker && p.marker.length === 2) {
                    var mx = Number(p.marker[0]), my = Number(p.marker[1])
                    ctx.strokeStyle = "#7CFFF2"; ctx.lineWidth = 1.8
                    ctx.beginPath()
                    ctx.moveTo(mx, my - 9); ctx.lineTo(mx + 9, my); ctx.lineTo(mx, my + 9); ctx.lineTo(mx - 9, my); ctx.closePath()
                    ctx.stroke()
                }
                if (p.launch && p.launch.length === 2) {
                    var lx = Number(p.launch[0]), ly = Number(p.launch[1])
                    ctx.strokeStyle = "#3ED39B"; ctx.lineWidth = 1.4
                    ctx.strokeRect(lx - 5, ly - 5, 10, 10)
                }
            } else {
                // LOD badge text (explicit altitude exaggeration / local zoom when low)
                ctx.fillStyle = "rgba(8,13,19,0.78)"
                ctx.fillRect(6, 6, Math.min(w - 12, 176), 16)
                ctx.fillStyle = "#9DB0C6"
                ctx.font = Theme.canvasFont(9, true)
                ctx.fillText(root.mode === "ship" ? ("星球 LOD · " + lod + (lod === "l0" ? "（地面/发射场）" : (lod === "l1" ? "（低空/地平线）" : (lod === "l2" ? "（中高空/曲率）" : "（太空/完整星球）")))) : "", 11, 18)
            }
        }
        onWidthChanged: requestPaint()
        onHeightChanged: requestPaint()
        Component.onCompleted: requestPaint()
        Connections {
            target: root
            function onRepaintRequested() { cv.requestPaint() }
            function onLodChanged() { cv.requestPaint() }
            function onModeChanged() { cv.requestPaint() }
            function onPayloadChanged() { cv.requestPaint() }
        }
    }
}