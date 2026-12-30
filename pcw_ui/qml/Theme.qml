pragma Singleton
import QtQuick

// PCWEngine v3 design tokens — rectilinear "flight instrument / technical console" identity.
// Hard rule: every UI radius is 0.  Round geometry only exists inside the 3D attitude rings
// (2D overlay) and circular flight instruments.  See docs/UI_DESIGN.md §2.
QtObject {
    // ---- surfaces (flat, solid enough to read over bright sky and studio floor)
    readonly property color ink: "#0C1117"          // panel body
    readonly property color inkElevated: "#141B24"  // title bar / headers
    readonly property color inkSunken: "#080C11"    // wells, lists
    readonly property color inkFloat: "#0A0F15"     // HUD chip on 3D
    readonly property real inkA: 0.92            // shared panel alpha
    readonly property color backdrop: "#0E1217"

    // ---- lines
    readonly property color line: "#243040"
    readonly property color lineStrong: "#3A4B60"
    readonly property color lineBright: "#5C738F"
    readonly property color grid: "#16202B"

    // ---- brand / semantics (single accent family: PCW cyan-blue + propellant amber)
    readonly property color accent: "#38B6FF"
    readonly property color accentBright: "#8ED8FF"
    readonly property color accentDim: "#1D5C85"
    readonly property color prop: "#FF9A3D"
    readonly property color propBright: "#FFC07A"
    readonly property color success: "#3ED39B"
    readonly property color warning: "#FFB547"
    readonly property color danger: "#FF5D52"
    readonly property color parachute: "#FFC65C"

    // ---- text
    readonly property color text: "#EAF1F8"
    readonly property color textSecondary: "#9DB0C6"
    readonly property color textTertiary: "#6B8099"
    readonly property color textDisabled: "#46566A"

    // ---- selection / hover
    readonly property color hoverFill: "#142230"
    readonly property color pressedFill: "#1A2C3E"
    readonly property color selectFill: "#1B3448"

    // ---- 3D attitude gizmo (circular semantics allowed)
    readonly property color ringOrange: "#FF9A3D"
    readonly property color ringBlue: "#38B6FF"
    readonly property color ringArrow: "#7CFFF2"
    readonly property color ringNose: "#FFFFFF"

    // ---- part roles
    readonly property color roleCommand: "#38B6FF"
    readonly property color roleTank: "#3ED39B"
    readonly property color roleEngine: "#FF9A3D"
    readonly property color roleParachute: "#FFC65C"
    readonly property color roleCrew: "#C792FF"
    readonly property color roleStructure: "#9DB0C6"
    readonly property color roleUnknown: "#7B8BA0"

    // ---- typography
    readonly property string fontFamily: "Microsoft YaHei UI"
    readonly property string fontNumeric: "Cascadia Mono"
    readonly property string fontMonoAlt: "Consolas"
    readonly property int fsCaption: 11
    readonly property int fsLabel: 12
    readonly property int fsBody: 13
    readonly property int fsSubtitle: 15
    readonly property int fsTitle: 18
    readonly property int fsMetric: 26
    readonly property int fsHero: 32

    // ---- spacing (4 px grid; zero radii)
    readonly property int sp1: 4
    readonly property int sp2: 8
    readonly property int sp3: 12
    readonly property int sp4: 16
    readonly property int sp5: 24
    readonly property int sp6: 32
    readonly property int radius: 0
    readonly property int lineW: 1
    readonly property int titleH: 28
    readonly property int rowH: 26
    readonly property int btnH: 26

    // ---- motion (only used for opacity transitions on menus; never as an "active" pulse)
    readonly property int durFast: 90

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

    function toneColor(tone) {
        switch (tone) {
        case "accent": return accent
        case "prop": return prop
        case "success": return success
        case "warning": return warning
        case "danger": return danger
        case "parachute": return parachute
        default: return textTertiary
        }
    }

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

    function clamp01(v) {
        return Math.max(0, Math.min(1, Number(v)))
    }

    // Canvas 2D font strings must quote family names containing spaces.
    function canvasFont(px, numeric) {
        var fam = numeric === true ? fontNumeric : fontFamily
        return String(px) + "px '" + fam + "'"
    }
}