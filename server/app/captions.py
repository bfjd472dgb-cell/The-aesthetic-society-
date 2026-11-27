"""Build an ASS subtitle file (rendered by libass inside FFmpeg) for captions and text overlays."""
from __future__ import annotations

import re
from typing import Any

from .plan import EditPlan
from .transcribe import norm

PLAY_W, PLAY_H = 1080, 1920


def ass_colour(hex_rgb: str, alpha: float = 0.0) -> str:
    """'#RRGGBB' + transparency 0..1 -> '&HAABBGGRR'."""
    h = hex_rgb.lstrip("#")
    r, g, b = h[0:2], h[2:4], h[4:6]
    a = max(0, min(255, round(alpha * 255)))
    return f"&H{a:02X}{b}{g}{r}".upper()


def ts(t: float) -> str:
    t = max(0.0, t)
    h = int(t // 3600)
    m = int(t % 3600 // 60)
    s = t - h * 3600 - m * 60
    return f"{h}:{m:02d}:{s:05.2f}"


def esc(text: str) -> str:
    return text.replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", "\\N")


def chunk_words(words: list[dict[str, Any]], max_words: int, max_seconds: float) -> list[list[dict[str, Any]]]:
    chunks, cur = [], []
    for w in words:
        if cur and (len(cur) >= max_words or w["end"] - cur[0]["start"] > max_seconds or w["start"] - cur[-1]["end"] > 0.6):
            chunks.append(cur)
            cur = []
        cur.append(w)
        if re.search(r"[.!?,;:]$", w["w"]) and len(cur) >= 2:
            chunks.append(cur)
            cur = []
    if cur:
        chunks.append(cur)
    # avoid a lonely last word on its own line: fold it into the previous caption
    merged: list[list[dict[str, Any]]] = []
    for ch in chunks:
        if merged and len(ch) == 1 and len(merged[-1]) <= max_words and ch[0]["start"] - merged[-1][-1]["end"] < 0.4 \
                and not re.search(r"[.!?]$", merged[-1][-1]["w"]):
            merged[-1] = merged[-1] + ch
        else:
            merged.append(ch)
    return merged


def build_ass(plan: EditPlan, profile: dict[str, Any], words: list[dict[str, Any]], duration: float,
              style: dict[str, Any] | None = None) -> str:
    """style: per-content-type caption overrides (karaoke, size, position_y, max_words)."""
    ty, col = profile.get("typography", {}), profile.get("colours", {})
    cap = {**profile.get("captions", {}), **(style or {})}
    ivory = col.get("caption", "#FFFFFF")
    unspoken = ass_colour(ivory, col.get("caption_unspoken_alpha", 0.45))
    shadow = ass_colour(col.get("shadow", "#000000"), 0.45)
    cap_font, cap_size = ty.get("caption_font", "Inter"), cap.get("size", ty.get("caption_size", 58))
    title_font, title_size = ty.get("title_font", "Playfair Display"), ty.get("title_size", 92)
    label_font, label_size = ty.get("label_font", "Inter"), ty.get("label_size", 40)
    margin_v = round(PLAY_H * (1 - cap.get("position_y", 0.7)))

    styles = [
        # Name, Font, Size, Primary, Secondary, Outline, Back, Bold, Italic, Underline, Strike, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
        f"Style: Caption,{cap_font},{cap_size},{ass_colour(ivory)},{unspoken},{shadow},{shadow},{-1 if ty.get('caption_weight_bold') else 0},0,0,0,100,100,0,0,1,0,2,2,90,90,{margin_v},1",
        f"Style: Title,{title_font},{title_size},{ass_colour(col.get('title', ivory))},{ass_colour(col.get('title', ivory))},{shadow},{shadow},0,0,0,0,100,100,0,0,1,0,2,8,80,80,0,1",
        f"Style: Label,{label_font},{label_size},{ass_colour(col.get('label', '#C8A96A'))},{ass_colour(col.get('label', '#C8A96A'))},{shadow},{shadow},0,0,0,0,100,100,{ty.get('label_spacing', 6)},0,1,0,1,8,80,80,0,1",
    ]
    events = []

    # ---- captions
    if plan.captions.enabled and words:
        emph = {norm(w) for w in plan.captions.emphasis_words if norm(w)}
        emph_font = ty.get("emphasis_font", title_font)
        emph_col = ass_colour(col.get("emphasis", "#C8A96A"))
        italic = 1 if ty.get("emphasis_italic", True) else 0
        for ch in chunk_words(words, cap.get("max_words", 5), cap.get("max_seconds", 2.2)):
            start, end = ch[0]["start"], ch[-1]["end"] + 0.12
            parts = []
            for i, w in enumerate(ch):
                nxt = ch[i + 1]["start"] if i + 1 < len(ch) else w["end"]
                k = max(1, round((nxt - w["start"]) * 100))
                text = esc(w["w"])
                if norm(w["w"]) in emph:
                    text = f"{{\\fn{emph_font}\\i{italic}\\1c{emph_col}}}{text}{{\\r}}"
                parts.append((f"{{\\kf{k}}}" if cap.get("karaoke", True) else "") + text)
            events.append(f"Dialogue: 1,{ts(start)},{ts(end)},Caption,,0,0,0,,{{\\fad(60,60)}}{' '.join(parts)}")

    # ---- overlays (titles, labels, CTAs)
    pos_y = {"top": round(PLAY_H * 0.15), "middle": round(PLAY_H * 0.42), "lower": round(PLAY_H * 0.56)}
    for o in plan.overlays:
        st, en = max(0.0, o.start), min(duration, o.end)
        if en - st < 0.3 or not o.text.strip():
            continue
        y = pos_y.get(o.position, pos_y["top"])
        if o.role in ("label", "lower_third"):
            text = esc(o.text.upper())
            style = "Label"
            tag = f"{{\\an8\\pos({PLAY_W // 2},{y})\\fad(300,300)}}"
            if o.role == "lower_third":
                tag = f"{{\\an7\\pos(90,{round(PLAY_H * 0.6)})\\fad(300,300)}}"
        else:
            text = esc(o.text)
            style = "Title"
            size = "" if o.role == "title" else f"\\fs{round(title_size * 0.72)}"
            tag = f"{{\\an8\\pos({PLAY_W // 2},{y}){size}\\fad(350,350)}}"
        events.append(f"Dialogue: 2,{ts(st)},{ts(en)},{style},,0,0,0,,{tag}{text}")

    return "\n".join([
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {PLAY_W}", f"PlayResY: {PLAY_H}", "WrapStyle: 0",
        "ScaledBorderAndShadow: yes", "", "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        *styles, "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text", *events, "",
    ])
