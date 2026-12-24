"""Service Delivery Activity dashboard data — delivered VMs grid."""
import calendar
import logging
from collections import Counter, defaultdict
from datetime import date as date_cls, datetime, timedelta

try:
    import jdatetime
except ImportError:  # pragma: no cover - optional on offline servers until pip install
    jdatetime = None
from django.contrib.auth.models import User
from django.db import connection, connections
from django.utils import timezone

from .executive_dashboard_data import (
    ISM_TREND_COLORS,
    _is_work_day,
    _iter_work_days_between,
    _serialize_user_trend_drill_nodes,
    resolve_dashboard_activity_range,
)
from .models import CodeProj, ServiceDeliveryRecord, ServiceName, ServiceOwner
from .timezone_utils import coerce_to_app_local

logger = logging.getLogger(__name__)


def _mediator_delivery_columns(cursor, table_name):
    defaults = {
        'project_id': 'ProjectId',
        'field_value': 'FieldValue',
        'service_delivery_id': 'servicedeliveryId',
        'service_delivery_date': 'service_delivery_Date',
        'user_id': None,
    }
    try:
        cursor.execute("""
            SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS
            WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = %s
        """, [table_name])
        cols = [row[0] for row in cursor.fetchall()]
        out = {}
        for c in cols:
            cl = c.lower()
            if cl == 'projectid':
                out['project_id'] = c
            elif cl == 'fieldvalue':
                out['field_value'] = c
            elif cl in ('servicedeliveryid', 'service_delivery_id'):
                out['service_delivery_id'] = c
            elif cl in ('service_delivery_date', 'servicedeliverydate'):
                out['service_delivery_date'] = c
            elif cl in ('user_id', 'userid', 'created_by', 'createdby'):
                out['user_id'] = c
        for k, v in defaults.items():
            if k not in out and v:
                out[k] = v
        return out
    except Exception:
        return defaults


def _parse_ipv4_list(ip_address_str):
    if not ip_address_str or not isinstance(ip_address_str, str):
        return []
    result = []
    for part in ip_address_str.split(','):
        part = part.strip()
        if '|' in part:
            part = part.split('|')[0].strip()
        if part and part != '/' and '.' in part and ':' not in part:
            result.append(part)
    return result


def _format_jalali_date(dt):
    """Jalali date+time for delivery / activity timestamps (day/month/year)."""
    from .timezone_utils import format_delivery_date_display
    return format_delivery_date_display(dt, with_time=True)


def _format_jalali_date_only(dt):
    from .timezone_utils import format_delivery_date_display
    return format_delivery_date_display(dt, with_time=False)


JALALI_SEASONS = (
    ('spring', 'بهار', 1, 3),
    ('summer', 'تابستان', 4, 6),
    ('fall', 'پاییز', 7, 9),
    ('winter', 'زمستان', 10, 12),
)


def _jalali_month_last_day(j_year, j_month):
    if jdatetime is None:
        return calendar.monthrange(j_year, j_month)[1]
    for day in (31, 30, 29):
        try:
            jdatetime.date(j_year, j_month, day)
            return day
        except ValueError:
            continue
    return 29


def _jalali_season_key(j_date):
    month = j_date.month
    for key, _label, start_m, end_m in JALALI_SEASONS:
        if start_m <= month <= end_m:
            return key
    return 'spring'


def _jalali_season_label(season_key):
    for key, label, *_rest in JALALI_SEASONS:
        if key == season_key:
            return label
    return season_key or '—'


def _jalali_month_label(j_month):
    if jdatetime is None:
        return calendar.month_name[max(1, min(12, j_month))]
    return jdatetime.date.j_months_fa[max(1, min(12, j_month)) - 1]


def _to_jalali_date(value):
    if value is None or jdatetime is None:
        return None
    loc = coerce_to_app_local(value) if hasattr(value, 'tzinfo') else value
    if loc is None:
        return None
    if hasattr(loc, 'date'):
        loc = loc.date()
    try:
        return jdatetime.date.fromgregorian(date=loc)
    except (TypeError, ValueError):
        return None


def _format_jalali_date_from_gregorian(gdate):
    if not gdate:
        return '—'
    return _format_jalali_date_only(gdate)


