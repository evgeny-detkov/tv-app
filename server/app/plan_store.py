import json
import hashlib
from datetime import datetime, timedelta
from pathlib import Path

from app.catalog import probe_duration_sec
from app.clock import HORIZON_DAYS, MOSCOW, as_wall, auto_horizon_end, to_moscow
from app.config import BRANDING_DIR, CATALOG_DIR
from app.schedule import Clip, Episode, auto_sequence, duplicate_violation, lay_plan, season_mix_violation

BOUNDARIES = ("same_title", "between_titles", "rerun_edge")


def _episode_from_row(row) -> Episode:
    return Episode(
        episode_id=row["episode_id"],
        title_id=row["title_id"],
        season_id=row["season_id"],
        season_sort=row["season_sort"],
        duration_sec=float(row["duration_sec"]),
    )


def _rows(connection, sql, params=()):
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        return cursor.fetchall()


def catalog_episodes(connection) -> list[dict]:
    return _rows(
        connection,
        """
        SELECT
            episodes.id AS episode_id,
            episodes.relative_path,
            episodes.present,
            episodes.episode_number AS episode_number,
            COALESCE(names.display_name, episodes.display_name, '') AS episode_name,
            COALESCE(episodes.duration_override_sec, episodes.duration_sec) AS duration_sec,
            seasons.id AS season_id,
            COALESCE(seasons.display_name, seasons.folder_name) AS season_name,
            seasons.sort_order AS season_sort,
            titles.id AS title_id,
            titles.sort_order AS title_sort,
            COALESCE(titles.display_name, titles.folder_name) AS title_name
        FROM episodes
        JOIN seasons ON seasons.id = episodes.season_id
        JOIN titles ON titles.id = seasons.title_id
        LEFT JOIN episode_names names ON names.title_id = titles.id AND names.season_position = seasons.sort_order AND names.episode_number = episodes.episode_number
        ORDER BY titles.sort_order, seasons.sort_order, episodes.episode_number
        """,
    )


def premiere_rows(connection) -> list[dict]:
    return _rows(
        connection,
        """
        SELECT premieres.episode_id, premieres.started_at
        FROM premieres
        ORDER BY premieres.started_at, premieres.id
        """,
    )


def full_rerun_days(connection) -> set:
    rows = _rows(connection, "SELECT day_date FROM rerun_days")
    return {row["day_date"] for row in rows}


def load_transitions(connection) -> dict[str, list[Clip]]:
    rows = _rows(
        connection,
        """
        SELECT boundary, kind, file_name
        FROM transition_items
        ORDER BY boundary, position
        """,
    )
    grouped = {boundary: [] for boundary in BOUNDARIES}
    for row in rows:
        path = branding_file(row["file_name"])
        duration = probe_duration_sec(path) if path.is_file() else None
        if not duration or duration <= 0:
            continue
        grouped[row["boundary"]].append(Clip(row["kind"], row["file_name"], duration))
    return grouped


def branding_file(name: str) -> Path:
    if not name or "/" in name or "\\" in name or name.startswith("."):
        raise ValueError("Некорректное имя файла оформления")
    return BRANDING_DIR / name


def _by_id(rows: list[dict]) -> dict[int, dict]:
    return {row["episode_id"]: row for row in rows}


def _playable(row) -> Episode:
    if not row["present"]:
        raise ValueError(f"Файла серии {row['episode_id']} нет в каталоге")
    if not row["duration_sec"] or row["duration_sec"] <= 0:
        raise ValueError(f"У серии {row['episode_id']} нет длительности")
    return _episode_from_row(row)


def _aired(connection, rows_by_id: dict[int, dict]) -> list[Episode]:
    aired = []
    for row in premiere_rows(connection):
        source = rows_by_id.get(row["episode_id"])
        if source is None or not source["duration_sec"] or source["duration_sec"] <= 0:
            continue
        aired.append(_episode_from_row(source))
    return aired


def _insert_publication(connection, variant: str, now: datetime, horizon: str | None, note: str | None) -> int:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO plan_publications (variant, published_at, horizon, note)
            VALUES (%s, %s, %s, %s)
            """,
            (variant, as_wall(now), horizon, note),
        )
        publication_id = cursor.lastrowid
        cursor.execute(
            """
            UPDATE channel_state
            SET active_variant = %s, active_publication_id = %s
            WHERE id = 1
            """,
            (variant, publication_id),
        )
    return publication_id


def _insert_slots(connection, publication_id: int, slots) -> None:
    with connection.cursor() as cursor:
        for slot in slots:
            cursor.execute(
                """
                INSERT INTO plan_slots (
                    publication_id, starts_at, ends_at, kind, episode_id, branding_file
                )
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (
                    publication_id,
                    as_wall(slot.starts_at),
                    as_wall(slot.ends_at),
                    slot.kind,
                    slot.episode_id,
                    slot.branding_file,
                ),
            )


