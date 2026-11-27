"""Jobs: storage on disk, a single background worker, and automatic deletion.

One worker processes one job at a time, which keeps the server small and costs
predictable. Every stage writes its results into the job folder, so a later phase can
add stages (B-roll, beat sync, posting) without changing the earlier ones.
"""
from __future__ import annotations

import json
import logging
import queue
import shutil
import threading
import time
import traceback
import uuid
from pathlib import Path
from typing import Any

from . import budget, media, planner, profiles, render, style, timeline
from . import grade as grading
from .config import settings
from .plan import EditPlan
from .transcribe import transcribe, utterances

log = logging.getLogger("jobs")
_lock = threading.RLock()
_queue: "queue.Queue[tuple[str, str, dict[str, Any]]]" = queue.Queue()


# ------------------------------------------------------------------ storage
def job_dir(job_id: str) -> Path:
    if not job_id.isalnum():
        raise KeyError(job_id)
    return settings.jobs_dir / job_id


def load(job_id: str) -> dict[str, Any]:
    f = job_dir(job_id) / "job.json"
    if not f.exists():
        raise KeyError(job_id)
    return json.loads(f.read_text())


def save(job: dict[str, Any]) -> None:
    d = job_dir(job["id"])
    d.mkdir(parents=True, exist_ok=True)
    job["updated"] = time.time()
    tmp = d / "job.json.tmp"
    tmp.write_text(json.dumps(job, indent=1))
    tmp.replace(d / "job.json")


def update(job_id: str, **fields: Any) -> dict[str, Any]:
    with _lock:
        job = load(job_id)
        job.update(fields)
        save(job)
        return job


def create(profile_id: str, request: dict[str, Any]) -> dict[str, Any]:
    job = {
        "id": uuid.uuid4().hex[:16], "created": time.time(), "profile_id": profile_id, "request": request,
        "status": "uploading", "stage": "Waiting for clips", "progress": 0.0, "error": "",
        "clips": [], "versions": [], "current": None, "spent_usd": 0.0, "overrides": [], "final": {},
    }
    with _lock:
        save(job)
    return job


def list_jobs() -> list[dict[str, Any]]:
    out = []
    if settings.jobs_dir.exists():
        for d in settings.jobs_dir.iterdir():
            try:
                j = load(d.name)
            except (KeyError, json.JSONDecodeError):
                continue
            out.append({k: j.get(k) for k in ("id", "created", "status", "stage", "profile_id")} |
                       {"instruction": j["request"].get("instruction", "")[:80], "clips": len(j["clips"])})
    return sorted(out, key=lambda j: j["created"], reverse=True)[:30]


def delete(job_id: str) -> None:
    shutil.rmtree(job_dir(job_id), ignore_errors=True)


def cleanup_expired() -> int:
    """Privacy: remove whole jobs (footage, drafts, exports) after RETENTION_DAYS."""
    n, cutoff = 0, time.time() - settings.retention_days * 86400
    if settings.jobs_dir.exists():
        for d in settings.jobs_dir.iterdir():
            try:
                created = load(d.name)["created"]
            except (KeyError, json.JSONDecodeError):
                created = d.stat().st_mtime
            if created < cutoff:
                shutil.rmtree(d, ignore_errors=True)
                n += 1
    return n


# ------------------------------------------------------------------ music library
def music_tracks() -> list[dict[str, Any]]:
    f = settings.music_dir / "library.json"
    return json.loads(f.read_text()) if f.exists() else []


def save_music(tracks: list[dict[str, Any]]) -> None:
    settings.music_dir.mkdir(parents=True, exist_ok=True)
    (settings.music_dir / "library.json").write_text(json.dumps(tracks, indent=1))


# ------------------------------------------------------------------ worker
def enqueue(job_id: str, action: str, **payload: Any) -> None:
    # remembered on disk so an interrupted job resumes after a restart
    update(job_id, pending={"action": action, "payload": payload})
    _queue.put((job_id, action, payload))


_busy = threading.Event()


def _keepalive() -> None:
    """Fly.io stops idle machines based on web traffic. While a job is running, ping our own
    public address so the machine isn't stopped mid-render (no-op when not on Fly)."""
    import os
    import urllib.request

    app_name = os.environ.get("FLY_APP_NAME")
    if not app_name:
        return
    url = f"https://{app_name}.fly.dev/healthz"
    while True:
        _busy.wait()
        try:
            urllib.request.urlopen(url, timeout=10).read()
        except Exception:  # noqa: BLE001
            pass
        time.sleep(30)


def resume_pending() -> int:
    n = 0
    if settings.jobs_dir.exists():
        for d in settings.jobs_dir.iterdir():
            try:
                j = load(d.name)
            except (KeyError, json.JSONDecodeError):
                continue
            if j.get("pending") and j["status"] in ("queued", "processing", "exporting"):
                _queue.put((j["id"], j["pending"]["action"], j["pending"].get("payload", {})))
                n += 1
    return n


