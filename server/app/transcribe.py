"""Speech-to-text with word timings, plus transcript analysis (fillers, retakes, utterances).

Transcription runs locally with faster-whisper, so there is no per-minute fee and audio
never leaves the server. TRANSCRIBER=fixture reads `<clip name>.json` from
DATA_DIR/fixtures (used by the test suite); TRANSCRIBER=none skips speech entirely.
"""
from __future__ import annotations

import difflib
import json
import re
import threading
from pathlib import Path
from typing import Any

from .config import settings

FILLERS = {"um", "umm", "uh", "uhh", "erm", "er", "ah", "hmm", "mm"}
_model = None
_model_lock = threading.Lock()


def _whisper():
    global _model
    with _model_lock:
        if _model is None:
            from faster_whisper import WhisperModel  # imported lazily: heavy

            _model = WhisperModel(settings.whisper_model, device="cpu", compute_type="int8")
        return _model


def transcribe(wav: Path, original_name: str) -> list[dict[str, Any]]:
    """Return words: [{"w", "start", "end", "p"}] in clip seconds."""
    mode = settings.transcriber
    if mode == "none":
        return []
    if mode == "fixture":
        f = settings.data_dir / "fixtures" / f"{original_name}.json"
        return json.loads(f.read_text()) if f.exists() else []
    segments, _info = _whisper().transcribe(
        str(wav), language="en", word_timestamps=True, vad_filter=True,
        initial_prompt="The Aesthetic Society, aesthetics education, Nurse Katie, Nurse Claire, dermal filler, skin booster, mentorship.",
    )
    words = []
    for seg in segments:
        for w in seg.words or []:
            text = w.word.strip()
            if text:
                words.append({"w": text, "start": round(w.start, 3), "end": round(w.end, 3), "p": round(w.probability, 3)})
    return words


def norm(word: str) -> str:
    return re.sub(r"[^a-z0-9'£]", "", word.lower())


def utterances(words: list[dict[str, Any]], gap: float = 0.7) -> list[dict[str, Any]]:
    """Group words into sentence-like utterances; mark fillers and likely retakes."""
    out: list[dict[str, Any]] = []
    cur: list[dict[str, Any]] = []

    def flush():
        if not cur:
            return
        text = " ".join(w["w"] for w in cur)
        content = [w for w in cur if norm(w["w"]) not in FILLERS]
        out.append({
            "start": cur[0]["start"], "end": cur[-1]["end"], "text": text,
            "fillers": len(cur) - len(content),
            "low_confidence": sum(1 for w in cur if w.get("p", 1) < 0.5),
        })
        cur.clear()

    for i, w in enumerate(words):
        if cur and w["start"] - cur[-1]["end"] > gap:
            flush()
        cur.append(w)
        if re.search(r"[.!?]$", w["w"]):
            flush()
    flush()

    # Retakes: a later utterance that substantially repeats an earlier one means the
    # speaker restarted — the later take is usually the clean one.
    for i, u in enumerate(out):
        a = " ".join(norm(x) for x in u["text"].split() if norm(x) not in FILLERS)
        for j in range(i + 1, min(i + 6, len(out))):
            b = " ".join(norm(x) for x in out[j]["text"].split() if norm(x) not in FILLERS)
            if not a or not b:
                continue
            head = len(a.split()) >= 3 and a.split()[:3] == b.split()[:3]
            if head or difflib.SequenceMatcher(None, a, b).ratio() > 0.72:
                u["likely_retake_of_later"] = j
                break
    for i, u in enumerate(out):
        u["id"] = i
    return out