def _parse_jalali_date_str(value):
    raw = (value or '').strip()
    if not raw or jdatetime is None:
        return None
    parts = raw.replace('-', '/').split('/')
    if len(parts) != 3:
        return None
    try:
        j_year, j_month, j_day = (int(parts[0]), int(parts[1]), int(parts[2]))
        return jdatetime.date(j_year, j_month, j_day).togregorian()
    except (TypeError, ValueError):
        return None


def _parse_jalali_parts(flt, prefix=''):
    """Read optional prefixed jalali year/month/day from filter dict."""
    def _get(name, default=''):
        return (flt.get(f'{prefix}{name}') or default).strip()

    try:
        j_year = int(_get('year') or _get('jalali_year'))
    except (TypeError, ValueError):
        return None
    try:
        j_month = int(_get('month') or _get('jalali_month') or 1)
    except (TypeError, ValueError):
        j_month = 1
    try:
        j_day = int(_get('day') or _get('jalali_day') or 1)
    except (TypeError, ValueError):
        j_day = 1
    if jdatetime is None:
        return None
    try:
        return jdatetime.date(j_year, j_month, j_day).togregorian()
    except (TypeError, ValueError):
        return None


def _jalali_season_bounds(j_year, season_key):
    season_key = (season_key or 'spring').strip().lower()
    for key, _label, start_m, end_m in JALALI_SEASONS:
        if key != season_key:
            continue
        if jdatetime is None:
            return date_cls(j_year, start_m, 1), date_cls(j_year, end_m, 28)
        d_from = jdatetime.date(j_year, start_m, 1).togregorian()
        d_to = jdatetime.date(j_year, end_m, _jalali_month_last_day(j_year, end_m)).togregorian()
        return d_from, d_to
    if jdatetime is None:
        return date_cls(j_year, 1, 1), date_cls(j_year, 12, 31)
    d_from = jdatetime.date(j_year, 1, 1).togregorian()
    d_to = jdatetime.date(j_year, 12, _jalali_month_last_day(j_year, 12)).togregorian()
    return d_from, d_to


def _jalali_year_bounds(j_year):
    if jdatetime is None:
        return date_cls(j_year, 1, 1), date_cls(j_year, 12, 31)
    d_from = jdatetime.date(j_year, 1, 1).togregorian()
    d_to = jdatetime.date(j_year, 12, _jalali_month_last_day(j_year, 12)).togregorian()
    return d_from, d_to


def _jalali_month_bounds(j_year, j_month):
    j_month = max(1, min(12, int(j_month)))
    if jdatetime is None:
        return date_cls(j_year, j_month, 1), date_cls(j_year, j_month, 28)
    d_from = jdatetime.date(j_year, j_month, 1).togregorian()
    d_to = jdatetime.date(j_year, j_month, _jalali_month_last_day(j_year, j_month)).togregorian()
    return d_from, d_to


def resolve_sda_activity_range(flt):
    """Shamsi (Jalali) date bounds for Service Delivery Activity."""
    flt = flt or {}
    if jdatetime is None:
        return resolve_dashboard_activity_range(flt)

    mode = (flt.get('date_mode') or 'year').strip().lower()
    today_j = jdatetime.date.today()
    try:
        j_year = int(flt.get('year') or today_j.year)
    except (TypeError, ValueError):
        j_year = today_j.year

    if mode == 'range':
        d_from = _parse_jalali_date_str(flt.get('date_from'))
        d_to = _parse_jalali_date_str(flt.get('date_to'))
        if not d_from:
            d_from, _ = _jalali_year_bounds(j_year)
        if not d_to:
            d_to = today_j.togregorian()
    elif mode == 'season':
        d_from, d_to = _jalali_season_bounds(j_year, flt.get('season') or _jalali_season_key(today_j))
    elif mode == 'month':
        try:
            j_month = int(flt.get('month') or flt.get('trend_month') or today_j.month)
        except (TypeError, ValueError):
            j_month = today_j.month
        d_from, d_to = _jalali_month_bounds(j_year, j_month)
    elif mode == 'day':
        d_from = _parse_jalali_date_str(flt.get('day')) or _parse_jalali_parts(flt)
        if not d_from:
            d_from = today_j.togregorian()
        d_to = d_from
    else:
        d_from, d_to = _jalali_year_bounds(j_year)

    if d_from > d_to:
        d_from, d_to = d_to, d_from

    from .executive_dashboard_data import day_end, day_start
    start_dt = day_start(d_from)
    end_dt = day_end(d_to)
    return start_dt, end_dt, d_from, d_to


