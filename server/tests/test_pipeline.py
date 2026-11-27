"""End-to-end test of the AI Studio pipeline, without network access or AI spend.

Generates synthetic clips with FFmpeg, injects fixture transcripts (TRANSCRIBER=fixture),
uses the heuristic planner for the full HTTP flow, and checks the Claude planner's request
and response handling with a fake client.

Run:  cd server && python -m pytest -q tests
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

TMP = Path(tempfile.mkdtemp(prefix="studio-test-"))
os.environ.update({
    "DATA_DIR": str(TMP / "data"), "ACCESS_TOKEN": "test-token-0123456789abcdefghij", "PLANNER": "heuristic",
    "TRANSCRIBER": "fixture", "X264_PRESET": "ultrafast", "MONTHLY_BUDGET_USD": "5", "JOB_BUDGET_USD": "1",
})
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from app import budget, main, planner, profiles  # noqa: E402
from app.plan import EditPlan  # noqa: E402

AUTH = {"Authorization": "Bearer test-token-0123456789abcdefghij"}


def ff(*args: str) -> None:
    subprocess.run(["ffmpeg", "-y", "-v", "error", *args], check=True)


def probe(path: Path) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def make_media() -> dict[str, Path]:
    m = TMP / "media"
    m.mkdir(parents=True)
    # vertical talking-head stand-in with "speech" (tone) — 12 s
    ff("-f", "lavfi", "-i", "testsrc2=size=720x1280:rate=30:duration=12", "-f", "lavfi", "-i", "sine=f=220:duration=12",
       "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-metadata", "location=+51.5072-000.1276/",
       "-metadata", "com.apple.quicktime.location.ISO6709=+51.5072-000.1276/", str(m / "IMG_0001.MOV"))
    # landscape clip tagged as HLG HDR (like iPhone footage), no audio — 6 s
    ff("-f", "lavfi", "-i", "smptebars=size=1280x720:rate=30:duration=6", "-c:v", "libx264", "-pix_fmt", "yuv420p10le",
       "-color_primaries", "bt2020", "-color_trc", "arib-std-b67", "-colorspace", "bt2020nc", str(m / "IMG_0002.MOV"))
    ff("-f", "lavfi", "-i", "sine=f=330:duration=20", "-c:a", "libmp3lame", "-b:a", "128k", str(m / "track.mp3"))
    ff("-f", "lavfi", "-i", "color=c=0xC8A96A:s=400x120,format=rgba", "-frames:v", "1", str(m / "logo.png"))
    return {"a": m / "IMG_0001.MOV", "b": m / "IMG_0002.MOV", "music": m / "track.mp3", "logo": m / "logo.png"}


def words(spec: list[tuple[str, float, float]]) -> list[dict]:
    return [{"w": w, "start": s, "end": e, "p": 0.95} for w, s, e in spec]


def write_fixtures() -> None:
    fx = Path(os.environ["DATA_DIR"]) / "fixtures"
    fx.mkdir(parents=True)
    spec = [
        # take 1 (abandoned) …
        ("Education", 0.5, 1.0), ("that", 1.05, 1.2), ("goes", 1.25, 1.5), ("um", 1.6, 1.9), ("sorry.", 2.0, 2.4),
        # … take 2 (clean), with a filler and a long pause inside
        ("Education", 3.0, 3.5), ("that", 3.55, 3.7), ("goes", 3.75, 4.0), ("beyond", 4.05, 4.4), ("the", 4.45, 4.55),
        ("injection.", 4.6, 5.2), ("Erm", 5.5, 5.8), ("we", 7.6, 7.8), ("teach", 7.85, 8.1), ("anatomy", 8.15, 8.7),
        ("and", 8.75, 8.9), ("consultation.", 8.95, 9.8),
    ]
    (fx / "IMG_0001.MOV.json").write_text(json.dumps(words(spec)))


def upload(client: TestClient, job_id: str, path: Path) -> dict:
    data = path.read_bytes()
    clip = client.post(f"/api/jobs/{job_id}/clips", json={"name": path.name, "size": len(data)}, headers=AUTH).json()
    half = len(data) // 2
    r = client.put(f"/api/jobs/{job_id}/clips/{clip['id']}?offset=0", content=data[:half], headers=AUTH)
    assert r.status_code == 200, r.text
    # resuming from the wrong offset is refused with the server's position
    r = client.put(f"/api/jobs/{job_id}/clips/{clip['id']}?offset=5", content=b"x", headers=AUTH)
    assert r.status_code == 409 and r.json()["detail"]["received"] == half
    r = client.put(f"/api/jobs/{job_id}/clips/{clip['id']}?offset={half}", content=data[half:], headers=AUTH)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "ready"
    return r.json()


def wait(client: TestClient, job_id: str, statuses: set[str], timeout: float = 240) -> dict:
    end = time.time() + timeout
    while time.time() < end:
        j = client.get(f"/api/jobs/{job_id}", headers=AUTH).json()
        if j["status"] in statuses:
            return j
        if j["status"] == "failed":
            raise AssertionError(j["error"])
        time.sleep(0.5)
    raise AssertionError(f"timed out waiting for {statuses}: {j['status']} {j['stage']}")


def test_full_flow() -> None:
    media = make_media()
    write_fixtures()
    with TestClient(main.app) as client:
        assert client.get("/api/status").status_code == 401
        st = client.get("/api/status", headers=AUTH).json()
        ids = {p["id"]: p for p in st["profiles"]}
        assert ids["the_aesthetic_society"]["enabled"] and not ids["nurse_katie_injectables"]["enabled"]

        # brand logo + licensed music
        assert client.post("/api/brand/the_aesthetic_society/logo", files={"file": ("logo.png", media["logo"].read_bytes(), "image/png")}, headers=AUTH).status_code == 200
        r = client.post("/api/music", data={"title": "Warm piano", "mood": "warm piano, calm", "licence": "Test licence", "licence_confirmed": "true"},
                        files={"file": ("track.mp3", media["music"].read_bytes(), "audio/mpeg")}, headers=AUTH)
        assert r.status_code == 200, r.text

        # declaration is mandatory; disabled profile refused
        body = {"profile_id": "the_aesthetic_society", "instruction": "30-second luxury educational Reel", "content_type": "educational_talking_head",
                "target_duration": 30, "music": "both"}
        assert client.post("/api/jobs", json=body, headers=AUTH).status_code == 400
        assert client.post("/api/jobs", json={**body, "profile_id": "nurse_katie_injectables", "declaration": True}, headers=AUTH).status_code == 400
        job = client.post("/api/jobs", json={**body, "declaration": True}, headers=AUTH).json()

        a = upload(client, job["id"], media["a"])
        b = upload(client, job["id"], media["b"])
        assert a["info"]["orientation"] == "vertical" and b["info"]["hdr"] and not b["info"]["has_audio"]
        client.post(f"/api/jobs/{job['id']}/start", headers=AUTH)
        j = wait(client, job["id"], {"review"})

        v0 = j["versions"][0]
        cuts = v0["cuts"]
        # the abandoned first take (retake) is gone; the clean take starts near 3.0 s
        assert all(c["src_start"] >= 2.8 for c in cuts if c["clip_id"] == "c1"), cuts
        # the 1.8 s pause after "Erm" was removed: clip 1 is split into two pieces
        c1 = [c for c in cuts if c["clip_id"] == "c1"]
        assert len(c1) == 2 and c1[0]["src_end"] < 5.6 and c1[1]["src_start"] > 7.3, c1
        assert "Erm" not in v0["captions_preview"] and "injection." in v0["captions_preview"]

        draft = Path(os.environ["DATA_DIR"]) / "jobs" / job["id"] / "drafts" / "v0.mp4"
        info = probe(draft)
        vs = next(s for s in info["streams"] if s["codec_type"] == "video")
        assert (vs["width"], vs["height"]) == (540, 960)
        assert abs(float(info["format"]["duration"]) - v0["duration"]) < 0.3

        # signed media link works, tampered link doesn't; range requests supported (iPhone Safari needs them)
        url = v0["draft_url"]
        assert client.get(url, headers={"Range": "bytes=0-99"}).status_code == 206
        assert client.get(url.replace("sig=", "sig=0")).status_code == 403

        # revision creates v1
        client.post(f"/api/jobs/{job['id']}/revise", json={"request": "Make it warmer and add a title"}, headers=AUTH)
        j = wait(client, job["id"], {"review"})
        assert len(j["versions"]) == 2 and j["current"] == 1

        # approve -> both exports
        client.post(f"/api/jobs/{job['id']}/approve", json={"outputs": ["music", "nomusic"]}, headers=AUTH)
        j = wait(client, job["id"], {"done"}, timeout=400)
        assert set(j["final"]) == {"music", "nomusic"}
        fin = Path(os.environ["DATA_DIR"]) / "jobs" / job["id"] / "final"
        for name in j["final"].values():
            info = probe(fin / name)
            vs = next(s for s in info["streams"] if s["codec_type"] == "video")
            assert (vs["width"], vs["height"], vs["codec_name"], vs["pix_fmt"]) == (1080, 1920, "h264", "yuv420p")
        # no GPS / device metadata in exports
        for name in j["final"].values():
            tags = json.dumps(probe(fin / name).get("format", {}).get("tags", {})).lower()
            assert "location" not in tags and "51.5072" not in tags, tags
        # originals deleted after export
        assert not (Path(os.environ["DATA_DIR"]) / "jobs" / job["id"] / "clips").exists()

        # loudness of the music-free master is close to the -14 LUFS platform target
        out = subprocess.run(["ffmpeg", "-i", str(fin / j["final"]["nomusic"]), "-af", "ebur128", "-f", "null", "-"],
                             capture_output=True, text=True).stderr
        lufs = float(out.rsplit("I:", 1)[1].split("LUFS")[0])
        assert -17.5 < lufs < -11.5, lufs

        assert client.delete(f"/api/jobs/{job['id']}", headers=AUTH).status_code == 200
        assert client.get(f"/api/jobs/{job['id']}", headers=AUTH).status_code == 404


class FakeStream:
    def __init__(self, msg):
        self.msg = msg

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def get_final_message(self):
        return self.msg


class FakeClient:
    def __init__(self, payload: dict):
        self.calls = []
        usage = SimpleNamespace(input_tokens=12000, output_tokens=4000, cache_creation_input_tokens=0, cache_read_input_tokens=0)
        msg = SimpleNamespace(stop_reason="end_turn", usage=usage, content=[SimpleNamespace(type="text", text=json.dumps(payload))])
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=lambda **kw: (self.calls.append(kw), FakeStream(msg))[1]))


def test_claude_planner_request_and_budget(tmp_path: Path) -> None:
    prof = profiles.load("the_aesthetic_society")
    frame = tmp_path / "f.jpg"
    ff("-f", "lavfi", "-i", "color=c=gray:s=64x64", "-frames:v", "1", str(frame))
    clips = [{"id": "c1", "name": "IMG_0001.MOV", "info": {"duration": 12, "orientation": "vertical", "width": 1080, "height": 1920, "has_audio": True},
              "utterances": [{"id": 0, "start": 0.5, "end": 2.4, "text": "Education that goes um sorry.", "fillers": 1, "likely_retake_of_later": 1},
                             {"id": 1, "start": 3.0, "end": 5.2, "text": "Education that goes beyond the injection."}],
              "frames": [{"t": 6.0, "path": str(frame)}]}]
    payload = {"title": "t", "content_type": "educational_talking_head", "target_duration": 30, "rationale": "r",
               "segments": [{"clip_id": "c1", "start": 3.0, "end": 5.2, "purpose": "hook", "transition_in": "cut", "zoom": "slow_push", "note": ""}],
               "broll": [], "style_learnings": ["Prefers no on-screen titles"],
               "overlays": [{"text": "Beyond the injection", "start": 0, "end": 2.5, "role": "title", "position": "top"}],
               "captions": {"enabled": True, "emphasis_words": ["injection"], "corrections": []}, "grade": "clinical_clean",
               "framing": "auto", "music": {"mode": "none", "track_id": "", "volume": 0.16, "in_app_recommendation": "soft piano"},
               "compliance_flags": [], "questions": []}
    fake = FakeClient(payload)
    job = {"profile_id": "the_aesthetic_society", "request": {"instruction": "30-second luxury educational Reel", "content_type": "educational_talking_head", "target_duration": 30, "music": "both"}, "spent_usd": 0}
    before = budget.status()["spent_usd"]
    plan, spent = planner.plan_with_claude(job, prof, clips, [], client=fake)
    kw = fake.calls[0]
    assert kw["model"] == "claude-opus-5-5"
    assert kw["output_config"]["format"]["type"] == "json_schema" and kw["output_config"]["effort"] == "medium"
    assert kw["fallbacks"] == "default" and "server-side-fallback-2026-07-01" in kw["betas"]
    content = kw["messages"][0]["content"]
    assert any(b["type"] == "image" for b in content)
    assert any("retake" in b.get("text", "") for b in content)
    assert "Education that goes beyond the injection" in kw["system"][0]["text"]
    assert isinstance(plan, EditPlan) and plan.segments[0].start == 3.0
    assert abs(spent - (12000 * 4 + 4000 * 20) / 1e6) < 1e-9
    assert budget.status()["spent_usd"] >= round(before + spent, 2) - 0.01

    # the per-job budget blocks a call before it is made
    job["spent_usd"] = 0.99
    try:
        planner.plan_with_claude(job, prof, clips, [], client=fake)
        raise AssertionError("expected BudgetExceeded")
    except budget.BudgetExceeded:
        pass


def test_rule_flags_catch_risky_wording() -> None:
    prof = profiles.load("the_aesthetic_society")
    plan = EditPlan.model_validate({"overlays": [{"text": "Guaranteed income", "start": 0, "end": 2}]})
    flags = profiles.rule_flags(prof, plan, "our botox course is accredited")
    issues = " ".join(f.issue for f in flags)
    assert "prescription-only" in issues and "Guarantee" in issues and "Accreditation" in issues


def test_quality_features_render(tmp_path: Path) -> None:
    """B-roll cutaway, dissolve, cream flash, punch-in, slow push and the brand LUT all render, frame-accurately."""
    from app import grade, render as rnd, timeline
    from app.media import probe as mprobe

    media = TMP / "media"
    a, b = media / "IMG_0001.MOV", media / "IMG_0002.MOV"
    prof = profiles.load("the_aesthetic_society")
    ws = [{"w": w, "start": s0, "end": e0} for w, s0, e0 in [("Education", 3.0, 3.5), ("that", 3.55, 3.7), ("goes", 3.75, 4.0),
          ("beyond", 4.05, 4.4), ("the", 4.45, 4.55), ("injection.", 4.6, 5.2), ("We", 7.6, 7.8), ("teach", 7.85, 8.1),
          ("anatomy", 8.15, 8.7), ("and", 8.75, 8.9), ("consultation.", 8.95, 9.8)]]
    clips = {"c1": {"file": a, "info": mprobe(a), "duration": 12, "words": ws, "match": {"r": 1.02, "g": 1.0, "b": 0.97}},
             "c2": {"file": b, "info": mprobe(b), "duration": 6, "words": []}}
    plan = EditPlan.model_validate({
        "content_type": "promotional_reel", "grade": "society_signature",
        "segments": [{"clip_id": "c1", "start": 3.0, "end": 9.8, "purpose": "hook", "zoom": "none"},
                     {"clip_id": "c2", "start": 0.5, "end": 2.5, "purpose": "broll", "transition_in": "dissolve", "zoom": "slow_push"},
                     {"clip_id": "c1", "start": 10.0, "end": 11.5, "purpose": "cta", "transition_in": "flash", "zoom": "punch_in"}],
        "broll": [{"clip_id": "c2", "start": 3.0, "end": 5.0, "over_segment": 0, "at": 7.8}],
        "overlays": [{"text": "Beyond the injection", "start": 0, "end": 2.2, "role": "title", "position": "top"}],
    })
    style = {**prof["content_types"]["promotional_reel"]["pacing"], "fps": 30}
    pieces = timeline.build(plan, clips, style, 180)
    # the pause inside segment 0 split it, and the second half got a punch-in to hide the jump cut
    seg0 = [p for p in pieces if p.seg_index == 0]
    assert len(seg0) == 2 and [p.zoom for p in seg0] == ["none", "punch_in"]
    assert pieces[2].transition_in == "dissolve" and pieces[2].overlap_in > 0
    cuts = timeline.cutaways(plan, pieces, clips)
    assert len(cuts) == 1 and cuts[0].out_start >= 1.0
    jd = tmp_path / "job"
    (jd / "work").mkdir(parents=True)
    out = tmp_path / "q.mp4"
    rnd.render(jd, pieces, cuts, plan, prof, clips, timeline.output_words(pieces), out, quality="draft",
               caption_style=prof["content_types"]["promotional_reel"]["captions"])
    got = float(mprobe(out)["duration"])
    assert abs(got - timeline.total_duration(pieces)) < 0.1, (got, timeline.total_duration(pieces))
    assert list((jd / "work" / "luts").glob("*.cube"))


def test_lut_look_protects_skin_and_mutes_greens() -> None:
    from app import grade
    p = profiles.load("the_aesthetic_society")["grades"]["society_signature"]
    import colorsys
    skin = (0.80, 0.60, 0.50)
    r, g, b = grade.grade_rgb(*skin, p)
    h0, s0, _ = colorsys.rgb_to_hsv(*skin)
    h1, s1, _ = colorsys.rgb_to_hsv(r, g, b)
    assert abs(h1 - h0) < 0.03 and 0.85 * s0 < s1 < 1.1 * s0, (h0, s0, h1, s1)  # natural skin kept natural
    green = (0.2, 0.7, 0.25)
    _, sg0, _ = colorsys.rgb_to_hsv(*green)
    _, sg1, _ = colorsys.rgb_to_hsv(*grade.grade_rgb(*green, p))
    assert sg1 < sg0 * 0.85  # loud greens pulled back
    black = grade.grade_rgb(0, 0, 0, p)
    assert 0.02 < black[0] < 0.08 and black[0] >= black[2]  # lifted, warm (creamy) blacks
    white = grade.grade_rgb(1, 1, 1, p)
    assert white[2] < white[0] <= 1.0  # cream highlights, no hard clip to pure white


def test_style_memory_learns_on_approval() -> None:
    from app import style
    job = {"profile_id": "the_aesthetic_society", "request": {"instruction": "promo"},
           "versions": [{"version": 0, "request": "promo", "plan": {"content_type": "promotional_reel", "style_learnings": []}},
                        {"version": 1, "request": "No titles please, ever", "duration": 28,
                         "plan": {"content_type": "promotional_reel", "grade": "promo_editorial", "segments": [{"zoom": "punch_in", "transition_in": "flash"}],
                                  "style_learnings": ["Prefers no on-screen titles"]}, "cuts": [{}] * 9}]}
    style.record_approval("the_aesthetic_society", job, job["versions"][1])
    mem = style.load("the_aesthetic_society")
    assert any(n["text"] == "Prefers no on-screen titles" and n["source"] == "learned" for n in mem["notes"])
    assert mem["approved"][-1]["revisions"] == ["No titles please, ever"]
    section = style.prompt_section("the_aesthetic_society")
    assert "Prefers no on-screen titles" in section and "promotional_reel" in section
    # the other brand profile is untouched
    assert style.load("nurse_katie_injectables") == {"notes": [], "approved": []}


def test_access_code_lockout() -> None:
    with TestClient(main.app) as client:
        for _ in range(10):
            assert client.get("/api/status", headers={"Authorization": "Bearer wrong"}).status_code == 401
        assert client.get("/api/status", headers={"Authorization": "Bearer wrong"}).status_code == 429
        main._failures.clear()
        assert client.get("/api/status", headers=AUTH).status_code == 200
