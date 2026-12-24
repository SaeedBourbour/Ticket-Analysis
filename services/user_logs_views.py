"""User Logs — logins, Service Tree adds, New Service registrations."""
from __future__ import annotations

import logging
from collections import defaultdict
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET

from .models import (
    CodeProj,
    MicroService,
    Service,
    ServiceName,
    SubService,
    UserActivityLog,
    UserLoginLog,
)
from .permissions import require_page_permission

logger = logging.getLogger(__name__)
User = get_user_model()

USER_LOGS_PAGE = 'user_logs'

TREE_ACTIVITY_TYPES = ('add_service', 'add_subservice', 'add_microservice')
NEW_SERVICE_ACTIVITY_TYPES = ('create_service',)


def _user_label(user) -> str:
    if not user:
        return '—'
    full = (user.get_full_name() or '').strip()
    if full:
        return f'{full} ({user.username})'
    return user.username or f'user#{user.pk}'


def _user_initials(user) -> str:
    if not user:
        return '?'
    full = (user.get_full_name() or '').strip()
    if full:
        parts = [p for p in full.replace(',', ' ').split() if p]
        if len(parts) >= 2:
            return (parts[0][0] + parts[-1][0]).upper()
        return parts[0][:2].upper()
    uname = (user.username or '?').strip()
    return uname[:2].upper()


def _parse_period(raw: str):
    """Return (period_key, since_datetime). Default = month (30 days)."""
    now = timezone.now()
    key = (raw or 'month').strip().lower()
    if key in ('week', '7', '7d'):
        return 'week', now - timedelta(days=7)
    return 'month', now - timedelta(days=30)


def _local_dt(dt):
    if dt is None:
        return None
    if timezone.is_aware(dt):
        return timezone.localtime(dt)
    return dt


def _day_key(dt) -> str:
    local = _local_dt(dt)
    return local.strftime('%Y-%m-%d') if local else ''


def _hour_label(dt) -> str:
    local = _local_dt(dt)
    return local.strftime('%H:00') if local else ''


def _build_login_groups(logins):
    """Group login timestamps by day then hour."""
    by_day = defaultdict(lambda: defaultdict(list))
    for row in logins:
        day = _day_key(row.login_time)
        hour = _hour_label(row.login_time)
        local = _local_dt(row.login_time)
        by_day[day][hour].append({
            'time': local.strftime('%H:%M:%S') if local else '',
            'ip': row.ip_address or '—',
        })
    days = []
    for day in sorted(by_day.keys(), reverse=True):
        hours = []
        for hour in sorted(by_day[day].keys(), reverse=True):
            entries = by_day[day][hour]
            hours.append({
                'hour': hour,
                'count': len(entries),
                'entries': entries,
            })
        days.append({
            'day': day,
            'count': sum(h['count'] for h in hours),
            'hours': hours,
        })
    return days


def _collect_user_ids(since, user_id=None):
    """Union of users who logged in or created hierarchy / services since."""
    ids = set()
    login_qs = UserLoginLog.objects.filter(login_time__gte=since)
    if user_id:
        login_qs = login_qs.filter(user_id=user_id)
    ids.update(login_qs.values_list('user_id', flat=True).distinct())

    for model in (Service, SubService, MicroService, ServiceName, CodeProj):
        qs = model.objects.filter(created_at__gte=since)
        if model is CodeProj:
            qs = qs.filter(is_deleted=False, deleted_at__isnull=True)
        if user_id:
            qs = qs.filter(created_by_id=user_id)
        ids.update(qs.values_list('created_by_id', flat=True).distinct())

    act_qs = UserActivityLog.objects.filter(
        created_at__gte=since,
        activity_type__in=TREE_ACTIVITY_TYPES + NEW_SERVICE_ACTIVITY_TYPES,
    )
    if user_id:
        act_qs = act_qs.filter(user_id=user_id)
    ids.update(act_qs.values_list('user_id', flat=True).distinct())

    if user_id and not ids:
        ids.add(int(user_id))

    return {i for i in ids if i}