def build_sda_jalali_filter_options():
    if jdatetime is None:
        from .executive_dashboard_data import build_user_activity_date_filter_options
        opts = build_user_activity_date_filter_options()
        opts['default_season'] = 'summer'
        opts['default_month'] = '1'
        opts['default_day'] = '1'
        opts['days'] = [{'value': str(i), 'label': str(i)} for i in range(1, 32)]
        return opts

    today = jdatetime.date.today()
    years = list(range(today.year, today.year - 7, -1))
    months = [
        {'value': str(i), 'label': jdatetime.date.j_months_fa[i - 1]}
        for i in range(1, 13)
    ]
    seasons = [{'value': key, 'label': label} for key, label, *_ in JALALI_SEASONS]
    days = [{'value': str(i), 'label': str(i)} for i in range(1, 32)]
    return {
        'years': years,
        'months': months,
        'seasons': seasons,
        'days': days,
        'default_year': today.year,
        'default_season': _jalali_season_key(today),
        'default_month': str(today.month),
        'default_day': str(today.day),
    }


def _jalali_day_axis_label(gday):
    return _format_jalali_date_from_gregorian(gday)


def _jalali_month_label_for_gregorian(gday):
    jd = _to_jalali_date(gday)
    if jd is None:
        return calendar.month_name[gday.month]
    return _jalali_month_label(jd.month)


def _gregorian_to_jalali_parts(gday):
    jd = _to_jalali_date(gday)
    if jd is None:
        return gday.year, gday.month, gday.day
    return jd.year, jd.month, jd.day


def _service_code_display(final_code):
    code = (final_code or '').strip()
    if not code:
        return '—'
    return code.replace('-', '')


def _load_service_names(final_codes):
    names = {}
    if not final_codes:
        return names
    for row in ServiceName.objects.filter(code_project__in=final_codes).values('code_project', 'service_name'):
        names[row['code_project']] = (row['service_name'] or '').strip()
    missing = [c for c in final_codes if c not in names]
    if missing:
        for cp in CodeProj.objects.filter(final_code__in=missing, is_deleted=False).select_related(
            'subservice', 'microservice',
        ):
            sub = (cp.subservice.subservice_name or '').strip() if cp.subservice else ''
            micro = (cp.microservice.microservice_name or '').strip() if cp.microservice else ''
            if micro and micro not in ('پیش‌فرض', 'پیش فرض') and micro != sub:
                names[cp.final_code] = f'{sub} {micro}'.strip()
            else:
                names[cp.final_code] = sub or cp.final_code
    return names


def _load_departments(final_codes):
    depts = {}
    for owner in ServiceOwner.objects.filter(
        service_code__in=final_codes,
    ).select_related('department', 'department_node'):
        dept = ''
        if owner.department_node and getattr(owner.department_node, 'name', None):
            dept = owner.department_node.name
        elif owner.department and getattr(owner.department, 'department_name', None):
            dept = owner.department.department_name
        if dept:
            depts[owner.service_code] = dept
    return depts


def _load_delivery_records(delivery_keys):
    """delivery_keys: set of (final_code, delivery_code)"""
    if not delivery_keys:
        return {}
    codes = {k[1] for k in delivery_keys if k[1]}
    final_codes = {k[0] for k in delivery_keys if k[0]}
    records = {}
    qs = ServiceDeliveryRecord.objects.filter(
        service_delivery_code__in=codes,
        final_code__in=final_codes,
    ).select_related('delivered_by')
    for rec in qs:
        key = (rec.final_code, rec.service_delivery_code)
        if key not in records:
            records[key] = rec
    return records


def _load_user_labels(user_ids):
    labels = {}
    if not user_ids:
        return labels
    for u in User.objects.filter(pk__in=user_ids).only('id', 'username', 'first_name', 'last_name'):
        labels[u.pk] = (u.get_full_name() or u.username or '').strip()
    return labels


