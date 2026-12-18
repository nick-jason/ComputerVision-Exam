"""Tests for M4: event state machine, logger, recorder, alerter.

Run from the project root:
    python -m unittest discover -s tests -v
"""

import csv
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.alerts import Alerter  # noqa: E402
from src.events import ActiveEvent, EventManager, FinishedEvent  # noqa: E402
from src.logger import EventLogger  # noqa: E402
from src.recorder import Recorder  # noqa: E402

BASE_WALL = datetime(2026, 12, 8, 12, 0, 0)
BBOX = {1: [0, 0, 100, 200]}
ACTIVE = {1: {"head_motion": 0.9}}


def wall_at(seconds: float) -> datetime:
    return BASE_WALL + timedelta(seconds=seconds)


class TestEventManager(unittest.TestCase):
    def _manager(self):
        return EventManager(
            onset_s={"head_motion": 0.5}, release_s=0.5, cooldown_s=1.0
        )

    def test_onset_release_and_cooldown(self):
        mgr = self._manager()

        started, finished = mgr.update(ACTIVE, 0.0, wall_at(0), BBOX)
        self.assertEqual((started, finished), ([], []))
        started, _ = mgr.update(ACTIVE, 0.3, wall_at(0.3), BBOX)
        self.assertEqual(started, [])
        started, _ = mgr.update(ACTIVE, 0.6, wall_at(0.6), BBOX)
        self.assertEqual(len(started), 1)
        self.assertEqual(started[0].behavior, "head_motion")
        self.assertEqual(started[0].track_id, 1)
        started_event = started[0]
        started_event.snapshot_path = "events/snapshots/x.jpg"
        started_event.clip_path = "events/clips/x.mp4"

        # Still active: no duplicate start. Then release needs 0.5 s inactive.
        started, finished = mgr.update(ACTIVE, 1.0, wall_at(1.0), BBOX)
        self.assertEqual((started, finished), ([], []))
        _, finished = mgr.update({}, 1.2, wall_at(1.2), BBOX)
        self.assertEqual(finished, [])
        _, finished = mgr.update({}, 1.5, wall_at(1.5), BBOX)
        self.assertEqual(finished, [])
        _, finished = mgr.update({}, 1.8, wall_at(1.8), BBOX)
        self.assertEqual(len(finished), 1)
        record = finished[0]
        self.assertAlmostEqual(record.duration_s, 1.8)  # from first active sample
        self.assertEqual(record.snapshot_path, "events/snapshots/x.jpg")
        self.assertEqual(record.clip_path, "events/clips/x.mp4")

        # Cooldown (1.0 s from finish at 1.8): active at 2.0 is ignored,
        # a fresh candidate can only start after 2.8 + onset.
        started, _ = mgr.update(ACTIVE, 2.0, wall_at(2.0), BBOX)
        self.assertEqual(started, [])
        started, _ = mgr.update(ACTIVE, 2.9, wall_at(2.9), BBOX)
        self.assertEqual(started, [])
        started, _ = mgr.update(ACTIVE, 3.5, wall_at(3.5), BBOX)
        self.assertEqual(len(started), 1)

    def test_flush_finishes_active_events(self):
        mgr = self._manager()
        mgr.update(ACTIVE, 0.0, wall_at(0), BBOX)
        mgr.update(ACTIVE, 0.6, wall_at(0.6), BBOX)
        finished = mgr.flush_all(1.1, wall_at(1.1))
        self.assertEqual(len(finished), 1)
        self.assertAlmostEqual(finished[0].duration_s, 1.1)
        self.assertEqual(mgr.active_events, {})


