"""Tests for M4: event state machine, logger, recorder, alerter.

Run from the project root:
    python -m unittest discover -s tests -v
"""

import csv
import json
import sys
import tempfile
import threading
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

    def test_event_keeps_the_highest_score(self):
        mgr = self._manager()
        mgr.update(ACTIVE, 0.0, wall_at(0), BBOX, suspicious_by_track={1: 80})
        started, _ = mgr.update(ACTIVE, 0.6, wall_at(0.6), BBOX, suspicious_by_track={1: 80})
        self.assertEqual(len(started), 1)
        self.assertEqual(started[0].suspicious_score, 80)
        mgr.update(ACTIVE, 0.9, wall_at(0.9), BBOX, suspicious_by_track={1: 40})
        mgr.update({}, 1.2, wall_at(1.2), BBOX)
        _, finished = mgr.update({}, 1.8, wall_at(1.8), BBOX)
        self.assertEqual(len(finished), 1)
        self.assertEqual(finished[0].suspicious_score, 80)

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

    def test_suspicious_score_in_rows(self):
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
                    suspicious_score=85,
                )
            )
            logger.flush_pending_groups()
            with open(Path(tmp) / "events.csv", newline="", encoding="utf-8") as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual(rows[0]["suspicious_score"], "85")
            lines = (Path(tmp) / "events.jsonl").read_text(encoding="utf-8").splitlines()
            self.assertEqual(json.loads(lines[0])["suspicious_score"], 85)

    def test_header_migration_keeps_a_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "events.csv"
            path.write_text("timestamp,track_id,extra\nx,1,keep-me\n", encoding="utf-8")
            EventLogger(output_dir=tmp).log(
                FinishedEvent(
                    behavior="talking",
                    track_id=2,
                    started_wall=BASE_WALL,
                    ended_wall=wall_at(1),
                    duration_s=1.0,
                    confidence=0.5,
                    bbox=(0, 0, 10, 10),
                )
            )
            with open(path, newline="", encoding="utf-8") as fh:
                self.assertEqual([r["track_id"] for r in csv.DictReader(fh)], ["1", "2"])
            self.assertIn("keep-me", Path(f"{path}.bak").read_text(encoding="utf-8"))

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


