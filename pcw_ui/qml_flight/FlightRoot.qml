import QtQuick
import QtQuick.Window 2.15
import "../qml"

// PCWEngine v3 — Flight application root (``py -m pcw_ui.flight [craft]``).
// Own controller (pcw_ui/flight/controller.py), own keymap/settings file, own layout file.
// No parts library / inspector / stage editor here: the flight app only runs a vehicle.
Item {
    id: root
    width: 1600
    height: 1000
    focus: false

    // ------------------------------------------------------------------ helpers
    function btnName(b) {
        if (b === Qt.LeftButton) return "left"
        if (b === Qt.RightButton) return "right"
        if (b === Qt.MiddleButton) return "middle"
        return "left"
    }
    function phaseTone(k) {
        switch (k) {
        case "ignition": return Theme.prop
        case "ascent": return Theme.accent
        case "cutoff": return Theme.warning
        case "landed": return Theme.success
        case "wreck": return Theme.danger
        default: return Theme.textSecondary
        }
    }
    function toneColor(t) { return Theme.toneColor(t) }

    // ------------------------------------------------------------------ 3D viewport + input
    Scene3D {
        id: scene
        anchors.fill: parent
    }

    // full-window viewport mouse surface (whole-window coordinates; panels sit above and
    // consume their own events so the rings/camera keep working whenever the cursor is over
    // the 3D area even if a floating panel is the top-most item elsewhere)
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

    // 3D attitude double ring overlay (true projected circles; repaint only on payload change)
    RingsOverlay {
        id: rings
        anchors.fill: parent
        z: 5
        hoverRing: backend.ringInfo.hover
        dragRing: backend.ringInfo.drag
    }

    // subtle centre reference mark (thin, rectilinear; never animated)
    Item {
        visible: backend.ringsVisible && rings.shown
        anchors.fill: parent
        z: 4
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            y: 48
            visible: backend.ringInfo.note !== ""
            text: backend.ringInfo.note
            color: Theme.textTertiary
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fsCaption
        }
    }

    // ------------------------------------------------------------------ top status bar
    Rectangle {
        id: topBar
        x: 0; y: 0
        width: parent.width
        height: metrics.topH
        color: Theme.ink
        opacity: 0.94
        radius: 0
        Rectangle { x: 0; y: parent.height - 1; width: parent.width; height: 1; color: Theme.line }

        Rectangle { x: 0; y: 0; width: 4; height: parent.height; color: Theme.accent }

        Text {
            x: 14; anchors.verticalCenter: parent.verticalCenter
            text: "PCWENGINE / FLIGHT"
            color: Theme.accent
            font.family: Theme.fontNumeric
            font.pixelSize: Theme.fsCaption
            font.letterSpacing: 1.4
            font.weight: Font.DemiBold
        }
        Rectangle { x: 156; width: 1; height: 18; anchors.verticalCenter: parent.verticalCenter; color: Theme.line }

        Text {
            id: docLabel
            x: 168; anchors.verticalCenter: parent.verticalCenter
            width: Math.min(implicitWidth, 260)
            text: backend.docLabel
            elide: Text.ElideRight
            color: Theme.text
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fsBody
            font.weight: Font.DemiBold
        }
        Rectangle {
            x: docLabel.x + docLabel.width + 10
            anchors.verticalCenter: parent.verticalCenter
            width: chipText.implicitWidth + 12; height: 18
            color: Theme.inkSunken
            border.width: 1
            border.color: Theme.line
            radius: 0
            Text {
                id: chipText
                anchors.centerIn: parent
                text: backend.docSourceChip
                color: Theme.textSecondary
                font.family: Theme.fontNumeric
                font.pixelSize: 10
            }
        }

        // phase chip
        Rectangle {
            id: phaseChip
            x: docLabel.x + docLabel.width + 10 + (chipText.implicitWidth + 12) + 10
            visible: phaseA.x + phaseA.width < phaseChip.x + 260
            anchors.verticalCenter: parent.verticalCenter
            width: phaseA.implicitWidth + 20; height: 20
            color: Theme.inkSunken
            border.width: 1
            border.color: root.phaseTone(backend.phaseKind)
            radius: 0
            Text {
                id: phaseA
                anchors.centerIn: parent
                text: backend.phaseLabel
                color: root.phaseTone(backend.phaseKind)
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fsCaption
                font.weight: Font.DemiBold
            }
        }

        // clock
        Rectangle {
            id: clockChip
            x: phaseChip.x + phaseChip.width + 8
            visible: x + width < actions.x - 8
            anchors.verticalCenter: parent.verticalCenter
            width: clockA.implicitWidth + 18; height: 20
            color: Theme.inkSunken
            border.width: 1
            border.color: Theme.line
            radius: 0
            Text {
                id: clockA
                anchors.centerIn: parent
                text: backend.clockText
                color: Theme.text
                font.family: Theme.fontNumeric
                font.pixelSize: Theme.fsCaption
            }
        }

        // right-side actions (MouseArea buttons — never focusable)
        Row {
            id: actions
            anchors.right: parent.right
            anchors.rightMargin: 10
            anchors.verticalCenter: parent.verticalCenter
            spacing: 6
            height: 26

            Text {
                anchors.verticalCenter: parent.verticalCenter
                text: backend.docSpecLine
                visible: actions.x > 640
                color: Theme.textTertiary
                font.family: Theme.fontFamily
                font.pixelSize: Theme.fsCaption
                elide: Text.ElideRight
                width: Math.min(implicitWidth, 280)
            }
            SquareButton {
                text: backend.panelsVisible ? "干净视口 (Tab)" : "显示浮窗 (Tab)"
                active: !backend.panelsVisible
                tip: "隐藏全部浮窗"
                onClicked: backend.togglePanels()
            }
            PanelMenu {
                id: panelMenu
                items: backend.panelItems
                onTogglePanel: function(id) { backend.togglePanel(id) }
                onShowAll: backend.showAllPanels()
                onResetLayout: backend.resetPanelsLayout()
            }
            SquareButton {
                text: "帮助 H"
                active: backend.helpOpen
                onClicked: backend.toggleHelp()
            }
            SquareButton {
                text: "设置"
                active: backend.settingsOpen
                onClicked: backend.openSettings()
            }
        }
    }

    // ------------------------------------------------------------------ panels (FloatingPanel)
    // 1) telemetry — right column
    FloatingPanel {
        id: telemetryPanel
        panelId: "telemetry"
        title: "遥测"
        subtitle: backend.phaseLabel
        minW: 236
        minH: 200
        fallback: ({
            "x": metrics.telemetryX, "y": metrics.telemetryY,
            "w": metrics.telemetryW, "h": metrics.telemetryH,
            "collapsed": false, "visible": true, "z": 3, "snap": "right"
        })

        Item {
            anchors.fill: parent
            anchors.margins: 10

            // altitude hero metric
            Text {
                id: altLabel
                x: 0; y: 0
                text: (backend.telemetry.altLabel || "高度") + "  [m]"
                color: Theme.textTertiary
                font.family: Theme.fontNumeric
                font.pixelSize: Theme.fsCaption
            }
            Text {
                id: altValue
                x: 0; y: 16
                text: backend.telemetry.altValue || "—"
                color: Theme.text
                font.family: Theme.fontNumeric
                font.pixelSize: 34
                font.weight: Font.DemiBold
            }
            Rectangle {
                id: landedBadge
                visible: backend.telemetry.landed === true
                x: altValue.implicitWidth + 12; y: 28
                width: badgeA.implicitWidth + 12; height: 18
                color: Theme.selectFill
                border.width: 1; border.color: Theme.success
                Text { id: badgeA; anchors.centerIn: parent; text: backend.telemetry.landedText || ""; color: Theme.success; font.family: Theme.fontFamily; font.pixelSize: 10 }
            }
            Text {
                anchors.right: parent.right
                y: 4
                text: "垂速 " + (backend.telemetry.vsText || "—") + " m/s"
                color: (backend.telemetry.vsPositive === true) ? Theme.accent : Theme.textSecondary
                font.family: Theme.fontNumeric
                font.pixelSize: Theme.fsCaption
            }
            Rectangle { x: 0; y: 62; width: parent.width; height: 1; color: Theme.line }

            // rows
            Grid {
                id: teleGrid
                x: 0; y: 70
                width: parent.width
                columns: 2
                columnSpacing: 8
                rowSpacing: 5
                readonly property var rows: [
                    { "k": "速度", "v": (backend.telemetry.speedText || "—") + " m/s" },
                    { "k": "推力", "v": backend.telemetry.thrustText || "—" },
                    { "k": "推重比", "v": backend.telemetry.twrText || "—" },
                    { "k": "质量流率", "v": (backend.telemetry.flowText || "—") + " kg/s" },
                    { "k": "整备质量", "v": (backend.telemetry.massText || "—") + " kg" },
                    { "k": "发动机", "v": backend.telemetry.engineStateText || "—" }
                ]
                Repeater {
                    model: teleGrid.rows
                    delegate: Item {
                        required property var modelData
                        width: (teleGrid.width - 8) / 2
                        height: 20
                        Text { anchors.left: parent.left; anchors.verticalCenter: parent.verticalCenter; text: modelData.k; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: Theme.fsCaption }
                        Text { anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter; text: modelData.v; color: Theme.text; font.family: Theme.fontNumeric; font.pixelSize: Theme.fsLabel }
                    }
                }
            }

            // propellant bar
            Item {
                id: propBox
                x: 0; y: teleGrid.y + 3 * 25 + 4
                width: parent.width
                height: 38
                Text { x: 0; y: 0; text: "推进剂"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: Theme.fsCaption }
                Text { anchors.right: parent.right; y: 0; text: (backend.telemetry.propText || "—") + " / " + (backend.telemetry.propCapText || "—") + " kg"; color: Theme.text; font.family: Theme.fontNumeric; font.pixelSize: Theme.fsCaption }
                Rectangle {
                    x: 0; y: 20; width: parent.width; height: 8
                    color: Theme.inkSunken
                    border.width: 1; border.color: Theme.line
                    Rectangle {
                        width: Math.max(0, Math.floor((parent.width - 2) * Theme.clamp01(backend.telemetry.propFrac || 0)))
                        height: parent.height - 2
                        x: 1; y: 1
                        color: (backend.telemetry.propFrac || 0) < 0.15 ? Theme.danger : Theme.prop
                    }
                    // 25 % ticks
                    Repeater {
                        model: 3
                        Rectangle { x: Math.round((index + 1) * parent.width / 4); y: 0; width: 1; height: parent.height; color: Theme.ink }
                    }
                }
            }

            // throttle control
            Item {
                id: thrBox
                x: 0; y: propBox.y + propBox.height + 6
                width: parent.width
                height: 44
                Text { x: 0; y: 0; text: "节流阀"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: Theme.fsCaption }
                Text { anchors.right: parent.right; y: 0; text: (backend.telemetry.throttlePct !== undefined ? backend.telemetry.throttlePct : 0) + "%"; color: Theme.propBright; font.family: Theme.fontNumeric; font.pixelSize: Theme.fsLabel; font.weight: Font.DemiBold }
                Rectangle {
                    id: thrTrack
                    x: 0; y: 20; width: parent.width; height: 16
                    color: Theme.inkSunken
                    border.width: 1; border.color: Theme.line
                    Rectangle {
                        width: Math.floor(parent.width * Theme.clamp01(backend.throttle || 0))
                        height: parent.height
                        color: Theme.prop
                        opacity: 0.35
                    }
                    Repeater {
                        model: 10
                        Rectangle { x: Math.round(index * parent.width / 10); y: 0; width: 1; height: parent.height; color: Theme.line }
                    }
                    Rectangle {
                        x: Math.max(0, Math.min(parent.width - 4, Math.round(parent.width * Theme.clamp01(backend.throttle || 0)) - 2))
                        y: -3; width: 4; height: parent.height + 6
                        color: Theme.propBright
                    }
                    MouseArea {
                        anchors.fill: parent
                        enabled: backend.throttleEnabled
                        onPressed: function(m) { backend.setThrottle(Math.max(0, Math.min(1, m.x / width))) }
                        onPositionChanged: function(m) { if (pressed) backend.setThrottle(Math.max(0, Math.min(1, m.x / width))) }
                    }
                }
                Text {
                    y: 24; width: parent.width
                    text: "Shift 增 / Ctrl 减 · Z 满油门 · X 切断"
                    color: Theme.textTertiary
                    font.family: Theme.fontFamily
                    font.pixelSize: 10
                    elide: Text.ElideRight
                }
            }

            // stick readout (3 axes, small bar indicators)
            Row {
                x: 0; y: thrBox.y + thrBox.height + 6
                spacing: 12
                Repeater {
                    model: [
                        { "k": "PITCH", "v": backend.stick.pitch },
                        { "k": "YAW", "v": backend.stick.yaw },
                        { "k": "ROLL", "v": backend.stick.roll }
                    ]
                    delegate: Item {
                        required property var modelData
                        width: 62; height: 26
                        Text { x: 0; y: 0; text: modelData.k; color: Theme.textTertiary; font.family: Theme.fontNumeric; font.pixelSize: 9 }
                        Rectangle {
                            x: 0; y: 13; width: parent.width; height: 6; color: Theme.inkSunken
                            Rectangle { x: parent.width / 2 - 1; y: 0; width: 2; height: parent.height; color: Theme.lineStrong }
                            Rectangle {
                                x: (modelData.v >= 0 ? parent.width / 2 : parent.width / 2 + modelData.v * parent.width / 2)
                                y: 0
                                width: Math.max(1, Math.abs(modelData.v) * parent.width / 2)
                                height: parent.height
                                color: Theme.accent
                            }
                        }
                    }
                }
            }
        }
    }

    // 2) flight data (grouped panels: fuel / speed / performance / attitude+control / aero / ground)
    FloatingPanel {
        id: dataPanel
        panelId: "data"
        title: "飞行数据"
        subtitle: "核心 derived"
        minW: 240
        minH: 120
        fallback: ({
            "x": metrics.telemetryX, "y": metrics.telemetryY + metrics.telemetryH + 10,
            "w": metrics.telemetryW, "h": Math.max(160, metrics.height - metrics.telemetryY - metrics.telemetryH - 10 - metrics.edge),
            "collapsed": false, "visible": true, "z": 2, "snap": "right"
        })

        ListView {
            id: dataList
            anchors.fill: parent
            anchors.topMargin: 4
            clip: true
            model: backend.flightData
            spacing: 0
            delegate: Item {
                id: group
                required property var modelData
                width: dataList.width
                height: header.height + (modelData.open ? rowsCol.implicitHeight + noteItem.height + 6 : 0)
                Rectangle {
                    id: header
                    x: 0; y: 0; width: parent.width; height: 24
                    color: Theme.inkElevated
                    Rectangle { x: 0; y: parent.height - 1; width: parent.width; height: 1; color: Theme.line }
                    Text { x: 8; anchors.verticalCenter: parent.verticalCenter; text: (group.modelData.open ? "▾ " : "▸ ") + group.modelData.title; color: Theme.accentBright; font.family: Theme.fontFamily; font.pixelSize: Theme.fsLabel; font.weight: Font.DemiBold }
                    MouseArea { anchors.fill: parent; onClicked: backend.toggleGroup(group.modelData.id) }
                }
                Column {
                    id: rowsCol
                    visible: group.modelData.open
                    x: 8; y: header.height + 2
                    width: parent.width - 16
                    spacing: 1
                    Repeater {
                        model: group.modelData.rows || []
                        delegate: Item {
                            required property var modelData
                            width: rowsCol.width
                            height: 21
                            Text { x: 0; anchors.verticalCenter: parent.verticalCenter; width: parent.width * 0.42; text: modelData.label || ""; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: Theme.fsCaption; elide: Text.ElideRight }
                            Text { anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter; width: parent.width * 0.58; horizontalAlignment: Text.AlignRight; text: modelData.value || "—"; color: modelData.warn === true ? Theme.warning : Theme.text; font.family: Theme.fontNumeric; font.pixelSize: Theme.fsCaption; elide: Text.ElideRight }
                            Rectangle {
                                visible: modelData.bar !== undefined && modelData.bar !== null
                                x: 0; y: parent.height - 2; width: parent.width; height: 2; color: Theme.inkSunken
                                Rectangle { width: Math.floor(parent.width * Theme.clamp01(modelData.bar || 0)); height: 2; color: Theme.prop }
                            }
                        }
                    }
                }
                Text {
                    id: noteItem
                    visible: group.modelData.open && (group.modelData.note || "") !== ""
                    x: 8; y: header.height + rowsCol.implicitHeight + 4
                    width: parent.width - 16
                    text: group.modelData.note || ""
                    color: Theme.warning
                    font.family: Theme.fontFamily
                    font.pixelSize: 10
                    wrapMode: Text.WordWrap
                }
            }
        }
    }

    // 3) stage panel (Space = activate next stage only)
    FloatingPanel {
        id: stagePanel
        panelId: "stage"
        title: "分级"
        subtitle: (backend.stageState.coreAvailable ? "核心 stage_plan" : "核心分级未就绪")
        minW: 280
        minH: 112
        fallback: ({
            "x": metrics.stageX, "y": metrics.stageY,
            "w": metrics.stageW, "h": metrics.stageH,
            "collapsed": false, "visible": true, "z": 2, "snap": ""
        })

        Item {
            anchors.fill: parent
            anchors.margins: 10
            height: 88

            Text { x: 0; y: 0; text: "当前"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: Theme.fsCaption }
            Text { x: 0; y: 12; text: (backend.stageState.currentLabel || "—") + "  " + (backend.stageState.currentName || ""); color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fsBody; font.weight: Font.DemiBold }
            Text { x: 0; y: 30; width: parent.width * 0.52; text: backend.stageState.currentSummary || "—"; color: Theme.textTertiary; font.family: Theme.fontNumeric; font.pixelSize: Theme.fsCaption; elide: Text.ElideRight }

            Rectangle { x: parent.width * 0.54; y: 0; width: 1; height: 46; color: Theme.line }
            Text { x: parent.width * 0.54 + 10; y: 0; text: "下一级"; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: Theme.fsCaption }
            Text { x: parent.width * 0.54 + 10; y: 12; text: (backend.stageState.nextLabel || "—") + "  " + (backend.stageState.nextName || ""); color: Theme.accentBright; font.family: Theme.fontFamily; font.pixelSize: Theme.fsBody; font.weight: Font.DemiBold }
            Text { x: parent.width * 0.54 + 10; y: 30; width: parent.width * 0.46 - 10; text: backend.stageState.nextSummary || "—"; color: Theme.textTertiary; font.family: Theme.fontNumeric; font.pixelSize: Theme.fsCaption; elide: Text.ElideRight }

            Rectangle { x: 0; y: 48; width: parent.width; height: 1; color: Theme.line }

            SquareButton {
                y: 56
                width: parent.width - 62
                height: 28
                enabled: backend.stageState.canActivate === true
                primary: backend.stageState.canActivate === true
                text: backend.stageState.buttonText || "等待核心"
                onClicked: backend.triggerStageAction()
            }
            Rectangle {
                x: parent.width - 56; y: 56
                width: 56; height: 28
                color: Theme.inkSunken
                border.width: 1; border.color: Theme.lineStrong
                radius: 0
                Text { anchors.centerIn: parent; text: backend.stageState.keyHint || "Space"; color: Theme.accentBright; font.family: Theme.fontNumeric; font.pixelSize: Theme.fsLabel; font.weight: Font.DemiBold }
            }
            Text {
                y: 88
                visible: (backend.stageState.note || "") !== ""
                width: parent.width
                text: backend.stageState.note || ""
                color: Theme.warning
                font.family: Theme.fontFamily
                font.pixelSize: 10
                elide: Text.ElideRight
            }
        }
    }

    // 4) event stream (core events only; GroundContact neutral, GroundImpact/Landed/Structural severity)
    FloatingPanel {
        id: eventsPanel
        panelId: "events"
        title: "事件流"
        subtitle: (backend.eventsList.length + " 条")
        minW: 280
        minH: 110
        fallback: ({
            "x": metrics.eventsX, "y": metrics.eventsY - 22,
            "w": metrics.eventsW, "h": metrics.eventsH + 22,
            "collapsed": false, "visible": true, "z": 2, "snap": ""
        })

        Column {
            anchors.fill: parent
            anchors.margins: 0

            // warnings strip (core protocol fallbacks, e.g. legacy core without stage_plan)
            Rectangle {
                id: warnBar
                visible: backend.warnings.length > 0
                width: parent.width
                height: warnCol.visible ? warnCol.implicitHeight + 12 : 22
                color: Theme.inkSunken
                border.width: 0
                Rectangle { x: 0; y: parent.height - 1; width: parent.width; height: 1; color: Theme.line }
                Rectangle { x: 0; y: 0; width: 3; height: parent.height; color: Theme.warning }
                Text {
                    id: warnTitle
                    x: 10; y: 3
                    text: "注意（" + backend.warnings.length + "）" + (warnCol.visible ? " ▾" : " ▸")
                    color: Theme.warning
                    font.family: Theme.fontFamily
                    font.pixelSize: 10
                }
                MouseArea { anchors.fill: parent; onClicked: backend.toggleWarnings() }
                Column {
                    id: warnCol
                    visible: backend.warningsExpanded
                    x: 10; y: 22
                    width: parent.width - 18
                    spacing: 2
                    Repeater {
                        model: backend.warnings
                        delegate: Text { required property string modelData; width: warnCol.width; text: "· " + modelData; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: 10; wrapMode: Text.WordWrap }
                    }
                }
            }

            ListView {
                id: eventList
                width: parent.width
                height: Math.max(0, parent.height - (warnBar.visible ? warnBar.height : 0))
                clip: true
                model: backend.eventsList
                spacing: 0
                onCountChanged: positionViewAtEnd()
                delegate: Rectangle {
                    id: evRow
                    required property var modelData
                    required property int index
                    width: eventList.width
                    height: 22
                    color: index % 2 === 0 ? Theme.inkSunken : "transparent"
                    Rectangle {
                        x: 0; y: 0; width: 3; height: parent.height
                        color: root.toneColor(evRow.modelData.tone)
                    }
                    Text {
                        x: 10; anchors.verticalCenter: parent.verticalCenter
                        text: evRow.modelData.timeText
                        color: Theme.textTertiary
                        font.family: Theme.fontNumeric
                        font.pixelSize: 10
                    }
                    Text {
                        x: 78; anchors.verticalCenter: parent.verticalCenter
                        width: parent.width - 86
                        text: evRow.modelData.message
                        color: evRow.modelData.tone === "muted" ? Theme.textSecondary : root.toneColor(evRow.modelData.tone)
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.fsLabel
                        elide: Text.ElideRight
                    }
                }
                Text {
                    visible: eventList.count === 0
                    x: 10; y: 8
                    text: backend.inFlight ? "尚无核心事件" : "待发 / 待命 — 等待核心事件（不显示 T+）"
                    color: Theme.textTertiary
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.fsCaption
                }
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
        opacity: 0.85
        border.width: 1; border.color: Theme.lineStrong
        radius: 0
        Text { id: cleanA; anchors.centerIn: parent; text: "干净视口 · Tab 恢复浮窗 · H 帮助 · F 复位视角"; color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: Theme.fsCaption }
    }

    // ------------------------------------------------------------------ loading / error veil
    Rectangle {
        visible: backend.busy || backend.loadError !== ""
        anchors.fill: parent
        color: "#CC0A0F15"
        z: 600
        Rectangle {
            anchors.centerIn: parent
            width: 460; height: errCol.implicitHeight + 36
            color: Theme.ink
            border.width: 1; border.color: backend.loadError !== "" ? Theme.danger : Theme.accent
            radius: 0
            Rectangle { x: 0; y: 0; width: parent.width; height: 2; color: backend.loadError !== "" ? Theme.danger : Theme.accent }
            Column {
                id: errCol
                x: 18; y: 18
                width: parent.width - 36
                spacing: 10
                Text { text: backend.loadError !== "" ? "无法启动飞行" : "正在启动仿真核心…"; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: Theme.fsSubtitle; font.weight: Font.DemiBold }
                Text { width: errCol.width; text: backend.loadError !== "" ? backend.loadError : (backend.busyText || ""); color: Theme.textSecondary; font.family: Theme.fontFamily; font.pixelSize: Theme.fsLabel; wrapMode: Text.WordWrap }
                SquareButton { visible: backend.loadError !== ""; text: "重试"; primary: true; onClicked: backend.retryLoad() }
            }
        }
    }

    // ------------------------------------------------------------------ overlays & toasts
    HelpOverlay { z: 690 }
    SettingsOverlay { z: 700 }
    ToastStack { z: 900 }

    // keep the keyboard captured by this window only when active; keys are handled in Python
    Connections {
        target: typeof backend !== "undefined" ? backend : null
        function onViewChanged() { }
    }
}