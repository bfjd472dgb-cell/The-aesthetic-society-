"""HTTP API for the AI Studio page (studio.html)."""
from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
import shutil
import time
import uuid
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from . import budget, jobs, media, profiles, style
from .config import settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
app = FastAPI(title="Katie AI Studio", docs_url=None, redoc_url=None)
app.add_middleware(CORSMiddleware, allow_origins=list(settings.allowed_origins), allow_methods=["*"],
                   allow_headers=["Authorization", "Content-Type"], max_age=3600)

VIDEO_EXT = {".mov", ".mp4", ".m4v", ".webm", ".mkv", ".3gp"}
AUDIO_EXT = {".mp3", ".m4a", ".aac", ".wav", ".ogg", ".flac"}
MAX_MUSIC_BYTES = 80 * 1024 * 1024
MAX_LOGO_BYTES = 10 * 1024 * 1024
_failures: dict[str, list[float]] = {}


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.on_event("startup")
def _startup() -> None:
    for d in (settings.jobs_dir, settings.music_dir, settings.brand_dir):
        d.mkdir(parents=True, exist_ok=True)
    if not settings.access_token or len(settings.access_token) < 24:
        logging.warning("ACCESS_TOKEN is missing or short — set a long random value before going live.")
    jobs.cleanup_expired()
    jobs.start_threads()


def auth(request: Request, authorization: str = Header(default="")) -> None:
    """Single access code. Ten wrong attempts from one address locks it out for 15 minutes."""
    ip = request.headers.get("fly-client-ip") or (request.client.host if request.client else "?")
    now = time.time()
    recent = [t for t in _failures.get(ip, []) if now - t < 900]
    if len(recent) >= 10:
        raise HTTPException(429, "Too many wrong access codes. Try again in 15 minutes.")
    token = authorization.removeprefix("Bearer ").strip()
    if not settings.access_token or not secrets.compare_digest(token.encode(), settings.access_token.encode()):
        _failures[ip] = recent + [now]
        raise HTTPException(401, "Wrong or missing access code.")
    _failures.pop(ip, None)


# ------------------------------------------------------------------ signed media links
def sign(job_id: str, name: str, exp: int) -> str:
    msg = f"{job_id}:{name}:{exp}".encode()
    return hmac.new(settings.signing_secret.encode(), msg, hashlib.sha256).hexdigest()[:32]


def media_url(job_id: str, name: str, ttl: int = 2 * 3600) -> str:
    exp = int(time.time()) + ttl
    return f"/media/{job_id}/{name}?exp={exp}&sig={sign(job_id, name, exp)}"


@app.get("/media/{job_id}/{name:path}")
def get_media(job_id: str, name: str, exp: int = Query(...), sig: str = Query(...), download: int = 0):
    if exp < time.time() or not hmac.compare_digest(sig, sign(job_id, name, exp)):
        raise HTTPException(403, "Link expired — reload the studio page.")
    base = jobs.job_dir(job_id).resolve()
    f = (base / name).resolve()
    if base not in f.parents or not f.is_file():
        raise HTTPException(404, "Not found")
    headers = {"Cache-Control": "private, max-age=3600"}
    filename = f"aesthetic-society-{job_id[:6]}-{f.stem}.mp4" if download else None
    return FileResponse(f, media_type="video/mp4", headers=headers, filename=filename)


# ------------------------------------------------------------------ info
@app.get("/healthz")
def health() -> dict[str, str]:
    return {"ok": "yes"}


@app.get("/api/status", dependencies=[Depends(auth)])
def status() -> dict[str, Any]:
    return {"budget": budget.status(), "profiles": profiles.all_profiles(), "music": jobs.music_tracks(),
            "limits": {"max_clips": settings.max_clips, "max_clip_seconds": settings.max_clip_seconds,
                       "max_clip_mb": settings.max_clip_bytes // 1048576, "retention_days": settings.retention_days,
                       "max_revisions": settings.max_revisions_per_job}}


# ------------------------------------------------------------------ jobs
class JobIn(BaseModel):
    profile_id: str
    instruction: str = Field(default="", max_length=2000)
    content_type: str = ""
    target_duration: float = Field(default=30, ge=5, le=600)
    music: str = "both"  # library | none | both
    declaration: bool = False