def _progress(job_id: str, stage: str, frac: float) -> None:
    update(job_id, stage=stage, progress=round(min(max(frac, 0), 1), 3))


def _clip_context(job: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    d = job_dir(job["id"])
    ctx, by_id = [], {}
    for c in job["clips"]:
        a = json.loads((d / "analysis" / f"{c['id']}.json").read_text())
        item = {"id": c["id"], "name": c["name"], "info": c["info"], "duration": c["info"]["duration"], "file": d / "clips" / c["file"],
                "words": a["words"], "utterances": a["utterances"], "frames": a["frames"], "match": a.get("match")}
        ctx.append(item)
        by_id[c["id"]] = item
    return ctx, by_id


def analyse(job_id: str) -> None:
    job = load(job_id)
    d = job_dir(job_id)
    (d / "analysis").mkdir(exist_ok=True)
    (d / "work").mkdir(exist_ok=True)
    n = len(job["clips"])
    for i, c in enumerate(job["clips"]):
        out = d / "analysis" / f"{c['id']}.json"
        if out.exists():
            continue
        src = d / "clips" / c["file"]
        _progress(job_id, f"Listening to clip {i + 1} of {n}", 0.05 + 0.35 * i / n)
        words: list[dict[str, Any]] = []
        if c["info"].get("has_audio"):
            wav = d / "work" / f"{c['id']}.wav"
            media.extract_audio(src, wav)
            words = transcribe(wav, c["name"])
            wav.unlink(missing_ok=True)
        _progress(job_id, f"Looking at clip {i + 1} of {n}", 0.05 + 0.35 * (i + 0.6) / n)
        frames = []
        for t in media.sample_times(c["info"]["duration"]):
            fp = d / "analysis" / f"{c['id']}-{t:.1f}.jpg"
            media.extract_frame(src, c["info"], t, fp)
            frames.append({"t": t, "path": str(fp)})
        # measure exposure / white balance so shots from different light can be matched
        match = grading.match_correction([grading.frame_stats(Path(f["path"])) for f in frames])
        out.write_text(json.dumps({"words": words, "utterances": utterances(words), "frames": frames, "match": match}))


def _build_and_render(job: dict[str, Any], plan: EditPlan, profile: dict[str, Any], quality: str,
                      out: Path, stage: str, base: float, span: float) -> tuple[list[timeline.Piece], list[dict[str, Any]], list[timeline.Cutaway]]:
    ctx, by_id = _clip_context(job)
    ct = profile["content_types"].get(plan.content_type, {})
    pacing = {**ct.get("pacing", {}), "fps": settings.final_fps}
    pieces = timeline.build(plan, by_id, pacing, settings.max_output_seconds)
    if not pieces:
        raise planner.PlannerError("The plan didn't select any usable footage. Try rephrasing the request.")
    cuts = timeline.cutaways(plan, pieces, by_id)
    words = timeline.output_words(pieces, plan.captions.corrections)
    logo = profiles.logo_path(profile["id"])
    render.render(job_dir(job["id"]), pieces, cuts, plan, profile, by_id, words, out, quality=quality, logo=logo,
                  caption_style=ct.get("captions"), progress=lambda f: _progress(job["id"], stage, base + span * f))
    return pieces, words, cuts


def plan_and_draft(job_id: str, change_request: str = "") -> None:
    job = load(job_id)
    profile = profiles.load(job["profile_id"])
    ctx, _ = _clip_context(job)
    previous = None
    if change_request and job["current"] is not None:
        previous = EditPlan.model_validate(job["versions"][job["current"]]["plan"])
    _progress(job_id, "Revising the edit" if previous else "Planning the edit", 0.45)
    plan, spent = planner.make_plan(job, profile, ctx, music_tracks(), previous=previous, change_request=change_request)
    plan = planner.sanitise(plan, profile, {c["id"] for c in ctx})
    with _lock:
        job = load(job_id)
        job["spent_usd"] = round(job.get("spent_usd", 0) + spent, 5)
        save(job)

    v = len(job["versions"])
    draft = job_dir(job_id) / "drafts" / f"v{v}.mp4"
    draft.parent.mkdir(exist_ok=True)
    pieces, words, cuts = _build_and_render(job, plan, profile, "draft", draft, "Rendering the draft", 0.55, 0.4)

    spoken = timeline.spoken_text(pieces)
    plan.compliance_flags = [f for f in plan.compliance_flags if f.source != "rules"] + profiles.rule_flags(profile, plan, spoken)
    mtrack = next((t for t in music_tracks() if t["id"] == plan.music.track_id), None)
    if plan.music.mode == "library" and mtrack:
        with_music = draft.with_name(f"v{v}-music.mp4")
        render.mix_music(draft, settings.music_dir / mtrack["file"], plan.music.volume, timeline.total_duration(pieces), with_music, abr="128k")
        with_music.replace(draft)
    elif plan.music.mode == "library":
        plan.music.mode = "none"

    version = {
        "version": v, "created": time.time(), "request": change_request or job["request"]["instruction"],
        "plan": plan.model_dump(), "duration": timeline.total_duration(pieces), "cost_usd": round(spent, 4),
        "cuts": [{"clip_id": p.clip_id, "src_start": p.src_start, "src_end": p.src_end, "out_start": p.out_start,
                  "purpose": p.purpose, "zoom": p.zoom, "transition_in": p.transition_in} for p in pieces],
        "cutaways": [{"clip_id": c.clip_id, "out_start": c.out_start, "duration": round(c.duration, 2)} for c in cuts],
        "captions_preview": " ".join(w["w"] for w in words)[:1200],
    }
    with _lock:
        job = load(job_id)
        job["versions"].append(version)
        job["current"] = v
        job.update(status="review", stage="Draft ready", progress=1.0, error="")
        save(job)


def finalise(job_id: str, outputs: list[str]) -> None:
    job = load(job_id)
    profile = profiles.load(job["profile_id"])
    plan = EditPlan.model_validate(job["versions"][job["current"]]["plan"])
    d = job_dir(job_id) / "final"
    d.mkdir(exist_ok=True)
    master = d / "master-nomusic.mp4"
    pieces, _, _ = _build_and_render(job, plan, profile, "final", master, "Exporting in high quality", 0.02, 0.9)
    final: dict[str, str] = {}
    if "nomusic" in outputs:
        final["nomusic"] = master.name
    mtrack = next((t for t in music_tracks() if t["id"] == plan.music.track_id), None)
    if "music" in outputs and mtrack:
        _progress(job_id, "Mixing licensed music", 0.95)
        out = d / "with-music.mp4"
        render.mix_music(master, settings.music_dir / mtrack["file"], plan.music.volume, timeline.total_duration(pieces), out)
        final["music"] = out.name
    if not final:
        final["nomusic"] = master.name
    # Privacy: originals and intermediates go as soon as the export exists.
    for sub in ("clips", "work"):
        shutil.rmtree(job_dir(job_id) / sub, ignore_errors=True)
    update(job_id, status="done", stage="Export ready", progress=1.0, final=final, originals_deleted=True)
    try:  # learn from what was approved
        job = load(job_id)
        style.record_approval(job["profile_id"], job, job["versions"][job["current"]])
    except Exception:  # noqa: BLE001 — never fail an export over style memory
        log.exception("style memory update failed")


def _worker() -> None:
    while True:
        job_id, action, payload = _queue.get()
        _busy.set()
        try:
            if action == "start":
                update(job_id, status="processing", error="")
                analyse(job_id)
                plan_and_draft(job_id)
            elif action == "revise":
                update(job_id, status="processing", error="")
                plan_and_draft(job_id, change_request=payload["request"])
            elif action == "final":
                update(job_id, status="exporting", error="")
                finalise(job_id, payload.get("outputs", ["music", "nomusic"]))
        except (planner.PlannerError, budget.BudgetExceeded, media.MediaError) as e:
            log.warning("job %s failed: %s", job_id, e)
            _fail(job_id, str(e))
        except Exception as e:  # noqa: BLE001 — surface anything unexpected to the user
            log.error("job %s crashed: %s", job_id, traceback.format_exc())
            _fail(job_id, f"Something went wrong while processing ({type(e).__name__}). Please try again.")
        finally:
            try:
                update(job_id, pending=None)
            except KeyError:
                pass
            if _queue.empty():
                _busy.clear()
            _queue.task_done()


def _fail(job_id: str, message: str) -> None:
    try:
        job = load(job_id)
        status = "review" if job.get("versions") else "failed"
        update(job_id, status=status, stage="Stopped", error=message, progress=0.0)
    except KeyError:
        pass


def _janitor() -> None:
    while True:
        try:
            cleanup_expired()
        except Exception:  # noqa: BLE001
            log.exception("cleanup failed")
        time.sleep(3600)


def start_threads() -> None:
    resume_pending()
    threading.Thread(target=_worker, name="worker", daemon=True).start()
    threading.Thread(target=_keepalive, name="keepalive", daemon=True).start()
    threading.Thread(target=_janitor, name="janitor", daemon=True).start()


def blocking_flags(job: dict[str, Any]) -> list[dict[str, Any]]:
    if job["current"] is None:
        return []
    flags = job["versions"][job["current"]]["plan"].get("compliance_flags", [])
    overridden = {o["index"] for o in job.get("overrides", []) if o.get("version") == job["current"]}
    return [dict(f, index=i) for i, f in enumerate(flags) if f.get("severity") == "block" and i not in overridden]