class TestLogger(unittest.TestCase):
    def test_csv_and_jsonl_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            logger = EventLogger(output_dir=tmp)
            logger.log(
                FinishedEvent(
                    behavior="phone_use",
                    track_id=3,
                    started_wall=BASE_WALL,
                    ended_wall=wall_at(2),
                    duration_s=1.8,
                    confidence=0.9,
                    bbox=(1, 2, 101, 202),
                    snapshot_path="events/snapshots/a.jpg",
                    clip_path="events/clips/a.mp4",
                )
            )
            logger.flush_pending_groups()
            with open(Path(tmp) / "events.csv", newline="", encoding="utf-8") as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["behavior"], "phone_use")
            self.assertEqual(rows[0]["track_id"], "3")
            self.assertEqual(rows[0]["bbox"], "1;2;101;202")
            self.assertEqual(rows[0]["duration_s"], "1.800")

            lines = (Path(tmp) / "events.jsonl").read_text(encoding="utf-8").splitlines()
            payload = json.loads(lines[0])
            self.assertEqual(payload["bbox"], [1, 2, 101, 202])
            self.assertEqual(payload["track_id"], 3)
            self.assertEqual(payload["duration_s"], 1.8)

    def test_db_failure_keeps_local_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            def failing_writer(_payload):
                raise RuntimeError("database down")

            logger = EventLogger(output_dir=tmp, db_writer=failing_writer, db_only=True)
            logger.log(
                FinishedEvent(
                    behavior="talking",
                    track_id=1,
                    started_wall=BASE_WALL,
                    ended_wall=wall_at(1),
                    duration_s=1.0,
                    confidence=0.5,
                    bbox=(0, 0, 10, 10),
                )
            )
            lines = (Path(tmp) / "events.jsonl").read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 1)
            self.assertEqual(json.loads(lines[0])["behavior"], "talking")


    def test_simultaneous_events_merged_into_one_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            logger = EventLogger(output_dir=tmp)
            clip = "events/clips/shared.mp4"
            logger.log(
                FinishedEvent(
                    behavior="phone_use",
                    track_id=1,
                    started_wall=BASE_WALL,
                    ended_wall=wall_at(2),
                    duration_s=2.0,
                    confidence=0.8,
                    bbox=(0, 0, 10, 10),
                    snapshot_path="events/snapshots/s.jpg",
                    clip_path=clip,
                )
            )
            logger.log(
                FinishedEvent(
                    behavior="hand_to_body",
                    track_id=1,
                    started_wall=wall_at(1),
                    ended_wall=wall_at(3),
                    duration_s=2.0,
                    confidence=0.9,
                    bbox=(5, 5, 15, 15),
                    snapshot_path="events/snapshots/s.jpg",
                    clip_path=clip,
                )
            )
            # Buffered while recording: nothing written yet.
            with open(Path(tmp) / "events.csv", newline="", encoding="utf-8") as fh:
                self.assertEqual(list(csv.DictReader(fh)), [])

            self.assertEqual(logger.flush_pending_groups(), 1)
            with open(Path(tmp) / "events.csv", newline="", encoding="utf-8") as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["behavior"], "hand_to_body+phone_use")
            self.assertEqual(rows[0]["duration_s"], "3.000")
            self.assertEqual(rows[0]["clip_path"], clip)


