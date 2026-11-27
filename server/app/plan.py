"""The edit plan: the single structured document the AI produces and the renderer consumes.

Design rule: the AI decides *what* to do (which moments, order, words to emphasise,
titles, grade, music); deterministic code decides *how* (frame-accurate cuts snapped
to word boundaries, pause removal, caption timing, rendering). New capabilities in
later phases (B-roll layers, beat-synced cuts, templates) are new optional fields, so
existing plans and the renderer keep working.
"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

PURPOSES = ["hook", "context", "value", "authority", "cta", "broll"]
TRANSITIONS = ["cut", "dissolve", "dip", "flash"]  # dip = through black, flash = through cream
ZOOMS = ["none", "punch_in", "slow_push"]
OVERLAY_ROLES = ["title", "label", "cta", "lower_third"]
POSITIONS = ["top", "middle", "lower"]
SEVERITIES = ["block", "review", "info"]
MUSIC_MODES = ["library", "none"]


class Segment(BaseModel):
    clip_id: str
    start: float = Field(description="seconds into the source clip")
    end: float
    purpose: str = "value"
    transition_in: str = "cut"
    zoom: str = "none"
    note: str = ""


class BRoll(BaseModel):
    """A cutaway laid over the A-roll: picture changes, the speaker's voice carries on."""
    clip_id: str
    start: float = Field(description="seconds into the B-roll source clip")
    end: float
    over_segment: int = Field(description="index of the segment it covers")
    at: float = Field(description="source-clip seconds within that segment where the cutaway begins")
    zoom: str = "slow_push"
    note: str = ""


class Overlay(BaseModel):
    text: str
    start: float = Field(description="seconds on the finished video's timeline")
    end: float
    role: str = "title"
    position: str = "top"


class Captions(BaseModel):
    enabled: bool = True
    emphasis_words: list[str] = Field(default_factory=list)
    corrections: list[dict[str, str]] = Field(default_factory=list, description="[{from, to}] transcript fixes, e.g. brand names")


class Music(BaseModel):
    mode: str = "none"
    track_id: str = ""
    volume: float = 0.18
    in_app_recommendation: str = ""


class Flag(BaseModel):
    severity: str = "review"
    issue: str
    where: str = ""
    source: str = "ai"


class EditPlan(BaseModel):
    title: str = ""
    content_type: str = ""
    target_duration: float = 30
    rationale: str = ""
    segments: list[Segment] = Field(default_factory=list)
    broll: list[BRoll] = Field(default_factory=list)
    overlays: list[Overlay] = Field(default_factory=list)
    captions: Captions = Field(default_factory=Captions)
    grade: str = ""
    framing: str = "auto"  # auto | cover | blur
    music: Music = Field(default_factory=Music)
    compliance_flags: list[Flag] = Field(default_factory=list)
    questions: list[str] = Field(default_factory=list)
    style_learnings: list[str] = Field(default_factory=list)


def plan_json_schema(content_types: list[str], grades: list[str]) -> dict[str, Any]:
    """JSON Schema for Claude structured outputs (kept to widely supported keywords)."""
    s = lambda **kw: {"type": "string", **kw}  # noqa: E731
    n = {"type": "number"}

    def obj(props: dict[str, Any]) -> dict[str, Any]:
        return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}

    return obj({
        "title": s(description="Short internal name for this edit"),
        "content_type": s(enum=content_types),
        "target_duration": n,
        "rationale": s(description="2-5 sentences explaining the creative decisions, written to the client"),
        "segments": {"type": "array", "items": obj({
            "clip_id": s(),
            "start": n,
            "end": n,
            "purpose": s(enum=PURPOSES),
            "transition_in": s(enum=TRANSITIONS),
            "zoom": s(enum=ZOOMS),
            "note": s(description="why this moment was chosen"),
        })},
        "broll": {"type": "array", "items": obj({
            "clip_id": s(),
            "start": n,
            "end": n,
            "over_segment": {"type": "integer"},
            "at": n,
            "zoom": s(enum=ZOOMS),
            "note": s(),
        })},
        "overlays": {"type": "array", "items": obj({
            "text": s(),
            "start": n,
            "end": n,
            "role": s(enum=OVERLAY_ROLES),
            "position": s(enum=POSITIONS),
        })},
        "captions": obj({
            "enabled": {"type": "boolean"},
            "emphasis_words": {"type": "array", "items": s()},
            "corrections": {"type": "array", "items": obj({"from": s(), "to": s()})},
        }),
        "grade": s(enum=grades),
        "framing": s(enum=["auto", "cover", "blur"]),
        "music": obj({
            "mode": s(enum=MUSIC_MODES),
            "track_id": s(description="id from the music library, or empty"),
            "volume": n,
            "in_app_recommendation": s(description="style of trending in-app sound that would suit a music-free export"),
        }),
        "compliance_flags": {"type": "array", "items": obj({
            "severity": s(enum=SEVERITIES),
            "issue": s(),
            "where": s(),
        })},
        "questions": {"type": "array", "items": s(description="missing facts to ask the client; never guess them")},
        "style_learnings": {"type": "array", "items": s(description="durable editing preferences the client revealed, to remember for future videos")},
    })
