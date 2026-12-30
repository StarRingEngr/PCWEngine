import QtQuick
import "../qml"

// PCWEngine v4 Home — own rectilinear "drafting table" identity (no game UI copied).
Item {
    id: root
    anchors.fill: parent
    focus: true

    property string openDialogMode: "" // "" | "design" | "flight" | "jno"
    property string openPathText: backend.defaultCraftPath
    property string jnoPathText: backend.jnoDefaultPath

    function closeDialogs() {
        openDialogMode = ""
        backend.setInputEditing(false)
        backend.closeOverlays()
    }

    // ------------------------------------------------------------------ drafting grid background
    Canvas {
        id: bg
        anchors.fill: parent
        antialiasing: false
        onPaint: {
            var ctx = getContext("2d")
            ctx.reset()
            ctx.fillStyle = Theme.backdrop
            ctx.fillRect(0, 0, width, height)
            // fine grid, clipped to a drafting field on the right
            ctx.strokeStyle = "rgba(56,182,255,0.055)"
            ctx.lineWidth = 1
            var step = 48
            for (var x = 0; x < width; x += step) {
                ctx.beginPath(); ctx.moveTo(x + 0.5, 0); ctx.lineTo(x + 0.5, height); ctx.stroke()
            }
            for (var y = 0; y < height; y += step) {
                ctx.beginPath(); ctx.moveTo(0, y + 0.5); ctx.lineTo(width, y + 0.5); ctx.stroke()
            }
            // diagonal drafting hatching accent (static decorative signature)
            ctx.strokeStyle = "rgba(56,182,255,0.08)"
            for (var i = 0; i < 26; i++) {
                ctx.beginPath()
                ctx.moveTo(width - 520 + i * 22, 0)
                ctx.lineTo(width - 520 + i * 22 - 240, 260)
                ctx.stroke()
            }
            // orbital drafting arcs (static)
            ctx.strokeStyle = "rgba(56,182,255,0.12)"
            ctx.lineWidth = 1
            var cx = width - 320, cy = 430
            for (var r = 120; r <= 420; r += 75) {
                ctx.beginPath(); ctx.arc(cx, cy, r, Math.PI * 0.95, Math.PI * 1.85); ctx.stroke()
            }
            // a technical rocket schematic silhouette, drawn in rectilinear strokes
            ctx.strokeStyle = "rgba(255,154,61,0.45)"
            ctx.lineWidth = 1.5
            var sx = width - 320, sy = 250
            ctx.strokeRect(sx - 18, sy - 80, 36, 150)
            ctx.strokeRect(sx - 26, sy + 70, 52, 22)
            ctx.beginPath()
            ctx.moveTo(sx - 18, sy - 80); ctx.lineTo(sx, sy - 132); ctx.lineTo(sx + 18, sy - 80)
            ctx.stroke()
            ctx.strokeRect(sx - 30, sy + 92, 12, 34)
            ctx.strokeRect(sx - 6, sy + 92, 12, 34)
            ctx.strokeRect(sx + 18, sy + 92, 12, 34)
            ctx.beginPath(); ctx.moveTo(sx, sy - 132); ctx.lineTo(sx, sy - 176); ctx.stroke()
            ctx.setLineDash([4, 4])
            ctx.strokeStyle = "rgba(56,182,255,0.35)"
            ctx.beginPath(); ctx.moveTo(sx - 62, sy); ctx.lineTo(sx + 62, sy); ctx.stroke()
            ctx.beginPath(); ctx.moveTo(sx, sy - 190); ctx.lineTo(sx, sy + 180); ctx.stroke()
            ctx.setLineDash([])
        }
        onWidthChanged: requestPaint()
        onHeightChanged: requestPaint()
        Component.onCompleted: requestPaint()
    }

    // ------------------------------------------------------------------ top rail
    Rectangle {
        id: topBar
        x: 0; y: 2; width: parent.width; height: 44
        color: "#0A1016"
        border.width: 0
        Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: Theme.line }
    }
    Row {
        x: 22; y: 8; height: 32; spacing: 10
        Rectangle { width: 4; height: 28; color: Theme.accent }
        Text {
            text: "PCWENGINE"
            color: Theme.text
            font.family: Theme.fontFamily
            font.pixelSize: 17
            font.letterSpacing: 2.4
            font.weight: Font.DemiBold
            anchors.verticalCenter: parent.verticalCenter
        }
        Text {
            text: "// VEHICLE LAB · V4"
            color: Theme.textTertiary
            font.family: Theme.fontNumeric
            font.pixelSize: 11
            anchors.verticalCenter: parent.verticalCenter
        }
        Rectangle {
            visible: backend.mockMode
            width: mockTxt.implicitWidth + 16; height: 20
            color: "#2B2317"; border.width: 1; border.color: Theme.prop; radius: 0
            anchors.verticalCenter: parent.verticalCenter
            Text {
                id: mockTxt
                anchors.centerIn: parent
                text: "MOCK CORE · 非物理演示"
                color: Theme.propBright
                font.family: Theme.fontNumeric
                font.pixelSize: 10
            }
        }
    }
    Row {
        anchors.right: parent.right
        anchors.rightMargin: 18
        y: 10
        spacing: 8
        SquareButton { width: 72; height: 26; text: "帮助"; onClicked: backend.toggleHelp() }
        SquareButton { width: 72; height: 26; text: "设置"; onClicked: backend.toggleSettings() }
        SquareButton { width: 72; height: 26; text: "关于"; onClicked: backend.toggleAbout() }
    }

    // ------------------------------------------------------------------ hero left
    Item {
        x: 54; y: 104
        width: 640; height: 250
        Rectangle { x: 0; y: 0; width: 3; height: 128; color: Theme.prop }
        Text {
            x: 20; y: -4
            text: "参数化载具\n设计台与飞行实验室"
            color: Theme.text
            font.family: Theme.fontFamily
            font.pixelSize: 42
            font.weight: Font.DemiBold
            lineHeight: 1.12
        }
        Text {
            x: 22; y: 128
            width: 560
            text: "围绕原生 pcw.craft/1 与核心权威协议构建：3D 圆台拼装 · 瞬时质心锁定飞行 · 行星轨迹视图。所有物理、飞控、Stage 与统计均由核心计算，UI 只负责表现与交互。"
            color: Theme.textSecondary
            font.family: Theme.fontFamily
            font.pixelSize: 13
            wrapMode: Text.WordWrap
            lineHeight: 1.45
        }
        Row {
            x: 22; y: 208
            spacing: 18
            Repeater {
                model: [
                    ["FORMAT", "pcw.craft / 1"],
                    ["SHELL", "Single Window"],
                    ["AUTHORITY", "Core Derived"]
                ]
                delegate: Rectangle {
                    width: 150; height: 42
                    color: "#0C141C"
                    border.width: 1; border.color: Theme.line
                    Rectangle { width: 2; height: 42; color: Theme.accent }
                    Text { x: 12; y: 6; text: modelData[0]; color: Theme.textTertiary; font.family: Theme.fontNumeric; font.pixelSize: 9; font.letterSpacing: 1.2 }
                    Text { x: 12; y: 20; text: modelData[1]; color: Theme.text; font.family: Theme.fontNumeric; font.pixelSize: 12 }
                }
            }
        }
    }

    // ------------------------------------------------------------------ 4 rectangular entrances
    Row {
        id: entrances
        x: 54; y: 404
        spacing: 14
        Repeater {
            model: [
                { "code": "01", "title": "新建设计", "sub": "由核心新建控制舱根，进入 3D 拼装", "accent": Theme.prop, "action": "new" },
                { "code": "02", "title": "打开原生载具", "sub": "读取 pcw.craft/1 包并交给核心", "accent": Theme.accent, "action": "design" },
                { "code": "03", "title": "导入 JNO", "sub": "调用 tools.pcwformats CLI 转换（UI 不解析 XML）", "accent": "#3ED39B", "action": "jno" },
                { "code": "04", "title": "直接试飞", "sub": "打开原生载具进入同窗口飞行页", "accent": "#C792FF", "action": "flight" }
            ]
            delegate: Rectangle {
                width: 258; height: 166
                color: cardMouse.containsMouse ? "#14212E" : "#0C131B"
                border.width: 1
                border.color: cardMouse.containsMouse ? modelData.accent : Theme.line
                radius: 0
                Rectangle { x: 0; y: 0; width: 3; height: parent.height; color: modelData.accent }
                Text { x: 18; y: 14; text: modelData.code; color: modelData.accent; font.family: Theme.fontNumeric; font.pixelSize: 12; font.letterSpacing: 1.5 }
                Text { x: 18; y: 42; text: modelData.title; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 19; font.weight: Font.DemiBold }
                Text { x: 18; y: 78; width: parent.width - 34; text: modelData.sub; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 12; wrapMode: Text.WordWrap; lineHeight: 1.35 }
                Row {
                    x: 18; y: parent.height - 36
                    spacing: 6
                    Rectangle { width: 42; height: 2; color: modelData.accent; anchors.verticalCenter: parent.verticalCenter }
                    Text { text: "ENTER"; color: Theme.textTertiary; font.family: Theme.fontNumeric; font.pixelSize: 10 }
                }
                MouseArea {
                    id: cardMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    preventStealing: true
                    onClicked: {
                        if (modelData.action === "new") backend.newDesign()
                        else if (modelData.action === "design") { root.openDialogMode = "design"; root.openPathText = backend.defaultCraftPath }
                        else if (modelData.action === "flight") { root.openDialogMode = "flight"; root.openPathText = backend.defaultCraftPath }
                        else { root.openDialogMode = "jno"; root.jnoPathText = backend.jnoDefaultPath }
                    }
                }
            }
        }
    }

    // ------------------------------------------------------------------ recent strip
    Rectangle {
        x: 54; y: 596
        width: 970; height: 224
        color: "#0A1118"; border.width: 1; border.color: Theme.line; radius: 0
        Rectangle { x: 0; y: 0; width: parent.width; height: 28; color: "#111A24" }
        Rectangle { x: 0; y: 28; width: parent.width; height: 1; color: Theme.line }
        Text { x: 12; y: 6; text: "最近载具 / RECENT PACKAGES"; color: Theme.textSecondary; font.family: Theme.fontNumeric; font.pixelSize: 11; font.letterSpacing: 0.8 }
        Text { visible: backend.recentFiles.length === 0; x: 14; y: 52; text: "暂无最近载具 — 从上方入口新建或打开 pcw.craft/1 包"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 12 }
        ListView {
            x: 10; y: 34; width: parent.width - 20; height: parent.height - 42
            clip: true
            spacing: 4
            model: backend.recentFiles
            delegate: Rectangle {
                width: ListView.view.width; height: 36
                color: rowMouse.containsMouse ? Theme.hoverFill : "transparent"
                border.width: 0
                Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: Theme.grid }
                Text { x: 4; y: 4; width: parent.width - 160; text: modelData; color: Theme.textSecondary; font.family: Theme.fontNumeric; font.pixelSize: 11; elide: Text.ElideMiddle }
                Row {
                    anchors.right: parent.right; anchors.rightMargin: 4; anchors.verticalCenter: parent.verticalCenter
                    spacing: 6
                    SquareButton { width: 58; height: 24; text: "设计"; onClicked: backend.openDesign(modelData) }
                    SquareButton { width: 58; height: 24; text: "试飞"; onClicked: backend.openFlight(modelData) }
                }
                MouseArea { id: rowMouse; anchors.fill: parent; hoverEnabled: true; acceptedButtons: Qt.NoButton }
            }
        }
    }

    // ------------------------------------------------------------------ status / service hint
    Rectangle {
        x: 54; y: 836
        width: 970; height: 38
        color: "#0A1016"; border.width: 1; border.color: Theme.line; radius: 0
        Rectangle { x: 0; y: 0; width: 3; height: parent.height; color: backend.mockMode ? Theme.prop : Theme.accent }
        Text {
            x: 14; y: 10
            width: parent.width - 28
            text: backend.statusText.length > 0 ? backend.statusText : backend.serviceHint
            color: backend.statusText.length > 0 ? Theme.toneColor(backend.statusTone) : Theme.textSecondary
            font.family: Theme.fontFamily
            font.pixelSize: 12
            elide: Text.ElideRight
        }
    }

    // ------------------------------------------------------------------ overlays (all in-window, rectilinear)
    Rectangle {
        visible: root.openDialogMode !== ""
        anchors.fill: parent
        color: "#06090D"; opacity: 0.78
        MouseArea { anchors.fill: parent; onClicked: { } }
    }
    Rectangle {
        visible: root.openDialogMode !== ""
        anchors.centerIn: parent
        width: 640; height: 218
        color: Theme.ink; border.width: 1; border.color: Theme.accent; radius: 0
        Rectangle { width: parent.width; height: 2; color: Theme.accent }
        Text {
            x: 18; y: 14
            text: root.openDialogMode === "design" ? "打开原生载具（设计页）" : (root.openDialogMode === "flight" ? "打开原生载具（同窗口试飞）" : "导入 JNO（tools.pcwformats CLI 转换）")
            color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 15; font.weight: Font.DemiBold
        }
        Text {
            x: 18; y: 50
            text: root.openDialogMode === "jno" ? "JNO XML 文件路径（转换由外部格式库完成，UI 不解析 XML）" : "pcw.craft/1 原生包路径（相对仓库根或绝对路径）"
            color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 11
        }
        Rectangle {
            x: 18; y: 78; width: parent.width - 36; height: 32
            color: Theme.inkSunken; border.width: 1; border.color: input.activeFocus ? Theme.accent : Theme.line; radius: 0
            TextInput {
                id: input
                anchors.fill: parent
                anchors.leftMargin: 8; anchors.rightMargin: 8
                verticalAlignment: TextInput.AlignVCenter
                color: Theme.text
                selectionColor: Theme.accentDim
                selectedTextColor: Theme.text
                font.family: Theme.fontNumeric
                font.pixelSize: 12
                clip: true
                text: root.openDialogMode === "jno" ? root.jnoPathText : root.openPathText
                onTextEdited: {
                    if (root.openDialogMode === "jno") root.jnoPathText = text
                    else root.openPathText = text
                }
                onActiveFocusChanged: backend.setInputEditing(activeFocus)
                Keys.onReturnPressed: root.confirmOpenDialog()
                Keys.onEscapePressed: root.closeDialogs()
            }
        }
        Row {
            x: 18; y: parent.height - 44
            spacing: 10
            SquareButton {
                width: 136; height: 28; text: "确认转换并打开"; primary: true
                onClicked: root.confirmOpenDialog()
            }
            SquareButton { width: 86; height: 28; text: "取消"; onClicked: root.closeDialogs() }
        }
        Text {
            x: 176; y: parent.height - 36
            text: root.openDialogMode === "jno" ? "输出到用户配置目录，不触碰仓库夹具" : "核心未就绪时设计页会明确禁用修改"
            color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 11
        }
    }
    function confirmOpenDialog() {
        var mode = root.openDialogMode
        var p = mode === "jno" ? root.jnoPathText : root.openPathText
        root.openDialogMode = ""
        backend.setInputEditing(false)
        if (mode === "jno") backend.importJno(p)
        else if (mode === "flight") backend.openFlight(p)
        else backend.openDesign(p)
    }

    // help overlay
    Rectangle {
        visible: backend.helpOpen
        anchors.centerIn: parent
        width: 660; height: 420
        color: Theme.ink; border.width: 1; border.color: Theme.accent; radius: 0
        Rectangle { width: parent.width; height: 28; color: Theme.inkElevated; Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: Theme.line } }
        Text { x: 12; y: 6; text: "帮助 · PCWEngine v4 单窗口工作流"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 13; font.weight: Font.DemiBold }
        SquareButton { anchors.right: parent.right; anchors.rightMargin: 4; y: 3; width: 40; height: 22; text: "×"; onClicked: backend.closeOverlays() }
        Column {
            x: 18; y: 42; width: parent.width - 36; spacing: 9
            Text { width: parent.width; text: "1 · 主页：新建设计 / 打开原生载具 / 导入 JNO / 直接试飞 四个入口；所有确认与设置均为窗口内浮层。"; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 12; wrapMode: Text.WordWrap }
            Text { width: parent.width; text: "2 · 设计页：仅展示 catalog 中 mvp_visible 的三个零件（控制舱 / 储罐 / 发动机）。拖拽或点击节点吸附；选中控制舱/储罐可拖动 3D 顶/底半径与高度手柄，松手由核心 set_geometry 重算；发动机仅参数面板。"; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 12; wrapMode: Text.WordWrap }
            Text { width: parent.width; text: "3 · 试飞：先保存，再在同一窗口切换到飞行页；不打开第二个图形窗口，不启动子进程窗口。"; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 12; wrapMode: Text.WordWrap }
            Text { width: parent.width; text: "4 · 飞行页按键：W 低头 / S 抬头 · A 左偏航 / D 右偏航 · Q 左滚转 / E 右滚转 · Shift 增油门 / Ctrl 减油门 · Z 满油门 / X 关油门 · Space 激活下一级（无自动重复）· 右键拖拽环绕 · 滚轮缩放 · F 或双击复位 · Tab 隐藏浮窗 · P 暂停 · R 重置需确认 · V 切换飞船/行星视图 · H 或 F1 帮助。"; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 12; wrapMode: Text.WordWrap }
            Text { width: parent.width; text: "5 · 架构边界：UI 只消费核心返回的 craft / analysis / validation / Derived / 事件与 trajectory 查询；不解析 XML、不计算物理/飞控/轨道。"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 12; wrapMode: Text.WordWrap }
        }
    }
    // about overlay
    Rectangle {
        visible: backend.aboutOpen
        anchors.centerIn: parent
        width: 560; height: 240
        color: Theme.ink; border.width: 1; border.color: Theme.lineStrong; radius: 0
        Rectangle { width: parent.width; height: 28; color: Theme.inkElevated }
        Text { x: 12; y: 6; text: "关于 · PCWEngine UI v4"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 13; font.weight: Font.DemiBold }
        SquareButton { anchors.right: parent.right; anchors.rightMargin: 4; y: 3; width: 40; height: 22; text: "×"; onClicked: backend.closeOverlays() }
        Column {
            x: 18; y: 44; width: parent.width - 36; spacing: 10
            Text { text: "PCWEngine 参数化载具设计器 / 飞行器 · v4 单窗口页面栈"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 14 }
            Text { width: parent.width; text: "自有技术制图台视觉：直角、极简、无圆角浮窗。设计页与飞行页各自拥有独立页面 controller，共享唯一窗口壳，无共享 mode controller。"; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 12; wrapMode: Text.WordWrap }
            Text { width: parent.width; text: backend.serviceHint; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 12; wrapMode: Text.WordWrap }
        }
    }
    // settings overlay (in-window; key rebinding lives in flight page settings)
    Rectangle {
        visible: backend.settingsOpen
        anchors.centerIn: parent
        width: 620; height: 260
        color: Theme.ink; border.width: 1; border.color: Theme.lineStrong; radius: 0
        Rectangle { width: parent.width; height: 28; color: Theme.inkElevated }
        Text { x: 12; y: 6; text: "设置 · 界面与运行模式"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 13; font.weight: Font.DemiBold }
        SquareButton { anchors.right: parent.right; anchors.rightMargin: 4; y: 3; width: 40; height: 22; text: "×"; onClicked: backend.closeOverlays() }
        Column {
            x: 18; y: 44; width: parent.width - 36; spacing: 12
            Row { spacing: 12
                Rectangle { width: 6; height: 22; color: backend.mockMode ? Theme.prop : Theme.accent }
                Text { text: backend.mockMode ? "当前：Mock 模式（--mock / PCW_UI_V4_MOCK=1）" : "当前：真实核心模式"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 13 }
            }
            Text { width: parent.width; text: "飞行页设置浮窗提供完整键位改键、冲突提示与恢复默认（保存在用户配置目录 ui_settings.json，不写入仓库）。"; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 12; wrapMode: Text.WordWrap }
            Text { width: parent.width; text: "布局持久化：设计页与飞行页各写自己的 layout_v4_*.json；浮窗可拖动、折叠、关闭、吸附左右/顶部并自动保存。"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 12; wrapMode: Text.WordWrap }
        }
    }

    // toast
    Rectangle {
        id: toast
        visible: toastText.text.length > 0
        width: Math.min(root.width - 80, toastText.implicitWidth + 34)
        height: 34
        anchors.horizontalCenter: parent.horizontalCenter
        y: parent.height - 58
        color: Theme.inkFloat; border.width: 1
        border.color: Theme.toneColor(backend.toastTone); radius: 0
        Text { id: toastText; anchors.centerIn: parent; text: backend.toastText; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 12 }
    }
    Timer { id: toastTimer; interval: 3200; onTriggered: toast.visible = false }
    Connections {
        target: backend
        function onToastPosted(t, tone) { toast.visible = true; toastTimer.restart() }
    }
    Component.onCompleted: forceActiveFocus()
}