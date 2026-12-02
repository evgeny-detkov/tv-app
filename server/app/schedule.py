from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Iterator

from app.clock import is_rerun_moment, seconds_until_rerun, to_moscow

MAX_SLOTS = 200_000


@dataclass(frozen=True)
class Episode:
    episode_id: int
    title_id: int
    season_id: int
    season_sort: int
    duration_sec: float


@dataclass(frozen=True)
class Clip:
    kind: str
    file_name: str
    duration_sec: float


@dataclass(frozen=True)
class Slot:
    kind: str
    starts_at: datetime
    ends_at: datetime
    episode_id: int | None = None
    branding_file: str | None = None
    title_id: int | None = None
    season_id: int | None = None


def preset_duration(preset: list[Clip] | None) -> float:
    if not preset:
        return 0.0
    return sum(clip.duration_sec for clip in preset if clip.duration_sec > 0)


def season_mix_violation(episodes: list[Episode]) -> str | None:
    seen: dict[int, tuple[int, int]] = {}
    for episode in episodes:
        previous = seen.get(episode.title_id)
        if previous is None:
            seen[episode.title_id] = (episode.season_sort, episode.season_id)
            continue
        previous_sort, previous_id = previous
        if episode.season_id == previous_id:
            continue
        if episode.season_sort < previous_sort:
            return (
                f"Тайтл {episode.title_id} смешивает сезоны "
                f"{previous_id} и {episode.season_id}"
            )
        seen[episode.title_id] = (episode.season_sort, episode.season_id)
    return None


def duplicate_violation(episodes: list[Episode]) -> str | None:
    seen: set[int] = set()
    for episode in episodes:
        if episode.episode_id in seen:
            return f"Серия {episode.episode_id} повторяется в списке"
        seen.add(episode.episode_id)
    return None


def rerun_pool(premieres: list[Episode]) -> list[Episode]:
    latest: dict[int, int] = {}
    for episode in premieres:
        latest[episode.title_id] = episode.season_id
    return [episode for episode in premieres if episode.season_id == latest[episode.title_id]]


def auto_sequence(lanes: list[list[Episode]]) -> Iterator[Episode]:
    return block_sequence(lanes, 1)


def block_sequence(lanes: list[list[Episode]], block_size: int) -> Iterator[Episode]:
    """Visit each title in order, taking consecutive episodes from its lane."""
    if block_size < 1:
        raise ValueError("Размер блока должен быть положительным")
    indexes = [0 for _ in lanes]
    while True:
        moved = False
        for lane_index, lane in enumerate(lanes):
            position = indexes[lane_index]
            if position >= len(lane):
                continue
            end = min(position + block_size, len(lane))
            yield from lane[position:end]
            indexes[lane_index] = end
            moved = True
        if not moved:
            return


def _append(slots: list[Slot], kind: str, cursor: datetime, duration: float, **fields) -> datetime:
    end = cursor + timedelta(seconds=duration)
    slots.append(Slot(kind=kind, starts_at=cursor, ends_at=end, **fields))
    return end


def _place_preset(slots: list[Slot], cursor: datetime, preset: list[Clip] | None) -> datetime:
    for clip in preset or []:
        if clip.duration_sec <= 0:
            continue
        cursor = _append(
            slots,
            clip.kind,
            cursor,
            clip.duration_sec,
            branding_file=clip.file_name,
        )
    return cursor


def _boundary(previous: Episode | None, nxt: Episode) -> str | None:
    if previous is None:
        return None
    if previous.title_id == nxt.title_id:
        return "same_title"
    return "between_titles"


