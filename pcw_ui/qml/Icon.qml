import QtQuick
import "."

// Procedural line icons (Canvas), no emoji / icon-font dependency.  Normalised 0..1 paths.
Item {
    id: root
    property string name: "unknown"
    property color color: Theme.text
    property real size: 20
    property real strokeWidth: Math.max(1.5, size * 0.088)
    implicitWidth: size
    implicitHeight: size

    onNameChanged: canvas.requestPaint()
    onColorChanged: canvas.requestPaint()
    onSizeChanged: canvas.requestPaint()

    Canvas {
        id: canvas
        anchors.fill: parent
        antialiasing: true
        renderStrategy: Canvas.Cooperative
        onPaint: {
            var ctx = getContext("2d")
            ctx.clearRect(0, 0, width, height)
            if (width <= 0 || height <= 0)
                return
            root.drawIcon(ctx, root.name, Math.min(width, height), root.color, root.strokeWidth)
        }
    }

    function drawIcon(ctx, n, S, col, lw) {
        ctx.save()
        ctx.scale(S / 100, S / 100)
        ctx.strokeStyle = col
        ctx.fillStyle = col
        ctx.lineWidth = lw * 100 / S
        ctx.lineCap = "round"
        ctx.lineJoin = "round"

        function poly(pts, close) {
            ctx.beginPath()
            for (var i = 0; i < pts.length; i++) {
                if (i === 0) ctx.moveTo(pts[i][0] * 100, pts[i][1] * 100)
                else ctx.lineTo(pts[i][0] * 100, pts[i][1] * 100)
            }
            if (close) ctx.closePath()
            ctx.stroke()
        }
        function dot(x, y, r) {
            ctx.beginPath()
            ctx.arc(x * 100, y * 100, r * 100, 0, Math.PI * 2)
            ctx.fill()
        }
        function circle(x, y, r, fill) {
            ctx.beginPath()
            ctx.arc(x * 100, y * 100, r * 100, 0, Math.PI * 2)
            if (fill) ctx.fill()
            else ctx.stroke()
        }
        function arc(x, y, r, a0, a1) {
            ctx.beginPath()
            ctx.arc(x * 100, y * 100, r * 100, a0 * Math.PI, a1 * Math.PI)
            ctx.stroke()
        }
        function rrect(x, y, w, h, r, fill) {
            var X = x * 100, Y = y * 100, W = w * 100, H = h * 100, R = r * 100
            ctx.beginPath()
            ctx.moveTo(X + R, Y)
            ctx.lineTo(X + W - R, Y)
            ctx.quadraticCurveTo(X + W, Y, X + W, Y + R)
            ctx.lineTo(X + W, Y + H - R)
            ctx.quadraticCurveTo(X + W, Y + H, X + W - R, Y + H)
            ctx.lineTo(X + R, Y + H)
            ctx.quadraticCurveTo(X, Y + H, X, Y + H - R)
            ctx.lineTo(X, Y + R)
            ctx.quadraticCurveTo(X, Y, X + R, Y)
            ctx.closePath()
            if (fill) ctx.fill()
            else ctx.stroke()
        }

        switch (n) {
        case "logo": {
            poly([[0.50, 0.06], [0.88, 0.28], [0.88, 0.72], [0.50, 0.94], [0.12, 0.72], [0.12, 0.28]], true)
            // rising chevron + orbit dot
            poly([[0.30, 0.58], [0.50, 0.34], [0.70, 0.58]])
            poly([[0.36, 0.72], [0.50, 0.56], [0.64, 0.72]])
            dot(0.50, 0.20, 0.045)
            break
        }
        case "folder": {
            poly([[0.10, 0.78], [0.10, 0.28], [0.40, 0.28], [0.48, 0.38], [0.90, 0.38], [0.90, 0.78]], true)
            break
        }
        case "import": {
            poly([[0.12, 0.60], [0.12, 0.86], [0.88, 0.86], [0.88, 0.60]])
            poly([[0.50, 0.64], [0.50, 0.14]])
            poly([[0.32, 0.32], [0.50, 0.14], [0.68, 0.32]])
            break
        }
        case "reset": {
            arc(0.5, 0.52, 0.30, -0.15, 1.45)
            poly([[0.72, 0.24], [0.80, 0.44], [0.60, 0.44]])
            break
        }
        case "viewReset": {
            circle(0.5, 0.5, 0.24, false)
            circle(0.5, 0.5, 0.075, true)
            poly([[0.50, 0.10], [0.50, 0.24]])
            poly([[0.50, 0.76], [0.50, 0.90]])
            poly([[0.10, 0.50], [0.24, 0.50]])
            poly([[0.76, 0.50], [0.90, 0.50]])
            break
        }
        case "follow": {
            circle(0.5, 0.5, 0.20, false)
            circle(0.5, 0.5, 0.055, true)
            arc(0.5, 0.5, 0.34, 0.10, 0.40)
            arc(0.5, 0.5, 0.34, 1.10, 1.40)
            arc(0.5, 0.5, 0.34, 0.60, 0.90)
            arc(0.5, 0.5, 0.34, 1.60, 1.90)
            break
        }
        case "pause": {
            rrect(0.28, 0.22, 0.14, 0.56, 0.04, true)
            rrect(0.58, 0.22, 0.14, 0.56, 0.04, true)
            break
        }
        case "play": {
            ctx.beginPath()
            ctx.moveTo(32, 22)
            ctx.lineTo(78, 50)
            ctx.lineTo(32, 78)
            ctx.closePath()
            ctx.fill()
            break
        }
        case "help": {
            arc(0.5, 0.52, 0.38, 0, 2)
            poly([[0.36, 0.42], [0.44, 0.32], [0.58, 0.32], [0.64, 0.42], [0.56, 0.54], [0.50, 0.60], [0.50, 0.68]])
            dot(0.5, 0.80, 0.052)
            break
        }
        case "close": {
            poly([[0.22, 0.22], [0.78, 0.78]])
            poly([[0.78, 0.22], [0.22, 0.78]])
            break
        }
        case "more": {
            dot(0.22, 0.5, 0.07)
            dot(0.5, 0.5, 0.07)
            dot(0.78, 0.5, 0.07)
            break
        }
        case "chevron": {
            poly([[0.24, 0.38], [0.5, 0.64], [0.76, 0.38]])
            break
        }
        case "chevronRight": {
            poly([[0.38, 0.24], [0.64, 0.5], [0.38, 0.76]])
            break
        }
        case "flame": {
            ctx.beginPath()
            ctx.moveTo(50, 8)
            ctx.bezierCurveTo(62, 26, 80, 40, 78, 62)
            ctx.bezierCurveTo(76, 80, 64, 90, 50, 90)
            ctx.bezierCurveTo(36, 90, 24, 80, 22, 62)
            ctx.bezierCurveTo(20, 46, 32, 38, 38, 22)
            ctx.bezierCurveTo(42, 32, 46, 34, 50, 8)
            ctx.closePath()
            ctx.fill()
            ctx.fillStyle = "rgba(0,0,0,0.28)"
            ctx.beginPath()
            ctx.moveTo(50, 46)
            ctx.bezierCurveTo(58, 56, 64, 64, 62, 74)
            ctx.bezierCurveTo(60, 82, 56, 86, 50, 86)
            ctx.bezierCurveTo(44, 86, 40, 82, 38, 74)
            ctx.bezierCurveTo(36, 64, 42, 56, 50, 46)
            ctx.closePath()
            ctx.fill()
            break
        }
        case "power": {
            arc(0.5, 0.54, 0.32, -0.82, 0.82)
            poly([[0.5, 0.12], [0.5, 0.48]])
            break
        }
        case "check": {
            poly([[0.18, 0.54], [0.42, 0.76], [0.84, 0.26]])
            break
        }
        case "warning": {
            poly([[0.5, 0.10], [0.92, 0.84], [0.08, 0.84]], true)
            poly([[0.5, 0.36], [0.5, 0.58]])
            dot(0.5, 0.71, 0.055)
            break
        }
        case "info": {
            circle(0.5, 0.5, 0.38, false)
            dot(0.5, 0.30, 0.055)
            poly([[0.5, 0.44], [0.5, 0.70]])
            break
        }
        case "clock": {
            circle(0.5, 0.5, 0.38, false)
            poly([[0.5, 0.28], [0.5, 0.52], [0.68, 0.62]])
            break
        }
        case "command": {
            ctx.beginPath()
            ctx.moveTo(50, 10)
            ctx.bezierCurveTo(66, 24, 76, 44, 78, 64)
            ctx.lineTo(22, 64)
            ctx.bezierCurveTo(24, 44, 34, 24, 50, 10)
            ctx.closePath()
            ctx.stroke()
            poly([[0.14, 0.76], [0.86, 0.76]])
            poly([[0.30, 0.88], [0.70, 0.88]])
            break
        }
        case "tank": {
            rrect(0.28, 0.08, 0.44, 0.84, 0.20, false)
            poly([[0.30, 0.36], [0.70, 0.36]])
            poly([[0.30, 0.64], [0.70, 0.64]])
            break
        }
        case "engine": {
            poly([[0.36, 0.12], [0.64, 0.12]])
            poly([[0.40, 0.12], [0.40, 0.36], [0.24, 0.62], [0.18, 0.86], [0.82, 0.86], [0.76, 0.62], [0.60, 0.36], [0.60, 0.12]])
            break
        }
        case "parachute": {
            arc(0.5, 0.46, 0.36, 1.0, 2.0)
            poly([[0.14, 0.46], [0.5, 0.90], [0.86, 0.46]])
            poly([[0.32, 0.46], [0.5, 0.90]])
            poly([[0.68, 0.46], [0.5, 0.90]])
            break
        }
        case "crew": {
            circle(0.5, 0.32, 0.15, false)
            arc(0.5, 0.88, 0.34, 1.08, 1.92)
            break
        }
        case "structure": {
            poly([[0.24, 0.12], [0.24, 0.88]])
            poly([[0.76, 0.12], [0.76, 0.88]])
            poly([[0.24, 0.14], [0.76, 0.40], [0.24, 0.66], [0.76, 0.88]])
            break
        }
        case "unknown":
        case "cube": {
            poly([[0.50, 0.10], [0.86, 0.30], [0.86, 0.70], [0.50, 0.90], [0.14, 0.70], [0.14, 0.30]], true)
            poly([[0.14, 0.30], [0.50, 0.50], [0.86, 0.30]])
            poly([[0.50, 0.50], [0.50, 0.90]])
            break
        }
        case "mass": {
            poly([[0.26, 0.34], [0.74, 0.34], [0.86, 0.86], [0.14, 0.86]], true)
            arc(0.5, 0.34, 0.16, 1.0, 2.0)
            break
        }
        case "drop": {
            ctx.beginPath()
            ctx.moveTo(50, 8)
            ctx.bezierCurveTo(70, 36, 78, 50, 78, 62)
            ctx.bezierCurveTo(78, 78, 66, 90, 50, 90)
            ctx.bezierCurveTo(34, 90, 22, 78, 22, 62)
            ctx.bezierCurveTo(22, 50, 30, 36, 50, 8)
            ctx.closePath()
            ctx.stroke()
            break
        }
        case "gauge": {
            arc(0.5, 0.60, 0.36, 1.0, 2.0)
            poly([[0.5, 0.60], [0.66, 0.40]])
            dot(0.5, 0.60, 0.06)
            break
        }
        case "speed": {
            poly([[0.24, 0.24], [0.50, 0.50], [0.24, 0.76]])
            poly([[0.52, 0.24], [0.78, 0.50], [0.52, 0.76]])
            break
        }
        case "layers": {
            poly([[0.50, 0.14], [0.88, 0.36], [0.50, 0.56], [0.12, 0.36]], true)
            poly([[0.12, 0.56], [0.50, 0.76], [0.88, 0.56]])
            poly([[0.12, 0.74], [0.50, 0.92], [0.88, 0.74]])
            break
        }
        case "zoom": {
            circle(0.44, 0.44, 0.26, false)
            poly([[0.64, 0.64], [0.88, 0.88]])
            poly([[0.44, 0.32], [0.44, 0.56]])
            poly([[0.32, 0.44], [0.56, 0.44]])
            break
        }
        case "orbit": {
            ctx.beginPath()
            ctx.ellipse(24, 34, 52, 20, 0, 0, Math.PI * 2)
            ctx.stroke()
            dot(0.50, 0.46, 0.085)
            poly([[0.80, 0.26], [0.88, 0.36], [0.76, 0.40]])
            break
        }
        case "ext": {
            poly([[0.14, 0.50], [0.14, 0.86], [0.50, 0.86]])
            poly([[0.46, 0.54], [0.88, 0.12]])
            poly([[0.58, 0.12], [0.88, 0.12], [0.88, 0.42]])
            break
        }
        case "edit": {
            poly([[0.18, 0.82], [0.24, 0.62], [0.66, 0.20], [0.80, 0.34], [0.38, 0.76]], true)
            break
        }
        case "list": {
            poly([[0.36, 0.24], [0.88, 0.24]])
            poly([[0.36, 0.50], [0.88, 0.50]])
            poly([[0.36, 0.76], [0.88, 0.76]])
            dot(0.18, 0.24, 0.055); dot(0.18, 0.50, 0.055); dot(0.18, 0.76, 0.055)
            break
        }
        case "bolt": {
            poly([[0.56, 0.08], [0.24, 0.54], [0.48, 0.54], [0.42, 0.92], [0.76, 0.44], [0.52, 0.44]], true)
            break
        }
        default: {
            circle(0.5, 0.5, 0.34, false)
            dot(0.5, 0.5, 0.06)
        }
        }
        ctx.restore()
    }
}