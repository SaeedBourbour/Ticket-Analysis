"""Todo List org hierarchy: اداره → بخش → سرپرست/کارشناس."""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Iterable

from django.contrib.auth import get_user_model
from django.db.models import Q
from django.utils import timezone

from .models import TodoOrgMember, TodoOrgOffice, TodoOrgSection, WorkGroupTodo

User = get_user_model()


def user_label(user) -> str:
    if not user:
        return '—'
    full = (user.get_full_name() or '').strip()
    return f'{full} ({user.username})' if full else (user.username or f'#{user.pk}')


def is_unit_manager(user) -> bool:
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    return TodoOrgOffice.objects.filter(is_active=True, unit_managers=user).exists()


def supervised_section_ids(user) -> list[int]:
    """Sections where the user is supervisor (FK) OR active member with supervisor role."""
    if not user or not getattr(user, 'is_authenticated', False):
        return []
    ids = set(
        TodoOrgSection.objects.filter(is_active=True, supervisor_id=user.id)
        .values_list('id', flat=True)
    )
    ids.update(
        TodoOrgMember.objects.filter(
            is_active=True,
            role=TodoOrgMember.ROLE_SUPERVISOR,
            user_id=user.id,
            section__is_active=True,
        ).values_list('section_id', flat=True)
    )
    return list(ids)


def is_section_supervisor(user) -> bool:
    return bool(supervised_section_ids(user))


def can_manage_todo_org(user) -> bool:
    """Only Todo Admin / staff configure the tree (Management page writes)."""
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if getattr(user, 'is_superuser', False) or getattr(user, 'is_staff', False):
        return True
    from .todo_views import _is_todo_admin

    return _is_todo_admin(user)


def can_view_org_reports(user) -> bool:
    """Supervisors and unit managers may open Admin Reports (scoped)."""
    return is_unit_manager(user) or is_section_supervisor(user)


def expert_user_ids_for_supervisor(user) -> set[int]:
    """Experts (and co-members) in sections this user supervises."""
    section_ids = supervised_section_ids(user)
    if not section_ids:
        return set()
    return set(
        TodoOrgMember.objects.filter(
            section_id__in=section_ids, is_active=True, user__is_active=True
        ).values_list('user_id', flat=True)
    )


def report_scope_user_ids(viewer) -> set[int] | None:
    """
    User ids whose tasks a viewer may report on.
    None = unrestricted (Todo Admin / PMO path uses work-group filter instead).
    """
    from .todo_views import _is_todo_admin

    if not viewer or not getattr(viewer, 'is_authenticated', False):
        return set()
    if _is_todo_admin(viewer) or getattr(viewer, 'is_superuser', False) or getattr(viewer, 'is_staff', False):
        return None
    if is_unit_manager(viewer):
        office_ids = list(
            TodoOrgOffice.objects.filter(is_active=True, unit_managers=viewer)
            .values_list('id', flat=True)
        )
        ids = set(
            TodoOrgMember.objects.filter(
                section__office_id__in=office_ids,
                section__is_active=True,
                is_active=True,
                user__is_active=True,
            ).values_list('user_id', flat=True)
        )
        ids.update(
            TodoOrgSection.objects.filter(
                office_id__in=office_ids, is_active=True, supervisor_id__isnull=False
            ).values_list('supervisor_id', flat=True)
        )
        ids.add(viewer.id)
        return ids
    if is_section_supervisor(viewer):
        ids = expert_user_ids_for_supervisor(viewer)
        ids.add(viewer.id)
        return ids
    return set()


def assignees_payload_for_scope(user_ids: set[int]) -> list[dict]:
    users = User.objects.filter(id__in=user_ids, is_active=True).order_by('username')
    out = []
    for u in users:
        full = (u.get_full_name() or '').strip()
        label = f'{full} ({u.username})' if full else (u.username or f'#{u.pk}')
        out.append({'id': u.id, 'label': label, 'username': u.username})
    return out


