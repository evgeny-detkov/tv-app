from datetime import datetime, time, timedelta

from app.clock import to_moscow
from app.schedule import Episode, block_sequence, duplicate_violation, lay_plan, season_mix_violation


def parse_rules(rules: list[dict], title_ids: list[int]) -> list[tuple[int, int, int, int]]:
    parsed = []
    for rule in rules:
        try:
            day, title = int(rule['weekday']), int(rule['title_id'])
            start, end = rule['start'], rule['end']
            def minutes(value):
                parts = value.split(':')
                if len(parts) != 2 or any(len(part) != 2 or not part.isdigit() for part in parts):
                    raise ValueError()
                hour, minute = map(int, parts)
                if hour > 24 or minute > 59 or (hour == 24 and minute):
                    raise ValueError()
                return hour * 60 + minute
            left, right = minutes(start), minutes(end)
        except (KeyError, TypeError, ValueError, AttributeError) as error:
            raise ValueError('Некорректное правило дня или времени') from error
        if day not in range(7) or title not in title_ids or left >= right or left == 1440:
            raise ValueError('Укажите выбранный тайтл и непустой интервал внутри суток')
        if any(d == day and left < r and right > l for d, l, r, _ in parsed):
            raise ValueError('Правила одного дня не должны пересекаться')
        parsed.append((day, left, right, title))
    return parsed


class RuleSelector:
    def __init__(self, lanes, block_size, rules, manual=None):
        self.lanes = lanes
        self.rules = rules
        self.block_size = block_size
        self.indexes = {title: 0 for title in lanes}
        self.manual = manual
        self.manual_index = 0
        self.key = None
        self.position = 0
        self.taken = 0
        self.candidate = None
        self.failures = []

    def record_gap(self, start, end, reason):
        self.failures.append({'from': start.isoformat(), 'to': end.isoformat(), 'reason': reason})

    def allowed(self, moment):
        minute = moment.hour * 60 + moment.minute
        for day, left, right, title in self.rules:
            if moment.weekday() == day and left <= minute < right:
                return (title,)
        return tuple(self.lanes)

    def allows(self, moment, title_id):
        return title_id in self.allowed(moment)

    def next_change(self, moment):
        candidates = []
        for offset in range(8):
            day = moment.date() + timedelta(days=offset)
            midnight = datetime.combine(day, time.min, tzinfo=moment.tzinfo)
            for weekday, left, right, _ in self.rules:
                if day.weekday() == weekday:
                    candidates.extend([midnight + timedelta(minutes=left), midnight + timedelta(minutes=right)])
        return min((value for value in candidates if value > moment), default=None)

    def peek(self, moment):
        allowed = self.allowed(moment)
        if allowed != self.key:
            self.key, self.position, self.taken = allowed, 0, 0
        if self.manual is not None:
            if self.manual_index >= len(self.manual):
                return None
            episode = self.manual[self.manual_index]
            return episode if episode.title_id in allowed else None
        for _ in allowed:
            title = allowed[self.position % len(allowed)]
            if self.indexes[title] < len(self.lanes[title]):
                self.candidate = title
                return self.lanes[title][self.indexes[title]]
            self.position += 1
            self.taken = 0
        return None

    def commit(self):
        if self.manual is not None:
            self.manual_index += 1
            return
        title = self.candidate
        self.indexes[title] += 1
        self.taken += 1
        if self.taken >= self.block_size or self.indexes[title] >= len(self.lanes[title]):
            self.position += 1
            self.taken = 0


def intersects_rerun_window(start: datetime, until: datetime, rerun_days: set) -> bool:
    day = start.date()
    while day <= until.date():
        midnight = datetime.combine(day, time.min, tzinfo=start.tzinfo)
        left = midnight if day in rerun_days else midnight + timedelta(hours=1)
        right = midnight + timedelta(days=1) if day in rerun_days else midnight + timedelta(hours=6)
        if left < until and right > start:
            return True
        day += timedelta(days=1)
    return False


