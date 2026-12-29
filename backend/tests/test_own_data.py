import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.merge_datasets import own_split  # noqa: E402
from tools.own_data import frame_indices, to_yolo_line  # noqa: E402


class TestOwnData(unittest.TestCase):
    def test_frame_indices_one_every_half_second(self):
        # 30 fps, 3 s video, a frame every 0.5 s -> every 15th frame
        self.assertEqual(frame_indices(30.0, 90, 0.5), [0, 15, 30, 45, 60, 75])

    def test_to_yolo_line_normalises_and_clips(self):
        self.assertEqual(to_yolo_line(1, (100, 50, 300, 150), 400, 200), "1 0.500000 0.500000 0.500000 0.500000")
        # a box sticking out of the image is clipped to it
        self.assertEqual(to_yolo_line(0, (-20, 0, 40, 100), 400, 200), "0 0.050000 0.250000 0.100000 0.500000")

    def test_pick_copies_one_image_per_source_photo(self):
        import tempfile

        from tools.own_data import main

        with tempfile.TemporaryDirectory() as tmp:
            src, out = Path(tmp) / "src" / "cheating", Path(tmp) / "out"
            src.mkdir(parents=True)
            for name in ("a_jpg.rf.1.jpg", "a_jpg.rf.2.jpg", "b_jpg.rf.1.jpg", "c_jpg.rf.1.jpg"):
                (src / name).write_bytes(b"x")
            self.assertEqual(main(["pick", str(Path(tmp) / "src"), "--out", str(out), "--limit", "2"]), 0)
            self.assertEqual(len(list((out / "images").glob("*.jpg"))), 2)
            self.assertEqual(main(["pick", str(Path(tmp) / "src"), "--out", str(out), "--limit", "0"]), 0)
            self.assertEqual(len(list((out / "images").glob("*.jpg"))), 3)  # a, b, c once each

    def test_validation_videos_end_in_val(self):
        self.assertEqual(own_split("session2_val"), "val")
        self.assertEqual(own_split("session1"), "train")


if __name__ == "__main__":
    unittest.main()