def assignable_user_ids(viewer, *, group_member_ids: Iterable[int] | None = None) -> set[int] | None:
    """
    None  → no org restriction (Todo Admin / unit manager / no org role → full work-group pool).
    set() → empty assign pool.
    set{ids} → restricted to those user ids (intersected with work-group membership by caller).
    """
    if not viewer or not getattr(viewer, 'is_authenticated', False):
        return set()
    from .todo_views import _is_todo_admin

    if _is_todo_admin(viewer) or getattr(viewer, 'is_superuser', False) or getattr(viewer, 'is_staff', False):
        return None
    if is_unit_manager(viewer):
        # Unit managers may assign across their offices' sections.
        office_ids = TodoOrgOffice.objects.filter(
            is_active=True, unit_managers=viewer
        ).values_list('id', flat=True)
        ids = set(
            TodoOrgMember.objects.filter(
                section__office_id__in=office_ids,
                section__is_active=True,
                is_active=True,
                user__is_active=True,
            ).values_list('user_id', flat=True)
        )
        # Also include supervisors of those sections.
        ids.update(
            TodoOrgSection.objects.filter(
                office_id__in=office_ids, is_active=True, supervisor__isnull=False
            ).values_list('supervisor_id', flat=True)
        )
        return ids
    if is_section_supervisor(viewer):
        ids = expert_user_ids_for_supervisor(viewer)
        ids.add(viewer.id)
        return ids
    # Plain expert / member: no org-based assign expansion; keep work-group pool.
    return None


def filter_assignee_payload(viewer, assignees: list[dict]) -> list[dict]:
    allowed = assignable_user_ids(viewer)
    if allowed is None:
        return assignees
    return [a for a in assignees if int(a.get('id') or 0) in allowed]


def validate_assignee_ids(viewer, assignee_ids: list[int]) -> list[int]:
    allowed = assignable_user_ids(viewer)
    if allowed is None:
        return assignee_ids
    return [i for i in assignee_ids if i in allowed]


def sync_section_supervisor_membership(section: TodoOrgSection, *, actor=None) -> None:
    """Keep TodoOrgMember in sync when section.supervisor changes."""
    # Demote previous supervisor-role members who are no longer section.supervisor
    TodoOrgMember.objects.filter(
        section=section, role=TodoOrgMember.ROLE_SUPERVISOR
    ).exclude(user_id=section.supervisor_id).update(role=TodoOrgMember.ROLE_EXPERT)
    if not section.supervisor_id:
        return
    member, created = TodoOrgMember.objects.get_or_create(
        section=section,
        user_id=section.supervisor_id,
        defaults={
            'role': TodoOrgMember.ROLE_SUPERVISOR,
            'is_active': True,
            'created_by': actor if getattr(actor, 'pk', None) else None,
        },
    )
    if not created:
        if member.role != TodoOrgMember.ROLE_SUPERVISOR or not member.is_active:
            member.role = TodoOrgMember.ROLE_SUPERVISOR
            member.is_active = True
            member.save(update_fields=['role', 'is_active'])


def build_org_tree() -> list[dict[str, Any]]:
    offices = list(
        TodoOrgOffice.objects.filter(is_active=True)
        .prefetch_related('unit_managers', 'sections__members__user', 'sections__supervisor')
        .order_by('sort_order', 'name')
    )
    tree = []
    for office in offices:
        sections_payload = []
        for section in office.sections.all():
            if not section.is_active:
                continue
            members = []
            for m in section.members.all():
                if not m.is_active or not m.user_id or not m.user.is_active:
                    continue
                members.append({
                    'id': m.id,
                    'user_id': m.user_id,
                    'label': user_label(m.user),
                    'role': m.role,
                    'role_label': m.get_role_display(),
                })
            sections_payload.append({
                'id': section.id,
                'name': section.name,
                'sort_order': section.sort_order,
                'supervisor_id': section.supervisor_id,
                'supervisor_label': user_label(section.supervisor) if section.supervisor_id else '',
                'members': members,
                'member_count': len(members),
            })
        tree.append({
            'id': office.id,
            'name': office.name,
            'sort_order': office.sort_order,
            'unit_manager_ids': [u.id for u in office.unit_managers.all()],
            'unit_manager_labels': [user_label(u) for u in office.unit_managers.all()],
            'sections': sections_payload,
        })
    return tree