def _fetch_sdm_map(cursor, final_codes):
    sdm_map = defaultdict(list)
    table = 'Mediator_SDM_Key'
    try:
        cursor.execute("""
            SELECT COUNT(*) FROM INFORMATION_SCHEMA.TABLES
            WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = %s
        """, [table])
        if cursor.fetchone()[0] == 0:
            return sdm_map
        cols = _mediator_delivery_columns(cursor, table)
        pid = cols['project_id']
        fv = cols['field_value']
        sd = cols['service_delivery_id']
        if not final_codes:
            return sdm_map
        placeholders = ','.join(['%s'] * len(final_codes))
        cursor.execute(f"""
            SELECT [{pid}], [{sd}], [{fv}]
            FROM [dbo].[{table}]
            WHERE [{pid}] IN ({placeholders})
              AND [{sd}] IS NOT NULL AND LTRIM(RTRIM([{sd}])) <> ''
        """, list(final_codes))
        for project_id, delivery_code, field_value in cursor.fetchall():
            val = (field_value or '').strip()
            if val:
                sdm_map[(project_id, (delivery_code or '').strip())].append(val)
    except Exception as exc:
        logger.warning('SDM map load failed: %s', exc)
    return sdm_map


def _fetch_vm_rows():
    rows_raw = []
    with connection.cursor() as cursor:
        table = 'Mediator_IRM_VM_ID'
        cursor.execute("""
            SELECT COUNT(*) FROM INFORMATION_SCHEMA.TABLES
            WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = %s
        """, [table])
        if cursor.fetchone()[0] == 0:
            return rows_raw
        cols = _mediator_delivery_columns(cursor, table)
        pid = cols['project_id']
        fv = cols['field_value']
        sd = cols['service_delivery_id']
        sd_date = cols['service_delivery_date']
        uid = cols.get('user_id')
        sel = f"[{pid}], [{fv}], [{sd}], [{sd_date}]"
        if uid:
            sel += f", [{uid}]"
        else:
            sel += ", NULL"
        cursor.execute(f"""
            SELECT {sel}
            FROM [dbo].[{table}]
            WHERE [{sd}] IS NOT NULL AND LTRIM(RTRIM(ISNULL([{sd}], ''))) <> ''
        """)
        for row in cursor.fetchall():
            rows_raw.append({
                'final_code': (row[0] or '').strip(),
                'vm_id': (row[1] or '').strip(),
                'delivery_code': (row[2] or '').strip(),
                'delivery_date': row[3],
                'user_id': row[4] if len(row) > 4 else None,
            })
    return rows_raw


def _fetch_vm_details(vm_ids):
    details = {}
    if not vm_ids:
        return details
    from .magicdata_helpers import magicdata_table_sql_ref
    _, vm_schema, vm_table = magicdata_table_sql_ref(
        delivery_type_key='irm_vm_id',
        table_name_fallback='IRM_VM',
        table_name_contains='irm_vm',
    )
    conn = connections['magicdata'] if 'magicdata' in connections.databases else connection
    try:
        placeholders = ','.join(['%s'] * len(vm_ids))
        with conn.cursor() as cur:
            cur.execute(f"""
                SELECT v.ID_Main, v.DATA_CENTER, v.PROJECT_NAME, v.IP_ADDRESS
                FROM [{vm_schema}].[{vm_table}] v
                WHERE v.ID_Main IN ({placeholders})
            """, list(vm_ids))
            for row in cur.fetchall():
                details[str(row[0]).strip()] = {
                    'data_center': row[1] or '—',
                    'project_name': row[2] or '—',
                    'ip_address': row[3] or '',
                }
    except Exception as exc:
        logger.warning('IRM_VM lookup failed: %s', exc)
    return details


def _delivery_touch_id(row):
    return '|'.join([
        (row.get('service_delivery_code') or '').strip(),
        (row.get('ip_address') or '').strip(),
        (row.get('service_code') or '').strip(),
    ])


def _delivered_by_key(delivered_by_id, delivered_by_label):
    if delivered_by_id:
        return str(delivered_by_id)
    label = (delivered_by_label or '').strip()
    if label and label != '—':
        return f'n:{label}'
    return ''


def _collect_delivery_daily_buckets(rows, start_dt, end_dt):
    """Daily buckets (work days only): date -> {user_key: set(delivery_touch_id)}."""
    buckets = defaultdict(lambda: defaultdict(set))
    user_meta = {}
    for row in rows:
        user_key = row.get('delivered_by_key')
        if not user_key:
            continue
        dt = row.get('delivery_date_dt')
        if not dt:
            continue
        loc = coerce_to_app_local(dt)
        if not loc or loc < start_dt or loc > end_dt:
            continue
        day = loc.date() if hasattr(loc, 'date') else loc
        if not _is_work_day(day):
            continue
        buckets[day][user_key].add(_delivery_touch_id(row))
        user_meta[user_key] = row.get('delivered_by') or user_key
    return buckets, user_meta