def save_queue(connection, episode_ids: list[int]) -> list[str]:
    rows = _by_id(catalog_episodes(connection))
    aired_ids = {row["episode_id"] for row in premiere_rows(connection)}
    warnings = []
    for episode_id in episode_ids:
        if episode_id not in rows:
            raise ValueError(f"Серии {episode_id} нет в каталоге")
        row = rows[episode_id]
        if episode_id in aired_ids:
            warnings.append(
                f"«{row['title_name']}», серия {row['episode_number']} уже выходила в эфир"
            )
        _playable(row)
    with connection.cursor() as cursor:
        cursor.execute("DELETE FROM queue_items")
        for position, episode_id in enumerate(episode_ids):
            cursor.execute(
                "INSERT INTO queue_items (position, episode_id) VALUES (%s, %s)",
                (position, episode_id),
            )
    return warnings


def queue_ids(connection) -> list[int]:
    rows = _rows(connection, "SELECT episode_id FROM queue_items ORDER BY position")
    return [row["episode_id"] for row in rows]


def future_plan(connection, now: datetime, current: dict | None) -> dict:
    state = _rows(connection, "SELECT active_variant, active_publication_id FROM channel_state WHERE id = 1")
    publication_id = state[0]["active_publication_id"] if state else None
    if not publication_id:
        return {"revision": None, "episode_ids": [], "current": None}
    slots = _rows(connection, "SELECT id, starts_at, ends_at, kind, episode_id FROM plan_slots WHERE publication_id = %s ORDER BY starts_at, id", (publication_id,))
    current_id = current["id"] if current and current["publication_id"] == publication_id else None
    cutoff = current["ends_at"] if current_id else as_wall(now)
    future = [slot for slot in slots if slot["id"] != current_id and slot["ends_at"] > cutoff]
    revision_data = [publication_id, current_id, [slot["id"] for slot in future]]
    revision = hashlib.sha256(json.dumps(revision_data).encode()).hexdigest()
    return {
        "revision": revision,
        "episode_ids": [slot["episode_id"] for slot in future if slot["kind"] == "episode" and slot["episode_id"] is not None],
        "current": {"title": current.get("title_name"), "episode": current.get("episode_number")} if current_id else None,
    }


def replace_future_plan(connection, now: datetime, current: dict | None, revision: str, episode_ids: list[int]) -> int:
    snapshot = future_plan(connection, now, current)
    if not snapshot["revision"] or snapshot["revision"] != revision:
        raise ValueError("Эфир изменился. Загрузите актуальный план и повторите правку")
    state = _rows(connection, "SELECT active_publication_id FROM channel_state WHERE id = 1")[0]
    publication_id = state["active_publication_id"]
    rows = _by_id(catalog_episodes(connection))
    episodes = []
    for episode_id in episode_ids:
        if episode_id not in rows:
            raise ValueError(f"Серии {episode_id} нет в каталоге")
        episodes.append(_playable(rows[episode_id]))
    violation = duplicate_violation(episodes) or season_mix_violation(episodes)
    if violation:
        raise ValueError(violation)
    current_id = current["id"] if current and current["publication_id"] == publication_id else None
    start = max(to_moscow(now), current["ends_at"].replace(tzinfo=MOSCOW)) if current_id else to_moscow(now)
    previous = None
    if current_id and current["kind"] in ("episode", "rerun") and current.get("episode_id") in rows:
        previous = _episode_from_row(rows[current["episode_id"]])
    slots = lay_plan(start, iter(episodes), _aired(connection, rows), full_rerun_days(connection), load_transitions(connection), None, previous_episode=previous, continuing_rerun=bool(current_id and current["kind"] == "rerun"))
    with connection.cursor() as cursor:
        if current_id:
            cursor.execute("DELETE FROM plan_slots WHERE publication_id = %s AND id != %s AND ends_at > %s", (publication_id, current_id, current["ends_at"]))
        else:
            cursor.execute("DELETE FROM plan_slots WHERE publication_id = %s AND ends_at > %s", (publication_id, as_wall(now)))
        cursor.execute("UPDATE channel_state SET active_variant = 'queue' WHERE id = 1")
    _insert_slots(connection, publication_id, slots)
    save_queue(connection, episode_ids)
    return publication_id


