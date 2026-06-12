import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from SpotiFLAC.web import api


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


if __name__ == "__main__":
    unittest.main()

