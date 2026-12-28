import QtQuick
import "."

// Right glass card: Part details / Event timeline tabs, driven by uid selection.
GlassPanel {
    id: root
    padding: 16

    readonly property var detail: backend.selectedDetail
    readonly property var warnings: backend.warnings

    // ---------------- tabs
    TabBar {
        id: tabs
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        tabs: [
            { label: "部件详情" },
            { label: "事件", count: backend.eventsList.length }
        ]
        currentIndex: backend.inspectorTab
        onTabSelected: (index) => backend.setInspectorTab(index)
    }

    // ============================================================ parts tab
    Item {
        id: partsTab
        anchors.left: parent.left; anchors.right: parent.right
        anchors.top: tabs.bottom; anchors.bottom: parent.bottom
        anchors.topMargin: 10
        visible: backend.inspectorTab === 0

        // ---------------- warnings block (always visible when present)
        Item {
            id: warnBlock
            visible: root.warnings.length > 0
            anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
            height: visible ? warnCol.height : 0

            Rectangle {
                id: warnHeader
                width: parent.width
                height: 38
                radius: 10
                color: warnMouse.containsMouse ? Qt.rgba(1, 0.71, 0.28, 0.14) : Theme.warningSoft
                border.width: 1
                border.color: Qt.rgba(1, 0.71, 0.28, 0.34)
                Row {
                    anchors.left: parent.left
                    anchors.leftMargin: 10
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 7
                    Icon { name: "warning"; size: 15; color: Theme.warning; anchors.verticalCenter: parent.verticalCenter }
                    Text {
                        text: "载具提示 · " + root.warnings.length + " 条"
                        color: "#FFD48A"
                        font.family: Theme.fontFamily
                        font.pixelSize: 12
                        font.weight: Font.Medium
                        anchors.verticalCenter: parent.verticalCenter
                    }
                }
                Row {
                    anchors.right: parent.right
                    anchors.rightMargin: 10
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 4
                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: backend.warningsExpanded ? "收起" : "展开"
                        color: Theme.warning
                        font.family: Theme.fontFamily
                        font.pixelSize: 11
                    }
                    Icon {
                        name: "chevron"
                        size: 13
                        color: Theme.warning
                        rotation: backend.warningsExpanded ? 180 : 0
                        anchors.verticalCenter: parent.verticalCenter
                        Behavior on rotation { NumberAnimation { duration: Theme.durFast } }
                    }
                }
                MouseArea {
                    id: warnMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: backend.toggleWarnings()
                }
            }
            Column {
                id: warnCol
                width: parent.width
                spacing: 6
                Item { width: 1; height: warnHeader.height }
                Item {
                    width: parent.width
                    height: backend.warningsExpanded ? expandedCol.height + 12 : 0
                    clip: true
                    Behavior on height { NumberAnimation { duration: Theme.durBase; easing.type: Easing.OutCubic } }
                    Rectangle {
                        anchors.fill: parent
                        radius: 10
                        color: Theme.glassSunken
                        border.width: 1
                        border.color: Theme.stroke
                    }
                    Column {
                        id: expandedCol
                        x: 10; y: 8
                        width: parent.width - 20
                        spacing: 5
                        Repeater {
                            model: root.warnings
                            Text {
                                width: expandedCol.width
                                text: "· " + modelData
                                wrapMode: Text.Wrap
                                color: "#F4DDB4"
                                font.family: Theme.fontFamily
                                font.pixelSize: 12
                                lineHeight: 1.2
                            }
                        }
                    }
                }
            }
        }

        // ---------------- scrollable content above warnings
        Flickable {
            id: flick
            anchors.left: parent.left; anchors.right: parent.right
            anchors.top: parent.top; anchors.bottom: warnBlock.visible ? warnBlock.top : parent.bottom
            anchors.bottomMargin: warnBlock.visible ? 10 : 0
            clip: true
            contentWidth: width
            contentHeight: contentCol.height
            boundsBehavior: Flickable.StopAtBounds
            flickableDirection: Flickable.VerticalFlick

            Column {
                id: contentCol
                width: flick.width
                spacing: 12

                // ============ selected part detail
                Item {
                    visible: root.detail.valid === true
                    width: parent.width
                    height: visible ? detailCol.height : 0

                    Row {
                        id: detailHeader
                        spacing: 11
                        Rectangle {
                            width: 44; height: 44; radius: 13
                            color: Theme.tint(Qt.color(root.detail.color || Theme.accent), 0.16)
                            border.width: 1
                            border.color: Theme.tint(Qt.color(root.detail.color || Theme.accent), 0.36)
                            Icon { anchors.centerIn: parent; name: root.detail.icon || "cube"; size: 24; color: root.detail.color || Theme.accent }
                        }
                        Column {
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: 3
                            Text {
                                text: root.detail.title || ""
                                color: Theme.text
                                font.family: Theme.fontFamily
                                font.pixelSize: 17
                                font.weight: Font.DemiBold
                            }
                            Row {
                                spacing: 6
                                Rectangle {
                                    height: 19; radius: 6
                                    width: defText.implicitWidth + 12
                                    color: Theme.glassSunken
                                    border.width: 1
                                    border.color: Theme.stroke
                                    Text {
                                        id: defText
                                        anchors.centerIn: parent
                                        text: root.detail.defId || ""
                                        color: Theme.textSecondary
                                        font.family: Theme.fontNumeric
                                        font.pixelSize: 10
                                    }
                                }
                                Text {
                                    text: root.detail.roleLabel || ""
                                    color: root.detail.color || Theme.accent
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 11
                                    font.weight: Font.Medium
                                    anchors.verticalCenter: parent.verticalCenter
                                }
                            }
                        }
                    }

                    Column {
                        id: detailCol
                        width: parent.width
                        spacing: 6
                        Item { width: 1; height: detailHeader.height }
                        Rectangle { width: parent.width; height: 1; color: Theme.stroke }
                        Repeater {
                            model: root.detail.valid ? (root.detail.rows || []) : []
                            Item {
                                width: detailCol.width
                                height: modelData.bar !== undefined && modelData.bar >= 0 ? 50 : 34
                                Text {
                                    anchors.left: parent.left
                                    y: 8
                                    text: modelData.label
                                    color: Theme.textSecondary
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 12
                                }
                                Row {
                                    anchors.right: parent.right
                                    y: 6
                                    spacing: 4
                                    Text {
                                        id: rowValueText
                                        text: modelData.value
                                        color: modelData.highlight ? (modelData.highlightColor || Theme.accent) : Theme.text
                                        font.family: modelData.numeric === false ? Theme.fontFamily : Theme.fontNumeric
                                        font.pixelSize: 14
                                        font.weight: Font.DemiBold
                                        anchors.verticalCenter: parent.verticalCenter
                                    }
                                    Text {
                                        visible: modelData.unit !== undefined && modelData.unit !== ""
                                        text: modelData.unit !== undefined ? modelData.unit : ""
                                        color: Theme.textTertiary
                                        font.family: Theme.fontNumeric
                                        font.pixelSize: 11
                                        anchors.baseline: rowValueText.baseline
                                    }
                                }
                                Rectangle {
                                    visible: modelData.bar !== undefined && modelData.bar >= 0
                                    anchors.left: parent.left; anchors.right: parent.right
                                    y: 34
                                    height: 5
                                    radius: 2.5
                                    color: Theme.glassSunken
                                    Rectangle {
                                        height: parent.height
                                        radius: parent.radius
                                        width: Math.max(0, parent.width * Theme.clamp01(modelData.bar !== undefined ? modelData.bar : 0))
                                        color: modelData.barColor || Theme.accent
                                    }
                                }
                                Rectangle {
                                    visible: !(modelData.divider === false)
                                    anchors.bottom: parent.bottom
                                    width: parent.width
                                    height: 1
                                    color: "#0AFFFFFF"
                                }
                            }
                        }
                        Text {
                            visible: (root.detail.note || "") !== ""
                            width: parent.width
                            wrapMode: Text.Wrap
                            text: root.detail.note || ""
                            color: Theme.textTertiary
                            font.family: Theme.fontFamily
                            font.pixelSize: 11
                            lineHeight: 1.25
                        }
                        Text {
                            visible: (root.detail.sourceText || "") !== ""
                            width: parent.width
                            wrapMode: Text.Wrap
                            text: root.detail.sourceText || ""
                            color: Theme.textTertiary
                            font.family: Theme.fontFamily
                            font.pixelSize: 10
                        }
                    }
                }

                // ============ placeholder (nothing selected)
                Item {
                    visible: root.detail.valid !== true
                    width: parent.width
                    height: visible ? placeholderCol.height : 0
                    Column {
                        id: placeholderCol
                        width: parent.width
                        spacing: 12
                        Item { width: 1; height: 14 }
                        Rectangle {
                            anchors.horizontalCenter: parent.horizontalCenter
                            width: 68; height: 68; radius: 34
                            color: Theme.accentSoft
                            border.width: 1
                            border.color: Qt.rgba(0.49, 0.75, 1, 0.30)
                            Icon { anchors.centerIn: parent; name: "command"; size: 34; color: Theme.accentBright }
                        }
                        Text {
                            anchors.horizontalCenter: parent.horizontalCenter
                            text: "选择一个部件"
                            color: Theme.text
                            font.family: Theme.fontFamily
                            font.pixelSize: 16
                            font.weight: Font.DemiBold
                        }
                        Text {
                            width: parent.width
                            horizontalAlignment: Text.AlignHCenter
                            wrapMode: Text.Wrap
                            text: "点击 3D 模型或左侧零件列表，查看该部件的质量、推进剂与适航信息。"
                            color: Theme.textSecondary
                            font.family: Theme.fontFamily
                            font.pixelSize: 12
                            lineHeight: 1.3
                        }
                        Item { width: 1; height: 2 }
                        Repeater {
                            model: [
                                { icon: "cube", title: "左键点击 3D 零件或列表", hint: "按 uid 精确选中实例" },
                                { icon: "follow", title: "按 F 聚焦选中部件", hint: "再按 F 回到整箭" },
                                { icon: "orbit", title: "右键拖拽 环绕视角", hint: "中键平移 · 滚轮缩放" }
                            ]
                            Rectangle {
                                width: parent.width
                                height: 46
                                radius: 10
                                color: Theme.glassSunken
                                border.width: 1
                                border.color: Theme.stroke
                                Row {
                                    anchors.fill: parent
                                    anchors.leftMargin: 10; anchors.rightMargin: 10
                                    spacing: 9
                                    Rectangle {
                                        width: 26; height: 26; radius: 8
                                        color: Qt.rgba(1, 1, 1, 0.05)
                                        anchors.verticalCenter: parent.verticalCenter
                                        Icon { anchors.centerIn: parent; name: modelData.icon; size: 15; color: Theme.textSecondary }
                                    }
                                    Column {
                                        anchors.verticalCenter: parent.verticalCenter
                                        spacing: 1
                                        Text { text: modelData.title; color: Theme.text; font.family: Theme.fontFamily; font.pixelSize: 12; font.weight: Font.Medium }
                                        Text { text: modelData.hint; color: Theme.textTertiary; font.family: Theme.fontFamily; font.pixelSize: 10 }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    // ============================================================ events tab
    Item {
        anchors.left: parent.left; anchors.right: parent.right
        anchors.top: tabs.bottom; anchors.bottom: parent.bottom
        anchors.topMargin: 8
        visible: backend.inspectorTab === 1
        EventFeed { anchors.fill: parent }
    }
}