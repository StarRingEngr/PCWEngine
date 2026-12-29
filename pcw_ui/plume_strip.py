"""Engine plume altitude / pressure-ratio comparison strip (Pillow, no Qt).

Renders four ambient conditions for the ``engine_chem_m2`` catalog engine using the
same pure-Python visual model (:mod:`pcw_ui.render.plume_model`) that drives the live
3D plume, so the strip is an honest picture of what the renderer does at each ambient
pressure:

    海平面 (过膨胀, 激波钻石) → 设计高度 (≈ 设计压比) → 中空 (欠膨胀) → 高空/真空 (宽而淡)

Usage::

    python -m pcw_ui.plume_strip [--out reports/ui_redesign/v2/08_engine_plume_altitude_strip.png]
                                 [--catalog fixtures/.../new.pcwcraft.json]

The pressure ratios / labels printed on the strip are test-chart annotations only and
never enter the HUD.
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .render import plume_model

REPO_ROOT = Path(__file__).resolve().parent.parent


def _font(size: int, bold: bool = False) -> ImageFont.ImageFont:
    candidates = (
        r"C:\Windows\Fonts\msyhbd.ttc" if bold else r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\segoeuib.ttf" if bold else r"C:\Windows\Fonts\segoeui.ttf",
    )
    for path in candidates:
        try:
            return ImageFont.truetype(path, size)
        except Exception:
            continue
    return ImageFont.load_default()


def _hex_rgb(color: str) -> Tuple[int, int, int]:
    c = color.lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    try:
        return (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16))
    except Exception:
        return (255, 255, 255)


def _engine_defaults(catalog_path: Optional[Path] = None) -> Dict[str, Any]:
    """Documented engine_chem_m2 test parameters (same numbers the live scenario reports).

    ``exit_radius_m`` comes from the part catalog (``nozzle_exit_radius_m = 0.17``); the
    pressure fields mirror the first-flight Derived.engines[] snapshot.  When the Qt
    evidence harness runs, it passes the live engine dict through ``engine=`` so the
    strip and the HUD always agree.
    """
    return {
        "exit_radius_m": 0.17,
        "exit_pressure_pa": 72_000.0,
        "chamber_pressure_pa": 3_000_000.0,
        "area_ratio": 8.0,
        "design_altitude_m": 2800.0,
        "propellant_kind": "kerolox",
        "thrust_n": 120_820.0,
    }


def _panels(engine: Dict[str, Any]) -> List[Dict[str, Any]]:
    p_e = float(engine.get("exit_pressure_pa") or 72000.0)
    return [
        {"key": "sea_level", "title": "海平面 · 过膨胀", "sub": "环境压 101.3 kPa", "ambient": 101_325.0, "alt": "高度 0 km"},
        {"key": "design", "title": "设计高度 · 设计状态", "sub": "环境压 = 出口压", "ambient": p_e, "alt": "≈ 2.8 km"},
        {"key": "mid", "title": "中空 · 欠膨胀", "sub": "环境压 5.0 kPa", "ambient": 5_000.0, "alt": "≈ 20 km"},
        {"key": "vacuum", "title": "高空 / 真空 · 强欠膨胀", "sub": "环境压 → 0", "ambient": 0.0, "alt": "> 60 km"},
    ]


def _regime_zh(regime: str) -> str:
    return {"overexpanded": "过膨胀", "design": "设计状态", "underexpanded": "欠膨胀"}.get(regime, regime)


def render_strip(
    out_path: Optional[Path] = None,
    catalog_path: Optional[Path] = None,
    engine: Optional[Dict[str, Any]] = None,
    size: Tuple[int, int] = (1600, 620),
) -> Path:
    """Render the 4-panel plume strip; returns the written path."""
    engine = dict(_engine_defaults(catalog_path), **(engine or {}))
    panels = _panels(engine)
    W, H = size
    top_h = 74
    pad = 18
    gap = 14
    pw = (W - pad * 2 - gap * 3) // 4
    ph = H - top_h - pad
    bg = (13, 18, 25)
    canvas = Image.new("RGB", (W, H), bg)
    draw = ImageDraw.Draw(canvas)

    # header
    draw.text((pad + 4, 16), "PCWEngine · 发动机尾焰压比模型", font=_font(24, True), fill=(236, 241, 247))
    draw.text((pad + 4, 46), "同一台 engine_chem_m2 · 全油门 · 仅环境压强变化（视觉模型实况输出，非 HUD 数据）", font=_font(13), fill=(140, 156, 174))

    summaries: List[Dict[str, Any]] = []
    panel_imgs: List[Image.Image] = []

    for idx, spec in enumerate(panels):
        pv = plume_model.compute_plume(
            propellant_kind=str(engine.get("propellant_kind", "kerolox")),
            throttle=1.0,
            exit_pressure_pa=float(engine.get("exit_pressure_pa", 72000.0)),
            ambient_pressure_pa=float(spec["ambient"]),
            exit_radius_m=float(engine.get("exit_radius_m", 0.17)),
            thrust_n=float(engine.get("thrust_n", 120_820.0)),
            chamber_pressure_pa=float(engine.get("chamber_pressure_pa", 3_000_000.0)),
            area_ratio=float(engine.get("area_ratio", 8.0)),
            active=True,
            envelope=1.0,
        )
        d = pv.to_dict()
        summaries.append({"key": spec["key"], **{k: d.get(k) for k in ("regime", "pressureRatio", "length", "halfAngle", "opacity", "coreBrightness", "smoke", "diamonds")}})
        panel = Image.new("RGB", (pw, ph), (17, 23, 32))
        _draw_panel(panel, spec, d, engine)
        panel_imgs.append(panel)

    for i, panel in enumerate(panel_imgs):
        x = pad + i * (pw + gap)
        canvas.paste(panel, (x, top_h))
    draw = ImageDraw.Draw(canvas)
    for i in range(4):
        x = pad + i * (pw + gap)
        draw.rectangle([x, top_h, x + pw - 1, top_h + ph - 1], outline=(38, 50, 66), width=1)

    out = Path(out_path) if out_path is not None else REPO_ROOT / "reports" / "ui_redesign" / "v2" / "08_engine_plume_altitude_strip.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out)
    return out


def _draw_panel(panel: Image.Image, spec: Dict[str, Any], d: Dict[str, Any], engine: Dict[str, Any]) -> None:
    pw, ph = panel.size
    draw = ImageDraw.Draw(panel)
    # panel vertical gradient (dark slate studio)
    for y in range(ph):
        t = y / max(1, ph - 1)
        c = (int(21 + 24 * t), int(29 + 26 * t), int(40 + 28 * t))
        draw.line([(0, y), (pw, y)], fill=c)
    d2 = ImageDraw.Draw(panel)

    cx = pw // 2
    # header text
    d2.text((16, 14), spec["title"], font=_font(18, True), fill=(234, 240, 247))
    ratio = d.get("pressureRatio", 0.0)
    regime = d.get("regime", "")
    accent = {"overexpanded": (255, 154, 61), "design": (77, 163, 255), "underexpanded": (124, 255, 242)}.get(regime, (200, 200, 200))
    d2.text((16, 42), spec["sub"] + "  ·  " + spec["alt"], font=_font(12), fill=(150, 165, 183))
    badge = f"p_e / p_a = {ratio:.2f}" if ratio < 100 else f"p_e / p_a = {ratio:.0f} (≈ 真空)"
    d2.text((16, 62), badge, font=_font(13, True), fill=accent)

    # geometry mapping: metres → px, fixed scale so sizes compare honestly across panels
    nozzle_y = 132
    px_per_m = min(58.0, (ph - nozzle_y - 96) / 17.5)
    r_e = float(engine.get("exit_radius_m", 0.17))
    length = float(d.get("length", 1.0))
    profile = d.get("profile") or []
    opacity = float(d.get("opacity", 0.5))
    bright = float(d.get("coreBrightness", 0.7))
    outer = _hex_rgb(d.get("outerColor", "#FF8A3C"))
    mid = _hex_rgb(d.get("midColor", "#FFC46B"))
    core = _hex_rgb(d.get("coreColor", "#FFF7E6"))

    # ---- engine bell silhouette (top): thrust plate + powerhead + bell cone to the exit
    plate_w = int(0.90 * 2 * px_per_m)
    d2.rounded_rectangle([cx - plate_w // 2, 86, cx + plate_w // 2, 98], radius=3, fill=(76, 88, 102))
    d2.rectangle([cx - int(0.44 * px_per_m), 98, cx + int(0.44 * px_per_m), 112], fill=(147, 160, 176))
    d2.rectangle([cx - int(0.19 * px_per_m), 112, cx + int(0.19 * px_per_m), 118], fill=(185, 115, 63))
    bell_top_r = 0.085 * px_per_m
    bell_bot_r = max(3.0, r_e * px_per_m)
    d2.polygon([(cx - bell_top_r, 118), (cx + bell_top_r, 118), (cx + bell_bot_r, nozzle_y), (cx - bell_bot_r, nozzle_y)], fill=(96, 86, 76))

    # ---- plume layers on an RGBA layer, then soft glow + crisp composite
    layer = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    n = len(profile) - 1
    if n >= 2:
        # outer translucent veil polygon through the radius profile
        max_r = max(float(p.get("r", r_e)) for p in profile)
        ptL, ptR = [], []
        for p in profile:
            s = float(p.get("s", 0.0))
            r_px = float(p.get("r", r_e)) * 1.34 * px_per_m
            y = nozzle_y + s * length * px_per_m
            ptL.append((cx - r_px, y))
            ptR.append((cx + r_px, y))
        veil_a = int(255 * min(0.62, 0.36 * opacity * (0.55 + 0.45 * bright)))
        ld.polygon(ptL + ptR[::-1], fill=outer + (veil_a,))
        # mid flame body
        ptL, ptR = [], []
        for p in profile:
            s = float(p.get("s", 0.0))
            r_px = float(p.get("r", r_e)) * 0.96 * px_per_m
            y = nozzle_y + s * length * px_per_m
            ptL.append((cx - r_px, y))
            ptR.append((cx + r_px, y))
        mid_a = int(255 * min(0.85, 0.62 * opacity))
        ld.polygon(ptL + ptR[::-1], fill=mid + (mid_a,))
        # white-hot core: chain of ellipses following the profile (0.45 ×); fades out in thin
        # low-density (vacuum) plumes where only the diffuse outer glow should remain
        core_layer = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
        cd = ImageDraw.Draw(core_layer)
        for i in range(n):
            p0, p1 = profile[i], profile[i + 1]
            s = (float(p0.get("s", 0.0)) + float(p1.get("s", 0.0))) * 0.5
            r_px = max(1.6, (float(p0.get("r", r_e)) + float(p1.get("r", r_e))) * 0.5 * 0.46 * px_per_m * (0.72 + 0.28 * bright))
            y = nozzle_y + s * length * px_per_m
            seg = length * 1.0 / n * px_per_m
            a = int(255 * min(0.95, opacity * 0.90 * (1.0 - 0.45 * max(0.0, (s - 0.62) / 0.38))))
            if opacity < 0.30 or a < 8:
                continue
            cd.ellipse([cx - r_px, y - seg * 0.95, cx + r_px, y + seg * 0.95], fill=core + (a,))
        if opacity >= 0.30:
            layer.alpha_composite(core_layer)
        # soft dust haze hugging the pad for sea-level panels
        smoke = float(d.get("smoke", 0.0) or 0.0)
        if smoke > 0.05:
            haze = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
            hd = ImageDraw.Draw(haze)
            base_y = nozzle_y + length * px_per_m + 6
            for k in range(10):
                ang = 2.0 * math.pi * k / 10.0
                rr = 40 + 12 * (k % 3)
                hx = cx + math.cos(ang) * (30 + 16 * (k % 2))
                hy = base_y + 10 + math.sin(ang) * 9
                hd.ellipse([hx - rr, hy - rr * 0.38, hx + rr, hy + rr * 0.38], fill=(214, 205, 192, int(40 * smoke + 12)))
            haze = haze.filter(ImageFilter.GaussianBlur(10))
            layer.alpha_composite(haze)

    glow = layer.filter(ImageFilter.GaussianBlur(7))
    panel.paste(Image.alpha_composite(_rgba(panel), glow).convert("RGB"))
    panel.paste(Image.alpha_composite(_rgba(panel), layer).convert("RGB"))

    # ---- shock diamonds: only where the model places them
    d3 = ImageDraw.Draw(panel)
    for dm in d.get("diamonds", []) or []:
        x = float(dm.get("x", 0.0))
        r = max(1.4, float(dm.get("r", r_e * 0.4)) * px_per_m)
        ln = max(3.0, float(dm.get("length", r_e)) * px_per_m * 0.62)
        inten = float(dm.get("intensity", 0.0))
        if inten <= 0.02 or x > length:
            continue
        yy = nozzle_y + x * px_per_m
        col = (255, int(248 - 26 * (1 - inten)), int(232 - 60 * (1 - inten)), int(255 * min(1.0, 0.35 + 0.65 * inten)))
        dm_layer = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
        dd = ImageDraw.Draw(dm_layer)
        dd.ellipse([cx - r, yy - ln, cx + r, yy + ln], fill=col)
        dm_layer = dm_layer.filter(ImageFilter.GaussianBlur(1.2))
        panel.paste(Image.alpha_composite(_rgba(panel), dm_layer).convert("RGB"))

    # ---- annotations footer
    d4 = ImageDraw.Draw(panel)
    d4.text((16, ph - 64), f"状态  {_regime_zh(regime)}", font=_font(13, True), fill=accent)
    d4.text((16, ph - 44), f"长度 {length:5.1f} m  张角 {float(d.get('halfAngle', 0.0)):4.1f}°  不透明度 {opacity:0.2f}", font=_font(12), fill=(176, 190, 206))
    d4.text((16, ph - 26), f"核心亮度 {bright:0.2f}  激波钻石 {len(d.get('diamonds', []) or [])}  烟 {float(d.get('smoke', 0.0) or 0.0):0.2f}", font=_font(12), fill=(130, 146, 164))
    # exit tick
    d4.line([(cx - bell_bot_r - 12, nozzle_y), (cx - bell_bot_r, nozzle_y)], fill=(120, 136, 154), width=1)
    d4.line([(cx + bell_bot_r, nozzle_y), (cx + bell_bot_r + 12, nozzle_y)], fill=(120, 136, 154), width=1)


def _rgba(img: Image.Image) -> Image.Image:
    return img.convert("RGBA")


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="PCWEngine plume altitude / pressure-ratio strip renderer")
    ap.add_argument("--out", default=None, help="output PNG (default reports/ui_redesign/v2/08_engine_plume_altitude_strip.png)")
    ap.add_argument("--catalog", default=None, help="native pcw.craft/1 package used for nozzle parameters (optional)")
    args = ap.parse_args(argv)
    out = render_strip(Path(args.out) if args.out else None, Path(args.catalog) if args.catalog else None)
    print(f"plume strip written: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())