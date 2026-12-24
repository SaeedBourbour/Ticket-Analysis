"""Todo List with projects, assign, schedule, pending Kanban moves + time tracking dashboard."""
from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime, timedelta
from collections import defaultdict

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.text import slugify
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from decimal import Decimal, InvalidOperation
from io import BytesIO

from django.http import HttpResponse

from .models import (
    WorkGroup,
    WorkGroupTodo,
    WorkGroupTodoApprovalLog,
    WorkGroupTodoAssigneeState,
    WorkGroupTodoComment,
    WorkGroupTodoDailyLog,
    WorkGroupTodoProject,
    WorkGroupTodoSubtask,
    WorkGroupTodoTimeLog,
    WorkGroupTodoType,
    WorkGroupTodoVisitLog,
    WorkGroupTodoWorkLog,
    WorkGroupUser,
)
from .permissions import require_page_permission
from .user_access_cache import load_user_access, user_has_field_permission

logger = logging.getLogger(__name__)
User = get_user_model()

TODO_PAGE = 'todo_list'
FIELD_CREATE = 'create_task'
FIELD_ASSIGN = 'assign_task'
FIELD_DELETE = 'delete_task'
FIELD_MANAGE_PROJECT = 'manage_project'
FIELD_APPROVE = 'approve_move'  # legacy alias
FIELD_MANAGE_TYPES = 'manage_types'
FIELD_PMO = 'pmo_review'
FIELD_TODO_ADMIN = 'todo_admin'
CRITICAL_REMAINING_SECONDS = 5 * 3600

STATUS_COLUMNS = [
    ('backlog', 'Backlog'),
    ('progress', 'In Progress'),
    ('review', 'Need Review'),
    ('done', 'Completed'),
]
# Work timer + duration burndown run only in In Progress.
# Backlog has no countdown/timer; Need Review / Completed / Pause freeze clocks.
ACTIVE_TIMER_STATUSES = {'progress'}
COUNTDOWN_PAUSE_STATUSES = {'backlog', 'review', 'done', 'pause'}
# Assignees may move Backlog → In Progress without waiting for PMO.
MEMBER_DIRECT_STATUSES = set()
MEMBER_BACKLOG_TO_PROGRESS = True
BOARD_TODO_LIMIT = 150
DASHBOARD_TODO_LIMIT = 250
PRIORITY_LABELS = dict(WorkGroupTodo.PRIORITY_CHOICES)
STATUS_LABELS = dict(WorkGroupTodo.STATUS_CHOICES)
# Capabilities granted automatically to Todo Admin work-group members.
TODO_ADMIN_IMPLIED_FIELDS = frozenset({
    FIELD_CREATE,
    FIELD_ASSIGN,
    FIELD_DELETE,
    FIELD_MANAGE_PROJECT,
    FIELD_MANAGE_TYPES,
    FIELD_PMO,
    FIELD_APPROVE,
    FIELD_TODO_ADMIN,
})


def _user_label(user) -> str:
    if not user:
        return '—'
    full = (user.get_full_name() or '').strip()
    return f'{full} ({user.username})' if full else (user.username or f'#{user.pk}')


def _user_initials(user) -> str:
    if not user:
        return '?'
    full = (user.get_full_name() or '').strip()
    if full:
        parts = [p for p in full.replace(',', ' ').split() if p]
        if len(parts) >= 2:
            return (parts[0][0] + parts[-1][0]).upper()
        return parts[0][:2].upper()
    return (user.username or '?')[:2].upper()


def _assignee_users(todo: WorkGroupTodo):
    """Prefer M2M assignees; fall back to legacy assigned_to."""
    users = list(todo.assignees.all())
    if users:
        return users
    if todo.assigned_to_id and todo.assigned_to:
        return [todo.assigned_to]
    return []


def _parse_assignee_ids(request) -> list[int]:
    raw_list = list(request.POST.getlist('assigned_to_ids')) + list(request.POST.getlist('assigned_to_id'))
    ids = []
    for raw in raw_list:
        for part in str(raw).split(','):
            part = part.strip()
            if not part:
                continue
            try:
                ids.append(int(part))
            except (TypeError, ValueError):
                continue
    # preserve order, unique
    seen = set()
    out = []
    for i in ids:
        if i not in seen:
            seen.add(i)
            out.append(i)
    return out


def _sync_assignee_states(todo: WorkGroupTodo, users: list) -> None:
    """Keep per-assignee / unit state rows in sync with M2M assignees."""
    if not todo.pk:
        return
    keep_ids = {u.id for u in users}
    WorkGroupTodoAssigneeState.objects.filter(todo=todo).exclude(user_id__in=keep_ids).delete()
    existing = {
        s.user_id: s
        for s in WorkGroupTodoAssigneeState.objects.filter(todo=todo, user_id__in=keep_ids)
    }
    for u in users:
        if u.id in existing:
            continue
        wg = None
        try:
            link = (
                WorkGroupUser.objects.filter(user=u, work_group__is_active=True)
                .select_related('work_group')
                .first()
            )
            wg = link.work_group if link else None
        except Exception:
            wg = None
        WorkGroupTodoAssigneeState.objects.create(
            todo=todo, user=u, work_group=wg,
            status=WorkGroupTodoAssigneeState.STATUS_ACTIVE,
        )
    _refresh_dependency_sequences(todo)


def _refresh_dependency_sequences(todo: WorkGroupTodo) -> None:
    """Order assignee states by work-group for Dependency Log (same WG = same sequence)."""
    if not todo.pk:
        return
    states = list(
        WorkGroupTodoAssigneeState.objects.filter(todo=todo)
        .select_related('work_group', 'user')
        .order_by('id')
    )
    if not states:
        return
    wg_keys = []
    order_map = {}
    seq = 0
    for s in states:
        key = f'wg:{s.work_group_id}' if s.work_group_id else f'u:{s.user_id}'
        if key not in order_map:
            order_map[key] = seq
            wg_keys.append(key)
            seq += 1
        if s.sequence_order != order_map[key]:
            s.sequence_order = order_map[key]
            s.save(update_fields=['sequence_order'])
    # Auto-enable Dependency Log when 2+ distinct work groups share the task
    distinct_wgs = len({s.work_group_id for s in states if s.work_group_id})
    multi_unit = distinct_wgs >= 2 or (distinct_wgs >= 1 and any(not s.work_group_id for s in states) and len(states) > 1)
    if multi_unit and not todo.dependency_log_enabled:
        todo.dependency_log_enabled = True
        todo.save(update_fields=['dependency_log_enabled', 'updated_at'])
    if todo.dependency_log_enabled:
        _unlock_dependency_wave(todo)


def _assignee_dependency_unlocked(todo: WorkGroupTodo, state: WorkGroupTodoAssigneeState, states=None) -> bool:
    """True if prior Dependency Log sequences are all done (or dependency disabled)."""
    if not getattr(todo, 'dependency_log_enabled', False):
        return True
    states = states if states is not None else list(
        WorkGroupTodoAssigneeState.objects.filter(todo=todo)
    )
    my_seq = int(state.sequence_order or 0)
    for s in states:
        if int(s.sequence_order or 0) < my_seq and s.status != WorkGroupTodoAssigneeState.STATUS_DONE:
            return False
    return True


def _unlock_dependency_wave(todo: WorkGroupTodo) -> None:
    """Mark part_started_at for the current unlocked sequence; pause countdown if waiting."""
    if not getattr(todo, 'dependency_log_enabled', False):
        return
    states = list(WorkGroupTodoAssigneeState.objects.filter(todo=todo).order_by('sequence_order', 'id'))
    if not states:
        return
    now = timezone.now()
    active_seq = None
    for s in states:
        if s.status == WorkGroupTodoAssigneeState.STATUS_DONE:
            continue
        if _assignee_dependency_unlocked(todo, s, states):
            active_seq = int(s.sequence_order or 0)
            break
    waiting = active_seq is None and any(s.status != WorkGroupTodoAssigneeState.STATUS_DONE for s in states)
    # Unlock current wave
    for s in states:
        if s.status == WorkGroupTodoAssigneeState.STATUS_DONE:
            continue
        unlocked = _assignee_dependency_unlocked(todo, s, states)
        if unlocked and not s.part_started_at:
            s.part_started_at = now
            s.save(update_fields=['part_started_at', 'updated_at'])
        if not unlocked and s.part_started_at is None:
            pass
    # If next wave not ready yet (all current done but handled elsewhere) or blocked: freeze countdown
    has_unlocked_active = any(
        s.status != WorkGroupTodoAssigneeState.STATUS_DONE
        and _assignee_dependency_unlocked(todo, s, states)
        for s in states
    )
    if waiting or (not has_unlocked_active and any(
        s.status != WorkGroupTodoAssigneeState.STATUS_DONE for s in states
    )):
        _pause_countdown(todo)
        if todo.pk:
            todo.save(update_fields=['countdown_paused_at', 'countdown_paused_total_seconds', 'updated_at'])
    elif has_unlocked_active and todo.status == WorkGroupTodo.STATUS_PROGRESS and todo.countdown_paused_at:
        _resume_countdown(todo)
        if todo.pk:
            todo.save(update_fields=['countdown_paused_at', 'countdown_paused_total_seconds', 'updated_at'])


def _can_return_to_backlog(user, todo: WorkGroupTodo) -> bool:
    """Only team head / unit manager / section supervisor / PMO / todo admin."""
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if _can_approve_todo(user, todo):
        return True
    return _can_manage_project(user)


def extend_todo_duration(todo: WorkGroupTodo, extra_days: int | None = None) -> int:
    """Add another duration period; recover overdue so countdown is fresh. Returns new duration_days."""
    from .todo_worktime import SECONDS_PER_WORKDAY

    days = int(extra_days if extra_days is not None else (todo.duration_days or 0))
    if days <= 0:
        raise ValueError('Extend days must be positive')
    rem = todo.countdown_remaining_seconds()
    todo.duration_days = int(todo.duration_days or 0) + days
    todo.extend_count = int(todo.extend_count or 0) + 1
    if rem is not None and rem < 0:
        # Credit overdue burn so remaining becomes ~ +extra_days budget
        todo.countdown_paused_total_seconds = int(todo.countdown_paused_total_seconds or 0) + int(-rem)
    if todo.status in COUNTDOWN_PAUSE_STATUSES and todo.status != WorkGroupTodo.STATUS_BACKLOG:
        pass
    elif todo.status == WorkGroupTodo.STATUS_PROGRESS:
        # ensure running
        if todo.countdown_paused_at:
            _resume_countdown(todo)
    _recompute_deadline(todo)
    todo.save()
    return int(todo.duration_days)


def _set_assignees(todo: WorkGroupTodo, user_ids: list[int] | None, *, save: bool = True):
    if user_ids is None:
        return
    users = list(User.objects.filter(pk__in=user_ids, is_active=True))
    by_id = {u.id: u for u in users}
    ordered = [by_id[i] for i in user_ids if i in by_id]
    had_assignees = todo.assignees.exists() if todo.pk else False
    todo.assignees.set(ordered)
    todo.assigned_to = ordered[0] if ordered else None
    if ordered and (not had_assignees or not todo.assigned_at):
        todo.assigned_at = timezone.now()
    elif not ordered:
        todo.assigned_at = None
    _recompute_deadline(todo)
    if save:
        todo.save(update_fields=['assigned_to', 'assigned_at', 'deadline', 'deadline_at', 'updated_at'])
    _sync_assignee_states(todo, ordered)


def _recompute_deadline(todo: WorkGroupTodo, *, prefer_explicit_end: bool = False):
    """Set deadline from duration_days (working days Sat–Wed 08–17), or scheduled_end."""
    from .todo_worktime import SECONDS_PER_WORKDAY, add_working_seconds

    if prefer_explicit_end and todo.scheduled_end:
        end = todo.scheduled_end
        if timezone.is_naive(end):
            end = timezone.make_aware(end, timezone.get_current_timezone())
            todo.scheduled_end = end
        todo.deadline_at = end
        todo.deadline = end.date()
        return
    if not todo.duration_days:
        if todo.scheduled_end:
            end = todo.scheduled_end
            if timezone.is_naive(end):
                end = timezone.make_aware(end, timezone.get_current_timezone())
                todo.scheduled_end = end
            todo.deadline_at = end
            todo.deadline = end.date()
        return
    base = todo.assigned_at or todo.created_at or todo.scheduled_start or timezone.now()
    if timezone.is_naive(base):
        base = timezone.make_aware(base, timezone.get_current_timezone())
    # N working days × 9h inside Sat–Wed 08:00–17:00
    todo.deadline_at = add_working_seconds(base, int(todo.duration_days) * SECONDS_PER_WORKDAY)
    todo.deadline = todo.deadline_at.date()
    if not prefer_explicit_end:
        todo.scheduled_end = todo.deadline_at


def _log_todo_visit(todo: WorkGroupTodo, user, source: str = WorkGroupTodoVisitLog.SOURCE_DETAIL) -> None:
    if not todo or not user or not getattr(user, 'is_authenticated', False):
        return
    try:
        WorkGroupTodoVisitLog.objects.create(todo=todo, user=user, source=source)
    except Exception:
        logger.exception(
            'Failed to log todo visit todo=%s user=%s',
            getattr(todo, 'pk', None),
            getattr(user, 'pk', None),
        )


_VISIT_SOURCE_LABELS = dict(WorkGroupTodoVisitLog.SOURCE_CHOICES)


def _serialize_visit_log(log: WorkGroupTodoVisitLog) -> dict:
    src = log.source or WorkGroupTodoVisitLog.SOURCE_DETAIL
    return {
        'id': log.id,
        'user_id': log.user_id,
        'user': _user_label(log.user) if log.user_id else '—',
        'visited_at': log.visited_at.isoformat(timespec='minutes') if log.visited_at else '',
        'source': src,
        'source_label': _VISIT_SOURCE_LABELS.get(src, src),
        'is_modification': src in {
            WorkGroupTodoVisitLog.SOURCE_CREATE,
            WorkGroupTodoVisitLog.SOURCE_EDIT,
            WorkGroupTodoVisitLog.SOURCE_MOVE,
        },
    }


def _todo_activity_logs(todo: WorkGroupTodo, *, limit: int = 40) -> list[dict]:
    """Unified activity feed: visits/edits + comments + work logs."""
    events: list[dict] = []
    for log in (
        WorkGroupTodoVisitLog.objects.filter(todo_id=todo.pk)
        .select_related('user')
        .order_by('-visited_at')[:limit]
    ):
        row = _serialize_visit_log(log)
        row['kind'] = 'visit'
        row['detail'] = ''
        events.append(row)

    for c in (
        WorkGroupTodoComment.objects.filter(todo_id=todo.pk)
        .select_related('author')
        .order_by('-created_at')[:limit]
    ):
        events.append({
            'id': f'c{c.id}',
            'kind': 'comment',
            'user_id': c.author_id,
            'user': _user_label(c.author) if c.author_id else '—',
            'visited_at': c.created_at.isoformat(timespec='minutes') if c.created_at else '',
            'source': 'comment',
            'source_label': 'Comment' + (' (move note)' if c.is_move_note else ''),
            'is_modification': False,
            'detail': (c.body or '')[:500],
        })

    for w in (
        WorkGroupTodoWorkLog.objects.filter(todo_id=todo.pk)
        .select_related('user')
        .order_by('-created_at')[:limit]
    ):
        detail_parts = [f'{int(w.minutes or 0)} min']
        if w.note:
            detail_parts.append(w.note[:300])
        if w.marks_complete:
            detail_parts.append('marked complete')
        if w.subtask_id:
            detail_parts.append(f'subtask #{w.subtask_id}')
        events.append({
            'id': f'w{w.id}',
            'kind': 'work_log',
            'user_id': w.user_id,
            'user': _user_label(w.user) if w.user_id else '—',
            'visited_at': w.created_at.isoformat(timespec='minutes') if w.created_at else '',
            'source': 'work_log',
            'source_label': 'Work log',
            'is_modification': True,
            'detail': ' — '.join(detail_parts),
        })

    events.sort(key=lambda e: e.get('visited_at') or '', reverse=True)
    return events[:limit]


def _assignee_deadline_alerts(user, group_ids: list[int] | None = None, *, limit: int = 20) -> list[dict]:
    """Overdue / due-soon tasks assigned to the current user (any work group)."""
    if not user:
        return []
    now = timezone.now()
    soon = now + timedelta(seconds=CRITICAL_REMAINING_SECONDS)
    qs = (
        WorkGroupTodo.objects.filter(_assigned_todo_q(user))
        .exclude(status=WorkGroupTodo.STATUS_DONE)
        .filter(deadline_at__isnull=False, deadline_at__lte=soon)
        .select_related('project')
        .distinct()
        .order_by('deadline_at')[:limit]
    )
    alerts = []
    for t in qs:
        rem = t.seconds_to_deadline(now)
        if rem is None:
            continue
        alerts.append({
            'id': t.id,
            'title': t.title,
            'project_name': t.project.name if t.project_id else '',
            'deadline_at': t.deadline_at.isoformat(timespec='minutes') if t.deadline_at else '',
            'remaining_seconds': rem,
            'overdue': rem < 0,
            'level': 'danger' if rem < 0 else 'warning',
            'message': (
                f'Overdue by {_fmt_seconds(abs(rem))}'
                if rem < 0
                else f'Due in {_fmt_seconds(rem)}'
            ),
        })
    return alerts


def _fmt_dhms(seconds: int, *, signed: bool = False) -> str:
    neg = seconds < 0
    sec = abs(int(seconds or 0))
    days, rem = divmod(sec, 86400)
    hours, rem = divmod(rem, 3600)
    minutes = rem // 60
    parts = []
    if days:
        parts.append(f'{days}d')
    parts.append(f'{hours}h')
    parts.append(f'{minutes}m')
    text = ' '.join(parts)
    if signed and neg:
        return f'-{text}'
    if signed and not neg:
        return text
    return f'-{text}' if neg else text


def _as_local(dt):
    """Return datetime in local clock; safe when USE_TZ=False (naive SQL Server datetimes)."""
    if dt is None:
        return None
    if timezone.is_naive(dt):
        return dt
    return timezone.localtime(dt)


