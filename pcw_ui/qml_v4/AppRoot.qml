import QtQuick
import "../qml"

// PCWEngine v4 single-window page stack root. Pages are created/destroyed by Loader from
// app.page; context properties backend/bridge/layout/metrics/assetBase are rebound by AppShell.
Item {
    id: root
    width: 1440
    height: 900

    Rectangle {
        anchors.fill: parent
        color: Theme.backdrop
    }

    Loader {
        id: pageLoader
        objectName: "pageLoader"
        anchors.fill: parent
        active: app.page !== ""
        source: app.page === "home" ? "HomePage.qml"
              : (app.page === "design" ? "../qml_v5/DesignPage.qml"
              : (app.page === "flight" ? "../qml_v5/FlightPage.qml" : ""))
        onLoaded: {
            if (item && app.page !== "")
                item.forceActiveFocus()
        }
    }

    // Keep a tiny Quick 3D viewport alive while the shell is being torn down so the
    // engine's window-attachment resource cleanup queue has a live render context.
    Loader {
        id: drainLoader
        x: 0
        y: 0
        width: 1
        height: 1
        active: app.draining
        source: app.draining ? "DrainViewport.qml" : ""
    }

    // thin top identity rule, constant (no animation)
    Rectangle {
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        height: 2
        color: app.page === "design" ? Theme.prop : (app.page === "flight" ? Theme.accent : Theme.accentDim)
        z: 100
    }
}