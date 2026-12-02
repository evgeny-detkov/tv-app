import logging
import subprocess
from pathlib import Path

from app.config import CATALOG_DIR
from app.ordering import is_video, ordered_episode_files, season_number, season_sort_key

logger = logging.getLogger("catalog")

def probe_duration_sec(path: Path) -> float | None:
    try:
        result = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(path),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
    except (OSError, subprocess.CalledProcessError) as error:
        logger.warning("ffprobe failed for %s: %s", path, error)
        return None
    raw = result.stdout.strip()
    if not raw or raw.upper() == "N/A":
        return None
    try:
        return float(raw)
    except ValueError:
        return None

def scan_catalog(connection, root: Path) -> dict:
    if not root.is_dir():
        raise FileNotFoundError(f"Catalog directory is missing: {root}")

    seen_paths: set[str] = set()
    title_dirs = sorted(
        [path for path in root.iterdir() if path.is_dir() and not path.name.startswith(".")],
        key=lambda path: path.name.casefold(),
    )

    season_count = 0
    with connection.cursor() as cursor:
        for title_index, title_dir in enumerate(title_dirs):
            cursor.execute(
                """
                INSERT INTO titles (folder_name, sort_order)
                VALUES (%s, %s) AS new
                ON DUPLICATE KEY UPDATE sort_order = new.sort_order
                """,
                (title_dir.name, title_index),
            )
            cursor.execute("SELECT id FROM titles WHERE folder_name = %s", (title_dir.name,))
            title_id = cursor.fetchone()["id"]

            season_dirs = sorted(
                [path for path in title_dir.iterdir() if path.is_dir() and not path.name.startswith(".")],
                key=lambda path: season_sort_key(path.name),
            )
            season_count += len(season_dirs)
            for season_index, season_dir in enumerate(season_dirs):
                cursor.execute(
                    """
                    INSERT INTO seasons (title_id, folder_name, season_number, sort_order)
                    VALUES (%s, %s, %s, %s) AS new
                    ON DUPLICATE KEY UPDATE
                        season_number = new.season_number,
                        sort_order = new.sort_order
                    """,
                    (title_id, season_dir.name, season_number(season_dir.name), season_index),
                )
                cursor.execute(
                    "SELECT id FROM seasons WHERE title_id = %s AND folder_name = %s",
                    (title_id, season_dir.name),
                )
                season_id = cursor.fetchone()["id"]

                video_names = [
                    path.name
                    for path in season_dir.iterdir()
                    if path.is_file() and not path.name.startswith(".") and is_video(path)
                ]
                for episode_number, file_name in ordered_episode_files(video_names):
                    file_path = season_dir / file_name
                    relative = file_path.relative_to(root).as_posix()
                    seen_paths.add(relative)
                    cursor.execute(
                        """
                        SELECT id, duration_sec
                        FROM episodes
                        WHERE season_id = %s AND file_name = %s
                        """,
                        (season_id, file_name),
                    )
                    existing = cursor.fetchone()
                    duration = None
                    if existing is None or existing["duration_sec"] is None:
                        duration = probe_duration_sec(file_path)
                    if existing is None:
                        cursor.execute(
                            """
                            INSERT INTO episodes (
                                season_id, file_name, relative_path, episode_number,
                                duration_sec, present
                            )
                            VALUES (%s, %s, %s, %s, %s, 1)
                            """,
                            (season_id, file_name, relative, episode_number, duration),
                        )
                    else:
                        cursor.execute(
                            """
                            UPDATE episodes
                            SET relative_path = %s,
                                episode_number = %s,
                                duration_sec = COALESCE(%s, duration_sec),
                                present = 1
                            WHERE id = %s
                            """,
                            (relative, episode_number, duration, existing["id"]),
                        )

        if seen_paths:
            placeholders = ", ".join(["%s"] * len(seen_paths))
            cursor.execute(
                f"UPDATE episodes SET present = 0 WHERE relative_path NOT IN ({placeholders})",
                tuple(seen_paths),
            )
        else:
            cursor.execute("UPDATE episodes SET present = 0")

    return {"titles": len(title_dirs), "seasons": season_count, "episodes": len(seen_paths)}

def list_titles(connection) -> list[dict]:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT
                t.id AS title_id,
                t.folder_name AS title_folder,
                COALESCE(t.display_name, t.folder_name) AS title_name,
                t.sort_order AS title_order,
                s.id AS season_id,
                s.folder_name AS season_folder,
                COALESCE(s.display_name, s.folder_name) AS season_name,
                s.sort_order AS season_order,
                e.id AS episode_id,
                e.file_name,
                e.episode_number,
                COALESCE(n.display_name, e.display_name, '') AS episode_label,
                COALESCE(e.duration_override_sec, e.duration_sec) AS duration_sec,
                e.present
            FROM titles t
            LEFT JOIN seasons s ON s.title_id = t.id
            LEFT JOIN episodes e ON e.season_id = s.id AND e.present = 1
            LEFT JOIN episode_names n ON n.title_id = t.id AND n.season_position = s.sort_order AND n.episode_number = e.episode_number
            ORDER BY t.sort_order, t.folder_name, s.sort_order, e.episode_number
            """
        )
        rows = cursor.fetchall()

    titles: dict[int, dict] = {}
    seasons: dict[int, dict] = {}
    for row in rows:
        title_path = CATALOG_DIR / row["title_folder"]
        if not title_path.is_dir():
            continue
        title = titles.get(row["title_id"])
        if title is None:
            title = {
                "id": row["title_id"],
                "name": row["title_name"],
                "folder": row["title_folder"],
                "seasons": [],
            }
            titles[row["title_id"]] = title
        if row["season_id"] is None or not (title_path / row["season_folder"]).is_dir():
            continue
        season = seasons.get(row["season_id"])
        if season is None:
            season = {
                "id": row["season_id"],
                "name": row["season_name"],
                "folder": row["season_folder"],
                "episodes": [],
            }
            seasons[row["season_id"]] = season
            title["seasons"].append(season)
        if row["episode_id"] is None:
            continue
        season["episodes"].append(
            {
                "id": row["episode_id"],
                "number": row["episode_number"],
                "file": row["file_name"],
                "label": row["episode_label"],
                "duration_sec": row["duration_sec"],
                "present": bool(row["present"]),
            }
        )
    return list(titles.values())