def publish_queue(connection, now: datetime) -> int:
    ids = queue_ids(connection)
    rows = _by_id(catalog_episodes(connection))
    episodes = [_playable(rows[episode_id]) for episode_id in ids]
    violation = duplicate_violation(episodes) or season_mix_violation(episodes)
    if violation:
        raise ValueError(violation)
    slots = lay_plan(
        now,
        iter(episodes),
        _aired(connection, rows),
        full_rerun_days(connection),
        load_transitions(connection),
        None,
    )
    publication_id = _insert_publication(connection, "queue", now, None, None)
    _insert_slots(connection, publication_id, slots)
    return publication_id


def publish_auto(connection, now: datetime) -> int:
    rows = catalog_episodes(connection)
    by_id = _by_id(rows)
    aired_ids = {row["episode_id"] for row in premiere_rows(connection)}
    lanes: list[list[Episode]] = []
    current_title = None
    lane: list[Episode] = []
    for row in rows:
        if row["episode_id"] in aired_ids or not row["present"]:
            continue
        if not row["duration_sec"] or row["duration_sec"] <= 0:
            continue
        if current_title != row["title_id"]:
            if lane:
                lanes.append(lane)
            lane = []
            current_title = row["title_id"]
        lane.append(_episode_from_row(row))
    if lane:
        lanes.append(lane)
    slots = lay_plan(
        now,
        auto_sequence(lanes),
        _aired(connection, by_id),
        full_rerun_days(connection),
        load_transitions(connection),
        auto_horizon_end(now),
    )
    publication_id = _insert_publication(connection, "auto", now, "14d", None)
    _insert_slots(connection, publication_id, slots)
    return publication_id


def extend_auto(connection, now: datetime) -> bool:
    state = _rows(
        connection,
        "SELECT active_variant, active_publication_id FROM channel_state WHERE id = 1",
    )[0]
    if state["active_variant"] != "auto" or not state["active_publication_id"]:
        return False
    publication_id = state["active_publication_id"]
    last = _rows(
        connection,
        "SELECT MAX(ends_at) AS ends_at FROM plan_slots WHERE publication_id = %s",
        (publication_id,),
    )[0]["ends_at"]
    horizon = auto_horizon_end(now)
    if last is not None and last.replace(tzinfo=MOSCOW) >= horizon:
        return False
    start = last.replace(tzinfo=MOSCOW) if last is not None else to_moscow(now)
    scheduled = {
        row["episode_id"]
        for row in _rows(
            connection,
            """
            SELECT episode_id FROM plan_slots
            WHERE publication_id = %s AND kind = 'episode' AND episode_id IS NOT NULL
            """,
            (publication_id,),
        )
    }
    rows = catalog_episodes(connection)
    aired_ids = {row["episode_id"] for row in premiere_rows(connection)}
    lanes: list[list[Episode]] = []
    current_title = None
    lane: list[Episode] = []
    for row in rows:
        if row["episode_id"] in aired_ids or row["episode_id"] in scheduled or not row["present"]:
            continue
        if not row["duration_sec"] or row["duration_sec"] <= 0:
            continue
        if current_title != row["title_id"]:
            if lane:
                lanes.append(lane)
            lane = []
            current_title = row["title_id"]
        lane.append(_episode_from_row(row))
    if lane:
        lanes.append(lane)
    slots = lay_plan(
        start,
        auto_sequence(lanes),
        _aired(connection, _by_id(rows)),
        full_rerun_days(connection),
        load_transitions(connection),
        horizon,
    )
    fresh = [slot for slot in slots if slot.starts_at >= start]
    if not fresh:
        return False
    _insert_slots(connection, publication_id, fresh)
    return True


def replace_rerun_days(connection, dates: list[str]) -> None:
    parsed = []
    for value in dates:
        parsed.append(datetime.strptime(value, "%Y-%m-%d").date())
    with connection.cursor() as cursor:
        cursor.execute("DELETE FROM rerun_days")
        for day in parsed:
            cursor.execute("INSERT INTO rerun_days (day_date) VALUES (%s)", (day,))


def replace_transitions(connection, payload: dict) -> None:
    with connection.cursor() as cursor:
        cursor.execute("DELETE FROM transition_items")
        for boundary in BOUNDARIES:
            items = payload.get(boundary) or []
            for position, item in enumerate(items):
                kind = item["kind"]
                if kind not in ("jingle", "ident"):
                    raise ValueError("В переходе может быть только джингл или заставка")
                path = branding_file(item["file_name"])
                if not path.is_file():
                    raise ValueError(f"В оформлении нет файла {item['file_name']}")
                cursor.execute(
                    """
                    INSERT INTO transition_items (boundary, position, kind, file_name)
                    VALUES (%s, %s, %s, %s)
                    """,
                    (boundary, position, kind, path.name),
                )


