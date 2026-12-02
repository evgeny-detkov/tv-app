import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from app.clock import MOSCOW
from app.plan_store import _insert_publication, future_plan, replace_future_plan
from app.playout import _next_slot
from tests.test_fresh_channel import Connection


class LiveEditTests(unittest.TestCase):
    def setUp(self):
        self.connection = Connection()
        self.addCleanup(self.connection.db.close)
        self.connection.db.execute('CREATE TABLE queue_items (position INTEGER, episode_id INTEGER)')
        self.now = datetime(2026, 11, 29, 12, tzinfo=MOSCOW)
        self.publication = _insert_publication(self.connection, 'queue', self.now, None, None)
        start = self.now.replace(tzinfo=None)
        for index in range(1, 4):
            self.connection.db.execute(
                "INSERT INTO plan_slots VALUES (?, ?, ?, ?, 'episode', ?, NULL)",
                (index, self.publication, start + timedelta(hours=index - 1), start + timedelta(hours=index), index),
            )
        self.current = {'id': 1, 'publication_id': self.publication, 'kind': 'episode', 'episode_id': 1,
                        'starts_at': start, 'ends_at': start + timedelta(hours=1), 'title_name': 'A', 'episode_number': 1}
        self.rows = [dict(episode_id=n, title_id=1, season_id=1, season_sort=0, duration_sec=3600,
                          present=True, episode_number=n, title_name='A') for n in range(1, 5)]
        for name, value in [('catalog_episodes', self.rows), ('premiere_rows', []), ('full_rerun_days', set()), ('load_transitions', {})]:
            mock = patch('app.plan_store.' + name, return_value=value)
            mock.start()
            self.addCleanup(mock.stop)

    def test_reorders_and_adds_future_without_replacing_current(self):
        snapshot = future_plan(self.connection, self.now, self.current)
        self.assertEqual(snapshot['episode_ids'], [2, 3])
        replace_future_plan(self.connection, self.now, self.current, snapshot['revision'], [3, 2, 4])
        slots = self.connection.db.execute('SELECT id, episode_id, starts_at FROM plan_slots ORDER BY starts_at').fetchall()
        self.assertEqual([row['episode_id'] for row in slots], [1, 3, 2, 4])
        self.assertEqual(slots[0]['id'], 1)
        self.assertEqual(slots[1]['starts_at'], self.current['ends_at'])
        self.assertEqual(_next_slot(self.connection, self.now)['id'], 1)
        self.assertEqual(self.connection.db.execute('SELECT active_variant FROM channel_state').fetchone()[0], 'queue')

    def test_rejects_stale_edit_without_modifying_future(self):
        snapshot = future_plan(self.connection, self.now, self.current)
        self.connection.db.execute('DELETE FROM plan_slots WHERE id = 2')
        with self.assertRaisesRegex(ValueError, 'Эфир изменился'):
            replace_future_plan(self.connection, self.now, self.current, snapshot['revision'], [4])
        self.assertEqual([r['episode_id'] for r in self.connection.db.execute('SELECT episode_id FROM plan_slots ORDER BY id')], [1, 3])

    def test_transition_is_placed_after_current_episode(self):
        from app.schedule import Clip
        with patch('app.plan_store.load_transitions', return_value={'same_title': [Clip('jingle', 'sting.mp4', 10)]}):
            snapshot = future_plan(self.connection, self.now, self.current)
            replace_future_plan(self.connection, self.now, self.current, snapshot['revision'], [2])
        kinds = [r['kind'] for r in self.connection.db.execute('SELECT kind FROM plan_slots ORDER BY starts_at')]
        self.assertEqual(kinds, ['episode', 'jingle', 'episode'])