class TestRecorder(unittest.TestCase):
    def test_snapshot_and_clip_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            recorder = Recorder(
                output_dir=tmp, pre_roll_s=5.0, post_roll_s=1.0, fps_hint=10.0
            )
            frames = []
            for i in range(11):  # t = 0.0 .. 1.0
                frame = np.full((64, 64, 3), i * 10, dtype=np.uint8)
                frames.append(frame)
                recorder.add_frame(frame, i * 0.1)

            snap = recorder.save_snapshot(frames[-1], "head_motion", 1, BASE_WALL)
            self.assertTrue(Path(snap).exists())
            self.assertEqual(cv2.imread(snap).shape, (64, 64, 3))

            clip = recorder.start_clip("head_motion", 1, 1.0, BASE_WALL)
            self.assertTrue(recorder.is_recording)
            for i in range(11, 22):  # t = 1.1 .. 2.1 (past post-roll end 2.0)
                recorder.add_frame(np.full((64, 64, 3), i * 10, dtype=np.uint8), i * 0.1)

            self.assertTrue(recorder.stop())
            self.assertTrue(Path(clip).exists())
            self.assertGreater(Path(clip).stat().st_size, 0)


    def test_simultaneous_alerts_share_snapshot_and_clip(self):
        with tempfile.TemporaryDirectory() as tmp:
            recorder = Recorder(
                output_dir=tmp,
                pre_roll_s=5.0,
                post_roll_s=10.0,
                fps_hint=10.0,
                snapshot_coalesce_s=2.0,
            )
            frame = np.zeros((64, 64, 3), dtype=np.uint8)
            for i in range(7):  # t = 0.0 .. 3.0
                recorder.add_frame(frame.copy(), i * 0.5)

            snap1 = recorder.save_snapshot(
                frame, "phone_use", 1, BASE_WALL, start_perf=3.0
            )
            snap2 = recorder.save_snapshot(
                frame, "hand_to_body", 1, wall_at(1), start_perf=4.0
            )
            snap3 = recorder.save_snapshot(
                frame, "phone_use", 1, wall_at(6), start_perf=9.0
            )
            self.assertEqual(snap1, snap2)  # within coalesce window
            self.assertNotEqual(snap1, snap3)  # window expired

            clip1 = recorder.start_clip("phone_use", 1, 3.0, BASE_WALL)
            clip2 = recorder.start_clip("hand_to_body", 1, 3.5, wall_at(0.5))
            clip_other_track = recorder.start_clip("head_motion", 2, 3.5, wall_at(0.5))
            self.assertEqual(clip1, clip2)  # same track, still recording
            self.assertEqual(clip1, clip_other_track)  # same footage, one file
            self.assertTrue(recorder.stop())

    def test_finished_clip_is_reused_only_if_it_covers_the_event_start(self):
        with tempfile.TemporaryDirectory() as tmp:
            recorder = Recorder(output_dir=tmp, pre_roll_s=5.0, post_roll_s=3.0)
            written = []
            recorder._enqueue_write = written.append
            frame = np.zeros((64, 64, 3), dtype=np.uint8)
            first = ""
            for i in range(21):  # t = 0 .. 10, step 0.5
                recorder.add_frame(frame, i * 0.5)
                if i == 4:
                    first = recorder.start_clip("head_motion", 1, 2.0, BASE_WALL)  # ends at 5.0
            self.assertFalse(recorder.is_recording)
            self.assertEqual(recorder.start_clip("phone_use", 2, 4.0, wall_at(2)), first)
            self.assertNotEqual(recorder.start_clip("phone_use", 2, 9.0, wall_at(7)), first)

    def test_people_sharing_a_clip_keep_their_own_log_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            logger = EventLogger(output_dir=tmp)
            for track in (1, 2):
                logger.log(
                    FinishedEvent(
                        "phone_use", track, BASE_WALL, wall_at(2), 2.0, 0.9,
                        (0, 0, 10, 10), "", "same.mp4",
                    )
                )
            self.assertEqual(logger.flush_pending_groups(), 2)


class TestClipLengthCap(unittest.TestCase):
    def test_long_event_clip_stops_at_15s_but_event_keeps_full_duration(self):
        with tempfile.TemporaryDirectory() as tmp:
            recorder = Recorder(output_dir=tmp, pre_roll_s=5.0, post_roll_s=3.0, max_clip_s=15.0)
            written = []
            recorder._enqueue_write = written.append  # inspect frames, skip encoding
            events = EventManager(onset_s={"phone_use": 0.0})
            frame = np.zeros((64, 64, 3), dtype=np.uint8)
            for i in range(81):  # t = 0 .. 40 s, step 0.5
                t = i * 0.5
                recorder.add_frame(frame, t)
                events.update({1: {"phone_use": 0.9}}, t, wall_at(t), {1: (0, 0, 10, 10)})
                if 10.0 <= t <= 30.0:  # repeated alerts keep extending the clip
                    if t == 10.0 or recorder.is_recording:
                        recorder.start_clip("phone_use", 1, t, BASE_WALL)
            self.assertEqual(len(written), 1)
            times = [ts for ts, _ in written[0].frames]
            self.assertEqual(times[-1] - times[0], 15.0)
            [finished] = events.flush_all(40.0, wall_at(40.0))
            self.assertGreaterEqual(finished.duration_s, 39.0)


class TestAlerter(unittest.TestCase):
    def test_disabled_alerter_is_noop(self):
        alerter = Alerter(
            beep_enabled=False, telegram_enabled=False, discord_enabled=False
        )
        event = ActiveEvent(
            behavior="head_motion",
            track_id=1,
            started_perf=0.0,
            started_wall=BASE_WALL,
            confidence=0.9,
            bbox=(0, 0, 10, 10),
        )
        self.assertIsNone(alerter.notify(event))


if __name__ == "__main__":
    unittest.main(verbosity=2)