def public(job: dict[str, Any]) -> dict[str, Any]:
    j = {k: v for k, v in job.items() if k not in ("clips",)}
    j["clips"] = [{k: c.get(k) for k in ("id", "name", "size", "received", "info", "status")} for c in job["clips"]]
    for v in j["versions"]:
        v["draft_url"] = media_url(job["id"], f"drafts/v{v['version']}.mp4") if (jobs.job_dir(job["id"]) / "drafts" / f"v{v['version']}.mp4").exists() else ""
    j["final_urls"] = {k: {"play": media_url(job["id"], f"final/{name}"), "download": media_url(job["id"], f"final/{name}") + "&download=1"}
                       for k, name in job.get("final", {}).items()}
    j["blocking_flags"] = jobs.blocking_flags(job)
    return j


@app.post("/api/jobs", dependencies=[Depends(auth)])
def create_job(body: JobIn) -> dict[str, Any]:
    try:
        prof = profiles.load(body.profile_id)
    except (KeyError, FileNotFoundError):
        raise HTTPException(404, "Unknown profile.")
    if not prof.get("enabled"):
        raise HTTPException(400, prof.get("disabled_reason") or "This profile isn't available yet.")
    if not body.declaration:
        raise HTTPException(400, "Please confirm the footage contains no patients, patient-identifiable information or clinical treatment.")
    if body.content_type and body.content_type not in prof["content_types"]:
        raise HTTPException(400, "Unknown content type for this profile.")
    if body.music not in ("library", "none", "both"):
        raise HTTPException(400, "Music must be library, none or both.")
    try:
        budget.count_job_today()
    except budget.BudgetExceeded as e:
        raise HTTPException(429, str(e))
    job = jobs.create(body.profile_id, body.model_dump(exclude={"profile_id"}))
    return public(job)


@app.get("/api/jobs", dependencies=[Depends(auth)])
def list_jobs() -> list[dict[str, Any]]:
    return jobs.list_jobs()


def _job(job_id: str) -> dict[str, Any]:
    try:
        return jobs.load(job_id)
    except KeyError:
        raise HTTPException(404, "This video no longer exists (it may have been deleted automatically).")


@app.get("/api/jobs/{job_id}", dependencies=[Depends(auth)])
def get_job(job_id: str) -> dict[str, Any]:
    return public(_job(job_id))


@app.delete("/api/jobs/{job_id}", dependencies=[Depends(auth)])
def delete_job(job_id: str) -> dict[str, str]:
    _job(job_id)
    jobs.delete(job_id)
    return {"deleted": job_id}


class ClipIn(BaseModel):
    name: str = Field(max_length=200)
    size: int = Field(gt=0)


@app.post("/api/jobs/{job_id}/clips", dependencies=[Depends(auth)])
def add_clip(job_id: str, body: ClipIn) -> dict[str, Any]:
    ext = Path(body.name).suffix.lower() or ".mov"  # iPhone sometimes sends no extension
    if ext not in VIDEO_EXT:
        raise HTTPException(400, f"{body.name}: unsupported file type. Use MOV or MP4 from your iPhone.")
    if body.size > settings.max_clip_bytes:
        raise HTTPException(400, f"{body.name} is larger than {settings.max_clip_bytes // 1048576} MB.")
    with jobs._lock:
        job = _job(job_id)
        if job["status"] != "uploading":
            raise HTTPException(409, "Clips can only be added before editing starts.")
        if len(job["clips"]) >= settings.max_clips:
            raise HTTPException(400, f"Up to {settings.max_clips} clips per video.")
        clip = {"id": f"c{len(job['clips']) + 1}", "name": body.name, "size": body.size, "received": 0,
                "file": f"{uuid.uuid4().hex[:8]}{ext}", "status": "uploading", "info": None}
        job["clips"].append(clip)
        jobs.save(job)
    return clip


@app.put("/api/jobs/{job_id}/clips/{clip_id}", dependencies=[Depends(auth)])
async def upload_chunk(job_id: str, clip_id: str, request: Request, offset: int = Query(..., ge=0)) -> dict[str, Any]:
    """Resumable upload: send the file in chunks; if a chunk fails, ask for `received` and continue from there."""
    job = _job(job_id)
    clip = next((c for c in job["clips"] if c["id"] == clip_id), None)
    if not clip:
        raise HTTPException(404, "Unknown clip.")
    if clip["status"] != "uploading":
        return clip
    if offset != clip["received"]:
        raise HTTPException(409, detail={"received": clip["received"]})
    path = jobs.job_dir(job_id) / "clips" / clip["file"]
    path.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with open(path, "ab") as fh:
        fh.seek(offset)
        fh.truncate()
        async for chunk in request.stream():
            n += len(chunk)
            if offset + n > clip["size"]:
                raise HTTPException(400, "More data than the declared file size.")
            fh.write(chunk)
    with jobs._lock:
        job = jobs.load(job_id)
        clip = next(c for c in job["clips"] if c["id"] == clip_id)
        clip["received"] = offset + n
        if clip["received"] >= clip["size"]:
            try:
                info = media.probe(path)
            except media.MediaError as e:
                clip["status"] = "error"
                jobs.save(job)
                raise HTTPException(400, f"{clip['name']}: couldn't read this video ({str(e).splitlines()[0]}).")
            if info["duration"] > settings.max_clip_seconds:
                clip["status"] = "error"
                jobs.save(job)
                raise HTTPException(400, f"{clip['name']} is {info['duration']:.0f}s — the limit is {settings.max_clip_seconds:.0f}s per clip.")
            clip.update(info=info, status="ready")
        jobs.save(job)
    return clip