def _timing_payload(todo: WorkGroupTodo, now=None, viewer=None) -> dict:
    now = now or timezone.now()
    # Backlog: always show / treat timers as zero (new + existing rows)
    if todo.status == WorkGroupTodo.STATUS_BACKLOG:
        try:
            _normalize_backlog_timing(todo, save=True)
        except Exception:
            logger.exception('normalize backlog timing failed todo=%s', getattr(todo, 'pk', None))
        return {
            'assigned_at': todo.assigned_at.isoformat() if todo.assigned_at else '',
            'duration_days': todo.duration_days,
            'deadline_at': '',
            'delivery_hour': '',
            'since_assign_seconds': 0,
            'since_assign_display': '0',
            'remaining_seconds': 0,
            'remaining_display': '0',
            'countdown_paused': True,
            'countdown_inactive': True,
            'urgency': 'none',
            'is_overdue': False,
            'is_critical': False,
            'dependency_waiting': False,
        }
    since = todo.seconds_since_assigned(now)

    # Prefer duration burndown (negative when over estimate); fall back to deadline clock.
    remaining = todo.countdown_remaining_seconds(now)
    if remaining is None:
        remaining = todo.seconds_to_deadline(now)

    dependency_waiting = False
    if getattr(todo, 'dependency_log_enabled', False) and viewer is not None:
        try:
            my_state = WorkGroupTodoAssigneeState.objects.filter(
                todo=todo, user_id=viewer.id
            ).first()
            states = list(WorkGroupTodoAssigneeState.objects.filter(todo=todo))
            if my_state and not _assignee_dependency_unlocked(todo, my_state, states):
                dependency_waiting = True
                # Freeze display for blocked later groups — do not show negative burn
                budget = todo.duration_budget_seconds()
                remaining = budget if budget is not None else remaining
                if remaining is not None and remaining < 0:
                    remaining = abs(remaining)
        except Exception:
            pass

    urgency = 'none'
    if remaining is not None and not dependency_waiting:
        if remaining < 0:
            urgency = 'overdue'
        elif remaining <= CRITICAL_REMAINING_SECONDS:
            urgency = 'critical'
        else:
            urgency = 'ok'
    delivery_hour = ''
    if todo.deadline_at:
        local = _as_local(todo.deadline_at)
        delivery_hour = local.strftime('%H:%M') if local else ''
    # Always show signed burndown (negative while consuming the estimate).
    remaining_display = ''
    if dependency_waiting:
        remaining_display = 'Waiting (Dependency)'
    elif remaining is not None:
        # Display as negative burn of remaining budget when still positive,
        # and more negative when overdue — matches "زمان منفی" requirement.
        shown = remaining if remaining < 0 else -remaining
        remaining_display = _fmt_dhms(shown, signed=True)
    return {
        'assigned_at': todo.assigned_at.isoformat() if todo.assigned_at else '',
        'duration_days': todo.duration_days,
        'deadline_at': todo.deadline_at.isoformat(timespec='minutes') if todo.deadline_at else '',
        'delivery_hour': delivery_hour,
        'since_assign_seconds': since,
        'since_assign_display': _fmt_dhms(since),
        'remaining_seconds': remaining,
        'remaining_display': remaining_display,
        'countdown_paused': bool(todo.countdown_paused_at) or todo.status in COUNTDOWN_PAUSE_STATUSES,
        'countdown_inactive': False,
        'urgency': urgency,
        'is_overdue': urgency == 'overdue',
        'is_critical': urgency == 'critical',
        'dependency_waiting': dependency_waiting,
    }


def _type_choices():
    global _TYPE_MAP_CACHE, _TYPE_MAP_CACHE_AT
    import time
    now = time.time()
    if _TYPE_MAP_CACHE is not None and (now - _TYPE_MAP_CACHE_AT) < 60:
        return list(_TYPE_MAP_CACHE.items())
    rows = list(WorkGroupTodoType.objects.filter(is_active=True).order_by('sort_order', 'name').only('code', 'name'))
    if not rows:
        choices = list(WorkGroupTodo.TYPE_CHOICES)
    else:
        choices = [(t.code, t.name) for t in rows]
    _TYPE_MAP_CACHE = dict(choices)
    _TYPE_MAP_CACHE_AT = now
    return choices


def _type_map() -> dict:
    return dict(_type_choices())


def _serialize_subtask(st: WorkGroupTodoSubtask) -> dict:
    assignees = list(st.assignees.all())
    return {
        'id': st.id,
        'title': st.title,
        'description': st.description or '',
        'category': st.category or '',
        'task_type': st.task_type or '',
        'priority': st.priority,
        'status': st.status,
        'duration_days': st.duration_days,
        'deadline_at': st.deadline_at.isoformat(timespec='minutes') if st.deadline_at else '',
        'delivery_hour': (_as_local(st.deadline_at).strftime('%H:%M') if st.deadline_at else ''),
        'assignee_ids': [u.id for u in assignees],
        'assignee_labels': ', '.join(_user_label(u) for u in assignees) if assignees else 'Unassigned',
        'sort_order': st.sort_order,
    }


def _serialize_subtask_board(
    st: WorkGroupTodoSubtask,
    parent: WorkGroupTodo,
    viewer=None,
    *,
    type_map=None,
    can_approve=None,
) -> dict:
    """Flatten a subtask into a Kanban/Table/List card (opens parent task on edit)."""
    assignees = list(st.assignees.all())
    assignee_payload = [
        {'id': u.id, 'initials': _user_initials(u), 'label': _user_label(u)}
        for u in assignees
    ]
    primary = assignees[0] if assignees else None
    tmap = type_map if type_map is not None else _type_map()
    type_code = (st.task_type or parent.task_type or '')
    type_name = tmap.get(type_code) or type_code or ''
    status = st.status or WorkGroupTodo.STATUS_BACKLOG
    if status == 'pause':
        status = WorkGroupTodo.STATUS_BACKLOG
    return {
        'id': parent.id,
        'board_uid': f'sub-{st.id}',
        'is_subtask': True,
        'subtask_id': st.id,
        'parent_id': parent.id,
        'parent_title': parent.title or '',
        'sort_order': int(st.sort_order or 0),
        'title': st.title,
        'description': (st.description or '')[:120],
        'category': st.category or parent.category or '',
        'task_type': type_code,
        'task_type_label': type_name,
        'priority': st.priority or parent.priority,
        'priority_label': PRIORITY_LABELS.get(st.priority or parent.priority, st.priority or parent.priority),
        'status': status,
        'status_label': STATUS_LABELS.get(status, status),
        'display_status': status,
        'display_status_label': STATUS_LABELS.get(status, status),
        'pending_status': '',
        'is_pending': False,
        'work_group_id': parent.work_group_id,
        'project_id': parent.project_id,
        'project_name': parent.project.name if parent.project_id else '',
        'project_color': (parent.project.color if parent.project_id else '#0f766e') or '#0f766e',
        'assigned_to_id': primary.id if primary else None,
        'assigned_to': _user_label(primary) if primary else 'Unassigned',
        'assigned_initials': _user_initials(primary) if primary else '?',
        'assignees': assignee_payload,
        'assignee_ids': [a['id'] for a in assignee_payload],
        'assignee_labels': ', '.join(a['label'] for a in assignee_payload) if assignee_payload else 'Unassigned',
        'viewers': [],
        'viewer_ids': [],
        'viewer_labels': '',
        'viewer_only': False,
        'hide_work_time': True,
        'created_by_id': parent.created_by_id,
        'created_by': '',
        'deadline': st.deadline_at.isoformat() if st.deadline_at else '',
        'delivery_hour': (_as_local(st.deadline_at).strftime('%H:%M') if st.deadline_at else ''),
        'duration_days': st.duration_days,
        'needs_subtasks': False,
        'subtasks_done': 0,
        'subtasks_total': 0,
        'accumulated_seconds': 0,
        'live_seconds': 0,
        'timer_running': False,
        'timer_paused': False,
        'is_time_final': False,
        'can_approve': False,
        'comment_count': 0,
        'assignee_states': [],
        'my_part_done': False,
    }


def _board_payload_with_subtasks(
    todos: list,
    viewer,
    *,
    mine_only: bool = False,
    type_map=None,
    can_approve=None,
) -> list[dict]:
    """Parent tasks + subtask cards for Kanban / Table / List."""
    type_map = type_map if type_map is not None else _type_map()
    items = [
        _serialize(t, viewer, type_map=type_map, can_approve=can_approve, light=True)
        for t in todos
    ]
    if not todos:
        return items
    parent_by_id = {t.id: t for t in todos}
    st_qs = (
        WorkGroupTodoSubtask.objects.filter(parent_id__in=parent_by_id.keys())
        .prefetch_related('assignees')
        .order_by('sort_order', 'id')
    )
    if mine_only:
        st_qs = st_qs.filter(assignees=viewer)
    for st in st_qs:
        parent = parent_by_id.get(st.parent_id)
        if not parent:
            continue
        items.append(
            _serialize_subtask_board(
                st, parent, viewer, type_map=type_map, can_approve=can_approve,
            )
        )
    return items


def _sync_subtasks(todo: WorkGroupTodo, raw_json: str, *, viewer=None):
    try:
        items = json.loads(raw_json or '[]')
    except json.JSONDecodeError:
        items = []
    if not isinstance(items, list):
        items = []
    keep_ids = []
    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        title = (item.get('title') or '').strip()
        if not title:
            continue
        sid = item.get('id')
        st = None
        if sid:
            st = WorkGroupTodoSubtask.objects.filter(pk=sid, parent=todo).first()
        if not st:
            st = WorkGroupTodoSubtask(parent=todo)
        st.title = title[:255]
        st.description = (item.get('description') or '')[:4000]
        st.category = (item.get('category') or '')[:128]
        st.task_type = (item.get('task_type') or '')[:64]
        st.priority = item.get('priority') if item.get('priority') in dict(WorkGroupTodo.PRIORITY_CHOICES) else WorkGroupTodo.PRIORITY_MEDIUM
        st.status = item.get('status') if item.get('status') in dict(WorkGroupTodo.STATUS_CHOICES) else WorkGroupTodo.STATUS_BACKLOG
        try:
            st.duration_days = int(item['duration_days']) if item.get('duration_days') not in (None, '') else None
        except (TypeError, ValueError):
            st.duration_days = None
        assignee_ids = item.get('assignee_ids') or []
        if not isinstance(assignee_ids, list):
            assignee_ids = []
        raw_ids = [int(x) for x in assignee_ids if str(x).isdigit()]
        if viewer is not None:
            raw_ids = _sanitize_assignee_ids_for_viewer(viewer, raw_ids)
        if raw_ids and not st.assigned_at:
            st.assigned_at = timezone.now()
        if st.duration_days:
            base = st.assigned_at or timezone.now()
            st.deadline_at = base + timedelta(days=int(st.duration_days))
        st.sort_order = idx
        st.save()
        users = list(User.objects.filter(pk__in=raw_ids, is_active=True))
        st.assignees.set(users)
        keep_ids.append(st.id)
    todo.subtask_items.exclude(id__in=keep_ids).delete()
    total = todo.subtask_items.count()
    done = todo.subtask_items.filter(status=WorkGroupTodo.STATUS_DONE).count()
    todo.needs_subtasks = total > 0
    todo.subtasks_total = total
    todo.subtasks_done = done
    todo.save(update_fields=['needs_subtasks', 'subtasks_total', 'subtasks_done', 'updated_at'])


_FIELD_CACHE: dict = {}
_TYPE_MAP_CACHE: dict | None = None
_TYPE_MAP_CACHE_AT = 0.0


def _can_field_raw(user, field_name: str) -> bool:
    try:
        return bool(user_has_field_permission(user, TODO_PAGE, field_name, need_edit=True))
    except Exception:
        return bool(getattr(user, 'is_superuser', False) or getattr(user, 'is_staff', False))


def _can_field(user, field_name: str) -> bool:
    """Use request-scoped access cache (no per-field SQL). Todo Admin implies board powers."""
    key = (getattr(user, 'pk', None), field_name)
    if key in _FIELD_CACHE:
        return _FIELD_CACHE[key]
    ok = _can_field_raw(user, field_name)
    if (
        not ok
        and field_name in TODO_ADMIN_IMPLIED_FIELDS
        and field_name != FIELD_TODO_ADMIN
        and _is_todo_admin(user)
    ):
        ok = True
    _FIELD_CACHE[key] = ok
    return ok


def _todo_for_response(todo_id: int, viewer, *, light: bool = True) -> dict:
    """Re-fetch a todo with board-friendly relations before serializing."""
    todo = WorkGroupTodo.objects.select_related(
        'work_group', 'project', 'assigned_to', 'created_by', 'pending_by'
    ).prefetch_related('assignees', 'viewers', 'subtask_items__assignees').annotate(
        _comment_count=Count('comments')
    ).get(pk=todo_id)
    return _serialize(
        todo,
        viewer,
        type_map=_type_map(),
        can_approve=_can_approve_todo(viewer, todo) if viewer else False,
        light=light,
    )


def _normalize_group_name(name: str) -> str:
    return re.sub(r'[\s\-]+', '_', (name or '').strip().lower())


def _is_todo_admin_group_name(name: str) -> bool:
    """TodoList_Admin / Todo List Admin / … — not ISM_Admin / TicketAnalysis_Admin."""
    n = _normalize_group_name(name)
    return ('todolist' in n or 'todo_list' in n) and 'admin' in n


def _todo_admin_named_group_ids() -> list[int]:
    """Active work groups whose name marks them as Todo List Admin."""
    key = (None, '__todo_admin_named_gids__')
    if key in _FIELD_CACHE:
        return _FIELD_CACHE[key]
    ids = [
        g.group_id
        for g in WorkGroup.objects.filter(is_active=True).only('group_id', 'group_name')
        if _is_todo_admin_group_name(g.group_name)
    ]
    _FIELD_CACHE[key] = ids
    return ids


def _group_ids_for(user):
    """Todo Admin sees every active work group (all projects / logs / tasks)."""
    access = load_user_access(user)
    if access.get('all_pages') or _is_todo_admin(user):
        return list(WorkGroup.objects.filter(is_active=True).values_list('group_id', flat=True))
    return list(access.get('group_ids') or [])


def _assigned_todo_q(user):
    """Tasks assigned to the user (M2M / legacy FK) OR parents of their subtasks."""
    return (
        Q(assignees=user)
        | Q(assigned_to=user)
        | Q(subtask_items__assignees=user)
    )


def _assigned_project_ids_for(user):
    """Active project IDs that have at least one task assigned to the user (or shared as viewer)."""
    return list(
        WorkGroupTodo.objects.filter(_assigned_todo_q(user) | Q(viewers=user))
        .exclude(project_id__isnull=True)
        .values_list('project_id', flat=True)
        .distinct()
    )


def _projects_qs_for(user):
    """
    Projects visible to the user:
    - Todo Admin / staff: all active projects
    - Members: projects in their work groups
      PLUS projects that contain at least one task assigned to them
      (so assignees see the project even if it lives in another work group)
    """
    qs = WorkGroupTodoProject.objects.filter(is_active=True).select_related('work_group')
    if _is_todo_admin(user) or getattr(user, 'is_superuser', False) or getattr(user, 'is_staff', False):
        return qs
    group_ids = _group_ids_for(user)
    assigned_project_ids = _assigned_project_ids_for(user)
    return qs.filter(Q(work_group_id__in=group_ids) | Q(id__in=assigned_project_ids))


def _pick_default_project(user, projects):
    """Prefer a project where the user already has assigned tasks (کارتابل)."""
    if not projects:
        return None
    assigned_ids = set(_assigned_project_ids_for(user))
    if assigned_ids:
        for project in projects:
            if project.id in assigned_ids:
                return project
    return projects[0]


def _can_manage_project(user) -> bool:
    """Only Todo Admin / staff / section supervisors (سرپرست) / unit managers may CRUD projects."""
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if getattr(user, 'is_superuser', False) or getattr(user, 'is_staff', False):
        return True
    if _is_todo_admin(user):
        return True
    from .todo_org import is_section_supervisor, is_unit_manager

    return is_section_supervisor(user) or is_unit_manager(user)


def _can_assign_tasks(user) -> bool:
    """Todo Admin / assign_task field / supervisors & unit managers may assign."""
    return _can_field(user, FIELD_ASSIGN) or _can_manage_project(user)


def _can_manage_subtasks(user) -> bool:
    """Supervisors / unit managers / Todo Admin / PMO may create & edit SubTasks."""
    if _is_todo_admin(user) or _is_pmo(user):
        return True
    return _can_manage_project(user)


def _can_set_todo_viewers(user) -> bool:
    """Admins / supervisors may grant read-only viewer access on tasks they manage."""
    return _can_manage_project(user)


def _can_access_todo(user, todo: WorkGroupTodo) -> bool:
    """Group member, assignee, creator, viewer, or Todo Admin / staff may open a task."""
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if getattr(user, 'is_superuser', False) or getattr(user, 'is_staff', False) or _is_todo_admin(user):
        return True
    group_ids = _group_ids_for(user)
    if todo.work_group_id in group_ids:
        return True
    if todo.created_by_id == getattr(user, 'id', None):
        return True
    if _user_is_assignee(user, todo):
        return True
    return _user_is_viewer(user, todo)


def _assignees_for_groups(group_ids, viewer=None):
    """Assign pool: Todo Admin → all active app users; others → work-group members,
    then narrowed by org hierarchy for supervisors."""
    if viewer is not None and (
        _is_todo_admin(viewer)
        or getattr(viewer, 'is_superuser', False)
        or getattr(viewer, 'is_staff', False)
    ):
        users = User.objects.filter(is_active=True).order_by('username')
    else:
        user_ids = (
            WorkGroupUser.objects.filter(work_group_id__in=group_ids)
            .values_list('user_id', flat=True).distinct()
        )
        users = User.objects.filter(id__in=user_ids, is_active=True).order_by('username')
    payload = [
        {'id': u.id, 'label': _user_label(u), 'username': u.username, 'initials': _user_initials(u)}
        for u in users
    ]
    if viewer is not None:
        from .todo_org import filter_assignee_payload

        payload = filter_assignee_payload(viewer, payload)
    return payload


def _sanitize_assignee_ids_for_viewer(viewer, assignee_ids: list[int]) -> list[int]:
    from .todo_org import validate_assignee_ids

    return validate_assignee_ids(viewer, assignee_ids)


def _fmt_seconds(sec: int) -> str:
    sec = max(0, int(sec or 0))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f'{h:02d}:{m:02d}:{s:02d}'


def _parse_dt(raw: str):
    raw = (raw or '').strip()
    if not raw:
        return None
    for fmt in ('%Y-%m-%dT%H:%M', '%Y-%m-%d %H:%M', '%Y-%m-%d'):
        try:
            dt = datetime.strptime(raw, fmt)
            if timezone.is_naive(dt):
                dt = timezone.make_aware(dt, timezone.get_current_timezone())
            return dt
        except ValueError:
            continue
    return None


def _is_todo_admin(user) -> bool:
    """
    Todo Admin if:
    - staff / superuser
    - FieldPermission todo_admin on any of their work groups
    - member of a named TodoList_*Admin* work group (e.g. TodoList_Admin)
    """
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if getattr(user, 'is_superuser', False) or getattr(user, 'is_staff', False):
        return True
    key = (getattr(user, 'pk', None), '__todo_admin__')
    if key in _FIELD_CACHE:
        return _FIELD_CACHE[key]
    ok = _can_field_raw(user, FIELD_TODO_ADMIN)
    if not ok:
        access = load_user_access(user)
        member_ids = set(access.get('group_ids') or [])
        if member_ids and member_ids.intersection(_todo_admin_named_group_ids()):
            ok = True
    _FIELD_CACHE[key] = ok
    return ok


