"""Tests for wna/analysis/stats.py. Run: python -m unittest tests.test_analysis_stats -v

Every expected number is worked out by hand in the comment above it.
"""
import math
import unittest

from wna.analysis import stats


class Middle(unittest.TestCase):
    def test_median_and_mean(self):
        self.assertEqual(stats.median([3, 1, 2]), 2)                 # sorted 1 2 3 -> the middle one
        self.assertEqual(stats.median([4, 1, 3, 2]), 2.5)            # sorted 1 2 3 4 -> (2 + 3) / 2
        self.assertEqual(stats.mean([1, 2, 6]), 3)                   # 9 / 3
        self.assertIsNone(stats.median([]))
        self.assertIsNone(stats.mean([]))

    def test_none_is_skipped_and_zero_is_counted(self):
        # None = no data: left out. 0 = a real zero: counted.
        self.assertEqual(stats.median([None, 10, None, 30]), 20)     # only 10 and 30 -> 20
        self.assertEqual(stats.median([0, 10, 30]), 10)              # 0 counts -> middle is 10
        self.assertEqual(stats.mean([0, 10, None, 20]), 10)          # 30 / 3, not 30 / 4 and not 30 / 2
        self.assertIsNone(stats.median([None, None]))

    def test_one_huge_value_moves_the_mean_not_the_median(self):
        vals = [500, 500, 600, 700, 700, 800, 6000]
        self.assertEqual(stats.median(vals), 700)                    # 4th of 7
        self.assertEqual(stats.mean(vals), 1400)                     # 9800 / 7


class Spread(unittest.TestCase):
    def test_mad(self):
        # values 10 11 12 12 13 100: median 12; distances 2 1 0 0 1 88 -> sorted 0 0 1 1 2 88 -> (1 + 1) / 2 = 1
        self.assertEqual(stats.mad([10, 12, 11, 13, 12, 100]), 1)

    def test_modified_z(self):
        vals = [10, 12, 11, 13, 12, 100]
        # 0.6745 * (100 - 12) / 1 = 59.356
        self.assertAlmostEqual(stats.modified_z(100, vals), 59.356, places=3)
        # 0.6745 * (13 - 12) / 1 = 0.6745
        self.assertAlmostEqual(stats.modified_z(13, vals), 0.6745, places=4)
        # 0.6745 * (10 - 12) / 1 = -1.349
        self.assertAlmostEqual(stats.modified_z(10, vals), -1.349, places=3)
        self.assertIsNone(stats.modified_z(None, vals))
        self.assertIsNone(stats.modified_z(5, []))

    def test_modified_z_when_most_values_are_equal(self):
        # 5 5 5 5 5 5 50: median 5, MAD 0 -> mean distance = 45 / 7 = 6.4286
        # z = (50 - 5) / (1.2533 * 6.4286) = 45 / 8.0570 = 5.585
        vals = [5, 5, 5, 5, 5, 5, 50]
        self.assertAlmostEqual(stats.modified_z(50, vals), 5.585, places=3)
        self.assertEqual(stats.modified_z(5, vals), 0.0)
        # every value the same: the same value scores 0, anything else is infinitely far
        self.assertEqual(stats.modified_z(7, [7, 7, 7]), 0.0)
        self.assertEqual(stats.modified_z(9, [7, 7, 7]), math.inf)

    def test_robust_spread(self):
        # -1 +1 -1 +1: median 0, MAD 1 -> 1.4826
        self.assertAlmostEqual(stats.robust_spread([-1, 1, -1, 1]), 1.4826, places=4)
        # 0 0 0 4: median 0, MAD 0 -> 1.2533 * (4 / 4) = 1.2533
        self.assertAlmostEqual(stats.robust_spread([0, 0, 0, 4]), 1.2533, places=4)
        self.assertEqual(stats.robust_spread([3, 3, 3]), 0)
        self.assertIsNone(stats.robust_spread([]))


class Percentiles(unittest.TestCase):
    def test_percentile(self):
        vals = [5, 1, 4, 2, 3]
        # sorted 1 2 3 4 5; position = (5 - 1) * 0.10 = 0.4 -> 1 + 0.4 * (2 - 1) = 1.4
        self.assertAlmostEqual(stats.percentile(vals, 10), 1.4)
        # position 3.6 -> 4 + 0.6 * (5 - 4) = 4.6
        self.assertAlmostEqual(stats.percentile(vals, 90), 4.6)
        self.assertEqual(stats.percentile(vals, 50), 3)
        self.assertEqual(stats.percentile(vals, 0), 1)
        self.assertEqual(stats.percentile(vals, 100), 5)
        self.assertEqual(stats.percentile([7], 90), 7)
        self.assertIsNone(stats.percentile([], 50))


class Shrinkage(unittest.TestCase):
    def test_shrink(self):
        # one show at 300 against an overall 100: (1 * 300 + 2 * 100) / 3 = 166.67
        self.assertAlmostEqual(stats.shrink(1, 300, 100), 166.667, places=3)
        # ten shows at 300: (10 * 300 + 2 * 100) / 12 = 266.67 (many shows keep most of their own value)
        self.assertAlmostEqual(stats.shrink(10, 300, 100), 266.667, places=3)
        self.assertIsNone(stats.shrink(0, None, 100))
        self.assertEqual(stats.shrink(3, 250, None), 250)


class Changes(unittest.TestCase):
    def test_pct_change(self):
        self.assertAlmostEqual(stats.pct_change(330, 600), -45.0)    # 330 / 600 = 0.55
        self.assertAlmostEqual(stats.pct_change(35, 50), -30.0)      # 35 / 50 = 0.70
        self.assertAlmostEqual(stats.pct_change(0, 600), -100.0)     # a real zero is -100%
        self.assertIsNone(stats.pct_change(None, 600))
        self.assertIsNone(stats.pct_change(10, 0))                   # nothing to compare with
        self.assertIsNone(stats.pct_change(10, None))

    def test_linear_fit(self):
        # 100 102 104 106: a straight line, start 100, +2 a step, no misses
        a, b, res = stats.linear_fit([100, 102, 104, 106])
        self.assertAlmostEqual(a, 100)
        self.assertAlmostEqual(b, 2)
        self.assertTrue(all(abs(r) < 1e-9 for r in res))


if __name__ == "__main__":
    unittest.main()
