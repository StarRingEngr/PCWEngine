import QtQuick
import "../qml"

// PCWEngine v4 Design page — 3D parametric assembler driven only by core craft-serve responses.
Item {
    id: page
    anchors.fill: parent
    focus: true

    property string openDialog: "" // "" | "open" | "saveas"
    property string openDialogPath: "MVP_v4_craft.pcwcraft.json"
    property string saveAsPath: backend.savedPath.length > 0 ? backend.savedPath : "MVP_v4_craft.pcwcraft.json"
    property var dragCatalog: null

    // ------------------------------------------------------------------ 3D scene
    Scene3D {
        id: scene3d
        anchors.fill: parent
        z: 0
        sceneBridge: backend ? backend.sceneBridge : null
    }

    // ------------------------------------------------------------------ 3D viewport interaction layer (under floating panels)
    MouseArea {
        id: viewMouse
        anchors.fill: parent
        z: 1
        acceptedButtons: Qt.LeftButton | Qt.RightButton | Qt.MiddleButton
        hoverEnabled: true
        preventStealing: false
        cursorShape: (backend && backend.handleHoverActive) ? Qt.PointingHandCursor : Qt.ArrowCursor
        property real lastX: 0
        property real lastY: 0
        property bool dragging: false
        onPressed: function(mouse) {
            page.forceActiveFocus()
            lastX = mouse.x; lastY = mouse.y; dragging = true
            var b = mouse.button === Qt.LeftButton ? "left" : (mouse.button === Qt.RightButton ? "right" : "middle")
            backend.mousePress(mouse.x, mouse.y, b)
        }
        onPositionChanged: function(mouse) {
            if (backend.ghostActive && !dragging)
                backend.moveGhost(mouse.x, mouse.y)
            if (dragging)
                backend.mouseMove(mouse.x, mouse.y)
            else if (!backend.ghostActive)
                backend.hoverMove(mouse.x, mouse.y)
        }
        onExited: if (backend) backend.hoverMove(-9999, -9999)
        onReleased: function(mouse) {
            if (dragging) {
                dragging = false
                var b = mouse.button === Qt.LeftButton ? "left" : (mouse.button === Qt.RightButton ? "right" : "middle")
                backend.mouseRelease(mouse.x, mouse.y, b)
            }
        }
        onWheel: function(wheel) {
            backend.mouseWheel(wheel.x, wheel.y, wheel.angleDelta.y / 120.0)
        }
        onDoubleClicked: function(mouse) {
            backend.mouseDoubleClick(mouse.x, mouse.y)
        }
    }

    // ------------------------------------------------------------------ handle / ring / node overlay Canvas (no timers)
    Canvas {
        id: overlayCanvas
        anchors.fill: parent
        z: 2
        visible: backend.handleRings.length > 0 || backend.handlesModel.length > 0 || backend.markersModel.length > 0 || backend.handleHoverActive || backend.dragHandleActive
        antialiasing: true
        onPaint: {
            var ctx = getContext("2d")
            ctx.reset()
            var rings = backend.handleRings || []
            var handles = backend.handlesModel || []
            var markers = backend.markersModel || []
            ctx.lineJoin = "miter"
            ctx.lineCap = "butt"

            for (var i = 0; i < rings.length; i++) {
                var r = rings[i]
                var pts = r.points || []
                if (!pts || pts.length < 4) continue
                var hovered = (r.kind === backend.hoverHandleKind && backend.handleHoverActive) ||
                              (r.kind === backend.dragHandleKind && backend.dragHandleActive)
                ctx.save()
                if (r.locked) {
                    ctx.setLineDash([4, 4])
                    ctx.strokeStyle = "#6B8099"
                    ctx.globalAlpha = 0.46
                    ctx.lineWidth = 1.0
                } else if (r.kind === "height") {
                    ctx.strokeStyle = r.color || Theme.accent
                    ctx.globalAlpha = hovered ? 0.95 : 0.78
                    ctx.lineWidth = hovered ? 2.2 : 1.4
                } else {
                    ctx.strokeStyle = r.color
                    ctx.globalAlpha = hovered ? 0.98 : 0.72
                    ctx.lineWidth = hovered ? 2.8 : 1.35
                }
                ctx.beginPath()
                var started = false
                for (var j = 0; j < pts.length; j++) {
                    var p = pts[j]
                    if (!p || p.length < 2) { started = false; continue }
                    if (!started) { ctx.moveTo(p[0], p[1]); started = true }
                    else ctx.lineTo(p[0], p[1])
                }
                ctx.stroke()
                ctx.restore()
            }

            for (var m = 0; m < markers.length; m++) {
                var mk = markers[m]
                var mx = Number(mk.x), my = Number(mk.y)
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

            // Height handle only (top/bottom rings are picked anywhere on the 360° polyline).
            for (var h = 0; h < handles.length; h++) {
                var hd = handles[h]
                var hx = Number(hd.x), hy = Number(hd.y)
                ctx.fillStyle = "rgba(10,15,21,0.88)"
                ctx.fillRect(hx - 8, hy - 8, 16, 16)
                ctx.strokeStyle = hd.locked ? "#6B8099" : hd.color
                ctx.lineWidth = hd.locked ? 1.0 : 1.6
                ctx.strokeRect(hx - 8, hy - 8, 16, 16)
                ctx.fillStyle = hd.locked ? "#46566A" : hd.color
                ctx.fillRect(hx - 3, hy - 3, 6, 6)
                if (!hd.locked) {
                    ctx.fillStyle = "#DCE8F4"
                    ctx.font = Theme.canvasFont(11, false)
                    var lbl = (hd.label || "") + " " + Number(hd.value).toFixed(2) + " m"
                    ctx.fillText(lbl, hx + 14, hy + 4)
                }
            }

            // Nearest-point hover highlight (white corner brackets) + active drag grab marker.
            if (backend.handleHoverActive && backend.handleHoverPoint && backend.handleHoverPoint.length === 2) {
                var px = Number(backend.handleHoverPoint[0]), py = Number(backend.handleHoverPoint[1])
                ctx.strokeStyle = "#FFFFFF"
                ctx.lineWidth = 1.6
                ctx.beginPath()
                ctx.moveTo(px - 7, py - 2); ctx.lineTo(px - 7, py - 7); ctx.lineTo(px - 2, py - 7)
                ctx.moveTo(px + 7, py - 2); ctx.lineTo(px + 7, py - 7); ctx.lineTo(px + 2, py - 7)
                ctx.moveTo(px - 7, py + 2); ctx.lineTo(px - 7, py + 7); ctx.lineTo(px - 2, py + 7)
                ctx.moveTo(px + 7, py + 2); ctx.lineTo(px + 7, py + 7); ctx.lineTo(px + 2, py + 7)
                ctx.stroke()
            }
            if (backend.dragHandleActive && backend.dragHandlePoint && backend.dragHandlePoint.length === 2) {
                var dx = Number(backend.dragHandlePoint[0]), dy = Number(backend.dragHandlePoint[1])
                ctx.fillStyle = "rgba(255,255,255,0.20)"
                ctx.fillRect(dx - 7, dy - 7, 14, 14)
                ctx.strokeStyle = "#FFFFFF"
                ctx.lineWidth = 1.4
                ctx.strokeRect(dx - 7, dy - 7, 14, 14)
            }
        }
        Connections {
            target: backend
            function onStateChanged() { overlayCanvas.requestPaint() }
        }
        onWidthChanged: requestPaint()
        onHeightChanged: requestPaint()
        Component.onCompleted: requestPaint()
    }

    // ghost chip
    Rectangle {
        visible: backend.ghostActive
        x: 350; y: 58
        width: ghostLabel.implicitWidth + 22; height: 26
        color: Theme.inkFloat; border.width: 1; border.color: Theme.prop; radius: 0; z: 40
        Text { id: ghostLabel; anchors.centerIn: parent; text: backend.ghostActive ? ("拖放/点击节点确认：" + backend.ghostDef) : ""; color: Theme.propBright; font.family: Theme.fontNumeric; font.pixelSize: 11 }
    }

    // ------------------------------------------------------------------ top bar
    Rectangle {
        x: 0; y: 2; width: parent.width; height: 44; color: "#0A1016"; z: 30
        Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: Theme.line }
        Rectangle { x: 0; y: 0; width: 4; height: parent.height; color: Theme.prop }
    }
    Row {
        x: 14; y: 10; height: 28; spacing: 8; z: 31
        SquareButton { width: 62; height: 26; text: "← 主页"; onClicked: backend.gotoHome() }
        Rectangle { width: 1; height: 22; color: Theme.line; anchors.verticalCenter: parent.verticalCenter }
        Text { text: "PCW // DESIGN"; color: Theme.prop; font.family: Theme.fontNumeric; font.pixelSize: 12; font.letterSpacing: 1.4; anchors.verticalCenter: parent.verticalCenter }
        Text { text: backend.docLabel; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 13; font.weight: Font.DemiBold; anchors.verticalCenter: parent.verticalCenter; elide: Text.ElideRight; width: Math.min(implicitWidth, 230) }
        Text { text: "rev " + backend.revision + (backend.dirty ? " · 未保存" : " · 已保存"); color: backend.dirty ? Theme.propBright : Theme.textTertiary; font.family: Theme.fontNumeric; font.pixelSize: 10; anchors.verticalCenter: parent.verticalCenter }
        Rectangle { visible: backend.mockMode; width: 86; height: 20; color: "#2B2317"; border.width: 1; border.color: Theme.prop; anchors.verticalCenter: parent.verticalCenter
            Text { anchors.centerIn: parent; text: "MOCK v4"; color: Theme.propBright; font.family: Theme.fontNumeric; font.pixelSize: 10 } }
    }
    Row {
        anchors.right: parent.right; anchors.rightMargin: 12; y: 10; z: 31
        spacing: 6
        SquareButton { width: 58; height: 26; text: "新建"; enabled: backend.serviceReady; onClicked: backend.newCraft() }
        SquareButton { width: 86; height: 26; text: "三件套演示"; enabled: backend.serviceReady; onClicked: backend.buildDemoCraft() }
        SquareButton { width: 58; height: 26; text: "打开"; enabled: backend.serviceReady; onClicked: { page.openDialogPath = "MVP_v4_craft.pcwcraft.json"; page.openDialog = "open" } }
        SquareButton { width: 58; height: 26; text: "另存"; enabled: backend.serviceReady; onClicked: { page.saveAsPath = backend.savedPath.length > 0 ? backend.savedPath : "MVP_v4_craft.pcwcraft.json"; page.openDialog = "saveas" } }
        SquareButton { width: 52; height: 26; text: "撤销"; enabled: backend.canUndo; onClicked: backend.undo() }
        SquareButton { width: 52; height: 26; text: "重做"; enabled: backend.canRedo; onClicked: backend.redo() }
        SquareButton { width: 58; height: 26; text: "保存"; primary: true; enabled: backend.serviceReady; onClicked: backend.save() }
        SquareButton { width: 66; height: 26; text: "试飞 ▶"; primary: true; enabled: backend.serviceReady; onClicked: backend.trialFlight() }
        SquareButton { width: 58; height: 26; text: backend.panelsVisible ? "浮窗" : "浮窗+"; active: backend.panelsVisible; onClicked: backend.togglePanels() }
        SquareButton { width: 52; height: 26; text: "帮助"; onClicked: backend.toggleHelp() }
        SquareButton { width: 52; height: 26; text: "设置"; onClicked: backend.toggleSettings() }
    }

    // status chip under top bar
    Rectangle {
        x: 14; y: 50; width: Math.min(760, statusTxt.implicitWidth + 28); height: 24; z: 29
        color: Theme.inkFloat; border.width: 1
        border.color: backend.serviceReady ? (backend.statusTone === "error" ? Theme.danger : (backend.statusTone === "warning" ? Theme.warning : Theme.line)) : Theme.danger
        radius: 0
        Rectangle { x: 0; y: 0; width: 3; height: parent.height; color: backend.serviceReady ? (backend.statusTone === "error" ? Theme.danger : (backend.statusTone === "warning" ? Theme.warning : Theme.accent)) : Theme.danger }
        Text { id: statusTxt; x: 12; anchors.verticalCenter: parent.verticalCenter; text: (backend.serviceReady ? "" : "服务未就绪 · ") + backend.statusText; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 11; elide: Text.ElideRight }
    }

    // unreachable service banner
    Rectangle {
        visible: !backend.serviceReady
        anchors.centerIn: parent
        width: 640; height: 172
        color: Theme.ink; border.width: 1; border.color: Theme.danger; radius: 0; z: 90
        Rectangle { x: 0; y: 0; width: 4; height: parent.height; color: Theme.danger }
        Text { x: 20; y: 16; text: "核心编辑服务未就绪 · 已禁用所有修改"; color: Theme.danger; font.family: Theme.fontFamily; font.pixelSize: 16; font.weight: Font.DemiBold }
        Text { x: 20; y: 52; width: parent.width - 40; text: backend.serviceDetail; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 12; wrapMode: Text.WordWrap }
        Text { x: 20; y: 100; width: parent.width - 40; text: "UI 不会在本地修改 JSON，也不会计算物理或 Stage 状态机。需要核心 pcw-headless craft-serve v4（catalog op / set_geometry / set_property / move_part / remove_part / set_stage_plan）。"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 11; wrapMode: Text.WordWrap }
        Row { x: 20; y: parent.height - 38; spacing: 8
            SquareButton { width: 100; height: 26; text: "重试连接"; primary: true; onClicked: backend.retryService() }
            SquareButton { width: 86; height: 26; text: "返回主页"; onClicked: backend.gotoHome() }
        }
    }

    // ------------------------------------------------------------------ left: catalog + parts list panel
    FloatingPanel {
        id: partsPanel
        panelId: "parts"; title: "零件库"; subtitle: "catalog · mvp_visible"
        fallback: ({ "x": 14, "y": 84, "w": 286, "h": 250, "collapsed": false, "visible": true, "z": 4, "snap": "left" })
        forceHidden: !backend.panelsVisible
        minW: 240; minH: 160
        Rectangle {
            x: 8; y: 6; width: parent.width - 16; height: 24; color: Theme.inkSunken; border.width: 1; border.color: Theme.line
            Text { x: 8; anchors.verticalCenter: parent.verticalCenter; text: "连接节点：" + backend.attachText; color: backend.attachText.indexOf("节点 #") === 0 ? Theme.accentBright : Theme.textTertiary; font.family: Theme.fontNumeric; font.pixelSize: 10 }
        }
        Column {
            x: 8; y: 34; width: parent.width - 16; spacing: 4
            Text { text: "mvp_visible 零件（点击节点后点击添加，或拖到 3D 节点）"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 10 }
            Repeater {
                model: backend.catalogModel
                delegate: Rectangle {
                    width: parent.width; height: 44
                    color: catMouse.containsMouse ? Theme.selectFill : Theme.inkElevated
                    border.width: 1; border.color: backend.ghostDef === modelData.id ? Theme.prop : Theme.line
                    radius: 0
                    Rectangle { x: 0; y: 0; width: 3; height: parent.height; color: modelData.color }
                    Text { x: 10; y: 7; text: modelData.glyph + " " + modelData.name; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 12; font.weight: Font.DemiBold }
                    Text { x: 10; y: 25; text: modelData.id; color: Theme.textTertiary; font.family: Theme.fontNumeric; font.pixelSize: 9 }
                    Text { anchors.right: parent.right; anchors.rightMargin: 8; anchors.verticalCenter: parent.verticalCenter; text: "＋"; color: backend.serviceReady ? Theme.accent : Theme.textDisabled; font.family: Theme.fontNumeric; font.pixelSize: 17 }
                    MouseArea {
                        id: catMouse
                        anchors.fill: parent; hoverEnabled: true; preventStealing: true
                        property bool dragged: false
                        property real pressX: 0; property real pressY: 0
                        onPressed: function(mouse) {
                            dragged = false; pressX = mouse.x; pressY = mouse.y
                            if (backend.serviceReady) backend.beginGhost(modelData.id)
                        }
                        onPositionChanged: function(mouse) {
                            if (!backend.serviceReady) return
                            var dx = mouse.x - pressX, dy = mouse.y - pressY
                            if (Math.abs(dx) + Math.abs(dy) > 5) dragged = true
                            var p = mapToItem(page, mouse.x, mouse.y)
                            if (dragged) backend.moveGhost(p.x, p.y)
                        }
                        onReleased: function(mouse) {
                            var p = mapToItem(page, mouse.x, mouse.y)
                            if (!backend.serviceReady) return
                            if (dragged) backend.endGhost(p.x, p.y)
                            else { /* cancel ghost then library click */ backend.endGhost(-9999, -9999); backend.libraryClick(modelData.id) }
                        }
                    }
                }
            }
        }
        Rectangle { x: 8; y: 186 + 0; visible: false; width: 1; height: 1 }
        Column {
            x: 8; y: 192; width: parent.width - 16; spacing: 3
            Rectangle { width: parent.width; height: 1; color: Theme.line }
            Text { text: "已装配零件（点击选中）"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 10 }
            Repeater {
                model: backend.partsModel
                delegate: Rectangle {
                    width: parent.width; height: 27
                    color: modelData.selected ? Theme.selectFill : (partMouse.containsMouse ? Theme.hoverFill : "transparent")
                    border.width: 0; radius: 0
                    Rectangle { x: 0; y: 4; width: 2; height: 19; color: modelData.color }
                    Text { x: 8; y: 6; text: "#" + modelData.uid + " " + modelData.name; color: modelData.selected ? Theme.text : Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 11 }
                    Text { anchors.right: parent.right; anchors.rightMargin: 6; y: 7; text: modelData.hpText; color: Theme.textTertiary; font.family: Theme.fontNumeric; font.pixelSize: 9 }
                    MouseArea { id: partMouse; anchors.fill: parent; hoverEnabled: true; preventStealing: true; onClicked: backend.selectPart(modelData.uid) }
                }
            }
        }
    }

    // ------------------------------------------------------------------ left: stage panel
    FloatingPanel {
        id: stagePanel
        panelId: "stage"; title: "分级计划"; subtitle: "set_stage_plan"
        fallback: ({ "x": 14, "y": 344, "w": 286, "h": 446, "collapsed": false, "visible": true, "z": 3, "snap": "left" })
        forceHidden: !backend.panelsVisible
        minW: 250; minH: 140
        Flickable {
            anchors.fill: parent; anchors.margins: 8; clip: true
            contentWidth: width; contentHeight: stageCol.implicitHeight
            Column {
                id: stageCol
                width: parent.width; spacing: 6
                Repeater {
                    model: backend.stagesModel
                    delegate: Rectangle {
                        id: stageCard
                        property int stageIdx: index
                        width: stageCol.width
                        height: stageBody.implicitHeight + 36
                        color: Theme.inkSunken; border.width: 1; border.color: Theme.line; radius: 0
                        Rectangle { x: 0; y: 0; width: parent.width; height: 24; color: Theme.inkElevated
                            Text { x: 8; anchors.verticalCenter: parent.verticalCenter; text: modelData.title + " · " + modelData.name; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 11; font.weight: Font.DemiBold }
                            Row { anchors.right: parent.right; anchors.rightMargin: 4; anchors.verticalCenter: parent.verticalCenter; spacing: 4
                                SquareButton { width: 40; height: 18; text: "+点火"; onClicked: backend.stageAddAction(stageCard.stageIdx, 0) }
                                SquareButton { width: 40; height: 18; text: "+关机"; onClicked: backend.stageAddAction(stageCard.stageIdx, 1) }
                            }
                        }
                        Column {
                            id: stageBody
                            x: 6; y: 30; width: parent.width - 12; spacing: 4
                            Repeater {
                                model: modelData.actions
                                delegate: Column {
                                    id: actionCol
                                    property int actionIdx: index
                                    width: stageBody.width; spacing: 3
                                    Rectangle { width: parent.width; height: 23; color: Theme.ink; border.width: 1; border.color: Theme.line
                                        Text { x: 6; anchors.verticalCenter: parent.verticalCenter; text: "动作 " + (actionCol.actionIdx + 1) + " · " + modelData.typeLabel; color: modelData.type === "ignite_engines" ? Theme.propBright : Theme.accentBright; font.family: Theme.fontFamily; font.pixelSize: 10 }
                                        Row { anchors.right: parent.right; anchors.rightMargin: 3; anchors.verticalCenter: parent.verticalCenter; spacing: 3
                                            SquareButton { width: 44; height: 17; text: "切换类型"; onClicked: backend.stageToggleActionType(stageCard.stageIdx, actionCol.actionIdx) }
                                            SquareButton { width: 20; height: 17; text: "×"; danger: true; onClicked: backend.stageRemoveAction(stageCard.stageIdx, actionCol.actionIdx) }
                                        }
                                    }
                                    Row { spacing: 4
                                        Repeater {
                                            model: modelData.engines
                                            delegate: Rectangle {
                                                width: engTxt.implicitWidth + 14; height: 20
                                                color: modelData.selected ? Theme.selectFill : Theme.inkElevated
                                                border.width: 1; border.color: modelData.selected ? Theme.prop : Theme.line; radius: 0
                                                Text { id: engTxt; anchors.centerIn: parent; text: modelData.name; color: modelData.selected ? Theme.text : Theme.textTertiary; font.family: Theme.fontNumeric; font.pixelSize: 9 }
                                                MouseArea { anchors.fill: parent; onClicked: backend.stageToggleEngine(stageCard.stageIdx, actionCol.actionIdx, modelData.uid) }
                                            }
                                        }
                                    }
                                }
                            }
                            Text { visible: modelData.actions.length === 0; text: "（无动作，点击 +点火 / +关机）"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 10 }
                        }
                    }
                }
                Row { spacing: 6
                    SquareButton { width: 104; height: 24; text: "提交分级（核心）"; primary: backend.stageDirty; enabled: backend.serviceReady && backend.stageDirty; onClicked: backend.stageCommit() }
                    SquareButton { width: 72; height: 24; text: "丢弃草稿"; enabled: backend.stageDirty; onClicked: backend.stageDiscard() }
                }
                Text { width: stageCol.width; text: "支持 ignite_engines / shutdown_engines；无降落伞 / jettison 动作。"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 10; wrapMode: Text.WordWrap }
            }
        }
    }

    // ------------------------------------------------------------------ right: inspector panel
    FloatingPanel {
        id: inspectorPanel
        panelId: "inspector"; title: "属性与参数"; subtitle: "core properties"
        fallback: ({ "x": 1092, "y": 84, "w": 334, "h": 380, "collapsed": false, "visible": true, "z": 4, "snap": "right" })
        forceHidden: !backend.panelsVisible
        minW: 270; minH: 160
        Flickable {
            anchors.fill: parent; anchors.margins: 8; clip: true
            contentWidth: width; contentHeight: inspCol.implicitHeight
            Column {
                id: inspCol
                width: parent.width; spacing: 7
                Text {
                    width: parent.width
                    text: backend.selectedUid >= 0 ? ("#" + backend.selectedUid + " · " + backend.selectedInfo.name + " · " + backend.selectedInfo.kind) : "未选中零件"
                    color: backend.selectedUid >= 0 ? Theme.text : Theme.textTertiary
                    font.family: Theme.fontFamily; font.pixelSize: 12; font.weight: Font.DemiBold
                }
                Text { visible: backend.selectedUid >= 0; width: parent.width; text: backend.selectedInfo.hint || ""; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 10; wrapMode: Text.WordWrap }
                Text { visible: backend.selectedUid >= 0; text: "HP " + (backend.selectedInfo.hp === undefined ? "—" : backend.selectedInfo.hp) + " / " + (backend.selectedInfo.max_hp === undefined ? "—" : backend.selectedInfo.max_hp); color: Theme.textSecondary; font.family: Theme.fontNumeric; font.pixelSize: 10 }

                // shape fields for controller / tank
                Rectangle {
                    visible: backend.selectedUid >= 0 && backend.selectedCanShape
                    width: parent.width; height: shapeCol.implicitHeight + 20
                    color: Theme.inkSunken; border.width: 1; border.color: Theme.prop; radius: 0
                    Rectangle { x: 0; y: 0; width: 3; height: parent.height; color: Theme.prop }
                    Column {
                        id: shapeCol
                        x: 10; y: 8; width: parent.width - 20; spacing: 5
                        Text { text: "圆台几何（整圈圆环手柄可拖，或输入提交核心）"; color: Theme.propBright; font.family: Theme.fontFamily; font.pixelSize: 10 }
                        Text {
                            visible: backend.selectedInfo.geometry_locked || backend.selectedInfo.r_bottom_locked || backend.selectedInfo.r_top_locked || backend.selectedInfo.height_locked
                            width: parent.width
                            text: backend.selectedInfo.lock_message || ""
                            color: Theme.warning
                            font.family: Theme.fontFamily; font.pixelSize: 10; wrapMode: Text.WordWrap
                        }
                        Row { spacing: 6
                            Text { text: "底半径 r↓" + (backend.selectedInfo.r_bottom_locked ? " · 已连接锁定" : ""); width: 112; color: backend.selectedInfo.r_bottom_locked ? Theme.textDisabled : Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 10; anchors.verticalCenter: parent.verticalCenter }
                            Rectangle { width: 80; height: 24; color: Theme.ink; border.width: 1; border.color: fRb.activeFocus ? Theme.accent : Theme.line
                                TextInput { id: fRb; anchors.fill: parent; anchors.leftMargin: 5; verticalAlignment: TextInput.AlignVCenter; color: enabled ? Theme.text : Theme.textDisabled; font.family: Theme.fontNumeric; font.pixelSize: 11; enabled: backend.serviceReady && !backend.selectedInfo.geometry_locked && !backend.selectedInfo.r_bottom_locked; text: backend.selectedInfo.r_bottom_m === undefined ? "" : Number(backend.selectedInfo.r_bottom_m).toFixed(2); onActiveFocusChanged: backend.setInputEditing(activeFocus); onEditingFinished: backend.setGeometry(backend.selectedUid, text, fRt.text, fH.text) }
                            }
                        }
                        Row { spacing: 6
                            Text { text: "顶半径 r↑" + (backend.selectedInfo.r_top_locked ? " · 已连接锁定" : ""); width: 112; color: backend.selectedInfo.r_top_locked ? Theme.textDisabled : Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 10; anchors.verticalCenter: parent.verticalCenter }
                            Rectangle { width: 80; height: 24; color: Theme.ink; border.width: 1; border.color: fRt.activeFocus ? Theme.accent : Theme.line
                                TextInput { id: fRt; anchors.fill: parent; anchors.leftMargin: 5; verticalAlignment: TextInput.AlignVCenter; color: enabled ? Theme.text : Theme.textDisabled; font.family: Theme.fontNumeric; font.pixelSize: 11; enabled: backend.serviceReady && !backend.selectedInfo.geometry_locked && !backend.selectedInfo.r_top_locked; text: backend.selectedInfo.r_top_m === undefined ? "" : Number(backend.selectedInfo.r_top_m).toFixed(2); onActiveFocusChanged: backend.setInputEditing(activeFocus); onEditingFinished: backend.setGeometry(backend.selectedUid, fRb.text, text, fH.text) }
                            }
                        }
                        Row { spacing: 6
                            Text { text: "高度 h" + (backend.selectedInfo.height_locked ? " · 两端锁定" : ""); width: 112; color: backend.selectedInfo.height_locked ? Theme.textDisabled : Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 10; anchors.verticalCenter: parent.verticalCenter }
                            Rectangle { width: 80; height: 24; color: Theme.ink; border.width: 1; border.color: fH.activeFocus ? Theme.accent : Theme.line
                                TextInput { id: fH; anchors.fill: parent; anchors.leftMargin: 5; verticalAlignment: TextInput.AlignVCenter; color: enabled ? Theme.text : Theme.textDisabled; font.family: Theme.fontNumeric; font.pixelSize: 11; enabled: backend.serviceReady && !backend.selectedInfo.geometry_locked && !backend.selectedInfo.height_locked; text: backend.selectedInfo.height_m === undefined ? "" : Number(backend.selectedInfo.height_m).toFixed(2); onActiveFocusChanged: backend.setInputEditing(activeFocus); onEditingFinished: backend.setGeometry(backend.selectedUid, fRb.text, fRt.text, text) }
                            }
                            SquareButton { width: 96; height: 24; text: "提交 set_geometry"; primary: true; enabled: backend.serviceReady && !backend.selectedInfo.geometry_locked; onClicked: backend.setGeometry(backend.selectedUid, fRb.text, fRt.text, fH.text) }
                        }
                    }
                }

                // engine hint
                Rectangle {
                    visible: backend.selectedIsEngine
                    width: parent.width; height: 28; color: Theme.inkSunken; border.width: 1; border.color: Theme.line
                    Text { x: 8; anchors.verticalCenter: parent.verticalCenter; text: "发动机：无自由造型手柄；外形/摆管由核心 engine_geometry 与 pivot/exit 决定"; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 10; width: parent.width - 16; wrapMode: Text.WordWrap }
                }

                // property groups (all returned by core catalog/analysis)
                Repeater {
                    model: backend.inspectorGroups
                    delegate: Rectangle {
                        width: inspCol.width
                        height: grpCol.implicitHeight + 28
                        color: Theme.inkSunken; border.width: 1; border.color: Theme.line; radius: 0
                        Rectangle { x: 0; y: 0; width: parent.width; height: 24; color: Theme.inkElevated
                            Text { x: 8; anchors.verticalCenter: parent.verticalCenter; text: (modelData.open ? "▾ " : "▸ ") + modelData.group; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 11; font.weight: Font.DemiBold }
                            MouseArea { anchors.fill: parent; onClicked: backend.toggleGroup(modelData.group) }
                        }
                        Column {
                            id: grpCol
                            x: 8; y: 30; width: parent.width - 16; spacing: 4
                            Repeater {
                                model: modelData.fields
                                delegate: Rectangle {
                                    width: grpCol.width; height: 26; color: "transparent"
                                    Text { x: 0; anchors.verticalCenter: parent.verticalCenter; width: 112; text: modelData.label; color: modelData.editable ? Theme.textSecondary : Theme.textDisabled; font.family: Theme.fontFamily; font.pixelSize: 11; elide: Text.ElideRight }
                                    Rectangle {
                                        x: 114; width: parent.width - 160; height: 22; color: Theme.ink; border.width: 1; border.color: fieldInput.activeFocus ? Theme.accent : Theme.line
                                        Text {
                                            visible: !modelData.editable
                                            anchors.left: parent.left; anchors.leftMargin: 6; anchors.verticalCenter: parent.verticalCenter
                                            text: (modelData.value === null || modelData.value === undefined ? "—" : modelData.value) + (modelData.unit ? " " + modelData.unit : "")
                                            color: Theme.textDisabled; font.family: Theme.fontNumeric; font.pixelSize: 10
                                        }
                                        TextInput {
                                            id: fieldInput
                                            visible: modelData.editable
                                            anchors.fill: parent; anchors.leftMargin: 5; anchors.rightMargin: 4
                                            verticalAlignment: TextInput.AlignVCenter
                                            color: Theme.text; font.family: Theme.fontNumeric; font.pixelSize: 11
                                            text: modelData.value === null || modelData.value === undefined ? "" : String(modelData.value)
                                            onActiveFocusChanged: backend.setInputEditing(activeFocus)
                                            onEditingFinished: backend.setProperty(backend.selectedUid, modelData.key, text)
                                        }
                                    }
                                    Text { anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter; width: 44; horizontalAlignment: Text.AlignRight; text: modelData.unit || ""; color: Theme.textTertiary; font.family: Theme.fontNumeric; font.pixelSize: 9 }
                                    MouseArea {
                                        visible: modelData.editable
                                        width: 22; height: 22; x: parent.width - 22; anchors.verticalCenter: parent.verticalCenter
                                        Text { anchors.centerIn: parent; text: "+"; color: Theme.accentBright; font.family: Theme.fontNumeric; font.pixelSize: 14 }
                                        onClicked: {
                                            var step = Number(modelData.step || 0.5)
                                            var nv = Number(modelData.value) + step
                                            backend.setProperty(backend.selectedUid, modelData.key, nv)
                                        }
                                    }
                                }
                            }
                            Row {
                                visible: modelData.hasAdvanced
                                spacing: 6
                                SquareButton { width: 116; height: 21; text: modelData.advancedOpen ? "▾ 收起高级参数" : "▸ 展开高级参数"; onClicked: backend.toggleAdvanced(modelData.group) }
                            }
                            Repeater {
                                model: modelData.advancedFields
                                delegate: Rectangle {
                                    width: grpCol.width; height: 24; color: "transparent"
                                    Text { x: 0; anchors.verticalCenter: parent.verticalCenter; width: 112; text: modelData.label + (modelData.advanced ? " *" : ""); color: modelData.editable ? Theme.textSecondary : Theme.textDisabled; font.family: Theme.fontFamily; font.pixelSize: 10; elide: Text.ElideRight }
                                    Text { x: 114; anchors.verticalCenter: parent.verticalCenter; text: (modelData.value === null || modelData.value === undefined ? "—" : modelData.value) + (modelData.unit ? " " + modelData.unit : ""); color: Theme.textDisabled; font.family: Theme.fontNumeric; font.pixelSize: 10 }
                                }
                            }
                        }
                    }
                }

                Row { spacing: 6
                    SquareButton { width: 110; height: 24; text: backend.pendingMove ? "取消移动" : "移动到节点"; enabled: backend.selectedUid > 0; active: backend.pendingMove; onClicked: { if (backend.pendingMove) backend.cancelMove(); else backend.startMoveSelected() } }
                    SquareButton { width: 90; height: 24; text: "删除零件"; danger: true; enabled: backend.selectedUid > 0; onClicked: backend.removeSelected() }
                }
            }
        }
    }

    // ------------------------------------------------------------------ right bottom: summary + validation
    FloatingPanel {
        id: summaryPanel
        panelId: "summary"; title: "统计与校验"; subtitle: "core analysis"
        fallback: ({ "x": 1092, "y": 474, "w": 334, "h": 316, "collapsed": false, "visible": true, "z": 3, "snap": "right" })
        forceHidden: !backend.panelsVisible
        minW: 270; minH: 130
        Flickable {
            anchors.fill: parent; anchors.margins: 8; clip: true
            contentWidth: width; contentHeight: sumCol.implicitHeight
            Column {
                id: sumCol
                width: parent.width; spacing: 3
                Repeater {
                    model: backend.summaryRows
                    delegate: Rectangle {
                        width: sumCol.width; height: 21
                        color: index % 2 === 0 ? "transparent" : "#0A1016"
                        Text { x: 2; anchors.verticalCenter: parent.verticalCenter; text: modelData.label; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 10 }
                        Text { anchors.right: parent.right; anchors.rightMargin: 2; anchors.verticalCenter: parent.verticalCenter; text: modelData.value; color: Theme.text; font.family: Theme.fontNumeric; font.pixelSize: 10 }
                    }
                }
                Rectangle { width: parent.width; height: 1; color: Theme.line; visible: backend.validationErrors.length > 0 || backend.validationWarnings.length > 0 }
                Repeater {
                    model: backend.validationErrors
                    delegate: Rectangle {
                        width: sumCol.width; height: errTxt.implicitHeight + 8; color: "#2A1113"; border.width: 1; border.color: Theme.danger
                        Text { id: errTxt; x: 6; y: 4; width: parent.width - 12; text: "✕ " + modelData; color: Theme.danger; font.family: Theme.fontFamily; font.pixelSize: 10; wrapMode: Text.WordWrap }
                    }
                }
                Repeater {
                    model: backend.validationWarnings
                    delegate: Rectangle {
                        width: sumCol.width; height: warnTxt.implicitHeight + 8; color: "#2A2314"; border.width: 1; border.color: Theme.warning
                        Text { id: warnTxt; x: 6; y: 4; width: parent.width - 12; text: "△ " + modelData; color: Theme.warning; font.family: Theme.fontFamily; font.pixelSize: 10; wrapMode: Text.WordWrap }
                    }
                }
            }
        }
    }

    // ------------------------------------------------------------------ top-level overlays (in-window only)
    // path dialog for open/save-as (no native file dialog!)
    Rectangle {
        visible: page.openDialog !== ""
        anchors.fill: parent; color: "#06090D"; opacity: 0.72; z: 95
        MouseArea { anchors.fill: parent; onClicked: { } }
    }
    Rectangle {
        visible: page.openDialog !== ""
        anchors.centerIn: parent; width: 640; height: 190
        color: Theme.ink; border.width: 1; border.color: Theme.accent; radius: 0; z: 96
        Rectangle { width: parent.width; height: 2; color: Theme.accent }
        Text { x: 18; y: 14; text: page.openDialog === "open" ? "打开原生载具路径（交给核心 craft-serve open）" : "另存为原生包路径（交给核心 save_as）"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 14; font.weight: Font.DemiBold }
        Rectangle { x: 18; y: 56; width: parent.width - 36; height: 32; color: Theme.inkSunken; border.width: 1; border.color: pathInput.activeFocus ? Theme.accent : Theme.line
            TextInput {
                id: pathInput; anchors.fill: parent; anchors.leftMargin: 8; anchors.rightMargin: 8; verticalAlignment: TextInput.AlignVCenter
                color: Theme.text; font.family: Theme.fontNumeric; font.pixelSize: 12
                text: page.openDialog === "saveas" ? page.saveAsPath : page.openDialogPath
                onTextEdited: { if (page.openDialog === "saveas") page.saveAsPath = text; else page.openDialogPath = text }
                onActiveFocusChanged: backend.setInputEditing(activeFocus)
                Keys.onReturnPressed: page.confirmPathDialog()
                Keys.onEscapePressed: { backend.setInputEditing(false); page.openDialog = "" }
            }
        }
        Row { x: 18; y: parent.height - 42; spacing: 8
            SquareButton { width: 96; height: 28; text: "确认"; primary: true; onClicked: page.confirmPathDialog() }
            SquareButton { width: 76; height: 28; text: "取消"; onClicked: { backend.setInputEditing(false); page.openDialog = "" } }
        }
        Text { x: 130; y: parent.height - 34; text: "路径解析与读写全部在核心；UI 不本地改 JSON"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 11 }
    }
    function confirmPathDialog() {
        var mode = page.openDialog
        var p = mode === "saveas" ? page.saveAsPath : page.openDialogPath
        backend.setInputEditing(false)
        page.openDialog = ""
        if (mode === "saveas") backend.saveAs(p)
        else backend.openPath(p)
    }

    // confirm modal (remove cascade etc)
    Rectangle { visible: backend.confirmOpen; anchors.fill: parent; color: "#06090D"; opacity: 0.74; z: 97 }
    Rectangle {
        visible: backend.confirmOpen
        anchors.centerIn: parent; width: 500; height: 186
        color: Theme.ink; border.width: 1; border.color: Theme.warning; radius: 0; z: 98
        Rectangle { x: 0; y: 0; width: 4; height: parent.height; color: Theme.warning }
        Text { x: 20; y: 16; text: backend.confirmTitle; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 15; font.weight: Font.DemiBold }
        Text { x: 20; y: 54; width: parent.width - 40; text: backend.confirmText; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 12; wrapMode: Text.WordWrap }
        Row { x: 20; y: parent.height - 42; spacing: 10
            SquareButton { width: 96; height: 28; text: "确认执行"; danger: true; onClicked: backend.confirmYes() }
            SquareButton { width: 80; height: 28; text: "取消"; onClicked: backend.confirmCancel() }
        }
    }

    // help overlay
    Rectangle {
        visible: backend.helpOpen; anchors.centerIn: parent; width: 650; height: 400
        color: Theme.ink; border.width: 1; border.color: Theme.accent; radius: 0; z: 98
        Rectangle { width: parent.width; height: 28; color: Theme.inkElevated }
        Text { x: 12; y: 6; text: "设计页帮助 · 3D 参数化拼装"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 13; font.weight: Font.DemiBold }
        SquareButton { anchors.right: parent.right; anchors.rightMargin: 4; y: 3; width: 40; height: 22; text: "×"; onClicked: backend.closeOverlays() }
        Column { x: 18; y: 42; width: parent.width - 36; spacing: 9
            Text { width: parent.width; text: "· 零件库只展示核心 catalog 返回的 mvp_visible 三件：控制舱 ctrl_uncrewed / 储罐 tank_steel_kerolox / 发动机 engine_kerolox_liquid。"; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 12; wrapMode: Text.WordWrap }
            Text { width: parent.width; text: "· 添加：先点选已有零件上的节点（菱形标记），再点库中零件；或从库中直接按住拖到节点；松手/确认后调用核心 add_part。已有根载具时不能直接放新控制舱根。"; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 12; wrapMode: Text.WordWrap }
            Text { width: parent.width; text: "· 造型：选中控制舱/储罐后，视口出现顶/底半径环与高度手柄；径向向外拖增大半径，向上拖增高；手柄跟鼠标走，到目录边界停住并提示；松手/节流调用 set_geometry，失败回滚。连接半径不匹配允许（核心给 warning）。"; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 12; wrapMode: Text.WordWrap }
            Text { width: parent.width; text: "· 发动机：无自由造型手柄；在属性面板编辑 max_gimbal_deg、nozzle_length_m 等目录可编辑项，核心返回新质量/质心/Isp/推力/engine_geometry。"; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 12; wrapMode: Text.WordWrap }
            Text { width: parent.width; text: "· 快捷键：Ctrl+Z 撤销 / Ctrl+Y 重做 / Ctrl+S 保存 / Ctrl+T 保存后同窗口试飞 / Delete 删除选中（带确认）/ Tab 隐藏浮窗 / F 聚焦或复位 / 右键环绕 / 中键平移 / 滚轮缩放 / 双击复位。"; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 12; wrapMode: Text.WordWrap }
            Text { width: parent.width; text: "· 统计、HP、Stage、校验全部来自核心返回；设计器不预扣 HP、不本地改 JSON、不计算物理。"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 12; wrapMode: Text.WordWrap }
        }
    }
    // settings overlay
    Rectangle {
        visible: backend.settingsOpen; anchors.centerIn: parent; width: 560; height: 230
        color: Theme.ink; border.width: 1; border.color: Theme.lineStrong; radius: 0; z: 98
        Rectangle { width: parent.width; height: 28; color: Theme.inkElevated }
        Text { x: 12; y: 6; text: "设计页设置"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 13; font.weight: Font.DemiBold }
        SquareButton { anchors.right: parent.right; anchors.rightMargin: 4; y: 3; width: 40; height: 22; text: "×"; onClicked: backend.closeOverlays() }
        Column { x: 18; y: 42; width: parent.width - 36; spacing: 10
            Text { text: backend.serviceStatus + " · " + backend.serviceDetail; color: backend.serviceReady ? Theme.textSecondary : Theme.danger; font.family: Theme.fontFamily; font.pixelSize: 12; wrapMode: Text.WordWrap; width: parent.width }
            Text { text: "布局持久化文件：layout_v4_design.json（浮窗拖动/折叠/隐藏/吸附自动保存）。"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 12; width: parent.width; wrapMode: Text.WordWrap }
            Text { text: "飞行键位改键在飞行页的「设置」浮窗中完成，保存到 ui_settings.json；设计页快捷键固定为 Ctrl+Z/Y/S/T、Delete、Tab、F。"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 12; width: parent.width; wrapMode: Text.WordWrap }
        }
    }

    // toast
    Rectangle {
        id: toast
        visible: false
        width: Math.min(page.width - 80, toastText.implicitWidth + 34); height: 34
        anchors.horizontalCenter: parent.horizontalCenter; y: parent.height - 54
        color: Theme.inkFloat; border.width: 1; border.color: Theme.toneColor(backend.toastTone); radius: 0; z: 120
        Text { id: toastText; anchors.centerIn: parent; text: backend.toastText; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 12 }
    }
    Timer { id: toastTimer; interval: 3200; onTriggered: toast.visible = false }
    Connections {
        target: backend
        function onToastPosted(t, tone) { toast.visible = true; toastTimer.restart() }
    }

    onWidthChanged: { if (backend) backend.resizeScene(width, height); if (backend) backend.onPageResized(width, height) }
    onHeightChanged: { if (backend) backend.resizeScene(width, height); if (backend) backend.onPageResized(width, height) }
    Component.onCompleted: forceActiveFocus()
}