@app.delete("/api/jobs/{job_id}/clips/{clip_id}", dependencies=[Depends(auth)])
def remove_clip(job_id: str, clip_id: str) -> dict[str, Any]:
    with jobs._lock:
        job = _job(job_id)
        if job["status"] != "uploading":
            raise HTTPException(409, "Editing has started; create a new video to change clips.")
        clip = next((c for c in job["clips"] if c["id"] == clip_id), None)
        if clip:
            (jobs.job_dir(job_id) / "clips" / clip["file"]).unlink(missing_ok=True)
            job["clips"].remove(clip)
            jobs.save(job)
    return public(job)


@app.post("/api/jobs/{job_id}/start", dependencies=[Depends(auth)])
def start(job_id: str) -> dict[str, Any]:
    with jobs._lock:
        job = _job(job_id)
        if not job["clips"] or any(c["status"] != "ready" for c in job["clips"]):
            raise HTTPException(400, "Upload at least one clip and wait for every upload to finish.")
        if job["status"] != "uploading":
            raise HTTPException(409, "Already started.")
        job.update(status="queued", stage="Queued", progress=0.01)
        jobs.save(job)
    jobs.enqueue(job_id, "start")
    return public(job)


class ReviseIn(BaseModel):
    request: str = Field(min_length=2, max_length=2000)


@app.post("/api/jobs/{job_id}/revise", dependencies=[Depends(auth)])
def revise(job_id: str, body: ReviseIn) -> dict[str, Any]:
    with jobs._lock:
        job = _job(job_id)
        if job["status"] != "review":
            raise HTTPException(409, "A draft must be ready before requesting changes.")
        if len(job["versions"]) > settings.max_revisions_per_job:
            raise HTTPException(429, f"Revision limit reached ({settings.max_revisions_per_job}). Start a new video.")
        job.update(status="queued", stage="Queued", progress=0.01)
        jobs.save(job)
    jobs.enqueue(job_id, "revise", request=body.request)
    return public(job)


class SelectIn(BaseModel):
    version: int


@app.post("/api/jobs/{job_id}/select", dependencies=[Depends(auth)])
def select_version(job_id: str, body: SelectIn) -> dict[str, Any]:
    with jobs._lock:
        job = _job(job_id)
        if job["status"] != "review" or not (0 <= body.version < len(job["versions"])):
            raise HTTPException(400, "Can't switch to that version.")
        job["current"] = body.version
        jobs.save(job)
    return public(job)


class OverrideIn(BaseModel):
    index: int
    confirmation: str = Field(min_length=10, max_length=500)


@app.post("/api/jobs/{job_id}/override", dependencies=[Depends(auth)])
def override(job_id: str, body: OverrideIn) -> dict[str, Any]:
    """Record a person's explicit confirmation that a blocked flag is a false alarm (kept with the job)."""
    with jobs._lock:
        job = _job(job_id)
        job.setdefault("overrides", []).append({"version": job["current"], "index": body.index,
                                                "confirmation": body.confirmation, "at": time.time()})
        jobs.save(job)
    return public(job)


class ApproveIn(BaseModel):
    outputs: list[str] = Field(default_factory=lambda: ["music", "nomusic"])


@app.post("/api/jobs/{job_id}/approve", dependencies=[Depends(auth)])
def approve(job_id: str, body: ApproveIn) -> dict[str, Any]:
    with jobs._lock:
        job = _job(job_id)
        if job["status"] != "review":
            raise HTTPException(409, "There's no draft waiting for approval.")
        if jobs.blocking_flags(job):
            raise HTTPException(400, "Resolve the blocked compliance flags first.")
        outputs = [o for o in body.outputs if o in ("music", "nomusic")] or ["nomusic"]
        job.update(status="queued", stage="Queued for export", progress=0.01, approved_version=job["current"])
        jobs.save(job)
    jobs.enqueue(job_id, "final", outputs=outputs)
    return public(job)