def lay_plan(
    start: datetime,
    premieres_to_place: Iterator[Episode],
    already_aired: list[Episode],
    full_rerun_days: set,
    transitions: dict[str, list[Clip]],
    until: datetime | None,
    previous_episode: Episode | None = None,
    continuing_rerun: bool = False,
    selector=None,
) -> list[Slot]:
    cursor = to_moscow(start)
    horizon = to_moscow(until) if until is not None else None
    slots: list[Slot] = []
    previous: Episode | None = previous_episode
    in_rerun = continuing_rerun
    rerun_index = 0
    pool = rerun_pool(already_aired)
    pending: Episode | None = None
    source = iter(premieres_to_place)

    while len(slots) < MAX_SLOTS:
        if horizon is not None and cursor >= horizon:
            break
        allowed_pool = [episode for episode in pool if selector is None or selector.allows(cursor, episode.title_id)]
        if is_rerun_moment(cursor, full_rerun_days) and pool and not allowed_pool:
            boundary = selector.next_change(cursor)
            remaining = _rerun_room(cursor, full_rerun_days)
            end_rerun = cursor + timedelta(seconds=remaining) if remaining > 0 else None
            candidates = [point for point in (boundary, end_rerun, horizon) if point is not None and point > cursor]
            if not candidates:
                break
            next_cursor = min(candidates)
            selector.record_gap(cursor, next_cursor, 'Нет доступных повторов для тайтлов этого правила')
            cursor = next_cursor
            previous = None
            in_rerun = False
            continue
        if is_rerun_moment(cursor, full_rerun_days) and allowed_pool:
            if not in_rerun:
                cursor = _place_preset(slots, cursor, transitions.get("rerun_edge"))
                in_rerun = True
                previous = None
            media = allowed_pool[rerun_index % len(allowed_pool)]
            if media.duration_sec <= 0:
                rerun_index += 1
                if rerun_index > len(pool):
                    pool = []
                continue
            boundary = _boundary(previous, media)
            lead = preset_duration(transitions.get(boundary)) if boundary else 0.0
            room = _rerun_room(cursor, full_rerun_days)
            if room > 0 and media.duration_sec + lead > room:
                cursor = cursor + timedelta(seconds=room)
                if in_rerun:
                    cursor = _place_preset(slots, cursor, transitions.get("rerun_edge"))
                    in_rerun = False
                    previous = None
                continue
            if boundary:
                cursor = _place_preset(slots, cursor, transitions.get(boundary))
            cursor = _append(
                slots,
                "rerun",
                cursor,
                media.duration_sec,
                episode_id=media.episode_id,
                title_id=media.title_id,
                season_id=media.season_id,
            )
            previous = media
            rerun_index += 1
            continue
        if in_rerun:
            cursor = _place_preset(slots, cursor, transitions.get("rerun_edge"))
            in_rerun = False
            previous = None
        if selector is not None:
            pending = selector.peek(cursor)
            if pending is None:
                boundary = selector.next_change(cursor)
                remaining = seconds_until_rerun(cursor, full_rerun_days)
                rerun_start = cursor + timedelta(seconds=remaining) if remaining > 0 and pool else None
                candidates = [point for point in (boundary, rerun_start, horizon) if point is not None and point > cursor]
                if not candidates:
                    break
                next_cursor = min(candidates)
                selector.record_gap(cursor, next_cursor, 'Нет подходящей премьерной серии для текущего правила или ручного порядка')
                cursor = next_cursor
                previous = None
                continue
        elif pending is None:
            try:
                pending = next(source)
            except StopIteration:
                break
        if pending.duration_sec <= 0:
            pending = None
            continue
        boundary = _boundary(previous, pending)
        lead = preset_duration(transitions.get(boundary)) if boundary else 0.0
        room = seconds_until_rerun(cursor, full_rerun_days)
        if room > 0 and pending.duration_sec + lead > room:
            cursor = cursor + timedelta(seconds=room)
            continue
        if boundary:
            cursor = _place_preset(slots, cursor, transitions.get(boundary))
        cursor = _append(
            slots,
            "episode",
            cursor,
            pending.duration_sec,
            episode_id=pending.episode_id,
            title_id=pending.title_id,
            season_id=pending.season_id,
        )
        previous = pending
        if selector is not None:
            selector.commit()
        pending = None
    return slots


def _rerun_room(cursor: datetime, full_rerun_days: set) -> float:
    local = to_moscow(cursor)
    if local.date() in full_rerun_days:
        nxt = datetime.combine(
            local.date() + timedelta(days=1),
            datetime.min.time(),
            tzinfo=local.tzinfo,
        )
        return (nxt - local).total_seconds()
    end = local.replace(hour=6, minute=0, second=0, microsecond=0)
    if end <= local:
        end += timedelta(days=1)
    return max(0.0, (end - local).total_seconds())
