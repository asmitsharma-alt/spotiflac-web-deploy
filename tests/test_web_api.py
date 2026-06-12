import unittest
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from SpotiFLAC.web import api
from SpotiFLAC.web.security import token_hash


class WebApiTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(api.app)

    @patch("SpotiFLAC.web.api.resolve_metadata")
    def test_metadata_endpoint_serializes_response(self, resolve_metadata):
        resolve_metadata.return_value = {
            "collection_name": "Example",
            "cover_url": "",
            "source_type": "track",
            "total_tracks": 1,
            "tracks": [
                {
                    "id": "abc",
                    "title": "Song",
                    "artists": "Artist",
                    "album": "Album",
                    "duration_ms": 1000,
                    "cover_url": "",
                    "external_url": "",
                    "isrc": "",
                    "release_date": "",
                    "explicit": False,
                }
            ],
            "info": {"type": "track"},
        }

        response = self.client.post("/api/metadata", json={"url": "https://open.spotify.com/track/abc"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["collection_name"], "Example")

    @patch("SpotiFLAC.web.api.verify_turnstile", new_callable=AsyncMock)
    @patch("SpotiFLAC.web.api.jobs")
    @patch("SpotiFLAC.web.api.store")
    def test_create_job_uses_limits_and_returns_token(self, store, jobs, verify_turnstile):
        verify_turnstile.return_value = True
        store.count_active_by_ip.return_value = 0
        store.count_created_today_by_ip.return_value = 0
        jobs.create_job.return_value = (
            {"id": "job1", "status": "queued", "total_tracks": 1},
            "token",
        )

        response = self.client.post(
            "/api/jobs",
            json={
                "url": "https://open.spotify.com/track/abc",
                "selected_track_ids": ["abc"],
                "captcha_token": "",
                "client_session_id": "session",
                "options": {"services": ["tidal"]},
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["job_id"], "job1")
        self.assertEqual(response.json()["job_token"], "token")

    @patch("SpotiFLAC.web.api.store")
    def test_job_status_rejects_bad_token(self, store):
        store.get_job.return_value = {
            "id": "job1",
            "token_hash": "bad",
            "status": "queued",
            "url": "url",
            "created_at": "now",
            "updated_at": "now",
            "expires_at": "later",
        }

        response = self.client.get("/api/jobs/job1?token=wrong")

        self.assertEqual(response.status_code, 403)

    @patch("SpotiFLAC.web.api.store")
    def test_job_status_includes_per_track_status(self, store):
        store.zip_size.return_value = 0
        store.list_job_files.return_value = []
        store.get_job.return_value = {
            "id": "job1",
            "token_hash": token_hash("secret"),
            "status": "running",
            "url": "url",
            "collection_name": "Collection",
            "total_tracks": 1,
            "completed": 0,
            "failed": 0,
            "skipped": 0,
            "tracks": [{"id": "abc", "title": "Song", "artists": "Artist", "album": "Album"}],
            "progress": {
                "queue": [
                    {
                        "id": "abc",
                        "track_name": "Song",
                        "artist_name": "Artist",
                        "album_name": "Album",
                        "status": "downloading",
                        "progress": 1.5,
                        "total_size": 3.0,
                        "speed": 0.25,
                    }
                ]
            },
            "created_at": "now",
            "updated_at": "now",
            "expires_at": "later",
        }

        response = self.client.get("/api/jobs/job1?token=secret")

        self.assertEqual(response.status_code, 200)
        track = response.json()["tracks"][0]
        self.assertEqual(track["status"], "downloading")
        self.assertEqual(track["progress_percent"], 50.0)
        self.assertGreater(track["downloaded_bytes"], 0)

    @patch("SpotiFLAC.web.api.store")
    def test_download_individual_track_file(self, store):
        with tempfile.TemporaryDirectory() as tmp:
            jobs_dir = Path(tmp) / "jobs"
            work_dir = jobs_dir / "job1" / "work"
            work_dir.mkdir(parents=True)
            track_file = work_dir / "Song.flac"
            track_file.write_bytes(b"audio")
            store.get_job.return_value = {
                "id": "job1",
                "token_hash": token_hash("secret"),
                "status": "completed",
                "url": "url",
                "tracks": [{"id": "abc", "title": "Song"}],
                "progress": {"queue": [{"id": "abc", "status": "completed", "file_path": str(track_file)}]},
                "files_deleted": 0,
                "created_at": "now",
                "updated_at": "now",
                "expires_at": "later",
            }
            old_jobs_dir = api.jobs.jobs_dir
            api.jobs.jobs_dir = jobs_dir
            try:
                response = self.client.get("/api/jobs/job1/tracks/abc/download?token=secret")
            finally:
                api.jobs.jobs_dir = old_jobs_dir

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"audio")


if __name__ == "__main__":
    unittest.main()
