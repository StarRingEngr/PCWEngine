"""Procedural textures (PNG / Radiance HDR) for the PCWEngine day-launch scene.

numpy + Pillow only; deterministic (fixed seeds) so re-running the generator reproduces
byte-identical assets.  All textures are tileable unless noted.
"""

from __future__ import annotations

import io
import math
from pathlib import Path
from typing import Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter


def _rng(seed: int) -> np.random.Generator:
    return np.random.default_rng(seed)


def fft_noise(w: int, h: int, beta: float = 2.2, seed: int = 0, low_cut: float = 1.0, high_cut: float = 1e9) -> np.ndarray:
    """Periodic fractal noise in [0, 1] via spectral filtering."""
    rng = _rng(seed)
    white = rng.standard_normal((h, w)).astype(np.float64)
    F = np.fft.fft2(white)
    fy = np.fft.fftfreq(h)[:, None]
    fx = np.fft.fftfreq(w)[None, :]
    f = np.sqrt(fx * fx + fy * fy)
    f[0, 0] = 1.0
    amp = 1.0 / np.power(f, beta)
    amp[f < low_cut / max(w, h)] = 0.0
    amp[f > high_cut / max(w, h)] = 0.0
    amp[0, 0] = 0.0
    out = np.real(np.fft.ifft2(F * amp))
    out -= out.min()
    m = out.max()
    return out / m if m > 0 else out


def _to_u8(a: np.ndarray) -> np.ndarray:
    return np.clip(a, 0.0, 1.0).mul(255.0).round().astype(np.uint8) if isinstance(a, np.ndarray) else a


def png_bytes(arr: np.ndarray, mode: str = "RGB") -> bytes:
    img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), mode=mode)
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


# ---------------------------------------------------------------------- surface textures
def concrete_rgb(size: int = 512) -> np.ndarray:
    """Weathered light-grey launch-pad concrete, tileable.  Returns HxWx3 uint8."""
    lo = fft_noise(size, size, beta=2.6, seed=11, low_cut=1.0)
    mid = fft_noise(size, size, beta=1.7, seed=12, low_cut=4.0)
    hi = fft_noise(size, size, beta=0.7, seed=13, low_cut=30.0)
    base = np.array([176.0, 180.0, 184.0])
    val = 1.0 + (lo - 0.5) * 0.20 + (mid - 0.5) * 0.14 + (hi - 0.5) * 0.10
    rgb = base[None, None, :] * val[:, :, None]
    # subtle warm/cool stains
    stain = fft_noise(size, size, beta=2.4, seed=14, low_cut=1.5)
    rgb[:, :, 0] += (stain - 0.5) * 14.0
    rgb[:, :, 2] -= (stain - 0.5) * 10.0
    # expansion joints (4 x 4 slabs per tile)
    line = np.zeros((size, size), dtype=np.float64)
    for k in range(4):
        p = int(k * size / 4)
        line[max(0, p - 1):p + 2, :] = 1.0
        line[:, max(0, p - 1):p + 2] = 1.0
    rgb *= (1.0 - 0.30 * line)[:, :, None]
    return np.clip(rgb, 0, 255)


def grass_rgb(size: int = 512) -> np.ndarray:
    """Dry summer grass / sandy soil seen from above, tileable."""
    mask = fft_noise(size, size, beta=2.5, seed=21, low_cut=1.2)
    hi = fft_noise(size, size, beta=0.8, seed=22, low_cut=24.0)
    mid = fft_noise(size, size, beta=1.6, seed=23, low_cut=6.0)
    green_a = np.array([104.0, 132.0, 72.0])
    green_b = np.array([86.0, 116.0, 62.0])
    sand = np.array([186.0, 165.0, 122.0])
    t = np.clip((mask - 0.35) * 2.2, 0.0, 1.0)[:, :, None]
    mix = (green_a[None, None, :] * (0.55 + 0.45 * mid[:, :, None]) + green_b[None, None, :] * (0.45 - 0.45 * mid[:, :, None]))
    rgb = mix * (1.0 - t) + sand[None, None, :] * t * (0.9 + 0.2 * mid[:, :, None])
    rgb *= (0.86 + 0.30 * hi)[:, :, None]
    return np.clip(rgb, 0, 255)


