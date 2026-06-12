import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

from SpotiFLAC.web.security import new_token, token_hash, verify_token
from SpotiFLAC.web.store import JobStore, iso, utc_now


class WebStoreTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.store = JobStore(Path(self.tempdir.name) / "test.db")

    def tearDown(self):
        self.tempdir.cleanup()

    def test_token_hash_round_trip(self):
        token = new_token()
        hashed = token_hash(token)

        self.assertTrue(verify_token(token, hashed))
        self.assertFalse(verify_token(token + "x", hashed))

    def test_create_job_and_events(self):
        now = utc_now()
        self.store.create_job(
            {
                "id": "job1",
                "token_hash": token_hash("secret"),
                "status": "queued",
                "url": "https://open.spotify.com/track/abc",
                "ip": "127.0.0.1",
                "client_session_id": "session",
                "collection_name": "Track",
                "source_type": "track",
                "total_tracks": 1,
                "options": {"services": ["tidal"]},
                "tracks": [{"id": "abc"}],
                "info": {"type": "track"},
                "created_at": iso(now),
                "updated_at": iso(now),
                "expires_at": iso(now + timedelta(hours=24)),
            }
        )
        self.store.add_event("job1", "queued", {"message": "queued"})

        job = self.store.get_job("job1")
        events = self.store.events_since("job1", 0)

        self.assertEqual(job["collection_name"], "Track")
        self.assertEqual(job["options"]["services"], ["tidal"])
        self.assertEqual(events[0]["event_type"], "queued")

    def test_rate_limit_counts_active_and_daily_jobs(self):
        now = utc_now()
        for index, status in enumerate(["queued", "completed"]):
            self.store.create_job(
                {
                    "id": f"job{index}",
                    "token_hash": token_hash("secret"),
                    "status": status,
                    "url": "https://open.spotify.com/track/abc",
                    "ip": "127.0.0.1",
                    "client_session_id": "session",
                    "collection_name": "Track",
                    "source_type": "track",
                    "total_tracks": 1,
                    "options": {},
                    "tracks": [],
                    "info": {},
                    "created_at": iso(now),
                    "updated_at": iso(now),
                    "expires_at": iso(now + timedelta(hours=24)),
                }
            )

        self.assertEqual(self.store.count_active_by_ip("127.0.0.1"), 1)
        self.assertEqual(self.store.count_created_today_by_ip("127.0.0.1"), 2)


if __name__ == "__main__":
    unittest.main()

