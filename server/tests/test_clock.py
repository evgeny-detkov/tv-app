import unittest
from datetime import datetime

from app.clock import MOSCOW, is_rerun_moment


def at(hour, minute, second=0, day=26):
    return datetime(2026, 11, day, hour, minute, second, tzinfo=MOSCOW)


class ClockTests(unittest.TestCase):
    def test_evening_is_premiere(self):
        self.assertFalse(is_rerun_moment(at(20, 0), set()))

    def test_after_midnight_before_one_is_premiere(self):
        self.assertFalse(is_rerun_moment(at(0, 30), set()))

    def test_night_window_is_rerun(self):
        self.assertTrue(is_rerun_moment(at(1, 0), set()))
        self.assertTrue(is_rerun_moment(at(5, 59), set()))
        self.assertFalse(is_rerun_moment(at(6, 0), set()))

    def test_marked_day_is_rerun_all_day(self):
        marked = {at(12, 0).date()}
        self.assertTrue(is_rerun_moment(at(12, 0), marked))
        self.assertTrue(is_rerun_moment(at(0, 30), marked))

    def test_previous_day_is_not_affected(self):
        marked = {at(12, 0, day=27).date()}
        self.assertFalse(is_rerun_moment(at(20, 0, day=26), marked))