def list_transitions(connection) -> dict:
    rows = _rows(
        connection,
        "SELECT boundary, position, kind, file_name FROM transition_items ORDER BY boundary, position",
    )
    grouped = {boundary: [] for boundary in BOUNDARIES}
    for row in rows:
        grouped[row["boundary"]].append({"kind": row["kind"], "file_name": row["file_name"]})
    return grouped


def list_branding() -> list[str]:
    if not BRANDING_DIR.is_dir():
        return []
    return sorted(
        path.name
        for path in BRANDING_DIR.iterdir()
        if path.is_file() and not path.name.startswith(".")
    )


def set_title_order(connection, title_ids: list[int]) -> None:
    with connection.cursor() as cursor:
        for position, title_id in enumerate(title_ids):
            cursor.execute(
                "UPDATE titles SET sort_order = %s WHERE id = %s",
                (position, title_id),
            )


def update_label(connection, table: str, row_id: int, display_name: str | None) -> None:
    if table not in ("titles", "seasons", "episodes"):
        raise ValueError("Неизвестная сущность")
    with connection.cursor() as cursor:
        if table == "episodes":
            cursor.execute(
                """UPDATE episode_names n
                   JOIN seasons s ON s.title_id = n.title_id AND s.sort_order = n.season_position
                   JOIN episodes e ON e.season_id = s.id AND e.episode_number = n.episode_number
                   SET n.display_name = COALESCE(%s, CONCAT('Серия ', e.episode_number)) WHERE e.id = %s""",
                (display_name or None, row_id),
            )
        cursor.execute(
            f"UPDATE {table} SET display_name = %s WHERE id = %s",
            (display_name or None, row_id),
        )
        if cursor.rowcount == 0:
            raise ValueError("Запись не найдена")


def update_duration(connection, episode_id: int, duration_sec: float | None) -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE episodes SET duration_override_sec = %s WHERE id = %s",
            (duration_sec, episode_id),
        )
        if cursor.rowcount == 0:
            raise ValueError("Серия не найдена")


def validate_draft(episodes: list[Episode], already_aired_ids: set[int]) -> str | None:
    for episode in episodes:
        if episode.episode_id in already_aired_ids:
            return f"Серия {episode.episode_id} уже выходила в эфир"
    return duplicate_violation(episodes) or season_mix_violation(episodes)


def save_draft(connection, horizon: str, comment: str, episode_ids: list[int], violation: str | None) -> int:
    body = {"comment": comment, "episode_ids": episode_ids, "violation": violation}
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO ai_drafts (horizon, body_json, comment, violation, created_at)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (horizon, json.dumps(body, ensure_ascii=False), comment, violation, as_wall(datetime.now(MOSCOW))),
        )
        return cursor.lastrowid


def latest_draft(connection) -> dict | None:
    rows = _rows(
        connection,
        """
        SELECT id, horizon, body_json, comment, violation, created_at
        FROM ai_drafts
        ORDER BY id DESC
        LIMIT 1
        """,
    )
    if not rows:
        return None
    row = rows[0]
    if isinstance(row["body_json"], str):
        row["body_json"] = json.loads(row["body_json"])
    return row


def publish_draft(connection, now: datetime) -> int:
    draft = latest_draft(connection)
    if draft is None:
        raise ValueError("Черновика нет")
    if draft["violation"]:
        raise ValueError(draft["violation"])
    body = draft["body_json"]
    ids = [int(episode_id) for episode_id in body["episode_ids"]]
    rows = _by_id(catalog_episodes(connection))
    episodes = []
    for episode_id in ids:
        if episode_id not in rows:
            raise ValueError(f"Серии {episode_id} нет в каталоге")
        episodes.append(_playable(rows[episode_id]))
    aired_ids = {row["episode_id"] for row in premiere_rows(connection)}
    violation = validate_draft(episodes, aired_ids)
    if violation:
        raise ValueError(violation)
    horizon_name = draft["horizon"]
    until = to_moscow(now) + timedelta(days=HORIZON_DAYS[horizon_name])
    slots = lay_plan(
        now,
        iter(episodes),
        _aired(connection, rows),
        full_rerun_days(connection),
        load_transitions(connection),
        until,
    )
    publication_id = _insert_publication(connection, "ai", now, horizon_name, draft["comment"])
    _insert_slots(connection, publication_id, slots)
    return publication_id


def active_episode_path(relative_path: str) -> Path:
    root = CATALOG_DIR.resolve()
    path = (CATALOG_DIR / relative_path).resolve()
    if root not in path.parents and path != root:
        raise ValueError("Путь серии выходит за каталог")
    return path
