import re
from io import BytesIO
from pathlib import PurePath

import openpyxl
import xlrd


def parse_workbook(filename: str, data: bytes) -> tuple[str, list[tuple[int, int, str]]]:
    name = PurePath(filename.replace('\\', '/')).name
    title, extension = name.rsplit('.', 1) if '.' in name else ('', '')
    title = title.strip()
    if not title or len(title) > 512 or extension.lower() not in ('xlsx', 'xls'):
        raise ValueError('Выберите файл Excel .xlsx или .xls с названием сериала в имени')
    try:
        if extension.lower() == 'xlsx':
            book = openpyxl.load_workbook(BytesIO(data), read_only=True, data_only=True)
            try:
                if len(book.worksheets) > 200 or any(sheet.max_row is not None and sheet.max_row > 100000 for sheet in book.worksheets):
                    raise ValueError('В книге слишком много листов или строк')
                sheets = []
                for sheet in book.worksheets:
                    rows = list(sheet.iter_rows(max_row=100001, max_col=2, values_only=True))
                    if len(rows) > 100000:
                        raise ValueError('В книге слишком много листов или строк')
                    sheets.append((sheet.title, rows))
            finally:
                book.close()
        else:
            book = xlrd.open_workbook(file_contents=data)
            if book.nsheets > 200 or any(sheet.nrows > 100000 for sheet in book.sheets()):
                raise ValueError('В книге слишком много листов или строк')
            sheets = [(sheet.name, [sheet.row_values(i, end_col=min(sheet.ncols, 2)) for i in range(sheet.nrows)]) for sheet in book.sheets()]
    except ValueError:
        raise
    except Exception as error:
        raise ValueError('Не удалось прочитать файл Excel') from error
    if not sheets or len(sheets) > 200:
        raise ValueError('В книге должно быть от 1 до 200 листов')
    result = []
    for position, (sheet_name, rows) in enumerate(sheets):
        numbers = set()
        for row_number, row in enumerate(rows, 1):
            first = row[0] if row else None
            second = row[1] if len(row) > 1 else None
            if first is None or str(first).strip() == '':
                if second is not None and str(second).strip():
                    raise ValueError(f'Лист «{sheet_name}», строка {row_number}: указан заголовок без номера серии')
                continue
            text = str(first).strip()
            match = re.fullmatch(r'(?:серия\s*)?(\d+)(?:\.0)?', text, re.IGNORECASE)
            if not match:
                if row_number == 1 and text.casefold() in ('серия', 'номер серии', 'номер'):
                    continue
                raise ValueError(f'Лист «{sheet_name}», строка {row_number}: ожидается номер вида «Серия 1»')
            number = int(match.group(1))
            if number < 1 or number > 100000 or number in numbers:
                raise ValueError(f'Лист «{sheet_name}», строка {row_number}: неверный или повторный номер серии')
            numbers.add(number)
            label = str(second).strip() if second is not None else ''
            label = label or f'Серия {number}'
            if len(label) > 512:
                raise ValueError(f'Лист «{sheet_name}», строка {row_number}: название длиннее 512 символов')
            result.append((position, number, label))
            if len(result) > 100000:
                raise ValueError('В книге слишком много серий')
    if not result:
        raise ValueError('В книге нет серий')
    return title, result


def import_names(connection, title_id: int, title: str, rows: list[tuple[int, int, str]]) -> None:
    with connection.cursor() as cursor:
        cursor.execute('SELECT id FROM titles WHERE id = %s', (title_id,))
        if cursor.fetchone() is None:
            raise ValueError('Сериал не найден в каталоге')
        cursor.execute('UPDATE titles SET display_name = %s WHERE id = %s', (title, title_id))
        cursor.execute('DELETE FROM episode_names WHERE title_id = %s', (title_id,))
        for position, number, label in rows:
            cursor.execute('INSERT INTO episode_names (title_id, season_position, episode_number, display_name) VALUES (%s, %s, %s, %s)', (title_id, position, number, label))
