from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

MOSCOW = ZoneInfo("Europe/Moscow")
NIGHT_START_SEC = 1 * 3600
NIGHT_END_SEC = 6 * 3600
GUIDE_DAYS = 7
AUTO_HORIZON_DAYS = 14
HORIZON_DAYS = {"day": 1, "week": 7, "month": 31, "quarter": 92}


def to_moscow(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        raise ValueError("moment must be timezone-aware")
    return moment.astimezone(MOSCOW)


def is_rerun_moment(moment: datetime, full_rerun_days: set) -> bool:
    local = to_moscow(moment)
    if local.date() in full_rerun_days:
        return True
    seconds = local.hour * 3600 + local.minute * 60 + local.second
    return NIGHT_START_SEC <= seconds < NIGHT_END_SEC


def guide_window(now: datetime) -> tuple[datetime, datetime]:
    start = to_moscow(now)
    return start, start + timedelta(days=GUIDE_DAYS)


def auto_horizon_end(now: datetime) -> datetime:
    return to_moscow(now) + timedelta(days=AUTO_HORIZON_DAYS)


def as_wall(moment: datetime) -> datetime:
    return to_moscow(moment).replace(tzinfo=None)


def seconds_until_rerun(moment: datetime, full_rerun_days: set) -> float:
    local = to_moscow(moment)
    if is_rerun_moment(local, full_rerun_days):
        return 0.0
    one_am = local.replace(hour=1, minute=0, second=0, microsecond=0)
    if one_am <= local:
        one_am += timedelta(days=1)
    candidates = [one_am]
    day = local.date()
    for offset in range(0, 370):
        candidate = day + timedelta(days=offset)
        if candidate in full_rerun_days:
            start = datetime.combine(candidate, datetime.min.time(), tzinfo=MOSCOW)
            if start > local:
                candidates.append(start)
            break
    return min((item - local).total_seconds() for item in candidates)