def hazard_rgb(size: int = 256) -> np.ndarray:
    """Yellow/black diagonal safety stripes (tileable with period 2 stripes)."""
    ys, xs = np.mgrid[0:size, 0:size]
    period = size // 2
    band = ((xs + ys) % period) < (period // 2)
    yellow = np.array([242.0, 190.0, 40.0])
    dark = np.array([30.0, 34.0, 40.0])
    rgb = np.where(band[:, :, None], yellow[None, None, :], dark[None, None, :])
    noise = fft_noise(size, size, beta=1.2, seed=31, low_cut=8.0)
    rgb = rgb * (0.86 + 0.24 * noise[:, :, None])
    return np.clip(rgb, 0, 255)


# ---------------------------------------------------------------------- RGBA sprites
def smoke_rgba(size: int = 128, seed: int = 41) -> np.ndarray:
    ys, xs = np.mgrid[0:size, 0:size].astype(np.float64)
    cx = cy = (size - 1) * 0.5
    r = np.sqrt((xs - cx) ** 2 + (ys - cy) ** 2) / (size * 0.5)
    n1 = fft_noise(size, size, beta=2.0, seed=seed, low_cut=2.0)
    n2 = fft_noise(size, size, beta=1.1, seed=seed + 1, low_cut=10.0)
    falloff = np.clip(1.0 - r, 0.0, 1.0)
    alpha = np.clip(falloff ** 1.35 * (0.45 + 0.75 * n1) * (0.8 + 0.3 * n2), 0.0, 1.0)
    alpha *= np.clip((1.0 - r) * 6.0, 0.0, 1.0)
    lum = 0.86 + 0.14 * n2
    rgb = np.stack([lum * 250, lum * 252, lum * 255], axis=-1)
    rgba = np.concatenate([rgb, alpha[:, :, None] * 255.0], axis=-1)
    return np.clip(rgba, 0, 255)


def glow_rgba(size: int = 64) -> np.ndarray:
    ys, xs = np.mgrid[0:size, 0:size].astype(np.float64)
    c = (size - 1) * 0.5
    r = np.sqrt((xs - c) ** 2 + (ys - c) ** 2) / c
    core = np.exp(-(r * 3.4) ** 2)
    halo = np.exp(-(r * 1.5) ** 2) * 0.45
    a = np.clip(core + halo, 0.0, 1.0) * np.clip(1.0 - r, 0.0, 1.0) ** 0.5
    rgb = np.stack([np.full_like(r, 255.0), 255.0 - 30.0 * r, 255.0 - 80.0 * r], axis=-1)
    return np.clip(np.concatenate([rgb, a[:, :, None] * 255.0], axis=-1), 0, 255)


def flame_rgba(w: int = 128, h: int = 256) -> np.ndarray:
    """Additive plume texture: v=0 at nozzle (top), hot white core -> amber tip."""
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float64)
    u = xs / (w - 1) * 2.0 - 1.0  # -1..1 across
    v = ys / (h - 1)  # 0 top (nozzle) .. 1 bottom (tip)
    n = fft_noise(w, h, beta=1.8, seed=51, low_cut=3.0)
    width = 0.42 + 0.58 * v
    core = np.exp(-(u / (0.34 * width)) ** 2 * 2.6)
    outer = np.exp(-(u / (0.86 * width)) ** 2 * 2.2)
    streak = 0.55 + 0.60 * np.flipud(n) ** 1.2
    fade = np.clip((1.0 - v) * 3.2, 0.0, 1.0) * np.clip(v * 14.0 + 0.25, 0.0, 1.0)
    alpha = np.clip((core * 1.15 + outer * 0.42) * streak * fade, 0.0, 1.0)
    # colour ramp: white-blue hot core near nozzle -> warm amber -> orange tip
    hot = core * np.clip(1.0 - v * 1.5, 0.0, 1.0)
    r = np.ones_like(core) * 1.0
    g = np.clip(0.62 + 0.38 * hot + 0.16 * (1.0 - v), 0.0, 1.0)
    b = np.clip(0.18 + 0.78 * hot, 0.0, 1.0)
    rgb = np.stack([r * 255.0, g * 255.0, b * 255.0], axis=-1)
    return np.clip(np.concatenate([rgb, alpha[:, :, None] * 255.0], axis=-1), 0, 255)


