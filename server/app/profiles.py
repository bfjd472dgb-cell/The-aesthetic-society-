"""Creative profiles. Each lives in its own folder so brands and compliance never mix."""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from .config import settings
from .plan import EditPlan, Flag

PROFILES_DIR = Path(__file__).resolve().parent / "profiles"


@lru_cache(maxsize=None)
def load(profile_id: str) -> dict[str, Any]:
    if not re.fullmatch(r"[a-z0-9_]+", profile_id or ""):
        raise KeyError(profile_id)
    folder = PROFILES_DIR / profile_id
    data = json.loads((folder / "profile.json").read_text())
    data["brief"] = (folder / "brief.md").read_text() if (folder / "brief.md").exists() else ""
    return data


def all_profiles() -> list[dict[str, Any]]:
    out = []
    for p in sorted(PROFILES_DIR.iterdir()):
        if (p / "profile.json").exists():
            d = load(p.name)
            out.append({
                "id": d["id"], "name": d["name"], "enabled": d.get("enabled", False),
                "disabled_reason": d.get("disabled_reason", ""), "description": d.get("description", ""),
                "content_types": {k: v.get("label", k) for k, v in d.get("content_types", {}).items()},
                "has_logo": logo_path(d["id"]) is not None,
            })
    return sorted(out, key=lambda p: not p["enabled"])


def logo_path(profile_id: str) -> Path | None:
    p = settings.brand_dir / profile_id / "logo.png"
    return p if p.exists() else None


def rule_flags(profile: dict[str, Any], plan: EditPlan, spoken_text: str) -> list[Flag]:
    """Deterministic checks over what will actually appear/be heard in the finished video."""
    flags: list[Flag] = []
    overlay_text = " ".join(o.text for o in plan.overlays)
    for rule in profile.get("compliance", {}).get("terms_review", []):
        rx = re.compile(rule["pattern"], re.IGNORECASE)
        where = []
        if rx.search(spoken_text):
            where.append("spoken / captions")
        if rx.search(overlay_text):
            where.append("on-screen text")
        if where:
            flags.append(Flag(severity="review", issue=rule["issue"], where=", ".join(where), source="rules"))
    return flags
