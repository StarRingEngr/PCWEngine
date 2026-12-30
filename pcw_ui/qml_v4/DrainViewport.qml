import QtQuick
import QtQuick3D

// Loaded by AppRoot only while AppShell is shutting down.  Keeping one tiny
// View3D alive when the Quick window is closed lets Qt Quick 3D hand its
// window-attachment resource queue over to a live render context instead of
// emitting "Pending resource cleanup queue not empty, but no RCI or window
// to clean it up!" after QApplication teardown.
Item {
    View3D {
        anchors.fill: parent
        renderMode: View3D.Offscreen
        PerspectiveCamera { z: 6 }
        DirectionalLight { }
        Model {
            source: "#Sphere"
            scale: Qt.vector3d(0.05, 0.05, 0.05)
        }
    }
}