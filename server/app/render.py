"""Render an edit with FFmpeg in three stages.

1. Each shot ("piece") and each B-roll cutaway is decoded, tone-mapped if HDR, matched for
   exposure/white balance, reframed to 9:16 (with punch-in or slow push-in), colour graded
   through the brand LUT and finished (diffusion, vignette, grain). Shots are cached by
   content, so a revision only re-renders what changed and memory stays flat with 4K.
2. Shots are joined with cuts, dissolves, dips or cream flashes; B-roll is laid over the
   speech; captions/titles (libass) and the logo are burned in; speech is cleaned and
   normalised to -14 LUFS. Output: the music-free master. All metadata (including iPhone
   GPS location) is stripped.
3. Optional: licensed music mixed under the speech with automatic ducking (video copied).
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any, Callable

from . import grade as grading
from .captions import build_ass
from .config import settings
from .media import run, tonemap_filter
from .plan import EditPlan
from .timeline import Cutaway, Piece, total_duration

DRAFT = {"w": 540, "h": 960, "crf": 26, "preset": "veryfast", "piece_crf": 18, "piece_preset": "ultrafast", "abr": "128k", "zoom_ss": 1}
CREAM = "0xF8F4EE"
NO_META = ["-map_metadata", "-1", "-map_chapters", "-1", "-metadata", "creation_time=", "-fflags", "+bitexact"]


def final_profile() -> dict[str, Any]:
    return {"w": 1080, "h": 1920, "crf": settings.final_crf, "preset": settings.x264_preset,
            "piece_crf": 12, "piece_preset": "veryfast", "abr": "192k", "zoom_ss": 2}


def frames(seconds: float, fps: int) -> int:
    return max(1, round(seconds * fps))


def reframe(framing: str, info: dict[str, Any], W: int, H: int, zoom: str, dur: float, fps: int, ss: int) -> str:
    """9:16 framing. 'auto' crops vertical footage and blur-fills landscape. Zoom moves only on cropped shots."""
    if framing == "auto":
        framing = "cover" if info.get("orientation") == "vertical" else "blur"
    if framing == "blur":
        bw, bh = W // 6, H // 6
        return (f"split=2[bgsrc][fgsrc];[bgsrc]scale={bw}:{bh}:force_original_aspect_ratio=increase,crop={bw}:{bh},"
                f"boxblur=8:2,scale={W}:{H},eq=brightness=-0.05[bg];[fgsrc]scale={W}:{H}:force_original_aspect_ratio=decrease:flags=lanczos[fg];"
                f"[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1")
    if zoom == "punch_in":  # tighter framing, kept slightly high so faces stay in the upper third
        z = 1.12
        zw, zh = 2 * math.ceil(W * z / 2), 2 * math.ceil(H * z / 2)
        return (f"scale={zw}:{zh}:force_original_aspect_ratio=increase:flags=lanczos,"
                f"crop={W}:{H}:(iw-{W})/2:(ih-{H})*0.38,setsar=1")
    if zoom == "slow_push":  # gentle push-in across the shot (rendered oversampled for smoothness)
        n = frames(dur, fps)
        amount = 0.07
        return (f"scale={W * ss}:{H * ss}:force_original_aspect_ratio=increase:flags=lanczos,crop={W * ss}:{H * ss},"
                f"zoompan=z='1+{amount}*min(on/{n},1)':x='iw/2-iw/zoom/2':y='(ih-ih/zoom)*0.42':d=1:s={W}x{H}:fps={fps},setsar=1")
    return f"scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,crop={W}:{H},setsar=1"


def look_chain(grade: dict[str, Any], lut: Path | None, W: int) -> str:
    parts = []
    if lut:
        parts.append(f"lut3d=file='{lut.as_posix()}':interp=tetrahedral")
    post, glow = grading.finish_filters(grade, W)
    if glow:
        parts.append(glow)
    if post:
        parts.append(post)
    return ",".join(parts)


def _key(*items: Any) -> str:
    return hashlib.sha1(json.dumps(items, sort_keys=True, default=str).encode()).hexdigest()[:16]


def render_shot(src: Path, info: dict[str, Any], start: float, dur: float, out: Path, *, q: dict[str, Any], fps: int,
                framing: str, zoom: str, grade: dict[str, Any], lut: Path | None, match: dict[str, float] | None,
                fade_in: str = "cut", fade_out: str = "cut", audio: bool = True, alpha_edges: bool = False) -> None:
    W, H = q["w"], q["h"]
    n = frames(dur, fps)
    d = n / fps
    chain = [x for x in (tonemap_filter(info), grading.match_filter(match)) if x]
    chain.append(f"fps={fps}")
    chain.append(reframe(framing, info, W, H, zoom, d, fps, q["zoom_ss"]))
    lc = look_chain(grade, lut, W)
    if lc:
        chain.append(lc)
    for kind, direction in ((fade_in, "in"), (fade_out, "out")):
        if kind in ("dip", "flash"):
            fd = min(0.25 if kind == "dip" else 0.12, d / 3)
            st = 0 if direction == "in" else d - fd
            colour = "black" if kind == "dip" else CREAM
            chain.append(f"fade=t={direction}:st={st:.3f}:d={fd:.3f}:color={colour}")
    if alpha_edges:  # B-roll eases in and out instead of slamming
        ed = min(0.2, d / 4)
        chain.append(f"format=yuva420p,fade=t=in:st=0:d={ed:.3f}:alpha=1,fade=t=out:st={d - ed:.3f}:d={ed:.3f}:alpha=1")
    else:
        chain.append("format=yuv420p")
    vf = "[0:v]" + ",".join(chain) + "[v]"
    cmd = ["ffmpeg", "-y", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{d + 0.5:.3f}", "-i", str(src)]
    maps = ["-map", "[v]"]
    graph = vf
    if audio:
        if not info.get("has_audio"):
            cmd += ["-f", "lavfi", "-t", f"{d:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
        a_in = "[0:a]" if info.get("has_audio") else "[1:a]"
        fi = 0.25 if fade_in == "dip" else 0.012
        fo = 0.25 if fade_out == "dip" else 0.025
        graph += (f";{a_in}aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,highpass=f=70,"
                  f"atrim=0:{d:.4f},asetpts=PTS-STARTPTS,apad=whole_dur={d:.4f},"
                  f"afade=t=in:st=0:d={min(fi, d / 3):.3f},afade=t=out:st={max(0, d - min(fo, d / 3)):.3f}:d={min(fo, d / 3):.3f}[a]")
        maps += ["-map", "[a]", "-c:a", "pcm_s16le"]
    vcodec = (["-c:v", "ffv1"] if alpha_edges else
              ["-c:v", "libx264", "-preset", q["piece_preset"], "-crf", str(q["piece_crf"]), "-g", str(fps)])
    cmd += ["-filter_complex", graph, *maps, *vcodec, "-frames:v", str(n), *NO_META, str(out)]
    run(cmd)


def logo_xy(pos: str, W: int, H: int, lw: int) -> str:
    m = round(W * 0.06)
    top, bottom = round(H * 0.13), round(H * 0.23)
    return {"tl": f"{m}:{top}", "tr": f"{W - m - lw}:{top}", "tc": f"(W-w)/2:{top}", "bc": f"(W-w)/2:H-h-{bottom}"}.get(pos, f"{W - m - lw}:{top}")


def render(job_dir: Path, pieces: list[Piece], cuts: list[Cutaway], plan: EditPlan, profile: dict[str, Any],
           clips: dict[str, dict[str, Any]], words: list[dict[str, Any]], out_master: Path, quality: str = "draft",
           logo: Path | None = None, caption_style: dict[str, Any] | None = None,
           progress: Callable[[float], None] | None = None) -> Path:
    q = DRAFT if quality == "draft" else final_profile()
    W, H, fps = q["w"], q["h"], settings.final_fps
    grade = profile.get("grades", {}).get(plan.grade) or {}
    cache = job_dir / "work" / "pieces"
    cache.mkdir(parents=True, exist_ok=True)
    lut = grading.lut_file(grade, job_dir / "work" / "luts") if grade else None
    total_jobs = len(pieces) + len(cuts)

    def shot(i: int, clip_id: str, start: float, dur: float, **kw: Any) -> Path:
        c = clips[clip_id]
        key = _key(c["file"].name, round(start, 3), round(dur, 3), q["w"], q["piece_crf"], fps, plan.framing, grade,
                   c.get("match"), sorted(kw.items()), c["info"].get("hdr"))
        f = cache / f"{key}.mkv"
        if not f.exists():
            tmp = f.with_suffix(".tmp.mkv")
            render_shot(c["file"], c["info"], start, dur, tmp, q=q, fps=fps, framing=plan.framing, grade=grade,
                        lut=lut, match=c.get("match"), **kw)
            tmp.rename(f)
        if progress:
            progress(0.8 * (i + 1) / total_jobs)
        return f

    files = [shot(i, p.clip_id, p.src_start, p.duration, zoom=p.zoom, fade_in=p.transition_in, fade_out=p.transition_out)
             for i, p in enumerate(pieces)]
    cut_files = [shot(len(pieces) + i, c.clip_id, c.src_start, c.duration, zoom=c.zoom, audio=False, alpha_edges=True)
                 for i, c in enumerate(cuts)]

    duration = total_duration(pieces)
    ass = job_dir / "work" / f"captions-{quality}.ass"
    ass.write_text(build_ass(plan, profile, words, duration, caption_style), encoding="utf-8")

    inputs: list[str] = []
    for f in files + cut_files:
        inputs += ["-i", str(f)]
    g: list[str] = []
    for i in range(len(pieces)):  # common timebase so cuts and dissolves can join
        g.append(f"[{i}:v]settb=1/{fps * 1000},setpts=PTS-STARTPTS[pv{i}]")
        g.append(f"[{i}:a]asetpts=PTS-STARTPTS[pa{i}]")
    cv, ca = "[pv0]", "[pa0]"
    acc = pieces[0].duration
    for i, p in enumerate(pieces[1:], start=1):
        nv, na = f"[v{i}]", f"[a{i}]"
        if p.transition_in == "dissolve" and p.overlap_in > 0:
            ov = p.overlap_in
            g.append(f"{cv}settb=1/{fps * 1000}[xb{i}]")
            g.append(f"[xb{i}][pv{i}]xfade=transition=fade:duration={ov:.4f}:offset={acc - ov:.4f}{nv}")
            g.append(f"{ca}[pa{i}]acrossfade=d={ov:.4f}:c1=tri:c2=tri{na}")
            acc += p.duration - ov
        else:
            g.append(f"{cv}{ca}[pv{i}][pa{i}]concat=n=2:v=1:a=1{nv}{na}")
            acc += p.duration
        cv, ca = nv, na
    for j, c in enumerate(cuts):
        k = len(pieces) + j
        g.append(f"[{k}:v]settb=1/{fps * 1000},setpts=PTS-STARTPTS+{c.out_start:.4f}/TB[b{j}]")
        g.append(f"{cv}[b{j}]overlay=eof_action=pass:enable='between(t,{c.out_start:.3f},{c.out_start + c.duration:.3f})'[vb{j}]")
        cv = f"[vb{j}]"
    fonts = settings.fonts_dir.as_posix()
    g.append(f"{cv}subtitles='{ass.as_posix()}':fontsdir='{fonts}'[vs]")
    cv = "[vs]"
    if logo and logo.exists():
        lp = profile.get("logo", {})
        lw = round(W * lp.get("width", 0.16))
        li = len(files) + len(cut_files)
        inputs += ["-i", str(logo)]
        g.append(f"[{li}:v]scale={lw}:-1:flags=lanczos,format=rgba,colorchannelmixer=aa={lp.get('opacity', 0.92):.2f}[lg]")
        g.append(f"{cv}[lg]overlay={logo_xy(lp.get('position', 'tr'), W, H, lw)}[vl]")
        cv = "[vl]"
    g.append(f"{cv}format=yuv420p[v]")
    g.append(f"{ca}afftdn=nf=-28,loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[a]")
    script = job_dir / "work" / f"graph-{quality}.txt"
    script.write_text(";\n".join(g))
    run(["ffmpeg", "-y", "-v", "error", *inputs, "-filter_complex_script", str(script), "-map", "[v]", "-map", "[a]",
         "-c:v", "libx264", "-preset", q["preset"], "-crf", str(q["crf"]), "-profile:v", "high", "-pix_fmt", "yuv420p",
         "-r", str(fps), "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
         "-c:a", "aac", "-b:a", q["abr"], "-movflags", "+faststart", *NO_META, "-t", f"{duration:.3f}", str(out_master)])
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
         "-movflags", "+faststart", *NO_META, "-t", f"{duration:.3f}", str(out)])
    return out
