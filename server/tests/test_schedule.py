import unittest
from datetime import datetime, timedelta

from app.clock import MOSCOW, seconds_until_rerun
from app.schedule import Clip, Episode, auto_sequence, block_sequence, lay_plan, season_mix_violation


def at(hour, minute=0, day=26):
    return datetime(2026, 11, day, hour, minute, tzinfo=MOSCOW)


def episode(episode_id, title_id, season_id, hours=1, season_sort=None):
    return Episode(
        episode_id=episode_id,
        title_id=title_id,
        season_id=season_id,
        season_sort=season_id if season_sort is None else season_sort,
        duration_sec=hours * 3600,
    )


class ScheduleTests(unittest.TestCase):
    def test_blocks_keep_title_and_episode_order_with_short_final_block(self):
        lanes = [[episode(i, 1, 10) for i in range(1, 6)],
                 [episode(i, 2, 20) for i in range(6, 10)]]
        for size, expected in [(2, [1, 2, 6, 7, 3, 4, 8, 9, 5]),
                               (3, [1, 2, 3, 6, 7, 8, 4, 5, 9]),
                               (4, [1, 2, 3, 4, 6, 7, 8, 9, 5])]:
            with self.subTest(size=size):
                self.assertEqual([e.episode_id for e in block_sequence(lanes, size)], expected)

    def test_single_title_stays_together_and_invalid_block_is_rejected(self):
        lane = [episode(i, 1, 10) for i in range(1, 6)]
        self.assertEqual([e.episode_id for e in block_sequence([lane], 4)], [1, 2, 3, 4, 5])
        with self.assertRaises(ValueError):
            list(block_sequence([lane], 0))

    def test_evening_queue_pauses_for_the_night(self):
        queued = [episode(index, 1, 10) for index in range(1, 11)]
        aired = [episode(100, 2, 20, hours=0.5)]
        slots = lay_plan(at(20), iter(queued), aired, set(), {}, None)
        premieres = [slot for slot in slots if slot.kind == "episode"]
        reruns = [slot for slot in slots if slot.kind == "rerun"]
        self.assertEqual([slot.starts_at.hour for slot in premieres[:5]], [20, 21, 22, 23, 0])
        self.assertEqual(premieres[5].starts_at, at(6, day=27))
        self.assertEqual(reruns[0].starts_at, at(1, day=27))
        self.assertEqual(reruns[-1].ends_at, at(6, day=27))
        self.assertEqual(len(premieres), 10)

    def test_empty_archive_keeps_premieres_through_the_night(self):
        queued = [episode(1, 1, 10, hours=2)]
        slots = lay_plan(at(3), iter(queued), [], set(), {}, None)
        self.assertEqual(slots[0].kind, "episode")
        self.assertEqual(slots[0].starts_at, at(3))

    def test_full_rerun_day_holds_the_premiere_cursor(self):
        queued = [episode(1, 1, 10)]
        aired = [episode(100, 2, 20, hours=1)]
        marked = {at(12).date()}
        slots = lay_plan(at(12), iter(queued), aired, marked, {}, None)
        self.assertEqual(slots[0].kind, "rerun")
        premieres = [slot for slot in slots if slot.kind == "episode"]
        self.assertEqual(premieres[0].starts_at, at(0, day=27))

    def test_auto_round_robin_opens_the_next_season_after_the_current_one(self):
        lane_a = [
            episode(1, 1, 10),
            episode(2, 1, 10),
            episode(3, 1, 11, season_sort=11),
        ]
        lane_b = [episode(4, 2, 20), episode(5, 2, 20)]
        produced = list(auto_sequence([lane_a, lane_b]))
        self.assertEqual([item.episode_id for item in produced], [1, 4, 2, 5, 3])

    def test_same_title_transition_sits_between_episodes(self):
        queued = [episode(1, 1, 10, hours=0.1), episode(2, 1, 10, hours=0.1)]
        sting = {"same_title": [Clip("jingle", "sting.mp4", 10)]}
        slots = lay_plan(at(12), iter(queued), [], set(), sting, None)
        self.assertEqual([slot.kind for slot in slots], ["episode", "jingle", "episode"])

    def test_season_mix_rejects_a_return_to_an_earlier_season(self):
        mixed = [
            episode(1, 1, 11, season_sort=2),
            episode(2, 1, 10, season_sort=1),
        ]
        self.assertIsNotNone(season_mix_violation(mixed))
        ordered = [
            episode(1, 1, 10, season_sort=1),
            episode(2, 2, 20, season_sort=1),
            episode(3, 1, 11, season_sort=2),
        ]
        self.assertIsNone(season_mix_violation(ordered))

    def test_seconds_until_the_night_window(self):
        self.assertEqual(seconds_until_rerun(at(20), set()), 5 * 3600)
        self.assertEqual(seconds_until_rerun(at(0, 30), set()), 30 * 60)
        self.assertEqual(seconds_until_rerun(at(6), set()), 19 * 3600)
        marked = {at(12, day=27).date()}
        self.assertEqual(seconds_until_rerun(at(20), marked), 4 * 3600)
        self.assertEqual(seconds_until_rerun(at(12, day=27), marked), 0)

    def test_plan_stops_at_the_horizon(self):
        queued = [episode(index, 1, 10) for index in range(1, 6)]
        slots = lay_plan(at(12), iter(queued), [], set(), {}, at(12) + timedelta(hours=2))
        premieres = [slot for slot in slots if slot.kind == "episode"]
        self.assertEqual(len(premieres), 2)
