from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _csv(value: str, default: list[str]) -> list[str]:
    items = [item.strip() for item in value.split(",") if item.strip()]
    return items or default


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, str(default)))
    except ValueError:
        return default


@dataclass(frozen=True)
class WebSettings:
    data_dir: Path
    cors_origins: list[str]
    turnstile_secret_key: str
    turnstile_required: bool
    max_tracks_per_job: int
    max_active_jobs_per_ip: int
    max_jobs_per_ip_per_day: int
    job_ttl_hours: int
    worker_concurrency: int
    public_base_url: str


def get_settings() -> WebSettings:
    data_dir = Path(os.environ.get("DATA_DIR", "data/spotiflac")).resolve()
    return WebSettings(
        data_dir=data_dir,
        cors_origins=_csv(os.environ.get("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"), []),
        turnstile_secret_key=os.environ.get("TURNSTILE_SECRET_KEY", ""),
        turnstile_required=os.environ.get("TURNSTILE_REQUIRED", "false").lower() in {"1", "true", "yes"},
        max_tracks_per_job=_int_env("MAX_TRACKS_PER_JOB", 1000),
        max_active_jobs_per_ip=_int_env("MAX_ACTIVE_JOBS_PER_IP", 1),
        max_jobs_per_ip_per_day=_int_env("MAX_JOBS_PER_IP_PER_DAY", 3),
        job_ttl_hours=_int_env("JOB_TTL_HOURS", 24),
        worker_concurrency=_int_env("WORKER_CONCURRENCY", 1),
        public_base_url=os.environ.get("PUBLIC_BASE_URL", ""),
    )

