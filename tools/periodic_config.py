"""Shared CLI curation schedules and complete-period boundaries.

Codex app cards remain separate machine-local state; compare them on migration.
"""

import datetime as dt
from zoneinfo import ZoneInfo

ZONE = ZoneInfo("Asia/Shanghai")
NAMES = {
    "daily": "第二大脑每日整理",
    "weekly": "第二大脑每周精炼",
    "monthly": "第二大脑每月精炼",
    "quarterly": "第二大脑每季度精炼",
    "yearly": "第二大脑每年精炼",
}
TIMES = {
    "daily": {"Hour": 17, "Minute": 0},
    "weekly": {"Weekday": 1, "Hour": 10, "Minute": 0},
    "monthly": {"Day": 1, "Hour": 10, "Minute": 30},
    "quarterly": [{"Month": m, "Day": 1, "Hour": 11, "Minute": 0} for m in (1, 4, 7, 10)],
    "yearly": {"Month": 1, "Day": 1, "Hour": 11, "Minute": 30},
}
MODES = tuple(NAMES)


def period_bounds(mode: str, now: dt.datetime) -> tuple[dt.datetime, dt.datetime]:
    """Return the latest complete period as [inclusive start, exclusive end)."""
    if mode not in MODES:
        raise ValueError(f"Unknown curation mode: {mode}")
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("An aware execution timestamp is required")
    now = now.astimezone(ZONE)
    today = now.date()
    if mode == "daily":
        end = now.replace(hour=TIMES[mode]["Hour"], minute=TIMES[mode]["Minute"], second=0, microsecond=0)
        # RunAtLoad can fire before today's boundary; never include an open window.
        if now < end:
            end -= dt.timedelta(days=1)
        return end - dt.timedelta(days=1), end
    if mode == "weekly":
        end_date = today - dt.timedelta(days=today.weekday())
        start_date = end_date - dt.timedelta(days=7)
    elif mode == "monthly":
        end_date = today.replace(day=1)
        start_date = (end_date - dt.timedelta(days=1)).replace(day=1)
    elif mode == "quarterly":
        end_date = today.replace(month=((today.month - 1) // 3) * 3 + 1, day=1)
        previous = end_date - dt.timedelta(days=1)
        start_date = previous.replace(month=((previous.month - 1) // 3) * 3 + 1, day=1)
    else:
        end_date = dt.date(today.year, 1, 1)
        start_date = dt.date(today.year - 1, 1, 1)
    return tuple(dt.datetime.combine(day, dt.time(), ZONE) for day in (start_date, end_date))
