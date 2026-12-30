import QtQuick
import QtQuick.Window 2.15
import "."

// PCWEngine v3 FloatingPanel — shared by the designer and the flight app.
// Rectilinear chrome (radius 0): draggable title bar, click-to-front z order, edge/corner resize,
// collapse to title bar, hide (re-openable from the panel menu), snap to left/right/top window
// edges, min size clamped to the window, and layout persistence through the `layout` bridge
// (each app owns its own layout file).  No animations, no focus grabbing (never steals keys).
Item {
    id: panel

    // ---- configuration
    signal closed()
    property string panelId: ""
    property string title: ""
    property string subtitle: ""
    property bool collapsible: true
    property bool closable: true
    property bool resizable: true
    property real minW: 200
    property real minH: 90
    property int snapPx: 14
    property var fallback: ({ "x": 16, "y": 64, "w": 280, "h": 240, "collapsed": false, "visible": true, "z": 3 })
    property alias contentItem: body
    // Declarative children land inside the body (below the title bar), never over the chrome.
    default property alias contentData: body.data

    // ---- persisted state
    property real panelX: 16
    property real panelY: 64
    property real panelW: 280
    property real panelH: 240
    property bool collapsed: false
    property bool panelVisible: true
    property bool forceHidden: false
    property int zOrder: 3
    property string snapEdge: ""
    property real expandedH: 240

    x: panelX
    y: panelY
    width: panelW
    height: collapsed ? Theme.titleH : panelH
    visible: panelVisible && !forceHidden
    // The full-screen scene MouseArea sits at z=2; floating panels must always accept hits above it.
    z: Math.max(3, zOrder)
    clip: true

    readonly property bool hasLayout: typeof layout !== "undefined" && layout !== null
    readonly property real titleBarH: Theme.titleH

    function _numOr(v, d) {
        var n = Number(v)
        return (v === undefined || v === null || isNaN(n)) ? d : n
    }

    function applyState(s) {
        if (!s || typeof s !== "object")
            return
        var fb = fallback
        panelW = Math.max(minW, _numOr(s.w, fb.w))
        panelH = Math.max(minH, _numOr(s.h, fb.h))
        panelX = _numOr(s.x, fb.x)
        panelY = _numOr(s.y, fb.y)
        collapsed = (s.collapsed !== undefined) ? !!s.collapsed : !!fb.collapsed
        panelVisible = (s.visible !== undefined) ? !!s.visible : (fb.visible !== undefined ? !!fb.visible : true)
        zOrder = Math.max(3, _numOr(s.z, fb.z || 3))
        snapEdge = s.snap !== undefined ? String(s.snap) : ""
        expandedH = panelH
        clampToParent()
    }

    function defaultState() {
        var fb = fallback
        return {
            "x": _numOr(fb.x, 16), "y": _numOr(fb.y, 64),
            "w": _numOr(fb.w, 280), "h": _numOr(fb.h, 240),
            "collapsed": !!fb.collapsed, "visible": fb.visible === undefined ? true : !!fb.visible,
            "z": fb.z === undefined ? 1 : fb.z, "snap": ""
        }
    }

    function loadFromStore() {
        if (panelId === "")
            return
        var s = null
        if (hasLayout)
            s = layout.panelState(panelId)
        if (!s || Object.keys(s).length === 0)
            s = defaultState()
        applyState(s)
    }

    function persist(saveNow) {
        if (!hasLayout || panelId === "")
            return
        layout.setPanel(panelId, {
            "x": Math.round(panelX), "y": Math.round(panelY),
            "w": Math.round(panelW), "h": Math.round(expandedH),
            "collapsed": collapsed, "visible": panelVisible,
            "z": zOrder, "snap": snapEdge
        })
        if (saveNow)
            layout.save()
    }

    function clampToParent() {
        var pw = parent ? parent.width : 1600
        var ph = parent ? parent.height : 1000
        panelW = Math.min(Math.max(panelW, minW), Math.max(minW, pw))
        panelH = Math.min(Math.max(panelH, minH), Math.max(minH, ph))
        if (snapEdge === "left") panelX = 0
        else if (snapEdge === "right") panelX = Math.max(0, pw - panelW)
        else panelX = Math.max(0, Math.min(pw - panelW, panelX))
        if (snapEdge === "top") panelY = 0
        else panelY = Math.max(0, Math.min(ph - (collapsed ? titleBarH : panelH), panelY))
    }

    function bringToFront() {
        if (hasLayout && panelId !== "") {
            var z = layout.bringToFront(panelId)
            // Unknown/legacy ids used to return 0 -> zOrder=1 dropped under viewMouse and
            // killed every later drag.  Never lower a panel below the scene mouse layer.
            if (z > 0)
                zOrder = Math.max(3, z)
            else
                zOrder = Math.max(3, zOrder + 1)
        } else {
            zOrder = Math.max(3, zOrder + 1)
        }
    }

    function showPanel() {
        if (!panelVisible) {
            panelVisible = true
            persist(true)
        }
        bringToFront()
    }

    function hidePanel() {
        panelVisible = false
        persist(true)
        closed()
    }

    function toggleCollapsed() {
        collapsed = !collapsed
        persist(true)
    }

    function _applySnap() {
        var pw = parent ? parent.width : 1600
        var ph = parent ? parent.height : 1000
        snapEdge = ""
        if (panelX <= snapPx) { snapEdge = "left"; panelX = 0 }
        else if (panelX + panelW >= pw - snapPx) { snapEdge = "right"; panelX = pw - panelW }
        if (panelY <= snapPx) { snapEdge = "top"; panelY = 0 }
    }

    Component.onCompleted: loadFromStore()
    onParentChanged: if (parent) clampToParent()
    Connections {
        target: panel.hasLayout ? layout : null
        function onResetRequested() { panel.clearFocusSafe(); panel.loadFromStore() }
    }

    function clearFocusSafe() { }

    Connections {
        target: panel.parent
        function onWidthChanged() { panel.clampToParent() }
        function onHeightChanged() { panel.clampToParent() }
    }

    // ---- frame
    Rectangle {
        anchors.fill: parent
        color: Theme.ink
        opacity: Theme.inkA
        border.width: Theme.lineW
        border.color: panel.snapEdge !== "" ? Theme.accentDim : Theme.line
        radius: 0
    }
    // top accent rule (2 px identity strip, stable colour — never animated)
    Rectangle {
        x: 0; y: 0; width: parent.width; height: 2
        color: Theme.accent
        opacity: 0.85
    }

    // ---- title bar
    Rectangle {
        id: titleBar
        x: 0; y: 0
        width: parent.width; height: Theme.titleH
        color: Theme.inkElevated
        radius: 0
        Rectangle {
            x: 0; y: parent.height - 1; width: parent.width; height: 1
            color: Theme.line
        }
        Text {
            id: titleText
            x: 10
            anchors.verticalCenter: parent.verticalCenter
            width: Math.min(implicitWidth, Math.max(20, parent.width * 0.52 - 10))
            text: panel.title
            color: Theme.text
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fsLabel
            font.weight: Font.DemiBold
            elide: Text.ElideRight
        }
        Text {
            visible: panel.subtitle !== "" && width > 24
            anchors.left: titleText.right
            anchors.leftMargin: 8
            anchors.right: collapseBtn.left
            anchors.rightMargin: 6
            anchors.verticalCenter: parent.verticalCenter
            text: panel.subtitle
            color: Theme.textTertiary
            font.family: Theme.fontFamily
            font.pixelSize: Theme.fsCaption
            elide: Text.ElideRight
            horizontalAlignment: Text.AlignRight
        }
        MouseArea {
            id: dragArea
            anchors.left: parent.left
            anchors.top: parent.top
            anchors.bottom: parent.bottom
            anchors.right: collapseBtn.left
            hoverEnabled: false
            preventStealing: true
            property real pressLX: 0
            property real pressLY: 0
            property real startX: 0
            property real startY: 0
            property bool dragging: false
            onPressed: function(mouse) {
                panel.bringToFront()
                var p = mapToItem(panel.parent, mouse.x, mouse.y)
                pressLX = p.x; pressLY = p.y
                startX = panel.panelX; startY = panel.panelY
                dragging = false
            }
            onPositionChanged: function(mouse) {
                var cur = mapToItem(panel.parent, mouse.x, mouse.y)
                var dx = cur.x - pressLX
                var dy = cur.y - pressLY
                if (Math.abs(dx) + Math.abs(dy) > 2)
                    dragging = true
                if (!dragging)
                    return
                panel.snapEdge = ""
                var pw = panel.parent.width
                var ph = panel.parent.height
                var h = panel.collapsed ? Theme.titleH : panel.panelH
                panel.panelX = Math.max(0, Math.min(pw - panel.panelW, startX + dx))
                panel.panelY = Math.max(0, Math.min(ph - h, startY + dy))
            }
            onReleased: function(mouse) {
                if (dragging) {
                    panel._applySnap()
                    panel.persist(true)
                }
                dragging = false
            }
            onCanceled: { dragging = false }
        }
        // collapse / close buttons (square, 22 px, no focus)
        Rectangle {
            id: collapseBtn
            visible: panel.collapsible
            anchors.right: panel.closable ? closeBtn.left : parent.right
            anchors.rightMargin: 2
            anchors.verticalCenter: parent.verticalCenter
            width: 22; height: 22
            color: collMouse.containsMouse ? Theme.hoverFill : "transparent"
            radius: 0
            Text {
                anchors.centerIn: parent
                text: panel.collapsed ? "+" : "–"
                color: Theme.textSecondary
                font.family: Theme.fontNumeric
                font.pixelSize: 14
            }
            MouseArea {
                id: collMouse
                anchors.fill: parent
                hoverEnabled: true
                onClicked: panel.toggleCollapsed()
            }
        }
        Rectangle {
            id: closeBtn
            visible: panel.closable
            anchors.right: parent.right
            anchors.rightMargin: 4
            anchors.verticalCenter: parent.verticalCenter
            width: 22; height: 22
            color: closeMouse.containsMouse ? Theme.hoverFill : "transparent"
            radius: 0
            Text {
                anchors.centerIn: parent
                text: "×"
                color: Theme.textSecondary
                font.family: Theme.fontNumeric
                font.pixelSize: 15
            }
            MouseArea {
                id: closeMouse
                anchors.fill: parent
                hoverEnabled: true
                onClicked: panel.hidePanel()
            }
        }
    }

    // ---- content
    Item {
        id: body
        visible: !panel.collapsed
        x: 0
        y: Theme.titleH
        width: parent.width
        height: Math.max(0, parent.height - Theme.titleH)
    }

    // ---- resize affordances (right edge, bottom edge, corner)
    MouseArea {
        visible: panel.resizable && !panel.collapsed
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.topMargin: Theme.titleH
        anchors.bottom: parent.bottom
        anchors.bottomMargin: cornerGrip.height
        width: 5
        cursorShape: Qt.SizeHorCursor
        preventStealing: true
        property real startW: 0
        property real startMouseX: 0
        onPressed: function(mouse) {
            panel.bringToFront()
            startW = panel.panelW
            startMouseX = mapToItem(panel, mouse.x, 0).x
        }
        onPositionChanged: function(mouse) {
            var cur = mapToItem(panel, mouse.x, 0).x
            panel.panelW = Math.max(panel.minW, Math.min(panel.parent.width - panel.panelX, startW + (cur - startMouseX)))
            panel.snapEdge = ""
        }
        onReleased: panel.persist(true)
    }
    MouseArea {
        visible: panel.resizable && !panel.collapsed
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.rightMargin: cornerGrip.width
        anchors.bottom: parent.bottom
        height: 5
        cursorShape: Qt.SizeVerCursor
        preventStealing: true
        property real startH: 0
        property real startMouseY: 0
        onPressed: function(mouse) {
            panel.bringToFront()
            startH = panel.panelH
            startMouseY = mapToItem(panel, 0, mouse.y).y
        }
        onPositionChanged: function(mouse) {
            var cur = mapToItem(panel, 0, mouse.y).y
            panel.panelH = Math.max(panel.minH, Math.min(panel.parent.height - panel.panelY, startH + (cur - startMouseY)))
            panel.expandedH = panel.panelH
            panel.snapEdge = ""
        }
        onReleased: panel.persist(true)
    }
    Rectangle {
        id: cornerGrip
        visible: panel.resizable && !panel.collapsed
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        width: 12; height: 12
        color: "transparent"
        // 3 diagonal hash marks (rectilinear grip)
        Repeater {
            model: 3
            Rectangle {
                x: 2 + index * 3
                y: 9 - index * 3
                width: 5; height: 1
                color: Theme.lineBright
            }
        }
        MouseArea {
            anchors.fill: parent
            cursorShape: Qt.SizeFDiagCursor
            preventStealing: true
            property real startW: 0
            property real startH: 0
            property real startX: 0
            property real startY: 0
            onPressed: function(mouse) {
                panel.bringToFront()
                startW = panel.panelW; startH = panel.panelH
                var p = mapToItem(panel, mouse.x, mouse.y)
                startX = p.x - panel.panelW
                startY = p.y - panel.panelH
            }
            onPositionChanged: function(mouse) {
                var p = mapToItem(panel, mouse.x, mouse.y)
                panel.panelW = Math.max(panel.minW, Math.min(panel.parent.width - panel.panelX, p.x - startX))
                panel.panelH = Math.max(panel.minH, Math.min(panel.parent.height - panel.panelY, p.y - startY))
                panel.expandedH = panel.panelH
                panel.snapEdge = ""
            }
            onReleased: panel.persist(true)
        }
    }
}