class TestNoDuplicateRows(unittest.TestCase):
    def _finished(self, behavior, start, end, clip):
        return FinishedEvent(
            behavior=behavior,
            track_id=1,
            started_wall=wall_at(start),
            ended_wall=wall_at(end),
            duration_s=end - start,
            confidence=0.9,
            bbox=(0, 0, 10, 10),
            snapshot_path="s.jpg",
            clip_path=clip,
        )

    def test_group_waits_until_every_event_of_the_clip_has_ended(self):
        with tempfile.TemporaryDirectory() as tmp:
            logger = EventLogger(output_dir=tmp)
            logger.log(self._finished("phone_use", 0, 5, "c.mp4"))
            # "suspicious" shares c.mp4 and is still active: nothing is written yet.
            self.assertEqual(logger.flush_pending_groups({"c.mp4"}), 0)
            logger.log(self._finished("suspicious", 2, 8, "c.mp4"))
            self.assertEqual(logger.flush_pending_groups(set()), 1)
            with open(Path(tmp) / "events.csv", newline="", encoding="utf-8") as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual([r["behavior"] for r in rows], ["phone_use+suspicious"])

    def test_snapshot_is_shared_only_within_one_clip(self):
        from src.events import share_snapshot

        first = ActiveEvent("phone_use", 1, 10.0, BASE_WALL, 0.9, (0, 0, 1, 1), "s.jpg", "c.mp4")
        joined = ActiveEvent("suspicious", 1, 11.0, BASE_WALL, 0.9, (0, 0, 1, 1), "", "c.mp4")
        new_clip = ActiveEvent("sleeping", 1, 30.0, BASE_WALL, 0.9, (0, 0, 1, 1), "", "d.mp4")
        active = [first, joined, new_clip]
        self.assertTrue(share_snapshot(joined, active))
        self.assertEqual(joined.snapshot_path, "s.jpg")
        self.assertFalse(share_snapshot(new_clip, active))

    def test_repeated_behavior_adds_up_its_durations(self):
        from src.events import merge_events

        group = [self._finished(b, s, e, "c.mp4") for b, s, e in
                 (("phone_use", 0, 5), ("sleeping", 1, 20), ("phone_use", 10, 13))]
        for record in group:
            record.meta = {"durations": {record.behavior: record.duration_s}}
        self.assertEqual(merge_events(group).meta["durations"], {"phone_use": 8.0, "sleeping": 19.0})

    def test_overlapping_events_of_one_person_merge_for_video_analysis(self):
        from src.events import merge_overlapping

        merged = merge_overlapping(
            [
                self._finished("suspicious", 3, 9, ""),
                self._finished("phone_use", 1, 5, ""),
                self._finished("sleeping", 20, 25, ""),
            ]
        )
        self.assertEqual([m.behavior for m in merged], ["phone_use+suspicious", "sleeping"])
        self.assertEqual(merged[0].duration_s, 8.0)

    def test_merged_row_keeps_each_events_own_duration(self):
        mgr = EventManager(onset_s={"head_motion": 0.5}, release_s=0.5, cooldown_s=1.0)
        mgr.update(ACTIVE, 0.0, wall_at(0), BBOX)
        mgr.update(ACTIVE, 0.6, wall_at(0.6), BBOX)
        mgr.update({}, 1.2, wall_at(1.2), BBOX)
        _, finished = mgr.update({}, 1.8, wall_at(1.8), BBOX)
        self.assertEqual(finished[0].meta["durations"], {"head_motion": 1.8})

        from src.events import merge_overlapping

        a = self._finished("phone_use", 1, 13, "")
        a.meta = {"durations": {"phone_use": 12.0}}
        b = self._finished("suspicious", 3, 11.4, "")
        b.meta = {"durations": {"suspicious": 8.4}}
        (merged,) = merge_overlapping([a, b])
        self.assertEqual(merged.meta["durations"], {"phone_use": 12.0, "suspicious": 8.4})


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
            self.assertNotEqual(clip1, clip_other_track)
            self.assertTrue(recorder.stop())


    def test_snapshot_not_shared_across_people_and_pending_clips_listed(self):
        with tempfile.TemporaryDirectory() as tmp:
            recorder = Recorder(output_dir=tmp, post_roll_s=1.0, snapshot_coalesce_s=2.0)
            frame = np.zeros((64, 64, 3), dtype=np.uint8)
            mine = recorder.save_snapshot(frame, "phone_use", 1, BASE_WALL, start_perf=3.0)
            theirs = recorder.save_snapshot(frame, "phone_use", 2, BASE_WALL, start_perf=3.1)
            self.assertNotEqual(mine, theirs)
            recorder.add_frame(frame, 3.0)
            clip = recorder.start_clip("phone_use", 1, 3.0, BASE_WALL)
            self.assertEqual(recorder.pending_clips(), {clip})
            recorder.add_frame(frame, 4.5)  # past the post-roll: its log row may be written
            self.assertEqual(recorder.pending_clips(), set())
            recorder.stop()

    def test_clip_never_exceeds_max_length(self):
        with tempfile.TemporaryDirectory() as tmp:
            recorder = Recorder(
                output_dir=tmp, pre_roll_s=5.0, post_roll_s=3.0, max_clip_s=15.0
            )
            for i in range(6):  # t = 0 .. 5, a full pre-roll
                recorder.add_frame(np.zeros((8, 8, 3), dtype=np.uint8), float(i))
            recorder.start_clip("phone_use", 1, 5.0, BASE_WALL)
            for now in (7.0, 9.0, 11.0, 13.0, 14.0):  # alerts keep joining
                recorder.start_clip("talking", 1, now, BASE_WALL)
            self.assertEqual(recorder._pending[0].end_perf, 15.0)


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

    def test_webhook_keeps_photo_and_does_not_block(self):
        with tempfile.TemporaryDirectory() as tmp:
            photo = Path(tmp) / "s.jpg"
            photo.write_bytes(b"jpeg-bytes")
            alerter = Alerter(beep_enabled=False)
            alerter.telegram_enabled = True
            alerter._telegram_token = alerter._telegram_chat_id = "x"
            release, posted = threading.Event(), threading.Event()
            bodies = []

            def slow_post(url, body, content_type, timeout=10.0):
                release.wait(5.0)
                bodies.append(body)
                posted.set()

            alerter._post = slow_post
            alerter.notify(
                ActiveEvent(
                    behavior="phone_use",
                    track_id=1,
                    started_perf=0.0,
                    started_wall=BASE_WALL,
                    confidence=0.9,
                    bbox=(0, 0, 10, 10),
                    snapshot_path=str(photo),
                )
            )
            photo.unlink()  # notify returned while the post is still waiting
            self.assertFalse(posted.is_set())
            release.set()
            self.assertTrue(posted.wait(5.0))
            self.assertIn(b"jpeg-bytes", bodies[0])


if __name__ == "__main__":
    unittest.main(verbosity=2)
