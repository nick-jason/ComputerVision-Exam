"""Tests for the Supabase Storage uploader/queue (fake HTTP, no network).

Run: python -m unittest discover -s tests -v
"""

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.web.storage import (  # noqa: E402
    StorageUploadQueue,
    SupabaseStorageUploader,
    storage_key_for_local_path,
)


class TestStorageKey(unittest.TestCase):
    def test_maps_recorder_paths(self):
        self.assertEqual(
            storage_key_for_local_path("events/owner/snapshots/a.jpg"),
            "owner/snapshots/a.jpg",
        )
        self.assertEqual(
            storage_key_for_local_path("events/owner/clips/b.mp4"),
            "owner/clips/b.mp4",
        )
        self.assertEqual(storage_key_for_local_path("somewhere/x.jpg"), "owner/x.jpg")


class TestUploader(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.file = Path(self._tmp.name) / "a.jpg"
        self.file.write_bytes(b"fake-jpeg")

    def tearDown(self):
        self._tmp.cleanup()

    def test_upload_success_sends_service_headers(self):
        calls = []

        def fake_post(url, headers=None, data=None, timeout=None):
            calls.append((url, headers, data.read()))
            return SimpleNamespace(status_code=201)

        uploader = SupabaseStorageUploader(
            "https://proj.supabase.co", "secret-key", "event-media", http_post=fake_post
        )
        self.assertTrue(uploader.upload_file(self.file, "owner/snapshots/a.jpg"))
        url, headers, data = calls[0]
        self.assertIn("/storage/v1/object/event-media/owner/snapshots/a.jpg", url)
        self.assertEqual(headers["Authorization"], "Bearer secret-key")
        self.assertEqual(headers["apikey"], "secret-key")
        self.assertEqual(headers["x-upsert"], "true")
        self.assertEqual(data, b"fake-jpeg")

    def test_upload_failure_and_missing_file(self):
        def fake_post(url, headers=None, data=None, timeout=None):
            return SimpleNamespace(status_code=500)

        uploader = SupabaseStorageUploader(
            "https://proj.supabase.co", "k", "event-media", http_post=fake_post
        )
        self.assertFalse(uploader.upload_file(self.file, "owner/snapshots/a.jpg"))
        self.assertFalse(uploader.upload_file(Path(self._tmp.name) / "nope.jpg", "owner/snapshots/nope.jpg"))


    def test_signed_url_is_reused(self):
        calls = []

        def fake_post(url, headers=None, json=None, timeout=None):
            calls.append(url)
            return SimpleNamespace(status_code=200, json=lambda: {"signedURL": "/object/x?token=1"})

        uploader = SupabaseStorageUploader("https://proj.supabase.co", "k", "b", http_post=fake_post)
        self.assertEqual(uploader.signed_url("owner/a.mp4"), uploader.signed_url("owner/a.mp4"))
        self.assertEqual(len(calls), 1)

    def test_signed_url_makes_relative_absolute(self):
        def fake_post(url, headers=None, json=None, timeout=None):
            return SimpleNamespace(
                status_code=200,
                json=lambda: {
                    "signedURL": "/storage/v1/object/sign/event-media/owner/snapshots/a.jpg?token=x"
                },
            )

        uploader = SupabaseStorageUploader(
            "https://proj.supabase.co", "secret-key", "event-media", http_post=fake_post
        )
        signed = uploader.signed_url("owner/snapshots/a.jpg")
        self.assertEqual(
            signed,
            "https://proj.supabase.co/storage/v1/object/sign/event-media/owner/snapshots/a.jpg?token=x",
        )


class TestUploadQueue(unittest.TestCase):
    def test_queue_drains_on_stop(self):
        uploaded = []

        class FakeUploader:
            def upload_file(self, local_path, storage_key):
                uploaded.append((str(local_path), storage_key))
                return True

        queue = StorageUploadQueue(FakeUploader())
        queue.enqueue("events/owner/snapshots/a.jpg", "owner/snapshots/a.jpg")
        queue.enqueue("events/owner/clips/b.mp4", "owner/clips/b.mp4")
        self.assertTrue(queue.stop(timeout=5.0))
        self.assertEqual(len(uploaded), 2)

    def test_queue_deletes_local_file_after_successful_upload(self):
        uploaded = []

        class FakeUploader:
            def upload_file(self, local_path, storage_key):
                uploaded.append((str(local_path), storage_key))
                return True

        with tempfile.TemporaryDirectory() as tmp:
            staged = Path(tmp) / "a.jpg"
            staged.write_bytes(b"fake-jpeg")
            queue = StorageUploadQueue(FakeUploader(), delete_after_upload=True)
            queue.enqueue(staged, "owner/snapshots/a.jpg")
            self.assertTrue(queue.stop(timeout=5.0))
            self.assertEqual(len(uploaded), 1)
            self.assertFalse(staged.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