def _collect_delivery_buckets(rows, start_dt, end_dt):
    """Legacy alias — daily work-day buckets."""
    return _collect_delivery_daily_buckets(rows, start_dt, end_dt)


def list_delivery_trend_users(rows):
    seen = {}
    for row in rows:
        key = row.get('delivered_by_key')
        if key and key not in seen:
            seen[key] = row.get('delivered_by') or key
    return [
        {'id': key, 'label': label}
        for key, label in sorted(seen.items(), key=lambda item: item[1].lower())
    ]


def _touch_drill_node(container, key, label, level):
    if key not in container:
        container[key] = {
            'key': key,
            'label': label,
            'level': level,
            'users': defaultdict(set),
            'children': None if level == 'day' else {},
        }
    return container[key]


def _apply_day_buckets(nodes, day, daily_buckets):
    for uid, tids in daily_buckets.get(day, {}).items():
        for node in nodes:
            node['users'][uid].update(tids)


def _month_label_for_day(gday, cross_year):
    jy, jm, _jd = _gregorian_to_jalali_parts(gday)
    name = _jalali_month_label(jm)
    return f'{name} {jy}' if cross_year else name


def _build_delivery_activity_drill_tree(daily_buckets, d_from, d_to, user_ids, flt):
    """Drill tree rooted at the active Trend Period mode (Jalali calendar)."""
    mode = (flt.get('date_mode') or 'year').strip().lower()
    user_id_set = set(user_ids) if user_ids else None
    cross_year = _gregorian_to_jalali_parts(d_from)[0] != _gregorian_to_jalali_parts(d_to)[0]
    root = {}

    if mode == 'day':
        for day in _iter_work_days_between(d_from, d_to):
            day_node = _touch_drill_node(
                root, day.isoformat(), _jalali_day_axis_label(day), 'day',
            )
            _apply_day_buckets([day_node], day, daily_buckets)
        return _serialize_user_trend_drill_nodes(root, 'day', user_id_set)

    if mode == 'month':
        try:
            j_month = int(flt.get('month') or flt.get('trend_month') or _gregorian_to_jalali_parts(d_from)[1])
        except (TypeError, ValueError):
            j_month = _gregorian_to_jalali_parts(d_from)[1]
        month_key = str(j_month)
        month_label = _jalali_month_label(j_month)
        for day in _iter_work_days_between(d_from, d_to):
            month_node = _touch_drill_node(root, month_key, month_label, 'month')
            day_node = _touch_drill_node(
                month_node['children'],
                day.isoformat(),
                _jalali_day_axis_label(day),
                'day',
            )
            _apply_day_buckets([month_node, day_node], day, daily_buckets)
        return _serialize_user_trend_drill_nodes(root, 'month', user_id_set)

    if mode == 'season':
        season_key = (flt.get('season') or 'spring').strip().lower()
        season_label = _jalali_season_label(season_key)
        season_node = None
        for day in _iter_work_days_between(d_from, d_to):
            if season_node is None:
                season_node = _touch_drill_node(root, season_key, season_label, 'season')
            jy, jm, _jd = _gregorian_to_jalali_parts(day)
            month_key = f'{jy}-{jm:02d}'
            month_label = _month_label_for_day(day, cross_year)
            month_node = _touch_drill_node(
                season_node['children'], month_key, month_label, 'month',
            )
            day_node = _touch_drill_node(
                month_node['children'],
                day.isoformat(),
                _jalali_day_axis_label(day),
                'day',
            )
            _apply_day_buckets([season_node, month_node, day_node], day, daily_buckets)
        return _serialize_user_trend_drill_nodes(root, 'season', user_id_set)

    if mode == 'range':
        for day in _iter_work_days_between(d_from, d_to):
            jy, jm, _jd = _gregorian_to_jalali_parts(day)
            month_key = f'{jy}-{jm:02d}'
            month_label = _month_label_for_day(day, cross_year)
            month_node = _touch_drill_node(root, month_key, month_label, 'month')
            day_node = _touch_drill_node(
                month_node['children'],
                day.isoformat(),
                _jalali_day_axis_label(day),
                'day',
            )
            _apply_day_buckets([month_node, day_node], day, daily_buckets)
        return _serialize_user_trend_drill_nodes(root, 'month', user_id_set)

    try:
        anchor_year = int(flt.get('year') or _gregorian_to_jalali_parts(d_from)[0])
    except (TypeError, ValueError):
        anchor_year = _gregorian_to_jalali_parts(d_from)[0]
    year_key = str(anchor_year)
    for day in _iter_work_days_between(d_from, d_to):
        year_node = _touch_drill_node(root, year_key, year_key, 'year')
        jy, jm, _jd = _gregorian_to_jalali_parts(day)
        jd = _to_jalali_date(day)
        season_key = _jalali_season_key(jd) if jd is not None else 'spring'
        season_node = _touch_drill_node(
            year_node['children'], season_key, _jalali_season_label(season_key), 'season',
        )
        month_node = _touch_drill_node(
            season_node['children'],
            str(jm),
            _jalali_month_label(jm),
            'month',
        )
        day_node = _touch_drill_node(
            month_node['children'],
            day.isoformat(),
            _jalali_day_axis_label(day),
            'day',
        )
        _apply_day_buckets([year_node, season_node, month_node, day_node], day, daily_buckets)
    return _serialize_user_trend_drill_nodes(root, 'year', user_id_set)