def _is_pmo(user) -> bool:
    """Approvers: Todo Admin group, or explicit pmo_review / approve_move."""
    if _is_todo_admin(user):
        return True
    return _can_field_raw(user, FIELD_PMO) or _can_field_raw(user, FIELD_APPROVE)


def _can_approve_todo(user, todo: WorkGroupTodo) -> bool:
    """Todo Admin / PMO can approve or reject pending Kanban moves (reject needs comment)."""
    return _is_pmo(user)


def _user_is_assignee(user, todo: WorkGroupTodo) -> bool:
    if not user:
        return False
    if todo.assigned_to_id == getattr(user, 'id', None):
        return True
    try:
        # Prefer prefetched cache when available
        prefetched = getattr(todo, '_prefetched_objects_cache', {}) or {}
        if 'assignees' in prefetched:
            return any(u.id == user.id for u in todo.assignees.all())
    except Exception:
        pass
    return todo.assignees.filter(pk=user.id).exists()


def _user_is_viewer(user, todo: WorkGroupTodo) -> bool:
    if not user or not getattr(user, 'id', None):
        return False
    try:
        prefetched = getattr(todo, '_prefetched_objects_cache', {}) or {}
        if 'viewers' in prefetched:
            return any(u.id == user.id for u in todo.viewers.all())
    except Exception:
        pass
    try:
        return todo.viewers.filter(pk=user.id).exists()
    except Exception:
        return False


def _is_viewer_only(user, todo: WorkGroupTodo) -> bool:
    """True when the user may see the task only as a read-only observer (no work time)."""
    if not user:
        return False
    if getattr(user, 'is_superuser', False) or getattr(user, 'is_staff', False) or _is_todo_admin(user):
        return False
    if _user_is_assignee(user, todo):
        return False
    if todo.created_by_id == getattr(user, 'id', None):
        return False
    return _user_is_viewer(user, todo)


def _parse_viewer_ids(request) -> list[int]:
    raw_list = list(request.POST.getlist('viewer_ids'))
    ids = []
    for raw in raw_list:
        for part in str(raw).split(','):
            part = part.strip()
            if not part:
                continue
            try:
                ids.append(int(part))
            except (TypeError, ValueError):
                continue
    seen = set()
    out = []
    for i in ids:
        if i not in seen:
            seen.add(i)
            out.append(i)
    return out


def _set_viewers(todo: WorkGroupTodo, viewer_ids: list[int]) -> None:
    if not todo.pk:
        return
    # Never keep assignees as pure viewers — assignee wins.
    assignee_ids = set(todo.assignees.values_list('id', flat=True))
    if todo.assigned_to_id:
        assignee_ids.add(todo.assigned_to_id)
    clean = [i for i in viewer_ids if i not in assignee_ids]
    users = list(User.objects.filter(id__in=clean, is_active=True))
    todo.viewers.set(users)


def _add_comment(todo, author, body: str, *, is_move_note: bool = False) -> WorkGroupTodoComment:
    return WorkGroupTodoComment.objects.create(
        todo=todo,
        author=author,
        body=(body or '').strip()[:4000],
        is_move_note=is_move_note,
    )


def _log_approval(todo, action: str, actor, requested_by, from_status: str, to_status: str, comment: str = ''):
    WorkGroupTodoApprovalLog.objects.create(
        todo=todo,
        action=action,
        from_status=from_status or '',
        to_status=to_status or '',
        comment=(comment or '')[:4000],
        actor=actor,
        requested_by=requested_by,
    )


def _serialize_comment(c: WorkGroupTodoComment) -> dict:
    return {
        'id': c.id,
        'body': c.body,
        'author': _user_label(c.author),
        'author_id': c.author_id,
        'is_move_note': c.is_move_note,
        'created_at': c.created_at.isoformat() if c.created_at else '',
    }


def _serialize_approval(a: WorkGroupTodoApprovalLog) -> dict:
    return {
        'id': a.id,
        'todo_id': a.todo_id,
        'todo_title': a.todo.title if a.todo_id else '',
        'action': a.action,
        'action_label': a.get_action_display(),
        'from_status': a.from_status,
        'to_status': a.to_status,
        'comment': a.comment or '',
        'actor': _user_label(a.actor),
        'requested_by': _user_label(a.requested_by),
        'created_at': a.created_at.isoformat() if a.created_at else '',
    }


def _serialize_daily_log(log: WorkGroupTodoDailyLog) -> dict:
    return {
        'id': log.id,
        'title': log.title,
        'work_date': log.work_date.isoformat() if log.work_date else '',
        'duration_value': str(log.duration_value),
        'duration_unit': log.duration_unit,
        'duration_unit_label': log.get_duration_unit_display(),
        'minutes_total': log.minutes_total,
        'note': log.note or '',
        'todo_id': log.todo_id,
        'todo_title': log.todo.title if log.todo_id else '',
        'user': _user_label(log.user),
        'user_id': log.user_id,
        'created_at': log.created_at.isoformat() if log.created_at else '',
    }


def _pause_countdown(todo: WorkGroupTodo):
    """Freeze duration burndown (Need Review / Completed / Pause / Backlog)."""
    if not todo.countdown_paused_at:
        todo.countdown_paused_at = timezone.now()


def _normalize_backlog_timing(todo: WorkGroupTodo, *, save: bool = False) -> None:
    """Backlog must never burn countdown / work timer (new + existing tasks).

    - Freeze countdown
    - Credit any already-consumed budget so remaining returns to full duration
      (time spent while wrongly counting in Backlog is wiped)
    - Stop open work-timer segment without counting further backlog time
    """
    if getattr(todo, 'status', None) != WorkGroupTodo.STATUS_BACKLOG:
        return

    changed = False
    # Stop work timer: drop open segment (do not accumulate backlog idle time)
    if todo.timer_started_at and not todo.is_time_final:
        todo.timer_started_at = None
        todo.timer_paused_at = None
        changed = True

    before_pause = todo.countdown_paused_at
    _pause_countdown(todo)
    if todo.countdown_paused_at != before_pause:
        changed = True

    budget = todo.duration_budget_seconds()
    if budget is not None:
        rem = todo.countdown_remaining_seconds()
        if rem is not None and rem < budget:
            # Restore full budget; backlog must not keep prior burn
            todo.countdown_paused_total_seconds = (
                int(todo.countdown_paused_total_seconds or 0) + int(budget - rem)
            )
            changed = True

    if save and changed and todo.pk:
        todo.save(update_fields=[
            'timer_started_at',
            'timer_paused_at',
            'countdown_paused_at',
            'countdown_paused_total_seconds',
            'updated_at',
        ])


def _resume_countdown(todo: WorkGroupTodo):
    """Resume burndown after Reject (or leave Backlog / In Progress).

    Pause intervals accumulate in *working* seconds (nights / Thu–Fri excluded),
    unless the task is already overdue — then wall-clock pause applies.
    """
    from .todo_worktime import calendar_seconds_between, working_seconds_between

    if todo.countdown_paused_at:
        now = timezone.now()
        paused = todo.countdown_paused_at
        if timezone.is_aware(paused) and timezone.is_naive(now):
            now = timezone.make_aware(now, timezone.get_current_timezone())
        if timezone.is_naive(paused) and timezone.is_aware(now):
            paused = timezone.make_aware(paused, timezone.get_current_timezone())
        # If already overdue at pause instant, count wall-clock for the freeze gap.
        rem_at_pause = todo.countdown_remaining_seconds(paused)
        if rem_at_pause is not None and rem_at_pause < 0:
            gap = calendar_seconds_between(paused, now)
        else:
            gap = working_seconds_between(paused, now)
        todo.countdown_paused_total_seconds = int(todo.countdown_paused_total_seconds or 0) + max(0, gap)
        todo.countdown_paused_at = None


def _sync_countdown_for_status(todo: WorkGroupTodo, status: str | None = None):
    status = status or todo.status
    if status in COUNTDOWN_PAUSE_STATUSES:
        _pause_countdown(todo)
    else:
        _resume_countdown(todo)


def _start_timer_if_needed(todo: WorkGroupTodo, status: str | None = None):
    status = status or todo.status
    if todo.is_time_final:
        return
    if status == WorkGroupTodo.STATUS_PAUSE:
        _pause_timer(todo)
        _pause_countdown(todo)
        return
    if status in ACTIVE_TIMER_STATUSES:
        if not todo.timer_started_at or todo.timer_paused_at:
            now = timezone.now()
            if todo.timer_started_at and todo.timer_paused_at:
                # On resume after reject: clear pause and keep original start.
                todo.timer_paused_at = None
            else:
                todo.timer_started_at = now
                todo.timer_paused_at = None
        _resume_countdown(todo)
    else:
        # Need Review / Completed: pause work timer + duration clock.
        _pause_timer(todo)
        _pause_countdown(todo)


def _pause_timer(todo: WorkGroupTodo):
    if todo.timer_started_at and not todo.timer_paused_at and not todo.is_time_final:
        todo.timer_paused_at = timezone.now()


def _clear_timer_pause_count_gap(todo: WorkGroupTodo) -> None:
    """Clear timer pause and keep the frozen gap in elapsed (Need Review reject)."""
    if todo.timer_paused_at and not todo.is_time_final:
        todo.timer_paused_at = None


def _clear_timer_pause_exclude_gap(todo: WorkGroupTodo) -> None:
    """Clear timer pause and shift start forward so the freeze does not count as work."""
    if todo.timer_paused_at and todo.timer_started_at and not todo.is_time_final:
        pause_dur = timezone.now() - todo.timer_paused_at
        todo.timer_started_at = todo.timer_started_at + pause_dur
        todo.timer_paused_at = None
    elif todo.timer_paused_at:
        todo.timer_paused_at = None


def _clear_countdown_pause_without_credit(todo: WorkGroupTodo) -> None:
    """Drop an active countdown freeze without adding it to paused_total (burn that time)."""
    todo.countdown_paused_at = None


def _apply_status_change(todo: WorkGroupTodo, to_status: str, actor, requested_by=None):
    """Apply a confirmed status (admin move or approved pending). Pause freezes timer."""
    if to_status == WorkGroupTodo.STATUS_PAUSE:
        _pause_timer(todo)
        _pause_countdown(todo)
        todo.status = to_status
        todo.is_time_final = False
        todo.finalized_at = None
        return
    # Backlog ↔ In Progress: keep the same running segment — do not pause or split.
    if (
        todo.status in ACTIVE_TIMER_STATUSES
        and to_status in ACTIVE_TIMER_STATUSES
        and todo.status != to_status
    ):
        todo.status = to_status
        todo.is_time_final = False
        todo.finalized_at = None
        _start_timer_if_needed(todo, to_status)
        _sync_countdown_for_status(todo, to_status)
        return
    if todo.status in ACTIVE_TIMER_STATUSES or todo.timer_started_at:
        # Entering Backlog: drop open timer without accumulating idle backlog time
        if to_status == WorkGroupTodo.STATUS_BACKLOG:
            todo.timer_started_at = None
            todo.timer_paused_at = None
        else:
            _close_segment(todo, to_status, actor, requested_by=requested_by)
    todo.status = to_status
    if to_status == WorkGroupTodo.STATUS_DONE:
        todo.is_time_final = True
        todo.finalized_at = timezone.now()
        todo.timer_started_at = None
        todo.timer_paused_at = None
        _pause_countdown(todo)
    elif to_status == WorkGroupTodo.STATUS_BACKLOG:
        todo.is_time_final = False
        todo.finalized_at = None
        _normalize_backlog_timing(todo, save=False)
    else:
        todo.is_time_final = False
        todo.finalized_at = None
        _start_timer_if_needed(todo, to_status)
        _sync_countdown_for_status(todo, to_status)


def _close_segment(todo: WorkGroupTodo, to_status: str, actor, requested_by=None) -> int:
    """Finalize current open segment into accumulated + TimeLog. Returns segment seconds.

    Segment length uses working-hours only (Sat–Wed 08:00–17:00).
    """
    from .todo_worktime import elapsed_for_work_timer

    now = timezone.now()
    if todo.is_time_final or not todo.timer_started_at:
        return 0
    end = todo.timer_paused_at or now
    seconds = max(0, elapsed_for_work_timer(todo.timer_started_at, end))
    todo.accumulated_seconds = int(todo.accumulated_seconds or 0) + seconds
    WorkGroupTodoTimeLog.objects.create(
        todo=todo,
        from_status=todo.status,
        to_status=to_status,
        seconds=seconds,
        started_at=todo.timer_started_at,
        ended_at=end,
        requested_by=requested_by,
        approved_by=actor,
        note='approved_move',
    )
    todo.timer_started_at = None
    todo.timer_paused_at = None
    return seconds


def _serialize_project(project: WorkGroupTodoProject, task_count: int | None = None) -> dict:
    return {
        'id': project.id,
        'name': project.name,
        'description': project.description or '',
        'color': project.color or '#7c3aed',
        'priority': project.priority or WorkGroupTodoProject.PRIORITY_MEDIUM,
        'priority_label': dict(WorkGroupTodoProject.PRIORITY_CHOICES).get(
            project.priority, project.priority or 'Medium'
        ),
        'priority_order': int(getattr(project, 'priority_order', 2) or 2),
        'work_group_id': project.work_group_id,
        'work_group_name': project.work_group.group_name if project.work_group_id else '',
        'task_count': task_count if task_count is not None else project.tasks.count(),
        'is_active': project.is_active,
    }


def _serialize(todo: WorkGroupTodo, viewer=None, *, type_map=None, can_approve=None, light=True) -> dict:
    """light=True for board lists (fast/small). light=False includes full detail."""
    live = todo.live_elapsed_seconds()
    assignees = _assignee_users(todo)
    try:
        viewers = list(todo.viewers.all())
    except Exception:
        viewers = []
    if light:
        assignee_payload = [
            {'id': u.id, 'initials': _user_initials(u), 'label': _user_label(u)}
            for u in assignees
        ]
        viewer_payload = [
            {'id': u.id, 'initials': _user_initials(u), 'label': _user_label(u)}
            for u in viewers
        ]
    else:
        assignee_payload = [
            {
                'id': u.id,
                'label': _user_label(u),
                'initials': _user_initials(u),
                'username': getattr(u, 'username', '') or '',
            }
            for u in assignees
        ]
        viewer_payload = [
            {
                'id': u.id,
                'label': _user_label(u),
                'initials': _user_initials(u),
                'username': getattr(u, 'username', '') or '',
            }
            for u in viewers
        ]
    primary = assignees[0] if assignees else None
    timing = _timing_payload(todo, viewer=viewer)
    hide_work_time = bool(viewer and _is_viewer_only(viewer, todo))
    tmap = type_map if type_map is not None else _type_map()
    type_name = tmap.get(todo.task_type) or todo.get_task_type_display()
    if can_approve is None:
        can_approve = bool(viewer and _can_approve_todo(viewer, todo) and not hide_work_time)
    comment_count = getattr(todo, '_comment_count', None)
    if comment_count is None:
        comment_count = 0
    display_status = todo.display_status
    can_return_backlog = bool(viewer and _can_return_to_backlog(viewer, todo) and not hide_work_time)
    payload = {
        'id': todo.id,
        'title': todo.title,
        'description': (todo.description or '')[:120] if light else (todo.description or ''),
        'category': todo.category or '',
        'task_type': todo.task_type,
        'task_type_label': type_name,
        'priority': todo.priority,
        'priority_label': PRIORITY_LABELS.get(todo.priority, todo.priority),
        'status': todo.status,
        'status_label': STATUS_LABELS.get(todo.status, todo.status),
        'display_status': display_status,
        'display_status_label': STATUS_LABELS.get(display_status, display_status),
        'pending_status': todo.pending_status or '',
        'pending_by_id': todo.pending_by_id,
        'is_pending': bool(todo.pending_status),
        'work_group_id': todo.work_group_id,
        'project_id': todo.project_id,
        'project_name': todo.project.name if todo.project_id else '',
        'project_color': (todo.project.color if todo.project_id else '#0f766e') or '#0f766e',
        'assigned_to_id': primary.id if primary else None,
        'assigned_to': _user_label(primary) if primary else 'Unassigned',
        'assigned_initials': _user_initials(primary) if primary else '?',
        'assignees': assignee_payload,
        'assignee_ids': [a['id'] for a in assignee_payload],
        'assignee_labels': ', '.join(a['label'] for a in assignee_payload) if assignee_payload else 'Unassigned',
        'viewers': viewer_payload,
        'viewer_ids': [v['id'] for v in viewer_payload],
        'viewer_labels': ', '.join(v['label'] for v in viewer_payload),
        'viewer_only': hide_work_time,
        'hide_work_time': hide_work_time,
        'created_by_id': todo.created_by_id,
        'created_by': _user_label(todo.created_by) if todo.created_by_id else '',
        'deadline': todo.deadline.isoformat() if todo.deadline else '',
        'scheduled_start': todo.scheduled_start.isoformat(timespec='minutes') if todo.scheduled_start else '',
        'scheduled_end': todo.scheduled_end.isoformat(timespec='minutes') if todo.scheduled_end else '',
        'created_at': todo.created_at.isoformat(timespec='minutes') if todo.created_at else '',
        'updated_at': todo.updated_at.isoformat(timespec='minutes') if todo.updated_at else '',
        'needs_subtasks': bool(todo.needs_subtasks),
        'subtasks_done': todo.subtasks_done,
        'subtasks_total': todo.subtasks_total,
        'accumulated_seconds': 0 if hide_work_time else todo.accumulated_seconds,
        'live_seconds': 0 if hide_work_time else live,
        'timer_running': False if hide_work_time else bool(
            todo.timer_started_at and not todo.timer_paused_at and not todo.is_time_final
        ),
        'timer_paused': False if hide_work_time else bool(todo.timer_paused_at and not todo.is_time_final),
        'is_time_final': todo.is_time_final,
        'can_approve': bool(can_approve),
        'can_return_to_backlog': can_return_backlog,
        'dependency_log_enabled': bool(getattr(todo, 'dependency_log_enabled', False)),
        'allow_extend': bool(getattr(todo, 'allow_extend', False)),
        'extend_count': int(getattr(todo, 'extend_count', 0) or 0),
        'can_extend': bool(
            viewer
            and not hide_work_time
            and getattr(todo, 'allow_extend', False)
            and (_can_approve_todo(viewer, todo) or _can_manage_project(viewer))
            and todo.duration_days
        ),
        'comment_count': int(comment_count or 0),
        'duration_locked': bool(assignees),
        **timing,
    }
    if hide_work_time:
        payload['since_assign_seconds'] = None
        payload['since_assign_display'] = ''
        payload['live_time'] = ''
    # Per-assignee / unit completion (shared tasks).
    try:
        states = list(
            WorkGroupTodoAssigneeState.objects.filter(todo_id=todo.pk)
            .select_related('user', 'work_group')
            .order_by('sequence_order', 'id')
        )
    except Exception:
        states = []
    if states:
        payload['assignee_states'] = [
            {
                'user_id': s.user_id,
                'user': _user_label(s.user),
                'work_group': s.work_group.group_name if s.work_group_id else '',
                'status': s.status,
                'status_label': dict(WorkGroupTodoAssigneeState.STATUS_CHOICES).get(s.status, s.status),
                'logged_minutes': int(s.logged_minutes or 0),
                'completed_at': s.completed_at.isoformat(timespec='minutes') if s.completed_at else '',
                'is_done': s.status == WorkGroupTodoAssigneeState.STATUS_DONE,
                'sequence_order': int(getattr(s, 'sequence_order', 0) or 0),
                'dependency_unlocked': _assignee_dependency_unlocked(todo, s, states),
                'part_started_at': (
                    s.part_started_at.isoformat(timespec='minutes')
                    if getattr(s, 'part_started_at', None) else ''
                ),
            }
            for s in states
        ]
        payload['my_part_done'] = any(
            s.user_id == getattr(viewer, 'id', None)
            and s.status == WorkGroupTodoAssigneeState.STATUS_DONE
            for s in states
        )
        payload['dependency_log'] = [
            {
                'sequence': int(getattr(s, 'sequence_order', 0) or 0),
                'user': _user_label(s.user),
                'work_group': s.work_group.group_name if s.work_group_id else '',
                'status': s.status,
                'unlocked': _assignee_dependency_unlocked(todo, s, states),
                'is_done': s.status == WorkGroupTodoAssigneeState.STATUS_DONE,
            }
            for s in states
        ]
    else:
        payload['assignee_states'] = []
        payload['my_part_done'] = False
        payload['dependency_log'] = []
    if not light:
        payload['pending_by'] = _user_label(todo.pending_by) if todo.pending_by_id else ''
        payload['work_group_name'] = todo.work_group.group_name if todo.work_group_id else ''
        payload['deadline_display'] = todo.deadline.strftime('%d %b %Y') if todo.deadline else '—'
        payload['live_time'] = '' if hide_work_time else _fmt_seconds(live)
        payload['subtasks'] = [_serialize_subtask(s) for s in todo.subtask_items.all()]
        payload['comments'] = []
        payload['activity_logs'] = _todo_activity_logs(todo)
        if hide_work_time:
            payload['work_logs'] = []
            payload['assignee_states'] = []
        else:
            payload['work_logs'] = [
                {
                    'id': w.id,
                    'user': _user_label(w.user),
                    'user_id': w.user_id,
                    'minutes': w.minutes,
                    'note': w.note or '',
                    'marks_complete': bool(w.marks_complete),
                    'auto_seconds': int(w.auto_seconds or 0),
                    'subtask_id': w.subtask_id,
                    'created_at': w.created_at.isoformat(timespec='minutes') if w.created_at else '',
                }
                for w in WorkGroupTodoWorkLog.objects.filter(todo_id=todo.pk)
                .select_related('user')
                .order_by('-created_at')[:30]
            ]
    return payload


