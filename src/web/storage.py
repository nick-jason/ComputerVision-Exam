"""Supabase Storage uploads (Stage 3-lite).

Snapshot/clip files are still written locally first (local serving stays the
source of truth for playback); copies are uploaded asynchronously to a
private bucket so frames never wait on the network. Upload failures are
non-fatal: they are logged and the local file remains authoritative.
"""

from __future__ import annotations

import mimetypes
import queue
import sys
import threading
import time
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import quote


_SIGNED_CACHE: dict = {}  # -> (reuse until, signed url)
_SIGN_SESSION = None


def _sign_post() -> Callable:
    """POST over one kept-alive connection: a new TLS handshake per playback
    link made every clip slow to start."""
    global _SIGN_SESSION
    if _SIGN_SESSION is None:
        import requests

        _SIGN_SESSION = requests.Session()
    return _SIGN_SESSION.post


def storage_key_for_local_path(path: str | Path, owner: str = "owner") -> str:
    """Map a local recorder path to its bucket key.

    ``events/owner/snapshots/x.jpg`` -> ``owner/snapshots/x.jpg``
    ``events/owner/clips/x.mp4``     -> ``owner/clips/x.mp4``
    Anything else falls back to ``<owner>/<filename>``.
    """
    parts = Path(path).parts
    for marker in ("snapshots", "clips"):
        if marker in parts:
            idx = parts.index(marker)
            return "/".join([owner, marker, parts[idx + 1]])
    return f"{owner}/{Path(path).name}"


class SupabaseStorageUploader:
    """One-shot HTTP uploads to a private Supabase Storage bucket."""

    def __init__(
        self,
        base_url: str,
        service_key: str,
        bucket: str,
        *,
        timeout: float = 30.0,
        http_post: Optional[Callable] = None,
        http_delete: Optional[Callable] = None,
    ) -> None:
        self.base_url = str(base_url).rstrip("/")
        self.service_key = service_key
        self.bucket = bucket
        self.timeout = float(timeout)
        self._http_post = http_post
        self._http_delete = http_delete

    def _headers(self) -> dict[str, str]:
        return {
            "apikey": self.service_key,
            "Authorization": f"Bearer {self.service_key}",
        }

    def upload_file(self, local_path: str | Path, storage_key: str) -> bool:
        path = Path(local_path)
        if not path.is_file():
            print(f"[storage] upload skipped, file missing: {path}", file=sys.stderr, flush=True)
            return False
        url = f"{self.base_url}/storage/v1/object/{self.bucket}/{quote(storage_key, safe='/')}"
        headers = {
            **self._headers(),
            "Content-Type": mimetypes.guess_type(path.name)[0] or "application/octet-stream",
            "x-upsert": "true",
        }
        post = self._http_post
        if post is None:
            import requests

            post = requests.post
        try:
            # A file object streams from disk; annotated videos can be large.
            with path.open("rb") as handle:
                response = post(url, headers=headers, data=handle, timeout=self.timeout)
        except Exception as exc:
            print(f"[storage] upload failed for {storage_key}: {exc}", file=sys.stderr, flush=True)
            return False
        status = int(getattr(response, "status_code", 0) or 0)
        if 200 <= status < 300:
            return True
        print(
            f"[storage] upload failed for {storage_key}: HTTP {status}",
            file=sys.stderr,
            flush=True,
        )
        return False

    def signed_url(self, storage_key: str, expires_in: int = 3600) -> Optional[str]:
        """Short-lived signed URL for a private object (playback redirect)."""
        url = f"{self.base_url}/storage/v1/object/sign/{self.bucket}/{quote(storage_key, safe='/')}"
        cache_key = (url, int(expires_in), self._http_post)
        cached = _SIGNED_CACHE.get(cache_key)
        if cached is not None and time.monotonic() < cached[0]:
            return cached[1]
        post = self._http_post or _sign_post()
        try:
            response = post(
                url,
                headers={**self._headers(), "Content-Type": "application/json"},
                json={"expiresIn": int(expires_in)},
                timeout=self.timeout,
            )
        except Exception as exc:
            print(f"[storage] signed URL failed for {storage_key}: {exc}", file=sys.stderr, flush=True)
            return None
        status = int(getattr(response, "status_code", 0) or 0)
        if not (200 <= status < 300):
            print(f"[storage] signed URL failed for {storage_key}: HTTP {status}", file=sys.stderr, flush=True)
            return None
        try:
            data = response.json()
        except Exception:
            return None
        signed = data.get("signedURL") or data.get("signedUrl") or data.get("url")
        if not signed:
            return None
        if signed.startswith("/"):
            prefix = "" if signed.startswith("/storage/") else "/storage/v1"
            signed = f"{self.base_url}{prefix}{signed}"
        # Reused for half its lifetime, so a handed-out link never expires mid-play.
        _SIGNED_CACHE[cache_key] = (time.monotonic() + expires_in / 2, signed)
        return signed

    def delete_objects(self, storage_keys: list[str]) -> bool:
        """Delete objects by key (Storage API bulk delete). Best-effort."""
        keys = [k for k in storage_keys if k]
        if not keys:
            return True
        url = f"{self.base_url}/storage/v1/object/{self.bucket}"
        delete = self._http_delete
        if delete is None:
            import requests

            delete = requests.delete
        try:
            response = delete(
                url,
                headers={**self._headers(), "Content-Type": "application/json"},
                json={"prefixes": keys},
                timeout=self.timeout,
            )
        except Exception as exc:
            print(f"[storage] delete failed: {exc}", file=sys.stderr, flush=True)
            return False
        status = int(getattr(response, "status_code", 0) or 0)
        if 200 <= status < 300:
            return True
        print(f"[storage] delete failed: HTTP {status}", file=sys.stderr, flush=True)
        return False


class StorageUploadQueue:
    """Daemon-thread queue so frame processing never waits on uploads."""

    def __init__(
        self, uploader: SupabaseStorageUploader, delete_after_upload: bool = False
    ) -> None:
        self.uploader = uploader
        # Storage-only mode: local files are transient staging, removed once
        # their cloud copy is safely uploaded.
        self.delete_after_upload = bool(delete_after_upload)
        self._queue: queue.Queue = queue.Queue()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()

    def enqueue(self, local_path: str | Path, storage_key: str) -> None:
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(
                    target=self._loop, name="storage-upload", daemon=True
                )
                self._thread.start()
        self._queue.put((str(local_path), str(storage_key)))

    def _loop(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                break
            local_path, storage_key = item
            try:
                uploaded = self.uploader.upload_file(local_path, storage_key)
                if uploaded and self.delete_after_upload:
                    Path(local_path).unlink(missing_ok=True)
            except Exception as exc:  # upload_file already logs; belt-and-braces
                print(f"[storage] upload error {storage_key}: {exc}", file=sys.stderr, flush=True)

    def stop(self, timeout: float = 10.0) -> bool:
        """Drain pending uploads (sentinel goes last) and join the thread."""
        with self._lock:
            thread = self._thread
        if thread is None:
            return True
        self._queue.put(None)
        thread.join(timeout=timeout)
        return not thread.is_alive()
