import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.catalog import list_titles, scan_catalog


class Cursor:
    def __init__(self, connection):
        self.cursor = connection.cursor()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.cursor.close()

    def execute(self, sql, params=()):
        if 'INSERT INTO titles' in sql:
            sql = 'INSERT INTO titles (folder_name, sort_order) VALUES (?, ?) ON CONFLICT(folder_name) DO UPDATE SET sort_order=excluded.sort_order'
        elif 'INSERT INTO seasons' in sql:
            sql = 'INSERT INTO seasons (title_id, folder_name, season_number, sort_order) VALUES (?, ?, ?, ?) ON CONFLICT(title_id, folder_name) DO UPDATE SET season_number=excluded.season_number, sort_order=excluded.sort_order'
        self.cursor.execute(sql.replace('%s', '?'), params)

    def fetchone(self):
        row = self.cursor.fetchone()
        return dict(row) if row else None

    def fetchall(self):
        return [dict(row) for row in self.cursor.fetchall()]


class Connection:
    def __init__(self):
        self.db = sqlite3.connect(':memory:')
        self.db.row_factory = sqlite3.Row
        self.db.executescript('''
            CREATE TABLE titles (id INTEGER PRIMARY KEY, folder_name TEXT UNIQUE, display_name TEXT, sort_order INTEGER);
            CREATE TABLE seasons (id INTEGER PRIMARY KEY, title_id INTEGER, folder_name TEXT, display_name TEXT, season_number INTEGER, sort_order INTEGER, UNIQUE(title_id, folder_name));
            CREATE TABLE episodes (id INTEGER PRIMARY KEY, season_id INTEGER, file_name TEXT, relative_path TEXT, episode_number INTEGER, duration_sec REAL, duration_override_sec REAL, display_name TEXT, present INTEGER);
            CREATE TABLE episode_names (title_id INTEGER, season_position INTEGER, episode_number INTEGER, display_name TEXT, PRIMARY KEY(title_id, season_position, episode_number));
        ''')

    def cursor(self):
        return Cursor(self.db)


class CatalogRefreshTests(unittest.TestCase):
    def test_refresh_hides_removed_files_and_directories_but_retains_history(self):
        connection = Connection()
        self.addCleanup(connection.db.close)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            season = root / 'Show' / 'Season 1'
            season.mkdir(parents=True)
            episode = season / 'episode.mp4'
            episode.touch()
            empty_title = root / 'Empty'
            empty_title.mkdir()
            with patch('app.catalog.CATALOG_DIR', root), patch('app.catalog.probe_duration_sec', return_value=60):
                self.assertEqual(scan_catalog(connection, root), {'titles': 2, 'seasons': 1, 'episodes': 1})
                episode_id = next(t for t in list_titles(connection) if t['name'] == 'Show')['seasons'][0]['episodes'][0]['id']
                episode.unlink()
                self.assertEqual(scan_catalog(connection, root), {'titles': 2, 'seasons': 1, 'episodes': 0})
                self.assertEqual(next(t for t in list_titles(connection) if t['name'] == 'Show')['seasons'][0]['episodes'], [])
                season.rmdir()
                empty_title.rmdir()
                self.assertEqual(scan_catalog(connection, root), {'titles': 1, 'seasons': 0, 'episodes': 0})
                self.assertEqual([t['name'] for t in list_titles(connection)], ['Show'])
                self.assertEqual(list_titles(connection)[0]['seasons'], [])
                self.assertEqual(connection.db.execute('SELECT present FROM episodes WHERE id = ?', (episode_id,)).fetchone()[0], 0)
                season.mkdir()
                episode.touch()
                scan_catalog(connection, root)
                self.assertEqual(list_titles(connection)[0]['seasons'][0]['episodes'][0]['id'], episode_id)

