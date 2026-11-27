"""Turn an edit plan into exact cut points.

The AI picks moments; this module makes them clean:
- snaps each cut to word boundaries so nothing starts or ends mid-word,
- removes filler words ("um", "erm") and pauses longer than the profile allows,
- maps every kept word onto the finished video's timeline for captions.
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
    fade_in: bool = False
    fade_out: bool = False
    purpose: str = "value"
    words: list[dict[str, Any]] = field(default_factory=list)  # src times
    out_start: float = 0.0

    @property
    def duration(self) -> float:
        return self.src_end - self.src_start


def build(plan: EditPlan, clips: dict[str, dict[str, Any]], pacing: dict[str, float], max_output: float) -> list[Piece]:
    """clips: clip_id -> {"duration": float, "words": [...]}"""
    max_pause = pacing.get("max_pause", 0.45)
    lead, tail = pacing.get("lead_in", 0.1), pacing.get("tail", 0.15)
    pieces: list[Piece] = []

    for seg in plan.segments:
        clip = clips.get(seg.clip_id)
        if not clip:
            continue
        dur = clip["duration"]
        s, e = max(0.0, min(seg.start, dur)), max(0.0, min(seg.end, dur))
        if e - s < MIN_PIECE:
            continue
        # words that overlap the chosen range (a word half inside is kept whole)
        spoken = [w for w in clip.get("words", []) if w["end"] > s + 0.05 and w["start"] < e - 0.05]
        words = [w for w in spoken if norm(w["w"]) not in FILLERS]
        if spoken and not words and seg.purpose != "broll":
            continue  # nothing but "um"/"erm": drop it
        seg_pieces: list[Piece] = []
        if not words or seg.purpose == "broll":
            seg_pieces.append(Piece(seg.clip_id, s, e, purpose=seg.purpose))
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
                if gi == 0:
                    a = max(a, s - 0.3) if s > 0 else a
                if b - a >= MIN_PIECE:
                    seg_pieces.append(Piece(seg.clip_id, round(a, 3), round(b, 3), purpose=seg.purpose, words=g))
        if seg_pieces and seg.transition_in == "fade" and pieces:
            seg_pieces[0].fade_in = True
            pieces[-1].fade_out = True
        pieces.extend(seg_pieces)

    # remove overlaps between consecutive pieces from the same clip
    for prev, cur in zip(pieces, pieces[1:]):
        if prev.clip_id == cur.clip_id and cur.src_start < prev.src_end and cur.src_start > prev.src_start:
            mid = round((prev.src_end + cur.src_start) / 2, 3)
            prev.src_end, cur.src_start = mid, mid

    # lay out on the output timeline, enforcing the maximum length
    t, kept = 0.0, []
    for p in pieces:
        if p.duration < MIN_PIECE:
            continue
        if t + p.duration > max_output:
            p.src_end = p.src_start + max(0.0, max_output - t)
            if p.duration < MIN_PIECE:
                break
        p.out_start = round(t, 3)
        t += p.duration
        kept.append(p)
        if t >= max_output:
            break
    return kept


def total_duration(pieces: list[Piece]) -> float:
    return round(sum(p.duration for p in pieces), 3)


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
