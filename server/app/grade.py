"""Colour pipeline: clip matching + a generated 3D LUT per grade + optical finishing.

Order applied to every shot:
  1. match  — per-clip exposure and white-balance correction (from sampled frames), so clips
              shot under different light sit together before the look goes on;
  2. LUT    — the brand look, built here as a 33³ .cube: filmic tone curve with lifted,
              creamy blacks and soft highlight roll-off; warm/cream white balance; saturation
              that compresses loud colours but protects and unifies skin tones; muted greens
              and cyans; taupe shadows / cream highlights split-toning;
  3. finish — diffusion (a soft "Pro-Mist" glow), vignette and fine film grain.
"""
from __future__ import annotations

import colorsys
import hashlib
import json
import math
import struct
import subprocess
from pathlib import Path
from typing import Any

LUT_SIZE = 33
SKIN_HUE = 25 / 360  # typical skin hue, all skin tones sit in a narrow hue band


def _smooth(x: float) -> float:
    return x * x * (3 - 2 * x)


def tone(y: float, p: dict[str, float]) -> float:
    """Filmic curve on luma: soft S-contrast, lifted blacks, rolled-off highlights."""
    c = p.get("contrast", 0.15)          # 0 = flat, 0.3 = punchy
    lift = p.get("black_lift", 0.03)     # matte, creamy shadows
    shoulder = p.get("highlight_rolloff", 0.75)  # where highlights start to compress
    expo = p.get("exposure", 0.0)        # stops
    y = min(1.0, max(0.0, y * (2 ** expo)))
    y = y + c * (_smooth(y) - y)
    if y > shoulder:
        k = 1 - shoulder
        y = shoulder + k * math.tanh((y - shoulder) / k * 1.15) / math.tanh(1.15)
    return lift + (1 - lift - p.get("white_cut", 0.01)) * y


def grade_rgb(r: float, g: float, b: float, p: dict[str, float]) -> tuple[float, float, float]:
    w, tint = p.get("warmth", 0.0), p.get("tint", 0.0)
    # warm white balance, normalised so pure white stays ivory rather than tipping into yellow
    gr, gg, gb = 1 + 0.05 * w, 1 + 0.01 * w - 0.02 * tint, 1 - 0.05 * w
    m = max(gr, gg, gb)
    r, g, b = r * gr / m, g * gg / m, b * gb / m

    # tone on luma, applied as a ratio so hues don't shift
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    y2 = tone(y, p)
    if y > 1e-5:
        k = y2 / y
        r, g, b = r * k, g * k, b * k
    else:
        r = g = b = y2

    # saturation work in HSV
    r, g, b = (min(1.0, max(0.0, v)) for v in (r, g, b))
    h, s, v = colorsys.rgb_to_hsv(r, g, b)
    dh = min(abs(h - SKIN_HUE), 1 - abs(h - SKIN_HUE))
    skin = max(0.0, 1 - dh / (22 / 360)) * min(1.0, s / 0.12) * (1 - max(0.0, s - 0.6) / 0.4)
    sat = p.get("saturation", 0.95)
    comp = p.get("vibrance_compress", 0.35)       # tame loud colours
    f = sat * (1 - comp * s * s)
    f_skin = p.get("skin_saturation", 0.97) * (1 - 0.15 * comp * s * s)
    f = f + (f_skin - f) * skin * p.get("skin_protect", 0.85)
    gm = p.get("green_mute", 0.3)                 # greens/cyans pulled towards neutral
    green = max(0.0, 1 - min(abs(h - 0.36), 1 - abs(h - 0.36)) / 0.14)
    cyan = max(0.0, 1 - min(abs(h - 0.52), 1 - abs(h - 0.52)) / 0.1)
    f *= 1 - gm * max(green, cyan * 0.8)
    s = min(1.0, s * f)
    # gently pull skin hues together (even, healthy-looking skin)
    if skin > 0:
        d = SKIN_HUE - h
        if d > 0.5:
            d -= 1
        if d < -0.5:
            d += 1
        h = (h + d * p.get("skin_unify", 0.25) * skin) % 1.0
    if green > 0 and gm > 0:  # nudge greens towards olive (warmer, more natural-luxury)
        h = h - 0.025 * gm * green
    r, g, b = colorsys.hsv_to_rgb(h % 1.0, s, v)

    # split toning: taupe shadows, cream highlights
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    sh, hi = (1 - y) ** 2, y ** 2
    st, ht = p.get("shadow_tint", 0.03), p.get("highlight_cream", 0.03)
    r += st * sh * 0.6 + ht * hi * 0.35
    g += st * sh * 0.45 + ht * hi * 0.12
    b += st * sh * 0.2 - ht * hi * 0.35
    return tuple(min(1.0, max(0.0, x)) for x in (r, g, b))  # type: ignore[return-value]


