"""Event alerts (M4): local beep + optional Telegram/Discord webhooks.

Webhook credentials come from the environment / `.env`:
    TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, DISCORD_WEBHOOK_URL
Everything is best-effort: failures are printed, never raised into the app.
Alerts fire at event onset (see app.py), rate-limited by EventManager
cooldown plus an internal minimum beep interval here.
"""

from __future__ import annotations

import json
import sys
import threading
import time
import urllib.request
import uuid
from pathlib import Path
from typing import Optional, Sequence

from .events import ActiveEvent


class Alerter:
    def __init__(
        self,
        beep_enabled: bool = True,
        telegram_enabled: bool = False,
        discord_enabled: bool = False,
        min_beep_interval_s: float = 2.0,
    ) -> None:
        self.beep_enabled = bool(beep_enabled)
        self.telegram_enabled = bool(telegram_enabled)
        self.discord_enabled = bool(discord_enabled)
        self.min_beep_interval_s = float(min_beep_interval_s)
        self._last_beep_at = 0.0
        self._last_alert_key: tuple[str, int] | None = None
        self._last_alert_at = 0.0

        self._telegram_token = ""
        self._telegram_chat_id = ""
        self._discord_webhook_url = ""
        if self.telegram_enabled or self.discord_enabled:
            self._load_env()

    def _load_env(self) -> None:
        try:
            from dotenv import load_dotenv

            load_dotenv()
        except Exception:
            pass
        import os

        self._telegram_token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
        self._telegram_chat_id = os.environ.get("TELEGRAM_CHAT_ID", "")
        self._discord_webhook_url = os.environ.get("DISCORD_WEBHOOK_URL", "")

    def notify(self, event: ActiveEvent) -> None:
        # Simultaneous alerts share one snapshot (Recorder coalescing):
        # send only the first webhook for that snapshot within a few seconds.
        now = time.perf_counter()
        key = (
            event.snapshot_path or f"{event.behavior}:{event.track_id}",
            int(event.track_id),
        )
        if (
            event.snapshot_path
            and key == self._last_alert_key
            and now - self._last_alert_at < 5.0
        ):
            return
        self._last_alert_key = key
        self._last_alert_at = now

        text = (
            f"LiveComputerVision: {event.behavior} detected "
            f"(track #{event.track_id}, confidence {event.confidence:.2f})"
        )
        if self.beep_enabled:
            self._beep()
        if not (self.telegram_enabled or self.discord_enabled):
            return
        # Read the photo now (the caller may upload and delete the file), then
        # send from a thread so a slow webhook never stalls the video loop.
        # shortcut: one daemon thread per alert, unsent ones die with the
        # process; EventManager cooldown keeps the rate low.
        photo = None
        if event.snapshot_path:
            try:
                photo = (Path(event.snapshot_path).name, Path(event.snapshot_path).read_bytes())
            except OSError:
                pass
        threading.Thread(target=self._send, args=(text, photo), daemon=True).start()

    def _send(self, text: str, photo: Optional[tuple[str, bytes]]) -> None:
        if self.telegram_enabled:
            self._notify_telegram(text, photo)
        if self.discord_enabled:
            self._notify_discord(text, photo)

    # --------------------------------------------------------------------- beep

    def _beep(self) -> None:
        now = time.perf_counter()
        if now - self._last_beep_at < self.min_beep_interval_s:
            return
        self._last_beep_at = now
        try:
            import winsound

            winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
        except Exception as exc:
            print(f"[alerts] beep failed: {exc}", file=sys.stderr, flush=True)

    # ----------------------------------------------------------------- telegram

    def _notify_telegram(self, text: str, photo: Optional[tuple[str, bytes]]) -> None:
        if not self._telegram_token or not self._telegram_chat_id:
            print("[alerts] Telegram enabled but token/chat id not set", file=sys.stderr, flush=True)
            return
        try:
            if photo:
                url = f"https://api.telegram.org/bot{self._telegram_token}/sendPhoto"
                body, content_type = self._multipart(
                    {"chat_id": self._telegram_chat_id, "caption": text},
                    file_field="photo",
                    photo=photo,
                )
            else:
                url = f"https://api.telegram.org/bot{self._telegram_token}/sendMessage"
                body, content_type = self._json(
                    {"chat_id": self._telegram_chat_id, "text": text}
                )
            self._post(url, body, content_type)
        except Exception as exc:
            print(f"[alerts] Telegram notify failed: {exc}", file=sys.stderr, flush=True)

    # ------------------------------------------------------------------ discord

    def _notify_discord(self, text: str, photo: Optional[tuple[str, bytes]]) -> None:
        if not self._discord_webhook_url:
            print("[alerts] Discord enabled but webhook URL not set", file=sys.stderr, flush=True)
            return
        try:
            if photo:
                body, content_type = self._multipart(
                    {"payload_json": json.dumps({"content": text})},
                    file_field="files[0]",
                    photo=photo,
                )
                self._post(self._discord_webhook_url, body, content_type)
            else:
                body, content_type = self._json({"content": text})
                self._post(self._discord_webhook_url, body, content_type)
        except Exception as exc:
            print(f"[alerts] Discord notify failed: {exc}", file=sys.stderr, flush=True)

    # ------------------------------------------------------------------ helpers

    @staticmethod
    def _json(payload: dict) -> tuple[bytes, str]:
        return json.dumps(payload).encode("utf-8"), "application/json"

    @staticmethod
    def _multipart(
        fields: dict[str, str], file_field: str, photo: tuple[str, bytes]
    ) -> tuple[bytes, str]:
        boundary = f"----LiveComputerVision{uuid.uuid4().hex}"
        chunks: list[bytes] = []
        for name, value in fields.items():
            chunks.append(f"--{boundary}\r\n".encode())
            chunks.append(f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode())
            chunks.append(f"{value}\r\n".encode())
        filename, data = photo
        chunks.append(f"--{boundary}\r\n".encode())
        chunks.append(
            (
                f'Content-Disposition: form-data; name="{file_field}"; '
                f'filename="{filename}"\r\n'
            ).encode()
        )
        chunks.append(b"Content-Type: image/jpeg\r\n\r\n")
        chunks.append(data)
        chunks.append(b"\r\n")
        chunks.append(f"--{boundary}--\r\n".encode())
        return b"".join(chunks), f"multipart/form-data; boundary={boundary}"

    @staticmethod
    def _post(url: str, body: bytes, content_type: str, timeout: float = 10.0) -> None:
        request = urllib.request.Request(
            url, data=body, headers={"Content-Type": content_type}, method="POST"
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            response.read()
