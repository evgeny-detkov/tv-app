import unittest
from contextlib import contextmanager
from datetime import datetime, timedelta
from unittest.mock import patch

from app.clock import MOSCOW
from app.generator import preview_plan
from app.schedule import Episode


def row(number, title):
    return {'episode_id': number, 'title_id': title, 'season_id': title,
            'season_sort': 1, 'duration_sec': 3600, 'present': True,
            'title_name': str(title), 'episode_number': number}


class GeneratorPreviewTests(unittest.TestCase):
    def test_preview_blocks_and_reports_unfilled_period(self):
        catalog = [row(i, 1) for i in range(1, 5)] + [row(i, 2) for i in range(5, 9)]
        result = preview_plan(datetime(2026, 11, 29, 8, tzinfo=MOSCOW), 1,
                              [1, 2], 2, catalog, [], set(), {})
        episodes = [item['episode_id'] for item in result['items'] if item['kind'] == 'episode']
        self.assertEqual(episodes, [1, 2, 5, 6, 3, 4, 7, 8])
        self.assertTrue(result['gaps'])
        self.assertTrue(result['warnings'])

    def test_reruns_use_only_chosen_title(self):
        catalog = [row(1, 1), row(2, 2), row(3, 1)]
        aired = [Episode(1, 1, 1, 1, 3600), Episode(2, 2, 2, 1, 3600)]
        result = preview_plan(datetime(2026, 11, 29, 1, tzinfo=MOSCOW), 1,
                              [1], 2, catalog, aired, set(), {})
        reruns = [item['episode_id'] for item in result['items'] if item['kind'] == 'rerun']
        self.assertTrue(reruns)
        self.assertEqual(set(reruns), {1})

    def test_invalid_settings_are_rejected(self):
        start = datetime(2026, 11, 29, 8, tzinfo=MOSCOW)
        for days, ids, size in [(0, [1], 2), (1, [], 2), (1, [1, 1], 2), (1, [1], 5)]:
            with self.subTest(days=days, ids=ids, size=size), self.assertRaises(ValueError):
                preview_plan(start, days, ids, size, [row(1, 1)], [], set(), {})

    def test_custom_end_and_season_are_returned(self):
        start = datetime(2026, 11, 29, 8, tzinfo=MOSCOW)
        end = start + timedelta(hours=2, minutes=30)
        catalog = [{**row(i, 1), 'season_name': 'Сезон 1'} for i in range(1, 5)]
        result = preview_plan(start, 1, [1], 2, catalog, [], set(), {}, end=end)
        self.assertEqual(result['to'], end.isoformat())
        self.assertEqual(result['items'][0]['season'], 'Сезон 1')
        with self.assertRaises(ValueError):
            preview_plan(start, 1, [1], 2, catalog, [], set(), {}, end=start)

    def test_missing_selected_reruns_do_not_become_premieres(self):
        start = datetime(2026, 11, 29, 8, tzinfo=MOSCOW)
        aired = [Episode(2, 2, 2, 1, 3600)]
        with self.assertRaisesRegex(ValueError, 'нет доступных повторов'):
            preview_plan(start, 1, [1], 2, [row(1, 1), row(2, 2)], aired, set(), {})

    def test_manual_order_is_recalculated_and_invalid_series_rejected(self):
        start = datetime(2026, 11, 29, 8, tzinfo=MOSCOW)
        catalog = [row(1, 1), row(2, 1), row(3, 2)]
        result = preview_plan(start, 1, [1, 2], 2, catalog, [], set(), {}, [3, 1])
        episodes = [item for item in result['items'] if item['kind'] == 'episode']
        self.assertEqual([item['episode_id'] for item in episodes], [3, 1])
        self.assertEqual(episodes[1]['starts_at'], episodes[0]['ends_at'])
        for ids in ([1, 1], [1, 99]):
            with self.subTest(ids=ids), self.assertRaises(ValueError):
                preview_plan(start, 1, [1, 2], 2, catalog, [], set(), {}, ids)

    def test_weekday_rule_selects_title_then_returns_to_default(self):
        start = datetime(2026, 11, 30, 8, tzinfo=MOSCOW)
        catalog = [row(i, 1) for i in range(1, 5)] + [row(i, 2) for i in range(5, 9)]
        rules = [{'weekday': 0, 'start': '08:00', 'end': '10:00', 'title_id': 2}]
        result = preview_plan(start, 1, [1, 2], 2, catalog, [], set(), {}, rules=rules)
        episodes = [item['episode_id'] for item in result['items'] if item['kind'] == 'episode']
        self.assertEqual(episodes[:4], [5, 6, 1, 2])
        self.assertFalse(result['violations'])

    def test_generation_resumes_after_rule_with_no_available_episodes(self):
        start = datetime(2026, 11, 30, 8, tzinfo=MOSCOW)
        missing = {**row(1, 1), 'present': False}
        rules = [{'weekday': 0, 'start': '08:00', 'end': '10:00', 'title_id': 1}]
        result = preview_plan(start, 1, [1, 2], 2, [missing, row(2, 2)], [], set(), {}, rules=rules)
        self.assertEqual(result['items'][0]['episode_id'], 2)
        self.assertIn('T10:00:', result['items'][0]['starts_at'])
        self.assertEqual(result['gaps'][0]['from'], start.isoformat())

    def test_generation_resumes_after_rerun_window_without_matching_title(self):
        start = datetime(2026, 11, 30, 1, tzinfo=MOSCOW)
        rules = [{'weekday': 0, 'start': '01:00', 'end': '06:00', 'title_id': 1}]
        result = preview_plan(start, 1, [1, 2], 2, [row(1, 1), row(2, 2), row(3, 2)],
                              [Episode(2, 2, 2, 1, 3600)], set(), {}, rules=rules)
        self.assertEqual(result['items'][0]['kind'], 'episode')
        self.assertIn('T06:00:', result['items'][0]['starts_at'])

    def test_overlapping_and_unselected_rules_are_rejected(self):
        start = datetime(2026, 11, 30, 8, tzinfo=MOSCOW)
        base = {'weekday': 0, 'start': '08:00', 'end': '12:00', 'title_id': 1}
        for rules in ([base, {**base, 'start': '11:00'}], [{**base, 'title_id': 2}]):
            with self.subTest(rules=rules), self.assertRaises(ValueError):
                preview_plan(start, 1, [1], 2, [row(1, 1)], [], set(), {}, rules=rules)

    def test_full_day_rule_filters_repeats_to_selected_title(self):
        start = datetime(2026, 11, 30, 1, tzinfo=MOSCOW)
        catalog = [row(1, 1), row(2, 2), row(3, 1), row(4, 2)]
        aired = [Episode(1, 1, 1, 1, 3600), Episode(2, 2, 2, 1, 3600)]
        rules = [{'weekday': 0, 'start': '00:00', 'end': '24:00', 'title_id': 2}]
        result = preview_plan(start, 1, [1, 2], 2, catalog, aired, set(), {}, rules=rules)
        self.assertEqual({item['episode_id'] for item in result['items'] if item['kind'] == 'rerun'}, {2})

    def test_templates_are_persisted_and_can_be_removed(self):
        from app.admin_api import (GeneratorTemplateBody, delete_generator_template,
                                   get_generator_templates, post_generator_template)
        from tests.test_fresh_channel import Connection
        connection = Connection()
        self.addCleanup(connection.db.close)
        connection.db.execute('CREATE TABLE generator_templates (id INTEGER PRIMARY KEY, name TEXT, settings_json TEXT)')

        @contextmanager
        def transaction():
            yield connection

        with patch('app.admin_api.transaction', transaction), patch('app.admin_api.catalog_episodes', return_value=[row(1, 1)]):
            saved = post_generator_template(GeneratorTemplateBody(name='  День тайтла  ', days=1, title_ids=[1], block_size=4))
            templates = get_generator_templates()['templates']
            self.assertEqual(templates, [{'id': saved['id'], 'name': 'День тайтла',
                                          'settings': {'days': 1, 'title_ids': [1], 'block_size': 4, 'rules': []}}])
            delete_generator_template(saved['id'])
            self.assertEqual(get_generator_templates()['templates'], [])

    def test_publish_preserves_current_and_rejects_changed_preview(self):
        from app.admin_api import GeneratorPreviewBody, GeneratorPublishBody, post_generator_preview, post_generator_publish
        from app.plan_store import _insert_publication
        from app.playout import playout
        from fastapi import HTTPException
        from tests.test_fresh_channel import Connection
        connection = Connection()
        self.addCleanup(connection.db.close)
        connection.db.executescript('''
            ALTER TABLE episodes ADD COLUMN display_name TEXT;
            ALTER TABLE seasons ADD COLUMN display_name TEXT;
            ALTER TABLE seasons ADD COLUMN folder_name TEXT;
            ALTER TABLE seasons ADD COLUMN sort_order INTEGER;
            CREATE TABLE episode_names (title_id INTEGER, season_position INTEGER, episode_number INTEGER, display_name TEXT);
            INSERT INTO titles (id, display_name, folder_name) VALUES (1, 'Тайтл', 'title');
            INSERT INTO seasons (id, title_id, display_name, folder_name, sort_order) VALUES (1, 1, 'Сезон', 'season', 1);
        ''')
        connection.db.executemany('INSERT INTO episodes (id, season_id, relative_path, episode_number) VALUES (?, 1, ?, ?)',
                                  [(number, f'{number}.mp4', number) for number in [100, *range(1, 25)]])
        start = (datetime.now(MOSCOW) + timedelta(days=1)).replace(hour=6, minute=0, second=0, microsecond=0)
        now = start - timedelta(hours=1)
        publication = _insert_publication(connection, 'auto', now, None, None)
        connection.db.execute("INSERT INTO plan_slots VALUES (1, ?, ?, ?, 'episode', 100, NULL)",
                              (publication, now.replace(tzinfo=None), start.replace(tzinfo=None)))
        current = {'id': 1, 'publication_id': publication, 'kind': 'episode', 'episode_id': 100,
                   'starts_at': now.replace(tzinfo=None), 'ends_at': start.replace(tzinfo=None)}
        catalog = [row(100, 1)] + [row(i, 1) for i in range(1, 25)]

        @contextmanager
        def transaction():
            yield connection

        aired = [{'episode_id': 100}]
        with patch('app.admin_api.transaction', transaction), patch('app.admin_api.catalog_episodes', return_value=catalog), \
             patch('app.admin_api.premiere_rows', return_value=aired), patch('app.admin_api.full_rerun_days', return_value=set()), \
             patch('app.admin_api.load_transitions', return_value={}), patch('app.admin_api._invalidate'), \
             patch.object(playout, 'current_slot', current):
            body = GeneratorPreviewBody(start=start, days=1, title_ids=[1], block_size=2)
            preview = post_generator_preview(body)
            self.assertTrue(preview['can_publish'])
            payload = GeneratorPublishBody(**body.model_dump(), revision=preview['revision'])
            catalog[1]['duration_sec'] = 1800
            incomplete = post_generator_preview(body)
            self.assertTrue(incomplete['requires_ack'])
            with self.assertRaises(HTTPException):
                post_generator_publish(GeneratorPublishBody(**body.model_dump(), revision=incomplete['revision']))
            with self.assertRaises(HTTPException):
                post_generator_publish(payload)
            self.assertEqual(connection.db.execute('SELECT COUNT(*) FROM plan_slots').fetchone()[0], 1)
            catalog[1]['duration_sec'] = 3600
            post_generator_publish(payload)
            slots = connection.db.execute('SELECT id, episode_id FROM plan_slots ORDER BY starts_at').fetchall()
            self.assertEqual(slots[0]['id'], 1)
            self.assertEqual(slots[0]['episode_id'], 100)
            self.assertGreater(len(slots), 1)
            self.assertEqual(connection.db.execute('SELECT active_variant FROM channel_state').fetchone()[0], 'queue')
            from app.guide import load_guide
            guide = load_guide(connection, now, 2)
            self.assertTrue(any(item['title'] == 'Тайтл' and item['episode'] != 100 for item in guide['items']))
            catalog[1]['duration_sec'] = 1800
            incomplete = post_generator_preview(body)
            self.assertTrue(incomplete['requires_ack'])
            post_generator_publish(GeneratorPublishBody(**body.model_dump(), revision=incomplete['revision'], accept_incomplete=True))

    def test_publish_without_current_starts_playout_after_explicit_acceptance(self):
        from app.admin_api import GeneratorPreviewBody, GeneratorPublishBody, post_generator_preview, post_generator_publish
        from app.playout import playout
        from tests.test_fresh_channel import Connection
        connection = Connection()
        self.addCleanup(connection.db.close)
        start = datetime.now(MOSCOW) + timedelta(minutes=10)
        @contextmanager
        def transaction():
            yield connection
        with patch('app.admin_api.transaction', transaction), patch('app.admin_api.catalog_episodes', return_value=[row(1, 1)]), \
             patch('app.admin_api.premiere_rows', return_value=[]), patch('app.admin_api.full_rerun_days', return_value=set()), \
             patch('app.admin_api.load_transitions', return_value={}), patch('app.admin_api._invalidate') as invalidate, \
             patch.object(playout, 'current_slot', None):
            body = GeneratorPreviewBody(start=start, days=1, title_ids=[1], block_size=2)
            preview = post_generator_preview(body)
            self.assertTrue(preview['can_publish'])
            self.assertTrue(preview['waiting_for_start'])
            post_generator_publish(GeneratorPublishBody(**body.model_dump(), revision=preview['revision'], accept_incomplete=True))
            self.assertEqual(connection.db.execute('SELECT COUNT(*) FROM plan_slots').fetchone()[0], 1)
            invalidate.assert_called_once_with(publish=True)
