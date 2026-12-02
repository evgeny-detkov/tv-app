import asyncio
import json
import unittest
from contextlib import contextmanager
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException

from app.admin_api import get_generator_catalog_export, post_generator_import
from app.clock import MOSCOW
from app.playout import playout
from tests.test_fresh_channel import Connection


class GeneratorExchangeTests(unittest.TestCase):
    def setUp(self):
        self.connection = Connection()
        self.addCleanup(self.connection.db.close)
        self.rows = [dict(episode_id=i, title_id=1, title_name='Тайтл', season_id=1,
                          season_sort=1, season_name='Сезон 1', episode_number=i,
                          episode_name=f'Название {i}', duration_sec=3600, present=True,
                          relative_path=f'secret/{i}.mp4') for i in (1, 2, 3)]

        @contextmanager
        def transaction():
            yield self.connection

        patches = [patch('app.admin_api.transaction', transaction),
                   patch('app.admin_api.catalog_episodes', return_value=self.rows),
                   patch('app.admin_api.premiere_rows', return_value=[{'episode_id': 1, 'started_at': datetime(2026, 1, 1, 8)}]),
                   patch('app.admin_api.full_rerun_days', return_value=set()),
                   patch('app.admin_api.load_transitions', return_value={}),
                   patch.object(playout, 'current_slot', None)]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)

    def import_plan(self, plan):
        async def body():
            return json.dumps(plan, ensure_ascii=False).encode('utf-8')
        return asyncio.run(post_generator_import(SimpleNamespace(body=body)))

    def plan(self):
        start = (datetime.now(MOSCOW) + timedelta(days=1)).replace(hour=6, minute=0, second=0, microsecond=0)
        return {'format': 'tv-app-generator-plan', 'version': 1, 'start': start.isoformat(),
                'end': (start + timedelta(hours=2)).isoformat(), 'title_ids': [1],
                'block_size': 2, 'rules': [], 'episode_ids': [3, 2]}

    def test_export_describes_catalog_and_safe_import_format(self):
        exported = get_generator_catalog_export()
        episodes = exported['titles'][0]['seasons'][0]['episodes']
        self.assertEqual(exported['format'], 'tv-app-catalog')
        self.assertEqual(episodes[0]['name'], 'Название 1')
        self.assertFalse(episodes[0]['available_for_premiere'])
        self.assertTrue(episodes[1]['available_for_premiere'])
        self.assertEqual(exported['broadcast']['premiere_history'][0]['episode_id'], 1)
        self.assertEqual(exported['plan_example']['episode_ids'], [2, 3])
        self.assertNotIn('secret/', json.dumps(exported))

    def test_catalog_query_uses_imported_episode_name_and_overridden_duration(self):
        from app.plan_store import catalog_episodes
        from tests.test_catalog import Connection as CatalogConnection
        connection = CatalogConnection()
        self.addCleanup(connection.db.close)
        connection.db.executescript('''
            INSERT INTO titles VALUES (1, 'folder', 'Тайтл', 0);
            INSERT INTO seasons VALUES (1, 1, 'season', 'Сезон', 1, 0);
            INSERT INTO episodes VALUES (1, 1, 'e.mp4', 'folder/e.mp4', 1, 60, 75, 'Старое название', 1);
            INSERT INTO episode_names VALUES (1, 0, 1, 'Название из Excel');
        ''')
        result = catalog_episodes(connection)
        self.assertEqual(result[0]['episode_name'], 'Название из Excel')
        self.assertEqual(result[0]['duration_sec'], 75)

    def test_import_preserves_order_and_does_not_publish(self):
        result = self.import_plan(self.plan())
        self.assertEqual(result['settings']['episode_ids'], [3, 2])
        self.assertEqual([item['episode_id'] for item in result['preview']['items'] if item['kind'] == 'episode'], [3, 2])
        self.assertIsNone(self.connection.db.execute('SELECT active_publication_id FROM channel_state').fetchone()[0])

    def test_invalid_and_incomplete_schemes_are_rejected(self):
        plan = self.plan()
        invalid = [{**plan, 'version': 2}, {**plan, 'slots': []}, {**plan, 'episode_ids': [2, 2]},
                   {**plan, 'episode_ids': [1]}, {**plan, 'episode_ids': [999]},
                   {**plan, 'start': plan['start'].replace('+03:00', '')},
                   {**plan, 'end': (datetime.fromisoformat(plan['start']) + timedelta(minutes=1)).isoformat()}]
        for candidate in invalid:
            with self.subTest(candidate=candidate), self.assertRaises(HTTPException):
                self.import_plan(candidate)
        self.assertIsNone(self.connection.db.execute('SELECT active_publication_id FROM channel_state').fetchone()[0])