def _todos_qs(
    user,
    group_id=None,
    project_id=None,
    status=None,
    q=None,
    assigned_to=None,
    created_by=None,
    date_from=None,
    date_to=None,
    schedule_from=None,
    schedule_to=None,
    *,
    mine_only=False,
):
    group_ids = _group_ids_for(user)
    # Board-optimized: assignees only + comment count. No comments/subtasks bodies.
    # Members also see tasks assigned to them even when the project lives in another work group.
    if mine_only:
        # کارتابل: only tasks assigned to this user, across all visible projects.
        scope = _assigned_todo_q(user)
    elif _is_todo_admin(user) or getattr(user, 'is_superuser', False) or getattr(user, 'is_staff', False):
        scope = Q(work_group_id__in=group_ids) if group_ids else Q(pk__in=[])
    else:
        scope = (
            Q(work_group_id__in=group_ids)
            | _assigned_todo_q(user)
            | Q(created_by=user)
            | Q(viewers=user)
        )
    qs = WorkGroupTodo.objects.filter(scope).select_related(
        'work_group', 'project', 'assigned_to', 'created_by', 'pending_by'
    ).prefetch_related('assignees', 'viewers').annotate(
        _comment_count=Count('comments')
    ).distinct()
    if group_id and not mine_only:
        try:
            gid = int(group_id)
            if gid in group_ids or user.is_superuser or user.is_staff:
                qs = qs.filter(work_group_id=gid)
        except (TypeError, ValueError):
            pass
    if project_id and not mine_only:
        try:
            qs = qs.filter(project_id=int(project_id))
        except (TypeError, ValueError):
            pass
    if assigned_to and not mine_only:
        try:
            uid = int(assigned_to)
            qs = qs.filter(Q(assignees__id=uid) | Q(assigned_to_id=uid)).distinct()
        except (TypeError, ValueError):
            pass
    if created_by and not mine_only:
        try:
            qs = qs.filter(created_by_id=int(created_by))
        except (TypeError, ValueError):
            pass
    # Tasks added in calendar range (created_at) — used by admin daily/person filters.
    d_from = _parse_date_only(date_from) if isinstance(date_from, str) or date_from is None else date_from
    d_to = _parse_date_only(date_to) if isinstance(date_to, str) or date_to is None else date_to
    if d_from:
        qs = qs.filter(created_at__date__gte=d_from)
    if d_to:
        qs = qs.filter(created_at__date__lte=d_to)
    # Task schedule window — strict AND (no OR with created_at fallbacks).
    s_from = _parse_date_only(schedule_from) if isinstance(schedule_from, str) or schedule_from is None else schedule_from
    s_to = _parse_date_only(schedule_to) if isinstance(schedule_to, str) or schedule_to is None else schedule_to
    if s_from and s_to:
        qs = qs.filter(
            scheduled_start__date__lte=s_to,
            scheduled_end__date__gte=s_from,
        )
    elif s_from:
        qs = qs.filter(
            Q(scheduled_end__date__gte=s_from)
            | Q(scheduled_end__isnull=True, scheduled_start__date__gte=s_from)
        )
    elif s_to:
        qs = qs.filter(
            Q(scheduled_start__date__lte=s_to)
            | Q(scheduled_start__isnull=True, scheduled_end__date__lte=s_to)
        )
    # Status: confirmed column AND (no pending other column).
    if status and status != 'all':
        qs = qs.filter(status=status).filter(
            Q(pending_status='') | Q(pending_status__isnull=True) | Q(pending_status=status)
        )
    if q:
        term = q.strip()
        qs = qs.filter(
            Q(title__icontains=term)
            | Q(category__icontains=term)
            | Q(description__icontains=term)
            | Q(project__name__icontains=term)
            | Q(assignees__first_name__icontains=term)
            | Q(assignees__last_name__icontains=term)
            | Q(assignees__username__icontains=term)
            | Q(assigned_to__first_name__icontains=term)
            | Q(assigned_to__last_name__icontains=term)
            | Q(assigned_to__username__icontains=term)
            | Q(created_by__username__icontains=term)
            | Q(created_by__first_name__icontains=term)
            | Q(created_by__last_name__icontains=term)
        ).distinct()
    return qs.order_by('-created_at')


@login_required
@require_page_permission(TODO_PAGE)
@require_GET
def todo_list_view(request):
    # Clear per-request field cache leftovers from previous requests in same worker
    _FIELD_CACHE.clear()

    group_ids = _group_ids_for(request.user)
    groups = list(WorkGroup.objects.filter(group_id__in=group_ids, is_active=True).order_by('group_name').only('group_id', 'group_name'))
    projects = list(
        _projects_qs_for(request.user)
        .annotate(task_count=Count('tasks'))
        .order_by('priority_order', 'name')
    )

    q = request.GET.get('q', '')
    status = request.GET.get('status', 'all')
    group_id = request.GET.get('group_id', '')
    project_id = request.GET.get('project_id', '')
    filter_assigned_to = (request.GET.get('assigned_to') or '').strip()
    filter_created_by = (request.GET.get('created_by') or '').strip()
    filter_date_from = (request.GET.get('date_from') or '').strip()
    filter_date_to = (request.GET.get('date_to') or '').strip()
    filter_sched_from = (request.GET.get('sched_from') or '').strip()
    filter_sched_to = (request.GET.get('sched_to') or '').strip()
    # Default after login: Assign To Me + Table view (per-project rows).
    has_explicit_mine = 'mine' in request.GET
    has_explicit_project = bool((project_id or '').strip())
    if has_explicit_mine:
        mine_only = (request.GET.get('mine') or '').strip().lower() in ('1', 'true', 'yes', 'on')
    elif has_explicit_project:
        mine_only = False
    else:
        mine_only = True
    view_mode = request.GET.get('view', 'table')
    if view_mode not in ('kanban', 'table', 'list'):
        view_mode = 'table'

    selected_project = None
    if mine_only:
        project_id = ''
    elif project_id:
        try:
            selected_project = next((p for p in projects if p.id == int(project_id)), None)
        except (TypeError, ValueError):
            selected_project = None
    elif projects:
        selected_project = _pick_default_project(request.user, projects)
        project_id = str(selected_project.id) if selected_project else ''

    # Resolve roles once (avoids N× FieldPermission queries)
    is_pmo = _is_pmo(request.user)
    is_admin = _is_todo_admin(request.user)
    type_map = _type_map()
    type_choices = list(type_map.items()) if type_map else list(WorkGroupTodo.TYPE_CHOICES)

    from .todo_org import can_manage_todo_org, can_view_org_reports

    can_view_reports = is_pmo or can_view_org_reports(request.user)
    can_manage_org = can_manage_todo_org(request.user)
    # Supervisors + admins may filter board by member / status / schedule.
    can_member_filter = bool(is_admin or is_pmo or can_view_reports)

    if not can_member_filter:
        filter_assigned_to = ''
        filter_sched_from = ''
        filter_sched_to = ''
    if not is_admin:
        # Admin-only: who added the task + calendar day range of added tasks.
        filter_created_by = ''
        filter_date_from = ''
        filter_date_to = ''

    todos = list(
        _todos_qs(
            request.user,
            group_id=group_id or None,
            project_id=project_id or None,
            status=status,
            q=q,
            assigned_to=filter_assigned_to or None,
            created_by=filter_created_by or None,
            date_from=filter_date_from or None,
            date_to=filter_date_to or None,
            schedule_from=filter_sched_from or None,
            schedule_to=filter_sched_to or None,
            mine_only=mine_only,
        )[:BOARD_TODO_LIMIT]
    )
    board_items = _board_payload_with_subtasks(
        todos, request.user, mine_only=mine_only, type_map=type_map, can_approve=is_pmo,
    )
    # Resolve assignees once (shared by create/edit modal) — supervisors see their experts only.
    assignees_payload = _assignees_for_groups(group_ids, viewer=request.user)
    projects_payload = [_serialize_project(p, getattr(p, 'task_count', None)) for p in projects]
    can_manage_proj = _can_manage_project(request.user)
    can_assign = _can_assign_tasks(request.user)
    can_subtasks = _can_manage_subtasks(request.user)

    stats = {
        'total': len(board_items),
        'progress': sum(1 for t in board_items if t.get('display_status') == 'progress'),
        'review': sum(1 for t in board_items if t.get('display_status') == 'review'),
        'done': sum(
            1 for t in board_items
            if t.get('status') == 'done' and not t.get('pending_status') and not t.get('is_pending')
        ),
        'pending': sum(1 for t in board_items if t.get('is_pending') or t.get('pending_status')),
        'projects': len(projects),
    }

    return render(request, 'services/todo_list.html', {
        'groups': groups,
        'projects': projects,
        'selected_project': selected_project,
        'status_columns_json': json.dumps(STATUS_COLUMNS, ensure_ascii=False),
        'todos_json': json.dumps(board_items, ensure_ascii=False, separators=(',', ':')),
        'projects_json': json.dumps(projects_payload, ensure_ascii=False, separators=(',', ':')),
        'assignees_json': json.dumps(assignees_payload, ensure_ascii=False, separators=(',', ':')),
        'pending_approvals_json': '[]',
        'stats': stats,
        'filter_q': q,
        'filter_status': status,
        'filter_group_id': group_id,
        'filter_project_id': project_id,
        'filter_mine': mine_only,
        'filter_assigned_to': filter_assigned_to,
        'filter_created_by': filter_created_by,
        'filter_date_from': filter_date_from,
        'filter_date_to': filter_date_to,
        'filter_sched_from': filter_sched_from,
        'filter_sched_to': filter_sched_to,
        'view_mode': view_mode,
        'can_create': _can_field(request.user, FIELD_CREATE) or can_manage_proj,
        'can_assign': can_assign,
        'can_delete': _can_field(request.user, FIELD_DELETE),
        'can_manage_project': can_manage_proj,
        'can_manage_subtasks': can_subtasks,
        'can_set_viewers': _can_set_todo_viewers(request.user),
        'can_manage_types': (
            _can_field(request.user, FIELD_MANAGE_TYPES)
            or _can_field(request.user, FIELD_CREATE)
            or request.user.is_superuser
            or request.user.is_staff
        ),
        'can_approve_moves': is_pmo,
        'can_member_filter': can_member_filter,
        'is_pmo': is_pmo,
        'is_todo_admin': is_admin,
        'can_view_reports': can_view_reports,
        'can_manage_todo_org': can_manage_org,
        'assignees': assignees_payload,
        'priorities': WorkGroupTodo.PRIORITY_CHOICES,
        'types': type_choices,
        'types_json': json.dumps(
            [{'code': c, 'name': n} for c, n in type_choices],
            ensure_ascii=False,
            separators=(',', ':'),
        ),
        'statuses': [c for c in WorkGroupTodo.STATUS_CHOICES if c[0] != WorkGroupTodo.STATUS_PAUSE],
        'statuses_all': WorkGroupTodo.STATUS_CHOICES,
        'color_choices': WorkGroupTodoProject.COLOR_CHOICES,
        'project_priorities': WorkGroupTodoProject.PRIORITY_CHOICES,
        'deadline_alerts_json': json.dumps(
            _assignee_deadline_alerts(request.user, group_ids),
            ensure_ascii=False,
            separators=(',', ':'),
        ),
        'current_user_id': request.user.id,
    })


@login_required
@require_page_permission(TODO_PAGE)
@require_GET
def todo_board_ajax(request):
    """Lightweight board JSON for project/filter switches (no full HTML reload)."""
    from .todo_org import can_view_org_reports

    _FIELD_CACHE.clear()
    q = request.GET.get('q', '')
    status = request.GET.get('status', 'all')
    group_id = request.GET.get('group_id', '')
    project_id = request.GET.get('project_id', '')
    filter_assigned_to = (request.GET.get('assigned_to') or '').strip()
    filter_created_by = (request.GET.get('created_by') or '').strip()
    filter_date_from = (request.GET.get('date_from') or '').strip()
    filter_date_to = (request.GET.get('date_to') or '').strip()
    filter_sched_from = (request.GET.get('sched_from') or '').strip()
    filter_sched_to = (request.GET.get('sched_to') or '').strip()
    mine_only = (request.GET.get('mine') or '').strip().lower() in ('1', 'true', 'yes', 'on')
    is_pmo = _is_pmo(request.user)
    is_admin = _is_todo_admin(request.user)
    can_member_filter = bool(is_admin or is_pmo or can_view_org_reports(request.user))
    if not can_member_filter:
        filter_assigned_to = filter_sched_from = filter_sched_to = ''
    if not is_admin:
        filter_created_by = filter_date_from = filter_date_to = ''
    type_map = _type_map()
    todos = list(
        _todos_qs(
            request.user,
            group_id=group_id or None,
            project_id=(None if mine_only else (project_id or None)),
            status=status if status != 'all' else None,
            q=q,
            assigned_to=filter_assigned_to or None,
            created_by=filter_created_by or None,
            date_from=filter_date_from or None,
            date_to=filter_date_to or None,
            schedule_from=filter_sched_from or None,
            schedule_to=filter_sched_to or None,
            mine_only=mine_only,
        )[:BOARD_TODO_LIMIT]
    )
    payload = _board_payload_with_subtasks(
        todos, request.user, mine_only=mine_only, type_map=type_map, can_approve=is_pmo,
    )
    stats = {
        'total': len(payload),
        'progress': sum(1 for t in payload if t.get('display_status') == 'progress'),
        'review': sum(1 for t in payload if t.get('display_status') == 'review'),
        'done': sum(
            1 for t in payload
            if t.get('status') == 'done' and not t.get('pending_status') and not t.get('is_pending')
        ),
        'pending': sum(1 for t in payload if t.get('is_pending') or t.get('pending_status')),
    }
    return JsonResponse({
        'success': True,
        'todos': payload,
        'stats': stats,
        'project_id': '' if mine_only else project_id,
        'mine': mine_only,
        'truncated': False,
        'limit': BOARD_TODO_LIMIT,
    })


def _parse_date_only(raw: str):
    raw = (raw or '').strip()
    if not raw:
        return None
    try:
        return datetime.strptime(raw[:10], '%Y-%m-%d').date()
    except ValueError:
        return None


def _dashboard_period_bounds(period: str, *, date_from: str = '', date_to: str = ''):
    """Return (start_dt|None, end_dt|None, label, period_key).

    Supports week/month/year/all plus custom ``date_from``/``date_to`` (YYYY-MM-DD).
    When either custom date is provided, period becomes ``custom``.
    """
    period = (period or 'all').strip().lower()
    d_from = _parse_date_only(date_from)
    d_to = _parse_date_only(date_to)
    now = timezone.now()
    tz = timezone.get_current_timezone()

    def _aware_start(d: date):
        dt = datetime.combine(d, datetime.min.time())
        return timezone.make_aware(dt, tz) if timezone.is_aware(now) else dt

    def _aware_end(d: date):
        dt = datetime.combine(d, datetime.max.time().replace(microsecond=0))
        return timezone.make_aware(dt, tz) if timezone.is_aware(now) else dt

    if d_from or d_to:
        if d_from and d_to and d_from > d_to:
            d_from, d_to = d_to, d_from
        start_dt = _aware_start(d_from) if d_from else None
        end_dt = _aware_end(d_to) if d_to else now
        if d_from and d_to:
            label = f'{d_from.isoformat()} → {d_to.isoformat()}'
        elif d_from:
            label = f'From {d_from.isoformat()}'
        else:
            label = f'Until {d_to.isoformat()}'
        return start_dt, end_dt, label, 'custom'

    if period not in ('week', 'month', 'year', 'all'):
        period = 'all'
    if period == 'all':
        return None, None, 'All time', period
    local = timezone.localtime(now) if timezone.is_aware(now) else now
    today = local.date()
    if period == 'week':
        start_date = today - timedelta(days=today.weekday())  # Monday
        label = f'This week ({start_date.isoformat()} …)'
    elif period == 'month':
        start_date = today.replace(day=1)
        label = f'This month ({start_date.strftime("%Y-%m")})'
    else:  # year
        start_date = today.replace(month=1, day=1)
        label = f'This year ({start_date.year})'
    return _aware_start(start_date), now, label, period


