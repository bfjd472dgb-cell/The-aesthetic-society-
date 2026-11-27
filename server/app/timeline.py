"""Turn an edit plan into exact cut points.

The AI picks moments; this module makes them clean:
- snaps each cut to word boundaries so nothing starts or ends mid-word,
- removes filler words ("um", "erm") and pauses longer than the style allows,
- hides jump cuts inside a talking-head segment with alternating punch-ins,
- lays out dissolves (which overlap shots) and B-roll cutaways on the finished timeline,
- maps every kept word onto the finished timeline for captions.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .plan import EditPlan
from .transcribe import FILLERS, norm

MIN_PIECE = 0.25


@dataclass
class Piece:
    clip_id: str
    src_start: float
    src_end: float
    transition_in: str = "cut"      # cut | dissolve | dip | flash
    transition_out: str = "cut"
    zoom: str = "none"              # none | punch_in | slow_push
    purpose: str = "value"
    seg_index: int = 0
    words: list[dict[str, Any]] = field(default_factory=list)  # src times
    out_start: float = 0.0
    overlap_in: float = 0.0         # seconds shared with the previous piece (dissolve)

    @property
    def duration(self) -> float:
        return self.src_end - self.src_start


@dataclass
class Cutaway:
    clip_id: str
    src_start: float
    src_end: float
    out_start: float
    zoom: str = "slow_push"

    @property
    def duration(self) -> float:
        return self.src_end - self.src_start


def build(plan: EditPlan, clips: dict[str, dict[str, Any]], style: dict[str, Any], max_output: float) -> list[Piece]:
    """clips: clip_id -> {"duration": float, "words": [...]}; style: pacing/zoom/transition settings."""
    max_pause = style.get("max_pause", 0.45)
    lead, tail = style.get("lead_in", 0.1), style.get("tail", 0.15)
    jump_punch = style.get("jumpcut_punch", True)
    pieces: list[Piece] = []

    for si, seg in enumerate(plan.segments):
        clip = clips.get(seg.clip_id)
        if not clip:
            continue
        dur = clip["duration"]
        s, e = max(0.0, min(seg.start, dur)), max(0.0, min(seg.end, dur))
        if e - s < MIN_PIECE:
            continue
        spoken = [w for w in clip.get("words", []) if w["end"] > s + 0.05 and w["start"] < e - 0.05]
        words = [w for w in spoken if norm(w["w"]) not in FILLERS]
        if spoken and not words and seg.purpose != "broll":
            continue  # nothing but "um"/"erm": drop it
        seg_pieces: list[Piece] = []
        if not words or seg.purpose == "broll":
            seg_pieces.append(Piece(seg.clip_id, s, e, purpose=seg.purpose, seg_index=si, zoom=seg.zoom))
        else:
            run = [words[0]]
            groups = []
            for w in words[1:]:
                if w["start"] - run[-1]["end"] > max_pause:
                    groups.append(run)
                    run = [w]
                else:
                    run.append(w)
            groups.append(run)
            for gi, g in enumerate(groups):
                a = max(0.0, g[0]["start"] - lead)
                b = min(dur, g[-1]["end"] + tail)
                if gi == 0 and s > 0:
                    a = max(a, s - 0.3)
                if b - a >= MIN_PIECE:
                    seg_pieces.append(Piece(seg.clip_id, round(a, 3), round(b, 3), purpose=seg.purpose,
                                            seg_index=si, words=g, zoom=seg.zoom))
            # a pause removed inside one shot = a jump cut; alternate framing so it reads as intentional
            if jump_punch and len(seg_pieces) > 1 and seg.zoom in ("none", "punch_in"):
                base = seg.zoom == "punch_in"
                for k, p in enumerate(seg_pieces):
                    p.zoom = "punch_in" if (k % 2 == 1) != base else "none"
        if seg_pieces and pieces:
            t = seg.transition_in if seg.transition_in in ("dissolve", "dip", "flash") else "cut"
            seg_pieces[0].transition_in = t
            pieces[-1].transition_out = t
        pieces.extend(seg_pieces)

    # remove overlaps between consecutive pieces from the same clip
    for prev, cur in zip(pieces, pieces[1:]):
        if prev.clip_id == cur.clip_id and prev.src_start < cur.src_start < prev.src_end:
            mid = round((prev.src_end + cur.src_start) / 2, 3)
            prev.src_end, cur.src_start = mid, mid

    # lay out on the finished timeline (dissolves overlap the previous shot)
    dissolve = style.get("dissolve_seconds", 0.45)
    fps = style.get("fps", 30)
    q = lambda x: round(x * fps) / fps  # noqa: E731 — everything lands on whole frames
    t, kept = 0.0, []
    for p in pieces:
        if p.duration < MIN_PIECE:
            continue
        p.src_end = round(p.src_start + q(p.duration), 4)
        if kept and p.transition_in == "dissolve":
            ov = q(min(dissolve, p.duration / 3, kept[-1].duration / 3))
            p.overlap_in = ov
            t -= ov
        elif not kept:
            p.transition_in = "cut"
        if t + p.duration > max_output:
            p.src_end = round(p.src_start + q(max(0.0, max_output - t)), 4)
            if p.duration < MIN_PIECE:
                break
        p.out_start = round(q(t), 4)
        t += p.duration
        kept.append(p)
        if t >= max_output:
            break
    if kept:
        kept[-1].transition_out = "cut"
    return kept


def total_duration(pieces: list[Piece]) -> float:
    if not pieces:
        return 0.0
    return round(pieces[-1].out_start + pieces[-1].duration, 4)


def source_to_output(pieces: list[Piece], seg_index: int, t_src: float) -> float | None:
    """Where a moment in a segment's source clip lands on the finished timeline."""
    cands = [p for p in pieces if p.seg_index == seg_index]
    for p in cands:
        if t_src < p.src_end:
            return round(p.out_start + max(0.0, t_src - p.src_start), 3)
    return None


