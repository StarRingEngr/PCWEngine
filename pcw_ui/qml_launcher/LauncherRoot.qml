import QtQuick
import QtQuick.Window 2.15
import "../qml"

// PCWEngine v3 launcher home — the user-facing entry when running `py -m pcw_ui` with no args.
// Rectilinear instrument-console identity (radius 0).  The launcher owns no mode state: it only
// prepares a craft path (new blank / existing native / JNO import via pcwformats CLI) and starts
// the independent designer or flight process.
Item {
    id: root
    width: 1280
    height: 720
    focus: true

    Rectangle { anchors.fill: parent; color: Theme.backdrop }

    // fine engineering grid backdrop
    Repeater {
        model: 24
        Rectangle { x: index * 64; y: 0; width: 1; height: root.height; color: Theme.grid; opacity: 0.55 }
    }
    Repeater {
        model: 14
        Rectangle { x: 0; y: index * 64; width: root.width; height: 1; color: Theme.grid; opacity: 0.55 }
    }

    // top identity bar
    Rectangle {
        id: topBar
        x: 0; y: 0; width: root.width; height: 64
        color: Theme.inkElevated
        border.width: 0
        Rectangle { x: 0; y: parent.height - 1; width: parent.width; height: 1; color: Theme.lineStrong }
        Rectangle { x: 28; y: 16; width: 4; height: 32; color: Theme.accent }
        Text { x: 44; y: 10; text: "PCWEngine"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fsHero; font.weight: Font.Bold }
        Text { x: 46; y: 44; text: "CRAFT WORKBENCH · 设计器 / 飞行器 独立双应用入口"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: Theme.fsCaption }
        Text { anchors.right: parent.right; anchors.rightMargin: 28; y: 25; text: "v3 · pcw.craft/1 原生包 · 只消费核心协议"; color: Theme.textTertiary; font.family: Theme.fontNumeric; font.pixelSize: Theme.fsCaption }
    }

    // ── card 1: new design
    Rectangle {
        id: cardNew
        x: 28; y: 92; width: 388; height: 228
        color: Theme.ink
        border.width: 1; border.color: Theme.line
        radius: 0
        Rectangle { x: 0; y: 0; width: parent.width; height: 32; color: Theme.inkElevated }
        Rectangle { x: 0; y: 31; width: parent.width; height: 1; color: Theme.line }
        Rectangle { x: 0; y: 0; width: 3; height: parent.height; color: Theme.accent }
        Text { x: 14; y: 7; text: "01 · 新建设计"; color: Theme.accentBright; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSubtitle; font.weight: Font.DemiBold }
        Text {
            x: 16; y: 48; width: parent.width - 32
            text: "写入“单指令舱种子 + 地球发射台场景模板”的新原生 pcw.craft/1 到用户配置目录（不计算物理），再以设计器独立进程打开。"
            color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: Theme.fsLabel; wrapMode: Text.WordWrap
        }
        Text { x: 16; y: 108; text: "输出：" + backend.repoText + "\\..\\PCWEngine\\launcher_new_craft.pcwcraft.json"; color: Theme.textTertiary; font.family: Theme.fontNumeric; font.pixelSize: 10; width: parent.width - 32; elide: Text.ElideMiddle }
        SquareButton { x: 16; y: 168; width: 180; height: 36; text: "新建设计 → 设计器"; primary: true; onClicked: backend.newDesign() }
        Text { x: 208; y: 176; text: "py -m pcw_ui.design <新文件>"; color: Theme.textTertiary; font.family: Theme.fontNumeric; font.pixelSize: 10 }
    }

    // ── card 2: open native package → choose designer / flight
    Rectangle {
        id: cardOpen
        x: 436; y: 92; width: 570; height: 342
        color: Theme.ink
        border.width: 1; border.color: Theme.line
        radius: 0
        Rectangle { x: 0; y: 0; width: parent.width; height: 32; color: Theme.inkElevated }
        Rectangle { x: 0; y: 31; width: parent.width; height: 1; color: Theme.line }
        Rectangle { x: 0; y: 0; width: 3; height: parent.height; color: Theme.prop }
        Text { x: 14; y: 7; text: "02 · 打开原生载具 · 选择设计器 / 飞行器"; color: Theme.propBright; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSubtitle; font.weight: Font.DemiBold }
        Text { x: 16; y: 48; text: "原生包路径（pcw.craft/1，可手动输入或粘贴）"; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: Theme.fsLabel }

        Rectangle {
            x: 16; y: 72; width: parent.width - 32; height: 34
            color: Theme.inkSunken; border.width: 1; border.color: Theme.lineStrong; radius: 0
            TextInput {
                id: craftInput
                anchors.fill: parent
                anchors.margins: 8
                text: backend.craftPath
                color: Theme.text
                font.family: Theme.fontNumeric
                font.pixelSize: Theme.fsLabel
                selectionColor: Theme.accentDim
                selectByMouse: true
                onTextEdited: backend.setCraftPath(text)
            }
        }
        Text {
            x: 16; y: 114; width: parent.width - 32
            text: "设计器与飞行器是两个彻底独立的入口，不共用 mode controller：设计器只经核心 craft-serve 编辑并另存；飞行器只加载原生包做核心仿真。"
            color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: Theme.fsCaption; wrapMode: Text.WordWrap
        }
        Row {
            x: 16; y: 184; spacing: 12
            SquareButton { width: 230; height: 46; text: "用设计器打开（编辑）"; primary: true; tip: "独立子进程：py -m pcw_ui.design <path>"; onClicked: backend.openInDesigner() }
            SquareButton { width: 230; height: 46; text: "用飞行器打开（试飞 / 观测）"; tip: "独立子进程：py -m pcw_ui.flight <path>"; onClicked: backend.openInFlight() }
        }
        Rectangle {
            x: 16; y: 246; width: parent.width - 32; height: 78
            color: Theme.inkSunken; border.width: 1; border.color: Theme.line; radius: 0
            Text { x: 10; y: 6; text: "进入后如何操作"; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: Theme.fsCaption; font.weight: Font.DemiBold }
            Text { x: 10; y: 24; width: parent.width - 20; text: "设计器：左键选择，右键拖动环绕，中键平移，滚轮缩放；库行点选待插入件，再点 3D 或检查器中的兼容节点后「+ 添加」；Ctrl+S 保存，Ctrl+T 试飞。"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 10; wrapMode: Text.WordWrap }
            Text { x: 10; y: 50; width: parent.width - 20; text: "飞行器：Space 下一级；Shift/Ctrl 节流；Z/X 满/零；W/S 俯仰，A/D 偏航，Q/E 滚转；右键拖动环绕，左键拖动 3D 双环；F 复位视角；H 帮助。"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 10; wrapMode: Text.WordWrap }
        }
    }

    // ── card 3: import JNO
    Rectangle {
        id: cardJno
        x: 28; y: 338; width: 388; height: 230
        color: Theme.ink
        border.width: 1; border.color: Theme.line
        radius: 0
        Rectangle { x: 0; y: 0; width: parent.width; height: 32; color: Theme.inkElevated }
        Rectangle { x: 0; y: 31; width: parent.width; height: 1; color: Theme.line }
        Rectangle { x: 0; y: 0; width: 3; height: parent.height; color: Theme.success }
        Text { x: 14; y: 7; text: "03 · 导入 JNO XML"; color: Theme.success; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSubtitle; font.weight: Font.DemiBold }
        Text { x: 16; y: 48; text: "JNO 文件路径（由 tools.pcwformats CLI 编译，UI 不解析 XML）"; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: Theme.fsLabel }
        Rectangle {
            x: 16; y: 70; width: parent.width - 32; height: 32
            color: Theme.inkSunken; border.width: 1; border.color: Theme.lineStrong; radius: 0
            TextInput {
                anchors.fill: parent; anchors.margins: 7
                text: backend.jnoPath
                color: Theme.text
                font.family: Theme.fontNumeric
                font.pixelSize: Theme.fsCaption
                selectionColor: Theme.accentDim
                selectByMouse: true
                onTextEdited: backend.setJnoPath(text)
            }
        }
        SquareButton { x: 16; y: 122; width: 220; height: 34; text: "导入 JNO → 设计器（可查看警告）"; onClicked: backend.importJno() }
        Text {
            x: 16; y: 172; width: parent.width - 32
            text: "流程：pcwformats compile XML → 原生 pcw.craft/1（保存到用户配置目录，不触碰仓库夹具）→ 启动设计器并显示导入警告。"
            color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: Theme.fsCaption; wrapMode: Text.WordWrap
        }
    }

    // ── overall status bar
    Rectangle {
        id: statusBar
        x: 28; y: 588; width: root.width - 56; height: 96
        color: Theme.ink
        border.width: 1; border.color: backend.statusTone === "danger" ? Theme.danger : (backend.statusTone === "success" ? Theme.success : Theme.lineStrong)
        radius: 0
        Rectangle { x: 0; y: 0; width: 3; height: parent.height; color: backend.statusTone === "danger" ? Theme.danger : (backend.statusTone === "success" ? Theme.success : Theme.accent) }
        Text { x: 14; y: 8; text: "状态"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: Theme.fsCaption }
        Text { x: 14; y: 26; width: parent.width - 28; text: backend.statusText; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fsLabel; wrapMode: Text.WordWrap; elide: Text.ElideRight; maximumLineCount: 2 }
        Text { x: 14; y: 68; width: parent.width - 28; text: "最近启动：" + backend.lastCommandText; color: Theme.textTertiary; font.family: Theme.fontNumeric; font.pixelSize: 10; elide: Text.ElideMiddle }
    }
    Text { x: 1200; y: 700; text: "py -m pcw_ui"; color: Theme.textDisabled; font.family: Theme.fontNumeric; font.pixelSize: 10; visible: false }
}