def preview_plan(start: datetime, days: int, title_ids: list[int], block_size: int,
                 catalog: list[dict], aired: list[Episode], rerun_days: set,
                 transitions: dict, episode_ids: list[int] | None = None,
                 previous_episode: Episode | None = None, continuing_rerun: bool = False,
                 rules: list[dict] | None = None, end: datetime | None = None) -> dict:
    """Build a read-only preview; no publication or persistent state is changed."""
    start = to_moscow(start)
    if not 1 <= days <= 14:
        raise ValueError("Период должен составлять от 1 до 14 суток")
    if block_size not in (2, 3, 4):
        raise ValueError("В блоке может быть 2, 3 или 4 серии")
    if not title_ids or len(title_ids) != len(set(title_ids)):
        raise ValueError("Выберите хотя бы один тайтл без повторений")
    parsed_rules = parse_rules(rules or [], title_ids)

    by_title = {title_id: [] for title_id in title_ids}
    known_titles = {row['title_id'] for row in catalog}
    if any(title_id not in known_titles for title_id in title_ids):
        raise ValueError("Один из выбранных тайтлов отсутствует в каталоге")
    aired_ids = {episode.episode_id for episode in aired}
    rows_by_id = {row['episode_id']: row for row in catalog}
    for row in catalog:
        if (row['title_id'] not in by_title or row['episode_id'] in aired_ids
                or not row['present'] or not row['duration_sec'] or row['duration_sec'] <= 0):
            continue
        by_title[row['title_id']].append(Episode(row['episode_id'], row['title_id'],
            row['season_id'], row['season_sort'], float(row['duration_sec'])))
    until = to_moscow(end) if end is not None else start + timedelta(days=days)
    if until <= start or until > start + timedelta(days=14):
        raise ValueError('Окончание должно быть позже начала и не более чем через 14 суток')
    selected_aired = [episode for episode in aired if episode.title_id in by_title]
    if aired and not selected_aired and intersects_rerun_window(start, until, rerun_days):
        raise ValueError('У выбранных тайтлов нет доступных повторов, хотя архив канала не пуст. Выберите тайтл с повторами или измените период.')
    source = block_sequence(list(by_title.values()), block_size)
    chosen = None
    if episode_ids is not None:
        available = {episode.episode_id: episode for lane in by_title.values() for episode in lane}
        if any(episode_id not in available for episode_id in episode_ids):
            raise ValueError('Серия недоступна, уже выходила в эфир или не принадлежит выбранным тайтлам')
        chosen = [available[episode_id] for episode_id in episode_ids]
        violation = duplicate_violation(chosen) or season_mix_violation(chosen)
        if violation:
            raise ValueError(violation)
        source = iter(chosen)
    selector = RuleSelector(by_title, block_size, parsed_rules, chosen) if parsed_rules else None
    slots = lay_plan(start, source,
                     selected_aired,
                     rerun_days, transitions, until, previous_episode=previous_episode,
                     continuing_rerun=continuing_rerun, selector=selector)
    items = []
    gaps = []
    cursor = start
    for slot in slots:
        if slot.starts_at > cursor and cursor < until:
            gaps.append({'from': cursor.isoformat(), 'to': min(slot.starts_at, until).isoformat()})
        cursor = max(cursor, slot.ends_at)
        row = rows_by_id.get(slot.episode_id, {})
        items.append({'kind': slot.kind, 'starts_at': slot.starts_at.isoformat(),
                      'ends_at': slot.ends_at.isoformat(), 'episode_id': slot.episode_id,
                      'title': row.get('title_name'), 'episode': row.get('episode_number'),
                      'season': row.get('season_name'),
                      'branding_file': slot.branding_file})
    if cursor < until:
        gaps.append({'from': cursor.isoformat(), 'to': until.isoformat()})
    warnings = []
    violations = []
    if selector:
        for slot in slots:
            if slot.kind in ('episode', 'rerun') and not selector.allows(slot.starts_at, slot.title_id):
                violations.append(f'Серия {slot.episode_id} начинается в {slot.starts_at.isoformat()} вне правила тайтла.')
    if gaps:
        warnings.append('Не весь период заполнен: проверьте доступность серий, правила времени и границы окон повторов.')
    if cursor > until:
        warnings.append('Последний ролик выходит за границу выбранного периода.')
    if not aired:
        warnings.append('Архив премьер пуст: по действующему правилу в окно повтора идут премьеры.')
    return {'from': start.isoformat(), 'to': until.isoformat(), 'items': items,
            'gaps': gaps, 'warnings': warnings, 'violations': violations,
            'diagnostics': selector.failures if selector else []}
