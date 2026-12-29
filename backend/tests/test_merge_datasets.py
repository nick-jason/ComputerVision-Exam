import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.merge_datasets import remap_line  # noqa: E402


class TestRemapLine(unittest.TestCase):
    def test_box_gets_the_new_class(self):
        self.assertEqual(
            remap_line("0 0.5 0.4 0.2 0.1", {0: 2}), "2 0.500000 0.400000 0.200000 0.100000"
        )

    def test_polygon_becomes_its_bounding_box(self):
        # points (0.2,0.2) (0.6,0.2) (0.6,0.4) (0.2,0.4)
        self.assertEqual(
            remap_line("3 0.2 0.2 0.6 0.2 0.6 0.4 0.2 0.4", {3: 1}),
            "1 0.400000 0.300000 0.400000 0.200000",
        )

    def test_unmapped_class_is_dropped(self):
        self.assertIsNone(remap_line("0 0.5 0.5 0.1 0.1", {3: 1}))
        self.assertIsNone(remap_line("", {3: 1}))


if __name__ == "__main__":
    unittest.main()
