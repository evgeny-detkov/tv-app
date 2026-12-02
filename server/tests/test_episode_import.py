import unittest
import re
from zipfile import ZipFile
from datetime import datetime
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from openpyxl import Workbook

from app.clock import MOSCOW
from app.episode_import import import_names, parse_workbook
from app.catalog import list_titles, scan_catalog
from app.guide import load_guide
from tests.test_catalog import Connection


def workbook(rows_by_sheet):
    book = Workbook()
    book.remove(book.active)
    for name, rows in rows_by_sheet:
        sheet = book.create_sheet(name)
        for row in rows:
            sheet.append(row)
    output = BytesIO()
    book.save(output)
    return output.getvalue()


class EpisodeImportTests(unittest.TestCase):
    def test_imports_workbook_without_sheet_dimensions(self):
        original = BytesIO(workbook([('Сезон 1', [('Серия 1', 'Пилот')])]))
        output = BytesIO()
        with ZipFile(original) as source, ZipFile(output, 'w') as destination:
            for item in source.infolist():
                data = source.read(item.filename)
                if item.filename.startswith('xl/worksheets/sheet') and item.filename.endswith('.xml'):
                    data = re.sub(rb'<dimension\b[^>]*/>', b'', data)
                destination.writestr(item, data)
        self.assertEqual(parse_workbook('Друзья.xlsx', output.getvalue()), ('Друзья', [(0, 1, 'Пилот')]))

    def test_import_and_guide_include_number_and_fallback(self):
        data = workbook([('Первый', [('Серия 1', 'Пилот'), ('Серия 2', None)]), ('Второй', [('Серия 1', 'Новое начало')])])
        title, rows = parse_workbook('Друзья.xlsx', data)
        self.assertEqual(rows, [(0, 1, 'Пилот'), (0, 2, 'Серия 2'), (1, 1, 'Новое начало')])
        connection = Connection()
        self.addCleanup(connection.db.close)
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for season in ('Season 1', 'Season 2'):
                path = root / 'Friends' / season
                path.mkdir(parents=True)
                (path / 'e1.mp4').touch()
            with patch('app.catalog.CATALOG_DIR', root), patch('app.catalog.probe_duration_sec', return_value=60):
                scan_catalog(connection, root)
                title_id = list_titles(connection)[0]['id']
                import_names(connection, title_id, title, rows)
                show = list_titles(connection)[0]
                self.assertEqual(show['name'], 'Друзья')
                self.assertEqual([s['episodes'][0]['label'] for s in show['seasons']], ['Пилот', 'Новое начало'])
                self.assertEqual(connection.db.execute('SELECT display_name FROM episode_names WHERE season_position=0 AND episode_number=2').fetchone()[0], 'Серия 2')
                connection.db.executescript('''
                    CREATE TABLE channel_state (id INTEGER PRIMARY KEY, active_publication_id INTEGER);
                    CREATE TABLE plan_slots (publication_id INTEGER, starts_at TEXT, ends_at TEXT, kind TEXT, episode_id INTEGER);
                    INSERT INTO channel_state VALUES (1, 1);
                ''')
                episode_id = show['seasons'][0]['episodes'][0]['id']
                connection.db.execute("INSERT INTO plan_slots VALUES (1, '2026-11-29 12:00:00', '2026-11-29 13:00:00', 'episode', ?)", (episode_id,))
                # SQLite stores dates as strings; use the same datetime objects MySQL returns.
                class GuideConnection:
                    def cursor(self):
                        class GuideCursor:
                            def __enter__(self): return self
                            def __exit__(self, *args): pass
                            def execute(self, sql, params):
                                self.rows = connection.db.execute(sql.replace('%s', '?'), params).fetchall()
                            def fetchall(self):
                                return [dict(row, starts_at=datetime.fromisoformat(row['starts_at'])) for row in self.rows]
                        return GuideCursor()
                guide = load_guide(GuideConnection(), datetime(2026, 11, 29, 12, tzinfo=MOSCOW))
                self.assertEqual(guide['items'][0]['display'], 'Друзья. Серия 1. Пилот')
                import_names(connection, title_id, title, [(0, 1, 'Серия 1')])
                guide = load_guide(GuideConnection(), datetime(2026, 11, 29, 12, tzinfo=MOSCOW))
                self.assertEqual(guide['items'][0]['display'], 'Друзья. Серия 1')
                self.assertEqual(connection.db.execute('SELECT COUNT(*) FROM episode_names').fetchone()[0], 1)

    def test_rejects_duplicate_episode_numbers_and_bad_files(self):
        data = workbook([('Сезон 1', [('Серия 1', 'Первый'), ('Серия 1', 'Дубликат')])])
        with self.assertRaisesRegex(ValueError, 'повторный'):
            parse_workbook('Сериал.xlsx', data)
        with self.assertRaises(ValueError):
            parse_workbook('Сериал.xlsx', b'not excel')
