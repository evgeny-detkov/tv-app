from datetime import datetime, timedelta
import hashlib
import json
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from app.ai_client import request_episode_ids
from app.clock import HORIZON_DAYS, MOSCOW
from app.db import transaction
from app.episode_import import import_names, parse_workbook
from app.guide import load_guide
from app.generator import preview_plan
from app.plan_store import (
    catalog_episodes,
    full_rerun_days,
    future_plan,
    latest_draft,
    list_branding,
    list_transitions,
    load_transitions,
    _insert_slots,
    _insert_publication,
    premiere_rows,
    publish_auto,
    publish_draft,
    publish_queue,
    queue_ids,
    replace_rerun_days,
    replace_future_plan,
    replace_transitions,
    save_draft,
    save_queue,
    set_title_order,
    update_duration,
    update_label,
    validate_draft,
)
from app.playout import playout
from app.schedule import Episode, Slot

router = APIRouter(prefix="/api/admin")


class QueueBody(BaseModel):
    episode_ids: list[int] = Field(default_factory=list)


class FuturePlanBody(QueueBody):
    revision: str


class RerunDaysBody(BaseModel):
    dates: list[str] = Field(default_factory=list)


class TransitionItem(BaseModel):
    kind: str
    file_name: str


class TransitionsBody(BaseModel):
    same_title: list[TransitionItem] = Field(default_factory=list)
    between_titles: list[TransitionItem] = Field(default_factory=list)
    rerun_edge: list[TransitionItem] = Field(default_factory=list)


class TitleOrderBody(BaseModel):
    ids: list[int]


class LabelBody(BaseModel):
    display_name: str | None = None


class EpisodeBody(BaseModel):
    display_name: str | None = None
    duration_sec: float | None = None


class DraftBody(BaseModel):
    horizon: str


class GeneratorRule(BaseModel):
    model_config = ConfigDict(extra='forbid')
    weekday: int = Field(ge=0, le=6)
    start: str
    end: str
    title_id: int


class GeneratorPreviewBody(BaseModel):
    start: datetime
    end: datetime | None = None
    days: int = 1
    title_ids: list[int]
    block_size: int = 2
    episode_ids: list[int] | None = None
    rules: list[GeneratorRule] = Field(default_factory=list, max_length=100)


class GeneratorTemplateBody(BaseModel):
    name: str
    days: int = Field(ge=1, le=14)
    title_ids: list[int] = Field(min_length=1)
    block_size: int = Field(ge=2, le=4)
    rules: list[GeneratorRule] = Field(default_factory=list, max_length=100)


class GeneratorPublishBody(GeneratorPreviewBody):
    revision: str
    accept_incomplete: bool = False


class GeneratorImportBody(BaseModel):
    model_config = ConfigDict(extra='forbid')

    format: Literal['tv-app-generator-plan']
    version: Literal[1]
    start: datetime
    end: datetime | None = None
    days: int = Field(default=1, ge=1, le=14)
    title_ids: list[int] = Field(min_length=1, max_length=1000)
    block_size: Literal[2, 3, 4] = 2
    episode_ids: list[int] | None = Field(default=None, min_length=1, max_length=20000)
    rules: list[GeneratorRule] = Field(default_factory=list, max_length=100)

    @field_validator('start', 'end')
    @classmethod
    def moscow_offset_required(cls, value):
        if value is not None and value.utcoffset() != timedelta(hours=3):
            raise ValueError('Укажите время Москвы с часовым поясом +03:00')
        return value


def _call(action):
    try:
        with playout.edit_lock:
            with transaction() as connection:
                return action(connection)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


def _invalidate(publish: bool = False) -> None:
    from app.playout import GUIDE_KEY, redis_client

    try:
        redis_client.delete(GUIDE_KEY)
    except Exception:
        pass
    if publish:
        playout.start()