def _task_stats_for_users(user_ids: set[int], todos: list[WorkGroupTodo], now) -> dict[int, dict[str, Any]]:
    stats = defaultdict(lambda: {
        'tasks': 0, 'done': 0, 'open': 0, 'overdue': 0, 'critical': 0,
        'delay_seconds': 0, 'seconds': 0, 'overdue_items': [],
    })
    for t in todos:
        people = list(t.assignees.all())
        if not people and t.assigned_to_id:
            people = [t.assigned_to]
        if not people:
            continue
        rem = t.seconds_to_deadline(now)
        is_done = t.status == 'done' and not t.pending_status
        sec = t.accumulated_seconds if t.is_time_final else t.live_elapsed_seconds()
        for u in people:
            if u.id not in user_ids:
                continue
            bucket = stats[u.id]
            bucket['tasks'] += 1
            bucket['seconds'] += sec
            if is_done:
                bucket['done'] += 1
            else:
                bucket['open'] += 1
                if rem is not None and rem < 0:
                    bucket['overdue'] += 1
                    delay = abs(int(rem))
                    bucket['delay_seconds'] += delay
                    bucket['overdue_items'].append({
                        'todo_id': t.id,
                        'title': t.title,
                        'project_name': t.project.name if t.project_id else '',
                        'delay_seconds': delay,
                        'delay_label': _fmt_delay(delay),
                        'deadline_at': t.deadline_at.isoformat(timespec='minutes') if t.deadline_at else '',
                    })
                elif rem is not None and rem <= 5 * 3600:
                    bucket['critical'] += 1
    return stats


def _fmt_delay(sec: int) -> str:
    sec = abs(int(sec or 0))
    h, rem = divmod(sec, 3600)
    m, _ = divmod(rem, 60)
    if h >= 48:
        return f'{h // 24}d {h % 24}h'
    if h:
        return f'{h}h {m}m'
    return f'{m}m'


def _fmt_seconds(sec: int) -> str:
    sec = max(0, int(sec or 0))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f'{h:02d}:{m:02d}:{s:02d}'


