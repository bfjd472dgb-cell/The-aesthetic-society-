"""The creative brain: turns footage analysis + a plain-English request into an EditPlan."""
from __future__ import annotations

import base64
import json
import logging
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from . import budget, style
from .config import settings
from .plan import EditPlan, plan_json_schema

log = logging.getLogger("planner")


class PlannerError(RuntimeError):
    pass


CRAFT = """\
How to edit — you are the editor; make real creative decisions, not a template:
- Watch every frame and read every transcript first. Decide what the video is about, find the single strongest opening moment, and build a story from the best takes in the best order (it need not be upload order). The first two seconds must hook.
- Utterances marked "retake" were said again later: usually keep the later, cleaner take. Drop false starts, rambles, repetition and off-topic chat. Quality over coverage: leave good-but-unneeded material out.
- Segment start/end are SOURCE-clip seconds on utterance boundaries. Inside segments the system removes filler words and long pauses, snaps cuts to word edges and disguises jump cuts with alternating punch-ins, so the finished video runs a little shorter than the raw sum.
- B-roll ("broll"): cutaways laid OVER the speaker while their voice continues. Use clips or moments without speech (hands, environment, details, demonstrations on models, the academy space). Anchor each to the segment it illustrates: over_segment = that segment's index, at = the source-clip second within it where the cutaway should begin (e.g. when the speaker starts describing what the B-roll shows). Typical length 1.5–4 s. Follow the style's B-roll guidance. Never cover the first second of the hook. Pure B-roll sequences with no speech can also be segments with purpose "broll".
- Zoom: "punch_in" (tighter reframe) to emphasise a key line; "slow_push" (gentle push-in) for hero, emotional or establishing shots; "none" otherwise. Follow the style's zoom guidance.
- Transitions (segment.transition_in): "cut" by default; "dissolve" (soft overlap) between distinct sections or passages of time; "dip" (through black) to open/close a chapter; "flash" (brief cream flash) for a promotional section change. Use only what the style allows and never more than 2–3 non-cuts in a video — luxury comes from restraint.
- Land close to the target length (within about 15%). Tighter beats padded.
- Overlays use FINISHED-video seconds. Minimal and premium: usually one short title/hook line in the first 2–3 s (top) and one CTA at the end if the video calls for one. Max 8 words. Labels sparingly.
- On-screen text and CTAs may only state facts present in the transcript or the client's request. Never invent prices, dates, accreditation, certification, entry requirements, credentials or clinical claims; ask in "questions" instead.
- Captions follow the style. Pick up to 6 single emphasis words that carry meaning. Use "corrections" to fix misheard names/terms (single words only).
- Grade: the style's default unless the request or style memory says otherwise. Framing: "auto" unless there's a clear reason.
- Music: if music is wanted and a library track fits the style's music direction, choose it by id; otherwise "none". Always describe a fitting in-app sound in in_app_recommendation.
- compliance_flags: anything needing clinical, regulatory or advertising review. Severity "block" for any frame that may show a patient, patient-identifiable information (names, faces of members of the public, records, screens), or clinical treatment of a patient.
- style_learnings: if the client's request or change request reveals a durable preference for FUTURE videos (e.g. "prefers no on-screen titles", "likes slower pacing for founder videos"), state it as a short rule. Leave empty for one-off requests.
- rationale: 2–5 sentences to the client in warm, concise British English explaining the creative choices (structure, opening, B-roll, grade).
"""


def _system(profile: dict[str, Any]) -> list[dict[str, Any]]:
    ct = "\n".join(
        f"- {k} ({v.get('label', k)}): {v.get('style', '')}\n    structure: {v.get('structure', '')}\n    B-roll: {v.get('broll', '')}\n"
        f"    zoom: {v.get('zoom', '')}\n    transitions: {v.get('transitions', '')}\n    music: {v.get('music', '')}\n"
        f"    default grade: {v.get('grade')}, captions: {'word-by-word highlight' if v.get('captions', {}).get('karaoke', True) else 'phrase captions'}"
        for k, v in profile.get("content_types", {}).items())
    grades = "\n".join(f"- {k}: {v.get('label', k)}" for k, v in profile.get("grades", {}).items())
    rules = "\n".join(f"- {r}" for r in profile.get("compliance", {}).get("rules", []))
    tr = profile.get("transitions", {}).get("guidance", "")
    music = profile.get("music", {})
    text = (
        f"You are the creative director and video editor for {profile['name']}. You turn raw iPhone footage into a "
        f"finished vertical 9:16 Instagram Reel / TikTok by writing an edit plan.\n\n{profile.get('brief', '')}\n\n"
        f"Editing styles (content types):\n{ct}\n\nColour grades (all warm, natural-skin, soft-contrast looks):\n{grades}\n\nTransitions: {tr}\n\n"
        f"Music moods that fit: {', '.join(music.get('moods', []))}. Avoid: {music.get('avoid', '')}\n\n"
        f"Example CTAs (adapt, don't invent facts): {'; '.join(profile.get('cta_examples', []))}\n\n"
        f"Compliance (essential):\n{rules}\n\n{CRAFT}"
    )
    return [{"type": "text", "text": text, "cache_control": {"type": "ephemeral"}}]