@login_required
@require_page_permission(TODO_PAGE)
@require_GET
def todo_dashboard_view(request):
    from .todo_org import (
        assignees_payload_for_scope,
        build_hierarchy_report,
        can_view_org_reports,
        report_scope_user_ids,
    )

    is_pmo = _is_pmo(request.user)
    can_org_reports = can_view_org_reports(request.user)
    if not is_pmo and not can_org_reports:
        return render(request, 'services/todo_dashboard.html', {
            'access_denied': True,
            'groups': [],
            'assignees': [],
            'filter_user_id': '',
            'filter_period': 'all',
            'filter_date_from': '',
            'filter_date_to': '',
            'filter_report': 'hierarchy',
            'period_label': 'All time',
            'group_rows_json': '[]',
            'user_rows_json': '[]',
            'completed_json': '[]',
            'approval_logs_json': '[]',
            'daily_logs_json': '[]',
            'visit_logs_json': '[]',
            'visit_user_rows_json': '[]',
            'org_hierarchy_json': '[]',
            'delay_tasks_json': '[]',
            'org_report_role': 'none',
            'org_totals': {'tasks': 0, 'overdue': 0, 'critical': 0, 'open': 0},
            'stats': {
                'tasks': 0, 'completed': 0, 'pending_moves': 0,
                'total_final_time': '00:00:00', 'total_live_time': '00:00:00',
                'daily_minutes': 0, 'visits': 0, 'overdue': 0, 'critical': 0,
            },
        })
    group_ids = _group_ids_for(request.user)
    filter_user = request.GET.get('user_id', '')
    filter_date_from = (request.GET.get('date_from') or '').strip()
    filter_date_to = (request.GET.get('date_to') or '').strip()
    filter_report = (request.GET.get('report') or 'hierarchy').strip().lower()
    if filter_report not in {
        'hierarchy', 'delays', 'groups', 'people', 'completed',
        'daily', 'approvals', 'visits',
    }:
        filter_report = 'hierarchy'
    period_start, period_end, period_label, filter_period = _dashboard_period_bounds(
        request.GET.get('period', 'all'),
        date_from=filter_date_from,
        date_to=filter_date_to,
    )

    # Org-scoped viewers (supervisor / unit manager): load tasks by assignee scope,
    # NOT only by the viewer's own work-group membership (that was hiding subordinates).
    scope_user_ids = report_scope_user_ids(request.user) if not is_pmo else None
    if scope_user_ids is not None:
        qs = WorkGroupTodo.objects.filter(
            Q(assignees__id__in=scope_user_ids) | Q(assigned_to_id__in=scope_user_ids)
        )
    else:
        qs = WorkGroupTodo.objects.filter(work_group_id__in=group_ids)
    qs = qs.select_related(
        'work_group', 'project', 'assigned_to', 'created_by'
    ).prefetch_related('assignees')
    if period_start is not None:
        qs = qs.filter(created_at__gte=period_start)
    if period_end is not None:
        qs = qs.filter(created_at__lte=period_end)
    if filter_user:
        try:
            uid = int(filter_user)
            if scope_user_ids is not None and uid not in scope_user_ids:
                uid = -1  # outside scope → empty
            qs = qs.filter(Q(assignees__id=uid) | Q(assigned_to_id=uid))
        except (TypeError, ValueError):
            pass

    # Supervisors/unit managers can see a larger scoped set; keep a higher cap.
    todo_limit = 1500 if scope_user_ids is not None else DASHBOARD_TODO_LIMIT
    todos = list(qs.distinct().order_by('-updated_at')[:todo_limit])
    rows = []
    by_group = defaultdict(lambda: {'tasks': 0, 'done': 0, 'seconds': 0, 'name': '', 'overdue': 0})
    by_user = defaultdict(lambda: {'tasks': 0, 'done': 0, 'seconds': 0, 'name': '', 'overdue': 0})
    type_map = _type_map()
    pending_moves = 0
    total_live_seconds = 0
    overdue_total = 0
    critical_total = 0
    now = timezone.now()

    for t in todos:
        sec = t.accumulated_seconds if t.is_time_final else t.live_elapsed_seconds()
        total_live_seconds += sec
        if t.pending_status:
            pending_moves += 1
        rem = t.seconds_to_deadline(now)
        is_overdue = bool(rem is not None and rem < 0 and t.status != 'done')
        is_critical = bool(rem is not None and 0 <= rem <= CRITICAL_REMAINING_SECONDS and t.status != 'done')
        if is_overdue:
            overdue_total += 1
        if is_critical:
            critical_total += 1
        # Full board serialize only for completed report rows (much smaller set)
        if t.status == 'done' and t.is_time_final:
            serialized = _serialize(t, request.user, type_map=type_map, can_approve=is_pmo, light=True)
            rows.append({
                **serialized,
                'report_seconds': sec,
                'report_time': _fmt_seconds(sec),
            })
        gkey = t.work_group_id
        by_group[gkey]['name'] = t.work_group.group_name if t.work_group_id else ''
        by_group[gkey]['tasks'] += 1
        by_group[gkey]['seconds'] += sec
        if is_overdue:
            by_group[gkey]['overdue'] += 1
        if t.status == 'done' and t.is_time_final:
            by_group[gkey]['done'] += 1
        people = _assignee_users(t)
        if scope_user_ids is not None:
            people = [u for u in people if u.id in scope_user_ids]
        if not people:
            if scope_user_ids is None:
                by_user[0]['name'] = 'Unassigned'
                by_user[0]['tasks'] += 1
                by_user[0]['seconds'] += sec
                if is_overdue:
                    by_user[0]['overdue'] += 1
                if t.status == 'done' and t.is_time_final:
                    by_user[0]['done'] += 1
        else:
            for u in people:
                by_user[u.id]['name'] = _user_label(u)
                by_user[u.id]['tasks'] += 1
                by_user[u.id]['seconds'] += sec
                if is_overdue:
                    by_user[u.id]['overdue'] += 1
                if t.status == 'done' and t.is_time_final:
                    by_user[u.id]['done'] += 1

    group_rows = [
        {
            'id': k,
            'name': v['name'],
            'tasks': v['tasks'],
            'done': v['done'],
            'overdue': v['overdue'],
            'seconds': v['seconds'],
            'time': _fmt_seconds(v['seconds']),
        }
        for k, v in sorted(by_group.items(), key=lambda x: -x[1]['seconds'])
    ]
    user_rows = [
        {
            'id': k,
            'name': v['name'],
            'tasks': v['tasks'],
            'done': v['done'],
            'overdue': v['overdue'],
            'seconds': v['seconds'],
            'time': _fmt_seconds(v['seconds']),
        }
        for k, v in sorted(by_user.items(), key=lambda x: -x[1]['seconds'])
    ]
    org_report = build_hierarchy_report(request.user, todos)

    completed = rows
    total_final_seconds = sum(r['report_seconds'] for r in completed)

    def _as_local_date(dt):
        if dt is None:
            return None
        if timezone.is_aware(dt):
            return timezone.localtime(dt).date()
        return dt.date() if hasattr(dt, 'date') else dt

    if scope_user_ids is not None:
        daily_qs = WorkGroupTodoDailyLog.objects.filter(user_id__in=scope_user_ids)
        approval_qs = WorkGroupTodoApprovalLog.objects.filter(
            Q(todo__assignees__id__in=scope_user_ids) | Q(todo__assigned_to_id__in=scope_user_ids)
        ).distinct()
        visit_qs = WorkGroupTodoVisitLog.objects.filter(
            Q(todo__assignees__id__in=scope_user_ids) | Q(todo__assigned_to_id__in=scope_user_ids)
            | Q(user_id__in=scope_user_ids)
        ).distinct()
    else:
        daily_qs = WorkGroupTodoDailyLog.objects.filter(
            Q(work_group_id__in=group_ids) | Q(work_group_id__isnull=True, user_id__in=[
                u['id'] for u in _assignees_for_groups(group_ids)
            ])
        )
        approval_qs = WorkGroupTodoApprovalLog.objects.filter(todo__work_group_id__in=group_ids)
        visit_qs = WorkGroupTodoVisitLog.objects.filter(todo__work_group_id__in=group_ids)

    daily_qs = daily_qs.select_related('user', 'todo')
    if period_start is not None:
        daily_qs = daily_qs.filter(work_date__gte=_as_local_date(period_start))
    if period_end is not None:
        daily_qs = daily_qs.filter(work_date__lte=_as_local_date(period_end))
    if filter_user:
        try:
            daily_qs = daily_qs.filter(user_id=int(filter_user))
        except (TypeError, ValueError):
            pass
    daily_logs = list(daily_qs.order_by('-work_date', '-created_at')[:200])
    daily_minutes = sum(int(l.minutes_total or 0) for l in daily_logs)

    if period_start is not None:
        approval_qs = approval_qs.filter(created_at__gte=period_start)
    if period_end is not None:
        approval_qs = approval_qs.filter(created_at__lte=period_end)
    approvals = list(
        approval_qs.select_related('todo', 'actor', 'requested_by').order_by('-created_at')[:100]
    )

    visit_qs = visit_qs.select_related('todo', 'todo__project', 'user')
    if period_start is not None:
        visit_qs = visit_qs.filter(visited_at__gte=period_start)
    if period_end is not None:
        visit_qs = visit_qs.filter(visited_at__lte=period_end)
    if filter_user:
        try:
            visit_qs = visit_qs.filter(user_id=int(filter_user))
        except (TypeError, ValueError):
            pass
    visits = list(visit_qs.order_by('-visited_at')[:200])
    visit_by_user = defaultdict(lambda: {'name': '', 'visits': 0})
    for v in visits:
        uid = v.user_id or 0
        visit_by_user[uid]['name'] = _user_label(v.user) if v.user_id else 'Unknown'
        visit_by_user[uid]['visits'] += 1

    # Comments + work logs in the same Activity/Visit report.
    comment_qs = WorkGroupTodoComment.objects.filter(todo__work_group_id__in=group_ids)
    worklog_qs = WorkGroupTodoWorkLog.objects.filter(todo__work_group_id__in=group_ids)
    if scope_user_ids is not None:
        comment_qs = WorkGroupTodoComment.objects.filter(
            Q(todo__assignees__id__in=scope_user_ids)
            | Q(todo__assigned_to_id__in=scope_user_ids)
            | Q(author_id__in=scope_user_ids)
        ).distinct()
        worklog_qs = WorkGroupTodoWorkLog.objects.filter(
            Q(todo__assignees__id__in=scope_user_ids)
            | Q(todo__assigned_to_id__in=scope_user_ids)
            | Q(user_id__in=scope_user_ids)
        ).distinct()
    if period_start is not None:
        comment_qs = comment_qs.filter(created_at__gte=period_start)
        worklog_qs = worklog_qs.filter(created_at__gte=period_start)
    if period_end is not None:
        comment_qs = comment_qs.filter(created_at__lte=period_end)
        worklog_qs = worklog_qs.filter(created_at__lte=period_end)
    if filter_user:
        try:
            fu = int(filter_user)
            comment_qs = comment_qs.filter(author_id=fu)
            worklog_qs = worklog_qs.filter(user_id=fu)
        except (TypeError, ValueError):
            pass
    comments = list(
        comment_qs.select_related('todo', 'todo__project', 'author').order_by('-created_at')[:150]
    )
    work_logs = list(
        worklog_qs.select_related('todo', 'todo__project', 'user').order_by('-created_at')[:150]
    )
    for c in comments:
        uid = c.author_id or 0
        visit_by_user[uid]['name'] = _user_label(c.author) if c.author_id else 'Unknown'
        visit_by_user[uid]['visits'] += 1
    for w in work_logs:
        uid = w.user_id or 0
        visit_by_user[uid]['name'] = _user_label(w.user) if w.user_id else 'Unknown'
        visit_by_user[uid]['visits'] += 1

    visit_user_rows = [
        {'id': k, 'name': v['name'], 'visits': v['visits']}
        for k, v in sorted(visit_by_user.items(), key=lambda x: -x[1]['visits'])
    ]
    visit_rows = [
        {
            'id': v.id,
            'todo_id': v.todo_id,
            'todo_title': v.todo.title if v.todo_id else '',
            'project_name': v.todo.project.name if v.todo_id and v.todo.project_id else '',
            'user': _user_label(v.user) if v.user_id else '—',
            'visited_at': v.visited_at.isoformat(timespec='minutes') if v.visited_at else '',
            'source': v.source,
            'source_label': _VISIT_SOURCE_LABELS.get(v.source, v.source),
            'detail': '',
            'kind': 'visit',
        }
        for v in visits
    ]
    for c in comments:
        visit_rows.append({
            'id': f'c{c.id}',
            'todo_id': c.todo_id,
            'todo_title': c.todo.title if c.todo_id else '',
            'project_name': c.todo.project.name if c.todo_id and c.todo.project_id else '',
            'user': _user_label(c.author) if c.author_id else '—',
            'visited_at': c.created_at.isoformat(timespec='minutes') if c.created_at else '',
            'source': 'comment',
            'source_label': 'Comment',
            'detail': (c.body or '')[:300],
            'kind': 'comment',
        })
    for w in work_logs:
        detail = f'{int(w.minutes or 0)} min'
        if w.note:
            detail += f' — {(w.note or "")[:200]}'
        visit_rows.append({
            'id': f'w{w.id}',
            'todo_id': w.todo_id,
            'todo_title': w.todo.title if w.todo_id else '',
            'project_name': w.todo.project.name if w.todo_id and w.todo.project_id else '',
            'user': _user_label(w.user) if w.user_id else '—',
            'visited_at': w.created_at.isoformat(timespec='minutes') if w.created_at else '',
            'source': 'work_log',
            'source_label': 'Work log',
            'detail': detail,
            'kind': 'work_log',
        })
    visit_rows.sort(key=lambda r: r.get('visited_at') or '', reverse=True)
    visit_rows = visit_rows[:250]

    if scope_user_ids is not None:
        assignees = assignees_payload_for_scope(scope_user_ids)
    else:
        assignees = _assignees_for_groups(group_ids, viewer=request.user)

    return render(request, 'services/todo_dashboard.html', {
        'access_denied': False,
        'assignees': assignees,
        'filter_user_id': filter_user,
        'filter_period': filter_period,
        'filter_date_from': filter_date_from[:10] if filter_date_from else '',
        'filter_date_to': filter_date_to[:10] if filter_date_to else '',
        'filter_report': filter_report,
        'period_label': period_label,
        'group_rows_json': json.dumps(group_rows, ensure_ascii=False),
        'user_rows_json': json.dumps(user_rows, ensure_ascii=False),
        'completed_json': json.dumps(completed, ensure_ascii=False),
        'approval_logs_json': json.dumps([_serialize_approval(a) for a in approvals], ensure_ascii=False),
        'daily_logs_json': json.dumps([_serialize_daily_log(l) for l in daily_logs], ensure_ascii=False),
        'visit_logs_json': json.dumps(visit_rows, ensure_ascii=False),
        'visit_user_rows_json': json.dumps(visit_user_rows, ensure_ascii=False),
        'org_hierarchy_json': json.dumps(org_report.get('offices') or [], ensure_ascii=False),
        'delay_tasks_json': json.dumps(org_report.get('delay_tasks') or [], ensure_ascii=False),
        'org_report_role': org_report.get('report_role') or 'none',
        'org_totals': org_report.get('totals') or {},
        'is_todo_admin': _is_todo_admin(request.user),
        'is_pmo': is_pmo,
        'stats': {
            'tasks': len(todos),
            'completed': len(completed),
            'pending_moves': pending_moves,
            'total_final_time': _fmt_seconds(total_final_seconds),
            'total_live_time': _fmt_seconds(total_live_seconds),
            'daily_minutes': daily_minutes,
            'approvals': len(approvals),
            'visits': len(visits),
            'overdue': overdue_total,
            'critical': critical_total,
        },
    })


@login_required
@require_page_permission(TODO_PAGE)
@require_POST
def todo_project_create_ajax(request):
    if not _can_manage_project(request.user):
        return JsonResponse({'success': False, 'message': 'Only admins and supervisors can manage projects'}, status=403)
    name = (request.POST.get('name') or '').strip()
    if not name:
        return JsonResponse({'success': False, 'message': 'Project name is required'})
    group_ids = _group_ids_for(request.user)
    if not group_ids and not (request.user.is_superuser or request.user.is_staff):
        return JsonResponse({'success': False, 'message': 'No accessible work group'}, status=403)
    try:
        work_group_id = int(request.POST.get('work_group_id') or 0)
    except (TypeError, ValueError):
        work_group_id = 0
    if not work_group_id or (work_group_id not in group_ids and not (request.user.is_superuser or request.user.is_staff)):
        work_group_id = group_ids[0] if group_ids else 0
    if not work_group_id:
        return JsonResponse({'success': False, 'message': 'No accessible work group'}, status=403)
    work_group = get_object_or_404(WorkGroup, group_id=work_group_id, is_active=True)
    priority = (request.POST.get('priority') or WorkGroupTodoProject.PRIORITY_MEDIUM).strip()
    if priority not in dict(WorkGroupTodoProject.PRIORITY_CHOICES):
        priority = WorkGroupTodoProject.PRIORITY_MEDIUM
    project = WorkGroupTodoProject.objects.create(
        work_group=work_group,
        name=name[:200],
        description=(request.POST.get('description') or '')[:4000],
        color=(request.POST.get('color') or '#7c3aed').strip()[:16],
        priority=priority,
        created_by=request.user,
    )
    return JsonResponse({'success': True, 'project': _serialize_project(project, 0)})


