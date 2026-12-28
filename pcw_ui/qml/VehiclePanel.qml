import QtQuick
import "."

// Standby-mode left card: vehicle summary (from core craft_analysis) + part list (by uid).
Item {
    id: root

    // ---------------- header
    Item {
        id: header
        anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
        height: 22
        Text {
            anchors.left: parent.left
            anchors.verticalCenter: parent.verticalCenter
            text: "载具概览"
            color: Theme.text
            font.family: Theme.fontFamily
            font.pixelSize: 14
            font.weight: Font.DemiBold
        }
        Rectangle {
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            width: standbyRow.implicitWidth + 16
            height: 20
            radius: 10
            color: Theme.glassSunken
            border.width: 1
            border.color: Theme.stroke
            Row {
                id: standbyRow
                anchors.centerIn: parent
                spacing: 5
                Rectangle { width: 6; height: 6; radius: 3; color: Theme.textSecondary; anchors.verticalCenter: parent.verticalCenter }
                Text {
                    text: "待发"
                    color: Theme.textSecondary
                    font.family: Theme.fontFamily
                    font.pixelSize: 10
                    font.weight: Font.Medium
                }
            }
        }
    }

    // ---------------- hero metrics
    Item {
        id: hero
        anchors.left: parent.left; anchors.right: parent.right; anchors.top: header.bottom
        anchors.topMargin: 16
        height: 52
        Row {
            anchors.fill: parent
            Repeater {
                model: [
                    { value: backend.summary.massText, unit: backend.summary.massUnit, label: "总质量", tip: "含推进剂的整备质量" },
                    { value: backend.summary.propText, unit: backend.summary.propUnit, label: "推进剂", tip: "当前装载推进剂质量" },
                    { value: backend.summary.twrText, unit: "", label: "推重比", tip: "海平面起飞推重比" }
                ]
                delegate: Item {
                    width: hero.width / 3
                    height: hero.height
                    Column {
                        anchors.left: parent.left
                        spacing: 1
                        Row {
                            spacing: 4
                            Text {
                                text: modelData.value
                                color: Theme.text
                                font.family: Theme.fontNumeric
                                font.pixelSize: modelData.value.length > 6 ? 19 : 23
                                font.weight: Font.DemiBold
                                anchors.bottom: parent.bottom
                            }
                            Text {
                                visible: modelData.unit !== "" && modelData.unit !== undefined
                                text: modelData.unit !== undefined ? modelData.unit : ""
                                color: Theme.textTertiary
                                font.family: Theme.fontNumeric
                                font.pixelSize: 10
                                anchors.bottom: parent.bottom
                                anchors.bottomMargin: 3
                            }
                        }
                        Text {
                            text: modelData.label
                            color: Theme.textTertiary
                            font.family: Theme.fontFamily
                            font.pixelSize: 12
                        }
                    }
                }
            }
        }
    }

    // ---------------- auxiliary facts strip
    Rectangle {
        id: aux
        anchors.left: parent.left; anchors.right: parent.right; anchors.top: hero.bottom
        anchors.topMargin: 12
        height: auxCol.implicitHeight + 16
        radius: 10
        color: Theme.glassSunken
        border.width: 1
        border.color: Theme.stroke
        Column {
            id: auxCol
            anchors.left: parent.left; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
            anchors.leftMargin: 10; anchors.rightMargin: 10
            spacing: 5
            Row {
                width: parent.width
                spacing: 6
                Icon { name: "bolt"; size: 12; color: Theme.accent; anchors.verticalCenter: parent.verticalCenter }
                Text {
                    text: "推力 " + backend.summary.thrustText + "  ·  发动机 " + backend.summary.engineText
                    color: Theme.textSecondary
                    font.family: Theme.fontFamily
                    font.pixelSize: 12
                    anchors.verticalCenter: parent.verticalCenter
                }
            }
            Row {
                width: parent.width
                spacing: 6
                Icon { name: "speed"; size: 12; color: Theme.success; anchors.verticalCenter: parent.verticalCenter }
                Text {
                    width: parent.width - 20
                    elide: Text.ElideRight
                    text: backend.summary.factsLine
                    color: Theme.textSecondary
                    font.family: Theme.fontFamily
                    font.pixelSize: 12
                    anchors.verticalCenter: parent.verticalCenter
                }
            }
        }
    }

    // ---------------- part list header
    Item {
        id: listHeader
        anchors.left: parent.left; anchors.right: parent.right; anchors.top: aux.bottom
        anchors.topMargin: 14
        height: 24
        Text {
            id: listTitle
            anchors.left: parent.left
            anchors.verticalCenter: parent.verticalCenter
            text: "零件"
            color: Theme.text
            font.family: Theme.fontFamily
            font.pixelSize: 14
            font.weight: Font.DemiBold
        }
        Rectangle {
            id: countBadge
            anchors.left: listTitle.right
            anchors.leftMargin: 7
            anchors.verticalCenter: parent.verticalCenter
            width: Math.max(22, titleCounter.implicitWidth + 12)
            height: 18
            radius: 9
            color: Theme.accentSoft
            Text {
                id: titleCounter
                anchors.centerIn: parent
                text: "" + backend.partsList.length
                color: Theme.accentBright
                font.family: Theme.fontNumeric
                font.pixelSize: 10
                font.weight: Font.DemiBold
            }
        }
        Text {
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            text: "质量"
            color: Theme.textTertiary
            font.family: Theme.fontFamily
            font.pixelSize: 10
        }
    }

    // ---------------- footer hint
    Item {
        id: footer
        anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
        height: 18
        Text {
            anchors.left: parent.left
            anchors.verticalCenter: parent.verticalCenter
            width: parent.width
            elide: Text.ElideRight
            text: "点击列表或 3D 模型选择部件 · 悬停预览"
            color: Theme.textTertiary
            font.family: Theme.fontFamily
            font.pixelSize: 10
        }
    }

    ListView {
        id: partList
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: listHeader.bottom
        anchors.topMargin: 6
        anchors.bottom: footer.top
        anchors.bottomMargin: 6
        clip: true
        spacing: 2
        boundsBehavior: Flickable.StopAtBounds
        model: backend.partsList
        delegate: PartRow {
            width: partList.width
            uid: modelData.uid
            title: modelData.title
            sub: modelData.sub
            massText: modelData.massText
            role: modelData.role
            icon: modelData.icon
            color: modelData.color
            crew: modelData.crew
            selected: backend.selectedUid === modelData.uid
            onClicked: (uid) => backend.selectPart(uid)
            onHovered: (uid, entered) => backend.hoverPart(entered ? uid : -1)
        }
        // gentle scrollbar
        Rectangle {
            visible: partList.contentHeight > partList.height
            anchors.right: parent.right
            width: 3
            radius: 1.5
            color: Qt.rgba(0.49, 0.75, 1, 0.35)
            height: Math.max(20, partList.height * partList.height / Math.max(1, partList.contentHeight))
            y: (partList.height - height) * Math.max(0, partList.contentY / Math.max(1, partList.contentHeight - partList.height))
        }
    }
}