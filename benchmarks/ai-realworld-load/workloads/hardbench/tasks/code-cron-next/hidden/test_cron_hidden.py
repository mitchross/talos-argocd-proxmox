import time
import unittest
from datetime import datetime as dt

from cronnext import next_fire

TABLE = [
    ("*/15 * * * *", dt(2026, 3, 4, 10, 7, 30), dt(2026, 3, 4, 10, 15)),
    ("30 10 * * *", dt(2026, 3, 4, 10, 30), dt(2026, 3, 5, 10, 30)),
    ("* * * * *", dt(2026, 3, 4, 10, 0, 59, 900000), dt(2026, 3, 4, 10, 1)),
    ("5/20 * * * *", dt(2026, 3, 4, 10, 46), dt(2026, 3, 4, 11, 5)),
    ("0 8-18/5 * * *", dt(2026, 3, 4, 13, 1), dt(2026, 3, 4, 18, 0)),
    ("0,30 9-10 * * sat", dt(2026, 3, 4), dt(2026, 3, 7, 9, 0)),
    ("0 9 * JAN,jul Mon-Fri", dt(2026, 2, 1), dt(2026, 7, 1, 9, 0)),
]


class Basics(unittest.TestCase):
    def test_table(self):
        for expr, after, want in TABLE:
            with self.subTest(expr=expr, after=after):
                self.assertEqual(next_fire(expr, after), want)

    def test_result_is_a_whole_minute(self):
        got = next_fire("* * * * *", dt(2026, 3, 4, 10, 0, 0, 1))
        self.assertEqual((got.second, got.microsecond), (0, 0))
        self.assertEqual(got, dt(2026, 3, 4, 10, 1))


class DayRule(unittest.TestCase):
    def test_both_restricted_is_or(self):
        self.assertEqual(next_fire("0 0 1 * 1", dt(2026, 4, 29, 12, 0)), dt(2026, 5, 1))
        self.assertEqual(next_fire("0 0 1 * 1", dt(2026, 5, 1)), dt(2026, 5, 4))
        self.assertEqual(next_fire("0 0 13 * 5", dt(2026, 3, 14)), dt(2026, 3, 20))

    def test_star_step_counts_as_star(self):
        self.assertEqual(next_fire("0 0 */2 * 1", dt(2026, 3, 1)), dt(2026, 3, 9))
        self.assertEqual(next_fire("0 0 1-7 * */7", dt(2026, 3, 2)), dt(2026, 4, 5))

    def test_sunday_is_0_and_7(self):
        self.assertEqual(next_fire("0 12 * * 7", dt(2026, 3, 2)), dt(2026, 3, 8, 12))
        self.assertEqual(next_fire("0 12 * * 0", dt(2026, 3, 2)), dt(2026, 3, 8, 12))
        self.assertEqual(next_fire("0 12 * * 5-7", dt(2026, 3, 2, 13)), dt(2026, 3, 6, 12))
        self.assertEqual(next_fire("0 12 * * 5-7", dt(2026, 3, 7, 12)), dt(2026, 3, 8, 12))

    def test_or_with_february(self):
        self.assertEqual(next_fire("15 */6 29 2 1", dt(2027, 2, 20)), dt(2027, 2, 22, 0, 15))
        self.assertEqual(next_fire("0 0 29 2 MON", dt(2027, 3, 1)), dt(2028, 2, 7))


class Calendar(unittest.TestCase):
    def test_month_ends_and_rollover(self):
        self.assertEqual(next_fire("0 0 31 * *", dt(2026, 4, 15)), dt(2026, 5, 31))
        self.assertEqual(next_fire("0 0 1 1 *", dt(2026, 12, 31, 23, 59)), dt(2027, 1, 1))
        self.assertEqual(next_fire("59 23 31 12 *", dt(2026, 12, 31, 23, 59)), dt(2027, 12, 31, 23, 59))

    def test_leap_years_skip_2100(self):
        self.assertEqual(next_fire("0 0 29 2 *", dt(2096, 3, 1)), dt(2104, 2, 29))
        self.assertEqual(next_fire("0 0 29 2 *", dt(2027, 1, 1)), dt(2028, 2, 29))

    def test_macros(self):
        self.assertEqual(next_fire("@weekly", dt(2026, 3, 4, 10)), dt(2026, 3, 8))
        self.assertEqual(next_fire("@monthly", dt(2026, 1, 31)), dt(2026, 2, 1))
        self.assertEqual(next_fire("@yearly", dt(2026, 6, 1)), dt(2027, 1, 1))
        self.assertEqual(next_fire("@hourly", dt(2026, 6, 1, 23)), dt(2026, 6, 2))
        self.assertEqual(next_fire("@daily", dt(2026, 6, 1, 0, 0, 1)), dt(2026, 6, 2))


class Errors(unittest.TestCase):
    def test_invalid_expressions(self):
        for expr in ("60 * * * *", "* 24 * * *", "* * 0 * *", "* * * 13 *", "* * * * 8", "* * * *", "* * * * * *",
                     "*/0 * * * *", "5-1 * * * *", "* * * FOO *", "* * * * funday", "1,,2 * * * *", "a * * * *",
                     "@fortnightly", "-1 * * * *", "1-2-3 * * * *"):
            with self.subTest(expr=expr):
                with self.assertRaises(ValueError):
                    next_fire(expr, dt(2026, 1, 1))

    def test_never_fires_raises_quickly(self):
        for expr in ("0 0 30 2 *", "0 0 31 4,6,9,11 *", "0 0 31 2-4/2 *"):
            with self.subTest(expr=expr):
                t0 = time.monotonic()
                with self.assertRaises(ValueError):
                    next_fire(expr, dt(2026, 1, 1))
                self.assertLess(time.monotonic() - t0, 5)

    def test_far_search_is_fast(self):
        t0 = time.monotonic()
        for _ in range(20):
            next_fire("0 0 29 2 *", dt(2096, 3, 1))
        self.assertLess(time.monotonic() - t0, 10)