@login_required
@require_page_permission(TODO_PAGE)
@require_http_methods(['POST'])
def todo_project_update_ajax(request, project_id: int):
    if not _can_manage_project(request.user):
        return JsonResponse({'success': False, 'message': 'Only admins and supervisors can manage projects'}, status=403)
    group_ids = _group_ids_for(request.user)
    project = get_object_or_404(WorkGroupTodoProject.objects.select_related('work_group'), pk=project_id)
    if project.work_group_id not in group_ids and not (request.user.is_superuser or request.user.is_staff):
        return JsonResponse({'success': False, 'message': 'Access denied'}, status=403)
    if 'name' in request.POST:
        name = (request.POST.get('name') or '').strip()
        if name:
            project.name = name[:200]
    if 'description' in request.POST:
        project.description = (request.POST.get('description') or '')[:4000]
    if 'color' in request.POST:
        project.color = (request.POST.get('color') or project.color)[:16]
    if 'priority' in request.POST:
        priority = (request.POST.get('priority') or '').strip()
        if priority in dict(WorkGroupTodoProject.PRIORITY_CHOICES):
            project.priority = priority
    project.save()
    return JsonResponse({'success': True, 'project': _serialize_project(project, project.tasks.count())})


@login_required
@require_page_permission(TODO_PAGE)
@require_POST
def todo_project_delete_ajax(request, project_id: int):
    if not _can_manage_project(request.user):
        return JsonResponse({'success': False, 'message': 'Only admins and supervisors can manage projects'}, status=403)
    group_ids = _group_ids_for(request.user)
    project = get_object_or_404(WorkGroupTodoProject, pk=project_id)
    if project.work_group_id not in group_ids and not (request.user.is_superuser or request.user.is_staff):
        return JsonResponse({'success': False, 'message': 'Access denied'}, status=403)
    project.delete()
    return JsonResponse({'success': True})


@login_required
@require_page_permission(TODO_PAGE)
@require_POST
def todo_create_ajax(request):
    if not (_can_field(request.user, FIELD_CREATE) or _can_manage_project(request.user)):
        return JsonResponse({'success': False, 'message': 'You do not have permission to create tasks'}, status=403)
    title = (request.POST.get('title') or '').strip()
    if not title:
        return JsonResponse({'success': False, 'message': 'Title is required'})
    group_ids = _group_ids_for(request.user)
    raw_project = request.POST.get('project_id') or ''
    project = None
    if raw_project:
        try:
            project = WorkGroupTodoProject.objects.filter(
                pk=int(raw_project), work_group_id__in=group_ids, is_active=True
            ).select_related('work_group').first()
        except (TypeError, ValueError):
            project = None
    if not project:
        return JsonResponse({'success': False, 'message': 'Project is required'})
    work_group = project.work_group

    if _can_assign_tasks(request.user):
        assignee_ids = _sanitize_assignee_ids_for_viewer(
            request.user, _parse_assignee_ids(request),
        )
    else:
        # Members creating under a project assign the task to themselves by default.
        assignee_ids = [request.user.id]

    scheduled_start = _parse_dt(request.POST.get('scheduled_start') or '')
    scheduled_end = _parse_dt(request.POST.get('scheduled_end') or '')
    explicit_end = bool(scheduled_end)

    status = request.POST.get('status') or WorkGroupTodo.STATUS_BACKLOG
    if status not in dict(WorkGroupTodo.STATUS_CHOICES):
        status = WorkGroupTodo.STATUS_BACKLOG
    priority = request.POST.get('priority') or WorkGroupTodo.PRIORITY_MEDIUM
    if priority not in dict(WorkGroupTodo.PRIORITY_CHOICES):
        priority = WorkGroupTodo.PRIORITY_MEDIUM
    task_type = (request.POST.get('task_type') or WorkGroupTodo.TYPE_REQUEST).strip()[:64]
    valid_types = {c for c, _ in _type_choices()}
    if task_type not in valid_types and task_type not in dict(WorkGroupTodo.TYPE_CHOICES):
        # allow newly typed code if exists in DB inactive check skipped
        if not WorkGroupTodoType.objects.filter(code=task_type).exists():
            task_type = WorkGroupTodo.TYPE_REQUEST

    duration_days = None
    raw_dur = (request.POST.get('duration_days') or '').strip()
    if raw_dur:
        try:
            duration_days = max(1, int(raw_dur))
        except (TypeError, ValueError):
            return JsonResponse({'success': False, 'message': 'Invalid duration days'})

    needs_subtasks = (request.POST.get('needs_subtasks') or '') in ('1', 'true', 'on', 'yes')
    allow_extend = (request.POST.get('allow_extend') or '') in ('1', 'true', 'on', 'yes')
    dependency_log_enabled = (request.POST.get('dependency_log_enabled') or '') in ('1', 'true', 'on', 'yes')

    todo = WorkGroupTodo(
        work_group=work_group,
        project=project,
        title=title[:255],
        description=(request.POST.get('description') or '')[:4000],
        category=(request.POST.get('category') or '')[:128],
        task_type=task_type,
        priority=priority,
        status=status,
        created_by=request.user,
        duration_days=duration_days,
        scheduled_start=scheduled_start,
        scheduled_end=scheduled_end,
        needs_subtasks=needs_subtasks,
        allow_extend=allow_extend,
        dependency_log_enabled=dependency_log_enabled,
    )
    _start_timer_if_needed(todo, status)
    if status == WorkGroupTodo.STATUS_BACKLOG:
        _normalize_backlog_timing(todo, save=False)
    else:
        _sync_countdown_for_status(todo, status)
    todo.save()
    _set_assignees(todo, assignee_ids)
    if _can_set_todo_viewers(request.user) and 'viewer_ids' in request.POST:
        _set_viewers(
            todo,
            _sanitize_assignee_ids_for_viewer(request.user, _parse_viewer_ids(request)),
        )
    if explicit_end:
        _recompute_deadline(todo, prefer_explicit_end=True)
        todo.save(update_fields=['deadline', 'deadline_at', 'scheduled_end', 'updated_at'])
    if _can_manage_subtasks(request.user) and (needs_subtasks or request.POST.get('subtasks_json')):
        _sync_subtasks(todo, request.POST.get('subtasks_json') or '[]', viewer=request.user)
    _log_todo_visit(todo, request.user, WorkGroupTodoVisitLog.SOURCE_CREATE)
    return JsonResponse({'success': True, 'todo': _todo_for_response(todo.pk, request.user, light=True)})


@login_required
@require_page_permission(TODO_PAGE)
@require_http_methods(['POST'])
def todo_update_ajax(request, todo_id: int):
    """Metadata update only (not Kanban move). Manager/creator can edit freely."""
    group_ids = _group_ids_for(request.user)
    todo = get_object_or_404(
        WorkGroupTodo.objects.select_related('work_group', 'project', 'assigned_to', 'created_by', 'pending_by'),
        pk=todo_id,
    )
    if not _can_access_todo(request.user, todo):
        return JsonResponse({'success': False, 'message': 'Access denied'}, status=403)
    if _is_viewer_only(request.user, todo):
        return JsonResponse({'success': False, 'message': 'Viewers have read-only access'}, status=403)

    if 'title' in request.POST:
        title = (request.POST.get('title') or '').strip()
        if title:
            todo.title = title[:255]
    if 'description' in request.POST:
        todo.description = (request.POST.get('description') or '')[:4000]
    if 'category' in request.POST:
        todo.category = (request.POST.get('category') or '')[:128]
    if 'priority' in request.POST:
        priority = request.POST.get('priority')
        if priority in dict(WorkGroupTodo.PRIORITY_CHOICES):
            todo.priority = priority
    if 'task_type' in request.POST:
        task_type = (request.POST.get('task_type') or '').strip()[:64]
        if task_type:
            todo.task_type = task_type
    if 'project_id' in request.POST:
        raw = request.POST.get('project_id') or ''
        if raw:
            try:
                proj = WorkGroupTodoProject.objects.filter(
                    pk=int(raw), work_group_id__in=group_ids, is_active=True
                ).first()
                if proj:
                    todo.project = proj
                    todo.work_group_id = proj.work_group_id
            except (TypeError, ValueError):
                pass
    if 'duration_days' in request.POST:
        # Duration locked once the task is assigned to someone.
        if not _assignee_users(todo):
            raw = (request.POST.get('duration_days') or '').strip()
            if not raw:
                todo.duration_days = None
            else:
                try:
                    todo.duration_days = max(1, int(raw))
                except (TypeError, ValueError):
                    return JsonResponse({'success': False, 'message': 'Invalid duration days'})
    if 'scheduled_start' in request.POST:
        todo.scheduled_start = _parse_dt(request.POST.get('scheduled_start') or '')
    explicit_end = False
    if 'scheduled_end' in request.POST:
        todo.scheduled_end = _parse_dt(request.POST.get('scheduled_end') or '')
        explicit_end = bool(todo.scheduled_end)
    if 'needs_subtasks' in request.POST:
        todo.needs_subtasks = (request.POST.get('needs_subtasks') or '') in ('1', 'true', 'on', 'yes')
    if 'allow_extend' in request.POST:
        todo.allow_extend = (request.POST.get('allow_extend') or '') in ('1', 'true', 'on', 'yes')
    if 'dependency_log_enabled' in request.POST:
        todo.dependency_log_enabled = (request.POST.get('dependency_log_enabled') or '') in (
            '1', 'true', 'on', 'yes',
        )

    # Direct status change: PMO/Todo Admin freely; return-to-Backlog also for team heads.
    if 'status' in request.POST and not todo.pending_status:
        new_status = request.POST.get('status')
        if new_status in dict(WorkGroupTodo.STATUS_CHOICES) and new_status != todo.status:
            if new_status == WorkGroupTodo.STATUS_BACKLOG:
                if not _can_return_to_backlog(request.user, todo):
                    return JsonResponse({
                        'success': False,
                        'message': 'Only the team head (or Todo Admin / PMO) can move a task back to Backlog',
                    }, status=403)
                _apply_status_change(todo, new_status, request.user, requested_by=request.user)
            elif _can_approve_todo(request.user, todo):
                _apply_status_change(todo, new_status, request.user, requested_by=request.user)

    _recompute_deadline(todo, prefer_explicit_end=explicit_end)
    todo.save()
    if _can_assign_tasks(request.user) and (
        'assigned_to_ids' in request.POST or 'assigned_to_id' in request.POST
    ):
        _set_assignees(
            todo,
            _sanitize_assignee_ids_for_viewer(request.user, _parse_assignee_ids(request)),
        )
        if explicit_end:
            _recompute_deadline(todo, prefer_explicit_end=True)
            todo.save(update_fields=['deadline', 'deadline_at', 'scheduled_end', 'updated_at'])
    elif todo.duration_days or explicit_end:
        _recompute_deadline(todo, prefer_explicit_end=explicit_end)
        todo.save(update_fields=['deadline', 'deadline_at', 'scheduled_end', 'updated_at'])
    if _can_set_todo_viewers(request.user) and 'viewer_ids' in request.POST:
        _set_viewers(
            todo,
            _sanitize_assignee_ids_for_viewer(request.user, _parse_viewer_ids(request)),
        )
    if _can_manage_subtasks(request.user) and (
        'subtasks_json' in request.POST or todo.needs_subtasks
    ):
        _sync_subtasks(todo, request.POST.get('subtasks_json') or '[]', viewer=request.user)
    _log_todo_visit(todo, request.user, WorkGroupTodoVisitLog.SOURCE_EDIT)
    return JsonResponse({'success': True, 'todo': _todo_for_response(todo.pk, request.user, light=True)})


@login_required
@require_page_permission(TODO_PAGE)
@require_POST
def todo_type_create_ajax(request):
    can = (
        _can_field(request.user, FIELD_MANAGE_TYPES)
        or _can_field(request.user, FIELD_CREATE)
        or request.user.is_superuser
        or request.user.is_staff
    )
    if not can:
        return JsonResponse({'success': False, 'message': 'Only Todo List admins can add types'}, status=403)
    name = (request.POST.get('name') or '').strip()
    if not name:
        return JsonResponse({'success': False, 'message': 'Type name is required'})
    code = (request.POST.get('code') or '').strip().lower()
    code = slugify(code or name).replace('-', '_')[:64] or re.sub(r'\W+', '_', name.lower())[:64]
    if WorkGroupTodoType.objects.filter(Q(code=code) | Q(name__iexact=name)).exists():
        existing = WorkGroupTodoType.objects.filter(Q(code=code) | Q(name__iexact=name)).first()
        existing.is_active = True
        existing.save(update_fields=['is_active'])
        return JsonResponse({'success': True, 'type': {'code': existing.code, 'name': existing.name}})
    obj = WorkGroupTodoType.objects.create(
        name=name[:100],
        code=code,
        created_by=request.user,
        sort_order=200,
    )
    return JsonResponse({'success': True, 'type': {'code': obj.code, 'name': obj.name}})


@login_required
@require_page_permission(TODO_PAGE)
@require_POST
def todo_move_ajax(request, todo_id: int):
    """
    Kanban drag rules:
    - Todo Admin / PMO: apply any column immediately (comment optional).
    - Members: may move to Pause immediately (no approval); other columns
      require a comment and stay pending until an admin approves/rejects.
    """
    group_ids = _group_ids_for(request.user)
    todo = get_object_or_404(
        WorkGroupTodo.objects.select_related('work_group', 'project', 'assigned_to', 'created_by', 'pending_by'),
        pk=todo_id,
    )
    if not _can_access_todo(request.user, todo):
        return JsonResponse({'success': False, 'message': 'Access denied'}, status=403)
    if _is_viewer_only(request.user, todo):
        return JsonResponse({'success': False, 'message': 'Viewers have read-only access'}, status=403)
    if todo.is_time_final and todo.status == WorkGroupTodo.STATUS_DONE:
        return JsonResponse({'success': False, 'message': 'Completed tasks are finalized'}, status=400)

    to_status = (request.POST.get('status') or '').strip()
    if to_status not in dict(WorkGroupTodo.STATUS_CHOICES):
        return JsonResponse({'success': False, 'message': 'Invalid status'})
    if to_status == todo.status and not todo.pending_status:
        return JsonResponse({'success': True, 'todo': _todo_for_response(todo.pk, request.user, light=True)})

    move_comment = (request.POST.get('comment') or '').strip()
    from_status = todo.status

    # Only team head / PMO / todo admin may return a task to Backlog
    if (
        to_status == WorkGroupTodo.STATUS_BACKLOG
        and from_status != WorkGroupTodo.STATUS_BACKLOG
        and not _can_return_to_backlog(request.user, todo)
    ):
        return JsonResponse({
            'success': False,
            'message': 'Only the team head (or Todo Admin / PMO) can move a task back to Backlog',
        }, status=403)

    # Todo Admin / PMO: permanent move immediately
    if _can_approve_todo(request.user, todo):
        if todo.pending_status:
            todo.pending_status = ''
            todo.pending_by = None
            todo.pending_at = None
        _apply_status_change(todo, to_status, request.user, requested_by=request.user)
        todo.save()
        if move_comment:
            _add_comment(todo, request.user, move_comment, is_move_note=True)
        _log_approval(
            todo, WorkGroupTodoApprovalLog.ACTION_APPROVE, request.user, request.user,
            from_status, to_status, move_comment or 'Direct board move by Todo Admin',
        )
        _log_todo_visit(todo, request.user, WorkGroupTodoVisitLog.SOURCE_MOVE)
        return JsonResponse({
            'success': True,
            'todo': _todo_for_response(todo.pk, request.user, light=True),
            'mode': 'confirmed',
        })

    # Team head may return to Backlog immediately
    if (
        to_status == WorkGroupTodo.STATUS_BACKLOG
        and _can_return_to_backlog(request.user, todo)
    ):
        if todo.pending_status:
            todo.pending_status = ''
            todo.pending_by = None
            todo.pending_at = None
        _apply_status_change(todo, to_status, request.user, requested_by=request.user)
        todo.save()
        if move_comment:
            _add_comment(todo, request.user, move_comment, is_move_note=True)
        _log_todo_visit(todo, request.user, WorkGroupTodoVisitLog.SOURCE_MOVE)
        return JsonResponse({
            'success': True,
            'todo': _todo_for_response(todo.pk, request.user, light=True),
            'mode': 'confirmed',
        })

    if not (_user_is_assignee(request.user, todo) or todo.created_by_id == request.user.id):
        return JsonResponse({'success': False, 'message': 'Only assignees can request a board move'}, status=403)

    # Assignees / experts: Backlog → In Progress starts the countdown (direct)
    if (
        MEMBER_BACKLOG_TO_PROGRESS
        and from_status == WorkGroupTodo.STATUS_BACKLOG
        and to_status == WorkGroupTodo.STATUS_PROGRESS
    ):
        if todo.pending_status:
            todo.pending_status = ''
            todo.pending_by = None
            todo.pending_at = None
        _apply_status_change(todo, to_status, request.user, requested_by=request.user)
        todo.save()
        if move_comment:
            _add_comment(todo, request.user, move_comment, is_move_note=True)
        _log_todo_visit(todo, request.user, WorkGroupTodoVisitLog.SOURCE_MOVE)
        return JsonResponse({
            'success': True,
            'todo': _todo_for_response(todo.pk, request.user, light=True),
            'mode': 'confirmed',
        })

    # Members may freely park work in Pause (no approval / comment required)
    if to_status in MEMBER_DIRECT_STATUSES:
        from_status = todo.status
        if todo.pending_status:
            todo.pending_status = ''
            todo.pending_by = None
            todo.pending_at = None
        _apply_status_change(todo, to_status, request.user, requested_by=request.user)
        todo.save()
        if move_comment:
            _add_comment(todo, request.user, move_comment, is_move_note=True)
        _log_todo_visit(todo, request.user, WorkGroupTodoVisitLog.SOURCE_MOVE)
        return JsonResponse({
            'success': True,
            'todo': _todo_for_response(todo.pk, request.user, light=True),
            'mode': 'confirmed',
        })

    # Other member moves: comment + pending for Todo Admin approval
    if not move_comment:
        return JsonResponse({
            'success': False,
            'message': 'Please add a comment before moving the task on the board',
            'require_comment': True,
        }, status=400)

    if todo.pending_status and todo.pending_status == to_status:
        return JsonResponse({
            'success': True,
            'todo': _todo_for_response(todo.pk, request.user, light=True),
            'mode': 'pending',
        })

    _add_comment(todo, request.user, move_comment, is_move_note=True)
    # Pause clocks ONLY for Need Review / Completed pending moves.
    # Backlog ↔ In Progress must keep the work timer and duration burndown running.
    if to_status in COUNTDOWN_PAUSE_STATUSES:
        _pause_timer(todo)
        _pause_countdown(todo)
    todo.pending_status = to_status
    todo.pending_by = request.user
    todo.pending_at = timezone.now()
    todo.save()
    _log_todo_visit(todo, request.user, WorkGroupTodoVisitLog.SOURCE_MOVE)
    return JsonResponse({
        'success': True,
        'todo': _todo_for_response(todo.pk, request.user, light=True),
        'mode': 'pending',
    })


