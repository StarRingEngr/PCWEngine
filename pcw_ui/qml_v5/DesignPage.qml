import QtQuick
import "../qml"

// PCWEngine v5 JNO-style design page: central 3D viewport, floating rectilinear panels,
// part library drag/drop, three shape-handle families, schema property panel, assemblies.
Item {
    id: page
    anchors.fill: parent
    focus: true

    property var backendRef: (typeof backend !== "undefined" && backend) ? backend : null
    property var b: backendRef
    readonly property var theme: Theme

    function showAllPanels() {
        if (!b) return
        partsPanel.showPanel(); propsPanel.showPanel(); analysisPanel.showPanel(); assemblyPanel.showPanel()
    }
    function togglePanelById(pid) {
        if (!b) return
        if (pid === "parts") partsPanel.panelVisible ? partsPanel.hidePanel() : partsPanel.showPanel()
        else if (pid === "props") propsPanel.panelVisible ? propsPanel.hidePanel() : propsPanel.showPanel()
        else if (pid === "analysis") analysisPanel.panelVisible ? analysisPanel.hidePanel() : analysisPanel.showPanel()
        else if (pid === "assemblies") assemblyPanel.panelVisible ? assemblyPanel.hidePanel() : assemblyPanel.showPanel()
    }

    Connections {
        target: page.b
        function onStateChanged() { overlay.requestPaint() }
    }

    // ---------------- central 3D viewport
    Scene3D {
        id: scene3d
        anchors.fill: parent
        z: 0
        sceneBridge: page.b ? page.b.sceneBridge : null
    }

    // ---------------- viewport interaction
    MouseArea {
        id: viewMouse
        anchors.fill: parent
        z: 1
        acceptedButtons: Qt.LeftButton | Qt.RightButton | Qt.MiddleButton
        hoverEnabled: true
        preventStealing: false
        cursorShape: (page.b && page.b.handleHoverActive) ? Qt.PointingHandCursor : Qt.ArrowCursor
        property real lastX: 0
        property real lastY: 0
        property bool dragging: false
        onPressed: function(mouse) {
            page.forceActiveFocus()
            lastX = mouse.x; lastY = mouse.y; dragging = true
            var bn = mouse.button === Qt.LeftButton ? "left" : (mouse.button === Qt.RightButton ? "right" : "middle")
            if (page.b) page.b.mousePress(mouse.x, mouse.y, bn)
        }
        onPositionChanged: function(mouse) {
            if (!page.b) return
            if (page.b.ghostActive && !dragging)
                page.b.moveGhost(mouse.x, mouse.y)
            if (dragging)
                page.b.mouseMove(mouse.x, mouse.y)
            else if (!page.b.ghostActive)
                page.b.hoverMove(mouse.x, mouse.y)
        }
        onExited: if (page.b) page.b.hoverMove(-9999, -9999)
        onReleased: function(mouse) {
            if (dragging && page.b) {
                dragging = false
                var bn = mouse.button === Qt.LeftButton ? "left" : (mouse.button === Qt.RightButton ? "right" : "middle")
                page.b.mouseRelease(mouse.x, mouse.y, bn)
            }
        }
        onWheel: function(wheel) {
            if (page.b) page.b.mouseWheel(wheel.x, wheel.y, wheel.angleDelta.y / 120.0)
        }
        onDoubleClicked: function(mouse) {
            if (page.b) page.b.mouseDoubleClick(mouse.x, mouse.y)
        }
    }

    // ---------------- overlay: nodes, v5 arrows/knobs, ghost, drag grab
    Canvas {
        id: overlay
        anchors.fill: parent
        z: 2
        antialiasing: true
        onPaint: {
            var ctx = getContext("2d")
            ctx.reset()
            if (!page.b) return
            ctx.lineJoin = "miter"
            ctx.lineCap = "butt"
            var markers = page.b.markersModel || []
            for (var m = 0; m < markers.length; m++) {
                var mk = markers[m]
                var mx = Number(mk.x), my = Number(mk.y)
                if (isNaN(mx) || isNaN(my)) continue
                ctx.fillStyle = mk.highlighted ? "rgba(124,255,242,0.95)" : (mk.occupied ? "rgba(107,128,153,0.55)" : "rgba(56,182,255,0.85)")
                ctx.strokeStyle = mk.highlighted ? "#FFFFFF" : "#0A1118"
                ctx.lineWidth = 1
                var s = mk.highlighted ? 6 : 4.5
                ctx.beginPath()
                ctx.moveTo(mx, my - s); ctx.lineTo(mx + s, my); ctx.lineTo(mx, my + s); ctx.lineTo(mx - s, my); ctx.closePath()
                ctx.fill(); ctx.stroke()
                ctx.fillStyle = mk.occupied ? "rgba(107,128,153,0.55)" : "rgba(234,241,248,0.82)"
                ctx.font = Theme.canvasFont(10, true)
                ctx.fillText(mk.label || "", mx + 9, my - 6)
            }
            var hs = page.b.shapeHandles || []
            for (var i = 0; i < hs.length; i++) {
                var h = hs[i]
                var hx = Number(h.x), hy = Number(h.y), x0 = Number(h.x0), y0 = Number(h.y0)
                if (isNaN(hx) || isNaN(hy)) continue
                var col = String(h.color || "#3B9EFF")
                ctx.save()
                ctx.strokeStyle = col
                ctx.fillStyle = col
                ctx.globalAlpha = h.locked ? 0.45 : 0.95
                ctx.lineWidth = 2.0
                ctx.beginPath()
                ctx.moveTo(x0, y0)
                ctx.lineTo(hx, hy)
                ctx.stroke()
                var kind = String(h.kind || "")
                if (kind.indexOf("length_") === 0) {
                    var ang = Math.atan2(hy - y0, hx - x0)
                    ctx.beginPath()
                    ctx.moveTo(hx, hy)
                    ctx.lineTo(hx - 10 * Math.cos(ang - 0.45), hy - 10 * Math.sin(ang - 0.45))
                    ctx.lineTo(hx - 10 * Math.cos(ang + 0.45), hy - 10 * Math.sin(ang + 0.45))
                    ctx.closePath(); ctx.fill()
                    ctx.fillStyle = h.locked ? "#7B8794" : "#DDF7E3"
                    ctx.font = Theme.canvasFont(10, true)
                    ctx.fillText(String(h.label || ""), hx + 10, hy + 4)
                } else {
                    ctx.fillRect(hx - 4, hy - 4, 8, 8)
                    ctx.strokeStyle = "#0A1118"; ctx.lineWidth = 1
                    ctx.strokeRect(hx - 4, hy - 4, 8, 8)
                    if (i < 2 || page.b.dragHandleActive) {
                        ctx.fillStyle = "#DCE8F4"
                        ctx.font = Theme.canvasFont(9, false)
                        ctx.fillText(String(h.label || ""), hx + 8, hy - 5)
                    }
                }
                ctx.restore()
            }
            if (page.b.handleHoverActive && page.b.handleHoverPoint && page.b.handleHoverPoint.length === 2) {
                var px = Number(page.b.handleHoverPoint[0]), py = Number(page.b.handleHoverPoint[1])
                ctx.strokeStyle = "#FFFFFF"; ctx.lineWidth = 1.6
                ctx.beginPath()
                ctx.moveTo(px - 7, py - 2); ctx.lineTo(px - 7, py - 7); ctx.lineTo(px - 2, py - 7)
                ctx.moveTo(px + 7, py - 2); ctx.lineTo(px + 7, py - 7); ctx.lineTo(px + 2, py - 7)
                ctx.stroke()
            }
            if (page.b.dragHandleActive && page.b.dragHandlePoint && page.b.dragHandlePoint.length === 2) {
                var dx = Number(page.b.dragHandlePoint[0]), dy = Number(page.b.dragHandlePoint[1])
                ctx.fillStyle = "rgba(255,255,255,0.20)"; ctx.fillRect(dx - 7, dy - 7, 14, 14)
                ctx.strokeStyle = "#FFFFFF"; ctx.lineWidth = 1.4; ctx.strokeRect(dx - 7, dy - 7, 14, 14)
            }
            if (page.b.ghostActive && page.b.ghostXY.length === 2) {
                var gx = Number(page.b.ghostXY[0]), gy = Number(page.b.ghostXY[1])
                if (!isNaN(gx) && !isNaN(gy)) {
                    ctx.fillStyle = "rgba(124,255,242,0.14)"; ctx.fillRect(gx - 16, gy - 22, 32, 44)
                    ctx.strokeStyle = page.b.ghostSnap ? "#4FC36A" : "#7CFFF2"
                    ctx.lineWidth = 1.6
                    ctx.strokeRect(gx - 16, gy - 22, 32, 44)
                    ctx.fillStyle = "#DFFBF7"; ctx.font = Theme.canvasFont(10, true)
                    ctx.fillText(page.b.ghostSnap ? "吸附节点" : "自由放置", gx + 20, gy)
                }
            }
        }
        onWidthChanged: requestPaint()
        onHeightChanged: requestPaint()
    }

    // ---------------- top toolbar (rectilinear, 44 px)
    Rectangle {
        id: topBar
        x: 0; y: 0; z: 20
        width: parent.width; height: 44
        color: Theme.inkElevated
        border.width: 1; border.color: Theme.line; radius: 0
        Rectangle { x: 0; y: parent.height - 2; width: parent.width; height: 2; color: Theme.accent; opacity: 0.75 }

        Row {
            x: 8; y: 6; height: 32; spacing: 5
            Repeater {
                model: [
                    { "t": "主页", "a": "home", "on": true },
                    { "t": "选择/移动", "a": "move", "on": false },
                    { "t": "撤销", "a": "undo", "on": true },
                    { "t": "重做", "a": "redo", "on": true },
                    { "t": "自动调整尺寸", "a": "auto", "on": false },
                    { "t": "连接点", "a": "nodes", "on": false },
                    { "t": "尺寸手柄", "a": "handles", "on": false },
                    { "t": "聚焦", "a": "focus", "on": true },
                    { "t": "保存", "a": "save", "on": true },
                    { "t": "另存为", "a": "saveas", "on": true },
                    { "t": "试飞", "a": "trial", "on": true }
                ]
                delegate: Rectangle {
                    id: tb
                    width: Math.max(46, txt.implicitWidth + 14); height: 32
                    radius: 0
                    property string act: modelData.a
                    property bool active: act === "move" ? (page.b && page.b.moveMode) :
                                          (act === "auto" ? (page.b && page.b.autoResize) :
                                          (act === "nodes" ? (page.b && page.b.showNodes) :
                                          (act === "handles" ? (page.b && page.b.showHandles) :
                                          (act === "undo" ? (page.b && page.b.canUndo) :
                                          (act === "redo" ? (page.b && page.b.canRedo) : true)))))
                    color: ma.pressed ? Theme.hoverFill : (active ? Theme.selectFill : Theme.ink)
                    border.width: 1; border.color: active ? Theme.accent : Theme.line
                    opacity: (act === "undo" && page.b && !page.b.canUndo) || (act === "redo" && page.b && !page.b.canRedo) ? 0.45 : 1.0
                    Text { id: txt; anchors.centerIn: parent; text: modelData.t; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 11 }
                    MouseArea {
                        id: ma; anchors.fill: parent; hoverEnabled: true
                        onClicked: {
                            if (!page.b) return
                            if (tb.act === "home") page.b.gotoHome()
                            else if (tb.act === "move") page.b.toggleMoveMode()
                            else if (tb.act === "undo") page.b.undo()
                            else if (tb.act === "redo") page.b.redo()
                            else if (tb.act === "auto") page.b.toggleAutoResize()
                            else if (tb.act === "nodes") page.b.toggleShowNodes()
                            else if (tb.act === "handles") page.b.toggleShowHandles()
                            else if (tb.act === "focus") page.b.focusSelected()
                            else if (tb.act === "save") page.b.save()
                            else if (tb.act === "saveas") page.b.saveAsDialog()
                            else if (tb.act === "trial") page.b.trialFlight()
                        }
                    }
                }
            }
        }

        // panel toggles (right side)
        Row {
            anchors.right: parent.right; anchors.rightMargin: 64; anchors.verticalCenter: parent.verticalCenter
            spacing: 4
            Repeater {
                model: [ ["零件库", "parts"], ["属性", "props"], ["分析", "analysis"], ["集合体", "assemblies"], ["帮助", "help"] ]
                delegate: Rectangle {
                    width: 48; height: 26; radius: 0; color: Theme.ink; border.width: 1; border.color: Theme.line
                    Text { anchors.centerIn: parent; text: modelData[0]; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 10 }
                    MouseArea { anchors.fill: parent
                        onClicked: {
                            if (!page.b) return
                            if (modelData[1] === "help") page.b.toggleHelp()
                            else page.togglePanelById(modelData[1])
                        }
                    }
                }
            }
        }
    }

    // ---------------- trash zone (top-right; drop a dragged part here)
    Rectangle {
        id: trash
        z: 24
        x: page.width - 58; y: 50
        width: 46; height: 46; radius: 0
        color: trashMouse.containsMouse ? "#5A2026" : "#2A1619"
        border.width: 1; border.color: "#E05A5A"
        Text { anchors.centerIn: parent; text: "删除"; color: "#FFC2C2"; font.family: Theme.fontFamily; font.pixelSize: 11 }
        MouseArea { id: trashMouse; anchors.fill: parent; hoverEnabled: true; onClicked: if (page.b) page.b.removeSelected() }
    }
    // drop region hint when dragging a part (visual only; controller handles screen region)
    Rectangle {
        visible: page.b ? (page.b.moveMode || (page.b.dragHandleActive === false && page.b.ghostLocal.length === 3)) : false
        z: 23; x: page.width - 178; y: 44; width: 166; height: 58; color: "transparent"
        border.width: 1; border.color: "#E05A5A"; radius: 0
    }

    // ---------------- left: part library
    FloatingPanel {
        id: partsPanel
        z: 12
        panelId: "v5_parts"
        title: "零件库"
        subtitle: "MVP 3 件"
        fallback: ({ "x": 12, "y": 54, "w": 246, "h": 286, "collapsed": false, "visible": true, "z": 12 })
        minW: 200; minH: 120
        clip: true
        Flickable {
            id: libFlick
            anchors.fill: parent
            contentWidth: width; contentHeight: libCol.height + 12
            boundsBehavior: Flickable.StopAtBounds
            Column {
                id: libCol
                x: 8; y: 8; width: partsPanel.width - 16; spacing: 6
                Repeater {
                    model: page.b ? page.b.mvpCatalogModel : []
                    delegate: Rectangle {
                        width: libCol.width; height: 58; radius: 0
                        color: dropMa.pressed ? Theme.hoverFill : Theme.ink
                        border.width: 1; border.color: dropMa.containsMouse ? Theme.accent : Theme.line
                        Column {
                            x: 8; y: 6; spacing: 2
                            Text { text: modelData.name || modelData.id; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 11; font.weight: Font.DemiBold }
                            Text { text: String(modelData.role || modelData.kind || "") + " · " + String(modelData.id || ""); color: Theme.textTertiary; font.family: Theme.fontNumeric; font.pixelSize: 9 }
                        }
                        Text { anchors.right: parent.right; anchors.rightMargin: 8; anchors.bottom: parent.bottom; anchors.bottomMargin: 5; text: "拖入 3D"; color: Theme.accent; font.family: Theme.fontFamily; font.pixelSize: 9 }
                        MouseArea {
                            id: dropMa
                            anchors.fill: parent; hoverEnabled: true
                            property bool dragging: false
                            onPressed: function(mouse) { dragging = false }
                            onPositionChanged: function(mouse) {
                                if (!page.b) return
                                var p = mapToItem(page, mouse.x, mouse.y)
                                if (!dragging && Math.abs(mouse.x - pressed.x) + Math.abs(mouse.y - pressed.y) > 2) {
                                    dragging = true
                                    page.b.beginGhost(String(modelData.id))
                                }
                                if (dragging) page.b.moveGhost(p.x, p.y)
                            }
                            onReleased: function(mouse) {
                                if (!page.b) { dragging = false; return }
                                var p = mapToItem(page, mouse.x, mouse.y)
                                if (dragging) { dragging = false; page.b.endGhost(p.x, p.y) }
                                else { page.b.libraryClick(String(modelData.id)) }
                            }
                            onCanceled: dragging = false
                        }
                    }
                }
                Rectangle {
                    width: libCol.width; height: 50; radius: 0; color: Theme.ink
                    border.width: 1; border.color: Theme.line
                    Text { x: 8; y: 6; text: "快速拼装 MVP"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 11 }
                    Rectangle { x: 8; y: 24; width: libCol.width - 16; height: 20; radius: 0; color: Theme.selectFill; border.width: 1; border.color: Theme.accent
                        Text { anchors.centerIn: parent; text: "由核心生成 控制舱 + 储罐 + 发动机"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 10 }
                        MouseArea { anchors.fill: parent; onClicked: if (page.b) page.b.buildDemoCraft() }
                    }
                }
            }
        }
    }

    // ---------------- left-lower: schema property panel
    FloatingPanel {
        id: propsPanel
        z: 13
        panelId: "v5_props"
        title: "属性"
        subtitle: page.b && page.b.selectedInfo ? (page.b.selectedInfo.name || "") : "未选择"
        fallback: ({ "x": 12, "y": 352, "w": 292, "h": 300, "collapsed": false, "visible": true, "z": 13 })
        minW: 230; minH: 140
        clip: true
        Flickable {
            id: propFlick
            anchors.fill: parent
            contentWidth: width; contentHeight: propCol.height + 12
            boundsBehavior: Flickable.StopAtBounds
            Column {
                id: propCol
                x: 8; y: 8; width: propsPanel.width - 24; spacing: 7
                Text {
                    width: parent.width
                    visible: !!page.b && page.b.selectedUid >= 0
                    text: page.b && page.b.selectedInfo ? ("零件 #" + page.b.selectedUid + " · " + String(page.b.selectedInfo.lock_message || page.b.selectedInfo.hint || "")) : ""
                    wrapMode: Text.Wrap; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 10
                }
                Repeater {
                    model: page.b ? page.b.inspectorGroups : []
                    delegate: Column {
                        width: propCol.width; spacing: 4
                        Rectangle { width: parent.width; height: 22; color: Theme.inkElevated; border.width: 1; border.color: Theme.line
                            Text { x: 6; anchors.verticalCenter: parent.verticalCenter; text: modelData.group || ""; color: Theme.accent; font.family: Theme.fontFamily; font.pixelSize: 10; font.weight: Font.DemiBold }
                        }
                        Repeater {
                            model: modelData.items || []
                            delegate: Rectangle {
                                width: propCol.width; height: 54; radius: 0; color: "transparent"
                                property string key: String(modelData.key || "")
                                property string ptype: String(modelData.type || modelData.kind || "number")
                                property bool editable: !!modelData.editable && modelData.submit !== "read_only"
                                property real vmin: Number(modelData.min !== undefined && modelData.min !== null ? modelData.min : 0)
                                property real vmax: Number(modelData.max !== undefined && modelData.max !== null ? modelData.max : 1)
                                property real vstep: Number(modelData.step !== undefined && modelData.step !== null ? modelData.step : 0.01)
                                Column {
                                    x: 2; y: 0; width: parent.width - 4; spacing: 2
                                    Row {
                                        width: parent.width
                                        Text { width: parent.width * 0.62; text: String(modelData.label || key); color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 10; elide: Text.ElideRight }
                                        Text { width: parent.width * 0.38; text: editable ? String(modelData.unit || "") : "只读" + (String(modelData.unit || "") !== "" ? " · " + String(modelData.unit) : ""); color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 9; horizontalAlignment: Text.AlignRight }
                                    }
                                    Row {
                                        width: parent.width; spacing: 4
                                        Rectangle {
                                            visible: editable && (ptype === "number" || ptype === "float" || ptype === "int")
                                            width: parent.width - 74; height: 22; radius: 0; color: Theme.ink; border.width: 1; border.color: Theme.line
                                            Rectangle { y: parent.height - 5; width: parent.width; height: 3; color: Theme.line }
                                            Rectangle {
                                                x: 0; y: parent.height - 5
                                                width: parent.width * Math.max(0, Math.min(1, (Number(fieldVal.text) - vmin) / Math.max(1e-6, vmax - vmin)))
                                                height: 3; color: Theme.accent
                                            }
                                            MouseArea {
                                                anchors.fill: parent
                                                function applyAt(mx) {
                                                    var frac = Math.max(0, Math.min(1, mx / width))
                                                    var val = vmin + frac * (vmax - vmin)
                                                    if (ptype === "int") val = Math.round(val)
                                                    else val = Math.round(val / Math.max(1e-6, vstep)) * vstep
                                                    fieldVal.text = String(Math.round(val * 1000) / 1000)
                                                }
                                                onPressed: function(mouse) { applyAt(mouse.x) }
                                                onPositionChanged: function(mouse) { if (pressed) applyAt(mouse.x) }
                                                onReleased: function(mouse) {
                                                    if (page.b) page.b._set_schema_property(page.b.selectedUid, key, fieldVal.text)
                                                }
                                            }
                                        }
                                        TextInput {
                                            id: fieldVal
                                            width: 64; height: 22
                                            readOnly: !editable
                                            text: modelData.value !== undefined && modelData.value !== null ? String(modelData.value) : ""
                                            color: editable ? Theme.text : Theme.textTertiary
                                            font.family: Theme.fontNumeric; font.pixelSize: 10
                                            selectByMouse: true
                                            clip: true
                                            onEditingFinished: {
                                                if (editable && page.b) page.b._set_schema_property(page.b.selectedUid, key, fieldVal.text)
                                            }
                                            Keys.onReturnPressed: function(ev) { editingFinished(); ev.accepted = true }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
                Text {
                    visible: !page.b || page.b.selectedUid < 0
                    text: "点击 3D 零件查看由 catalog.properties 驱动的 schema 字段"
                    width: parent.width; wrapMode: Text.Wrap; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 10
                }
            }
        }
    }

    // ---------------- right: analysis / stages
    FloatingPanel {
        id: analysisPanel
        z: 14
        panelId: "v5_analysis"
        title: "分析 / 分级"
        subtitle: page.b && page.b.mockMode ? "Mock" : "核心返回"
        fallback: ({ "x": page.width - 290, "y": 104, "w": 268, "h": 362, "collapsed": false, "visible": true, "z": 14 })
        minW: 220; minH: 120
        clip: true
        Flickable {
            anchors.fill: parent; contentWidth: width; contentHeight: anaCol.height + 12; boundsBehavior: Flickable.StopAtBounds
            Column {
                id: anaCol
                x: 8; y: 8; width: analysisPanel.width - 24; spacing: 4
                Repeater {
                    model: page.b ? page.b.summaryRows : []
                    delegate: Row {
                        width: anaCol.width
                        Text { width: parent.width * 0.55; text: String(modelData.label || ""); color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 10 }
                        Text { width: parent.width * 0.45; text: String(modelData.value || ""); color: Theme.text; font.family: Theme.fontNumeric; font.pixelSize: 10; horizontalAlignment: Text.AlignRight }
                    }
                }
                Rectangle { width: anaCol.width; height: 1; color: Theme.line }
                Text { text: "Stage"; color: Theme.accent; font.family: Theme.fontFamily; font.pixelSize: 10; font.weight: Font.DemiBold }
                Repeater {
                    model: page.b ? page.b.stageSummaries : []
                    delegate: Rectangle {
                        width: anaCol.width; height: 34; color: Theme.ink; border.width: 1; border.color: Theme.line
                        Column { x: 6; y: 3; spacing: 1
                            Text { text: (modelData.name || ("Stage " + modelData.stage)) + " · Δv " + Math.round(Number(modelData.delta_v_m_s || 0)) + " m/s"; color: Theme.text; font.family: Theme.fontNumeric; font.pixelSize: 10 }
                            Text { text: (modelData.twr !== undefined && modelData.twr !== null ? "TWR " + Number(modelData.twr).toFixed(2) : "TWR —") + " · 推力 " + Math.round(Number(modelData.thrust_n || 0)) + " N"; color: Theme.textTertiary; font.family: Theme.fontNumeric; font.pixelSize: 9 }
                        }
                    }
                }
                Repeater {
                    model: page.b ? page.b.warningDetails : []
                    delegate: Text {
                        width: anaCol.width; wrapMode: Text.Wrap; color: Theme.warning; font.family: Theme.fontFamily; font.pixelSize: 9
                        text: "⚠ #" + (modelData.uid !== undefined ? modelData.uid : modelData.parent_uid) + " " + (modelData.end || modelData.parent_end || "") + " 与相邻 #" + (modelData.neighbour_uid !== undefined ? modelData.neighbour_uid : modelData.child_uid) + " 半径差 " + Number(modelData.delta_m || 0).toFixed(3) + " m"
                    }
                }
                Repeater {
                    model: (page.b && page.b.warningDetails.length === 0) ? page.b.validationWarnings : []
                    delegate: Text {
                        width: anaCol.width; wrapMode: Text.Wrap; color: Theme.warning; font.family: Theme.fontNumeric; font.pixelSize: 9
                        text: String(modelData)
                    }
                }
            }
        }
    }

    // ---------------- right-lower: assemblies list
    FloatingPanel {
        id: assemblyPanel
        z: 15
        panelId: "v5_assemblies"
        title: "集合体"
        subtitle: "主 / 自由"
        fallback: ({ "x": page.width - 290, "y": 472, "w": 268, "h": 222, "collapsed": false, "visible": true, "z": 15 })
        minW: 220; minH: 110
        clip: true
        Flickable {
            anchors.fill: parent; contentWidth: width; contentHeight: asmCol.height + 12; boundsBehavior: Flickable.StopAtBounds
            Column {
                id: asmCol
                x: 8; y: 8; width: assemblyPanel.width - 24; spacing: 5
                Repeater {
                    model: page.b ? page.b.assembliesModel : []
                    delegate: Rectangle {
                        width: asmCol.width; height: 50; radius: 0
                        color: modelData.primary ? Theme.selectFill : Theme.ink
                        border.width: 1; border.color: modelData.primary ? Theme.accent : Theme.line
                        Column { x: 8; y: 5; spacing: 2
                            Text { text: modelData.label + (modelData.controllable ? " · 可飞控" : " · 无控制舱"); color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 10; font.weight: Font.DemiBold }
                            Text { text: "质量 " + modelData.massText + " · 零件 " + (modelData.part_uids ? modelData.part_uids.join(",") : ""); color: Theme.textSecondary; font.family: Theme.fontNumeric; font.pixelSize: 9 }
                        }
                        MouseArea { anchors.fill: parent; onClicked: if (page.b) page.b.focusAssembly(Number(modelData.id)) }
                    }
                }
                Text { visible: asmCol.children.length <= 1; width: asmCol.width; wrapMode: Text.Wrap; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 10; text: "断开或删除中间件后，子件会成为自由集合体并保留在场景中。" }
            }
        }
    }

    // ---------------- ghost drag ends outside panels: page-level drop catcher
    MouseArea {
        id: ghostCatcher
        anchors.fill: parent
        z: 10
        visible: page.b ? !!page.b.ghostActive : false
        acceptedButtons: Qt.LeftButton
        hoverEnabled: true
        preventStealing: true
        onPositionChanged: function(mouse) { if (page.b) page.b.moveGhost(mouse.x, mouse.y) }
        onReleased: function(mouse) { if (page.b) page.b.endGhost(mouse.x, mouse.y) }
    }

    // ---------------- bottom status bar
    Rectangle {
        z: 22
        x: 0; y: parent.height - 26; width: parent.width; height: 26
        color: Theme.inkElevated; border.width: 1; border.color: Theme.line; radius: 0
        Rectangle { width: 4; height: parent.height; color: page.b && page.b.statusTone === "error" ? Theme.danger : (page.b && page.b.statusTone === "warning" ? Theme.warning : Theme.accent) }
        Text { id: statusMsg; x: 12; anchors.verticalCenter: parent.verticalCenter; width: parent.width - 560; text: page.b ? page.b.statusText : ""; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 10; elide: Text.ElideRight }
        Text {
            id: savePathText
            anchors.right: docMeta.left; anchors.rightMargin: 14; anchors.verticalCenter: parent.verticalCenter
            width: Math.min(300, parent.width * 0.28)
            horizontalAlignment: Text.AlignRight
            text: page.b ? (page.b.savedPath ? ("文件：" + page.b.savedPath) : "未保存（默认存到 文档/PCWEngine/designs）") : ""
            color: savePathMouse.containsMouse ? Theme.accent : Theme.textTertiary
            font.family: page.b && page.b.savedPath ? Theme.fontNumeric : Theme.fontFamily
            font.pixelSize: 10
            elide: Text.ElideMiddle
            MouseArea { id: savePathMouse; anchors.fill: parent; hoverEnabled: true; onClicked: if (page.b) page.b.openSaveFolder() }
        }
        Text { id: docMeta; anchors.right: parent.right; anchors.rightMargin: 12; anchors.verticalCenter: parent.verticalCenter; text: page.b ? ((page.b.docLabel || "") + " · rev " + page.b.revision + (page.b.dirty ? " · 未保存" : "") + (page.b.mockMode ? " · Mock 核心" : " · 真实核心")) : ""; color: Theme.textTertiary; font.family: Theme.fontNumeric; font.pixelSize: 10 }
    }

    // ---------------- confirm / help overlays handled by shell-level or local minimal confirm
    Rectangle {
        visible: page.b ? !!page.b.confirmOpen : false
        z: 60; anchors.fill: parent; color: Qt.rgba(4/255, 8/255, 12/255, 0.62)
        MouseArea { anchors.fill: parent }
        Rectangle {
            anchors.centerIn: parent; width: 380; height: 150; color: Theme.inkElevated; border.width: 1; border.color: Theme.accent; radius: 0
            Text { x: 16; y: 14; text: page.b ? (page.b.confirmTitle || "确认") : ""; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 13; font.weight: Font.DemiBold }
            Text { x: 16; y: 40; width: parent.width - 32; wrapMode: Text.Wrap; text: page.b ? (page.b.confirmText || "") : ""; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 11 }
            Row { anchors.right: parent.right; anchors.rightMargin: 14; anchors.bottom: parent.bottom; anchors.bottomMargin: 12; spacing: 8
                Rectangle { width: 76; height: 28; color: Theme.ink; border.width: 1; border.color: Theme.line
                    Text { anchors.centerIn: parent; text: "取消"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 11 }
                    MouseArea { anchors.fill: parent; onClicked: if (page.b) page.b.confirmCancel() }
                }
                Rectangle { width: 76; height: 28; color: Theme.selectFill; border.width: 1; border.color: Theme.accent
                    Text { anchors.centerIn: parent; text: "确认"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 11 }
                    MouseArea { anchors.fill: parent; onClicked: if (page.b) page.b.confirmYes() }
                }
            }
        }
    }
    // local toast
    Rectangle {
        z: 70; visible: page.b && page.b.toastSerial > 0
        anchors.horizontalCenter: parent.horizontalCenter; y: 52
        width: Math.min(520, toastTxt.implicitWidth + 28); height: 30
        color: Theme.inkFloat; border.width: 1; border.color: page.b && page.b.toastTone === "error" ? Theme.danger : (page.b && page.b.toastTone === "warning" ? Theme.warning : Theme.accent); radius: 0
        Text { id: toastTxt; anchors.centerIn: parent; text: page.b ? page.b.toastText : ""; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 11 }
    }

    Component.onCompleted: {
        if (page.b) page.b.resizeScene(width, height)
    }
    onWidthChanged: if (page.b) page.b.resizeScene(width, height)
    onHeightChanged: if (page.b) page.b.resizeScene(width, height)
}