import QtQuick
import QtQuick.Window 2.15
import "../qml"

// PCWEngine v3 — Design application root (``py -m pcw_ui.design [craft]``).
// Completely separate from the flight app: own controller (pcw_ui/design/controller.py), own
// keymap/settings file, own floating-panel layout file, no EngineDriver / telemetry / rings.
// Every edit goes through the core craft-serve protocol (DesignController → CraftServeClient).
Item {
    id: root
    width: 1600
    height: 1000
    focus: false

    property bool fileOpen: false
    property string fileMode: "open"

    // ------------------------------------------------------------------ helpers
    function btnName(b) {
        if (b === Qt.LeftButton) return "left"
        if (b === Qt.RightButton) return "right"
        if (b === Qt.MiddleButton) return "middle"
        return "left"
    }
    function defPanel(pid) {
        var gap = 10.0
        var top = metrics.panelY
        var edge = metrics.edge
        var W = root.width, H = root.height
        var body = Math.max(240.0, H - top - edge)
        var partsH = Math.min(body, Math.max(240.0, body * 0.56))
        var stageH = H < 800 ? 150.0 : 168.0
        var summaryH = H < 800 ? 136.0 : 152.0
        var inspH = Math.max(220.0, body - summaryH - gap)
        if (pid === "parts")
            return { "x": metrics.partsX, "y": top, "w": metrics.partsW, "h": partsH, "collapsed": false, "visible": true, "z": 3, "snap": "" }
        if (pid === "stage")
            return { "x": metrics.partsX, "y": top + partsH + gap, "w": metrics.partsW, "h": stageH, "collapsed": false, "visible": true, "z": 2, "snap": "" }
        if (pid === "inspector")
            return { "x": metrics.inspX, "y": top, "w": metrics.inspW, "h": inspH, "collapsed": false, "visible": true, "z": 3, "snap": "right" }
        return { "x": metrics.inspX, "y": top + inspH + gap, "w": metrics.inspW, "h": summaryH, "collapsed": false, "visible": true, "z": 2, "snap": "right" }
    }
    function nextActionType(cur) {
        var arr = backend.actionTypes
        for (var i = 0; i < arr.length; i++) {
            if (arr[i].type === cur)
                return arr[(i + 1) % arr.length].type
        }
        return arr.length > 0 ? arr[0].type : "ignite_engines"
    }
    function toneColor(t) { return Theme.toneColor(t) }
    function stateColor(s) {
        if (s === "chosen") return Theme.prop
        if (s === "occupied") return Theme.textTertiary
        if (s === "incompatible") return Theme.danger
        return Theme.accent
    }

    // ------------------------------------------------------------------ 3D viewport + input
    Scene3D {
        id: scene
        anchors.fill: parent
    }

    MouseArea {
        id: viewMouse
        anchors.fill: parent
        hoverEnabled: true
        acceptedButtons: Qt.LeftButton | Qt.RightButton | Qt.MiddleButton
        onPressed: function(m) { backend.mousePress(m.x, m.y, root.btnName(m.button)) }
        onPositionChanged: function(m) { backend.mouseMove(m.x, m.y) }
        onReleased: function(m) { backend.mouseRelease(m.x, m.y, root.btnName(m.button)) }
        onWheel: function(w) { backend.mouseWheel(w.x, w.y, w.angleDelta.y / 120.0) }
        onDoubleClicked: function(m) { backend.mouseDoubleClick(m.x, m.y) }
    }

    // small corner identity marks (rectilinear, static)
    Item {
        anchors.left: parent.left
        anchors.bottom: parent.bottom
        anchors.leftMargin: 10
        anchors.bottomMargin: 8
        z: 2
        width: footA.implicitWidth
        height: 16
        Text {
            id: footA
            text: "PCWENGINE DESIGNER · " + (backend.fpsText || "")
            color: Theme.textTertiary
            font.family: Theme.fontNumeric
            font.pixelSize: 10
        }
    }

    // ------------------------------------------------------------------ top toolbar
    Rectangle {
        id: topBar
        x: 0; y: 0
        width: parent.width
        height: metrics.topH
        color: Theme.ink
        opacity: 0.96
        radius: 0
        Rectangle { x: 0; y: parent.height - 1; width: parent.width; height: 1; color: Theme.line }
        Rectangle { x: 0; y: 0; width: 4; height: parent.height; color: Theme.prop }

        Text {
            x: 14; anchors.verticalCenter: parent.verticalCenter
            text: "PCWENGINE / DESIGN"
            color: Theme.propBright
            font.family: Theme.fontNumeric
            font.pixelSize: Theme.fsCaption
            font.letterSpacing: 1.4
            font.weight: Font.DemiBold
        }
        Rectangle { x: 170; width: 1; height: 18; anchors.verticalCenter: parent.verticalCenter; color: Theme.line }

        Text {
            id: docLabel
            x: 182; anchors.verticalCenter: parent.verticalCenter
            width: Math.min(implicitWidth, 220)
            text: backend.docLabel
            elide: Text.ElideRight
            color: Theme.text
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fsBody
            font.weight: Font.DemiBold
        }
        Text {
            id: pathText
            x: docLabel.x + docLabel.width + 10
            anchors.verticalCenter: parent.verticalCenter
            width: Math.min(implicitWidth, 260)
            visible: pathText.x + 40 < serviceChip.x
            text: (backend.dirty ? "● " : "") + backend.docPathText
            elide: Text.ElideMiddle
            color: backend.dirty ? Theme.warning : Theme.textTertiary
            font.family: Theme.fontNumeric
            font.pixelSize: 10
        }

        // service chip
        Rectangle {
            id: serviceChip
            x: Math.min(topBar.width * 0.36, 600)
            anchors.verticalCenter: parent.verticalCenter
            width: Math.min(serviceA.implicitWidth + 16, 320); height: 20
            color: Theme.inkSunken
            border.width: 1
            border.color: backend.serviceReady ? Theme.success : Theme.danger
            radius: 0
            Text {
                id: serviceA
                anchors.centerIn: parent
                width: Math.min(implicitWidth, 300)
                text: backend.serviceStatus
                elide: Text.ElideRight
                color: backend.serviceReady ? Theme.success : Theme.danger
                font.family: Theme.fontFamily
                font.pixelSize: 10
                font.weight: Font.DemiBold
            }
        }

        Rectangle {
            id: revChip
            x: serviceChip.x + serviceChip.width + 8
            visible: x + width < actions.x - 6
            anchors.verticalCenter: parent.verticalCenter
            width: revA.implicitWidth + 14; height: 20
            color: Theme.inkSunken
            border.width: 1; border.color: Theme.line
            radius: 0
            Text { id: revA; anchors.centerIn: parent; text: "rev " + backend.revision + (backend.isFixture ? " · 夹具只读" : ""); color: Theme.textSecondary; font.family: Theme.fontNumeric; font.pixelSize: 10 }
        }

        // right-side actions (MouseArea buttons — never focusable)
        Row {
            id: actions
            anchors.right: parent.right
            anchors.rightMargin: 8
            anchors.verticalCenter: parent.verticalCenter
            spacing: 4
            height: 26

            SquareButton { text: "打开"; height: 24; enabled: backend.serviceReady && !backend.busy; tip: "打开原生 pcw.craft/1 或 JNO 导入"; onClicked: { root.fileMode = "open"; root.fileOpen = true } }
            SquareButton { text: "撤销"; height: 24; enabled: backend.canUndo && !backend.busy; tip: "Ctrl+Z（核心撤销栈）"; onClicked: backend.undo() }
            SquareButton { text: "重做"; height: 24; enabled: backend.canRedo && !backend.busy; tip: "Ctrl+Y（核心重做栈）"; onClicked: backend.redo() }
            SquareButton { text: "保存"; height: 24; enabled: backend.serviceReady && !backend.busy; primary: backend.dirty; tip: "Ctrl+S（夹具请另存为）"; onClicked: backend.save() }
            SquareButton { text: "另存为"; height: 24; enabled: backend.serviceReady && !backend.busy; tip: "保存到用户目录或指定路径"; onClicked: { root.fileMode = "saveas"; root.fileOpen = true } }
            SquareButton { text: "试飞"; height: 24; enabled: backend.serviceReady && !backend.busy; primary: true; tip: "Ctrl+T：先保存再启动 pcw_ui.flight 子进程"; onClicked: backend.testFlight() }
            SquareButton { text: backend.panelsVisible ? "视口" : "浮窗"; height: 24; active: !backend.panelsVisible; tip: "Tab 隐藏/显示全部浮窗"; onClicked: backend.togglePanels() }
            PanelMenu {
                id: panelMenu
                items: backend.panelItems
                onTogglePanel: function(id) { backend.togglePanel(id) }
                onShowAll: backend.showAllPanels()
                onResetLayout: backend.resetPanelsLayout()
            }
            SquareButton { text: "帮助"; height: 24; active: backend.helpOpen; tip: "H"; onClicked: backend.toggleHelp() }
            SquareButton { text: "设置"; height: 24; active: backend.settingsOpen; tip: "改键 / 键位"; onClicked: backend.openSettings() }
        }
    }

    // ------------------------------------------------------------------ service-not-ready banner
    Rectangle {
        visible: !backend.serviceReady
        anchors.top: parent.top
        anchors.topMargin: metrics.topH + 10
        anchors.horizontalCenter: parent.horizontalCenter
        width: Math.min(680, parent.width - 80)
        height: notReadyCol.implicitHeight + 24
        color: Theme.ink
        opacity: 0.96
        border.width: 1; border.color: Theme.danger
        radius: 0
        z: 40
        Rectangle { x: 0; y: 0; width: 4; height: parent.height; color: Theme.danger }
        Column {
            id: notReadyCol
            x: 16; y: 12
            width: parent.width - 32
            spacing: 6
            Text { text: "核心编辑服务未就绪 · 设计器已禁用全部编辑控件"; color: Theme.danger; font.family: Theme.fontFamily; font.pixelSize: Theme.fsBody; font.weight: Font.DemiBold }
            Text { width: notReadyCol.width; text: (backend.serviceDetail || "craft-serve 不可用") + "。设计器不会本地改 JSON 或计算物理：请先在仓库根目录构建 pcw-headless（cargo build --release -p pcw-headless），再点「重试服务」。"; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: Theme.fsCaption; wrapMode: Text.WordWrap }
            SquareButton { text: "重试服务"; primary: true; height: 24; onClicked: backend.retryService() }
        }
    }

    // ------------------------------------------------------------------ panel 1: parts library
    FloatingPanel {
        id: partsPanel
        panelId: "parts"
        title: "零件库"
        subtitle: backend.serviceReady ? ("插入目标：" + backend.attachText) : "服务未就绪 · 只读"
        minW: 280
        minH: 200
        fallback: root.defPanel("parts")

        Column {
            anchors.fill: parent
            anchors.margins: 0

            // insertion target bar
            Rectangle {
                id: attachBar
                width: parent.width; height: 30
                color: backend.pendingMove ? Theme.selectFill : Theme.inkSunken
                border.width: 0
                Rectangle { x: 0; y: parent.height - 1; width: parent.width; height: 1; color: Theme.line }
                Rectangle { x: 0; y: 0; width: 3; height: parent.height; color: backend.pendingMove ? Theme.prop : (backend.serviceReady ? Theme.accent : Theme.danger) }
                Text {
                    x: 10; anchors.verticalCenter: parent.verticalCenter
                    width: parent.width - (backend.pendingMove ? 90 : 20)
                    text: backend.attachText
                    color: backend.pendingMove ? Theme.propBright : Theme.textSecondary
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fsCaption
                    elide: Text.ElideRight
                }
                SquareButton {
                    visible: backend.pendingMove
                    anchors.right: parent.right; anchors.rightMargin: 6; anchors.verticalCenter: parent.verticalCenter
                    width: 74; height: 22; text: "取消移动"; onClicked: backend.cancelMove()
                }
            }
            // category filter chips
            Flow {
                id: catFlow
                width: parent.width
                height: 50
                x: 8; y: attachBar.height + 4
                spacing: 4
                Repeater {
                    model: backend.libraryCats
                    delegate: SquareButton {
                        required property var modelData
                        height: 22
                        text: modelData.label
                        active: backend.libraryFilter === modelData.key
                        enabled: backend.serviceReady
                        onClicked: backend.setLibraryFilter(modelData.key)
                    }
                }
            }
            // library list
            ListView {
                id: libList
                x: 0; y: catFlow.y + catFlow.height + 2
                width: parent.width
                height: Math.max(0, parent.height - y)
                clip: true
                model: backend.catalogFiltered
                spacing: 0
                delegate: Rectangle {
                    id: libRow
                    required property var modelData
                    required property int index
                    width: libList.width
                    height: 50
                    color: libMouse.containsMouse ? Theme.hoverFill : (backend.attachDef === libRow.modelData.id ? Theme.selectFill : (index % 2 === 0 ? Theme.inkSunken : "transparent"))
                    opacity: backend.serviceReady ? 1.0 : 0.45
                    Rectangle { x: 0; y: 0; width: 3; height: parent.height; color: backend.attachDef === libRow.modelData.id ? Theme.accentBright : "transparent" }
                    Rectangle { x: 8; y: 9; width: 4; height: 32; color: libRow.modelData.color }
                    Text {
                        x: 18; y: 5
                        width: parent.width - 118
                        text: libRow.modelData.name
                        color: Theme.text
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fsLabel
                        font.weight: Font.DemiBold
                        elide: Text.ElideRight
                    }
                    Text {
                        x: 18; y: 23
                        width: parent.width - 118
                        text: libRow.modelData.categoryLabel + " · " + libRow.modelData.roleLabel + " · " + libRow.modelData.sizeText + " · " + libRow.modelData.dryText
                        color: Theme.textTertiary
                        font.family: Theme.fontNumeric
                        font.pixelSize: 10
                        elide: Text.ElideRight
                    }
                    Text {
                        x: 18; y: 36
                        width: parent.width - 118
                        text: libRow.modelData.nodeCount > 0 ? ("接口：" + libRow.modelData.nodeText) : "无对接接口"
                        color: Theme.textTertiary
                        font.family: Theme.fontFamily
                        font.pixelSize: 9
                        elide: Text.ElideRight
                    }
                    MouseArea {
                        id: libMouse
                        anchors.fill: parent
                        hoverEnabled: true
                        enabled: backend.serviceReady && !backend.busy
                        onClicked: backend.setAttachDef(libRow.modelData.id)
                    }
                    SquareButton {
                        anchors.right: parent.right; anchors.rightMargin: 8
                        anchors.verticalCenter: parent.verticalCenter
                        width: 66; height: 24
                        text: "+ 添加"
                        primary: true
                        tip: "先把左侧零件行设为当前待插入件（接口节点会按兼容性着色），再点击添加"
                        enabled: backend.serviceReady && !backend.busy
                        onClicked: backend.addPart(libRow.modelData.id)
                    }
                }
                Text {
                    visible: libList.count === 0
                    x: 10; y: 10
                    text: backend.serviceReady ? "目录为空：核心未返回 part_catalog，无法添加零件（如实禁用）" : "核心编辑服务未就绪"
                    color: Theme.textTertiary
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fsCaption
                    width: libList.width - 20
                    wrapMode: Text.WordWrap
                }
            }
        }
    }

    // ------------------------------------------------------------------ panel 2: stage plan
    FloatingPanel {
        id: stagePanel
        panelId: "stage"
        title: "分级计划"
        subtitle: backend.stageEditing ? ("草稿编辑 · " + (backend.stageDirty ? "未应用" : "无改动")) : "核心 stage_plan"
        minW: 280
        minH: 120
        fallback: root.defPanel("stage")

        Column {
            anchors.fill: parent
            anchors.margins: 0

            // footer actions
            Row {
                id: stageFooter
                anchors.bottom: parent.bottom
                anchors.left: parent.left; anchors.leftMargin: 8
                anchors.right: parent.right; anchors.rightMargin: 8
                height: 28
                spacing: 4
                Rectangle { width: 1; height: 1; color: "transparent" }
                SquareButton {
                    visible: !backend.stageEditing
                    height: 24
                    text: "编辑分级"
                    enabled: backend.serviceReady && !backend.busy
                    primary: backend.serviceReady
                    onClicked: backend.stageBeginEdit()
                }
                SquareButton {
                    visible: backend.stageEditing
                    height: 24
                    text: "应用（提交核心）"
                    primary: true
                    enabled: backend.stageDirty && backend.serviceReady && !backend.busy
                    onClicked: backend.stageApply()
                }
                SquareButton {
                    visible: backend.stageEditing
                    height: 24
                    text: "放弃草稿"
                    onClicked: backend.stageDiscard()
                }
                SquareButton {
                    visible: backend.stageEditing
                    height: 24
                    text: "+ 分级"
                    onClicked: backend.stageAdd()
                }
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    visible: !backend.stageEditing
                    text: "分级由核心 stage_plan 驱动；编辑后提交核心校验"
                    color: Theme.textTertiary
                    font.family: Theme.fontFamily
                    font.pixelSize: 10
                }
            }

            // read-only (core plan)
            ListView {
                id: stageList
                visible: !backend.stageEditing
                x: 0; y: 0
                width: parent.width
                height: Math.max(0, parent.height - stageFooter.height - 4)
                clip: true
                model: backend.stagesModel
                spacing: 0
                delegate: Rectangle {
                    id: stRow
                    required property var modelData
                    required property int index
                    width: stageList.width
                    height: 24 + (stRow.modelData.actions ? stRow.modelData.actions.length : 0) * 18
                    color: stRow.index % 2 === 0 ? Theme.inkSunken : "transparent"
                    Rectangle { x: 0; y: parent.height - 1; width: parent.width; height: 1; color: Theme.grid }
                    Rectangle { x: 0; y: 0; width: 3; height: parent.height; color: Theme.prop }
                    Text { x: 10; y: 4; text: "第 " + (stRow.index + 1) + " 级 · " + (stRow.modelData.name || ""); color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fsLabel; font.weight: Font.DemiBold }
                    Repeater {
                        model: stRow.modelData.actions || []
                        delegate: Text {
                            required property var modelData
                            required property int index
                            x: 18; y: 22 + index * 18
                            width: stRow.width - 26
                            text: "· " + modelData.label + "  （" + modelData.type + " · " + modelData.partsText + "）"
                            color: Theme.textSecondary
                            font.family: Theme.fontNumeric
                            font.pixelSize: 10
                            elide: Text.ElideRight
                        }
                    }
                }
                Text { visible: stageList.count === 0; x: 10; y: 8; text: "核心尚未返回 stage_plan"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: Theme.fsCaption }
            }

            // draft editor
            ListView {
                id: draftList
                visible: backend.stageEditing
                x: 0; y: 0
                width: parent.width
                height: Math.max(0, parent.height - stageFooter.height - 4)
                clip: true
                model: backend.stagesModel
                spacing: 0
                delegate: Column {
                    id: draftStage
                    required property var modelData
                    required property int index
                    width: draftList.width
                    spacing: 3

                    Rectangle {
                        width: parent.width; height: 28
                        color: Theme.inkSunken
                        Rectangle { x: 0; y: parent.height - 1; width: parent.width; height: 1; color: Theme.line }
                        Rectangle { x: 0; y: 0; width: 3; height: parent.height; color: Theme.prop }
                        Text { x: 10; anchors.verticalCenter: parent.verticalCenter; text: "第 " + (draftStage.index + 1) + " 级"; color: Theme.textTertiary; font.family: Theme.fontNumeric; font.pixelSize: 10 }
                        TextInput {
                            id: stName
                            x: 62; anchors.verticalCenter: parent.verticalCenter
                            width: parent.width - 62 - 118
                            height: 22
                            clip: true
                            text: draftStage.modelData.name || ""
                            color: Theme.text
                            font.family: Theme.fontFamily
                            font.pixelSize: Theme.fsLabel
                            selectionColor: Theme.accentDim
                            onActiveFocusChanged: { if (activeFocus) backend.beginTextEdit(); }
                            onEditingFinished: { backend.endTextEdit(); backend.stageSetName(draftStage.index, text) }
                        }
                        SquareButton { x: parent.width - 112; anchors.verticalCenter: parent.verticalCenter; width: 30; height: 22; text: "↑"; enabled: draftStage.index > 0; onClicked: backend.stageMove(draftStage.index, -1) }
                        SquareButton { x: parent.width - 80; anchors.verticalCenter: parent.verticalCenter; width: 30; height: 22; text: "↓"; onClicked: backend.stageMove(draftStage.index, 1) }
                        SquareButton { x: parent.width - 48; anchors.verticalCenter: parent.verticalCenter; width: 40; height: 22; text: "删除"; danger: true; onClicked: backend.stageRemove(draftStage.index) }
                    }
                    Repeater {
                        model: draftStage.modelData.actions || []
                        delegate: Rectangle {
                            id: actRow
                            required property var modelData
                            required property int index
                            x: 6
                            width: draftStage.width - 12
                            height: 54
                            color: Theme.inkElevated
                            border.width: 1; border.color: Theme.line
                            radius: 0
                            SquareButton {
                                x: 6; y: 4; width: 112; height: 22
                                text: actRow.modelData.typeLabel
                                tip: "点击切换动作类型：" + backend.actionTypes.map(function (a) { return a.label }).join(" / ")
                                onClicked: backend.stageSetActionType(draftStage.index, actRow.index, root.nextActionType(actRow.modelData.type))
                            }
                            TextInput {
                                id: actLabel
                                x: 124; y: 4
                                width: actRow.width - 124 - 34; height: 22
                                clip: true
                                text: actRow.modelData.label || ""
                                color: Theme.text
                                font.family: Theme.fontFamily
                                font.pixelSize: Theme.fsCaption
                                selectionColor: Theme.accentDim
                                onActiveFocusChanged: { if (activeFocus) backend.beginTextEdit(); }
                                onEditingFinished: { backend.endTextEdit(); backend.stageSetActionLabel(draftStage.index, actRow.index, text) }
                            }
                            SquareButton { x: actRow.width - 30; y: 4; width: 24; height: 22; text: "×"; danger: true; tip: "删除动作"; onClicked: backend.stageRemoveAction(draftStage.index, actRow.index) }
                            // compatible target-part chips for this action type (engines / parachutes)
                            Row {
                                x: 6; y: 30
                                spacing: 3
                                Repeater {
                                    model: actRow.modelData.targets || []
                                    delegate: SquareButton {
                                        required property var modelData
                                        height: 20
                                        text: "#" + modelData.uid
                                        active: modelData.selected
                                        tip: "切换动作作用零件 #" + modelData.uid + " " + modelData.title + "（只列出适用于本动作类型的零件；未选 = 全部适用零件）"
                                        onClicked: backend.stageToggleActionPart(draftStage.index, actRow.index, modelData.uid)
                                    }
                                }
                            }
                            Text {
                                visible: (actRow.modelData.targetsHint || "") !== ""
                                x: 6; y: 31
                                text: actRow.modelData.targetsHint || ""
                                color: Theme.textTertiary
                                font.family: Theme.fontFamily
                                font.pixelSize: 9
                            }
                        }
                    }
                    Row {
                        x: 6
                        spacing: 4
                        Text { anchors.verticalCenter: parent.verticalCenter; text: "加动作"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 10 }
                        SquareButton { height: 22; text: "点火"; tip: "ignite_engines"; onClicked: backend.stageAddAction(draftStage.index, "ignite_engines") }
                        SquareButton { height: 22; text: "关机"; tip: "shutdown_engines"; onClicked: backend.stageAddAction(draftStage.index, "shutdown_engines") }
                        SquareButton { height: 22; text: "开伞"; tip: "deploy_parachute"; onClicked: backend.stageAddAction(draftStage.index, "deploy_parachute") }
                    }
                    Rectangle { width: parent.width; height: 6; color: "transparent" }
                }
            }
        }
    }

    // ------------------------------------------------------------------ panel 3: inspector
    FloatingPanel {
        id: inspectorPanel
        panelId: "inspector"
        title: "属性与接口"
        subtitle: backend.selectedUid >= 0 ? ("#" + backend.selectedUid + " " + (backend.selected.title || "")) : "未选中零件"
        minW: 280
        minH: 220
        fallback: root.defPanel("inspector")

        Flickable {
            id: inspFlick
            anchors.fill: parent
            anchors.topMargin: 6
            clip: true
            contentWidth: width
            contentHeight: inspCol.implicitHeight + 20
            boundsBehavior: Flickable.StopAtBounds
            flickableDirection: Flickable.VerticalFlick

            Column {
                id: inspCol
                x: 8
                width: inspFlick.width - 16
                spacing: 6

                Text {
                    visible: backend.selectedUid < 0
                    width: inspCol.width
                    text: "未选中零件。\n在 3D 视口中左键点击零件，或在左侧列表（拖拽前先在零件树里点选）选择零件；选中后此处显示其字段、接口节点（attachment_nodes）和属性 schema。"
                    color: Theme.textTertiary
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fsCaption
                    wrapMode: Text.WordWrap
                }

                // ---- selected header
                Column {
                    visible: backend.selectedUid >= 0
                    width: inspCol.width
                    spacing: 4

                    Rectangle { width: parent.width; height: 3; color: (backend.selected.color || Theme.accent) }
                    Row {
                        spacing: 8
                        Text { text: "#" + backend.selectedUid + " " + (backend.selected.title || ""); color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fsBody; font.weight: Font.DemiBold }
                        Text { anchors.verticalCenter: parent.verticalCenter; text: backend.selected.roleLabel + " · " + backend.selected.stageText; color: (backend.selected.color || Theme.textSecondary); font.family: Theme.fontFamily; font.pixelSize: Theme.fsCaption }
                    }
                    Text { text: "def: " + backend.selected.defId + "   ·   size: " + backend.selected.sizeText; color: Theme.textTertiary; font.family: Theme.fontNumeric; font.pixelSize: 10 }

                    Grid {
                        columns: 2; columnSpacing: 8; rowSpacing: 2
                        Repeater {
                            model: backend.selectedUid >= 0 ? [
                                { "k": "干重", "v": backend.selected.dryText || "—" },
                                { "k": "湿重", "v": backend.selected.wetText || "—" },
                                { "k": "推进剂", "v": backend.selected.propText || "—" },
                                { "k": "填充上限", "v": backend.selected.propCapText || "—" }
                            ] : []
                            delegate: Item {
                                required property var modelData
                                width: (inspCol.width - 8) / 2
                                height: 18
                                Text { anchors.left: parent.left; anchors.verticalCenter: parent.verticalCenter; text: modelData.k; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: Theme.fsCaption }
                                Text { anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter; text: modelData.v; color: Theme.text; font.family: Theme.fontNumeric; font.pixelSize: Theme.fsCaption }
                            }
                        }
                    }
                    Text { width: parent.width; text: "父件：" + (backend.selected.parentText || "—"); color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 10; elide: Text.ElideRight }
                    Text { width: parent.width; text: "位置：" + (backend.selected.posText || "—"); color: Theme.textTertiary; font.family: Theme.fontNumeric; font.pixelSize: 10; elide: Text.ElideRight }

                    Row {
                        spacing: 4
                        SquareButton { height: 24; text: backend.pendingMove ? "点击目标…" : "移动…"; active: backend.pendingMove; enabled: backend.serviceReady && !backend.busy; tip: "移动到另一个零件的空闲兼容接口（不能移到自身或子树）"; onClicked: backend.pendingMove ? backend.cancelMove() : backend.beginMoveSelected() }
                        SquareButton { height: 24; text: "聚焦 F"; onClicked: backend.focusSelected() }
                        SquareButton { height: 24; text: "删除"; danger: true; enabled: backend.serviceReady && !backend.busy; tip: "Delete（有子件时弹出确认，默认不级联）"; onClicked: backend.removeSelected() }
                    }
                    // delete confirmation: default is NON-cascading
                    Rectangle {
                        visible: backend.deletePrompt.uid !== undefined
                        width: parent.width; height: 78
                        color: Theme.inkSunken
                        border.width: 1; border.color: Theme.danger
                        radius: 0
                        Rectangle { x: 0; y: 0; width: 3; height: parent.height; color: Theme.danger }
                        Text {
                            x: 9; y: 4
                            width: parent.width - 14
                            height: 36
                            text: backend.deletePrompt.message || ""
                            color: Theme.text
                            font.family: Theme.fontFamily
                            font.pixelSize: 10
                            wrapMode: Text.WordWrap
                            clip: true
                        }
                        Row {
                            x: 9; y: 46
                            spacing: 3
                            SquareButton { width: 108; height: 24; text: "仅删本件(不级联)"; primary: true; tip: "默认不级联：核心若因仍有子件而拒绝，则保持原状并显示错误"; onClicked: backend.confirmDeleteNoCascade() }
                            SquareButton { width: 76; height: 24; text: "级联删子树"; danger: true; onClicked: backend.confirmDeleteCascade() }
                            SquareButton { width: 40; height: 24; text: "取消"; onClicked: backend.cancelDeletePrompt() }
                        }
                    }
                    // pending move hint
                    Rectangle {
                        visible: backend.pendingMove && backend.moveHint !== ""
                        width: parent.width; height: 30
                        color: Theme.selectFill
                        border.width: 1; border.color: Theme.prop
                        radius: 0
                        Text { x: 8; anchors.verticalCenter: parent.verticalCenter; width: parent.width - 14; text: backend.moveHint; color: Theme.propBright; font.family: Theme.fontFamily; font.pixelSize: 10; wrapMode: Text.WordWrap; maximumLineCount: 2; elide: Text.ElideRight }
                    }
                }

                // ---- attachment nodes
                Column {
                    visible: backend.selectedUid >= 0
                    width: inspCol.width
                    spacing: 2
                    Rectangle { width: parent.width; height: 24; color: Theme.inkElevated
                        Rectangle { x: 0; y: parent.height - 1; width: parent.width; height: 1; color: Theme.line }
                        Text { x: 6; anchors.verticalCenter: parent.verticalCenter; text: "接口节点 attachment_nodes（点击选为插入点）"; color: Theme.accentBright; font.family: Theme.fontFamily; font.pixelSize: Theme.fsCaption; font.weight: Font.DemiBold }
                    }
                    Text { visible: backend.selectedNodes.length === 0; text: "该零件定义无 attachment_nodes（核心目录未提供或零件不可对接）"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 10; wrapMode: Text.WordWrap; width: parent.width }
                    Repeater {
                        model: backend.selectedNodes
                        delegate: Rectangle {
                            id: nodeRow
                            required property var modelData
                            width: inspCol.width
                            height: nodeRow.modelData.compatible === false && (nodeRow.modelData.reason || "") !== "" ? 54 : 40
                            color: nodeMouse.containsMouse ? Theme.hoverFill : Theme.inkSunken
                            border.width: 1; border.color: root.stateColor(nodeRow.modelData.state); radius: 0
                            opacity: nodeRow.modelData.state === "incompatible" ? 0.78 : 1.0
                            Rectangle { x: 0; y: 0; width: 3; height: parent.height; color: root.stateColor(nodeRow.modelData.state) }
                            Text { x: 10; y: 3; text: nodeRow.modelData.label + "  ·  " + nodeRow.modelData.stateLabel; color: root.stateColor(nodeRow.modelData.state); font.family: Theme.fontFamily; font.pixelSize: Theme.fsCaption; font.weight: Font.DemiBold }
                            Text { x: 10; y: 19; width: parent.width - 16; text: nodeRow.modelData.posText + "  法向 " + nodeRow.modelData.normalText + "  " + nodeRow.modelData.radiusText + "  ·  " + nodeRow.modelData.typeText; color: Theme.textSecondary; font.family: Theme.fontNumeric; font.pixelSize: 9; elide: Text.ElideRight }
                            Text { visible: nodeRow.modelData.compatible === false && (nodeRow.modelData.reason || "") !== ""; x: 10; y: 34; width: parent.width - 16; text: "不可点击 · " + (nodeRow.modelData.reason || ""); color: Theme.danger; font.family: Theme.fontFamily; font.pixelSize: 9; elide: Text.ElideRight }
                            MouseArea { id: nodeMouse; anchors.fill: parent; hoverEnabled: true; enabled: nodeRow.modelData.state !== "incompatible" && !nodeRow.modelData.occupied; onClicked: backend.clickNode(nodeRow.modelData.uid, nodeRow.modelData.id) }
                        }
                    }
                }

                // ---- property schema
                Column {
                    visible: backend.selectedUid >= 0
                    width: inspCol.width
                    spacing: 2
                    Repeater {
                        model: backend.propGroups
                        delegate: Column {
                            id: grpCol
                            required property var modelData
                            width: inspCol.width
                            spacing: 2
                            Rectangle {
                                width: parent.width; height: 22; color: Theme.inkElevated
                                Text { x: 6; anchors.verticalCenter: parent.verticalCenter; text: (grpCol.modelData.open ? "▾ " : "▸ ") + grpCol.modelData.title + (grpCol.modelData.advanced ? "（高级 · 默认折叠）" : ""); color: Theme.accentBright; font.family: Theme.fontFamily; font.pixelSize: Theme.fsCaption; font.weight: Font.DemiBold }
                                MouseArea { anchors.fill: parent; onClicked: backend.toggleSchemaGroup(grpCol.modelData.key) }
                            }
                            Text { visible: grpCol.modelData.open && (grpCol.modelData.note || "") !== ""; width: parent.width; text: grpCol.modelData.note; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 9 }
                            Repeater {
                                model: grpCol.modelData.open ? (grpCol.modelData.rows || []) : []
                                delegate: Item {
                                    id: propRow
                                    required property var modelData
                                    width: grpCol.width
                                    height: modelData.kind === "number" && modelData.editable ? 44 : (modelData.editable ? 40 : 24)
                                    Rectangle { x: 0; y: parent.height - 1; width: parent.width; height: 1; color: Theme.grid }

                                    Text { x: 4; y: 4; width: parent.width * 0.42; text: propRow.modelData.label; color: propRow.modelData.editable ? Theme.text : Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: Theme.fsCaption; elide: Text.ElideRight }
                                    Text {
                                        x: parent.width * 0.42; y: 4
                                        width: parent.width * 0.58 - (propRow.modelData.editable ? 64 : 42)
                                        horizontalAlignment: Text.AlignRight
                                        text: propRow.modelData.display
                                        color: propRow.modelData.editable ? Theme.text : Theme.textTertiary
                                        font.family: Theme.fontNumeric
                                        font.pixelSize: Theme.fsCaption
                                        elide: Text.ElideRight
                                    }
                                    Text { visible: !propRow.modelData.editable; anchors.right: parent.right; anchors.rightMargin: 4; y: 5; text: "只读"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 9 }

                                    // editable number: − / + steppers
                                    Row {
                                        visible: propRow.modelData.editable && propRow.modelData.kind === "number"
                                        anchors.right: parent.right; anchors.rightMargin: 2; y: 2
                                        spacing: 2
                                        SquareButton { width: 26; height: 20; text: "−"; enabled: !backend.busy; onClicked: backend.stepProperty(backend.selectedUid, propRow.modelData.key, -1) }
                                        SquareButton { width: 26; height: 20; text: "+"; enabled: !backend.busy; onClicked: backend.stepProperty(backend.selectedUid, propRow.modelData.key, 1) }
                                    }
                                    // editable number: clickable bar (min..max)
                                    Rectangle {
                                        visible: propRow.modelData.editable && propRow.modelData.kind === "number"
                                        x: 4; y: 26; width: parent.width - 8; height: 12
                                        color: Theme.inkSunken
                                        border.width: 1; border.color: Theme.line
                                        Rectangle {
                                            x: 1; y: 1
                                            width: Math.max(0, Math.floor((parent.width - 2) * Theme.clamp01(propRow.modelData.level || 0)))
                                            height: parent.height - 2
                                            color: Theme.prop
                                            opacity: 0.55
                                        }
                                        Text { anchors.right: parent.right; anchors.rightMargin: 4; anchors.verticalCenter: parent.verticalCenter; text: propRow.modelData.hint || ""; color: Theme.textTertiary; font.family: Theme.fontNumeric; font.pixelSize: 9 }
                                        MouseArea {
                                            anchors.fill: parent
                                            enabled: !backend.busy
                                            onClicked: function (m) { backend.setPropertyFraction(backend.selectedUid, propRow.modelData.key, m.x / width) }
                                        }
                                    }
                                    // editable bool / enum / text
                                    SquareButton {
                                        visible: propRow.modelData.editable && propRow.modelData.kind === "bool"
                                        anchors.right: parent.right; anchors.rightMargin: 4; y: 3
                                        height: 20; width: 66
                                        text: propRow.modelData.value === true ? "开 ✓" : "关 ○"
                                        active: propRow.modelData.value === true
                                        enabled: !backend.busy
                                        onClicked: backend.togglePropertyBool(backend.selectedUid, propRow.modelData.key)
                                    }
                                    SquareButton {
                                        visible: propRow.modelData.editable && propRow.modelData.kind === "enum"
                                        anchors.right: parent.right; anchors.rightMargin: 4; y: 3
                                        height: 20; width: 90
                                        text: propRow.modelData.display + " ↻"
                                        enabled: !backend.busy
                                        onClicked: backend.cyclePropertyOption(backend.selectedUid, propRow.modelData.key)
                                    }
                                    TextInput {
                                        id: propText
                                        visible: propRow.modelData.editable && propRow.modelData.kind === "text"
                                        anchors.right: parent.right; anchors.rightMargin: 4; y: 3
                                        width: parent.width * 0.55; height: 20
                                        clip: true
                                        text: propRow.modelData.text || ""
                                        color: Theme.text
                                        font.family: Theme.fontNumeric
                                        font.pixelSize: Theme.fsCaption
                                        selectionColor: Theme.accentDim
                                        onActiveFocusChanged: { if (activeFocus) backend.beginTextEdit(); }
                                        onEditingFinished: { backend.endTextEdit(); backend.setPropertyText(backend.selectedUid, propRow.modelData.key, text) }
                                    }
                                    Text { visible: propRow.modelData.editable && propRow.modelData.kind === "number" && (propRow.modelData.hint || "") === ""; x: 4; y: 22; text: ""; }
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    // ------------------------------------------------------------------ panel 4: analysis & validation
    FloatingPanel {
        id: summaryPanel
        panelId: "summary"
        title: "分析与校验"
        subtitle: backend.serviceReady ? ("核心 rev " + backend.revision + " · 数据来自 craft-serve") : "服务未就绪"
        minW: 280
        minH: 136
        fallback: root.defPanel("summary")

        Flickable {
            id: sumFlick
            anchors.fill: parent
            anchors.topMargin: 6
            clip: true
            contentWidth: width
            contentHeight: sumCol.implicitHeight + 16
            boundsBehavior: Flickable.StopAtBounds
            Column {
                id: sumCol
                x: 8
                width: sumFlick.width - 16
                spacing: 4

                // hero metrics (core analysis only)
                Grid {
                    columns: 3
                    columnSpacing: 6
                    rowSpacing: 4
                    width: parent.width
                    Repeater {
                        model: [
                            { "k": "湿重 kg", "v": backend.summary.wetText || "—" },
                            { "k": "干重 kg", "v": backend.summary.dryText || "—" },
                            { "k": "推进剂 kg", "v": backend.summary.propText || "—" },
                            { "k": "Δv m/s", "v": backend.summary.dvText || "—" },
                            { "k": "TWR", "v": backend.summary.twrText || "—" },
                            { "k": "推力 (SL)", "v": backend.summary.thrustText || "—" }
                        ]
                        delegate: Item {
                            required property var modelData
                            width: (sumCol.width - 12) / 3
                            height: 30
                            Text { x: 0; y: 0; text: modelData.k; color: Theme.textTertiary; font.family: Theme.fontNumeric; font.pixelSize: 9 }
                            Text { x: 0; y: 11; width: parent.width; text: modelData.v; color: Theme.text; font.family: Theme.fontNumeric; font.pixelSize: Theme.fsLabel; font.weight: Font.DemiBold; elide: Text.ElideRight }
                        }
                    }
                }
                Text {
                    visible: (backend.analysisDelta || "") !== ""
                    width: parent.width
                    text: "变化（核心前后对比）：" + backend.analysisDelta
                    color: Theme.propBright
                    font.family: Theme.fontNumeric
                    font.pixelSize: 10
                    wrapMode: Text.WordWrap
                }
                Text { width: parent.width; text: (backend.summary.facts || "") + (backend.summary.revision !== undefined ? (" · rev " + backend.summary.revision) : ""); color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 9 }

                // stage summary from core analysis
                Rectangle { width: parent.width; height: 1; color: Theme.line }
                Text { text: "分级分析（核心 analysis.stages）"; color: Theme.accentBright; font.family: Theme.fontFamily; font.pixelSize: Theme.fsCaption; font.weight: Font.DemiBold }
                Repeater {
                    model: backend.stagesSummary
                    delegate: Rectangle {
                        id: sRow
                        required property var modelData
                        width: sumCol.width
                        height: 34
                        color: Theme.inkSunken
                        Rectangle { x: 0; y: 0; width: 3; height: parent.height; color: Theme.prop }
                        Text { x: 8; y: 3; text: sRow.modelData.name + " · " + sRow.modelData.wetText + " · Δv " + sRow.modelData.dvText + " · TWR " + sRow.modelData.twrText; color: Theme.text; font.family: Theme.fontNumeric; font.pixelSize: 10; elide: Text.ElideRight; width: parent.width - 12 }
                        Text { x: 8; y: 18; text: "推进剂 " + sRow.modelData.propText + " · 推力 " + sRow.modelData.thrustText + " · 燃烧 " + sRow.modelData.burnText + " · 发动机 " + sRow.modelData.engineCount + " · 零件 " + sRow.modelData.partCount; color: Theme.textTertiary; font.family: Theme.fontNumeric; font.pixelSize: 9; elide: Text.ElideRight; width: parent.width - 12 }
                    }
                }

                // validation (core validation payload)
                Rectangle { width: parent.width; height: 1; color: Theme.line }
                Text { text: "核心校验 validation"; color: Theme.accentBright; font.family: Theme.fontFamily; font.pixelSize: Theme.fsCaption; font.weight: Font.DemiBold }
                Text { visible: backend.validationErrors.length === 0 && backend.validationWarnings.length === 0; text: "无错误 · 无警告"; color: Theme.success; font.family: Theme.fontFamily; font.pixelSize: 10 }
                Repeater {
                    model: backend.validationErrors
                    delegate: Text { required property string modelData; width: sumCol.width; text: "✕ " + modelData; color: Theme.danger; font.family: Theme.fontFamily; font.pixelSize: 10; wrapMode: Text.WordWrap }
                }
                Repeater {
                    model: backend.validationWarnings
                    delegate: Text { required property string modelData; width: sumCol.width; text: "! " + modelData; color: Theme.warning; font.family: Theme.fontFamily; font.pixelSize: 10; wrapMode: Text.WordWrap }
                }
                Text { visible: (backend.importNote || "") !== ""; width: parent.width; text: backend.importNote || ""; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 10; wrapMode: Text.WordWrap }
                Text { visible: (backend.flightNote || "") !== ""; width: parent.width; text: backend.flightNote || ""; color: Theme.success; font.family: Theme.fontFamily; font.pixelSize: 10; wrapMode: Text.WordWrap }
            }
        }
    }

    // ------------------------------------------------------------------ clean viewport hint
    Rectangle {
        visible: !backend.panelsVisible
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 14
        anchors.horizontalCenter: parent.horizontalCenter
        width: cleanA.implicitWidth + 24; height: 24
        color: Theme.inkFloat
        opacity: 0.88
        border.width: 1; border.color: Theme.lineStrong
        radius: 0
        z: 20
        Text { id: cleanA; anchors.centerIn: parent; text: "干净视口 · Tab 恢复浮窗 · F 聚焦 · R 复位 · Delete 删除选中件 · H 帮助"; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: Theme.fsCaption }
    }

    // ------------------------------------------------------------------ file overlay (open / save as / import JNO)
    Item {
        id: fileOverlay
        anchors.fill: parent
        visible: root.fileOpen
        z: 680
        MouseArea { anchors.fill: parent; acceptedButtons: Qt.AllButtons; onPressed: function (m) { m.accepted = true } }
        Rectangle { anchors.fill: parent; color: "#99000000"; radius: 0 }
        Rectangle {
            anchors.centerIn: parent
            width: Math.min(700, root.width - 60)
            height: 330
            color: Theme.ink
            border.width: 1; border.color: Theme.lineStrong
            radius: 0
            Rectangle { x: 0; y: 0; width: parent.width; height: 2; color: Theme.prop }
            Text { x: 16; y: 12; text: "文件 · 打开载具 / 另存为 / 导入 JNO"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSubtitle; font.weight: Font.DemiBold }
            Rectangle { y: 44; width: parent.width; height: 1; color: Theme.line }

            // open
            Text { x: 16; y: 58; text: "打开原生载具包（pcw.craft/1）"; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: Theme.fsCaption }
            TextInput {
                id: openInput
                x: 16; y: 78; width: parent.width - 130; height: 28
                clip: true
                text: backend.defaultOpenPath
                color: Theme.text
                font.family: Theme.fontNumeric
                font.pixelSize: Theme.fsCaption
                selectionColor: Theme.accentDim
                Rectangle { z: -1; anchors.fill: parent; color: Theme.inkSunken; border.width: 1; border.color: Theme.lineStrong }
                onActiveFocusChanged: { if (activeFocus) backend.beginTextEdit(); }
                Keys.onReturnPressed: { backend.endTextEdit(); backend.openFromInput(openInput.text) }
            }
            SquareButton { x: parent.width - 106; y: 80; width: 90; height: 26; text: "打开"; primary: true; enabled: backend.serviceReady && !backend.busy; onClicked: { backend.endTextEdit(); if (backend.openFromInput(openInput.text)) root.fileOpen = false } }

            // save as
            Text { x: 16; y: 120; text: "另存为（仓库夹具不会写入；建议保存到用户目录）"; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: Theme.fsCaption }
            TextInput {
                id: saveInput
                x: 16; y: 140; width: parent.width - 130; height: 28
                clip: true
                text: backend.suggestedSavePath
                color: Theme.text
                font.family: Theme.fontNumeric
                font.pixelSize: Theme.fsCaption
                selectionColor: Theme.accentDim
                Rectangle { z: -1; anchors.fill: parent; color: Theme.inkSunken; border.width: 1; border.color: Theme.lineStrong }
                onActiveFocusChanged: { if (activeFocus) backend.beginTextEdit(); }
                Keys.onReturnPressed: { backend.endTextEdit(); if (backend.saveAs(saveInput.text)) root.fileOpen = false }
            }
            SquareButton { x: parent.width - 106; y: 142; width: 90; height: 26; text: "另存为"; primary: true; enabled: backend.serviceReady && !backend.busy; onClicked: { backend.endTextEdit(); if (backend.saveAs(saveInput.text)) root.fileOpen = false } }

            // import jno
            Text { x: 16; y: 182; text: "导入 JNO XML（由 tools.pcwformats compile 转成原生包，UI 不解析 XML）"; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: Theme.fsCaption }
            TextInput {
                id: jnoInput
                x: 16; y: 202; width: parent.width - 130; height: 28
                clip: true
                text: backend.defaultJnoPath
                color: Theme.text
                font.family: Theme.fontNumeric
                font.pixelSize: Theme.fsCaption
                selectionColor: Theme.accentDim
                Rectangle { z: -1; anchors.fill: parent; color: Theme.inkSunken; border.width: 1; border.color: Theme.lineStrong }
                onActiveFocusChanged: { if (activeFocus) backend.beginTextEdit(); }
                Keys.onReturnPressed: { backend.endTextEdit(); if (backend.importJno(jnoInput.text)) root.fileOpen = false }
            }
            SquareButton { x: parent.width - 106; y: 204; width: 90; height: 26; text: "导入 JNO"; enabled: backend.serviceReady && !backend.busy; onClicked: { backend.endTextEdit(); if (backend.importJno(jnoInput.text)) root.fileOpen = false } }

            Text {
                x: 16; y: 248; width: parent.width - 32
                text: (backend.serviceReady ? ("当前：核心 craft-serve 就绪 · " + backend.serviceDetail) : ("核心编辑服务未就绪：" + backend.serviceDetail)) + (backend.importNote !== "" ? ("\n" + backend.importNote) : "")
                color: backend.serviceReady ? Theme.textTertiary : Theme.danger
                font.family: Theme.fontFamily
                font.pixelSize: 10
                wrapMode: Text.WordWrap
            }
            SquareButton { anchors.right: parent.right; anchors.rightMargin: 16; anchors.bottom: parent.bottom; anchors.bottomMargin: 10; text: "关闭 (Esc)"; onClicked: { backend.endTextEdit(); root.fileOpen = false } }
        }
    }

    // ------------------------------------------------------------------ overlays & toasts
    HelpOverlay { z: 690 }
    SettingsOverlay { z: 700 }
    ToastStack { z: 900 }
}