@login_required
@require_page_permission(TODO_PAGE)
@require_POST
def todo_approve_move_ajax(request, todo_id: int):
    group_ids = _group_ids_for(request.user)
    todo = get_object_or_404(
        WorkGroupTodo.objects.select_related('work_group', 'project', 'assigned_to', 'created_by', 'pending_by'),
        pk=todo_id,
    )
    if not _can_access_todo(request.user, todo):
        return JsonResponse({'success': False, 'message': 'Access denied'}, status=403)
    if not _can_approve_todo(request.user, todo):
        return JsonResponse({'success': False, 'message': 'Only Todo Admin / PMO can approve'}, status=403)
    if not todo.pending_status:
        return JsonResponse({'success': False, 'message': 'No pending move'}, status=400)

    to_status = todo.pending_status
    from_status = todo.status
    requested_by = todo.pending_by
    note = (request.POST.get('comment') or '').strip()
    todo.pending_status = ''
    todo.pending_by = None
    todo.pending_at = None
    _apply_status_change(todo, to_status, request.user, requested_by=requested_by)
    todo.save()
    if note:
        _add_comment(todo, request.user, note, is_move_note=True)
    _log_approval(
        todo, WorkGroupTodoApprovalLog.ACTION_APPROVE, request.user, requested_by,
        from_status, to_status, note or 'Approved',
    )
    return JsonResponse({'success': True, 'todo': _todo_for_response(todo.pk, request.user, light=True)})


@login_required
@require_page_permission(TODO_PAGE)
@require_POST
def todo_reject_move_ajax(request, todo_id: int):
    group_ids = _group_ids_for(request.user)
    todo = get_object_or_404(
        WorkGroupTodo.objects.select_related('work_group', 'project', 'assigned_to', 'created_by', 'pending_by'),
        pk=todo_id,
    )
    if not _can_access_todo(request.user, todo):
        return JsonResponse({'success': False, 'message': 'Access denied'}, status=403)
    if not _can_approve_todo(request.user, todo):
        return JsonResponse({'success': False, 'message': 'Only Todo Admin / PMO can reject'}, status=403)
    if not todo.pending_status:
        return JsonResponse({'success': False, 'message': 'No pending move'}, status=400)

    reject_comment = (request.POST.get('comment') or '').strip()
    if not reject_comment:
        return JsonResponse({
            'success': False,
            'message': 'A rejection comment is required — explain why the task returns to the previous stage',
            'require_comment': True,
        }, status=400)

    to_status = todo.pending_status
    from_status = todo.status
    requested_by = todo.pending_by
    _add_comment(todo, request.user, f'[Rejected] {reject_comment}', is_move_note=True)
    _log_approval(
        todo, WorkGroupTodoApprovalLog.ACTION_REJECT, request.user, requested_by,
        from_status, to_status, reject_comment,
    )

    # Stay on previous confirmed stage; clear pending and resume timer + duration clock.
    todo.pending_status = ''
    todo.pending_by = None
    todo.pending_at = None
    rejected_pause_column = to_status in COUNTDOWN_PAUSE_STATUSES
    if todo.status == WorkGroupTodo.STATUS_PAUSE:
        _pause_timer(todo)
        _pause_countdown(todo)
    elif rejected_pause_column:
        # Rejected Need Review / Completed: count the paused interval again
        # (do not gift frozen time back to the assignee).
        _clear_timer_pause_count_gap(todo)
        _clear_countdown_pause_without_credit(todo)
        if todo.status == WorkGroupTodo.STATUS_REVIEW:
            todo.status = WorkGroupTodo.STATUS_PROGRESS
        if todo.status in ACTIVE_TIMER_STATUSES:
            _start_timer_if_needed(todo, todo.status)
    elif todo.status in ACTIVE_TIMER_STATUSES:
        # Pending was Backlog/In Progress — clocks should never have paused; undo if they did.
        _clear_timer_pause_exclude_gap(todo)
        _clear_countdown_pause_without_credit(todo)
        _start_timer_if_needed(todo, todo.status)
    else:
        if from_status in COUNTDOWN_PAUSE_STATUSES or to_status in COUNTDOWN_PAUSE_STATUSES:
            if todo.status == WorkGroupTodo.STATUS_REVIEW:
                todo.status = WorkGroupTodo.STATUS_PROGRESS
            _clear_timer_pause_count_gap(todo)
            _clear_countdown_pause_without_credit(todo)
            _start_timer_if_needed(todo, todo.status)
    todo.save()
    return JsonResponse({'success': True, 'todo': _todo_for_response(todo.pk, request.user, light=True)})


@login_required
@require_page_permission(TODO_PAGE)
@require_POST
def todo_delete_ajax(request, todo_id: int):
    if not _can_field(request.user, FIELD_DELETE):
        return JsonResponse({'success': False, 'message': 'You do not have permission to delete tasks'}, status=403)
    group_ids = _group_ids_for(request.user)
    todo = get_object_or_404(WorkGroupTodo, pk=todo_id)
    if not _can_access_todo(request.user, todo):
        return JsonResponse({'success': False, 'message': 'Access denied'}, status=403)
    todo.delete()
    return JsonResponse({'success': True})


@login_required
@require_page_permission(TODO_PAGE)
@require_GET
def todo_detail_ajax(request, todo_id: int):
    """Full task payload for edit modal (subtasks included)."""
    group_ids = _group_ids_for(request.user)
    todo = get_object_or_404(
        WorkGroupTodo.objects.select_related(
            'work_group', 'project', 'assigned_to', 'created_by', 'pending_by'
        ).prefetch_related('assignees', 'subtask_items__assignees').annotate(
            _comment_count=Count('comments')
        ),
        pk=todo_id,
    )
    if not _can_access_todo(request.user, todo):
        return JsonResponse({'success': False, 'message': 'Access denied'}, status=403)
    _log_todo_visit(todo, request.user, WorkGroupTodoVisitLog.SOURCE_DETAIL)
    payload = _serialize(todo, request.user, can_approve=_is_pmo(request.user), light=False)
    # Re-fetch activity after this open so the current read is included.
    payload['activity_logs'] = _todo_activity_logs(todo)
    return JsonResponse({'success': True, 'todo': payload})


@login_required
@require_page_permission(TODO_PAGE)
@require_GET
def todo_comments_list_ajax(request, todo_id: int):
    group_ids = _group_ids_for(request.user)
    todo = get_object_or_404(WorkGroupTodo.objects.only('id', 'work_group_id'), pk=todo_id)
    if not _can_access_todo(request.user, todo):
        return JsonResponse({'success': False, 'message': 'Access denied'}, status=403)
    comments = [
        _serialize_comment(c)
        for c in todo.comments.select_related('author').order_by('-created_at')[:50]
    ]
    return JsonResponse({'success': True, 'comments': comments, 'comment_count': len(comments)})


@login_required
@require_page_permission(TODO_PAGE)
@require_POST
def todo_comment_ajax(request, todo_id: int):
    group_ids = _group_ids_for(request.user)
    todo = get_object_or_404(WorkGroupTodo, pk=todo_id)
    if not _can_access_todo(request.user, todo):
        return JsonResponse({'success': False, 'message': 'Access denied'}, status=403)
    body = (request.POST.get('body') or request.POST.get('comment') or '').strip()
    if not body:
        return JsonResponse({'success': False, 'message': 'Comment is required'})
    c = _add_comment(todo, request.user, body, is_move_note=False)
    return JsonResponse({
        'success': True,
        'comment': _serialize_comment(c),
        # Client increments local count — avoids an extra COUNT(*) query.
    })


def _daily_log_today() -> date:
    """Safe local calendar date (works with USE_TZ on or off)."""
    return _as_local(timezone.now()).date()


def _create_daily_log_from_request(request):
    """
    Parse POST and create a daily log.
    Todo Admin may set ``user_id`` to log on behalf of a team member.
    Returns (True, log) or (False, error_message).
    """
    title = (request.POST.get('title') or '').strip()
    if not title:
        return False, 'Activity title is required'
    unit = (request.POST.get('duration_unit') or WorkGroupTodoDailyLog.UNIT_HOUR).strip()
    if unit not in dict(WorkGroupTodoDailyLog.UNIT_CHOICES):
        unit = WorkGroupTodoDailyLog.UNIT_HOUR
    try:
        value = Decimal(str(request.POST.get('duration_value') or '0').replace(',', '.'))
    except (InvalidOperation, TypeError, ValueError):
        return False, 'Invalid duration value'
    if value <= 0:
        return False, 'Duration must be greater than zero'

    raw_date = (request.POST.get('work_date') or '').strip()
    if raw_date:
        try:
            work_date = datetime.strptime(raw_date, '%Y-%m-%d').date()
        except ValueError:
            return False, 'Invalid work date'
    else:
        work_date = _daily_log_today()

    group_ids = _group_ids_for(request.user)
    work_group = None
    if group_ids:
        work_group = WorkGroup.objects.filter(group_id=group_ids[0]).first()

    log_user = request.user
    raw_user = (request.POST.get('user_id') or '').strip()
    if raw_user and _is_todo_admin(request.user):
        try:
            uid = int(raw_user)
            allowed_ids = set(
                WorkGroupUser.objects.filter(work_group_id__in=group_ids)
                .values_list('user_id', flat=True)
            )
            # Also allow assignees from the assignable pool.
            from .todo_org import report_scope_user_ids
            scope = report_scope_user_ids(request.user)
            if scope is None:
                allowed_ids.update(
                    u['id'] for u in _assignees_for_groups(group_ids, viewer=request.user)
                )
            else:
                allowed_ids.update(scope)
            if uid in allowed_ids or uid == request.user.id:
                target = User.objects.filter(pk=uid, is_active=True).first()
                if target:
                    log_user = target
                else:
                    return False, 'Selected person not found'
            else:
                return False, 'Selected person is outside your admin scope'
        except (TypeError, ValueError):
            return False, 'Invalid person'

    todo = None
    raw_todo = (request.POST.get('todo_id') or '').strip()
    if raw_todo:
        try:
            todo_qs = WorkGroupTodo.objects.filter(pk=int(raw_todo)).filter(
                Q(work_group_id__in=group_ids)
                | _assigned_todo_q(request.user)
                | _assigned_todo_q(log_user)
            )
            todo = todo_qs.first()
        except (TypeError, ValueError):
            todo = None

    try:
        log = WorkGroupTodoDailyLog(
            user=log_user,
            work_group=work_group,
            todo=todo,
            work_date=work_date,
            title=title[:255],
            duration_value=value,
            duration_unit=unit,
            note=(request.POST.get('note') or '')[:4000],
        )
        log.recompute_minutes()
        log.save()
    except Exception:
        logger.exception('Failed to create daily log for user_id=%s', getattr(log_user, 'id', None))
        return False, 'Could not save daily log. Please try again.'
    return True, log


@login_required
@require_page_permission(TODO_PAGE)
@require_http_methods(['GET', 'POST'])
def todo_daily_log_view(request):
    """Daily Work Log — members see own logs; Todo Admin sees all group logs."""
    from .todo_org import can_view_org_reports

    # Classic form POST (works even if JS fails); AJAX also accepted here.
    if request.method == 'POST':
        ok, result = _create_daily_log_from_request(request)
        wants_json = (
            request.headers.get('X-Requested-With') == 'XMLHttpRequest'
            or (request.META.get('HTTP_ACCEPT') or '').find('application/json') >= 0
            or request.POST.get('ajax') == '1'
        )
        if wants_json:
            if ok:
                return JsonResponse({'success': True, 'log': _serialize_daily_log(result)})
            return JsonResponse({'success': False, 'message': result}, status=400)
        if ok:
            messages.success(request, 'Daily log saved.')
        else:
            messages.error(request, result)
        return redirect('todo_daily_log')

    group_ids = _group_ids_for(request.user)
    is_admin = _is_todo_admin(request.user)
    is_pmo = _is_pmo(request.user)
    my_assigned_count = WorkGroupTodo.objects.filter(_assigned_todo_q(request.user)).distinct().count()

    log_qs = WorkGroupTodoDailyLog.objects.select_related('todo', 'user', 'work_group')
    if is_admin:
        # Oversight: every log tied to visible work groups (or authored by their members).
        member_ids = list(
            WorkGroupUser.objects.filter(work_group_id__in=group_ids)
            .values_list('user_id', flat=True).distinct()
        )
        log_qs = log_qs.filter(
            Q(work_group_id__in=group_ids) | Q(user_id__in=member_ids)
        )
    else:
        log_qs = log_qs.filter(user=request.user)
    logs = list(log_qs.order_by('-work_date', '-created_at')[:200 if is_admin else 100])
    total_minutes = sum(int(l.minutes_total or 0) for l in logs)
    if is_admin:
        my_todos = list(
            WorkGroupTodo.objects.filter(work_group_id__in=group_ids)
            .select_related('project', 'assigned_to')
            .prefetch_related('assignees')
            .distinct()
            .order_by('-updated_at')[:120]
        )
        team_members = _assignees_for_groups(group_ids, viewer=request.user)
    else:
        my_todos = list(
            WorkGroupTodo.objects.filter(_assigned_todo_q(request.user))
            .select_related('project', 'assigned_to')
            .prefetch_related('assignees')
            .distinct()
            .order_by('-updated_at')[:50]
        )
        team_members = []
    approval_logs = []
    if is_pmo:
        approval_logs = list(
            WorkGroupTodoApprovalLog.objects.filter(
                todo__work_group_id__in=group_ids
            ).select_related('todo', 'actor', 'requested_by').order_by('-created_at')[:40]
        )
    logs_data = [_serialize_daily_log(l) for l in logs]
    my_todos_data = [
        {
            'id': t.id,
            'title': t.title,
            'project': t.project.name if t.project_id else '',
            'assignee_ids': [u.id for u in _assignee_users(t)],
        }
        for t in my_todos
    ]
    return render(request, 'services/todo_daily_log.html', {
        'logs': logs,
        'logs_data': logs_data,
        'my_todos_data': my_todos_data,
        'team_members': team_members,
        'team_members_json': json.dumps(team_members, ensure_ascii=False),
        'my_assigned_count': my_assigned_count,
        'total_minutes': total_minutes,
        'log_count': len(logs),
        'is_pmo': is_pmo,
        'is_todo_admin': is_admin,
        'can_view_reports': is_pmo or can_view_org_reports(request.user),
        'approval_logs': approval_logs,
        'current_user_id': request.user.id,
    })


@login_required
@require_page_permission(TODO_PAGE)
@require_POST
def todo_daily_log_create_ajax(request):
    ok, result = _create_daily_log_from_request(request)
    if ok:
        return JsonResponse({'success': True, 'log': _serialize_daily_log(result)})
    status = 500 if result.startswith('Could not save') else 400
    return JsonResponse({'success': False, 'message': result}, status=status)


def _assignee_auto_seconds(todo: WorkGroupTodo, user) -> int:
    """Seconds since assign/create for this user until now (or their complete)."""
    start = todo.assigned_at or todo.created_at or timezone.now()
    now = timezone.now()
    state = WorkGroupTodoAssigneeState.objects.filter(todo=todo, user=user).first()
    if state and state.completed_at:
        end = state.completed_at
    elif state and state.countdown_paused_at:
        end = state.countdown_paused_at
    else:
        end = now
    if timezone.is_aware(start) and timezone.is_naive(end):
        end = timezone.make_aware(end, timezone.get_current_timezone())
    if timezone.is_naive(start) and timezone.is_aware(end):
        start = timezone.make_aware(start, timezone.get_current_timezone())
    return max(0, int((end - start).total_seconds()))


