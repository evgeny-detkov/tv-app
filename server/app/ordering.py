import re
from pathlib import Path

VIDEO_EXTENSIONS = {".mkv", ".mp4", ".avi", ".mov", ".m4v", ".ts", ".wmv", ".webm"}
_NUMBER = re.compile(r"\d+")


def is_video(path: Path) -> bool:
    return path.suffix.lower() in VIDEO_EXTENSIONS


def season_sort_key(folder_name: str) -> tuple:
    match = _NUMBER.search(folder_name)
    if match:
        return (0, int(match.group()), folder_name.casefold())
    return (1, 0, folder_name.casefold())


def season_number(folder_name: str) -> int | None:
    match = _NUMBER.search(folder_name)
    if match is None:
        return None
    return int(match.group())


def ordered_episode_files(file_names: list[str]) -> list[tuple[int, str]]:
    ordered = sorted(file_names, key=str.casefold)
    return [(index, name) for index, name in enumerate(ordered, start=1)]
