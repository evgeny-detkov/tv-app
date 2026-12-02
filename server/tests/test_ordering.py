import unittest

from app.ordering import ordered_episode_files, season_sort_key


class OrderingTests(unittest.TestCase):
    def test_seasons_use_the_number_in_the_folder_name(self):
        names = ["Season 10", "Season 2", "Specials", "Сезон 1"]
        ordered = sorted(names, key=season_sort_key)
        self.assertEqual(ordered, ["Сезон 1", "Season 2", "Season 10", "Specials"])

    def test_episodes_follow_filename_order(self):
        numbered = ordered_episode_files(["e10.mkv", "e2.mkv", "e1.mkv"])
        self.assertEqual(
            numbered,
            [(1, "e1.mkv"), (2, "e10.mkv"), (3, "e2.mkv")],
        )
