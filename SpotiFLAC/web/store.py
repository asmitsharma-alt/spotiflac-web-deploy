from __future__ import annotations

import json
import os
import sqlite3
import threading
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


class JobStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, check_same_thread=False, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def _init(self) -> None:
        with self._lock, closing(self._connect()) as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    token_hash TEXT NOT NULL,
                    status TEXT NOT NULL,
                    url TEXT NOT NULL,
                    ip TEXT NOT NULL,
                    client_session_id TEXT NOT NULL,
                    collection_name TEXT NOT NULL DEFAULT '',
                    source_type TEXT NOT NULL DEFAULT '',
                    total_tracks INTEGER NOT NULL DEFAULT 0,
                    completed INTEGER NOT NULL DEFAULT 0,
                    failed INTEGER NOT NULL DEFAULT 0,
                    skipped INTEGER NOT NULL DEFAULT 0,
                    error TEXT NOT NULL DEFAULT '',
                    options_json TEXT NOT NULL DEFAULT '{}',
                    tracks_json TEXT NOT NULL DEFAULT '[]',
                    info_json TEXT NOT NULL DEFAULT '{}',
                    progress_json TEXT NOT NULL DEFAULT '{}',
                    zip_path TEXT NOT NULL DEFAULT '',
                    files_deleted INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS events (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(job_id) REFERENCES jobs(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_jobs_ip_created ON jobs(ip, created_at);
                CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);
                CREATE INDEX IF NOT EXISTS idx_events_job_id ON events(job_id, event_id);
                """
            )

    def create_job(self, job: dict[str, Any]) -> None:
        with self._lock, closing(self._connect()) as conn:
            conn.execute(
                """
                INSERT INTO jobs (
                    id, token_hash, status, url, ip, client_session_id,
                    collection_name, source_type, total_tracks, options_json,
                    tracks_json, info_json, created_at, updated_at, expires_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job["id"],
                    job["token_hash"],
                    job["status"],
                    job["url"],
                    job["ip"],
                    job.get("client_session_id", ""),
                    job.get("collection_name", ""),
                    job.get("source_type", ""),
                    job.get("total_tracks", 0),
                    json.dumps(job.get("options", {})),
                    json.dumps(job.get("tracks", [])),
                    json.dumps(job.get("info", {})),
                    job["created_at"],
                    job["updated_at"],
                    job["expires_at"],
                ),
            )

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self._lock, closing(self._connect()) as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return self._row_to_job(row) if row else None

    def _row_to_job(self, row: sqlite3.Row) -> dict[str, Any]:
        data = dict(row)
        for key in ("options_json", "tracks_json", "info_json", "progress_json"):
            out_key = key.removesuffix("_json")
            try:
                data[out_key] = json.loads(data.get(key) or ("[]" if key == "tracks_json" else "{}"))
            except json.JSONDecodeError:
                data[out_key] = [] if key == "tracks_json" else {}
        return data

    def update_job(self, job_id: str, **fields: Any) -> None:
        if not fields:
            return
        fields["updated_at"] = iso(utc_now())
        json_fields = {"options", "tracks", "info", "progress"}
        assignments = []
        values = []
        for key, value in fields.items():
            db_key = f"{key}_json" if key in json_fields else key
            assignments.append(f"{db_key} = ?")
            values.append(json.dumps(value) if key in json_fields else value)
        values.append(job_id)
        with self._lock, closing(self._connect()) as conn:
            conn.execute(f"UPDATE jobs SET {', '.join(assignments)} WHERE id = ?", values)

    def add_event(self, job_id: str, event_type: str, payload: dict[str, Any]) -> None:
        with self._lock, closing(self._connect()) as conn:
            conn.execute(
                "INSERT INTO events (job_id, event_type, payload_json, created_at) VALUES (?, ?, ?, ?)",
                (job_id, event_type, json.dumps(payload), iso(utc_now())),
            )

    def events_since(self, job_id: str, after_id: int) -> list[dict[str, Any]]:
        with self._lock, closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT * FROM events WHERE job_id = ? AND event_id > ? ORDER BY event_id ASC LIMIT 100",
                (job_id, after_id),
            ).fetchall()
        events = []
        for row in rows:
            payload: dict[str, Any]
            try:
                payload = json.loads(row["payload_json"])
            except json.JSONDecodeError:
                payload = {}
            events.append(
                {
                    "event_id": row["event_id"],
                    "event_type": row["event_type"],
                    "payload": payload,
                    "created_at": row["created_at"],
                }
            )
        return events

    def count_active_by_ip(self, ip: str) -> int:
        with self._lock, closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS count FROM jobs WHERE ip = ? AND status IN ('queued', 'running')",
                (ip,),
            ).fetchone()
        return int(row["count"] if row else 0)

    def count_created_today_by_ip(self, ip: str) -> int:
        today = utc_now().date().isoformat()
        with self._lock, closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS count FROM jobs WHERE ip = ? AND substr(created_at, 1, 10) = ?",
                (ip, today),
            ).fetchone()
        return int(row["count"] if row else 0)

    def expired_jobs(self, now: datetime | None = None) -> list[dict[str, Any]]:
        now_iso = iso(now or utc_now())
        with self._lock, closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT * FROM jobs WHERE files_deleted = 0 AND expires_at <= ?",
                (now_iso,),
            ).fetchall()
        return [self._row_to_job(row) for row in rows]

    def mark_stale_running_failed(self) -> None:
        with self._lock, closing(self._connect()) as conn:
            conn.execute(
                "UPDATE jobs SET status = 'failed', error = 'Server restarted before job finished', updated_at = ? WHERE status IN ('queued', 'running')",
                (iso(utc_now()),),
            )

    def list_job_files(self, job: dict[str, Any]) -> list[dict[str, Any]]:
        zip_path = job.get("zip_path") or ""
        if not zip_path or job.get("files_deleted"):
            return []
        path = Path(zip_path)
        if not path.exists():
            return []
        return [{"name": path.name, "size_bytes": path.stat().st_size}]

    def zip_size(self, job: dict[str, Any]) -> int:
        zip_path = job.get("zip_path") or ""
        if not zip_path or job.get("files_deleted"):
            return 0
        try:
            return os.path.getsize(zip_path)
        except OSError:
            return 0
