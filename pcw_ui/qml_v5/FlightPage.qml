import QtQuick
import "../qml"

// PCWEngine v5 Flight page — single-window page, ship/planet views share PlanetRenderer + LOD.
// HUD = bottom main instrument strip + collapsed detail; all values from core Derived/trajectory.
Item {
    id: page
    anchors.fill: parent
    focus: true

    readonly property var tel: backend.telemetry || ({})
    property bool panelMenuOpen: false

    Scene3D {
        id: scene3d
        anchors.fill: parent
        z: 0
        visible: backend.isShipView
        sceneBridge: backend ? backend.sceneBridge : null
    }

    // planet view: full-screen shared procedural PlanetRenderer (core trajectory only)
    PlanetRenderer {
        id: planetRenderer
        anchors.fill: parent
        z: 0
        visible: backend.isPlanetView
        mode: "planet"
        payload: backend.planetPayload || ({})
        lod: backend.planetPayload && backend.planetPayload.lod ? String(backend.planetPayload.lod) : "l3"
    }

    // ship view: compact planet context using the same renderer + altitude LOD
    Rectangle {
        visible: backend.isShipView && backend.serviceReady
        anchors.right: parent.right; anchors.rightMargin: 16
        anchors.bottom: parent.bottom; anchors.bottomMargin: 104
        width: 286; height: 158; radius: 0
        color: "#050B12"; border.width: 1; border.color: Theme.line; z: 5
        clip: true
        PlanetRenderer {
            anchors.fill: parent
            mode: "ship"
            payload: backend.planetPayload || ({})
            lod: backend.planetPayload && backend.planetPayload.lod ? String(backend.planetPayload.lod) : "l0"
        }
        Rectangle { width: 4; height: parent.height; color: Theme.accent }
        Text { x: 10; y: parent.height - 20; text: "飞船视图 · 星球 LOD · 轨迹/高度来自核心"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 9 }
    }

    Item {
        anchors.fill: parent; z: 1
        visible: backend.isShipView && backend.ringsVisible
        RingsOverlay { anchors.fill: parent; sceneBridge: backend ? backend.sceneBridge : null }
    }

    // v7 damage overlay: world-anchored HP labels projected from 3D each frame (alive parts only)
    Item {
        id: damageOverlayLayer
        anchors.fill: parent; z: 3
        visible: backend.isShipView && backend.damageOverlay
        Repeater {
            model: backend.overlayLabels || []
            delegate: Rectangle {
                x: Number(modelData.x !== undefined ? modelData.x : 4)
                y: Number(modelData.y !== undefined ? modelData.y : 52)
                width: Number(modelData.w !== undefined ? modelData.w : 96)
                height: Number(modelData.h !== undefined ? modelData.h : 18)
                radius: 0
                color: "#D0081018"; border.width: 1; border.color: modelData.color || Theme.line
                Rectangle { x: 0; y: 0; width: 3; height: parent.height; color: modelData.color || Theme.line }
                Text { id: lblTxt; x: 7; anchors.verticalCenter: parent.verticalCenter; width: parent.width - 10; elide: Text.ElideRight
                    text: (modelData.text || "") + " · " + (modelData.state || ""); color: Theme.text; font.family: Theme.fontNumeric; font.pixelSize: 9 }
            }
        }
        // legend (self-explanatory)
        Rectangle {
            x: 12; y: 52; width: legend.implicitWidth + 16; height: 22; color: "#CC081018"; border.width: 1; border.color: Theme.line; visible: (backend.overlayLabels || []).length > 0
            Text { id: legend; anchors.centerIn: parent; text: "损伤叠加 F6：绿 ≥70% · 黄 35–70% · 红 <35% · 点击零件查看详情"; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 9 }
        }
    }

    // v7 part detail (single window, fixed overlay; click blank or × closes)
    Rectangle {
        id: partDetailPanel
        property var pd: backend.partDetail || ({})
        visible: backend.isShipView && Object.keys(pd).length > 0
        x: parent.width - width - 12; y: 56; width: 328
        height: detailCol.implicitHeight + 36; radius: 0; z: 42
        color: "#E60A1016"; border.width: 1; border.color: Theme.accentBright
        Rectangle { width: 4; height: parent.height; color: Theme.accent }
        // Consume clicks/hover/wheel over the panel body so they never fall through to viewMouse.
        MouseArea {
            anchors.fill: parent; z: 0
            acceptedButtons: Qt.AllButtons
            hoverEnabled: true
            preventStealing: true
            onPressed: function(mouse) { mouse.accepted = true }
            onReleased: function(mouse) { mouse.accepted = true }
            onPositionChanged: function(mouse) { mouse.accepted = true }
            onWheel: function(wheel) { wheel.accepted = true }
        }
        Rectangle { x: 8; y: 6; width: parent.width - 16; height: 20; color: Theme.inkElevated
            Text { x: 4; anchors.verticalCenter: parent.verticalCenter; text: "零件详情 · #" + (partDetailPanel.pd.uid !== undefined ? partDetailPanel.pd.uid : "?") + " · " + (partDetailPanel.pd.status || ""); color: partDetailPanel.pd.tone || Theme.text; font.family: Theme.fontFamily; font.pixelSize: 11; font.weight: Font.DemiBold }
            SquareButton { anchors.right: parent.right; width: 38; height: 18; text: "关闭"; onClicked: backend.selectPartByUid(-1) }
        }
        Column {
            id: detailCol; x: 12; y: 32; width: parent.width - 24; spacing: 3
            Repeater { model: partDetailPanel.pd.lines || []
                delegate: Text { width: detailCol.width; text: modelData; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 10; wrapMode: Text.Wrap }
            }
        }
    }

    MouseArea {
        id: viewMouse
        anchors.fill: parent; z: 2
        acceptedButtons: Qt.LeftButton | Qt.RightButton | Qt.MiddleButton
        hoverEnabled: true
        onPressed: function(mouse) {
            page.forceActiveFocus()
            var bn = mouse.button === Qt.LeftButton ? "left" : (mouse.button === Qt.RightButton ? "right" : "middle")
            backend.mousePress(mouse.x, mouse.y, bn)
        }
        onPositionChanged: function(mouse) { if (pressed) backend.mouseMove(mouse.x, mouse.y); else backend.mouseHover(mouse.x, mouse.y) }
        onReleased: function(mouse) {
            var bn = mouse.button === Qt.LeftButton ? "left" : (mouse.button === Qt.RightButton ? "right" : "middle")
            backend.mouseRelease(mouse.x, mouse.y, bn)
        }
        onWheel: function(wheel) { backend.mouseWheel(wheel.x, wheel.y, wheel.angleDelta.y / 120.0) }
        onDoubleClicked: function(mouse) { backend.mouseDoubleClick(mouse.x, mouse.y) }
    }

    // ---------------- top bar
    Rectangle { x: 0; y: 2; width: parent.width; height: 44; color: "#0A1016"; z: 30; border.width: 1; border.color: Theme.line; radius: 0 }
    Rectangle { x: 0; y: 2; width: 4; height: 44; color: Theme.accent; z: 31 }
    Row {
        x: 12; y: 10; height: 28; spacing: 6; z: 32
        SquareButton { width: 58; height: 26; text: "← 主页"; onClicked: backend.gotoHome() }
        SquareButton { visible: backend.fromDesign; width: 62; height: 26; text: "← 设计"; onClicked: backend.backToDesign() }
        Text { text: "PCW // FLIGHT v5"; color: Theme.accent; font.family: Theme.fontNumeric; font.pixelSize: 11; anchors.verticalCenter: parent.verticalCenter }
        Text { text: backend.title; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 12; font.weight: Font.DemiBold; width: Math.min(implicitWidth, 170); elide: Text.ElideRight; anchors.verticalCenter: parent.verticalCenter }
        Rectangle { visible: backend.mockMode; width: 82; height: 20; color: "#2B2317"; border.width: 1; border.color: Theme.prop; anchors.verticalCenter: parent.verticalCenter
            Text { anchors.centerIn: parent; text: "MOCK v5"; color: Theme.propBright; font.family: Theme.fontNumeric; font.pixelSize: 9 } }
        Rectangle { visible: !backend.serviceReady; width: 86; height: 20; color: "#2A1113"; border.width: 1; border.color: Theme.danger; anchors.verticalCenter: parent.verticalCenter
            Text { anchors.centerIn: parent; text: "核心未就绪"; color: Theme.danger; font.family: Theme.fontFamily; font.pixelSize: 9 } }
        Rectangle { visible: backend.serviceReady && !backend.hasControl; width: 158; height: 20; color: "#2A1113"; border.width: 1; border.color: Theme.danger; anchors.verticalCenter: parent.verticalCenter
            Text { anchors.centerIn: parent; text: "无控制 / 主控制器已毁"; color: Theme.danger; font.family: Theme.fontFamily; font.pixelSize: 9 } }
    }
    Row {
        anchors.right: parent.right; anchors.rightMargin: 10; y: 10; z: 32; spacing: 5
        Rectangle { width: 150; height: 26; color: Theme.inkSunken; border.width: 1; border.color: Theme.line; radius: 0
            Rectangle { x: 2; y: 2; width: 73; height: 22; radius: 0; color: backend.isShipView ? Theme.accentDim : "transparent"; border.width: 1; border.color: backend.isShipView ? Theme.accent : "transparent"
                Text { anchors.centerIn: parent; text: "飞船视图"; color: backend.isShipView ? Theme.text : Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 10 }
                MouseArea { anchors.fill: parent; onClicked: backend.setViewMode("ship") } }
            Rectangle { x: 75; y: 2; width: 73; height: 22; radius: 0; color: backend.isPlanetView ? Theme.accentDim : "transparent"; border.width: 1; border.color: backend.isPlanetView ? Theme.accent : "transparent"
                Text { anchors.centerIn: parent; text: "行星视图"; color: backend.isPlanetView ? Theme.text : Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 10 }
                MouseArea { anchors.fill: parent; onClicked: backend.setViewMode("planet") } }
        }
        SquareButton { width: 50; height: 26; text: backend.paused ? "继续" : "暂停"; active: backend.paused; onClicked: backend.togglePause() }
        SquareButton { width: 40; height: 26; text: Number(backend.timeScale).toFixed(0) + "×"; onClicked: backend.setTimeScale(backend.timeScale >= 10 ? 1 : (backend.timeScale >= 5 ? 10 : (backend.timeScale >= 2 ? 5 : 2))) }
        SquareButton { width: 48; height: 26; text: "复位"; enabled: backend.serviceReady; onClicked: backend.requestReset() }
        SquareButton { width: 46; height: 26; text: "浮窗"; active: backend.panelsVisible; onClicked: backend.togglePanels() }
        SquareButton { width: 62; height: 26; text: "浮窗菜单"; active: page.panelMenuOpen; onClicked: page.panelMenuOpen = !page.panelMenuOpen }
        SquareButton { width: 46; height: 26; text: "设置"; onClicked: backend.toggleSettings() }
        SquareButton { width: 88; height: 26; text: "损伤叠加:" + (backend.damageOverlay ? "开" : "关"); active: backend.damageOverlay; onClicked: backend.toggleDamageOverlay() }
        SquareButton { width: 46; height: 26; text: "帮助"; onClicked: backend.toggleHelp() }
    }

    // panel menu
    Rectangle {
        visible: page.panelMenuOpen
        anchors.right: parent.right; anchors.rightMargin: 10; y: 50
        width: 232; height: 230; color: Theme.ink; border.width: 1; border.color: Theme.lineStrong; radius: 0; z: 60
        Rectangle { width: parent.width; height: 24; color: Theme.inkElevated
            Text { x: 8; anchors.verticalCenter: parent.verticalCenter; text: "浮窗布局 / PANELS"; color: Theme.textSecondary; font.family: Theme.fontNumeric; font.pixelSize: 10 } }
        Column { x: 8; y: 30; width: parent.width - 16; spacing: 4
            Repeater {
                model: [ ["遥测", "telemetry"], ["飞行数据", "data"], ["部件 HP", "hp"], ["分级", "stage"], ["事件流", "events"], ["自由集合体", "freeAsm"] ]
                delegate: Row {
                    width: parent.width; spacing: 5
                    Text { text: modelData[0]; width: 80; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 11; anchors.verticalCenter: parent.verticalCenter }
                    SquareButton { width: 40; height: 21; text: "显示"; onClicked: {
                        backend.showPanels()
                        if (modelData[1] === "telemetry") telemetryPanel.showPanel()
                        else if (modelData[1] === "data") dataPanel.showPanel()
                        else if (modelData[1] === "hp") hpPanel.showPanel()
                        else if (modelData[1] === "stage") stagePanel.showPanel()
                        else if (modelData[1] === "events") eventsPanel.showPanel()
                        else freeAsmPanel.showPanel()
                    } }
                    SquareButton { width: 40; height: 21; text: "折叠"; onClicked: {
                        if (modelData[1] === "telemetry") telemetryPanel.toggleCollapsed()
                        else if (modelData[1] === "data") dataPanel.toggleCollapsed()
                        else if (modelData[1] === "hp") hpPanel.toggleCollapsed()
                        else if (modelData[1] === "stage") stagePanel.toggleCollapsed()
                        else if (modelData[1] === "events") eventsPanel.toggleCollapsed()
                        else freeAsmPanel.toggleCollapsed()
                    } }
                }
            }
            Row { spacing: 5
                SquareButton { width: 96; height: 23; text: "全部显示"; onClicked: { backend.showPanels(); telemetryPanel.showPanel(); dataPanel.showPanel(); hpPanel.showPanel(); stagePanel.showPanel(); eventsPanel.showPanel(); freeAsmPanel.showPanel() } }
                SquareButton { width: 70; height: 23; text: "重置布局"; onClicked: layout.resetLayout() }
            }
        }
    }

    // ---------------- floating panels (rectilinear, persisted layout)
    FloatingPanel {
        id: telemetryPanel
        panelId: "v5_telemetry"; title: "遥测"; subtitle: "Derived · core"
        fallback: ({ "x": 14, "y": 58, "w": 268, "h": 300, "collapsed": true, "visible": true, "z": 4 })
        forceHidden: !backend.panelsVisible
        minW: 220; minH: 120
        Flickable { anchors.fill: parent; anchors.margins: 8; clip: true; contentWidth: width; contentHeight: telCol.implicitHeight
            Column { id: telCol; width: parent.width; spacing: 3
                Repeater { model: backend.telemetryRows || []
                    delegate: Row { width: telCol.width
                        Text { width: parent.width * 0.45; text: modelData.label; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 10 }
                        Text { width: parent.width * 0.55; text: modelData.value; color: Theme.text; font.family: Theme.fontNumeric; font.pixelSize: 10; horizontalAlignment: Text.AlignRight }
                    }
                }
            }
        }
    }
    FloatingPanel {
        id: dataPanel
        panelId: "v5_data"; title: "飞行数据"; subtitle: "核心 Derived"
        fallback: ({ "x": 14, "y": 366, "w": 268, "h": 230, "collapsed": true, "visible": true, "z": 5 })
        forceHidden: !backend.panelsVisible
        minW: 220; minH: 110
        Column { x: 8; y: 8; width: parent.width - 16; spacing: 4
            Text { width: parent.width; text: "速度 " + (tel.speedText || "—") + " · 垂直 " + (tel.verticalSpeedSignedText || "—"); color: Theme.text; font.family: Theme.fontNumeric; font.pixelSize: 10; wrapMode: Text.Wrap }
            Text { width: parent.width; text: "地表速度 " + (tel.surfaceSpeedText || "—") + " · 轨道 " + (tel.orbitalSpeedText || "—"); color: Theme.textSecondary; font.family: Theme.fontNumeric; font.pixelSize: 10; wrapMode: Text.Wrap }
            Text { width: parent.width; text: "姿态 " + (tel.targetText || "—"); color: Theme.textSecondary; font.family: Theme.fontNumeric; font.pixelSize: 10; wrapMode: Text.Wrap }
            Text { width: parent.width; text: "质心 " + (tel.comLocalText || "—"); color: Theme.textTertiary; font.family: Theme.fontNumeric; font.pixelSize: 9; wrapMode: Text.Wrap }
            Text { width: parent.width; text: "位置 " + (tel.positionText || "—"); color: Theme.textTertiary; font.family: Theme.fontNumeric; font.pixelSize: 9; wrapMode: Text.Wrap }
            Text { width: parent.width; text: "相机锁定瞬时质心（仅环绕/缩放）"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 9; wrapMode: Text.Wrap }
        }
    }
    FloatingPanel {
        id: hpPanel
        panelId: "v5_hp"; title: "部件 HP"; subtitle: "Derived.parts · core"
        fallback: ({ "x": 14, "y": 58, "w": 286, "h": 246, "collapsed": true, "visible": true, "z": 7, "snap": "left" })
        forceHidden: !backend.panelsVisible
        minW: 230; minH: 110
        Flickable { anchors.fill: parent; anchors.margins: 8; clip: true; contentWidth: width; contentHeight: hpCol.implicitHeight
            Column { id: hpCol; width: parent.width; spacing: 6
                Text { width: parent.width; text: "HP 取核心 Derived.parts/assemblies；UI 不预扣、不本地判定损毁（F6 叠加层只读）"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 10; wrapMode: Text.Wrap }
                Repeater { model: backend.hpModel || []
                    delegate: Rectangle {
                        width: hpCol.width; height: 42; color: Theme.inkSunken; border.width: 1; border.color: modelData.destroyed ? Theme.danger : Theme.line; radius: 0
                        Rectangle { x: 0; y: 0; width: 3; height: parent.height; color: modelData.barColor }
                        Text { x: 9; y: 6; text: "#" + modelData.uid + " " + modelData.name; color: modelData.destroyed ? Theme.textDisabled : Theme.text; font.family: Theme.fontFamily; font.pixelSize: 11; font.weight: Font.DemiBold }
                        Text { anchors.right: parent.right; anchors.rightMargin: 8; y: 6; text: modelData.statusText; color: modelData.barColor; font.family: Theme.fontFamily; font.pixelSize: 10 }
                        Rectangle { x: 9; y: 24; width: parent.width - 18; height: 5; color: "#1A232E"; radius: 0
                            Rectangle { width: parent.width * Math.max(0, Math.min(1, Number(modelData.pct) / 100.0)); height: parent.height; color: modelData.barColor; radius: 0 } }
                        Text { x: 9; y: 31; text: "HP " + modelData.hp + " / " + modelData.maxHp + (modelData.assemblyId !== null && modelData.assemblyId !== undefined ? " · 集合体 #" + modelData.assemblyId : " · 不属于任何集合体"); color: Theme.textTertiary; font.family: Theme.fontNumeric; font.pixelSize: 9 }
                    }
                }
            }
        }
    }
    FloatingPanel {
        id: stagePanel
        panelId: "v5_stage"; title: "分级"; subtitle: "核心返回"
        fallback: ({ "x": 14, "y": 58, "w": 258, "h": 240, "collapsed": true, "visible": true, "z": 8, "snap": "left" })
        forceHidden: !backend.panelsVisible
        minW: 200; minH: 100
        Column { x: 8; y: 8; width: parent.width - 16; spacing: 5
            Text { width: parent.width; text: backend.stageText; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 12; font.weight: Font.DemiBold; wrapMode: Text.Wrap }
            Rectangle { width: parent.width; height: 26; color: Theme.selectFill; border.width: 1; border.color: Theme.accent
                Text { anchors.centerIn: parent; text: "Space · 激活下一级（发核心）"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 10 }
                MouseArea { anchors.fill: parent; onClicked: backend.stageActivate() } }
            Text { width: parent.width; text: "UI 不自动切级 / 不自主关机"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 9; wrapMode: Text.Wrap }
        }
    }
    FloatingPanel {
        id: eventsPanel
        panelId: "v5_events"; title: "事件流"; subtitle: "核心真实事件"
        fallback: ({ "x": 14, "y": 58, "w": 292, "h": 246, "collapsed": true, "visible": true, "z": 9, "snap": "left" })
        forceHidden: !backend.panelsVisible
        minW: 230; minH: 110
        Flickable { anchors.fill: parent; anchors.margins: 8; clip: true; contentWidth: width; contentHeight: evCol.implicitHeight
            Column { id: evCol; width: parent.width; spacing: 4
                Repeater { model: (backend.eventsModel || []).slice(0, 24)
                    delegate: Rectangle { width: evCol.width; height: evTxt.implicitHeight + 8; color: Theme.inkSunken; border.width: 0
                        Rectangle { x: 0; y: 0; width: 3; height: parent.height; color: modelData.tone || Theme.textTertiary }
                        Text { id: evTxt; x: 8; y: 4; width: parent.width - 12; text: (modelData.timeText || "") + " · " + modelData.label + " " + modelData.text; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 10; wrapMode: Text.Wrap }
                    }
                }
                Text { visible: (backend.eventsModel || []).length === 0; width: parent.width; text: "暂无核心事件"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 10 }
            }
        }
    }
    FloatingPanel {
        id: freeAsmPanel
        panelId: "v5_freeAsm"; title: "集合体 / 碎片"; subtitle: "主集合体 + 自由集合体（不并入主 HUD）"
        fallback: ({ "x": 14, "y": 372, "w": 292, "h": 196, "collapsed": true, "visible": true, "z": 6 })
        forceHidden: !backend.panelsVisible || (backend.assemblies || []).length === 0
        minW: 220; minH: 100
        Flickable { anchors.fill: parent; anchors.margins: 8; clip: true; contentWidth: width; contentHeight: faCol.implicitHeight
            Column { id: faCol; width: parent.width; spacing: 4
                Text { width: parent.width; text: "子集合体独立 6-DOF、无控制权；质量不计入主 HUD；落地状态取核心 Derived"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 9; wrapMode: Text.Wrap }
                Repeater { model: backend.assemblies || []
                    delegate: Rectangle { width: faCol.width; height: 46; color: Theme.inkSunken; border.width: 1; border.color: modelData.alive ? Theme.line : Theme.danger
                        Text { x: 6; y: 4; text: (modelData.primary ? "主集合体 #" : "自由集合体 #") + modelData.id + (modelData.controlled ? " · 控制中" : " · 无控") + (modelData.alive ? "" : " · 已损毁"); color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 10 }
                        Text { x: 6; y: 18; text: "零件 " + (modelData.part_uids || []).length + " 个 · 质量 " + Number(modelData.mass_kg || 0).toFixed(1) + " kg · " + (modelData.on_ground ? "已落地" : "空中") + " · ALT " + Number(modelData.min_altitude_m || 0).toFixed(1) + " m"; color: Theme.textTertiary; font.family: Theme.fontNumeric; font.pixelSize: 9 }
                        Text { x: 6; y: 31; text: "控制能力 " + (modelData.control_capable ? "有" : "无") + " · 控制器 " + JSON.stringify(modelData.controller_uids || []) + (modelData.reference_area_m2 !== undefined ? " · 迎风面积 " + Number(modelData.reference_area_m2 || 0).toFixed(2) + " m²" : ""); color: Theme.textTertiary; font.family: Theme.fontNumeric; font.pixelSize: 8 }
                    }
                }
            }
        }
    }
    FloatingPanel {
        id: planetPanel
        panelId: "v5_planet"; title: "轨道轨迹"; subtitle: "trajectory · core"
        fallback: ({ "x": 14, "y": 58, "w": 310, "h": 248, "collapsed": true, "visible": true, "z": 12 })
        forceHidden: !backend.isPlanetView || !backend.panelsVisible
        minW: 240; minH: 120
        Column { x: 8; y: 8; width: parent.width - 16; spacing: 4
            Repeater { model: backend.trajectoryRows || []
                delegate: Rectangle { width: parent.width; height: 22; color: index % 2 === 0 ? "transparent" : "#0A1016"
                    Text { x: 2; anchors.verticalCenter: parent.verticalCenter; text: modelData.label; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 10 }
                    Text { anchors.right: parent.right; anchors.rightMargin: 2; anchors.verticalCenter: parent.verticalCenter; text: modelData.value; color: Theme.text; font.family: Theme.fontNumeric; font.pixelSize: 10 }
                }
            }
            Rectangle { width: parent.width; height: 1; color: Theme.line }
            Text { width: parent.width; text: backend.trajectoryReady ? "数值全部来自核心 trajectory 查询；UI 不做轨道计算。" : backend.trajectoryMessage; color: backend.trajectoryReady ? Theme.textTertiary : Theme.warning; font.family: Theme.fontFamily; font.pixelSize: 10; wrapMode: Text.Wrap }
            Text { width: parent.width; text: "低空：局部放大/明确标注高度夸张；标签避让由核心 payload 布局。"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 9; wrapMode: Text.Wrap }
        }
    }

    // ---------------- bottom main instrument HUD strip (always visible)
    Rectangle {
        id: hudBar
        visible: backend.serviceReady && backend.isShipView
        anchors.bottom: parent.bottom; anchors.bottomMargin: 14
        anchors.horizontalCenter: parent.horizontalCenter
        width: Math.min(page.width - 32, 980); height: 84
        color: Theme.inkFloat; border.width: 1; border.color: Theme.lineStrong; radius: 0; z: 25
        Rectangle { width: 4; height: parent.height; color: tel.engineAccent || Theme.textTertiary }
        // top row: primary metrics
        Row {
            x: 16; y: 8; spacing: 22
            Column { spacing: 1
                Text { text: "TIME"; color: Theme.textTertiary; font.family: Theme.fontNumeric; font.pixelSize: 8 }
                Text { text: tel.timeText || "T+—"; color: Theme.text; font.family: Theme.fontNumeric; font.pixelSize: 16; font.weight: Font.DemiBold }
            }
            Column { spacing: 1
                Text { text: "ALTITUDE"; color: Theme.textTertiary; font.family: Theme.fontNumeric; font.pixelSize: 8 }
                Text { text: tel.altitudeText || "—"; color: Theme.text; font.family: Theme.fontNumeric; font.pixelSize: 16; font.weight: Font.DemiBold }
            }
            Column { spacing: 1
                Text { text: "SPEED（核心口径）"; color: Theme.textTertiary; font.family: Theme.fontNumeric; font.pixelSize: 8 }
                Text { text: tel.speedText || "—"; color: Theme.text; font.family: Theme.fontNumeric; font.pixelSize: 16; font.weight: Font.DemiBold }
            }
            Column { spacing: 1
                Text { text: "VERTICAL"; color: Theme.textTertiary; font.family: Theme.fontNumeric; font.pixelSize: 8 }
                Text { text: tel.verticalSpeedSignedText || "—"; color: Theme.text; font.family: Theme.fontNumeric; font.pixelSize: 16; font.weight: Font.DemiBold }
            }
            Column { spacing: 1
                Text { text: "ATTITUDE"; color: Theme.textTertiary; font.family: Theme.fontNumeric; font.pixelSize: 8 }
                Text { text: "HDG " + (tel.headingText || "—") + " · " + (tel.tiltText || "—"); color: Theme.text; font.family: Theme.fontNumeric; font.pixelSize: 13; font.weight: Font.DemiBold }
            }
            Column { spacing: 1
                Text { text: "STAGE"; color: Theme.textTertiary; font.family: Theme.fontNumeric; font.pixelSize: 8 }
                Text { text: backend.stageText || "—"; color: Theme.accentBright; font.family: Theme.fontNumeric; font.pixelSize: 12; font.weight: Font.DemiBold }
            }
        }
        // throttle row
        Rectangle {
            x: 16; y: 54; width: 330; height: 22; color: Theme.inkSunken; border.width: 1; border.color: Theme.line; radius: 0
            Text { x: 6; anchors.verticalCenter: parent.verticalCenter; text: "油门（发送→核心回读）"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 9 }
            Rectangle { x: 170; y: 4; width: 106; height: 12; color: "#1A232E"; radius: 0
                Rectangle { width: parent.width * Math.max(0, Math.min(1, Number(tel.throttle || 0))); height: parent.height; color: Theme.prop; radius: 0 }
            }
            Text { x: 282; anchors.verticalCenter: parent.verticalCenter; text: tel.throttleText || "待发"; color: Theme.propBright; font.family: Theme.fontNumeric; font.pixelSize: 10 }
            MouseArea { anchors.fill: parent
                onClicked: function(mouse) { backend.setThrottle(Math.max(0, Math.min(1, (mouse.x - 170) / 106.0))) }
            }
        }
        Text { x: 356; y: 58; width: 260; text: "主集合体质量 " + (tel.massText || "—") + " · " + (tel.engineStatusText || "—"); color: tel.engineActive ? Theme.propBright : Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 10; elide: Text.ElideRight }
        // details toggle
        Rectangle {
            anchors.right: parent.right; anchors.rightMargin: 10; anchors.top: parent.top; anchors.topMargin: 8
            width: 74; height: 24; color: backend.hudExpanded ? Theme.selectFill : Theme.ink; border.width: 1; border.color: Theme.line; radius: 0
            Text { anchors.centerIn: parent; text: backend.hudExpanded ? "收起详情" : "详情 ·"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 10 }
            MouseArea { anchors.fill: parent; onClicked: backend.toggleHudDetails() }
        }
        // expanded details (default collapsed) above strip
        Rectangle {
            visible: backend.hudExpanded
            x: 0; y: -136; width: parent.width; height: 130
            color: Theme.inkFloat; border.width: 1; border.color: Theme.line; radius: 0
            Flickable { anchors.fill: parent; anchors.margins: 8; clip: true; contentWidth: width; contentHeight: detRow.implicitHeight
                Flow { id: detRow; width: parent.width; spacing: 8
                    Repeater { model: backend.telemetryRows || []
                        delegate: Rectangle { width: 156; height: 32; color: Theme.inkSunken; border.width: 0
                            Text { x: 4; y: 2; text: modelData.label; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 8 }
                            Text { x: 4; y: 14; width: parent.width - 8; text: modelData.value; color: Theme.text; font.family: Theme.fontNumeric; font.pixelSize: 9; elide: Text.ElideRight }
                        }
                    }
                }
            }
        }
    }

    // planet view bottom legend
    Rectangle {
        visible: backend.isPlanetView
        x: 14; y: parent.height - 62; width: 560; height: 48
        color: Theme.inkFloat; border.width: 1; border.color: Theme.line; radius: 0; z: 20
        Rectangle { width: 4; height: parent.height; color: Theme.accent }
        Text { x: 14; y: 7; text: "行星视图 · PlanetRenderer · ECI 归一化（position_eci_m ÷ earth_radius_m）"; color: Theme.text; font.family: Theme.fontNumeric; font.pixelSize: 10 }
        Text { x: 14; y: 25; text: "蓝：历史 history · 橙虚线：预测 predicted · 鼠标环绕/滚轮缩放 · V/F 切回飞船或复位"; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 10 }
    }

    // service unavailable overlay
    Rectangle {
        visible: !backend.serviceReady
        anchors.centerIn: parent; width: 640; height: 200
        color: Theme.ink; border.width: 1; border.color: Theme.danger; radius: 0; z: 95
        Rectangle { x: 0; y: 0; width: 4; height: parent.height; color: Theme.danger }
        Text { x: 20; y: 16; text: "飞行核心未就绪 · 未联调"; color: Theme.danger; font.family: Theme.fontFamily; font.pixelSize: 16; font.weight: Font.DemiBold }
        Text { x: 20; y: 52; width: parent.width - 40; text: backend.serviceDetail; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 12; wrapMode: Text.Wrap }
        Text { x: 20; y: 112; width: parent.width - 40; text: "未伪造联调结果：需要核心 v5 Derived（com_local_m / position_frame_m / attitude / engines / assemblies / parts / events / launch_site）与 trajectory 查询。"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 11; wrapMode: Text.Wrap }
        Row { x: 20; y: parent.height - 40; spacing: 8
            SquareButton { width: 86; height: 26; text: "返回主页"; primary: true; onClicked: backend.gotoHome() }
            SquareButton { visible: backend.fromDesign; width: 92; height: 26; text: "返回设计"; onClicked: backend.backToDesign() }
        }
    }

    // settings overlay
    Rectangle { visible: backend.settingsOpen; anchors.fill: parent; color: "#06090D"; opacity: 0.76; z: 96 }
    Rectangle {
        visible: backend.settingsOpen
        anchors.centerIn: parent; width: 720; height: 600
        color: Theme.ink; border.width: 1; border.color: Theme.accent; radius: 0; z: 97
        Rectangle { width: parent.width; height: 28; color: Theme.inkElevated
            Text { x: 12; y: 6; text: "飞行设置 · 键位（KSP/JNO 默认，可改键，保存到用户配置）"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 13; font.weight: Font.DemiBold }
            SquareButton { anchors.right: parent.right; anchors.rightMargin: 4; y: 3; width: 40; height: 22; text: "×"; onClicked: backend.closeOverlays() }
        }
        Column { x: 14; y: 38; width: parent.width - 28; spacing: 6
            Row { spacing: 8
                SquareButton { width: 110; height: 24; text: "姿态环显示：" + (backend.ringsVisible ? "开" : "关"); active: backend.ringsVisible; onClicked: backend.toggleRingsVisible() }
                SquareButton { width: 96; height: 24; text: "恢复默认键位"; onClicked: backend.resetKeyDefaults() }
                Text { text: "W 低头 / S 抬头 / A 左偏航 / D 右偏航 / Q 左滚 / E 右滚 / Shift·Ctrl 油门 / Space 下一级"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 10; anchors.verticalCenter: parent.verticalCenter }
            }
            Rectangle { width: parent.width; height: 1; color: Theme.line }
            Flickable { width: parent.width; height: 480; clip: true; contentWidth: width; contentHeight: keyList.implicitHeight
                Column { id: keyList; width: parent.width; spacing: 2
                    Repeater { model: backend.keyRows || []
                        delegate: Rectangle { width: keyList.width; height: 30; color: index % 2 === 0 ? "transparent" : "#0A1016"
                            Text { x: 8; y: 3; text: modelData.label; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 11 }
                            Text { x: 8; y: 17; text: modelData.action; color: Theme.textTertiary; font.family: Theme.fontNumeric; font.pixelSize: 8 }
                            Text { x: 198; anchors.verticalCenter: parent.verticalCenter; text: "[" + modelData.keys + "]"; color: Theme.accentBright; font.family: Theme.fontNumeric; font.pixelSize: 11 }
                            Text { x: 370; width: 230; anchors.verticalCenter: parent.verticalCenter; text: modelData.description; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 10; elide: Text.ElideRight }
                            SquareButton { visible: modelData.action !== "escape"; anchors.right: parent.right; anchors.rightMargin: 4; anchors.verticalCenter: parent.verticalCenter; width: 58; height: 22
                                text: backend.rebindAction === modelData.action ? "按下键…" : "改键"; active: backend.rebindAction === modelData.action; onClicked: backend.beginRebind(modelData.action) }
                        }
                    }
                }
            }
        }
    }

    // help overlay
    Rectangle { visible: backend.helpOpen; anchors.fill: parent; color: "#06090D"; opacity: 0.76; z: 96 }
    Rectangle {
        visible: backend.helpOpen
        anchors.centerIn: parent; width: 700; height: 560
        color: Theme.ink; border.width: 1; border.color: Theme.accent; radius: 0; z: 97
        Rectangle { width: parent.width; height: 28; color: Theme.inkElevated
            Text { x: 12; y: 6; text: "飞行帮助 · 键位表与操作"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 13; font.weight: Font.DemiBold }
            SquareButton { anchors.right: parent.right; anchors.rightMargin: 4; y: 3; width: 40; height: 22; text: "×"; onClicked: backend.closeOverlays() }
        }
        Flickable { x: 14; y: 38; width: parent.width - 28; height: 438; clip: true; contentWidth: width; contentHeight: helpCol.implicitHeight
            Column { id: helpCol; width: parent.width; spacing: 3
                Repeater { model: backend.helpRows || []
                    delegate: Rectangle { width: helpCol.width; height: 26; color: index % 2 === 0 ? "transparent" : "#0A1016"
                        Text { x: 6; anchors.verticalCenter: parent.verticalCenter; width: 170; text: modelData.label; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 11 }
                        Text { x: 186; anchors.verticalCenter: parent.verticalCenter; width: 170; text: "[" + modelData.keys + "]"; color: Theme.accentBright; font.family: Theme.fontNumeric; font.pixelSize: 11 }
                        Text { x: 366; width: parent.width - 372; anchors.verticalCenter: parent.verticalCenter; text: modelData.description; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 10; elide: Text.ElideRight }
                    }
                }
            }
        }
        Text { x: 14; y: parent.height - 82; width: parent.width - 28; text: "姿态键：按住改变目标 az/el/roll；Space 仅触发下一级；UI 不自主关机/锁姿/复位/切级。"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 10; wrapMode: Text.Wrap }
        Text { x: 14; y: parent.height - 46; width: parent.width - 28; text: "相机：渲染原点 = 瞬时质心（Derived.position_frame_m + com_local_m）；仅允许环绕/缩放；无 pan/focus_lift/shake。"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 10; wrapMode: Text.Wrap }
    }

    // confirm overlay
    Rectangle { visible: backend.confirmOpen; anchors.fill: parent; color: "#06090D"; opacity: 0.78; z: 98 }
    Rectangle {
        visible: backend.confirmOpen
        anchors.centerIn: parent; width: 500; height: 186
        color: Theme.ink; border.width: 1; border.color: Theme.warning; radius: 0; z: 99
        Rectangle { x: 0; y: 0; width: 4; height: parent.height; color: Theme.warning }
        Text { x: 20; y: 16; text: backend.confirmTitle; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 15; font.weight: Font.DemiBold }
        Text { x: 20; y: 54; width: parent.width - 40; text: backend.confirmText; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 12; wrapMode: Text.Wrap }
        Row { x: 20; y: parent.height - 42; spacing: 10
            SquareButton { width: 96; height: 28; text: "确认重置"; danger: true; onClicked: backend.confirmYes() }
            SquareButton { width: 80; height: 28; text: "取消"; onClicked: backend.confirmCancel() }
        }
    }

    // toast
    Rectangle {
        id: toast
        visible: false
        width: Math.min(page.width - 80, toastText.implicitWidth + 34); height: 34
        anchors.horizontalCenter: parent.horizontalCenter; y: parent.height - 128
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