def _generator_preview(connection, body: GeneratorPreviewBody, current: dict | None) -> dict:
    rows = catalog_episodes(connection)
    by_id = {row['episode_id']: row for row in rows}
    aired = []
    history = premiere_rows(connection)
    for entry in history:
        row = by_id.get(entry['episode_id'])
        if row and row['present'] and row['duration_sec'] and row['duration_sec'] > 0:
            aired.append(Episode(row['episode_id'], row['title_id'], row['season_id'],
                                 row['season_sort'], float(row['duration_sec'])))
    if history and not aired:
        raise ValueError('Архив премьер существует, но в нём нет доступных серий с известной длительностью.')
    previous = None
    continuing_rerun = False
    if current and body.start == current['ends_at'].replace(tzinfo=MOSCOW):
        previous_row = by_id.get(current.get('episode_id'))
        if previous_row and current['kind'] in ('episode', 'rerun'):
            previous = Episode(previous_row['episode_id'], previous_row['title_id'], previous_row['season_id'],
                               previous_row['season_sort'], float(previous_row['duration_sec'] or 0))
        continuing_rerun = current['kind'] == 'rerun'
    result = preview_plan(body.start, body.days, body.title_ids, body.block_size, rows,
                          aired, full_rerun_days(connection), load_transitions(connection), body.episode_ids,
                          previous, continuing_rerun, [rule.model_dump() for rule in body.rules], body.end)
    snapshot = future_plan(connection, datetime.now(MOSCOW), current)
    parameters = body.model_dump(mode='json', exclude={'revision', 'accept_incomplete'})
    token_data = {'settings': parameters, 'plan': result, 'future_revision': snapshot['revision']}
    result['revision'] = hashlib.sha256(json.dumps(token_data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    result['can_publish'] = False
    result['requires_ack'] = False
    result['publish_reason'] = 'Начало должно совпадать с концом текущего ролика. Используйте кнопку «Ближайшее начало».'
    after_current = current and snapshot['revision'] and body.start == current['ends_at'].replace(tzinfo=MOSCOW)
    waiting = current is None and body.start > datetime.now(MOSCOW)
    result['waiting_for_start'] = bool(waiting)
    if after_current or waiting:
        if result['violations'] or not result['items']:
            result['publish_reason'] = 'Исправьте нарушения правил и добавьте серии перед публикацией.'
        else:
            result['can_publish'] = True
            result['publish_reason'] = ''
            result['requires_ack'] = bool(waiting or result['gaps'] or datetime.fromisoformat(result['items'][-1]['ends_at']) > datetime.fromisoformat(result['to']))
    return result


@router.get('/generator/current-start')
def generator_current_start():
    with playout.edit_lock:
        current = playout.current_slot
        if not current:
            start = (datetime.now(MOSCOW) + timedelta(minutes=2)).replace(second=0, microsecond=0)
            return {'start': start.isoformat(), 'waiting': True}
        return {'start': current['ends_at'].replace(tzinfo=MOSCOW).isoformat()}


@router.post('/generator/preview')
def post_generator_preview(body: GeneratorPreviewBody):
    with playout.edit_lock:
        return _call(lambda connection: _generator_preview(connection, body, playout.current_slot))


@router.get('/generator/catalog-export')
def get_generator_catalog_export():
    def build(connection):
        rows = catalog_episodes(connection)
        history = premiere_rows(connection)
        aired_ids = {entry['episode_id'] for entry in history}
        titles = {}
        for row in rows:
            title = titles.setdefault(row['title_id'], {'id': row['title_id'], 'name': row['title_name'], 'seasons': {}})
            season = title['seasons'].setdefault(row['season_id'], {'id': row['season_id'], 'name': row.get('season_name'),
                                                                    'order': row['season_sort'], 'episodes': []})
            duration = float(row['duration_sec']) if row['duration_sec'] is not None else None
            season['episodes'].append({'id': row['episode_id'], 'number': row['episode_number'],
                                       'name': row.get('episode_name') or f"Серия {row['episode_number']}",
                                       'duration_sec': duration, 'present': bool(row['present']),
                                       'aired': row['episode_id'] in aired_ids,
                                       'available_for_premiere': bool(row['present'] and duration and duration > 0 and row['episode_id'] not in aired_ids)})
        for title in titles.values():
            title['seasons'] = list(title['seasons'].values())
        current = playout.current_slot
        start = (current['ends_at'].replace(tzinfo=MOSCOW) if current else
                 (datetime.now(MOSCOW) + timedelta(minutes=3)).replace(second=0, microsecond=0))
        playable = [row for row in rows if row['present'] and row['duration_sec'] and row['duration_sec'] > 0
                    and row['episode_id'] not in aired_ids]
        example_ids = [row['episode_id'] for row in playable[:4]]
        example_titles = list(dict.fromkeys(row['title_id'] for row in playable[:4]))
        example = {'format': 'tv-app-generator-plan', 'version': 1, 'start': start.isoformat(),
                   'end': (start + timedelta(days=1)).isoformat(), 'days': 1,
                   'title_ids': example_titles, 'block_size': 2, 'rules': []}
        if example_ids:
            example['episode_ids'] = example_ids
        transitions = load_transitions(connection)
        return {
            'format': 'tv-app-catalog', 'version': 1, 'exported_at': datetime.now(MOSCOW).isoformat(),
            'timezone': 'Europe/Moscow',
            'instructions': [
                'Сформируйте один JSON-объект по образцу plan_example; не добавляйте другие поля.',
                'Используйте только ID из этого каталога; title_ids задаёт выбранные тайтлы.',
                'episode_ids — порядок премьерных серий: только available_for_premiere=true, без повторений и возврата к предыдущему сезону. Укажите все желаемые серии или опустите поле для автоматического выбора.',
                'Сервер сам рассчитывает время серий, повторы и переходы; не задавайте времена отдельных серий и не включайте повторные серии в episode_ids.',
                'start и end — ISO 8601 с часовым поясом Москвы +03:00; период не более 14 суток. При действующем эфире публикация начинается после текущего ролика и может потребовать пересчёта.',
                'rules — необязательные правила {weekday,start,end,title_id}: weekday 0–6 от понедельника, время HH:MM, конец суток 24:00. Правила одного дня не пересекаются.',
                'block_size 2, 3 или 4 используется при автоматическом выборе; при заданном episode_ids порядок задаётся списком.',
                'После импорта оператор проверяет план и отдельно публикует его; противоречащий правилам или не помещающийся в период список будет отклонён.'
            ],
            'broadcast': {'premiere_window': '06:00–01:00 Europe/Moscow', 'night_rerun_window': '01:00–06:00 Europe/Moscow',
                          'full_rerun_days': sorted(day.isoformat() for day in full_rerun_days(connection)),
                          'premiere_history': [{'episode_id': entry['episode_id'],
                                                'started_at': (entry['started_at'].replace(tzinfo=MOSCOW).isoformat()
                                                               if isinstance(entry.get('started_at'), datetime) else str(entry.get('started_at') or ''))}
                                               for entry in history],
                          'transitions': {key: [{'kind': clip.kind, 'duration_sec': clip.duration_sec} for clip in clips]
                                          for key, clips in transitions.items()},
                          'suggested_start': start.isoformat()},
            'titles': list(titles.values()), 'plan_example': example,
        }
    return _call(build)


@router.post('/generator/import')
async def post_generator_import(request: Request):
    raw = await request.body()
    if len(raw) > 5 * 1024 * 1024:
        raise HTTPException(status_code=400, detail='Размер JSON не должен превышать 5 МБ')
    try:
        imported = GeneratorImportBody.model_validate_json(raw.decode('utf-8-sig'))
    except UnicodeDecodeError as error:
        raise HTTPException(status_code=400, detail='JSON должен быть в кодировке UTF-8') from error
    except ValidationError as error:
        details = '; '.join(f"{'.'.join(map(str, item['loc'])) or 'JSON'}: {item['msg']}" for item in error.errors()[:5])
        raise HTTPException(status_code=400, detail=f'Некорректная схема: {details}') from error
    body = GeneratorPreviewBody.model_validate(imported.model_dump(exclude={'format', 'version'}))
    def validate(connection):
        result = _generator_preview(connection, body, playout.current_slot)
        if body.episode_ids is not None:
            placed = {item['episode_id'] for item in result['items'] if item['kind'] == 'episode'}
            missing = [episode_id for episode_id in body.episode_ids if episode_id not in placed]
            if missing:
                raise ValueError(f"Серии не размещены в выбранном периоде или противоречат правилам: {', '.join(map(str, missing[:10]))}")
        if result['violations']:
            raise ValueError('; '.join(result['violations'][:5]))
        return {'settings': body.model_dump(mode='json'), 'preview': result}
    return _call(validate)


@router.post('/generator/publish')
def post_generator_publish(body: GeneratorPublishBody):
    with playout.edit_lock:
        def publish(connection):
            current = playout.current_slot
            result = _generator_preview(connection, body, current)
            if result['revision'] != body.revision:
                raise ValueError('Эфир или исходные данные изменились. Рассчитайте план заново.')
            if not result['can_publish'] or body.start <= datetime.now(MOSCOW):
                raise ValueError(result['publish_reason'] or 'Текущий ролик завершился. Рассчитайте план заново.')
            if result['requires_ack'] and not body.accept_incomplete:
                raise ValueError('Подтвердите выпуск с незаполненными интервалами или выходом за границу периода.')
            slots = [Slot(kind=item['kind'], starts_at=datetime.fromisoformat(item['starts_at']),
                          ends_at=datetime.fromisoformat(item['ends_at']), episode_id=item['episode_id'],
                          branding_file=item['branding_file']) for item in result['items']]
            if current:
                publication_id = current['publication_id']
                with connection.cursor() as cursor:
                    cursor.execute('DELETE FROM plan_slots WHERE publication_id = %s AND id != %s AND ends_at > %s',
                                   (publication_id, current['id'], current['ends_at']))
                    cursor.execute("UPDATE channel_state SET active_variant = 'queue' WHERE id = 1")
            else:
                publication_id = _insert_publication(connection, 'queue', datetime.now(MOSCOW), None, 'Генератор плана')
            _insert_slots(connection, publication_id, slots)
            return {'publication_id': publication_id, '_start_playout': current is None}
        result = _call(publish)
    _invalidate(publish=result.pop('_start_playout'))
    return result


@router.get('/generator/templates')
def get_generator_templates():
    with transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('SELECT id, name, settings_json FROM generator_templates ORDER BY name, id')
            rows = cursor.fetchall()
    return {'templates': [{'id': row['id'], 'name': row['name'],
                           'settings': json.loads(row['settings_json']) if isinstance(row['settings_json'], str) else row['settings_json']}
                          for row in rows]}


@router.post('/generator/templates')
def post_generator_template(body: GeneratorTemplateBody):
    name = body.name.strip()
    if not name or len(name) > 200 or len(body.title_ids) != len(set(body.title_ids)):
        raise HTTPException(status_code=400, detail='Укажите название и выберите тайтлы без повторений')
    def save(connection):
        known = {row['title_id'] for row in catalog_episodes(connection)}
        if any(title_id not in known for title_id in body.title_ids):
            raise ValueError('Один из выбранных тайтлов отсутствует в каталоге')
        from app.generator import parse_rules
        rules = [rule.model_dump() for rule in body.rules]
        parse_rules(rules, body.title_ids)
        settings = {'days': body.days, 'title_ids': body.title_ids, 'block_size': body.block_size, 'rules': rules}
        with connection.cursor() as cursor:
            cursor.execute('INSERT INTO generator_templates (name, settings_json) VALUES (%s, %s)',
                           (name, json.dumps(settings, ensure_ascii=False)))
            return {'id': cursor.lastrowid}
    return _call(save)


@router.delete('/generator/templates/{template_id}')
def delete_generator_template(template_id: int):
    def delete(connection):
        with connection.cursor() as cursor:
            cursor.execute('DELETE FROM generator_templates WHERE id = %s', (template_id,))
        return {'ok': True}
    return _call(delete)


@router.post('/titles/{title_id}/episode-names')
async def post_episode_names(title_id: int, request: Request, filename: str):
    data = await request.body()
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(status_code=400, detail='Размер файла не должен превышать 10 МБ')
    try:
        title, rows = parse_workbook(filename, data)
        with transaction() as connection:
            import_names(connection, title_id, title, rows)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    _invalidate()
    return {'title': title, 'episodes': len(rows)}


@router.get("/queue")
def get_queue():
    with transaction() as connection:
        return {"episode_ids": queue_ids(connection)}


@router.get("/future-plan")
def get_future_plan():
    with playout.edit_lock:
        with transaction() as connection:
            return future_plan(connection, datetime.now(MOSCOW), playout.current_slot)


@router.put("/future-plan")
def put_future_plan(body: FuturePlanBody):
    with playout.edit_lock:
        publication_id = _call(lambda connection: replace_future_plan(connection, datetime.now(MOSCOW), playout.current_slot, body.revision, body.episode_ids))
    _invalidate()
    return {"publication_id": publication_id}


@router.put("/queue")
def put_queue(body: QueueBody):
    warnings = _call(lambda connection: save_queue(connection, body.episode_ids))
    return {"episode_ids": body.episode_ids, "warnings": warnings}


@router.post("/publish/queue")
def post_publish_queue():
    publication_id = _call(lambda connection: publish_queue(connection, datetime.now(MOSCOW)))
    _invalidate(publish=True)
    return {"publication_id": publication_id}


@router.post("/publish/auto")
def post_publish_auto():
    publication_id = _call(lambda connection: publish_auto(connection, datetime.now(MOSCOW)))
    _invalidate(publish=True)
    return {"publication_id": publication_id}


@router.get("/plan")
def get_plan(days: int = 14):
    days = min(max(days, 1), 92)
    with transaction() as connection:
        return load_guide(connection, datetime.now(MOSCOW), days)


@router.get("/rerun-days")
def get_rerun_days():
    with transaction() as connection:
        return {"dates": sorted(day.isoformat() for day in full_rerun_days(connection))}


@router.put("/rerun-days")
def put_rerun_days(body: RerunDaysBody):
    return _call(lambda connection: replace_rerun_days(connection, body.dates) or body)


@router.get("/transitions")
def get_transitions():
    with transaction() as connection:
        return list_transitions(connection)


@router.put("/transitions")
def put_transitions(body: TransitionsBody):
    payload = body.model_dump()
    return _call(lambda connection: replace_transitions(connection, payload) or payload)


@router.get("/branding")
def get_branding():
    return {"files": list_branding()}


@router.put("/titles/order")
def put_title_order(body: TitleOrderBody):
    return _call(lambda connection: set_title_order(connection, body.ids) or {"ids": body.ids})


@router.patch("/titles/{title_id}")
def patch_title(title_id: int, body: LabelBody):
    return _call(lambda connection: update_label(connection, "titles", title_id, body.display_name) or {"ok": True})


@router.patch("/seasons/{season_id}")
def patch_season(season_id: int, body: LabelBody):
    return _call(lambda connection: update_label(connection, "seasons", season_id, body.display_name) or {"ok": True})


@router.patch("/episodes/{episode_id}")
def patch_episode(episode_id: int, body: EpisodeBody):
    def apply(connection):
        if "display_name" in body.model_fields_set:
            update_label(connection, "episodes", episode_id, body.display_name)
        if "duration_sec" in body.model_fields_set:
            update_duration(connection, episode_id, body.duration_sec)
        return {"ok": True}

    return _call(apply)


@router.post("/ai/draft")
def post_draft(body: DraftBody):
    if body.horizon not in HORIZON_DAYS:
        raise HTTPException(status_code=400, detail="Горизонт: сутки, неделя, месяц или квартал")
    with transaction() as connection:
        rows = catalog_episodes(connection)
        aired = {row["episode_id"] for row in premiere_rows(connection)}
    payload = {
        "horizon": body.horizon,
        "days": HORIZON_DAYS[body.horizon],
        "rules": [
            "Сезоны одного тайтла не смешиваются: следующий сезон начинается после текущего.",
            "Серия не повторяется.",
            "Уже вышедшие серии не ставятся премьерой.",
        ],
        "episodes": [
            {
                "id": row["episode_id"],
                "title_id": row["title_id"],
                "title": row["title_name"],
                "season_id": row["season_id"],
                "season_sort": row["season_sort"],
                "duration_sec": row["duration_sec"],
                "aired": row["episode_id"] in aired,
            }
            for row in rows
            if row["present"]
        ],
    }
    try:
        comment, episode_ids = request_episode_ids(payload)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    by_id = {row["episode_id"]: row for row in rows}
    chosen = []
    violation = None
    for episode_id in episode_ids:
        row = by_id.get(episode_id)
        if row is None:
            violation = f"Серии {episode_id} нет в каталоге"
            break
        chosen.append(
            Episode(
                episode_id=row["episode_id"],
                title_id=row["title_id"],
                season_id=row["season_id"],
                season_sort=row["season_sort"],
                duration_sec=float(row["duration_sec"] or 0),
            )
        )
    if violation is None:
        violation = validate_draft(chosen, aired)
    with transaction() as connection:
        draft_id = save_draft(connection, body.horizon, comment, episode_ids, violation)
    return {
        "id": draft_id,
        "comment": comment,
        "episode_ids": episode_ids,
        "violation": violation,
    }


@router.get("/ai/draft")
def get_draft():
    with transaction() as connection:
        return latest_draft(connection) or {}


@router.post("/ai/publish")
def post_publish_draft():
    publication_id = _call(lambda connection: publish_draft(connection, datetime.now(MOSCOW)))
    _invalidate(publish=True)
    return {"publication_id": publication_id}