def ring_rgba(size: int = 256) -> np.ndarray:
    ys, xs = np.mgrid[0:size, 0:size].astype(np.float64)
    c = (size - 1) * 0.5
    r = np.sqrt((xs - c) ** 2 + (ys - c) ** 2) / c
    ring = np.exp(-((r - 0.72) / 0.11) ** 2) + 0.35 * np.exp(-((r - 0.55) / 0.22) ** 2)
    a = np.clip(ring * np.clip((1.0 - r) * 8.0, 0.0, 1.0), 0.0, 1.0)
    rgb = np.full((size, size, 3), 255.0)
    return np.clip(np.concatenate([rgb, a[:, :, None] * 255.0], axis=-1), 0, 255)


# ---------------------------------------------------------------------- text decal
def _font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont:
    candidates = [
        "C:/Windows/Fonts/bahnschrift.ttf" if bold else "C:/Windows/Fonts/segoeui.ttf",
        "C:/Windows/Fonts/segoeuib.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "C:/Windows/Fonts/msyhbd.ttc",
    ]
    for path in candidates:
        try:
            return ImageFont.truetype(path, size)
        except Exception:
            continue
    return ImageFont.load_default()


def text_decal_png(main: str, sub: str = "", fg: Tuple[int, int, int] = (240, 112, 44), bar: Tuple[int, int, int] = (44, 170, 208), size: Tuple[int, int] = (768, 192)) -> bytes:
    """Transparent decal with a bold marking, small sub-label and accent bars."""
    w, h = size
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    big = _font(int(h * 0.52), bold=True)
    tw = d.textlength(main, font=big)
    x0 = (w - tw) * 0.5
    d.text((x0, h * 0.14), main, font=big, fill=(fg[0], fg[1], fg[2], 255))
    # accent bars
    bar_y = int(h * 0.76)
    d.rounded_rectangle([int(w * 0.10), bar_y, int(w * 0.56), bar_y + int(h * 0.055)], radius=4, fill=(bar[0], bar[1], bar[2], 255))
    d.rounded_rectangle([int(w * 0.60), bar_y, int(w * 0.90), bar_y + int(h * 0.055)], radius=4, fill=(fg[0], fg[1], fg[2], 160))
    if sub:
        small = _font(int(h * 0.14), bold=False)
        d.text((int(w * 0.10), int(h * 0.02)), sub, font=small, fill=(60, 70, 84, 235))
    return _png_img(img)


