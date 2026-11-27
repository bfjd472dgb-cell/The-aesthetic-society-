"""Runtime settings, all from environment variables (see server/.env.example)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _f(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


def _i(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    data_dir: Path = field(default_factory=lambda: Path(os.environ.get("DATA_DIR", "/data")))
    # Long random string; the studio page sends it as a Bearer token.
    access_token: str = field(default_factory=lambda: os.environ.get("ACCESS_TOKEN", ""))
    # Secret used to sign short-lived media links (video players can't send headers).
    signing_secret: str = field(default_factory=lambda: os.environ.get("SIGNING_SECRET", os.environ.get("ACCESS_TOKEN", "")))
    allowed_origins: tuple[str, ...] = field(default_factory=lambda: tuple(
        o.strip() for o in os.environ.get("ALLOWED_ORIGINS", "https://bfjd472dgb-cell.github.io").split(",") if o.strip()))

    # ---- AI planner
    planner: str = field(default_factory=lambda: os.environ.get("PLANNER", "claude"))  # claude | heuristic
    claude_model: str = field(default_factory=lambda: os.environ.get("CLAUDE_MODEL", "claude-opus-5-5"))
    claude_effort: str = field(default_factory=lambda: os.environ.get("CLAUDE_EFFORT", "medium"))
    # USD per million tokens — keep in sync with the model above (Opus 5.5: $4 in / $20 out).
    price_input_per_mtok: float = field(default_factory=lambda: _f("PRICE_INPUT_PER_MTOK", 4.0))
    price_output_per_mtok: float = field(default_factory=lambda: _f("PRICE_OUTPUT_PER_MTOK", 20.0))
    planner_max_tokens: int = field(default_factory=lambda: _i("PLANNER_MAX_TOKENS", 16000))

    # ---- transcription (runs on this server: no per-minute fees)
    transcriber: str = field(default_factory=lambda: os.environ.get("TRANSCRIBER", "whisper"))  # whisper | none | fixture
    whisper_model: str = field(default_factory=lambda: os.environ.get("WHISPER_MODEL", "small.en"))

    # ---- spending and usage guards
    monthly_budget_usd: float = field(default_factory=lambda: _f("MONTHLY_BUDGET_USD", 20.0))
    job_budget_usd: float = field(default_factory=lambda: _f("JOB_BUDGET_USD", 2.0))
    max_jobs_per_day: int = field(default_factory=lambda: _i("MAX_JOBS_PER_DAY", 15))
    max_revisions_per_job: int = field(default_factory=lambda: _i("MAX_REVISIONS_PER_JOB", 8))
    max_clips: int = field(default_factory=lambda: _i("MAX_CLIPS", 10))
    max_clip_seconds: float = field(default_factory=lambda: _f("MAX_CLIP_SECONDS", 300))
    max_clip_bytes: int = field(default_factory=lambda: _i("MAX_CLIP_MB", 3000) * 1024 * 1024)
    max_output_seconds: float = field(default_factory=lambda: _f("MAX_OUTPUT_SECONDS", 180))

    # ---- privacy
    retention_days: float = field(default_factory=lambda: _f("RETENTION_DAYS", 7))

    # ---- render
    final_fps: int = field(default_factory=lambda: _i("FINAL_FPS", 30))
    final_crf: int = field(default_factory=lambda: _i("FINAL_CRF", 18))
    x264_preset: str = field(default_factory=lambda: os.environ.get("X264_PRESET", "medium"))
    fonts_dir: Path = field(default_factory=lambda: Path(os.environ.get("FONTS_DIR", str(Path(__file__).resolve().parent.parent / "fonts"))))

    @property
    def jobs_dir(self) -> Path:
        return self.data_dir / "jobs"

    @property
    def music_dir(self) -> Path:
        return self.data_dir / "music"

    @property
    def brand_dir(self) -> Path:
        return self.data_dir / "brand"


settings = Settings()
