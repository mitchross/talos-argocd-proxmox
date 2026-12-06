import unittest
from datetime import datetime

from cronnext import next_fire


class Visible(unittest.TestCase):
    def test_every_five_minutes(self):
        self.assertEqual(next_fire("*/5 * * * *", datetime(2026, 1, 1, 0, 2)), datetime(2026, 1, 1, 0, 5))

    def test_daily_at_noon_rolls_to_tomorrow(self):
        self.assertEqual(next_fire("0 12 * * *", datetime(2026, 1, 1, 12, 0)), datetime(2026, 1, 2, 12, 0))

    def test_bad_minute(self):
        with self.assertRaises(ValueError):
            next_fire("61 * * * *", datetime(2026, 1, 1))
