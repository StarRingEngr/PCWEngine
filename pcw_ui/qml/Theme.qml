pragma Singleton
import QtQuick

// PCWEngine design tokens (single source of truth; see docs/UI_DESIGN.md §2).
QtObject {
    // ---- surfaces
    readonly property color glass: "#B80A121E"
    readonly property color glassElevated: "#DD09101B"
    readonly property color glassSunken: "#8C060C15"
    readonly property color stroke: "#14FFFFFF"
    readonly property color strokeStrong: "#2BFFFFFF"
    readonly property color highlight: "#26FFFFFF"
    readonly property color hoverFill: "#0FFFFFFF"
    readonly property color pressedFill: "#08FFFFFF"
    readonly property color shadow: "#5C000000"
    readonly property color scrim: "#75040910"

    // ---- brand / semantics
    readonly property color accent: "#4DA3FF"
    readonly property color accentBright: "#7CC0FF"
    readonly property color accentSoft: "#2A4DA3FF"
    readonly property color prop: "#FF9A3D"
    readonly property color propBright: "#FFB565"
    readonly property color propDeep: "#FF7A2F"
    readonly property color propSoft: "#29FF9A3D"
    readonly property color success: "#41D19A"
    readonly property color successSoft: "#2941D19A"
    readonly property color warning: "#FFB547"
    readonly property color warningSoft: "#29FFB547"
    readonly property color danger: "#FF6B5E"
    readonly property color dangerSoft: "#29FF6B5E"

    // ---- text
    readonly property color text: "#F2F7FF"
    readonly property color textSecondary: "#9FB3CC"
    readonly property color textTertiary: "#6F86A3"
    readonly property color textDisabled: "#54657C"
    readonly property color textOnAccent: "#FFF8F0"

    // ---- part roles
    readonly property color roleCommand: "#4DA3FF"
    readonly property color roleTank: "#41D19A"
    readonly property color roleEngine: "#FF9A3D"
    readonly property color roleParachute: "#FFC65C"
    readonly property color roleCrew: "#C792FF"
    readonly property color roleStructure: "#9FB3CC"
    readonly property color roleUnknown: "#7B8BA0"

    // ---- typography
    readonly property string fontFamily: "Microsoft YaHei UI"
    readonly property string fontNumeric: "Segoe UI"
    readonly property int fsCaption: 12
    readonly property int fsLabel: 13
    readonly property int fsBody: 14
    readonly property int fsSubtitle: 16
    readonly property int fsTitle: 20
    readonly property int fsMetric: 30
    readonly property int fsHero: 34

    // ---- spacing / radii
    readonly property int sp1: 4
    readonly property int sp2: 8
    readonly property int sp3: 12
    readonly property int sp4: 16
    readonly property int sp5: 24
    readonly property int sp6: 32
    readonly property int rSm: 8
    readonly property int rMd: 12
    readonly property int rLg: 16
    readonly property int rXl: 22
    readonly property int rPill: 999

    // ---- motion
    readonly property int durFast: 140
    readonly property int durBase: 200
    readonly property int durSlow: 260

    function roleColor(role) {
        switch (role) {
        case "command": return roleCommand
        case "tank": return roleTank
        case "engine": return roleEngine
        case "parachute": return roleParachute
        case "crew": return roleCrew
        case "structure": return roleStructure
        default: return roleUnknown
        }
    }

    function tint(c, alpha) {
        return Qt.rgba(c.r, c.g, c.b, alpha)
    }

    // ---- number formatting (returns "—" for missing facts)
    function fmtNum(v, decimals) {
        if (v === null || v === undefined || v === "" || isNaN(Number(v)) || !isFinite(Number(v)))
            return "—"
        return Number(v).toFixed(decimals === undefined ? 0 : decimals)
    }

    function fmtInt(v) {
        if (v === null || v === undefined || v === "" || isNaN(Number(v)) || !isFinite(Number(v)))
            return "—"
        var s = Math.round(Number(v)).toString()
        var neg = s.charAt(0) === "-"
        if (neg) s = s.substring(1)
        s = s.replace(/\B(?=(\d{3})+(?!\d))/g, ",")
        return (neg ? "-" : "") + s
    }

    function fmtMass(kg) {
        if (kg === null || kg === undefined || isNaN(Number(kg)))
            return "—"
        var a = Math.abs(Number(kg))
        return a >= 1000 ? fmtInt(kg) : fmtNum(kg, a >= 100 ? 0 : 1)
    }

    function fmtSigned(v, decimals) {
        if (v === null || v === undefined || isNaN(Number(v)))
            return "—"
        var n = Number(v)
        var d = decimals === undefined ? 1 : decimals
        var s = n.toFixed(d)
        return (n > 0 ? "+" : "") + s
    }

    function fmtForce(n) {
        if (n === null || n === undefined || isNaN(Number(n)))
            return "—"
        var v = Number(n)
        if (Math.abs(v) >= 1000)
            return fmtNum(v / 1000, Math.abs(v) >= 100000 ? 1 : 2) + " kN"
        return fmtInt(v) + " N"
    }

    function fmtClock(t) {
        if (t === null || t === undefined || isNaN(Number(t)))
            return "待命"
        var v = Math.abs(Number(t))
        var m = Math.floor(v / 60)
        var s = v - m * 60
        var mm = (m < 10 ? "0" : "") + m
        var ss = s < 10 ? "0" + s.toFixed(1) : s.toFixed(1)
        return "T+" + mm + ":" + ss
    }

    function fmtDuration(t) {
        if (t === null || t === undefined || isNaN(Number(t)))
            return "T+00:00.0"
        var v = Math.max(0, Number(t))
        var m = Math.floor(v / 60)
        var s = v - m * 60
        var mm = (m < 10 ? "0" : "") + m
        var ss = s < 10 ? "0" + s.toFixed(1) : s.toFixed(1)
        return "T+" + mm + ":" + ss
    }

    function clamp01(v) {
        return Math.max(0, Math.min(1, Number(v)))
    }

    function pad2(n) {
        return (n < 10 ? "0" : "") + n
    }
}