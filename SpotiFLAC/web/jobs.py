from __future__ import annotations

import shutil
import threading
import time
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Any

from ..core.ffmpeg_check import check_ffmpeg
from ..core.models import TrackMetadata
from ..core.progress import DownloadManager
from ..downloader import DownloadOptions, SpotiflacDownloader
from .config import WebSettings
from .metadata import resolve_metadata
from .schemas import DownloadOptionsPayload
from .security import new_token, token_hash
from .store import JobStore, iso, utc_now


TERMINAL_STATUSES = {"completed", "failed", "cancelled"}


class JobService:
    def __init__(self, settings: WebSettings, store: JobStore) -> None:
        self.settings = settings
        self.store = store
        self.jobs_dir = settings.data_dir / "jobs"
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self.executor = ThreadPoolExecutor(max_workers=max(1, settings.worker_concurrency))
        self.store.mark_stale_running_failed()

    def create_job(
        self,
        *,
        url: str,
        options: DownloadOptionsPayload,
        selected_track_ids: list[str] | None,
        ip: str,
        client_session_id: str,
    ) -> tuple[dict[str, Any], str]:
        metadata = resolve_metadata(url, include_featuring=options.include_featuring)
        raw_tracks = metadata["raw_tracks"]
        if selected_track_ids:
            selected = set(selected_track_ids)
            raw_tracks = [track for track in raw_tracks if track.get("id") in selected]
        if not raw_tracks:
            raise ValueError("No tracks selected")
        if len(raw_tracks) > self.settings.max_tracks_per_job:
            raise ValueError(f"Job has {len(raw_tracks)} tracks; limit is {self.settings.max_tracks_per_job}")

        job_id = uuid.uuid4().hex
        token = new_token()
        now = utc_now()
        job = {
            "id": job_id,
            "token_hash": token_hash(token),
            "status": "queued",
            "url": url,
            "ip": ip,
            "client_session_id": client_session_id,
            "collection_name": metadata["collection_name"],
            "source_type": metadata["source_type"],
            "total_tracks": len(raw_tracks),
            "options": options.model_dump(),
            "tracks": raw_tracks,
            "info": metadata["info"],
            "created_at": iso(now),
            "updated_at": iso(now),
            "expires_at": iso(now + timedelta(hours=self.settings.job_ttl_hours)),
        }
        self.store.create_job(job)
        self.store.add_event(job_id, "queued", {"message": "Job queued", "total_tracks": len(raw_tracks)})
        self.executor.submit(self._run_job, job_id)
        return self.store.get_job(job_id) or job, token

    def cancel_job(self, job_id: str) -> None:
        job = self.store.get_job(job_id)
        if not job or job["status"] in TERMINAL_STATUSES:
            return
        # The current downloader cannot safely interrupt an active provider call.
        # We mark the request and stop before any future resumable phase.
        self.store.update_job(job_id, status="cancelled", error="Cancellation requested")
        self.store.add_event(job_id, "cancelled", {"message": "Cancellation requested"})

    def delete_files(self, job_id: str) -> None:
        job = self.store.get_job(job_id)
        if not job:
            return
        job_dir = self.jobs_dir / job_id
        if job_dir.exists():
            shutil.rmtree(job_dir, ignore_errors=True)
        self.store.update_job(job_id, files_deleted=1, zip_path="")
        self.store.add_event(job_id, "files_deleted", {"message": "Server files deleted"})

    def cleanup_expired(self) -> int:
        count = 0
        for job in self.store.expired_jobs():
            self.delete_files(job["id"])
            count += 1
        return count

    def _run_job(self, job_id: str) -> None:
        job = self.store.get_job(job_id)
        if not job or job["status"] == "cancelled":
            return
        ffmpeg = check_ffmpeg()
        self.store.update_job(job_id, status="running")
        self.store.add_event(job_id, "running", {"message": "Download started", "ffmpeg": ffmpeg})

        job_dir = self.jobs_dir / job_id
        work_dir = job_dir / "work"
        work_dir.mkdir(parents=True, exist_ok=True)
        stop_monitor = threading.Event()
        monitor = threading.Thread(target=self._monitor_progress, args=(job_id, stop_monitor), daemon=True)
        monitor.start()

        try:
            tracks = [TrackMetadata.model_validate(track) for track in job["tracks"]]
            options = DownloadOptionsPayload.model_validate(job["options"])
            dl_opts = self._download_options(options, work_dir)
            downloader = SpotiflacDownloader(dl_opts)
            info = job["info"]
            is_album = info.get("type") == "album"
            is_playlist = info.get("type") == "playlist"
            if dl_opts.is_album != is_album:
                dl_opts = replace(dl_opts, is_album=is_album)
            tracks = downloader._resolve_isrc_bulk(tracks)
            failed = downloader._run_worker(
                tracks,
                job.get("collection_name") or "SpotiFLAC Download",
                info,
                is_album,
                is_playlist,
                opts=dl_opts,
            )
            latest = self.store.get_job(job_id)
            if latest and latest["status"] == "cancelled":
                shutil.rmtree(job_dir, ignore_errors=True)
                self.store.update_job(job_id, files_deleted=1, zip_path="")
                self.store.add_event(job_id, "files_deleted", {"message": "Cancelled job files deleted"})
                return
            progress = DownloadManager().get_stats()
            zip_path = self._zip_work_dir(job_id, work_dir)
            failed_count = len(failed)
            status = "failed" if failed_count == len(tracks) else "completed"
            self.store.update_job(
                job_id,
                status=status,
                completed=max(0, len(tracks) - failed_count),
                failed=failed_count,
                skipped=progress.get("skipped", 0),
                progress=progress,
                zip_path=str(zip_path),
                error="" if status == "completed" else "All tracks failed",
            )
            self.store.add_event(
                job_id,
                status,
                {
                    "message": "Job completed" if status == "completed" else "Job failed",
                    "zip_size_bytes": zip_path.stat().st_size if zip_path.exists() else 0,
                    "failed": failed_count,
                },
            )
        except Exception as exc:
            self.store.update_job(job_id, status="failed", error=str(exc))
            self.store.add_event(job_id, "failed", {"message": str(exc)})
        finally:
            stop_monitor.set()
            monitor.join(timeout=2)

    def _download_options(self, options: DownloadOptionsPayload, work_dir: Path) -> DownloadOptions:
        return DownloadOptions(
            output_dir=str(work_dir),
            services=options.services,
            filename_format=options.filename_format,
            use_track_numbers=options.use_track_numbers,
            use_album_track_numbers=options.use_album_track_numbers,
            use_artist_subfolders=options.use_artist_subfolders,
            use_album_subfolders=options.use_album_subfolders,
            first_artist_only=options.first_artist_only,
            allow_fallback=options.allow_fallback,
            quality=options.quality,
            embed_lyrics=options.embed_lyrics,
            lyrics_providers=options.lyrics_providers,
            enrich_metadata=options.enrich_metadata,
            enrich_providers=options.enrich_providers,
            track_max_retries=options.track_max_retries,
            post_download_action="none",
            post_download_command="",
            timeout_s=options.timeout_s,
            include_featuring=options.include_featuring,
        )

    def _monitor_progress(self, job_id: str, stop_event: threading.Event) -> None:
        last_snapshot: dict[str, Any] | None = None
        while not stop_event.is_set():
            stats = DownloadManager().get_stats()
            if stats != last_snapshot:
                completed = stats.get("completed", 0)
                failed = stats.get("failed", 0)
                skipped = stats.get("skipped", 0)
                self.store.update_job(job_id, completed=completed, failed=failed, skipped=skipped, progress=stats)
                self.store.add_event(job_id, "progress", stats)
                last_snapshot = stats
            time.sleep(1.0)

    def _zip_work_dir(self, job_id: str, work_dir: Path) -> Path:
        zip_path = self.jobs_dir / job_id / "output.zip"
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for path in work_dir.rglob("*"):
                if path.is_file():
                    archive.write(path, path.relative_to(work_dir))
        return zip_path