def build_delivery_activity_trend(rows, flt):
    start_dt, end_dt, d_from, d_to = resolve_sda_activity_range(flt)
    buckets, user_meta = _collect_delivery_daily_buckets(rows, start_dt, end_dt)
    day_keys = _iter_work_days_between(d_from, d_to)

    user_totals = Counter()
    for day in day_keys:
        for user_key, touches in buckets.get(day, {}).items():
            user_totals[user_key] += len(touches)

    selected_ids = [
        str(raw).strip()
        for raw in (flt.get('trend_user_ids') or [])
        if str(raw).strip()
    ]
    if selected_ids:
        user_ids = [uid for uid in selected_ids if uid in user_meta] or selected_ids
    else:
        user_ids = [uid for uid, _cnt in user_totals.most_common(12)]

    drill_tree = _build_delivery_activity_drill_tree(buckets, d_from, d_to, user_ids, flt)

    series = []
    for idx, uid in enumerate(user_ids):
        series.append({
            'user_id': uid,
            'name': user_meta.get(uid) or uid,
            'color': ISM_TREND_COLORS[idx % len(ISM_TREND_COLORS)],
        })

    grand_total = sum(node.get('total', 0) for node in drill_tree)

    return {
        'date_from': _format_jalali_date_from_gregorian(d_from),
        'date_to': _format_jalali_date_from_gregorian(d_to),
        'drill_tree': drill_tree,
        'day_count': len(day_keys),
        'work_day_count': len(day_keys),
        'users': list_delivery_trend_users(rows),
        'series': series,
        'total_series': {
            'name': 'Total Deliveries',
            'color': '#0f172a',
        },
        'grand_total': grand_total,
    }


def _filter_rows_by_deliverer(rows, deliverer_keys):
    keys = {k for k in (deliverer_keys or []) if k}
    if not keys:
        return rows
    return [r for r in rows if r.get('delivered_by_key') in keys]


def _filter_rows_by_delivery_range(rows, flt):
    """Keep only rows whose delivery timestamp falls inside the trend-period range."""
    start_dt, end_dt, _d_from, _d_to = resolve_sda_activity_range(flt or {})
    result = []
    for row in rows:
        dt = row.get('delivery_date_dt')
        if not dt:
            continue
        loc = coerce_to_app_local(dt)
        if loc is None:
            continue
        if start_dt <= loc <= end_dt:
            result.append(row)
    return result


def build_delivery_sunburst_tree(rows):
    """ECharts sunburst: deliverer → service name."""
    nested = defaultdict(lambda: Counter())
    key_by_user = {}
    for row in rows:
        user = (row.get('delivered_by') or '').strip() or 'Unknown'
        user_key = (row.get('delivered_by_key') or '').strip()
        if user_key and user not in key_by_user:
            key_by_user[user] = user_key
        service = (row.get('service_name') or '').strip() or 'Unknown'
        nested[user][service] += 1

    children = []
    sorted_users = sorted(nested.items(), key=lambda item: -sum(item[1].values()))
    for user_idx, (user, service_counter) in enumerate(sorted_users):
        user_total = sum(service_counter.values())
        base_color = ISM_TREND_COLORS[user_idx % len(ISM_TREND_COLORS)]
        service_children = []
        for svc_idx, (service, count) in enumerate(
            sorted(service_counter.items(), key=lambda item: (-item[1], item[0])),
        ):
            shade = 0.72 + (svc_idx % 4) * 0.06
            service_children.append({
                'name': service,
                'value': count,
                'itemStyle': {'color': base_color, 'opacity': min(shade, 1.0)},
            })
        children.append({
            'name': user,
            'value': user_total,
            'deliverer_key': key_by_user.get(user, ''),
            'children': service_children,
            'itemStyle': {'color': base_color},
        })

    return {
        'name': 'Deliveries',
        'value': len(rows),
        'children': children,
    }


