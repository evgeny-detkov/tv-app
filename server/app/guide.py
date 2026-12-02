from datetime import datetime, timedelta

from app.clock import GUIDE_DAYS, to_moscow

def load_guide(connection, now: datetime, days: int = GUIDE_DAYS) -> dict:
    start = to_moscow(now)
    end = start + timedelta(days=days)
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT
                slots.starts_at AS starts_at,
                COALESCE(titles.display_name, titles.folder_name) AS title_name,
                COALESCE(seasons.display_name, seasons.folder_name) AS season_name,
                episodes.episode_number AS episode_number,
                COALESCE(names.display_name, episodes.display_name, '') AS episode_label
            FROM channel_state state
            JOIN plan_slots slots ON slots.publication_id = state.active_publication_id
            JOIN episodes ON episodes.id = slots.episode_id
            JOIN seasons ON seasons.id = episodes.season_id
            JOIN titles ON titles.id = seasons.title_id
            LEFT JOIN episode_names names ON names.title_id = titles.id AND names.season_position = seasons.sort_order AND names.episode_number = episodes.episode_number
            WHERE state.id = 1
              AND slots.kind IN ('episode', 'rerun')
              AND slots.starts_at < %s
              AND slots.ends_at > %s
            ORDER BY slots.starts_at
            """,
            (end.replace(tzinfo=None), start.replace(tzinfo=None)),
        )
        rows = cursor.fetchall()

    items = []
    for row in rows:
        started = row["starts_at"]
        if started.tzinfo is None:
            started = started.replace(tzinfo=start.tzinfo)
        label = row["episode_label"] or f"Серия {row['episode_number']}"
        number_label = f"Серия {row['episode_number']}"
        display = f"{row['title_name']}. {number_label}"
        if label.casefold() != number_label.casefold():
            display += f". {label}"
        items.append(
            {
                "starts_at": started.isoformat(),
                "title": row["title_name"],
                "season": row["season_name"],
                "episode": row["episode_number"],
                "label": label,
                "display": display,
            }
        )
    return {
        "timezone": "Europe/Moscow",
        "from": start.isoformat(),
        "to": end.isoformat(),
        "items": items,
    }