def _png_img(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


# ---------------------------------------------------------------------- HDR sky (Radiance RGBE)
def _write_rgbe(rgb: np.ndarray, path: Path) -> None:
    """rgb float (H, W, 3) linear radiance -> Radiance .hdr (flat RGBE scanlines)."""
    h, w, _ = rgb.shape
    m = np.max(rgb, axis=2)
    e = np.zeros_like(m)
    nz = m > 1e-32
    mant, ex = np.frexp(np.where(nz, m, 1.0))
    scale = np.where(nz, mant * 256.0 / np.where(nz, m, 1.0), 0.0)
    e = np.where(nz, ex + 128, 0).astype(np.uint8)
    data = np.zeros((h, w, 4), dtype=np.uint8)
    data[:, :, 0] = np.clip(rgb[:, :, 0] * scale, 0, 255).astype(np.uint8)
    data[:, :, 1] = np.clip(rgb[:, :, 1] * scale, 0, 255).astype(np.uint8)
    data[:, :, 2] = np.clip(rgb[:, :, 2] * scale, 0, 255).astype(np.uint8)
    data[:, :, 3] = e
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as f:
        f.write(b"#?RADIANCE\nFORMAT=32-bit_rle_rgbe\n\n")
        f.write(f"-Y {h} +X {w}\n".encode("ascii"))
        f.write(data.tobytes())


def _srgb_lin(c: np.ndarray) -> np.ndarray:
    c = np.clip(c, 0.0, 1.0)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def day_sky_rgb(w: int = 1024, h: int = 512, sun_az_deg: float = 42.0, sun_elev_deg: float = 38.0) -> np.ndarray:
    """Equirect daytime sky (linear radiance): zenith blue -> bright horizon, sun + halo, ground, wispy clouds."""
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float64)
    lon = (xs / (w - 1)) * 2.0 * math.pi - math.pi  # -pi..pi
    lat = (0.5 - ys / (h - 1)) * math.pi  # +pi/2 zenith .. -pi/2 nadir
    el = lat  # elevation
    cos_el = np.cos(np.clip(el, -math.pi / 2, math.pi / 2))
    dx = cos_el * np.sin(lon)
    dy = np.sin(el)
    dz = cos_el * np.cos(lon)

    zen = _srgb_lin(np.array([0x2E, 0x6F, 0xB7]) / 255.0) * 1.0
    hor = _srgb_lin(np.array([0xC9, 0xE2, 0xF7]) / 255.0) * 1.35
    t = np.clip(dy, 0.0, 1.0) ** 0.52
    sky = hor[None, None, :] * (1.0 - t[:, :, None]) + zen[None, None, :] * t[:, :, None]
    # horizon glow band
    band = np.exp(-(dy / 0.10) ** 2) * 0.35
    sky += band[:, :, None] * _srgb_lin(np.array([255, 246, 233]) / 255.0)[None, None, :]

    # sun
    az_s = math.radians(sun_az_deg)
    el_s = math.radians(sun_elev_deg)
    sx, sy, sz = math.cos(el_s) * math.sin(az_s), math.sin(el_s), math.cos(el_s) * math.cos(az_s)
    cosang = np.clip(dx * sx + dy * sy + dz * sz, -1.0, 1.0)
    ang = np.arccos(cosang)
    disc = np.exp(-(ang / 0.016) ** 2) * 120.0
    corona = np.exp(-(ang / 0.10) ** 2) * 3.0 + np.exp(-(ang / 0.45) ** 2) * 0.55
    sun_col = np.array([1.0, 0.93, 0.80])
    sky += (disc + corona)[:, :, None] * sun_col[None, None, :]

    # wispy clouds near horizon..mid sky (band-limited noise on (lon, el))
    rng = _rng(77)
    noise = rng.standard_normal((h, w)).astype(np.float64)
    F = np.fft.fft2(noise)
    fy = np.fft.fftfreq(h)[:, None]
    fx = np.fft.fftfreq(w)[None, :]
    f = np.sqrt((fx * 1.0) ** 2 + (fy * 3.2) ** 2)
    f[0, 0] = 1.0
    amp = 1.0 / np.power(f, 2.3)
    amp[(f < 0.012) | (f > 0.09)] = 0.0
    amp[0, 0] = 0.0
    n = np.real(np.fft.ifft2(F * amp))
    n = (n - n.min()) / max(n.max() - n.min(), 1e-9)
    cloud_mask = np.clip((n - 0.56) * 3.0, 0.0, 1.0) * np.clip((dy - 0.02) * 5.0, 0.0, 1.0) * np.clip((0.62 - dy) * 4.0, 0.0, 1.0)
    cloud_col = np.array([1.25, 1.22, 1.18]) * (0.85 + 0.35 * np.clip(dy, 0, 1))[:, :, None]
    sky = sky * (1.0 - 0.62 * cloud_mask[:, :, None]) + cloud_col * (0.62 * cloud_mask[:, :, None])

    # ground hemisphere (seen in reflections on undersides)
    g_top = _srgb_lin(np.array([150, 148, 118]) / 255.0) * 0.55
    g_low = _srgb_lin(np.array([74, 82, 70]) / 255.0) * 0.34
    gt = np.clip(-dy / 0.5, 0.0, 1.0)
    ground = g_top[None, None, :] * (1.0 - gt[:, :, None]) + g_low[None, None, :] * gt[:, :, None]
    blend = np.clip(dy * 22.0 + 0.5, 0.0, 1.0)[:, :, None]
    return np.maximum(sky * blend + ground * (1.0 - blend), 0.0)


def write_day_sky_hdr(path: Path, w: int = 1024, h: int = 512) -> Path:
    rgb = day_sky_rgb(w, h)
    _write_rgbe(rgb.astype(np.float32), Path(path))
    return Path(path)