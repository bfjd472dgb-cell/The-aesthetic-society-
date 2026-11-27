"""Spending guard. Every AI call is checked against the monthly and per-job budgets
*before* it is made (using a worst-case estimate) and recorded afterwards from the
real token usage. This sits on top of the hard spend limit set in the Anthropic Console."""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

from .config import settings

_lock = threading.Lock()


class BudgetExceeded(RuntimeError):
    pass


def _path() -> Path:
    return settings.data_dir / "budget.json"


def _month() -> str:
    return time.strftime("%Y-%m", time.gmtime())


def _day() -> str:
    return time.strftime("%Y-%m-%d", time.gmtime())


def _load() -> dict[str, Any]:
    p = _path()
    data = json.loads(p.read_text()) if p.exists() else {}
    if data.get("month") != _month():
        data = {"month": _month(), "spent_usd": 0.0, "calls": 0, "days": data.get("days", {})}
    return data


def _save(data: dict[str, Any]) -> None:
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1))
    tmp.replace(p)


def cost(usage: Any) -> float:
    """USD from a Messages API usage object (cache writes ~1.25x, cache reads ~0.1x input price)."""
    g = lambda k: getattr(usage, k, 0) or 0  # noqa: E731
    inp = g("input_tokens") + 1.25 * g("cache_creation_input_tokens") + 0.1 * g("cache_read_input_tokens")
    return (inp * settings.price_input_per_mtok + g("output_tokens") * settings.price_output_per_mtok) / 1e6


def worst_case(input_tokens_est: int, max_tokens: int) -> float:
    return (input_tokens_est * settings.price_input_per_mtok + max_tokens * settings.price_output_per_mtok) / 1e6


def check(estimate_usd: float, job_spent_usd: float) -> None:
    with _lock:
        data = _load()
    if data["spent_usd"] + estimate_usd > settings.monthly_budget_usd:
        raise BudgetExceeded(
            f"Monthly AI budget reached (${data['spent_usd']:.2f} of ${settings.monthly_budget_usd:.2f}). "
            "Raise MONTHLY_BUDGET_USD to continue this month.")
    if job_spent_usd + estimate_usd > settings.job_budget_usd:
        raise BudgetExceeded(
            f"This video has used ${job_spent_usd:.2f} of its ${settings.job_budget_usd:.2f} AI budget. "
            "Start a new job, or raise JOB_BUDGET_USD.")


def record(amount_usd: float) -> None:
    with _lock:
        data = _load()
        data["spent_usd"] = round(data["spent_usd"] + amount_usd, 5)
        data["calls"] += 1
        _save(data)


def count_job_today() -> None:
    with _lock:
        data = _load()
        days = {k: v for k, v in data.get("days", {}).items() if k >= _day()}
        n = days.get(_day(), 0)
        if n >= settings.max_jobs_per_day:
            raise BudgetExceeded(f"Daily limit of {settings.max_jobs_per_day} new videos reached. Try again tomorrow.")
        days[_day()] = n + 1
        data["days"] = days
        _save(data)


def status() -> dict[str, Any]:
    with _lock:
        data = _load()
    return {
        "month": data["month"], "spent_usd": round(data["spent_usd"], 2), "calls": data["calls"],
        "monthly_budget_usd": settings.monthly_budget_usd, "job_budget_usd": settings.job_budget_usd,
        "jobs_today": data.get("days", {}).get(_day(), 0), "max_jobs_per_day": settings.max_jobs_per_day,
        "model": settings.claude_model if settings.planner == "claude" else "heuristic (no AI)",
    }
