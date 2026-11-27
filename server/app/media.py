"""FFmpeg/ffprobe helpers: probing, audio extraction and frame sampling."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

HDR_TRANSFERS = {"arib-std-b67": "arib-std-b67", "smpte2084": "smpte2084"}


class MediaError(RuntimeError):
    pass


def run(cmd: list[str], timeout: float = 3600) -> subprocess.CompletedProcess:
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        tail = "\n".join(proc.stderr.strip().splitlines()[-15:])
        raise MediaError(f"{Path(cmd[0]).name} failed ({proc.returncode}):\n{tail}")
    return proc


def probe(path: Path) -> dict[str, Any]:
    out = run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)], timeout=120).stdout
    data = json.loads(out)
    v = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), None)
    a = next((s for s in data.get("streams", []) if s.get("codec_type") == "audio"), None)
    if not v:
        raise MediaError("No video stream found — is this a video file?")
    rotation = 0
    for sd in v.get("side_data_list", []) or []:
        if "rotation" in sd:
            rotation = int(float(sd["rotation"]))
    if not rotation and v.get("tags", {}).get("rotate"):
        rotation = int(v["tags"]["rotate"])
    w, h = int(v.get("width", 0)), int(v.get("height", 0))
    if abs(rotation) % 180 == 90:  # ffmpeg auto-rotates on decode, so report the displayed size
        w, h = h, w
    try:
        num, den = (v.get("avg_frame_rate") or "30/1").split("/")
        fps = float(num) / float(den) if float(den) else 30.0
    except (ValueError, ZeroDivisionError):
        fps = 30.0
    duration = float(data.get("format", {}).get("duration") or v.get("duration") or 0)
    transfer = v.get("color_transfer", "")
    return {
        "duration": round(duration, 3),
        "width": w,
        "height": h,
        "fps": round(fps, 3),
        "codec": v.get("codec_name", ""),
        "has_audio": a is not None,
        "color_transfer": transfer,
        "hdr": transfer in HDR_TRANSFERS,
        "orientation": "vertical" if h > w else ("square" if h == w else "landscape"),
    }


def tonemap_filter(info: dict[str, Any]) -> str:
    """iPhones record HDR (HLG / Dolby Vision) by default; map it to SDR BT.709 so colours aren't washed out."""
    if not info.get("hdr"):
        return ""
    tin = HDR_TRANSFERS[info["color_transfer"]]
    return (f"zscale=tin={tin}:min=bt2020nc:pin=bt2020:t=linear:npl=100,format=gbrpf32le,"
            "zscale=p=bt709,tonemap=tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,format=yuv420p")


def extract_audio(src: Path, dst: Path) -> None:
    run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(dst)])


def sample_times(duration: float) -> list[float]:
    """3 frames for short clips, up to 6 for long ones (roughly one per 20 s)."""
    n = max(3, min(6, int(duration // 20) + 2))
    return [round(duration * (i + 0.5) / n, 2) for i in range(n)]


def extract_frame(src: Path, info: dict[str, Any], t: float, dst: Path, long_edge: int = 512) -> None:
    tm = tonemap_filter(info)
    scale = f"scale='if(gt(iw,ih),{long_edge},-2)':'if(gt(iw,ih),-2,{long_edge})'"
    vf = ",".join(x for x in (tm, scale) if x)
    run(["ffmpeg", "-y", "-v", "error", "-ss", f"{t:.2f}", "-i", str(src), "-frames:v", "1", "-vf", vf, "-q:v", "4", str(dst)], timeout=120)


def loudness_and_silence(wav: Path) -> list[tuple[float, float]]:
    """Silent stretches (start, end) — used for clips with no recognisable speech."""
    proc = subprocess.run(["ffmpeg", "-v", "info", "-i", str(wav), "-af", "silencedetect=noise=-35dB:d=0.5", "-f", "null", "-"],
                          capture_output=True, text=True, timeout=600)
    silences, start = [], None
    for line in proc.stderr.splitlines():
        if "silence_start:" in line:
            start = float(line.split("silence_start:")[1].split()[0])
        elif "silence_end:" in line and start is not None:
            end = float(line.split("silence_end:")[1].split()[0])
            silences.append((round(start, 2), round(end, 2)))
            start = None
    return silences
