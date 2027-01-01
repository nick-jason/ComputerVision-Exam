import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.test_exam_images import keypoint_stats, pick_samples  # noqa: E402


class TestPickSamples(unittest.TestCase):
    def test_augmented_copies_count_once_and_limit_holds(self):
        files = [Path(f"a_jpg.rf.{h}.jpg") for h in ("x1", "x2", "x3")]
        files += [Path(f"photo{i}_jpg.rf.zz.jpg") for i in range(10)]
        self.assertEqual(len(pick_samples(files, 0)), 11)  # 1 for "a_jpg" + 10 others
        self.assertEqual(len(pick_samples(files, 4)), 4)


class TestKeypointStats(unittest.TestCase):
    def test_groups_and_wrists(self):
        kpts = np.zeros((17, 3))
        kpts[0:5, 2] = 0.9   # whole head
        kpts[5, 2] = 0.9     # only one shoulder
        stats = keypoint_stats(kpts, 0.5)
        self.assertTrue(stats["head"])
        self.assertFalse(stats["shoulders"])  # needs both shoulders
        self.assertTrue(stats["no_wrists"])
        self.assertEqual(stats["visible"], 6)
        kpts[9, 2] = 0.8
        self.assertFalse(keypoint_stats(kpts, 0.5)["no_wrists"])


if __name__ == "__main__":
    unittest.main()