def _row_matches_service_name(row, service_name=''):
    if service_name and service_name.lower() != 'all':
        if (row.get('service_name') or '').strip().lower() != service_name.strip().lower():
            return False
    return True


def build_sda_table_groups(rows):
    """Nested groups for rowspan table: service → delivery → IP lines."""
    sorted_rows = sorted(
        rows,
        key=lambda r: (
            (r.get('service_name') or '').lower(),
            (r.get('service_code') or '').lower(),
            (r.get('service_delivery_code') or '').lower(),
            (r.get('ip_address') or '').lower(),
        ),
    )
    groups = []
    service_index = {}
    for row in sorted_rows:
        service_key = (
            row.get('service_name') or '—',
            row.get('service_code') or '—',
            row.get('sdm_id') or '—',
        )
        delivery_key = (
            row.get('service_delivery_code') or '—',
            row.get('service_delivery_date') or '—',
            row.get('department_name') or '—',
            row.get('delivered_by') or '—',
        )
        line = {
            'ip_address': row.get('ip_address') or '—',
            'data_center': row.get('data_center') or '—',
        }
        if service_key not in service_index:
            service_block = {
                'service_name': service_key[0],
                'service_code': service_key[1],
                'sdm_id': service_key[2],
                'deliveries': [],
                '_delivery_index': {},
            }
            service_index[service_key] = service_block
            groups.append(service_block)
        service_block = service_index[service_key]
        if delivery_key not in service_block['_delivery_index']:
            delivery_block = {
                'service_delivery_code': delivery_key[0],
                'service_delivery_date': delivery_key[1],
                'department_name': delivery_key[2],
                'delivered_by': delivery_key[3],
                'lines': [],
            }
            service_block['_delivery_index'][delivery_key] = delivery_block
            service_block['deliveries'].append(delivery_block)
        if delivery_key not in service_block['_delivery_index']:
            delivery_block = {
                'service_delivery_code': delivery_key[0],
                'service_delivery_date': delivery_key[1],
                'department_name': delivery_key[2],
                'delivered_by': delivery_key[3],
                'lines': [],
            }
            service_block['_delivery_index'][delivery_key] = delivery_block
            service_block['deliveries'].append(delivery_block)
        service_block['_delivery_index'][delivery_key]['lines'].append(line)

    result = []
    for group in groups:
        group.pop('_delivery_index', None)
        deliveries = []
        for delivery in group.get('deliveries') or []:
            lines = delivery.get('lines') or []
            if lines:
                deliveries.append({
                    'service_delivery_code': delivery.get('service_delivery_code') or '—',
                    'service_delivery_date': delivery.get('service_delivery_date') or '—',
                    'department_name': delivery.get('department_name') or '—',
                    'delivered_by': delivery.get('delivered_by') or '—',
                    'lines': lines,
                })
        if deliveries:
            result.append({
                'service_name': group.get('service_name') or '—',
                'service_code': group.get('service_code') or '—',
                'sdm_id': group.get('sdm_id') or '—',
                'deliveries': deliveries,
            })
    return result


