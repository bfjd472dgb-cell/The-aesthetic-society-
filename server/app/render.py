"""Render an edit with FFmpeg in three stages.

1. Each cut ("piece") is decoded, tone-mapped if HDR, reframed to 9:16, colour graded and
   written as a high-quality intermediate. Pieces are cached by content, so a revision
   only re-renders the cuts that changed, and memory stays flat even with 4K sources.
2. Pieces are joined; captions/titles (ASS via libass) and the logo are burned in; speech
   is cleaned and normalised to -14 LUFS (Instagram/TikTok loudness). This is the
   music-free master.
3. Optional: licensed music is mixed under the speech with automatic ducking, copying
   the video stream (no second video encode).
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any, Callable

from .captions import build_ass
from .config import settings
from .media import run, tonemap_filter
from .plan import EditPlan
from .timeline import Piece, total_duration

DRAFT = {"w": 540, "h": 960, "crf": 27, "preset": "veryfast", "piece_crf": 20, "piece_preset": "ultrafast", "abr": "128k"}


def final_profile() -> dict[str, Any]:
    return {"w": 1080, "h": 1920, "crf": settings.final_crf, "preset": settings.x264_preset,
            "piece_crf": 12, "piece_preset": "veryfast", "abr": "192k"}


def grade_filter(g: dict[str, Any]) -> str:
    if not g:
        return ""
    parts = [f"eq=contrast={g.get('contrast', 1):.3f}:brightness={g.get('brightness', 0):.3f}:"
             f"saturation={g.get('saturation', 1):.3f}:gamma={g.get('gamma', 1):.3f}"]
    w = g.get("warmth", 0)
    if abs(w) > 0.005:
        parts.append(f"colorbalance=rm={w * 0.05:.3f}:bm={-w * 0.05:.3f}:rh={w * 0.03:.3f}:bh={-w * 0.03:.3f}")
    f = g.get("fade", 0)
    if f > 0.005:
        parts.append(f"curves=all='0/{f * 0.12:.3f} 1/1'")
    v = g.get("vignette", 0)
    if v > 0.02:
        parts.append(f"vignette=angle={0.25 + v * 0.45:.3f}")
    n = g.get("grain", 0)
    if n > 0.005:
        parts.append(f"noise=c0s={max(1, round(n * 14))}:c0f=t+u")
    return ",".join(parts)


def reframe_filter(framing: str, info: dict[str, Any], W: int, H: int) -> tuple[str, bool]:
    """Returns (filter, uses_split). 'auto' crops vertical footage and blur-fills landscape."""
    if framing == "auto":
        framing = "cover" if info.get("orientation") == "vertical" else "blur"
    if framing == "cover":
        return f"scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,crop={W}:{H},setsar=1", False
    bw, bh = W // 6, H // 6
    return (f"split=2[bgsrc][fgsrc];[bgsrc]scale={bw}:{bh}:force_original_aspect_ratio=increase,crop={bw}:{bh},"
            f"boxblur=8:2,scale={W}:{H},eq=brightness=-0.05[bg];[fgsrc]scale={W}:{H}:force_original_aspect_ratio=decrease:flags=lanczos[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1"), True


def piece_key(piece: Piece, clip_file: Path, info: dict[str, Any], grade: dict[str, Any], framing: str, q: dict[str, Any], fps: int, fade_s: float) -> str:
    blob = json.dumps([clip_file.name, piece.src_start, piece.src_end, piece.fade_in, piece.fade_out, grade, framing,
                       q["w"], q["h"], q["piece_crf"], fps, fade_s, info.get("hdr")], sort_keys=True)
    return hashlib.sha1(blob.encode()).hexdigest()[:16]


def render_piece(piece: Piece, clip_file: Path, info: dict[str, Any], grade: dict[str, Any], framing: str,
                 q: dict[str, Any], fps: int, fade_s: float, out: Path) -> None:
    W, H, d = q["w"], q["h"], piece.duration
    chain = [x for x in (tonemap_filter(info),) if x]
    reframe, _ = reframe_filter(framing, info, W, H)
    chain.append(reframe)
    chain.append(f"fps={fps}")
    gf = grade_filter(grade)
    if gf:
        chain.append(gf)
    fd = min(fade_s, d / 3)
    if piece.fade_in:
        chain.append(f"fade=t=in:st=0:d={fd:.3f}")
    if piece.fade_out:
        chain.append(f"fade=t=out:st={d - fd:.3f}:d={fd:.3f}")
    chain.append("format=yuv420p")
    vf = "[0:v]" + ",".join(chain) + "[v]"

    a_in = "[0:a]" if info.get("has_audio") else "[1:a]"
    afade_in = fd if piece.fade_in else 0.012
    afade_out = fd if piece.fade_out else 0.025
    af = (f"{a_in}aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,highpass=f=70,"
          f"atrim=0:{d:.3f},asetpts=PTS-STARTPTS,afade=t=in:st=0:d={afade_in:.3f},afade=t=out:st={max(0, d - afade_out):.3f}:d={afade_out:.3f}[a]")
    cmd = ["ffmpeg", "-y", "-v", "error", "-ss", f"{piece.src_start:.3f}", "-t", f"{d:.3f}", "-i", str(clip_file)]
    if not info.get("has_audio"):
        cmd += ["-f", "lavfi", "-t", f"{d:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
    cmd += ["-filter_complex", f"{vf};{af}", "-map", "[v]", "-map", "[a]",
            "-c:v", "libx264", "-preset", q["piece_preset"], "-crf", str(q["piece_crf"]), "-g", str(fps),
            "-c:a", "pcm_s16le", "-t", f"{d:.3f}", str(out)]
    run(cmd)


def logo_xy(pos: str, W: int, H: int, lw: int) -> str:
    m = round(W * 0.06)
    top, bottom = round(H * 0.13), round(H * 0.23)
    return {
        "tl": f"{m}:{top}", "tr": f"{W - m - lw}:{top}", "tc": f"(W-w)/2:{top}",
        "bc": f"(W-w)/2:H-h-{bottom}",
    }.get(pos, f"{W - m - lw}:{top}")


def render(job_dir: Path, pieces: list[Piece], plan: EditPlan, profile: dict[str, Any], clips: dict[str, dict[str, Any]],
           words: list[dict[str, Any]], out_master: Path, quality: str = "draft",
           logo: Path | None = None, progress: Callable[[float], None] | None = None) -> Path:
    q = DRAFT if quality == "draft" else final_profile()
    W, H = q["w"], q["h"]
    fps = settings.final_fps
    grade = profile.get("grades", {}).get(plan.grade) or {}
    fade_s = profile.get("transitions", {}).get("fade_seconds", 0.2)
    cache = job_dir / "work" / "pieces"
    cache.mkdir(parents=True, exist_ok=True)

    files = []
    for i, p in enumerate(pieces):
        c = clips[p.clip_id]
        key = piece_key(p, c["file"], c["info"], grade, plan.framing, q, fps, fade_s)
        f = cache / f"{key}.mkv"
        if not f.exists():
            tmp = f.with_suffix(".tmp.mkv")
            render_piece(p, c["file"], c["info"], grade, plan.framing, q, fps, fade_s, tmp)
            tmp.rename(f)
        files.append(f)
        if progress:
            progress(0.8 * (i + 1) / len(pieces))

    duration = total_duration(pieces)
    concat = job_dir / "work" / f"concat-{quality}.txt"
    concat.write_text("".join(f"file '{f.as_posix()}'\n" for f in files))
    ass = job_dir / "work" / f"captions-{quality}.ass"
    ass.write_text(build_ass(plan, profile, words, duration), encoding="utf-8")

    fonts = settings.fonts_dir.as_posix()
    vchain = f"[0:v]subtitles='{ass.as_posix()}':fontsdir='{fonts}'"
    inputs = ["-f", "concat", "-safe", "0", "-i", str(concat)]
    if logo and logo.exists():
        lp = profile.get("logo", {})
        lw = round(W * lp.get("width", 0.16))
        inputs += ["-i", str(logo)]
        vchain += (f"[base];[1:v]scale={lw}:-1:flags=lanczos,format=rgba,colorchannelmixer=aa={lp.get('opacity', 0.92):.2f}[lg];"
                   f"[base][lg]overlay={logo_xy(lp.get('position', 'tr'), W, H, lw)}")
    vchain += ",format=yuv420p[v]"
    achain = "[0:a]afftdn=nf=-28,loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[a]"
    run(["ffmpeg", "-y", "-v", "error", *inputs, "-filter_complex", f"{vchain};{achain}", "-map", "[v]", "-map", "[a]",
         "-c:v", "libx264", "-preset", q["preset"], "-crf", str(q["crf"]), "-profile:v", "high", "-pix_fmt", "yuv420p",
         "-r", str(fps), "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
         "-c:a", "aac", "-b:a", q["abr"], "-movflags", "+faststart", "-t", f"{duration:.3f}", str(out_master)])
    if progress:
        progress(1.0)
    return out_master


def mix_music(master: Path, music: Path, volume: float, duration: float, out: Path, abr: str = "192k") -> Path:
    """Lay licensed music under the speech; the music dips automatically whenever someone talks."""
    fade_out = min(1.5, duration / 4)
    fc = (f"[1:a]aresample=48000,aformat=channel_layouts=stereo,atrim=0:{duration:.3f},asetpts=PTS-STARTPTS,"
          f"afade=t=in:d=0.6,afade=t=out:st={max(0, duration - fade_out):.3f}:d={fade_out:.3f},volume={volume:.3f}[m];"
          f"[0:a]asplit=2[s][sc];[m][sc]sidechaincompress=threshold=0.02:ratio=6:attack=20:release=400[duck];"
          f"[s][duck]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95[a]")
    run(["ffmpeg", "-y", "-v", "error", "-i", str(master), "-stream_loop", "-1", "-i", str(music),
         "-filter_complex", fc, "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", abr,
         "-movflags", "+faststart", "-t", f"{duration:.3f}", str(out)])
    return out


def estimate_seconds(pieces: list[Piece], clips: dict[str, dict[str, Any]], quality: str) -> float:
    """Rough render-time estimate for progress messages (4K/HDR is slower)."""
    t = 0.0
    for p in pieces:
        info = clips[p.clip_id]["info"]
        px = max(1, info.get("width", 1080) * info.get("height", 1920)) / (1080 * 1920)
        t += p.duration * (0.6 if quality == "draft" else 2.0) * max(1.0, math.sqrt(px)) * (1.5 if info.get("hdr") else 1.0)
    return t + 10