@login_required
@require_page_permission(TODO_PAGE)
@require_POST
def todo_work_log_ajax(request, todo_id: int):
    """Jira-like work log on a task; optionally mark the caller's unit/part complete."""
    todo = get_object_or_404(
        WorkGroupTodo.objects.select_related('work_group', 'project').prefetch_related('assignees'),
        pk=todo_id,
    )
    if not _can_access_todo(request.user, todo):
        return JsonResponse({'success': False, 'message': 'Access denied'}, status=403)
    if _is_viewer_only(request.user, todo):
        return JsonResponse({'success': False, 'message': 'Viewers cannot log work'}, status=403)
    if (
        not _user_is_assignee(request.user, todo)
        and not _is_todo_admin(request.user)
        and todo.created_by_id != request.user.id
    ):
        return JsonResponse({'success': False, 'message': 'Only assignees can log work on this task'}, status=403)

    try:
        minutes = int(float(str(request.POST.get('minutes') or '0').replace(',', '.')))
    except (TypeError, ValueError):
        return JsonResponse({'success': False, 'message': 'Invalid minutes'}, status=400)
    if minutes < 0:
        return JsonResponse({'success': False, 'message': 'Minutes cannot be negative'}, status=400)

    marks_complete = (request.POST.get('marks_complete') or '') in ('1', 'true', 'yes', 'on')
    note = (request.POST.get('note') or '').strip()[:4000]
    subtask = None
    raw_sub = (request.POST.get('subtask_id') or '').strip()
    if raw_sub:
        try:
            subtask = WorkGroupTodoSubtask.objects.filter(pk=int(raw_sub), parent=todo).first()
        except (TypeError, ValueError):
            subtask = None

    auto_seconds = _assignee_auto_seconds(todo, request.user)
    if minutes <= 0 and marks_complete:
        # Auto-fill time spent until this moment when completing my part.
        minutes = max(1, auto_seconds // 60)

    if minutes <= 0 and not marks_complete:
        return JsonResponse({'success': False, 'message': 'Enter time spent (minutes) or mark complete'}, status=400)

    wg = todo.work_group
    try:
        link = WorkGroupUser.objects.filter(user=request.user, work_group__is_active=True).select_related('work_group').first()
        if link:
            wg = link.work_group
    except Exception:
        pass

    # Dependency Log: block completing (and freeze later groups) until prior wave is done
    if marks_complete and getattr(todo, 'dependency_log_enabled', False):
        state_preview, _ = WorkGroupTodoAssigneeState.objects.get_or_create(
            todo=todo, user=request.user,
            defaults={'work_group': wg, 'status': WorkGroupTodoAssigneeState.STATUS_ACTIVE},
        )
        all_states = list(WorkGroupTodoAssigneeState.objects.filter(todo=todo))
        if not _assignee_dependency_unlocked(todo, state_preview, all_states):
            return JsonResponse({
                'success': False,
                'message': 'Dependency Log: prior work group must finish before your part can complete',
                'dependency_waiting': True,
            }, status=400)

    work = WorkGroupTodoWorkLog.objects.create(
        todo=todo,
        subtask=subtask,
        user=request.user,
        work_group=wg,
        minutes=minutes,
        note=note,
        marks_complete=marks_complete,
        auto_seconds=auto_seconds,
    )

    # Mirror into daily log for reports.
    try:
        daily = WorkGroupTodoDailyLog(
            user=request.user,
            work_group=wg,
            todo=todo,
            work_date=_daily_log_today(),
            title=(f'Work on #{todo.id}: {todo.title}')[:255],
            duration_value=Decimal(minutes),
            duration_unit=WorkGroupTodoDailyLog.UNIT_MINUTE,
            note=note,
        )
        daily.recompute_minutes()
        daily.save()
    except Exception:
        logger.exception('Mirror work log to daily log failed todo=%s', todo.pk)

    state, _created = WorkGroupTodoAssigneeState.objects.get_or_create(
        todo=todo, user=request.user,
        defaults={'work_group': wg, 'status': WorkGroupTodoAssigneeState.STATUS_ACTIVE},
    )
    state.logged_minutes = int(state.logged_minutes or 0) + int(minutes)
    state.work_group = state.work_group or wg
    if marks_complete:
        state.status = WorkGroupTodoAssigneeState.STATUS_DONE
        state.completed_at = timezone.now()
        state.countdown_paused_at = state.countdown_paused_at or timezone.now()
        if note:
            state.note = note
    state.save()

    # Dependency Log: unlock next work-group wave; freeze countdown while next is still blocked
    if marks_complete and getattr(todo, 'dependency_log_enabled', False):
        before_paused = bool(todo.countdown_paused_at)
        _unlock_dependency_wave(todo)
        todo.refresh_from_db(fields=['countdown_paused_at', 'countdown_paused_total_seconds'])
        remaining_active = WorkGroupTodoAssigneeState.objects.filter(
            todo=todo,
        ).exclude(status=WorkGroupTodoAssigneeState.STATUS_DONE).exists()
        if remaining_active and todo.countdown_paused_at and not before_paused:
            _add_comment(
                todo, request.user,
                '[Dependency Log] Prior group finished — countdown paused until next group is unlocked',
                is_move_note=True,
            )
        elif remaining_active and not todo.countdown_paused_at:
            _add_comment(
                todo, request.user,
                '[Dependency Log] Next group unlocked — countdown resumed',
                is_move_note=True,
            )

    # If every assignee finished their part → pause task-level duration clock
    # and move confirmed status to Need Review (awaiting PMO if needed).
    assignees = _assignee_users(todo)
    if assignees:
        states = list(WorkGroupTodoAssigneeState.objects.filter(todo=todo, user_id__in=[u.id for u in assignees]))
        if states and all(s.status == WorkGroupTodoAssigneeState.STATUS_DONE for s in states):
            if todo.status in ACTIVE_TIMER_STATUSES and not todo.pending_status:
                if _can_approve_todo(request.user, todo):
                    _apply_status_change(todo, WorkGroupTodo.STATUS_REVIEW, request.user, requested_by=request.user)
                    todo.save()
                else:
                    # Members: set pending Need Review with auto note.
                    todo.pending_status = WorkGroupTodo.STATUS_REVIEW
                    todo.pending_by = request.user
                    todo.pending_at = timezone.now()
                    _pause_timer(todo)
                    _pause_countdown(todo)
                    todo.save()
                    _add_comment(
                        todo, request.user,
                        '[Auto] All assignees completed their parts — moved to Need Review',
                        is_move_note=True,
                    )

    return JsonResponse({
        'success': True,
        'work_log_id': work.id,
        'todo': _todo_for_response(todo.pk, request.user, light=False),
    })


@login_required
@require_page_permission(TODO_PAGE)
@require_POST
def todo_extend_ajax(request, todo_id: int):
    """Extend duration for repeatable tasks (another full period)."""
    todo = get_object_or_404(
        WorkGroupTodo.objects.select_related('work_group', 'project'),
        pk=todo_id,
    )
    if not _can_access_todo(request.user, todo):
        return JsonResponse({'success': False, 'message': 'Access denied'}, status=403)
    if not getattr(todo, 'allow_extend', False):
        return JsonResponse({'success': False, 'message': 'This task is not marked as extendable'}, status=400)
    if not (_can_approve_todo(request.user, todo) or _can_manage_project(request.user)):
        return JsonResponse({
            'success': False,
            'message': 'Only team head / Todo Admin / PMO can extend duration',
        }, status=403)
    raw_days = (request.POST.get('days') or request.POST.get('duration_days') or '').strip()
    try:
        if raw_days:
            days = int(raw_days)
        else:
            # Default: one more copy of the original period (not the grown total)
            total = int(todo.duration_days or 0)
            count = int(todo.extend_count or 0)
            days = max(1, total // (count + 1)) if total else 0
    except (TypeError, ValueError):
        return JsonResponse({'success': False, 'message': 'Invalid days'}, status=400)
    if days <= 0:
        return JsonResponse({'success': False, 'message': 'Days must be positive'}, status=400)
    try:
        new_total = extend_todo_duration(todo, days)
    except ValueError as exc:
        return JsonResponse({'success': False, 'message': str(exc)}, status=400)
    _add_comment(
        todo, request.user,
        f'[Extend] Duration extended by {days} day(s) (total {new_total}; #{todo.extend_count})',
        is_move_note=True,
    )
    _log_todo_visit(todo, request.user, WorkGroupTodoVisitLog.SOURCE_EDIT)
    return JsonResponse({
        'success': True,
        'duration_days': new_total,
        'extend_count': todo.extend_count,
        'todo': _todo_for_response(todo.pk, request.user, light=False),
    })


@login_required
@require_page_permission(TODO_PAGE)
@require_POST
def todo_daily_log_delete_ajax(request, log_id: int):
    log = get_object_or_404(WorkGroupTodoDailyLog, pk=log_id)
    if log.user_id != request.user.id and not _is_todo_admin(request.user):
        return JsonResponse({'success': False, 'message': 'Access denied'}, status=403)
    log.delete()
    return JsonResponse({'success': True})


@login_required
@require_page_permission(TODO_PAGE)
@require_GET
def todo_dashboard_export_excel(request):
    from .todo_org import can_view_org_reports, report_scope_user_ids

    if not _is_pmo(request.user) and not can_view_org_reports(request.user):
        return JsonResponse({'success': False, 'message': 'Admins only'}, status=403)
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font
    except ImportError:
        return JsonResponse({'success': False, 'message': 'openpyxl is not installed'}, status=500)

    group_ids = _group_ids_for(request.user)
    filter_date_from = (request.GET.get('date_from') or '').strip()
    filter_date_to = (request.GET.get('date_to') or '').strip()
    period_start, period_end, period_label, filter_period = _dashboard_period_bounds(
        request.GET.get('period', 'all'),
        date_from=filter_date_from,
        date_to=filter_date_to,
    )
    filter_user = request.GET.get('user_id', '')
    is_pmo = _is_pmo(request.user)
    scope_user_ids = report_scope_user_ids(request.user) if not is_pmo else None

    def _as_local_date(dt):
        if dt is None:
            return None
        if timezone.is_aware(dt):
            return timezone.localtime(dt).date()
        return dt.date() if hasattr(dt, 'date') else dt

    wb = Workbook()

    ws1 = wb.active
    ws1.title = 'Tasks'
    ws1.append(['ID', 'Title', 'Project', 'Work Group', 'Status', 'Assignees', 'Duration days',
                'Delivery hour', 'Live seconds', 'Final', 'Pending', 'Created at'])
    if scope_user_ids is not None:
        task_qs = WorkGroupTodo.objects.filter(
            Q(assignees__id__in=scope_user_ids) | Q(assigned_to_id__in=scope_user_ids)
        )
    else:
        task_qs = WorkGroupTodo.objects.filter(work_group_id__in=group_ids)
    task_qs = task_qs.select_related('project', 'work_group').prefetch_related('assignees')
    if period_start is not None:
        task_qs = task_qs.filter(created_at__gte=period_start)
    if period_end is not None:
        task_qs = task_qs.filter(created_at__lte=period_end)
    if filter_user:
        try:
            uid = int(filter_user)
            task_qs = task_qs.filter(Q(assignees__id=uid) | Q(assigned_to_id=uid)).distinct()
        except (TypeError, ValueError):
            pass
    for t in task_qs.distinct():
        people = _assignee_users(t)
        timing = _timing_payload(t)
        ws1.append([
            t.id, t.title,
            t.project.name if t.project_id else '',
            t.work_group.group_name if t.work_group_id else '',
            t.status,
            ', '.join(_user_label(u) for u in people),
            t.duration_days or '',
            timing.get('delivery_hour') or '',
            t.live_elapsed_seconds(),
            'yes' if t.is_time_final else 'no',
            t.pending_status or '',
            t.created_at.isoformat(timespec='minutes') if t.created_at else '',
        ])

    ws2 = wb.create_sheet('Daily Logs')
    ws2.append(['Date', 'User', 'Title', 'Duration', 'Unit', 'Minutes', 'Task', 'Note'])
    if scope_user_ids is not None:
        daily_qs = WorkGroupTodoDailyLog.objects.filter(user_id__in=scope_user_ids)
    else:
        daily_qs = WorkGroupTodoDailyLog.objects.filter(
            Q(work_group_id__in=group_ids) | Q(user_id__in=list(
                WorkGroupUser.objects.filter(work_group_id__in=group_ids).values_list('user_id', flat=True)
            ))
        )
    daily_qs = daily_qs.select_related('user', 'todo')
    if period_start is not None:
        daily_qs = daily_qs.filter(work_date__gte=_as_local_date(period_start))
    if period_end is not None:
        daily_qs = daily_qs.filter(work_date__lte=_as_local_date(period_end))
    if filter_user:
        try:
            daily_qs = daily_qs.filter(user_id=int(filter_user))
        except (TypeError, ValueError):
            pass
    for log in daily_qs.order_by('-work_date')[:2000]:
        ws2.append([
            log.work_date.isoformat() if log.work_date else '',
            _user_label(log.user), log.title, float(log.duration_value),
            log.duration_unit, log.minutes_total,
            log.todo.title if log.todo_id else '', log.note or '',
        ])

    ws3 = wb.create_sheet('Approvals')
    ws3.append(['When', 'Action', 'Task', 'From', 'To', 'Actor', 'Requested by', 'Comment'])
    if scope_user_ids is not None:
        approval_qs = WorkGroupTodoApprovalLog.objects.filter(
            Q(todo__assignees__id__in=scope_user_ids) | Q(todo__assigned_to_id__in=scope_user_ids)
        ).distinct()
    else:
        approval_qs = WorkGroupTodoApprovalLog.objects.filter(todo__work_group_id__in=group_ids)
    if period_start is not None:
        approval_qs = approval_qs.filter(created_at__gte=period_start)
    if period_end is not None:
        approval_qs = approval_qs.filter(created_at__lte=period_end)
    for a in approval_qs.select_related('todo', 'actor', 'requested_by').order_by('-created_at')[:2000]:
        ws3.append([
            a.created_at.isoformat(timespec='minutes') if a.created_at else '',
            a.action, a.todo.title if a.todo_id else '',
            a.from_status, a.to_status,
            _user_label(a.actor), _user_label(a.requested_by), a.comment or '',
        ])

    for ws in (ws1, ws2, ws3):
        for cell in ws[1]:
            cell.font = Font(bold=True)

    bio = BytesIO()
    wb.save(bio)
    bio.seek(0)
    resp = HttpResponse(
        bio.getvalue(),
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )
    safe_period = filter_period or 'all'
    resp['Content-Disposition'] = f'attachment; filename="todo_admin_report_{safe_period}.xlsx"'
    return resp


# ── Todo org hierarchy (اداره → بخش → سرپرست/کارشناس) ─────────────────────────


@login_required
@require_page_permission(TODO_PAGE)
@require_GET
def todo_org_manage_view(request):
    """Management UI for اداره / بخش / سرپرست / کارشناس tree."""
    from .todo_org import build_org_tree, can_manage_todo_org

    if not can_manage_todo_org(request.user):
        messages.error(request, 'Only Todo Admins can manage the organization tree.')
        return redirect('todo_list')
    group_ids = _group_ids_for(request.user)
    users = _assignees_for_groups(group_ids)  # full work-group pool for picking members
    # Also include all active users if admin — supervisors may not be in every WG yet.
    if _is_todo_admin(request.user):
        all_users = User.objects.filter(is_active=True).order_by('username')[:500]
        seen = {u['id'] for u in users}
        for u in all_users:
            if u.id not in seen:
                users.append({
                    'id': u.id,
                    'label': _user_label(u),
                    'username': u.username,
                    'initials': _user_initials(u),
                })
                seen.add(u.id)
    return render(request, 'services/todo_org_manage.html', {
        'org_tree_json': json.dumps(build_org_tree(), ensure_ascii=False),
        'users_json': json.dumps(users, ensure_ascii=False),
        'is_todo_admin': True,
    })


@login_required
@require_page_permission(TODO_PAGE)
@require_POST
def todo_org_office_save_ajax(request):
    from .models import TodoOrgOffice
    from .todo_org import build_org_tree, can_manage_todo_org

    if not can_manage_todo_org(request.user):
        return JsonResponse({'success': False, 'message': 'Permission denied'}, status=403)
    name = (request.POST.get('name') or '').strip()
    if not name:
        return JsonResponse({'success': False, 'message': 'Office name is required'})
    office_id = request.POST.get('office_id') or ''
    sort_order = int(request.POST.get('sort_order') or 0)
    if office_id:
        office = get_object_or_404(TodoOrgOffice, pk=int(office_id))
        office.name = name[:255]
        office.sort_order = max(0, sort_order)
        office.save(update_fields=['name', 'sort_order', 'updated_at'])
    else:
        office = TodoOrgOffice.objects.create(
            name=name[:255],
            sort_order=max(0, sort_order),
            created_by=request.user,
        )
    manager_ids = []
    for raw in request.POST.getlist('unit_manager_ids'):
        for part in str(raw).split(','):
            part = part.strip()
            if part.isdigit():
                manager_ids.append(int(part))
    if 'unit_manager_ids' in request.POST or manager_ids:
        office.unit_managers.set(User.objects.filter(pk__in=manager_ids, is_active=True))
    return JsonResponse({'success': True, 'office_id': office.id, 'tree': build_org_tree()})


@login_required
@require_page_permission(TODO_PAGE)
@require_POST
def todo_org_office_delete_ajax(request, office_id: int):
    from .models import TodoOrgOffice
    from .todo_org import build_org_tree, can_manage_todo_org

    if not can_manage_todo_org(request.user):
        return JsonResponse({'success': False, 'message': 'Permission denied'}, status=403)
    office = get_object_or_404(TodoOrgOffice, pk=office_id)
    office.is_active = False
    office.save(update_fields=['is_active', 'updated_at'])
    return JsonResponse({'success': True, 'tree': build_org_tree()})


@login_required
@require_page_permission(TODO_PAGE)
@require_POST
def todo_org_section_save_ajax(request):
    from .models import TodoOrgOffice, TodoOrgSection
    from .todo_org import build_org_tree, can_manage_todo_org, sync_section_supervisor_membership

    if not can_manage_todo_org(request.user):
        return JsonResponse({'success': False, 'message': 'Permission denied'}, status=403)
    name = (request.POST.get('name') or '').strip()
    office_id = request.POST.get('office_id')
    if not name or not office_id:
        return JsonResponse({'success': False, 'message': 'Office and section name are required'})
    office = get_object_or_404(TodoOrgOffice, pk=int(office_id), is_active=True)
    section_id = request.POST.get('section_id') or ''
    sort_order = int(request.POST.get('sort_order') or 0)
    supervisor_id = request.POST.get('supervisor_id') or ''
    supervisor = None
    if supervisor_id:
        supervisor = User.objects.filter(pk=int(supervisor_id), is_active=True).first()
    if section_id:
        section = get_object_or_404(TodoOrgSection, pk=int(section_id), office=office)
        section.name = name[:255]
        section.sort_order = max(0, sort_order)
        section.supervisor = supervisor
        section.save(update_fields=['name', 'sort_order', 'supervisor', 'updated_at'])
    else:
        section = TodoOrgSection.objects.create(
            office=office,
            name=name[:255],
            sort_order=max(0, sort_order),
            supervisor=supervisor,
            created_by=request.user,
        )
    sync_section_supervisor_membership(section, actor=request.user)
    return JsonResponse({'success': True, 'section_id': section.id, 'tree': build_org_tree()})


@login_required
@require_page_permission(TODO_PAGE)
@require_POST
def todo_org_section_delete_ajax(request, section_id: int):
    from .models import TodoOrgSection
    from .todo_org import build_org_tree, can_manage_todo_org

    if not can_manage_todo_org(request.user):
        return JsonResponse({'success': False, 'message': 'Permission denied'}, status=403)
    section = get_object_or_404(TodoOrgSection, pk=section_id)
    section.is_active = False
    section.save(update_fields=['is_active', 'updated_at'])
    return JsonResponse({'success': True, 'tree': build_org_tree()})


@login_required
@require_page_permission(TODO_PAGE)
@require_POST
def todo_org_member_save_ajax(request):
    from .models import TodoOrgMember, TodoOrgSection
    from .todo_org import build_org_tree, can_manage_todo_org, sync_section_supervisor_membership

    if not can_manage_todo_org(request.user):
        return JsonResponse({'success': False, 'message': 'Permission denied'}, status=403)
    section_id = request.POST.get('section_id')
    user_id = request.POST.get('user_id')
    role = (request.POST.get('role') or TodoOrgMember.ROLE_EXPERT).strip()
    if role not in dict(TodoOrgMember.ROLE_CHOICES):
        role = TodoOrgMember.ROLE_EXPERT
    if not section_id or not user_id:
        return JsonResponse({'success': False, 'message': 'Section and user are required'})
    section = get_object_or_404(TodoOrgSection, pk=int(section_id), is_active=True)
    user = get_object_or_404(User, pk=int(user_id), is_active=True)
    member, _created = TodoOrgMember.objects.update_or_create(
        section=section,
        user=user,
        defaults={
            'role': role,
            'is_active': True,
            'created_by': request.user,
        },
    )
    if role == TodoOrgMember.ROLE_SUPERVISOR:
        section.supervisor = user
        section.save(update_fields=['supervisor', 'updated_at'])
        sync_section_supervisor_membership(section, actor=request.user)
    return JsonResponse({'success': True, 'member_id': member.id, 'tree': build_org_tree()})


@login_required
@require_page_permission(TODO_PAGE)
@require_POST
def todo_org_member_delete_ajax(request, member_id: int):
    from .models import TodoOrgMember
    from .todo_org import build_org_tree, can_manage_todo_org, sync_section_supervisor_membership

    if not can_manage_todo_org(request.user):
        return JsonResponse({'success': False, 'message': 'Permission denied'}, status=403)
    member = get_object_or_404(TodoOrgMember.objects.select_related('section'), pk=member_id)
    section = member.section
    was_supervisor = member.user_id == section.supervisor_id
    member.is_active = False
    member.save(update_fields=['is_active'])
    if was_supervisor:
        section.supervisor = None
        section.save(update_fields=['supervisor', 'updated_at'])
        sync_section_supervisor_membership(section, actor=request.user)
    return JsonResponse({'success': True, 'tree': build_org_tree()})
