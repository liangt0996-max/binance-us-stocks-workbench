"""Lightweight in-memory async job runner for Muse proxy-safe slow endpoints.

Allows any slow LLM / external-HTTP endpoint to return `{"job_id": ..., "status": "running"}`
in <5ms while executing in the background event loop, avoiding 10-20s reverse-proxy timeouts.
"""
from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

_JOBS: dict[str, dict[str, Any]] = {}
_MAX_JOBS = 64


def _prune_jobs() -> None:
    if len(_JOBS) <= _MAX_JOBS:
        return
    ordered = sorted(_JOBS.items(), key=lambda kv: float(kv[1].get("created_at") or 0.0))
    for jid, _ in ordered[:-_MAX_JOBS]:
        _JOBS.pop(jid, None)


def start_job(
    kind: str,
    coro_factory: Callable[[], Awaitable[Any]],
    *,
    stage: str = "任务执行中...",
) -> dict[str, Any]:
    """Schedule an async coroutine as a tracked background job and return its initial descriptor."""
    _prune_jobs()
    job_id = f"{kind}_{uuid.uuid4().hex[:10]}"
    now = time.time()
    rec: dict[str, Any] = {
        "job_id": job_id,
        "kind": kind,
        "status": "running",
        "stage": stage,
        "created_at": now,
        "finished_at": None,
        "elapsed_ms": 0,
        "result": None,
        "error": None,
    }
    _JOBS[job_id] = rec

    async def _runner() -> None:
        t0 = time.perf_counter()
        try:
            res = await coro_factory()
            rec["result"] = res
            rec["status"] = "done"
            rec["stage"] = "完成"
        except Exception as exc:
            rec["status"] = "error"
            rec["error"] = str(exc) or type(exc).__name__
            rec["stage"] = "执行失败"
        finally:
            rec["finished_at"] = time.time()
            rec["elapsed_ms"] = int((time.perf_counter() - t0) * 1000)

    asyncio.create_task(_runner())
    return {
        "job_id": job_id,
        "kind": kind,
        "status": "running",
        "stage": stage,
    }


def get_job(job_id: str) -> dict[str, Any] | None:
    rec = _JOBS.get(job_id)
    return dict(rec) if rec is not None else None