def build_service_delivery_activity_payload(service_name='', chart_flt=None):
    rows_raw = _fetch_vm_rows()
    vm_ids = {r['vm_id'] for r in rows_raw if r.get('vm_id')}
    vm_details = _fetch_vm_details(vm_ids)

    final_codes = {r['final_code'] for r in rows_raw if r.get('final_code')}
    service_names = _load_service_names(final_codes)
    departments = _load_departments(final_codes)

    delivery_keys = {(r['final_code'], r['delivery_code']) for r in rows_raw if r['final_code'] and r['delivery_code']}
    delivery_records = _load_delivery_records(delivery_keys)
    user_ids = {r['user_id'] for r in rows_raw if r.get('user_id')}
    user_ids.update(rec.delivered_by_id for rec in delivery_records.values() if rec.delivered_by_id)
    user_labels = _load_user_labels(user_ids)

    with connection.cursor() as cursor:
        sdm_map = _fetch_sdm_map(cursor, final_codes)

    rows = []
    for raw in rows_raw:
        final_code = raw['final_code']
        delivery_code = raw['delivery_code']
        vm_id = raw['vm_id']
        detail = vm_details.get(vm_id, {})
        ips = _parse_ipv4_list(detail.get('ip_address', '')) or ['—']
        rec = delivery_records.get((final_code, delivery_code))
        delivered_by = '—'
        delivered_by_id = None
        delivery_dt = raw.get('delivery_date')
        if rec:
            from .timezone_utils import resolve_delivery_display_dt
            delivery_dt = resolve_delivery_display_dt(rec, fallback=delivery_dt)
            delivered_by_id = rec.delivered_by_id
            if rec.delivered_by_name:
                delivered_by = rec.delivered_by_name.strip()
            elif rec.delivered_by_id and rec.delivered_by:
                delivered_by = rec.delivered_by.get_full_name() or rec.delivered_by.username
        elif raw.get('user_id') and raw['user_id'] in user_labels:
            delivered_by_id = raw['user_id']
            delivered_by = user_labels[raw['user_id']]
        delivered_by_key = _delivered_by_key(delivered_by_id, delivered_by)

        sdm_vals = sdm_map.get((final_code, delivery_code), [])
        sdm_id = ', '.join(sdm_vals) if sdm_vals else '—'
        svc_name = service_names.get(final_code, final_code or '—')
        loc_dt = coerce_to_app_local(delivery_dt) if delivery_dt else None
        department_name = '—'
        if rec and (getattr(rec, 'department', None) or '').strip():
            department_name = rec.department.strip()
        else:
            department_name = departments.get(final_code, '—')

        for ip in ips:
            rows.append({
                'service_name': svc_name,
                'service_code': _service_code_display(final_code),
                'sdm_id': sdm_id,
                'ip_address': ip,
                'data_center': detail.get('data_center', '—'),
                'service_delivery_code': delivery_code or '—',
                'service_delivery_date': _format_jalali_date(delivery_dt),
                'department_name': department_name,
                'delivered_by': delivered_by or '—',
                'delivered_by_key': delivered_by_key,
                'delivery_date_dt': loc_dt,
            })

    chart_flt = chart_flt or {}
    deliverer_keys = chart_flt.get('deliverer_keys') or []
    period_rows = _filter_rows_by_deliverer(rows, deliverer_keys)
    period_rows = _filter_rows_by_delivery_range(period_rows, chart_flt)

    available_service_names = sorted({
        r['service_name'] for r in period_rows
        if r.get('service_name') and r['service_name'] != '—'
    })
    filtered = [r for r in period_rows if _row_matches_service_name(r, service_name)]

    active_deliverer_key = deliverer_keys[0] if len(deliverer_keys) == 1 else ''
    active_deliverer_label = ''
    if active_deliverer_key and filtered:
        active_deliverer_label = (filtered[0].get('delivered_by') or '').strip()

    delivery_codes = {r['service_delivery_code'] for r in filtered if r.get('service_delivery_code') and r['service_delivery_code'] != '—'}

    display_rows = []
    for r in filtered:
        item = dict(r)
        item.pop('delivery_date_dt', None)
        item.pop('delivered_by_key', None)
        display_rows.append(item)

    table_groups = build_sda_table_groups(display_rows)
    trend = build_delivery_activity_trend(filtered, chart_flt)
    sunburst = build_delivery_sunburst_tree(filtered)

    return {
        'success': True,
        'kpi_vms': len(filtered),
        'kpi_services': len(delivery_codes),
        'rows': display_rows,
        'table_groups': table_groups,
        'trend': trend,
        'sunburst': sunburst,
        'sunburst_total': len(delivery_codes),
        'active_deliverer_key': active_deliverer_key,
        'active_deliverer_label': active_deliverer_label,
        'filter_options': {
            'service_names': [{'value': 'all', 'label': 'All'}] + [
                {'value': name, 'label': name} for name in available_service_names
            ],
        },
    }