def build_user_logs_payload(period='month', user_id=None):
    period_key, since = _parse_period(period)
    user_ids = _collect_user_ids(since, user_id=user_id)

    users = {
        u.pk: u
        for u in User.objects.filter(pk__in=user_ids).order_by(
            'first_name', 'last_name', 'username',
        )
    }

    login_qs = UserLoginLog.objects.filter(
        login_time__gte=since, user_id__in=user_ids,
    ).order_by('-login_time')
    logins_by_user = defaultdict(list)
    for row in login_qs:
        logins_by_user[row.user_id].append(row)

    services = list(
        Service.objects.filter(created_at__gte=since, created_by_id__in=user_ids)
        .select_related('created_by').order_by('-created_at')
    )
    subservices = list(
        SubService.objects.filter(created_at__gte=since, created_by_id__in=user_ids)
        .select_related('created_by', 'service').order_by('-created_at')
    )
    microservices = list(
        MicroService.objects.filter(created_at__gte=since, created_by_id__in=user_ids)
        .select_related('created_by', 'subservice', 'subservice__service')
        .order_by('-created_at')
    )
    service_names = list(
        ServiceName.objects.filter(created_at__gte=since, created_by_id__in=user_ids)
        .select_related('created_by').order_by('-created_at')
    )
    code_projs = list(
        CodeProj.objects.filter(
            created_at__gte=since,
            created_by_id__in=user_ids,
            is_deleted=False,
            deleted_at__isnull=True,
        ).select_related(
            'created_by', 'service', 'subservice', 'microservice',
        ).order_by('-created_at')
    )

    activities = list(
        UserActivityLog.objects.filter(
            created_at__gte=since,
            user_id__in=user_ids,
            activity_type__in=TREE_ACTIVITY_TYPES + NEW_SERVICE_ACTIVITY_TYPES,
        ).select_related('user').order_by('-created_at')
    )
    activities_by_user = defaultdict(list)
    for act in activities:
        activities_by_user[act.user_id].append(act)

    def _group_by_creator(rows):
        out = defaultdict(list)
        for row in rows:
            out[row.created_by_id].append(row)
        return out

    svc_by = _group_by_creator(services)
    sub_by = _group_by_creator(subservices)
    micro_by = _group_by_creator(microservices)
    sn_by = _group_by_creator(service_names)
    cp_by = _group_by_creator(code_projs)

    user_cards = []
    table_rows = []

    for uid in sorted(users.keys(), key=lambda i: _user_label(users[i]).lower()):
        user = users[uid]
        logins = logins_by_user.get(uid, [])
        tree_primary = svc_by.get(uid, [])
        tree_sub = sub_by.get(uid, [])
        tree_micro = micro_by.get(uid, [])
        new_sns = sn_by.get(uid, [])
        new_cps = cp_by.get(uid, [])
        user_acts = activities_by_user.get(uid, [])

        tree_items = []
        for s in tree_primary:
            local = _local_dt(s.created_at)
            item = {
                'kind': 'Primary Service',
                'name': s.service_name,
                'extra': f'ID {s.service_id}',
                'at': local.strftime('%Y-%m-%d %H:%M') if local else '',
            }
            tree_items.append(item)
            table_rows.append({
                'user': _user_label(user),
                'username': user.username,
                'category': 'Service Tree',
                'type': item['kind'],
                'detail': item['name'],
                'extra': item['extra'],
                'at': item['at'],
            })
        for s in tree_sub:
            local = _local_dt(s.created_at)
            parent = s.service.service_name if s.service_id else '—'
            item = {
                'kind': 'Sub Service',
                'name': s.subservice_name,
                'extra': f'Primary: {parent}',
                'at': local.strftime('%Y-%m-%d %H:%M') if local else '',
            }
            tree_items.append(item)
            table_rows.append({
                'user': _user_label(user),
                'username': user.username,
                'category': 'Service Tree',
                'type': item['kind'],
                'detail': item['name'],
                'extra': item['extra'],
                'at': item['at'],
            })
        for s in tree_micro:
            local = _local_dt(s.created_at)
            parent = s.subservice.subservice_name if s.subservice_id else '—'
            item = {
                'kind': 'Micro Service',
                'name': s.microservice_name,
                'extra': f'Sub: {parent}',
                'at': local.strftime('%Y-%m-%d %H:%M') if local else '',
            }
            tree_items.append(item)
            table_rows.append({
                'user': _user_label(user),
                'username': user.username,
                'category': 'Service Tree',
                'type': item['kind'],
                'detail': item['name'],
                'extra': item['extra'],
                'at': item['at'],
            })

        new_service_items = []
        for cp in new_cps:
            local = _local_dt(cp.created_at)
            primary = cp.service.service_name if cp.service_id else '—'
            sub = cp.subservice.subservice_name if cp.subservice_id else '—'
            micro = (
                cp.microservice.microservice_name
                if cp.microservice_id else '—'
            )
            sn_match = next(
                (
                    sn for sn in new_sns
                    if str(sn.code_project).strip() in (
                        cp.final_code,
                        cp.final_code[:9] if len(cp.final_code) >= 9 else cp.final_code,
                    )
                ),
                None,
            )
            sn_label = (sn_match.service_name if sn_match else '') or '—'
            item = {
                'final_code': cp.final_code,
                'primary': primary,
                'sub': sub,
                'micro': micro,
                'service_name': sn_label,
                'at': local.strftime('%Y-%m-%d %H:%M') if local else '',
            }
            new_service_items.append(item)
            table_rows.append({
                'user': _user_label(user),
                'username': user.username,
                'category': 'New Service',
                'type': 'CodeProj',
                'detail': cp.final_code,
                'extra': (
                    f'Primary={primary} | Sub={sub} | Micro={micro} | '
                    f'ServiceName={sn_label}'
                ),
                'at': item['at'],
            })

        matched_codes = {i['final_code'] for i in new_service_items}
        for sn in new_sns:
            code = str(sn.code_project or '').strip()
            if any(code == c or (len(c) >= 9 and code == c[:9]) for c in matched_codes):
                continue
            local = _local_dt(sn.created_at)
            item = {
                'final_code': code or '—',
                'primary': sn.primary_service_name or '—',
                'sub': sn.sub_service_name or '—',
                'micro': sn.micro_service_name or '—',
                'service_name': sn.service_name or '—',
                'at': local.strftime('%Y-%m-%d %H:%M') if local else '',
            }
            new_service_items.append(item)
            table_rows.append({
                'user': _user_label(user),
                'username': user.username,
                'category': 'New Service',
                'type': 'ServiceName',
                'detail': item['service_name'],
                'extra': (
                    f'Code={item["final_code"]} | Primary={item["primary"]} | '
                    f'Sub={item["sub"]} | Micro={item["micro"]}'
                ),
                'at': item['at'],
            })

        for login in logins:
            local = _local_dt(login.login_time)
            table_rows.append({
                'user': _user_label(user),
                'username': user.username,
                'category': 'Login',
                'type': 'Login',
                'detail': local.strftime('%Y-%m-%d %H:%M:%S') if local else '',
                'extra': f'IP: {login.ip_address or "—"}',
                'at': local.strftime('%Y-%m-%d %H:%M:%S') if local else '',
            })

        login_groups = _build_login_groups(logins)
        user_cards.append({
            'user_id': uid,
            'label': _user_label(user),
            'username': user.username,
            'initials': _user_initials(user),
            'display_name': (user.get_full_name() or '').strip() or user.username,
            'login_count': len(logins),
            'login_days': login_groups,
            'tree_count': len(tree_items),
            'tree_items': tree_items,
            'new_service_count': len(new_service_items),
            'new_service_items': new_service_items,
            'activity_hints': [
                {
                    'type': a.activity_type,
                    'description': a.description,
                    'at': (
                        _local_dt(a.created_at).strftime('%Y-%m-%d %H:%M')
                        if _local_dt(a.created_at) else ''
                    ),
                }
                for a in user_acts[:20]
            ],
        })

    table_rows.sort(key=lambda r: r.get('at') or '', reverse=True)

    filter_users = list(
        User.objects.filter(is_active=True).order_by('first_name', 'last_name', 'username')
    )

    summary = {
        'users_with_activity': len(user_cards),
        'total_logins': sum(c['login_count'] for c in user_cards),
        'total_tree': sum(c['tree_count'] for c in user_cards),
        'total_new_services': sum(c['new_service_count'] for c in user_cards),
        'since': _local_dt(since).strftime('%Y-%m-%d %H:%M') if _local_dt(since) else '',
        'until': _local_dt(timezone.now()).strftime('%Y-%m-%d %H:%M'),
        'period': period_key,
    }

    return {
        'period': period_key,
        'selected_user_id': int(user_id) if user_id else '',
        'filter_users': filter_users,
        'summary': summary,
        'user_cards': user_cards,
        'table_rows': table_rows,
    }


