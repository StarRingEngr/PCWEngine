import QtQuick
import "../qml"

// PCWEngine v4 Flight page — single-window page with ship / planet view toggle.
// Camera is locked to the craft instantaneous COM (origin); only orbit / zoom are allowed.
Item {
    id: page
    anchors.fill: parent
    focus: true

    property bool panelMenuOpen: false
    readonly property var tel: backend.telemetry || ({})

    // ------------------------------------------------------------------ 3D ship scene (craft-fixed origin)
    Scene3D {
        id: scene3d
        anchors.fill: parent
        z: 0
        visible: backend.isShipView
        sceneBridge: backend ? backend.sceneBridge : null
    }

    // ------------------------------------------------------------------ planet view (same page, same controller)
    PlanetView {
        id: planetView
        anchors.fill: parent
        z: 0
        visible: backend.isPlanetView
    }

    // ------------------------------------------------------------------ attitude rings overlay (true 3D blue/orange rings)
    Item {
        anchors.fill: parent
        z: 1
        visible: backend.isShipView && backend.ringsVisible
        RingsOverlay {
            anchors.fill: parent
            sceneBridge: backend ? backend.sceneBridge : null
        }
    }

    // ------------------------------------------------------------------ unified viewport mouse layer
    MouseArea {
        id: viewMouse
        anchors.fill: parent
        z: 2
        acceptedButtons: Qt.LeftButton | Qt.RightButton | Qt.MiddleButton
        hoverEnabled: true
        onPressed: function(mouse) {
            page.forceActiveFocus()
            var b = mouse.button === Qt.LeftButton ? "left" : (mouse.button === Qt.RightButton ? "right" : "middle")
            backend.mousePress(mouse.x, mouse.y, b)
        }
        onPositionChanged: function(mouse) {
            if (pressed) backend.mouseMove(mouse.x, mouse.y)
        }
        onReleased: function(mouse) {
            var b = mouse.button === Qt.LeftButton ? "left" : (mouse.button === Qt.RightButton ? "right" : "middle")
            backend.mouseRelease(mouse.x, mouse.y, b)
        }
        onWheel: function(wheel) {
            backend.mouseWheel(wheel.x, wheel.y, wheel.angleDelta.y / 120.0)
        }
        onDoubleClicked: function(mouse) {
            backend.mouseDoubleClick(mouse.x, mouse.y)
        }
    }

    // ------------------------------------------------------------------ top bar
    Rectangle {
        x: 0; y: 2; width: parent.width; height: 44; color: "#0A1016"; z: 30
        Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: Theme.line }
        Rectangle { x: 0; y: 0; width: 4; height: parent.height; color: Theme.accent }
    }
    Row {
        x: 14; y: 10; height: 28; spacing: 8; z: 31
        SquareButton { width: 62; height: 26; text: "← 主页"; onClicked: backend.gotoHome() }
        SquareButton { visible: backend.fromDesign; width: 66; height: 26; text: "← 设计"; onClicked: backend.backToDesign() }
        Rectangle { width: 1; height: 22; color: Theme.line; anchors.verticalCenter: parent.verticalCenter }
        Text { text: "PCW // FLIGHT"; color: Theme.accent; font.family: Theme.fontNumeric; font.pixelSize: 12; font.letterSpacing: 1.4; anchors.verticalCenter: parent.verticalCenter }
        Text { text: backend.title; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 13; font.weight: Font.DemiBold; width: Math.min(implicitWidth, 190); elide: Text.ElideRight; anchors.verticalCenter: parent.verticalCenter }
        Rectangle { visible: backend.mockMode; width: 86; height: 20; color: "#2B2317"; border.width: 1; border.color: Theme.prop; anchors.verticalCenter: parent.verticalCenter
            Text { anchors.centerIn: parent; text: "MOCK v4"; color: Theme.propBright; font.family: Theme.fontNumeric; font.pixelSize: 10 } }
        Rectangle { visible: !backend.serviceReady; width: 98; height: 20; color: "#2A1113"; border.width: 1; border.color: Theme.danger; anchors.verticalCenter: parent.verticalCenter
            Text { anchors.centerIn: parent; text: "核心未就绪"; color: Theme.danger; font.family: Theme.fontFamily; font.pixelSize: 10 } }
    }
    Row {
        anchors.right: parent.right; anchors.rightMargin: 12; y: 10; z: 31
        spacing: 6
        Rectangle { width: 154; height: 26; color: Theme.inkSunken; border.width: 1; border.color: Theme.line
            Rectangle { x: 2; y: 2; width: 75; height: 22; color: backend.isShipView ? Theme.accentDim : "transparent"; border.width: 1; border.color: backend.isShipView ? Theme.accent : "transparent"
                Text { anchors.centerIn: parent; text: "飞船视图"; color: backend.isShipView ? Theme.text : Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 11; font.weight: backend.isShipView ? Font.DemiBold : Font.Normal }
                MouseArea { anchors.fill: parent; onClicked: backend.setViewMode("ship") }
            }
            Rectangle { x: 77; y: 2; width: 75; height: 22; color: backend.isPlanetView ? Theme.accentDim : "transparent"; border.width: 1; border.color: backend.isPlanetView ? Theme.accent : "transparent"
                Text { anchors.centerIn: parent; text: "行星视图"; color: backend.isPlanetView ? Theme.text : Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 11; font.weight: backend.isPlanetView ? Font.DemiBold : Font.Normal }
                MouseArea { anchors.fill: parent; onClicked: backend.setViewMode("planet") }
            }
        }
        SquareButton { width: 56; height: 26; text: backend.paused ? "继续" : "暂停"; active: backend.paused; onClicked: backend.togglePause() }
        SquareButton { width: 44; height: 26; text: Number(backend.timeScale).toFixed(0) + "×"; onClicked: backend.setTimeScale(backend.timeScale >= 10 ? 1 : (backend.timeScale >= 5 ? 10 : (backend.timeScale >= 2 ? 5 : 2))) }
        SquareButton { width: 52; height: 26; text: "复位"; enabled: backend.serviceReady; onClicked: backend.requestReset() }
        SquareButton { width: 52; height: 26; text: backend.panelsVisible ? "浮窗" : "浮窗+"; active: backend.panelsVisible; onClicked: backend.togglePanels() }
        SquareButton { width: 60; height: 26; text: "浮窗菜单"; active: page.panelMenuOpen; onClicked: page.panelMenuOpen = !page.panelMenuOpen }
        SquareButton { width: 52; height: 26; text: "设置"; onClicked: backend.toggleSettings() }
        SquareButton { width: 52; height: 26; text: "帮助"; onClicked: backend.toggleHelp() }
    }

    // panel menu popover (reopen hidden panels / collapse / reset layout)
    Rectangle {
        visible: page.panelMenuOpen
        anchors.right: parent.right; anchors.rightMargin: 12; y: 50
        width: 228; height: 206
        color: Theme.ink; border.width: 1; border.color: Theme.lineStrong; radius: 0; z: 60
        Rectangle { width: parent.width; height: 24; color: Theme.inkElevated
            Text { x: 8; anchors.verticalCenter: parent.verticalCenter; text: "浮窗布局 / PANELS"; color: Theme.textSecondary; font.family: Theme.fontNumeric; font.pixelSize: 10 }
        }
        Column { x: 8; y: 30; width: parent.width - 16; spacing: 4
            Repeater {
                model: [
                    { "title": "遥测", "id": "telemetry" },
                    { "title": "飞行数据", "id": "data" },
                    { "title": "部件 HP", "id": "hp" },
                    { "title": "分级", "id": "stage" },
                    { "title": "事件流", "id": "events" }
                ]
                delegate: Row {
                    width: parent.width; spacing: 5
                    Text { text: modelData.title; width: 82; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 11; anchors.verticalCenter: parent.verticalCenter }
                    SquareButton { width: 42; height: 21; text: "显示"; onClicked: {
                        if (modelData.id === "telemetry") telemetryPanel.showPanel()
                        else if (modelData.id === "data") dataPanel.showPanel()
                        else if (modelData.id === "hp") hpPanel.showPanel()
                        else if (modelData.id === "stage") stagePanel.showPanel()
                        else eventsPanel.showPanel()
                    } }
                    SquareButton { width: 42; height: 21; text: "折叠"; onClicked: {
                        if (modelData.id === "telemetry") telemetryPanel.toggleCollapsed()
                        else if (modelData.id === "data") dataPanel.toggleCollapsed()
                        else if (modelData.id === "hp") hpPanel.toggleCollapsed()
                        else if (modelData.id === "stage") stagePanel.toggleCollapsed()
                        else eventsPanel.toggleCollapsed()
                    } }
                }
            }
            Row { spacing: 5
                SquareButton { width: 98; height: 23; text: "全部显示（重置隐藏）"; onClicked: { telemetryPanel.showPanel(); dataPanel.showPanel(); hpPanel.showPanel(); stagePanel.showPanel(); eventsPanel.showPanel() } }
                SquareButton { width: 70; height: 23; text: "重置布局"; onClicked: layout.resetLayout() }
            }
        }
    }

    // ship view center-bottom engine/control strip
    Rectangle {
        visible: backend.isShipView && backend.panelsVisible
        anchors.horizontalCenter: parent.horizontalCenter
        y: parent.height - 58
        width: 600; height: 36
        color: Theme.inkFloat; border.width: 1; border.color: Theme.line; radius: 0; z: 20
        Rectangle { x: 0; y: 0; width: 4; height: parent.height; color: tel.engineAccent || Theme.textTertiary }
        Text { x: 14; anchors.verticalCenter: parent.verticalCenter; text: tel.timeText || "T+—"; color: Theme.text; font.family: Theme.fontNumeric; font.pixelSize: 12; font.weight: Font.DemiBold }
        Text { x: 132; anchors.verticalCenter: parent.verticalCenter; text: "ALT " + (tel.altitudeText || "—"); color: Theme.textSecondary; font.family: Theme.fontNumeric; font.pixelSize: 11 }
        Text { x: 272; anchors.verticalCenter: parent.verticalCenter; text: "V " + (tel.speedText || "—"); color: Theme.textSecondary; font.family: Theme.fontNumeric; font.pixelSize: 11 }
        Text { x: 408; anchors.verticalCenter: parent.verticalCenter; text: "油门 " + (tel.throttleText || "—"); color: Theme.propBright; font.family: Theme.fontNumeric; font.pixelSize: 11 }
        Text { anchors.right: parent.right; anchors.rightMargin: 10; anchors.verticalCenter: parent.verticalCenter; text: tel.engineStatusText || "—"; color: tel.engineAccent || Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 11; font.weight: Font.DemiBold }
    }

    // ------------------------------------------------------------------ left: HP panel (core Derived.parts)
    FloatingPanel {
        id: hpPanel
        panelId: "hp"; title: "部件 HP"; subtitle: "Derived.parts · core"
        fallback: ({ "x": 14, "y": 58, "w": 292, "h": 258, "collapsed": false, "visible": true, "z": 4, "snap": "left" })
        forceHidden: !backend.panelsVisible || backend.isPlanetView
        minW: 240; minH: 120
        Flickable {
            anchors.fill: parent; anchors.margins: 8; clip: true
            contentWidth: width; contentHeight: hpCol.implicitHeight
            Column {
                id: hpCol
                width: parent.width; spacing: 6
                Text { width: parent.width; text: "HP 取核心 Derived.parts；UI 不预扣、不本地判定损毁"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 10 }
                Repeater {
                    model: backend.hpModel
                    delegate: Rectangle {
                        width: hpCol.width; height: 42
                        color: Theme.inkSunken; border.width: 1; border.color: modelData.destroyed ? Theme.danger : Theme.line; radius: 0
                        Rectangle { x: 0; y: 0; width: 3; height: parent.height; color: modelData.barColor }
                        Text { x: 9; y: 6; text: "#" + modelData.uid + " " + modelData.name; color: modelData.destroyed ? Theme.textDisabled : Theme.text; font.family: Theme.fontFamily; font.pixelSize: 11; font.weight: Font.DemiBold }
                        Text { anchors.right: parent.right; anchors.rightMargin: 8; y: 6; text: modelData.statusText; color: modelData.barColor; font.family: Theme.fontFamily; font.pixelSize: 10 }
                        Rectangle { x: 9; y: 24; width: parent.width - 18; height: 5; color: "#1A232E"; border.width: 0 }
                        Rectangle { x: 9; y: 24; width: Math.max(0, (parent.width - 18) * modelData.pct / 100.0); height: 5; color: modelData.barColor }
                        Text { x: 9; y: 31; text: "HP " + modelData.hp + " / " + modelData.maxHp; color: Theme.textSecondary; font.family: Theme.fontNumeric; font.pixelSize: 9 }
                        Text { anchors.right: parent.right; anchors.rightMargin: 8; y: 31; text: Number(modelData.pct).toFixed(0) + "%"; color: Theme.textSecondary; font.family: Theme.fontNumeric; font.pixelSize: 9 }
                    }
                }
            }
        }
    }

    // ------------------------------------------------------------------ left: stage + engines panel
    FloatingPanel {
        id: stagePanel
        panelId: "stage"; title: "分级与发动机"; subtitle: "core stage / engines"
        fallback: ({ "x": 14, "y": 326, "w": 292, "h": 196, "collapsed": false, "visible": true, "z": 3, "snap": "left" })
        forceHidden: !backend.panelsVisible || backend.isPlanetView
        minW: 240; minH: 110
        Column {
            anchors.fill: parent; anchors.margins: 8; spacing: 6
            Row { spacing: 8
                Text { text: backend.stageText; color: Theme.text; font.family: Theme.fontNumeric; font.pixelSize: 12; font.weight: Font.DemiBold; anchors.verticalCenter: parent.verticalCenter }
                SquareButton { width: 134; height: 26; text: "激活下一级  [Space]"; primary: true; enabled: backend.serviceReady; onClicked: backend.stageActivate() }
            }
            Repeater {
                model: backend.enginesModel
                delegate: Rectangle {
                    width: parent.width; height: 44
                    color: Theme.inkSunken; border.width: 1; border.color: Theme.line; radius: 0
                    Rectangle { x: 0; y: 0; width: 3; height: parent.height; color: modelData.color }
                    Text { x: 9; y: 5; text: "#" + modelData.uid + " 发动机 · " + modelData.activeText; color: modelData.active ? Theme.propBright : Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 11; font.weight: Font.DemiBold }
                    Text { x: 9; y: 23; text: "gimbal " + Number(modelData.gimbal).toFixed(2) + "° (p " + Number(modelData.gimbalPitch).toFixed(1) + " / y " + Number(modelData.gimbalYaw).toFixed(1) + ") · 压比 " + Number(modelData.pressureRatio).toFixed(3); color: Theme.textTertiary; font.family: Theme.fontNumeric; font.pixelSize: 9 }
                    Text { anchors.right: parent.right; anchors.rightMargin: 6; y: 5; text: "T " + Number(modelData.thrust).toFixed(0) + " N"; color: Theme.textSecondary; font.family: Theme.fontNumeric; font.pixelSize: 10 }
                }
            }
            Text { visible: backend.enginesModel.length === 0; text: "核心 Derived.engines 为空（无发动机 / 未连接核心）"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 10; wrapMode: Text.WordWrap; width: parent.width }
            Text { text: "Space 仅触发一次 activate_next_stage；不自动重复、不自动切级"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 9 }
        }
    }

    // ------------------------------------------------------------------ left: event stream panel
    FloatingPanel {
        id: eventsPanel
        panelId: "events"; title: "事件流"; subtitle: "core events"
        fallback: ({ "x": 14, "y": 532, "w": 292, "h": 258, "collapsed": false, "visible": true, "z": 3, "snap": "left" })
        forceHidden: !backend.panelsVisible || backend.isPlanetView
        minW: 230; minH: 110
        Item {
            anchors.fill: parent
            ListView {
                x: 8; y: 6; width: parent.width - 16; height: parent.height - 40
                clip: true; spacing: 3
                model: backend.eventsModel
                delegate: Rectangle {
                    width: ListView.view.width
                    height: evText.implicitHeight + 22
                    color: Theme.inkSunken; border.width: 1; border.color: Theme.line; radius: 0
                    Rectangle { x: 0; y: 0; width: 3; height: parent.height; color: modelData.tone }
                    Text { x: 9; y: 4; text: modelData.timeText + " · " + modelData.label; color: modelData.tone; font.family: Theme.fontNumeric; font.pixelSize: 9 }
                    Text { id: evText; x: 9; y: 17; width: parent.width - 16; text: modelData.text; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 10; wrapMode: Text.WordWrap }
                }
            }
            Text { visible: backend.eventsModel.length === 0; x: 10; y: 12; text: "暂无核心事件（按 Space 激活分级 / 触地后显示真实事件）"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 10; width: parent.width - 20; wrapMode: Text.WordWrap }
            Rectangle { anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom; height: 30; color: Theme.inkSunken; border.width: 0
                Rectangle { anchors.top: parent.top; width: parent.width; height: 1; color: Theme.line }
                Text { x: 8; anchors.verticalCenter: parent.verticalCenter; width: parent.width - 16; text: "W/S 俯仰 · A/D 偏航 · Q/E 滚转 · Shift/Ctrl 油门 · Z/X 满/关 · 右键环绕 · 滚轮缩放 · F 复位 · Tab 浮窗 · V 行星"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 9; elide: Text.ElideRight }
            }
        }
    }

    // ------------------------------------------------------------------ right: telemetry panel
    FloatingPanel {
        id: telemetryPanel
        panelId: "telemetry"; title: "遥测"; subtitle: backend.mockMode ? "MOCK core" : "core Derived"
        fallback: ({ "x": 1080, "y": 58, "w": 324, "h": 284, "collapsed": false, "visible": true, "z": 4, "snap": "right" })
        forceHidden: !backend.panelsVisible || backend.isPlanetView
        minW: 260; minH: 150
        Flickable {
            anchors.fill: parent; anchors.margins: 8; clip: true
            contentWidth: width; contentHeight: telCol.implicitHeight
            Column {
                id: telCol
                width: parent.width; spacing: 6
                Row { width: parent.width; spacing: 8
                    Rectangle { width: 4; height: 42; color: tel.engineAccent || Theme.textTertiary }
                    Column {
                        Text { text: tel.engineStatusText || "等待核心 Derived"; color: tel.engineAccent || Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 13; font.weight: Font.DemiBold }
                        Text { text: "T+ " + Number(tel.time || 0).toFixed(2) + " s · " + (tel.fpsText || "—") + " · 控制权限 " + (tel.controlAuthority ? "可用" : "丧失"); color: Theme.textTertiary; font.family: Theme.fontNumeric; font.pixelSize: 10 }
                    }
                }
                Rectangle { width: parent.width; height: 1; color: Theme.line }
                Grid {
                    width: parent.width; columns: 2; columnSpacing: 10; rowSpacing: 5
                    Column {
                        width: (telCol.width - 10) / 2
                        Text { text: "高度 ALT"; color: Theme.textTertiary; font.family: Theme.fontNumeric; font.pixelSize: 9 }
                        Text { text: tel.altitudeText || "—"; color: Theme.text; font.family: Theme.fontNumeric; font.pixelSize: 18; font.weight: Font.DemiBold }
                    }
                    Column {
                        width: (telCol.width - 10) / 2
                        Text { text: "速度 V"; color: Theme.textTertiary; font.family: Theme.fontNumeric; font.pixelSize: 9 }
                        Text { text: tel.speedText || "—"; color: Theme.text; font.family: Theme.fontNumeric; font.pixelSize: 18; font.weight: Font.DemiBold }
                    }
                    Column {
                        width: (telCol.width - 10) / 2
                        Text { text: "垂直速度"; color: Theme.textTertiary; font.family: Theme.fontNumeric; font.pixelSize: 9 }
                        Text { text: tel.verticalSpeedText || "—"; color: (tel.verticalSpeed || 0) < -1 ? Theme.warning : Theme.text; font.family: Theme.fontNumeric; font.pixelSize: 13 }
                    }
                    Column {
                        width: (telCol.width - 10) / 2
                        Text { text: "倾角 / 质量"; color: Theme.textTertiary; font.family: Theme.fontNumeric; font.pixelSize: 9 }
                        Text { text: (tel.tiltText || "—") + " · " + (tel.massText || "—"); color: Theme.text; font.family: Theme.fontNumeric; font.pixelSize: 11 }
                    }
                }
                Rectangle { width: parent.width; height: 1; color: Theme.line }
                Text { text: "油门 " + (tel.throttleText || "—") + " · 摆管 " + (tel.gimbalText || "—") + " · " + (tel.pressureText || "—"); color: Theme.textSecondary; font.family: Theme.fontNumeric; font.pixelSize: 10 }
                Rectangle { width: parent.width; height: 6; color: Theme.inkSunken; border.width: 1; border.color: Theme.line
                    Rectangle { width: Math.max(0, (parent.width - 2) * Math.max(0, Math.min(1, Number(backend.throttle)))); height: 4; y: 1; x: 1; color: Theme.prop }
                }
                Text { width: parent.width; text: "姿态目标 " + (tel.targetText || "—"); color: Theme.textSecondary; font.family: Theme.fontNumeric; font.pixelSize: 10; wrapMode: Text.WordWrap }
                Rectangle { width: parent.width; height: 22; color: backend.coreComContract ? "#0D1F1A" : "#2A1113"; border.width: 1; border.color: backend.coreComContract ? Theme.success : Theme.danger
                    Text { x: 6; anchors.verticalCenter: parent.verticalCenter; width: parent.width - 12; text: tel.coreComText || "core_com_contract 未知"; color: backend.coreComContract ? Theme.success : Theme.danger; font.family: Theme.fontFamily; font.pixelSize: 9; elide: Text.ElideRight }
                }
            }
        }
    }

    // ------------------------------------------------------------------ right: data panel (all rows from core telemetry)
    FloatingPanel {
        id: dataPanel
        panelId: "data"; title: "飞行数据"; subtitle: "core derived only"
        fallback: ({ "x": 1080, "y": 352, "w": 324, "h": 438, "collapsed": false, "visible": true, "z": 3, "snap": "right" })
        forceHidden: !backend.panelsVisible || backend.isPlanetView
        minW: 260; minH: 150
        Flickable {
            anchors.fill: parent; anchors.margins: 8; clip: true
            contentWidth: width; contentHeight: rowsCol.implicitHeight
            Column {
                id: rowsCol
                width: parent.width; spacing: 2
                Repeater {
                    model: backend.telemetryRows
                    delegate: Rectangle {
                        width: rowsCol.width; height: 23
                        color: index % 2 === 0 ? "transparent" : "#0A1016"
                        Text { x: 2; anchors.verticalCenter: parent.verticalCenter; text: modelData.label; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 10 }
                        Text { anchors.right: parent.right; anchors.rightMargin: 2; anchors.verticalCenter: parent.verticalCenter; text: modelData.value; color: Theme.text; font.family: Theme.fontNumeric; font.pixelSize: 10 }
                    }
                }
                Rectangle { width: parent.width; height: 1; color: Theme.line }
                Text { width: parent.width; text: "相机：锁定当前瞬时质心（原点），只允许右键环绕 / 滚轮缩放 / F·双击复位；无 pan、无 focus_lift、无动态俯仰、无 shake。"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 10; wrapMode: Text.WordWrap }
                Text { width: parent.width; text: "临时状态：" + (backend.statusText || ""); color: Theme.toneColor(backend.statusTone || "info"); font.family: Theme.fontFamily; font.pixelSize: 10; wrapMode: Text.WordWrap }
            }
        }
    }

    // ------------------------------------------------------------------ planet view info panel (same page)
    Rectangle {
        visible: backend.isPlanetView && backend.panelsVisible
        anchors.right: parent.right; anchors.rightMargin: 14; y: 60
        width: 308; height: planetCol.implicitHeight + 40
        color: Theme.ink; border.width: 1; border.color: Theme.accent; radius: 0; z: 20
        Rectangle { x: 0; y: 0; width: parent.width; height: 26; color: Theme.inkElevated
            Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: Theme.line }
            Text { x: 10; anchors.verticalCenter: parent.verticalCenter; text: "行星数据 · trajectory 查询"; color: Theme.accentBright; font.family: Theme.fontNumeric; font.pixelSize: 11 }
        }
        Column {
            id: planetCol
            x: 10; y: 34; width: parent.width - 20; spacing: 5
            Repeater {
                model: backend.trajectoryRows
                delegate: Rectangle {
                    width: planetCol.width; height: 22
                    color: index % 2 === 0 ? "transparent" : "#0A1016"
                    Text { x: 2; anchors.verticalCenter: parent.verticalCenter; text: modelData.label; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 10 }
                    Text { anchors.right: parent.right; anchors.rightMargin: 2; anchors.verticalCenter: parent.verticalCenter; text: modelData.value; color: Theme.text; font.family: Theme.fontNumeric; font.pixelSize: 10 }
                }
            }
            Rectangle { width: parent.width; height: 1; color: Theme.line }
            Text { width: parent.width; text: backend.trajectoryReady ? "全部数值来自核心 trajectory 查询；UI 不做轨道计算，仅按 earth_radius_m 归一化 ECI 点绘制。" : backend.trajectoryMessage; color: backend.trajectoryReady ? Theme.textTertiary : Theme.warning; font.family: Theme.fontFamily; font.pixelSize: 10; wrapMode: Text.WordWrap }
            Text { width: parent.width; text: "地球半径 " + backend.planetEarthRadius.toFixed(0) + " m（核心给出，未就绪时仅用于显示地球球体）"; color: Theme.textTertiary; font.family: Theme.fontNumeric; font.pixelSize: 9; wrapMode: Text.WordWrap }
            Text { width: parent.width; text: "远/近地点位置核心未提供 point 时不伪造落点，仅显示核心数值。"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 9; wrapMode: Text.WordWrap }
        }
    }

    // ------------------------------------------------------------------ service unavailable overlay
    Rectangle {
        visible: !backend.serviceReady
        anchors.centerIn: parent
        width: 640; height: 200
        color: Theme.ink; border.width: 1; border.color: Theme.danger; radius: 0; z: 95
        Rectangle { x: 0; y: 0; width: 4; height: parent.height; color: Theme.danger }
        Text { x: 20; y: 16; text: "飞行核心未就绪 · 未联调"; color: Theme.danger; font.family: Theme.fontFamily; font.pixelSize: 16; font.weight: Font.DemiBold }
        Text { x: 20; y: 52; width: parent.width - 40; text: backend.serviceDetail; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 12; wrapMode: Text.WordWrap }
        Text { x: 20; y: 110; width: parent.width - 40; text: "未伪造联调结果：飞行页需要核心 v4 Derived（position_frame_m / com_local_m / attitude / engines / parts / events）与 trajectory 查询，或使用显式 --mock 模式查看 UI 演示。"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 11; wrapMode: Text.WordWrap }
        Row { x: 20; y: parent.height - 40; spacing: 8
            SquareButton { width: 86; height: 26; text: "返回主页"; primary: true; onClicked: backend.gotoHome() }
            SquareButton { visible: backend.fromDesign; width: 92; height: 26; text: "返回设计"; onClicked: backend.backToDesign() }
        }
    }

    // ------------------------------------------------------------------ settings overlay (rebindable keys)
    Rectangle { visible: backend.settingsOpen; anchors.fill: parent; color: "#06090D"; opacity: 0.76; z: 96 }
    Rectangle {
        visible: backend.settingsOpen
        anchors.centerIn: parent; width: 720; height: 600
        color: Theme.ink; border.width: 1; border.color: Theme.accent; radius: 0; z: 97
        Rectangle { width: parent.width; height: 28; color: Theme.inkElevated
            Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: Theme.line }
            Text { x: 12; y: 6; text: "飞行设置 · 键位（KSP/JNO 默认，可改键，保存到用户配置）"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 13; font.weight: Font.DemiBold }
            SquareButton { anchors.right: parent.right; anchors.rightMargin: 4; y: 3; width: 40; height: 22; text: "×"; onClicked: backend.closeOverlays() }
        }
        Column { x: 14; y: 38; width: parent.width - 28; spacing: 6
            Rectangle {
                visible: backend.rebindAction.length > 0
                width: parent.width; height: 28; color: "#2B2317"; border.width: 1; border.color: Theme.prop
                Text { x: 10; anchors.verticalCenter: parent.verticalCenter; text: "正在改键：" + backend.rebindAction + " —— 请按下新按键（Esc 取消；冲突会提示并保留原键）"; color: Theme.propBright; font.family: Theme.fontFamily; font.pixelSize: 11 }
            }
            Rectangle {
                visible: backend.conflictText.length > 0
                width: parent.width; height: 26; color: "#2A1113"; border.width: 1; border.color: Theme.danger
                Text { x: 10; anchors.verticalCenter: parent.verticalCenter; text: "改键冲突：" + backend.conflictText; color: Theme.danger; font.family: Theme.fontFamily; font.pixelSize: 11 }
            }
            Row { spacing: 8
                SquareButton { width: 110; height: 24; text: "姿态环显示：" + (backend.ringsVisible ? "开" : "关"); active: backend.ringsVisible; onClicked: backend.toggleRingsVisible() }
                SquareButton { width: 96; height: 24; text: "恢复默认键位"; onClicked: backend.resetKeyDefaults() }
                Text { text: "输入编辑时不拦截按键；多键可同时按住；失去焦点/切页会清键防卡键。"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 10; anchors.verticalCenter: parent.verticalCenter }
            }
            Rectangle { width: parent.width; height: 1; color: Theme.line }
            Rectangle { width: parent.width; height: 22; color: Theme.inkSunken
                Row { x: 8; spacing: 0
                    Text { text: "动作"; width: 190; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 10 }
                    Text { text: "当前按键"; width: 170; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 10 }
                    Text { text: "说明"; width: 300; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 10 }
                }
            }
            Flickable {
                width: parent.width; height: 412; clip: true
                contentWidth: width; contentHeight: keyList.implicitHeight
                Column {
                    id: keyList
                    width: parent.width; spacing: 2
                    Repeater {
                        model: backend.keyRows
                        delegate: Rectangle {
                            width: keyList.width; height: 30
                            color: index % 2 === 0 ? "transparent" : "#0A1016"
                            Rectangle { visible: backend.rebindAction === modelData.action; width: 3; height: parent.height; color: Theme.prop }
                            Text { x: 8; y: 3; text: modelData.label; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 11 }
                            Text { x: 8; y: 17; text: modelData.action; color: Theme.textTertiary; font.family: Theme.fontNumeric; font.pixelSize: 8 }
                            Text { x: 198; anchors.verticalCenter: parent.verticalCenter; text: "[" + modelData.keys + "]"; color: Theme.accentBright; font.family: Theme.fontNumeric; font.pixelSize: 11 }
                            Text { x: 370; width: 230; anchors.verticalCenter: parent.verticalCenter; text: modelData.description; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 10; elide: Text.ElideRight }
                            SquareButton {
                                visible: modelData.action !== "escape"
                                anchors.right: parent.right; anchors.rightMargin: 4; anchors.verticalCenter: parent.verticalCenter
                                width: 58; height: 22
                                text: backend.rebindAction === modelData.action ? "按下键…" : "改键"
                                active: backend.rebindAction === modelData.action
                                onClicked: backend.beginRebind(modelData.action)
                            }
                        }
                    }
                }
            }
            Text { width: parent.width; text: "默认：W 低头 / S 抬头 / A 左偏航 / D 右偏航 / Q 左滚转 / E 右滚转 / Shift 增油门 / Ctrl 减油门 / Z 满油门 / X 关油门 / Space 下一级 / 右键环绕 / 滚轮缩放 / F·双击复位 / Tab 浮窗 / P 暂停 / R 重置（确认）/ V 切视图 / H·F1 帮助"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 10; wrapMode: Text.WordWrap }
        }
    }

    // ------------------------------------------------------------------ help overlay
    Rectangle { visible: backend.helpOpen; anchors.fill: parent; color: "#06090D"; opacity: 0.76; z: 96 }
    Rectangle {
        visible: backend.helpOpen
        anchors.centerIn: parent; width: 700; height: 560
        color: Theme.ink; border.width: 1; border.color: Theme.accent; radius: 0; z: 97
        Rectangle { width: parent.width; height: 28; color: Theme.inkElevated }
        Text { x: 12; y: 6; text: "飞行帮助 · 键位表与操作"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 13; font.weight: Font.DemiBold }
        SquareButton { anchors.right: parent.right; anchors.rightMargin: 4; y: 3; width: 40; height: 22; text: "×"; onClicked: backend.closeOverlays() }
        Flickable { x: 14; y: 38; width: parent.width - 28; height: 438; clip: true
            contentWidth: width; contentHeight: helpCol.implicitHeight
            Column { id: helpCol; width: parent.width; spacing: 3
                Repeater {
                    model: backend.helpRows
                    delegate: Rectangle {
                        width: helpCol.width; height: 26
                        color: index % 2 === 0 ? "transparent" : "#0A1016"
                        Text { x: 6; anchors.verticalCenter: parent.verticalCenter; width: 170; text: modelData.label; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 11 }
                        Text { x: 186; anchors.verticalCenter: parent.verticalCenter; width: 170; text: "[" + modelData.keys + "]"; color: Theme.accentBright; font.family: Theme.fontNumeric; font.pixelSize: 11 }
                        Text { x: 366; anchors.verticalCenter: parent.verticalCenter; width: parent.width - 372; text: modelData.description; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 10; elide: Text.ElideRight }
                    }
                }
            }
        }
        Text { x: 14; y: parent.height - 82; width: parent.width - 28; text: "姿态键：按住改变目标 az/el/roll，松开保持；只有变化才发核心；右键拖橙环/蓝环改目标（核心 attitude_target 为唯一真值）。Space 只触发下一级，无自动重复。"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 10; wrapMode: Text.WordWrap }
        Text { x: 14; y: parent.height - 46; width: parent.width - 28; text: "相机：渲染原点 = 瞬时质心 position_frame_m；环境整体平移 -com；飞行相机仅右键环绕、滚轮缩放、F/双击复位；禁止 pan / focus_lift / 动态俯仰 / 地面推相机 / shake。"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 10; wrapMode: Text.WordWrap }
    }

    // ------------------------------------------------------------------ confirm overlay (R reset etc.)
    Rectangle { visible: backend.confirmOpen; anchors.fill: parent; color: "#06090D"; opacity: 0.78; z: 98 }
    Rectangle {
        visible: backend.confirmOpen
        anchors.centerIn: parent; width: 500; height: 186
        color: Theme.ink; border.width: 1; border.color: Theme.warning; radius: 0; z: 99
        Rectangle { x: 0; y: 0; width: 4; height: parent.height; color: Theme.warning }
        Text { x: 20; y: 16; text: backend.confirmTitle; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 15; font.weight: Font.DemiBold }
        Text { x: 20; y: 54; width: parent.width - 40; text: backend.confirmText; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 12; wrapMode: Text.WordWrap }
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
        anchors.horizontalCenter: parent.horizontalCenter; y: parent.height - 104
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