def lut_text(p: dict[str, float]) -> str:
    n = LUT_SIZE
    lines = ["TITLE \"Aesthetic Society\"", f"LUT_3D_SIZE {n}", "DOMAIN_MIN 0 0 0", "DOMAIN_MAX 1 1 1"]
    for bi in range(n):          # .cube: red changes fastest
        for gi in range(n):
            for ri in range(n):
                r, g, b = grade_rgb(ri / (n - 1), gi / (n - 1), bi / (n - 1), p)
                lines.append(f"{r:.5f} {g:.5f} {b:.5f}")
    return "\n".join(lines) + "\n"


def lut_file(p: dict[str, Any], cache_dir: Path) -> Path:
    params = {k: v for k, v in p.items() if isinstance(v, (int, float))}
    key = hashlib.sha1(json.dumps(params, sort_keys=True).encode()).hexdigest()[:12]
    f = cache_dir / f"grade-{key}.cube"
    if not f.exists():
        cache_dir.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".tmp")
        tmp.write_text(lut_text(params))
        tmp.replace(f)
    return f


def finish_filters(p: dict[str, Any], W: int) -> tuple[str, str]:
    """(pre-split filters, diffusion graph fragment). Diffusion: soft glow screened over the image."""
    d = p.get("diffusion", 0.0)
    post = []
    v = p.get("vignette", 0.0)
    if v > 0.02:
        post.append(f"vignette=angle={0.25 + v * 0.45:.3f}")
    n = p.get("grain", 0.0)
    if n > 0.005:
        post.append(f"noise=c0s={max(1, round(n * 10))}:c0f=t+u")
    glow = ""
    if d > 0.01:
        sigma = max(4, round(W * 0.012))
        glow = (f"split=2[dbase][dglow];[dglow]gblur=sigma={sigma},curves=all='0/0 0.55/0.35 1/1'[dg];"
                f"[dbase][dg]blend=all_mode=screen:all_opacity={min(0.5, d):.3f}")
    return ",".join(post), glow


# ------------------------------------------------------------------ clip matching
def frame_stats(path: Path) -> dict[str, float]:
    """Mean RGB of a frame, measured on a tiny thumbnail."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vf", "scale=24:24,format=rgb24", "-f", "rawvideo", "-"],
                         capture_output=True, timeout=60).stdout
    n = len(raw) // 3
    if not n:
        return {}
    px = struct.unpack(f"{n * 3}B", raw[: n * 3])
    rs, gs, bs = (sum(px[i::3]) / n / 255 for i in range(3))
    return {"r": rs, "g": gs, "b": bs, "y": 0.2126 * rs + 0.7152 * gs + 0.0722 * bs}


def match_correction(stats: list[dict[str, float]], target_y: float = 0.47) -> dict[str, float]:
    """Gentle exposure + white-balance normalisation (never more than about ±8%)."""
    stats = [s for s in stats if s]
    if not stats:
        return {}
    r = sum(s["r"] for s in stats) / len(stats)
    g = sum(s["g"] for s in stats) / len(stats)
    b = sum(s["b"] for s in stats) / len(stats)
    y = sum(s["y"] for s in stats) / len(stats)
    grey = (r + g + b) / 3 or 1
    wb = {c: 1 + 0.4 * ((grey / max(v, 1e-3)) - 1) for c, v in (("r", r), ("g", g), ("b", b))}
    wb = {c: min(1.08, max(0.92, v)) for c, v in wb.items()}
    expo = min(1.18, max(0.88, (target_y / max(y, 1e-3)) ** 0.5))
    return {"r": round(wb["r"] * expo, 4), "g": round(wb["g"] * expo, 4), "b": round(wb["b"] * expo, 4)}


def match_filter(corr: dict[str, float] | None) -> str:
    if not corr:
        return ""
    return f"colorchannelmixer=rr={corr['r']:.4f}:gg={corr['g']:.4f}:bb={corr['b']:.4f}"