@login_required
@require_page_permission(USER_LOGS_PAGE)
def user_logs_view(request):
    period = request.GET.get('period', 'month')
    raw_user = (request.GET.get('user') or '').strip()
    user_id = None
    if raw_user.isdigit():
        user_id = int(raw_user)

    payload = build_user_logs_payload(period=period, user_id=user_id)
    return render(request, 'services/user_logs.html', {
        'page_title': 'User Logs',
        **payload,
    })


def build_user_logs_excel_bytes(period='month', user_id=None):
    """Build Excel workbook for the full activity table (+ summary sheet)."""
    from .dashboard_excel_export import build_workbook_bytes

    payload = build_user_logs_payload(period=period, user_id=user_id)
    summary = payload['summary']
    table_rows = payload['table_rows']
    user_cards = payload['user_cards']

    activity_headers = ['When', 'User', 'Username', 'Category', 'Type', 'Detail', 'Notes']
    activity_rows = [
        [
            row.get('at', ''),
            row.get('user', ''),
            row.get('username', ''),
            row.get('category', ''),
            row.get('type', ''),
            row.get('detail', ''),
            row.get('extra', ''),
        ]
        for row in table_rows
    ]

    people_headers = [
        'User', 'Username', 'Logins', 'Service Tree adds', 'New services',
    ]
    people_rows = [
        [
            card.get('display_name') or card.get('label', ''),
            card.get('username', ''),
            card.get('login_count', 0),
            card.get('tree_count', 0),
            card.get('new_service_count', 0),
        ]
        for card in user_cards
    ]

    summary_headers = ['Metric', 'Value']
    summary_rows = [
        ['Period', summary.get('period', '')],
        ['From', summary.get('since', '')],
        ['To', summary.get('until', '')],
        ['Active users', summary.get('users_with_activity', 0)],
        ['Total logins', summary.get('total_logins', 0)],
        ['Tree adds', summary.get('total_tree', 0)],
        ['New services', summary.get('total_new_services', 0)],
    ]

    return build_workbook_bytes([
        {'title': 'All Activity', 'headers': activity_headers, 'rows': activity_rows},
        {'title': 'People', 'headers': people_headers, 'rows': people_rows},
        {'title': 'Summary', 'headers': summary_headers, 'rows': summary_rows},
    ])


@login_required
@require_page_permission(USER_LOGS_PAGE)
@require_GET
def user_logs_export_excel(request):
    from .dashboard_excel_export import make_export_filename

    period = request.GET.get('period', 'month')
    raw_user = (request.GET.get('user') or '').strip()
    user_id = int(raw_user) if raw_user.isdigit() else None
    try:
        content = build_user_logs_excel_bytes(period=period, user_id=user_id)
    except Exception as exc:
        logger.exception('User Logs Excel export failed')
        return JsonResponse({'success': False, 'message': str(exc)}, status=500)

    filename = make_export_filename('user_logs')
    response = HttpResponse(
        content,
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response
