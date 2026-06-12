from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Annotated

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse

from ..core.ffmpeg_check import check_ffmpeg
from .config import WebSettings, get_settings
from .jobs import JobService, TERMINAL_STATUSES
from .metadata import resolve_metadata, search_spotify
from .schemas import (
    CreateJobRequest,
    CreateJobResponse,
    JobStatusResponse,
    JobTrackStatus,
    MetadataRequest,
    MetadataResponse,
    SearchResponse,
    TokenPayload,
)
from .security import verify_token, verify_turnstile
from .store import JobStore


settings = get_settings()
store = JobStore(settings.data_dir / "spotiflac-web.db")
jobs = JobService(settings, store)

app = FastAPI(title="SpotiFLAC Web API", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins or ["*"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)


def client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def require_job(job_id: str) -> dict:
    job = store.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


def require_token(job: dict, token: str) -> None:
    if not verify_token(token, job["token_hash"]):
        raise HTTPException(status_code=403, detail="Invalid job token")


def _bytes_from_mb(value: object) -> int:
    try:
        return max(0, int(float(value or 0) * 1024 * 1024))
    except (TypeError, ValueError):
        return 0


def _progress_item_map(job: dict) -> dict[str, dict]:
    items = job.get("progress", {}).get("queue", [])
    result = {}
    for item in (items if isinstance(items, list) else []):
        if not isinstance(item, dict):
            continue
        for key in (item.get("id"), item.get("spotify_id")):
            if key:
                result[str(key)] = item
    return result


def _safe_track_file(job: dict, track_id: str) -> Path | None:
    if job.get("files_deleted"):
        return None
    item = _progress_item_map(job).get(track_id)
    if not item or not item.get("file_path"):
        return None
    file_path = Path(str(item["file_path"]))
    base_dir = (jobs.jobs_dir / job["id"] / "work").resolve()
    try:
        resolved = file_path.resolve()
        resolved.relative_to(base_dir)
    except (OSError, ValueError):
        return None
    return resolved if resolved.is_file() else None


def _track_status_payload(job: dict) -> list[JobTrackStatus]:
    progress_items = _progress_item_map(job)
    tracks = []
    for raw_track in job.get("tracks", []):
        if not isinstance(raw_track, dict):
            continue
        track_id = str(raw_track.get("id") or raw_track.get("external_url") or "")
        if not track_id:
            continue
        item = progress_items.get(track_id, {})
        status = str(item.get("status") or "queued")
        downloaded_bytes = _bytes_from_mb(item.get("progress"))
        total_size_bytes = _bytes_from_mb(item.get("total_size"))
        if status == "completed" and total_size_bytes == 0:
            total_size_bytes = downloaded_bytes
        percent = 0.0
        if total_size_bytes > 0:
            percent = min(100.0, round(downloaded_bytes / total_size_bytes * 100, 1))
        file_path = _safe_track_file(job, track_id)
        file_size = file_path.stat().st_size if file_path else 0
        tracks.append(
            JobTrackStatus(
                id=track_id,
                title=str(raw_track.get("title") or item.get("track_name") or "Untitled"),
                artists=str(raw_track.get("artists") or item.get("artist_name") or ""),
                album=str(raw_track.get("album") or item.get("album_name") or ""),
                status=status,
                downloaded_bytes=downloaded_bytes,
                total_size_bytes=total_size_bytes,
                progress_percent=percent,
                speed_bytes_per_second=_bytes_from_mb(item.get("speed")),
                error=str(item.get("error_message") or ""),
                file_available=file_path is not None,
                file_name=file_path.name if file_path else "",
                file_size_bytes=file_size,
            )
        )
    return tracks


def status_payload(job: dict) -> JobStatusResponse:
    zip_size = store.zip_size(job)
    files = store.list_job_files(job)
    return JobStatusResponse(
        id=job["id"],
        status=job["status"],
        url=job["url"],
        collection_name=job.get("collection_name", ""),
        total_tracks=int(job.get("total_tracks") or 0),
        completed=int(job.get("completed") or 0),
        failed=int(job.get("failed") or 0),
        skipped=int(job.get("skipped") or 0),
        error=job.get("error", ""),
        created_at=job["created_at"],
        updated_at=job["updated_at"],
        expires_at=job["expires_at"],
        zip_available=zip_size > 0,
        zip_size_bytes=zip_size,
        files_deleted=bool(job.get("files_deleted")),
        progress=job.get("progress", {}),
        files=files,
        tracks=_track_status_payload(job),
    )


@app.get("/health")
def health() -> dict:
    db_ok = True
    try:
        store.count_active_by_ip("healthcheck")
    except Exception:
        db_ok = False
    return {"status": "ok" if db_ok else "degraded", "database": db_ok, "ffmpeg": check_ffmpeg()}


@app.get("/api/config/public")
def public_config() -> dict:
    return {
        "max_tracks_per_job": settings.max_tracks_per_job,
        "max_active_jobs_per_ip": settings.max_active_jobs_per_ip,
        "max_jobs_per_ip_per_day": settings.max_jobs_per_ip_per_day,
        "job_ttl_hours": settings.job_ttl_hours,
        "turnstile_required": settings.turnstile_required or bool(settings.turnstile_secret_key),
        "providers": [
            "tidal",
            "qobuz",
            "amazon",
            "deezer",
            "apple",
            "soundcloud",
            "youtube",
            "pandora",
            "joox",
            "netease",
            "migu",
            "kuwo",
            "flacdownloader",
        ],
    }


@app.post("/api/metadata", response_model=MetadataResponse)
def metadata(payload: MetadataRequest) -> MetadataResponse:
    try:
        data = resolve_metadata(payload.url, include_featuring=payload.include_featuring)
        return MetadataResponse(
            collection_name=data["collection_name"],
            cover_url=data["cover_url"],
            source_type=data["source_type"],
            total_tracks=data["total_tracks"],
            tracks=data["tracks"],
            meta=data["info"],
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/search", response_model=SearchResponse)
def search(
    q: Annotated[str, Query(min_length=1, max_length=200)],
    type: Annotated[str | None, Query(pattern="^(track|album|artist|playlist)$")] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> SearchResponse:
    try:
        return SearchResponse(**search_spotify(q, kind=type, limit=limit))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/jobs", response_model=CreateJobResponse)
async def create_job(payload: CreateJobRequest, request: Request) -> CreateJobResponse:
    ip = client_ip(request)
    if store.count_active_by_ip(ip) >= settings.max_active_jobs_per_ip:
        raise HTTPException(status_code=429, detail="You already have an active job")
    if store.count_created_today_by_ip(ip) >= settings.max_jobs_per_ip_per_day:
        raise HTTPException(status_code=429, detail="Daily job limit reached")
    captcha_ok = await verify_turnstile(settings.turnstile_secret_key, payload.captcha_token, ip)
    if (settings.turnstile_required or settings.turnstile_secret_key) and not captcha_ok:
        raise HTTPException(status_code=403, detail="CAPTCHA verification failed")

    try:
        job, token = jobs.create_job(
            url=payload.url,
            options=payload.options,
            selected_track_ids=payload.selected_track_ids,
            ip=ip,
            client_session_id=payload.client_session_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return CreateJobResponse(job_id=job["id"], job_token=token, status=job["status"], total_tracks=job["total_tracks"])


@app.get("/api/jobs/{job_id}", response_model=JobStatusResponse)
def get_job(job_id: str, token: str) -> JobStatusResponse:
    job = require_job(job_id)
    require_token(job, token)
    return status_payload(job)


@app.get("/api/jobs/{job_id}/events")
async def job_events(job_id: str, token: str) -> StreamingResponse:
    job = require_job(job_id)
    require_token(job, token)

    async def stream():
        last_id = 0
        while True:
            events = store.events_since(job_id, last_id)
            for event in events:
                last_id = event["event_id"]
                data = {"id": last_id, "created_at": event["created_at"], **event["payload"]}
                yield f"event: {event['event_type']}\ndata: {json.dumps(data)}\n\n"
            latest = store.get_job(job_id)
            if latest and latest["status"] in TERMINAL_STATUSES and not events:
                yield f"event: heartbeat\ndata: {json.dumps({'status': latest['status']})}\n\n"
                break
            await asyncio.sleep(1)

    return StreamingResponse(stream(), media_type="text/event-stream")


@app.post("/api/jobs/{job_id}/cancel", response_model=JobStatusResponse)
def cancel_job(job_id: str, payload: TokenPayload) -> JobStatusResponse:
    job = require_job(job_id)
    require_token(job, payload.token)
    jobs.cancel_job(job_id)
    return status_payload(require_job(job_id))


@app.get("/api/jobs/{job_id}/download")
def download_job(job_id: str, token: str) -> FileResponse:
    job = require_job(job_id)
    require_token(job, token)
    if job["status"] not in {"completed", "failed"}:
        raise HTTPException(status_code=409, detail="Job is not ready for download")
    if job.get("files_deleted"):
        raise HTTPException(status_code=410, detail="Files have been deleted")
    zip_path = Path(job.get("zip_path") or "")
    if not zip_path.exists():
        raise HTTPException(status_code=404, detail="ZIP not found")
    filename = f"{job.get('collection_name') or 'spotiflac'}.zip".replace("/", "_").replace("\\", "_")
    return FileResponse(zip_path, media_type="application/zip", filename=filename)


@app.get("/api/jobs/{job_id}/tracks/{track_id}/download")
def download_track(job_id: str, track_id: str, token: str) -> FileResponse:
    job = require_job(job_id)
    require_token(job, token)
    if job["status"] not in {"completed", "failed"}:
        raise HTTPException(status_code=409, detail="Track is not ready for download")
    path = _safe_track_file(job, track_id)
    if not path:
        raise HTTPException(status_code=404, detail="Track file not found")
    return FileResponse(path, media_type="application/octet-stream", filename=path.name)


@app.delete("/api/jobs/{job_id}/files", response_model=JobStatusResponse)
def delete_job_files(job_id: str, payload: TokenPayload) -> JobStatusResponse:
    job = require_job(job_id)
    require_token(job, payload.token)
    jobs.delete_files(job_id)
    return status_payload(require_job(job_id))


@app.post("/api/cleanup")
def cleanup(x_cleanup_key: Annotated[str | None, Header()] = None) -> dict:
    expected = settings.turnstile_secret_key
    if expected and x_cleanup_key != expected:
        raise HTTPException(status_code=403, detail="Invalid cleanup key")
    return {"deleted": jobs.cleanup_expired()}


def main() -> None:
    uvicorn.run("SpotiFLAC.web.api:app", host="0.0.0.0", port=8000, reload=False)


if __name__ == "__main__":
    main()
