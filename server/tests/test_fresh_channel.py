import sqlite3
import unittest
from datetime import datetime
from pathlib import Path

from app.clock import MOSCOW
from app.plan_store import _insert_publication, extend_auto
from app.playout import _next_slot


class Cursor:
    def __init__(self, connection):
        self.cursor = connection.cursor()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.cursor.close()

    def execute(self, sql, params=()):
        self.cursor.execute(sql.replace('%s', '?'), params)
        self.lastrowid = self.cursor.lastrowid

    def fetchall(self):
        return [dict(row) for row in self.cursor.fetchall()]

    def fetchone(self):
        row = self.cursor.fetchone()
        return dict(row) if row else None


class Connection:
    def __init__(self):
        self.db = sqlite3.connect(':memory:', detect_types=sqlite3.PARSE_DECLTYPES)
        self.db.row_factory = sqlite3.Row
        self.db.executescript('''
            CREATE TABLE channel_state (id INTEGER PRIMARY KEY, active_variant TEXT, active_publication_id INTEGER);
            CREATE TABLE plan_publications (id INTEGER PRIMARY KEY, variant TEXT, published_at TIMESTAMP, horizon TEXT, note TEXT);
            CREATE TABLE plan_slots (id INTEGER PRIMARY KEY, publication_id INTEGER, starts_at TIMESTAMP, ends_at TIMESTAMP, kind TEXT, episode_id INTEGER, branding_file TEXT);
            CREATE TABLE episodes (id INTEGER PRIMARY KEY, season_id INTEGER, relative_path TEXT, episode_number INTEGER);
            CREATE TABLE seasons (id INTEGER PRIMARY KEY, title_id INTEGER);
            CREATE TABLE titles (id INTEGER PRIMARY KEY, display_name TEXT, folder_name TEXT);
        ''')
        self.initialize_channel()

    def initialize_channel(self):
        schema = (Path(__file__).resolve().parents[1] / 'schema.sql').read_text(encoding='utf-8')
        for statement in schema.split(';'):
            if statement.strip().upper().startswith('INSERT IGNORE INTO CHANNEL_STATE'):
                self.db.execute(statement.replace('INSERT IGNORE', 'INSERT OR IGNORE'))

    def cursor(self):
        return Cursor(self.db)


class FreshChannelTests(unittest.TestCase):
    def test_published_queue_becomes_available_to_playout_on_fresh_database(self):
        connection = Connection()
        self.addCleanup(connection.db.close)
        now = datetime(2026, 11, 29, 12, tzinfo=MOSCOW)
        publication = _insert_publication(connection, 'queue', now, None, None)
        connection.db.execute("INSERT INTO plan_slots VALUES (1, ?, ?, ?, 'episode', NULL, 'clip.mp4')", (publication, '2026-11-29 12:00:00', '2026-11-29 13:00:00'))
        self.assertFalse(extend_auto(connection, now))
        self.assertEqual(_next_slot(connection, now)['id'], 1)

    def test_schema_initialization_preserves_existing_publication(self):
        connection = Connection()
        self.addCleanup(connection.db.close)
        connection.db.execute("UPDATE channel_state SET active_variant = 'queue', active_publication_id = 6 WHERE id = 1")
        connection.initialize_channel()
        self.assertEqual(connection.db.execute('SELECT active_publication_id FROM channel_state WHERE id = 1').fetchone()[0], 6)