# ------------------------------------------------------------------ music library (licensed tracks only)
@app.post("/api/music", dependencies=[Depends(auth)])
async def add_music(file: UploadFile = File(...), title: str = Form(...), mood: str = Form(""),
                    licence: str = Form(...), licence_confirmed: bool = Form(False)) -> list[dict[str, Any]]:
    if not licence_confirmed:
        raise HTTPException(400, "Please confirm you hold a commercial licence for this track.")
    ext = Path(file.filename or "").suffix.lower()
    if ext not in AUDIO_EXT:
        raise HTTPException(400, "Use an MP3, M4A, WAV, OGG or FLAC file.")
    settings.music_dir.mkdir(parents=True, exist_ok=True)
    tid = f"m{uuid.uuid4().hex[:6]}"
    dst = settings.music_dir / f"{tid}{ext}"
    with open(dst, "wb") as fh:
        shutil.copyfileobj(file.file, fh)
    if dst.stat().st_size > MAX_MUSIC_BYTES:
        dst.unlink(missing_ok=True)
        raise HTTPException(400, "That track is larger than 80 MB.")
    try:
        dur = float(media.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(dst)]).stdout.strip() or 0)
    except (media.MediaError, ValueError):
        dst.unlink(missing_ok=True)
        raise HTTPException(400, "Couldn't read that audio file.")
    tracks = jobs.music_tracks()
    tracks.append({"id": tid, "title": title[:120], "mood": mood[:200], "licence": licence[:200], "file": dst.name,
                   "duration": round(dur, 1), "added": time.time()})
    jobs.save_music(tracks)
    return tracks


@app.delete("/api/music/{track_id}", dependencies=[Depends(auth)])
def delete_music(track_id: str) -> list[dict[str, Any]]:
    tracks = jobs.music_tracks()
    for t in [t for t in tracks if t["id"] == track_id]:
        (settings.music_dir / t["file"]).unlink(missing_ok=True)
    tracks = [t for t in tracks if t["id"] != track_id]
    jobs.save_music(tracks)
    return tracks


# ------------------------------------------------------------------ brand assets
@app.post("/api/brand/{profile_id}/logo", dependencies=[Depends(auth)])
async def upload_logo(profile_id: str, file: UploadFile = File(...)) -> dict[str, Any]:
    try:
        profiles.load(profile_id)
    except (KeyError, FileNotFoundError):
        raise HTTPException(404, "Unknown profile.")
    if Path(file.filename or "").suffix.lower() != ".png":
        raise HTTPException(400, "Upload the official logo as a PNG (transparent background works best).")
    d = settings.brand_dir / profile_id
    d.mkdir(parents=True, exist_ok=True)
    data = file.file.read(MAX_LOGO_BYTES + 1)
    if len(data) > MAX_LOGO_BYTES or not data.startswith(b"\x89PNG"):
        raise HTTPException(400, "The logo must be a PNG under 10 MB.")
    (d / "logo.png").write_bytes(data)
    return {"has_logo": True}


@app.delete("/api/brand/{profile_id}/logo", dependencies=[Depends(auth)])
def delete_logo(profile_id: str) -> dict[str, Any]:
    p = profiles.logo_path(profile_id)
    if p:
        p.unlink()
    return {"has_logo": False}


# ------------------------------------------------------------------ style memory (per profile)
class NoteIn(BaseModel):
    text: str = Field(min_length=3, max_length=240)


def _profile_or_404(profile_id: str) -> None:
    try:
        profiles.load(profile_id)
    except (KeyError, FileNotFoundError):
        raise HTTPException(404, "Unknown profile.")


@app.get("/api/style/{profile_id}", dependencies=[Depends(auth)])
def get_style(profile_id: str) -> dict[str, Any]:
    _profile_or_404(profile_id)
    return style.load(profile_id)


@app.post("/api/style/{profile_id}", dependencies=[Depends(auth)])
def add_style_note(profile_id: str, body: NoteIn) -> dict[str, Any]:
    _profile_or_404(profile_id)
    return style.add_note(profile_id, body.text, source="you")


@app.delete("/api/style/{profile_id}/{note_id}", dependencies=[Depends(auth)])
def delete_style_note(profile_id: str, note_id: str) -> dict[str, Any]:
    _profile_or_404(profile_id)
    return style.delete_note(profile_id, note_id)
