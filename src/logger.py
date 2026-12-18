"""Event logging (M4): append-only CSV + JSONL under events/."""

from __future__ import annotations

import csv
import json
import sys
import threading
from pathlib import Path

from .events import FinishedEvent

CSV_FIELDS = [
    "timestamp",
    "track_id",
    "behavior",
    "confidence",
    "duration_s",
    "bbox",
    "snapshot_path",
    "clip_path",
    "suspicious",
]

# Guards events.csv/jsonl across the logger and the web server's delete routes,
# which rewrite those files while a live session may be appending.
LOG_FILE_LOCK = threading.RLock()


def _bbox_csv(bbox) -> str:
    return ";".join(f"{float(v):.0f}" for v in bbox[:4])


class EventLogger:
    """Writes finished events to CSV + JSONL, coalescing bursts.

    One person's events that share a recording (same ``clip_path`` and track;
    people sharing a clip keep their own rows) are buffered and written as ONE
    merged row: behaviors joined with ``+``, timestamp = earliest start,
    duration = earliest start → latest end. Call ``flush_pending_groups``
    when no clip is recording (and once at shutdown) to write them out.
    Events without a clip are written immediately. Safe to call per event.
    """

    def __init__(
        self, output_dir: str = "events", enabled: bool = True, db_writer=None, db_only: bool = False
    ) -> None:
        self.enabled = bool(enabled)
        # Optional callable(payload_dict) for writing rows to a database
        # (web Stage 2). With db_only=True rows go to the database only; a
        # local CSV/JSONL row is written just when an insert fails.
        # Failures are logged, never raised into recording.
        self._db_writer = db_writer
        self._db_only = bool(db_only and db_writer is not None)
        self.output_dir = Path(output_dir)
        self.csv_path = self.output_dir / "events.csv"
        self.jsonl_path = self.output_dir / "events.jsonl"
        self._lock = threading.Lock()
        self._pending_groups: dict[tuple[str, int], list[FinishedEvent]] = {}
        if self.enabled and not self._db_only:
            self.output_dir.mkdir(parents=True, exist_ok=True)
            if not self.csv_path.exists():
                with open(self.csv_path, "w", newline="", encoding="utf-8") as handle:
                    csv.DictWriter(handle, fieldnames=CSV_FIELDS).writeheader()

    def log(self, record: FinishedEvent) -> None:
        if not self.enabled:
            return
        if record.clip_path:
            with self._lock:
                key = (record.clip_path, int(record.track_id))
                self._pending_groups.setdefault(key, []).append(record)
            return
        self._write_record(record)

    def flush_pending_groups(self) -> int:
        """Write all buffered clip groups as merged rows. Returns group count."""
        with self._lock:
            groups = list(self._pending_groups.values())
            self._pending_groups.clear()
        for group in groups:
            self._write_record(self._merge(group))
        return len(groups)

    @staticmethod
    def _merge(group: list[FinishedEvent]) -> FinishedEvent:
        if len(group) == 1:
            return group[0]
        started = min(r.started_wall for r in group)
        ended = max(r.ended_wall for r in group)
        longest = max(group, key=lambda r: r.duration_s)
        snapshot = next((r.snapshot_path for r in group if r.snapshot_path), "")
        return FinishedEvent(
            behavior="+".join(sorted({r.behavior for r in group})),
            track_id=int(group[0].track_id),
            started_wall=started,
            ended_wall=ended,
            duration_s=(ended - started).total_seconds(),
            confidence=max(float(r.confidence) for r in group),
            bbox=longest.bbox,
            snapshot_path=snapshot,
            clip_path=group[0].clip_path,
            suspicious=any(r.suspicious for r in group),
        )

    def _write_record(self, record: FinishedEvent) -> None:
        timestamp = record.started_wall.isoformat(timespec="seconds")
        bbox_list = [round(float(v)) for v in record.bbox[:4]]
        row = {
            "timestamp": timestamp,
            "track_id": int(record.track_id),
            "behavior": record.behavior,
            "confidence": f"{float(record.confidence):.4f}",
            "duration_s": f"{float(record.duration_s):.3f}",
            "bbox": _bbox_csv(record.bbox),
            "snapshot_path": record.snapshot_path,
            "clip_path": record.clip_path,
            "suspicious": str(bool(record.suspicious)),
        }
        payload = {
            "timestamp": timestamp,
            "ended_at": record.ended_wall.isoformat(timespec="seconds"),
            "track_id": int(record.track_id),
            "behavior": record.behavior,
            "confidence": round(float(record.confidence), 4),
            "duration_s": round(float(record.duration_s), 3),
            "bbox": bbox_list,
            "snapshot_path": record.snapshot_path,
            "clip_path": record.clip_path,
            "suspicious": bool(record.suspicious),
        }
        if self._db_writer is not None:
            try:
                self._db_writer(payload)
                # False only means duplicate/conflict: already in DB.
                if self._db_only:
                    # Database-primary mode: the row is safely stored.
                    return
            except Exception as exc:
                # A failed insert must not drop the event: fall through and
                # keep the local CSV/JSONL row as the fallback.
                print(f"[logger] db writer failed, keeping local row: {exc}", file=sys.stderr, flush=True)
        with LOG_FILE_LOCK:
            self.output_dir.mkdir(parents=True, exist_ok=True)
            if not self.csv_path.exists():
                with open(self.csv_path, "w", newline="", encoding="utf-8") as handle:
                    csv.DictWriter(handle, fieldnames=CSV_FIELDS).writeheader()
            with open(self.csv_path, "a", newline="", encoding="utf-8") as handle:
                csv.DictWriter(handle, fieldnames=CSV_FIELDS).writerow(row)
            with open(self.jsonl_path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(payload) + "\n")