def _clip_block(clip: dict[str, Any]) -> str:
    info = clip["info"]
    head = (f'Clip {clip["id"]}: {info["duration"]:.1f}s, {info["orientation"]} {info["width"]}x{info["height"]}'
            f'{", HDR" if info.get("hdr") else ""}, {"has sound" if info.get("has_audio") else "no sound"}.')
    utts = clip.get("utterances", [])
    if not utts:
        return head + " No speech detected."
    lines = []
    for u in utts:
        tags = []
        if u.get("fillers"):
            tags.append(f"{u['fillers']} filler")
        if "likely_retake_of_later" in u:
            tags.append(f"retake — said again in [{u['likely_retake_of_later']}]")
        if u.get("low_confidence"):
            tags.append("unclear audio")
        lines.append(f'  [{u["id"]}] {u["start"]:.2f}–{u["end"]:.2f} "{u["text"]}"' + (f" ({'; '.join(tags)})" if tags else ""))
    return head + " Transcript:\n" + "\n".join(lines)


def _content(job: dict[str, Any], clips: list[dict[str, Any]], music_tracks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    req = job["request"]
    blocks: list[dict[str, Any]] = [{"type": "text", "text": (
        f"Client request: {req['instruction'] or '(none — use your judgement)'}\n"
        f"Editing style: {req.get('content_type') or 'choose the best fit'}\n"
        f"Target length: {req.get('target_duration') or 'choose'} seconds\n"
        f"Music wanted: {req.get('music', 'library')}\n"
        f"{len(clips)} clip(s) follow, in upload order.\n\n{style.prompt_section(job['profile_id'])}")}]
    for c in clips:
        blocks.append({"type": "text", "text": _clip_block(c)})
        for fr in c.get("frames", []):
            data = base64.standard_b64encode(Path(fr["path"]).read_bytes()).decode()
            blocks.append({"type": "text", "text": f"Clip {c['id']} frame at {fr['t']:.1f}s:"})
            blocks.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": data}})
    lib = "\n".join(f'- {t["id"]}: "{t["title"]}" — {t.get("mood", "")} ({t.get("duration", 0):.0f}s)' for t in music_tracks) or "(empty)"
    blocks.append({"type": "text", "text": f"Licensed music library:\n{lib}"})
    blocks[-1]["cache_control"] = {"type": "ephemeral"}  # revisions reuse everything above at ~10% of the price
    return blocks


def _estimate_tokens(blocks: list[dict[str, Any]], system: list[dict[str, Any]]) -> int:
    chars = sum(len(b.get("text", "")) for b in blocks + system)
    images = sum(1 for b in blocks if b["type"] == "image")
    return int(chars / 3.5) + images * 450


def plan_with_claude(job: dict[str, Any], profile: dict[str, Any], clips: list[dict[str, Any]],
                     music_tracks: list[dict[str, Any]], previous: EditPlan | None = None, change_request: str = "",
                     client: Any = None) -> tuple[EditPlan, float]:
    import anthropic

    system = _system(profile)
    content = _content(job, clips, music_tracks)
    if previous is not None:
        content = content + [{"type": "text", "text": (
            f"Your previous edit plan:\n{previous.model_dump_json(indent=1)}\n\n"
            f"The client's change request: {change_request}\n\n"
            "Produce the complete revised plan. Keep what they didn't ask to change.")}]
    estimate = budget.worst_case(_estimate_tokens(content, system), settings.planner_max_tokens)
    budget.check(estimate, job.get("spent_usd", 0.0))

    schema = plan_json_schema(list(profile["content_types"]), list(profile["grades"]))
    client = client or anthropic.Anthropic()
    kwargs: dict[str, Any] = dict(
        model=settings.claude_model,
        max_tokens=settings.planner_max_tokens,
        system=system,
        messages=[{"role": "user", "content": content}],
        output_config={"effort": settings.claude_effort, "format": {"type": "json_schema", "schema": schema}},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",  # if the model declines (e.g. clinical imagery), retry on a fallback model in the same call
    )
    try:
        with client.beta.messages.stream(**kwargs) as stream:
            msg = stream.get_final_message()
    except anthropic.BadRequestError as e:
        if "fallback" not in str(e).lower():
            raise PlannerError(f"The AI request was rejected: {e.message}") from e
        kwargs.pop("fallbacks"), kwargs.pop("betas")
        with client.beta.messages.stream(**kwargs) as stream:
            msg = stream.get_final_message()
    except anthropic.RateLimitError as e:
        raise PlannerError("The AI service is busy (rate limited). Please try again in a minute.") from e
    except anthropic.APIStatusError as e:
        raise PlannerError(f"The AI service returned an error ({e.status_code}). Please try again.") from e
    except anthropic.APIConnectionError as e:
        raise PlannerError("Couldn't reach the AI service. Check the server's internet connection.") from e

    spent = budget.cost(msg.usage)
    budget.record(spent)
    if msg.stop_reason == "refusal":
        raise PlannerError("The AI declined to plan this footage. If it shows patients or treatment, remove those clips.")
    if msg.stop_reason == "max_tokens":
        raise PlannerError("The AI ran out of space writing the plan. Try fewer or shorter clips.")
    text = next((b.text for b in msg.content if getattr(b, "type", "") == "text"), "")
    try:
        plan = EditPlan.model_validate(json.loads(text))
    except (json.JSONDecodeError, ValidationError) as e:
        raise PlannerError("The AI returned an unreadable plan. Please try again.") from e
    return plan, spent


def plan_heuristic(job: dict[str, Any], profile: dict[str, Any], clips: list[dict[str, Any]],
                   music_tracks: list[dict[str, Any]], previous: EditPlan | None = None, change_request: str = "") -> tuple[EditPlan, float]:
    """No-AI fallback: keep clean takes in order up to the target length."""
    req = job["request"]
    ctype = req.get("content_type") or next(iter(profile["content_types"]))
    ct = profile["content_types"].get(ctype, {})
    target = float(req.get("target_duration") or ct.get("default_duration", 30))
    zoom_first = "slow_push" if "slow" in ct.get("zoom", "").lower() else "none"
    segs, total = [], 0.0
    speech = [c for c in clips if c.get("utterances")]
    for c in speech:
        for u in c["utterances"]:
            if "likely_retake_of_later" in u or total >= target or u.get("fillers", 0) >= len(u["text"].split()):
                continue
            segs.append({"clip_id": c["id"], "start": u["start"], "end": u["end"], "purpose": "hook" if not segs else "value",
                         "zoom": zoom_first if not segs else "none"})
            total += u["end"] - u["start"]
    if not segs:
        each = target / max(1, len(clips))
        for c in clips:
            d = c["info"]["duration"]
            a = max(0.0, (d - each) / 2)
            segs.append({"clip_id": c["id"], "start": a, "end": min(d, a + each), "purpose": "broll"})
    music = {"mode": "none", "track_id": "", "volume": profile.get("music", {}).get("volume", 0.16),
             "in_app_recommendation": "A calm, warm instrumental trending sound."}
    if req.get("music") in ("library", "both") and music_tracks:
        music.update(mode="library", track_id=music_tracks[0]["id"])
    plan = EditPlan.model_validate({
        "title": "Automatic edit", "content_type": ctype, "target_duration": target,
        "rationale": "Automatic edit (the AI planner isn't switched on): clean takes in order, pauses and filler words removed.",
        "segments": segs, "grade": ct.get("grade") or next(iter(profile["grades"])), "music": music,
    })
    return plan, 0.0


def make_plan(*args: Any, **kwargs: Any) -> tuple[EditPlan, float]:
    if settings.planner == "claude":
        return plan_with_claude(*args, **kwargs)
    kwargs.pop("client", None)
    return plan_heuristic(*args, **kwargs)


def sanitise(plan: EditPlan, profile: dict[str, Any], clip_ids: set[str]) -> EditPlan:
    """Guard against impossible values before rendering."""
    if plan.grade not in profile["grades"]:
        plan.grade = profile["content_types"].get(plan.content_type, {}).get("grade") or next(iter(profile["grades"]))
    if plan.content_type not in profile["content_types"]:
        plan.content_type = next(iter(profile["content_types"]))
    plan.segments = [s for s in plan.segments if s.clip_id in clip_ids and s.end > s.start]
    allowed = set(profile.get("transitions", {}).get("allowed", ["cut"]))
    for s in plan.segments:
        if s.transition_in not in allowed:
            s.transition_in = "cut"
        if s.zoom not in ("none", "punch_in", "slow_push"):
            s.zoom = "none"
    plan.broll = [b for b in plan.broll if b.clip_id in clip_ids and b.end > b.start and 0 <= b.over_segment < len(plan.segments)]
    for b in plan.broll:
        if b.zoom not in ("none", "punch_in", "slow_push"):
            b.zoom = "slow_push"
    plan.style_learnings = [x.strip()[:200] for x in plan.style_learnings if x.strip()][:5]
    plan.music.volume = min(max(plan.music.volume or profile.get("music", {}).get("volume", 0.16), 0.03), 0.5)
    for o in plan.overlays:
        o.text = o.text.strip()[:90]
    return plan