def cutaways(plan: EditPlan, pieces: list[Piece], clips: dict[str, dict[str, Any]], min_len: float = 1.0) -> list[Cutaway]:
    """Place B-roll over the A-roll; never over the opening hook second, never past the end, never overlapping."""
    total = total_duration(pieces)
    placed: list[Cutaway] = []
    for b in plan.broll:
        clip = clips.get(b.clip_id)
        if not clip:
            continue
        at = source_to_output(pieces, b.over_segment, b.at)
        if at is None:
            continue
        at = max(at, 1.0)  # keep the hook on the speaker's face
        s = max(0.0, min(b.start, clip["duration"]))
        e = max(0.0, min(b.end, clip["duration"]))
        length = min(e - s, total - at - 0.3)
        if placed and at < placed[-1].out_start + placed[-1].duration + 0.5:
            at = placed[-1].out_start + placed[-1].duration + 0.5
            length = min(length, total - at - 0.3)
        if length < min_len:
            continue
        fps = 30
        length = round(length * fps) / fps
        placed.append(Cutaway(b.clip_id, round(s, 4), round(s + length, 4), round(round(at * fps) / fps, 4), b.zoom))
    return placed


def output_words(pieces: list[Piece], corrections: list[dict[str, str]] | None = None) -> list[dict[str, Any]]:
    """Kept words with times on the finished timeline."""
    fixes = {norm(c.get("from", "")): c.get("to", "") for c in (corrections or []) if c.get("from") and c.get("to") and " " not in c["from"].strip()}
    out = []
    for p in pieces:
        for w in p.words:
            st = p.out_start + max(0.0, w["start"] - p.src_start)
            en = p.out_start + min(p.duration, w["end"] - p.src_start)
            if en <= st:
                continue
            text = w["w"]
            key = norm(text)
            if key in fixes:
                trail = "".join(ch for ch in text[::-1] if not ch.isalnum())[::-1]
                text = fixes[key] + (trail if not fixes[key].endswith(trail) else "")
            out.append({"w": text, "start": round(st, 3), "end": round(en, 3)})
    return out


def spoken_text(pieces: list[Piece]) -> str:
    return " ".join(w["w"] for p in pieces for w in p.words)