def build_hierarchy_report(viewer, todos: list[WorkGroupTodo]) -> dict[str, Any]:
    """
    Admin Reports payload:
    - unit_manager / todo_admin: offices → sections → people (SumUp)
    - supervisor: only own sections → experts + visual overdue list
    """
    from .todo_views import _is_todo_admin

    now = timezone.now()
    is_admin = _is_todo_admin(viewer) or getattr(viewer, 'is_superuser', False)
    unit_mgr = is_unit_manager(viewer)
    supervisor_sections = supervised_section_ids(viewer)

    if is_admin:
        offices_qs = TodoOrgOffice.objects.filter(is_active=True)
        report_role = 'unit_admin'
    elif unit_mgr:
        offices_qs = TodoOrgOffice.objects.filter(is_active=True, unit_managers=viewer)
        report_role = 'unit_manager'
    elif supervisor_sections:
        offices_qs = TodoOrgOffice.objects.filter(
            is_active=True, sections__id__in=supervisor_sections
        ).distinct()
        report_role = 'supervisor'
    else:
        return {
            'report_role': 'none',
            'offices': [],
            'delay_tasks': [],
            'totals': {'tasks': 0, 'overdue': 0, 'critical': 0, 'open': 0},
        }

    offices = list(
        offices_qs.prefetch_related(
            'sections__members__user', 'sections__supervisor', 'unit_managers'
        ).order_by('sort_order', 'name')
    )

    # Collect relevant user ids for stats
    relevant_users: set[int] = set()
    for office in offices:
        for section in office.sections.all():
            if not section.is_active:
                continue
            if report_role == 'supervisor' and section.id not in supervisor_sections:
                continue
            if section.supervisor_id:
                relevant_users.add(section.supervisor_id)
            for m in section.members.all():
                if m.is_active and m.user_id:
                    relevant_users.add(m.user_id)

    stats_by_user = _task_stats_for_users(relevant_users, todos, now)
    delay_tasks: list[dict[str, Any]] = []
    office_rows = []
    totals = {'tasks': 0, 'overdue': 0, 'critical': 0, 'open': 0, 'done': 0}

    for office in offices:
        section_rows = []
        office_sum = {'tasks': 0, 'overdue': 0, 'critical': 0, 'open': 0, 'done': 0, 'seconds': 0}
        for section in office.sections.all():
            if not section.is_active:
                continue
            if report_role == 'supervisor' and section.id not in supervisor_sections:
                continue
            people_rows = []
            seen_users: set[int] = set()
            section_sum = {'tasks': 0, 'overdue': 0, 'critical': 0, 'open': 0, 'done': 0, 'seconds': 0}

            def add_person(uid: int, role: str, label: str):
                if not uid or uid in seen_users:
                    return
                seen_users.add(uid)
                st = stats_by_user.get(uid) or {
                    'tasks': 0, 'done': 0, 'open': 0, 'overdue': 0, 'critical': 0,
                    'delay_seconds': 0, 'seconds': 0, 'overdue_items': [],
                }
                people_rows.append({
                    'user_id': uid,
                    'name': label,
                    'role': role,
                    'tasks': st['tasks'],
                    'done': st['done'],
                    'open': st['open'],
                    'overdue': st['overdue'],
                    'critical': st['critical'],
                    'delay_seconds': st['delay_seconds'],
                    'delay_label': _fmt_delay(st['delay_seconds']) if st['overdue'] else '—',
                    'time': _fmt_seconds(st['seconds']),
                    'seconds': st['seconds'],
                    'overdue_items': st['overdue_items'],
                })
                for key in ('tasks', 'done', 'open', 'overdue', 'critical', 'seconds'):
                    section_sum[key] += st[key]
                for item in st['overdue_items']:
                    delay_tasks.append({
                        **item,
                        'person': label,
                        'section': section.name,
                        'office': office.name,
                        'role': role,
                    })

            if section.supervisor_id:
                add_person(
                    section.supervisor_id,
                    'supervisor',
                    user_label(section.supervisor),
                )
            for m in section.members.all():
                if not m.is_active or not m.user_id:
                    continue
                if m.role == TodoOrgMember.ROLE_SUPERVISOR and m.user_id == section.supervisor_id:
                    continue
                add_person(m.user_id, m.role, user_label(m.user))

            # Supervisor SumUp row = sum of experts (exclude supervisor's own double-count already in people)
            expert_sum = {
                'tasks': 0, 'done': 0, 'open': 0, 'overdue': 0, 'critical': 0, 'seconds': 0,
            }
            for p in people_rows:
                if p['role'] == 'expert':
                    for key in expert_sum:
                        expert_sum[key] += p[key]

            section_rows.append({
                'id': section.id,
                'name': section.name,
                'supervisor_id': section.supervisor_id,
                'supervisor_label': user_label(section.supervisor) if section.supervisor_id else '—',
                'people': people_rows,
                'sumup': {
                    **section_sum,
                    'time': _fmt_seconds(section_sum['seconds']),
                    'experts_tasks': expert_sum['tasks'],
                    'experts_overdue': expert_sum['overdue'],
                },
            })
            for key in ('tasks', 'done', 'open', 'overdue', 'critical', 'seconds'):
                office_sum[key] += section_sum[key]

        office_rows.append({
            'id': office.id,
            'name': office.name,
            'sections': section_rows,
            'sumup': {
                **office_sum,
                'time': _fmt_seconds(office_sum['seconds']),
            },
        })
        for key in ('tasks', 'done', 'open', 'overdue', 'critical'):
            totals[key] += office_sum[key]

    delay_tasks.sort(key=lambda x: -int(x.get('delay_seconds') or 0))
    return {
        'report_role': report_role,
        'offices': office_rows,
        'delay_tasks': delay_tasks[:200],
        'totals': totals,
    }
