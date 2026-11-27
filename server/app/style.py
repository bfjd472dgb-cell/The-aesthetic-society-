"""Style memory: how the AI learns and keeps applying the client's preferred editing style.

Per profile (never shared between brands):
- notes:    house-style rules. Added by the client in Settings, or learned — when a video is
            approved, preferences the AI inferred from that video's change requests are saved.
            Every note is visible and can be deleted.
- approved: compact summaries of the last approved edits (style, length, pacing, B-roll,
            zooms, transitions, grade, captions, what was asked for in revisions). The planner
            sees these as reference examples so every new edit starts from proven choices.
"""
from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path
from typing import Any

from .config import settings

MAX_NOTES = 40
MAX_APPROVED = 10
_lock = threading.Lock()


def _path(profile_id: str) -> Path:
    if not re.fullmatch(r"[a-z0-9_]+", profile_id):
        raise KeyError(profile_id)
    return settings.brand_dir / profile_id / "style_memory.json"


def load(profile_id: str) -> dict[str, Any]:
    p = _path(profile_id)
    return json.loads(p.read_text()) if p.exists() else {"notes": [], "approved": []}


def _save(profile_id: str, data: dict[str, Any]) -> None:
    p = _path(profile_id)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1))
    tmp.replace(p)


def _same(a: str, b: str) -> bool:
    k = lambda s: re.sub(r"[^a-z0-9 ]", "", s.lower()).strip()  # noqa: E731
    return k(a) == k(b)


def add_note(profile_id: str, text: str, source: str = "you") -> dict[str, Any]:
    text = " ".join(text.split())[:240]
    with _lock:
        data = load(profile_id)
        if text and not any(_same(text, n["text"]) for n in data["notes"]):
            data["notes"].append({"id": f"n{int(time.time() * 1000) % 10**10}", "text": text, "source": source, "added": time.time()})
            data["notes"] = data["notes"][-MAX_NOTES:]
            _save(profile_id, data)
        return data


def delete_note(profile_id: str, note_id: str) -> dict[str, Any]:
    with _lock:
        data = load(profile_id)
        data["notes"] = [n for n in data["notes"] if n["id"] != note_id]
        _save(profile_id, data)
        return data


def record_approval(profile_id: str, job: dict[str, Any], version: dict[str, Any]) -> None:
    plan = version["plan"]
    segs = plan.get("segments", [])
    dur = max(1.0, version.get("duration", 1.0))
    summary = {
        "at": time.time(),
        "style": plan.get("content_type"),
        "request": job["request"].get("instruction", "")[:200],
        "revisions": [v["request"][:160] for v in job["versions"][1:version["version"] + 1]],
        "duration": round(dur, 1),
        "cuts_per_10s": round(len(version.get("cuts", [])) / dur * 10, 1),
        "broll": len(plan.get("broll", [])),
        "zooms": sorted({s.get("zoom") for s in segs if s.get("zoom") not in (None, "none")}),
        "transitions": sorted({s.get("transition_in") for s in segs if s.get("transition_in") not in (None, "cut")}),
        "grade": plan.get("grade"),
        "captions": plan.get("captions", {}).get("enabled", True),
        "titles": [o.get("text") for o in plan.get("overlays", [])][:3],
    }
    with _lock:
        data = load(profile_id)
        data["approved"] = (data["approved"] + [summary])[-MAX_APPROVED:]
        _save(profile_id, data)
    # durable preferences the AI inferred while revising this video
    learned: list[str] = []
    for v in job["versions"][: version["version"] + 1]:
        learned += v["plan"].get("style_learnings", []) or []
    for text in learned:
        add_note(profile_id, text, source="learned")


def prompt_section(profile_id: str) -> str:
    data = load(profile_id)
    if not data["notes"] and not data["approved"]:
        return "Client style memory: none yet (this is an early video — apply the brand brief and style defaults)."
    out = ["Client style memory — apply these consistently unless today's request says otherwise:"]
    for n in data["notes"]:
        out.append(f"- {n['text']}" + (" (learned from earlier revisions)" if n["source"] == "learned" else ""))
    if data["approved"]:
        out.append("\nRecently approved edits (reference for pacing and choices):")
        for a in data["approved"][-6:]:
            rev = f"; revisions asked for: {' | '.join(a['revisions'])}" if a["revisions"] else ""
            out.append(f"- {a['style']}: {a['duration']}s, {a['cuts_per_10s']} cuts/10s, {a['broll']} B-roll, zooms {a['zooms'] or 'none'}, "
                       f"transitions {a['transitions'] or 'cuts only'}, grade {a['grade']}, captions {'on' if a['captions'] else 'off'}{rev}")
    return "\n".join(out)
