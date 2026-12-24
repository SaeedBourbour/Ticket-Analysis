"""Todo List working-hours clock (ICS).

Working window: Saturday–Wednesday, 08:00–17:00 (local timezone).
Outside this window, Duration / work timers pause.
Once a task becomes OverDue during a work window, Duration continues
in wall-clock (24/7) from that moment.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Optional

from django.utils import timezone

# Sat, Sun, Mon, Tue, Wed (Python: Mon=0 … Sun=6)
WORK_WEEKDAYS = frozenset({5, 6, 0, 1, 2})
WORK_START = time(8, 0, 0)
WORK_END = time(17, 0, 0)
SECONDS_PER_WORKDAY = 9 * 3600


def _to_local(dt: datetime) -> datetime:
    if dt is None:
        raise ValueError('datetime required')
    if timezone.is_naive(dt):
        return dt
    return timezone.localtime(dt)


def _ensure_aware(dt: datetime) -> datetime:
    if timezone.is_naive(dt):
        return timezone.make_aware(dt, timezone.get_current_timezone())
    return dt


def _combine_local(d: date, t: time) -> datetime:
    tz = timezone.get_current_timezone()
    naive = datetime.combine(d, t)
    if timezone.is_naive(naive):
        return timezone.make_aware(naive, tz)
    return naive


def is_work_datetime(dt: datetime) -> bool:
    """True if dt falls inside Sat–Wed 08:00–17:00 local."""
    local = _to_local(dt)
    if local.weekday() not in WORK_WEEKDAYS:
        return False
    return WORK_START <= local.time() < WORK_END


def working_seconds_between(start: datetime, end: datetime) -> int:
    """Count seconds that fall inside working windows between start and end."""
    if not start or not end:
        return 0
    start = _ensure_aware(start)
    end = _ensure_aware(end)
    if end <= start:
        return 0
    local_start = _to_local(start)
    local_end = _to_local(end)
    total = 0.0
    cur = local_start.date()
    last = local_end.date()
    one = timedelta(days=1)
    while cur <= last:
        if cur.weekday() in WORK_WEEKDAYS:
            day_start = _combine_local(cur, WORK_START)
            day_end = _combine_local(cur, WORK_END)
            seg_start = max(start, day_start)
            seg_end = min(end, day_end)
            if seg_end > seg_start:
                total += (seg_end - seg_start).total_seconds()
        cur += one
    return max(0, int(total))


def add_working_seconds(start: datetime, seconds: int) -> datetime:
    """Advance ``start`` by ``seconds`` of working time; return aware datetime."""
    start = _ensure_aware(start)
    remaining = max(0, int(seconds or 0))
    if remaining == 0:
        return start
    cursor = start
    # Safety: bound iterations (seconds / 1s worst-case avoided by day jumps)
    guard = 0
    max_guard = max(366 * 2, (remaining // SECONDS_PER_WORKDAY) + 400)
    while remaining > 0 and guard < max_guard:
        guard += 1
        local = _to_local(cursor)
        if local.weekday() not in WORK_WEEKDAYS or local.time() >= WORK_END:
            # Jump to next workday 08:00
            d = local.date() + timedelta(days=1)
            while d.weekday() not in WORK_WEEKDAYS:
                d += timedelta(days=1)
            cursor = _combine_local(d, WORK_START)
            continue
        if local.time() < WORK_START:
            cursor = _combine_local(local.date(), WORK_START)
            continue
        day_end = _combine_local(local.date(), WORK_END)
        available = int((day_end - cursor).total_seconds())
        if available <= 0:
            d = local.date() + timedelta(days=1)
            while d.weekday() not in WORK_WEEKDAYS:
                d += timedelta(days=1)
            cursor = _combine_local(d, WORK_START)
            continue
        take = min(remaining, available)
        cursor = cursor + timedelta(seconds=take)
        remaining -= take
    return cursor


def calendar_seconds_between(start: datetime, end: datetime) -> int:
    if not start or not end:
        return 0
    start = _ensure_aware(start)
    end = _ensure_aware(end)
    if end <= start:
        return 0
    return int((end - start).total_seconds())


def duration_budget_seconds(duration_days: Optional[int]) -> Optional[int]:
    if not duration_days:
        return None
    return int(duration_days) * SECONDS_PER_WORKDAY


def countdown_consumed_seconds(
    start: datetime,
    end: datetime,
    *,
    budget: int,
    paused_working_seconds: int = 0,
) -> tuple[int, Optional[datetime]]:
    """Return (consumed_seconds, overdue_at_or_None).

    Before overdue: consumed = working_elapsed − paused (capped by budget path).
    After overdue (budget exhausted in a work window): add wall-clock from overdue_at.
    """
    if not start or budget is None:
        return 0, None
    start = _ensure_aware(start)
    end = _ensure_aware(end)
    if end <= start:
        return 0, None
    paused = max(0, int(paused_working_seconds or 0))
    working = working_seconds_between(start, end)
    effective_working = max(0, working - paused)
    if effective_working <= budget:
        return effective_working, None
    # Became overdue after ``budget`` working seconds (plus pause extension).
    overdue_at = add_working_seconds(start, budget + paused)
    if overdue_at >= end:
        return budget, None
    overdue_extra = calendar_seconds_between(overdue_at, end)
    return budget + overdue_extra, overdue_at


def elapsed_for_work_timer(start: datetime, end: datetime) -> int:
    """Work-spent timer: only working-window seconds."""
    return working_seconds_between(start, end)
