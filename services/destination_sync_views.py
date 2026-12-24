import json
import logging
import threading
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.decorators import login_required, user_passes_test
from django.db import connection, connections
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST

from .models import DestinationDbSyncConfig

logger = logging.getLogger(__name__)

# MagicData IRM_VM historically uses DeleiverdBy; also accept correctly spelled aliases.
DELIVERED_BY_COLUMN_ALIASES = (
    'DeleiverdBy',
    'DeliveredBy',
    'Delivered_By',
    'Delivered_by',
    'delivered_by',
)

SYNC_COLUMNS = (
    # (canonical name used when ADD COLUMN, SQL type, lookup aliases on destination)
    ('CodeProject', 'NVARCHAR(50) NULL', ('CodeProject',)),
    ('servicedeliveryId', 'NVARCHAR(50) NULL', ('servicedeliveryId',)),
    ('service_delivery_Date', 'DATETIME NULL', ('service_delivery_Date',)),
    ('DeleiverdBy', 'NVARCHAR(255) NULL', DELIVERED_BY_COLUMN_ALIASES),
)
DEFAULT_TABLE_MAPPINGS = [
    {'mediator_table': 'Mediator_IRM_PHM_ID', 'dest_table': 'IRM_Physical', 'schema_name': 'dbo', 'key_column': 'ID_Main'},
    {'mediator_table': 'Mediator_IRM_VM_ID', 'dest_table': 'IRM_VM', 'schema_name': 'dbo', 'key_column': 'ID_Main'},
]
_scheduler_lock = threading.Lock()
_scheduler_started = False


def default_table_mappings_json():
    return json.dumps(DEFAULT_TABLE_MAPPINGS, ensure_ascii=False, indent=2)


def parse_table_mappings(raw):
    if not raw:
        return list(DEFAULT_TABLE_MAPPINGS)
    if isinstance(raw, list):
        return raw
    try:
        data = json.loads(raw)
        return data if isinstance(data, list) and data else list(DEFAULT_TABLE_MAPPINGS)
    except (TypeError, json.JSONDecodeError):
        return list(DEFAULT_TABLE_MAPPINGS)


def normalize_table_mappings(mappings):
    """Validate and normalize mapping dicts from UI or JSON."""
    out = []
    for m in mappings or []:
        if not isinstance(m, dict):
            continue
        mediator = (m.get('mediator_table') or '').strip()
        dest = (m.get('dest_table') or '').strip()
        if not mediator or not dest:
            continue
        out.append({
            'mediator_table': mediator,
            'dest_table': dest,
            'schema_name': (m.get('schema_name') or 'dbo').strip() or 'dbo',
            'key_column': (m.get('key_column') or 'ID_Main').strip() or 'ID_Main',
        })
    if not out:
        raise ValueError('At least one valid table mapping (Mediator and destination) is required.')
    return out


def table_mappings_to_json(mappings):
    return json.dumps(normalize_table_mappings(mappings), ensure_ascii=False)


def _normalize_connection_dict(conn_dict):
    conn_dict.setdefault('ATOMIC_REQUESTS', False)
    conn_dict.setdefault('AUTOCOMMIT', True)
    conn_dict.setdefault('CONN_MAX_AGE', 0)
    conn_dict.setdefault('CONN_HEALTH_CHECKS', False)
    conn_dict.setdefault('OPTIONS', {})
    conn_dict.setdefault('TIME_ZONE', None)
    for k in ('NAME', 'USER', 'PASSWORD', 'HOST', 'PORT'):
        conn_dict.setdefault(k, '')
    return conn_dict


def build_destination_connection_dict(config):
    d = settings.DATABASES['default']
    o = d.get('OPTIONS', {})
    return _normalize_connection_dict({
        'ENGINE': 'mssql', 'NAME': config.dest_db_name,
        'USER': (config.dest_db_user or '').strip() or d.get('USER', ''),
        'PASSWORD': config.dest_db_password or d.get('PASSWORD', ''),
        'HOST': (config.dest_db_host or '').strip() or d.get('HOST', ''),
        'PORT': (config.dest_db_port or '').strip() or d.get('PORT', ''),
        'OPTIONS': {'driver': o.get('driver', 'ODBC Driver 17 for SQL Server'), 'unicode_results': True, 'AUTOCOMMIT': True},
    })


def get_destination_connection(config):
    alias = f'dest_sync_{config.pk}'
    connections.databases[alias] = build_destination_connection_dict(config)
    try:
        connections[alias].close()
    except Exception:
        pass
    return connections[alias]


def _mediator_cols(mediator_table, cursor):
    d = {
        'project_id': 'ProjectId',
        'field_value': 'FieldValue',
        'service_delivery_id': 'servicedeliveryId',
        'service_delivery_date': 'service_delivery_Date',
        'user_id': None,
    }
    cursor.execute(
        "SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS "
        "WHERE TABLE_SCHEMA='dbo' AND TABLE_NAME=%s",
        [mediator_table],
    )
    for c in [r[0] for r in cursor.fetchall()]:
        cl = c.lower()
        if cl == 'projectid':
            d['project_id'] = c
        elif cl == 'fieldvalue':
            d['field_value'] = c
        elif cl in ('servicedeliveryid', 'service_delivery_id'):
            d['service_delivery_id'] = c
        elif cl in ('service_delivery_date', 'servicedeliverydate'):
            d['service_delivery_date'] = c
        elif cl in ('user_id', 'userid', 'delivered_by', 'deliveredby'):
            d['user_id'] = c
    return d


def collect_mediator_sync_rows(mediator_table):
    out = {}
    with connection.cursor() as cur:
        cur.execute(
            "SELECT COUNT(*) FROM INFORMATION_SCHEMA.TABLES "
            "WHERE TABLE_SCHEMA='dbo' AND TABLE_NAME=%s",
            [mediator_table],
        )
        if cur.fetchone()[0] == 0:
            return []
        c = _mediator_cols(mediator_table, cur)
        user_sel = f", [{c['user_id']}]" if c.get('user_id') else ", NULL"
        cur.execute(
            f"SELECT [{c['project_id']}], [{c['field_value']}], "
            f"[{c['service_delivery_id']}], [{c['service_delivery_date']}]{user_sel} "
            f"FROM [dbo].[{mediator_table}] "
            f"WHERE [{c['field_value']}] IS NOT NULL "
            f"AND LTRIM(RTRIM(CAST([{c['field_value']}] AS NVARCHAR(MAX))))<>''"
        )
        for pid, fv, sd, sdt, uid in cur.fetchall():
            fv = str(fv).strip()
            if not fv:
                continue
            try:
                uid_int = int(uid) if uid is not None and str(uid).strip() != '' else None
            except (TypeError, ValueError):
                uid_int = None
            e = {
                'field_value': fv,
                'code_project': str(pid or '').strip()[:9],
                'servicedelivery_id': (str(sd).strip() if sd else None) or None,
                'service_delivery_date': sdt,
                'user_id': uid_int,
                'delivered_by': None,
            }
            p = out.get(fv)
            if not p or (sdt and (not p.get('service_delivery_date') or sdt > p['service_delivery_date'])):
                out[fv] = e
    rows = list(out.values())
    return _enrich_delivered_by(rows)


def _enrich_delivered_by(rows):
    """Resolve human-readable Delivered By from ServiceDeliveryRecord / User."""
    if not rows:
        return rows
    from django.contrib.auth import get_user_model
    from .models import ServiceDeliveryRecord

    User = get_user_model()
    sd_codes = {r['servicedelivery_id'] for r in rows if r.get('servicedelivery_id')}
    uid_set = {r['user_id'] for r in rows if r.get('user_id')}

    rec_map = {}
    if sd_codes:
        qs = (
            ServiceDeliveryRecord.objects
            .filter(service_delivery_code__in=sd_codes)
            .select_related('delivered_by')
        )
        for rec in qs:
            label = None
            if rec.delivered_by_name and str(rec.delivered_by_name).strip():
                label = str(rec.delivered_by_name).strip()
            elif rec.delivered_by_id and rec.delivered_by:
                label = (rec.delivered_by.get_full_name() or rec.delivered_by.username or '').strip() or None
            if label:
                rec_map[str(rec.service_delivery_code).strip()] = label
            if rec.delivered_by_id:
                uid_set.add(rec.delivered_by_id)

    user_map = {}
    if uid_set:
        for u in User.objects.filter(id__in=uid_set):
            user_map[u.id] = (u.get_full_name() or u.username or '').strip() or None

    for r in rows:
        label = None
        sd = r.get('servicedelivery_id')
        if sd and str(sd).strip() in rec_map:
            label = rec_map[str(sd).strip()]
        if not label and r.get('user_id') in user_map:
            label = user_map[r['user_id']]
        r['delivered_by'] = label
    return rows


def _resolve_col(columns, *names):
    m = {x.lower(): x for x in columns}
    for n in names:
        if n and n.lower() in m:
            return m[n.lower()]
    return None


def _resolve_all_cols(columns, names):
    """Return unique physical column names matching any alias (preserve alias order)."""
    m = {x.lower(): x for x in columns}
    out = []
    for n in names:
        if not n:
            continue
        phys = m.get(n.lower())
        if phys and phys not in out:
            out.append(phys)
    return out


def ensure_sync_columns(cursor, schema, table):
    cursor.execute(
        "SELECT COUNT(*) FROM INFORMATION_SCHEMA.TABLES "
        "WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s",
        [schema, table],
    )
    if cursor.fetchone()[0] == 0:
        raise ValueError(f'Table [{schema}].[{table}] not found.')
    cursor.execute(
        "SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS "
        "WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s",
        [schema, table],
    )
    cols = [r[0] for r in cursor.fetchall()]
    resolved = {}
    for canonical, sql_type, aliases in SYNC_COLUMNS:
        if canonical == 'DeleiverdBy':
            existing_list = _resolve_all_cols(cols, aliases)
            # Keep historical DeleiverdBy and also ensure correctly spelled DeliveredBy
            # so queries that use either name see the same value.
            for required in ('DeleiverdBy', 'DeliveredBy'):
                if required.lower() not in {c.lower() for c in cols}:
                    cursor.execute(
                        f"ALTER TABLE [{schema}].[{table}] ADD [{required}] {sql_type}"
                    )
                    cols.append(required)
                    if required not in existing_list:
                        existing_list.append(required)
            if not existing_list:
                cursor.execute(
                    f"ALTER TABLE [{schema}].[{table}] ADD [{canonical}] {sql_type}"
                )
                cols.append(canonical)
                existing_list = [canonical]
            resolved[canonical] = existing_list[0]
            resolved['_delivered_by_columns'] = existing_list
            continue

        existing = _resolve_col(cols, *aliases)
        if not existing:
            cursor.execute(f"ALTER TABLE [{schema}].[{table}] ADD [{canonical}] {sql_type}")
            cols.append(canonical)
            existing = canonical
        resolved[canonical] = existing
    return resolved


def _apply_updates(dest_cur, schema, table, key_col, cmap, rows):
    dest_cur.execute(
        "SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS "
        "WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s",
        [schema, table],
    )
    dcols = [r[0] for r in dest_cur.fetchall()]
    kc = _resolve_col(dcols, key_col, 'ID_Main')
    if not kc:
        raise ValueError(f'Key {key_col} not found on {table}')
    cp = cmap['CodeProject']
    sd = cmap['servicedeliveryId']
    sdt = cmap['service_delivery_Date']
    delivered_cols = list(cmap.get('_delivered_by_columns') or [])
    if not delivered_cols and cmap.get('DeleiverdBy'):
        delivered_cols = [cmap['DeleiverdBy']]

    u = miss = 0
    for r in rows:
        dest_cur.execute(
            f"SELECT COUNT(*) FROM [{schema}].[{table}] "
            f"WHERE CAST([{kc}] AS NVARCHAR(100))=%s",
            [r['field_value']],
        )
        if dest_cur.fetchone()[0] == 0:
            miss += 1
            continue

        set_parts = [f'[{cp}]=%s', f'[{sd}]=%s', f'[{sdt}]=%s']
        params = [
            r.get('code_project'),
            r.get('servicedelivery_id'),
            r.get('service_delivery_date'),
        ]
        for db_col in delivered_cols:
            set_parts.append(f'[{db_col}]=%s')
            params.append(r.get('delivered_by'))
        params.append(r['field_value'])
        dest_cur.execute(
            f"UPDATE [{schema}].[{table}] SET {', '.join(set_parts)} "
            f"WHERE CAST([{kc}] AS NVARCHAR(100))=%s",
            params,
        )
        u += dest_cur.rowcount or 0

    # Second pass: force Delivered By onto every destination row that already
    # carries this servicedeliveryId (covers duplicate ID_Main / extra rows).
    u += _backfill_delivered_by_by_service_id(
        dest_cur, schema, table, sd, delivered_cols, rows
    )
    return u, miss


def _backfill_delivered_by_by_service_id(dest_cur, schema, table, sd_col, delivered_cols, rows):
    if not delivered_cols or not sd_col:
        return 0
    by_sd = {}
    for r in rows:
        sd = (r.get('servicedelivery_id') or '').strip()
        label = (r.get('delivered_by') or '').strip()
        if sd and label:
            by_sd[sd] = label

    # Also resolve labels directly from ServiceDeliveryRecord for completeness
    missing_codes = {
        (r.get('servicedelivery_id') or '').strip()
        for r in rows
        if (r.get('servicedelivery_id') or '').strip() and not (r.get('delivered_by') or '').strip()
    }
    if missing_codes:
        from django.contrib.auth import get_user_model
        from .models import ServiceDeliveryRecord
        User = get_user_model()
        qs = (
            ServiceDeliveryRecord.objects
            .filter(service_delivery_code__in=missing_codes)
            .select_related('delivered_by')
        )
        for rec in qs:
            label = None
            if rec.delivered_by_name and str(rec.delivered_by_name).strip():
                label = str(rec.delivered_by_name).strip()
            elif rec.delivered_by_id and rec.delivered_by:
                label = (rec.delivered_by.get_full_name() or rec.delivered_by.username or '').strip() or None
            elif rec.delivered_by_id:
                u = User.objects.filter(pk=rec.delivered_by_id).first()
                if u:
                    label = (u.get_full_name() or u.username or '').strip() or None
            if label:
                by_sd[str(rec.service_delivery_code).strip()] = label

    updated = 0
    for sd, label in by_sd.items():
        set_sql = ', '.join(f'[{c}]=%s' for c in delivered_cols)
        params = [label] * len(delivered_cols) + [sd]
        dest_cur.execute(
            f"UPDATE [{schema}].[{table}] SET {set_sql} "
            f"WHERE CAST([{sd_col}] AS NVARCHAR(50))=%s",
            params,
        )
        updated += dest_cur.rowcount or 0
    return updated


def run_destination_sync(config, triggered_by='manual'):
    if not config.dest_db_name:
        raise ValueError('Destination database name is required.')
    dest = get_destination_connection(config)
    tu = tm = 0
    details = []
    with dest.cursor() as dc:
        for m in parse_table_mappings(config.table_mappings_json):
            mt, dt = (m.get('mediator_table') or '').strip(), (m.get('dest_table') or '').strip()
            sch = (m.get('schema_name') or 'dbo').strip() or 'dbo'
            kc = (m.get('key_column') or 'ID_Main').strip() or 'ID_Main'
            if not mt or not dt:
                continue
            rows = collect_mediator_sync_rows(mt)
            cmap = ensure_sync_columns(dc, sch, dt)
            u, miss = _apply_updates(dc, sch, dt, kc, cmap, rows)
            tu += u
            tm += miss
            details.append({'mediator_table': mt, 'dest_table': dt, 'source_rows': len(rows), 'updated': u, 'not_found_in_dest': miss})
    msg = f'Sync ({triggered_by}): {tu} updated, {tm} not found.'
    config.last_run_at = timezone.now()
    config.last_run_status = 'success'
    config.last_run_message = msg
    config.last_run_rows_updated = tu
    config.save(update_fields=['last_run_at', 'last_run_status', 'last_run_message', 'last_run_rows_updated'])
    return {'success': True, 'message': msg, 'updated': tu, 'missing': tm, 'details': details}


def _reset_db_connections():
    """Drop stale/broken connections so the next query opens a fresh one.

    Long-lived scheduler threads do not go through the request lifecycle, so
    SQL Server links can die (TCP 10060 / 08S01) and leave pyodbc cursors closed.
    """
    try:
        from django.db import close_old_connections
        close_old_connections()
    except Exception:
        pass
    for alias in list(connections):
        try:
            connections[alias].close()
        except Exception:
            pass


def _is_db_connectivity_error(exc):
    msg = str(exc).lower()
    markers = (
        '08s01',
        '10060',
        'communication link failure',
        'connection attempt failed',
        "cursor's connection has been closed",
        'connection is closed',
        'server is not found',
        'login timeout',
        'named pipes provider',
        'tcp provider',
    )
    return any(m in msg for m in markers)


def run_destination_sync_safe(config, triggered_by='manual'):
    try:
        return run_destination_sync(config, triggered_by=triggered_by)
    except Exception as e:
        if _is_db_connectivity_error(e):
            logger.warning('destination sync connectivity error (%s): %s', triggered_by, e)
            _reset_db_connections()
        else:
            logger.exception('destination sync failed')
        try:
            config.last_run_at = timezone.now()
            config.last_run_status = 'error'
            config.last_run_message = str(e)[:2000]
            config.save(update_fields=['last_run_at', 'last_run_status', 'last_run_message'])
        except Exception as save_err:
            logger.warning('could not persist destination sync error status: %s', save_err)
            _reset_db_connections()
        return {'success': False, 'message': str(e)}


def run_due_scheduled_syncs():
    from .timezone_utils import elapsed_since

    _reset_db_connections()
    try:
        configs = list(
            DestinationDbSyncConfig.objects.filter(is_enabled=True).exclude(schedule_mode='manual')
        )
    except Exception as e:
        if _is_db_connectivity_error(e):
            logger.warning('scheduler skipped: default DB unreachable (%s)', e)
        else:
            logger.exception('scheduler failed loading DestinationDbSyncConfig')
        _reset_db_connections()
        return

    for cfg in configs:
        try:
            if not cfg.last_run_at:
                run_destination_sync_safe(cfg, triggered_by=cfg.schedule_mode)
            elif cfg.schedule_mode == 'hourly' and elapsed_since(cfg.last_run_at) >= timedelta(hours=1):
                run_destination_sync_safe(cfg, triggered_by=cfg.schedule_mode)
            elif cfg.schedule_mode == 'daily' and elapsed_since(cfg.last_run_at) >= timedelta(days=1):
                run_destination_sync_safe(cfg, triggered_by=cfg.schedule_mode)
        except Exception:
            logger.exception('scheduler config id=%s', getattr(cfg, 'pk', None))
            _reset_db_connections()


def start_destination_sync_scheduler():
    global _scheduler_started
    with _scheduler_lock:
        if _scheduler_started:
            return
        def _loop():
            import time
            # Let the web process answer the first page loads before scheduled syncs start.
            time.sleep(20)
            while True:
                try:
                    run_due_scheduled_syncs()
                except Exception as e:
                    if _is_db_connectivity_error(e):
                        logger.warning('scheduler: DB connectivity issue: %s', e)
                    else:
                        logger.exception('scheduler')
                    _reset_db_connections()
                try:
                    from .magicdata_sync import run_due_magicdata_syncs
                    run_due_magicdata_syncs()
                except Exception as e:
                    if _is_db_connectivity_error(e):
                        logger.warning('magicdata scheduler: DB connectivity issue: %s', e)
                    else:
                        logger.exception('magicdata scheduler')
                    _reset_db_connections()
                try:
                    from .ticket_analysis_sdm_import import spawn_due_sdm_ticket_analysis_imports
                    spawn_due_sdm_ticket_analysis_imports()
                except Exception as e:
                    if _is_db_connectivity_error(e):
                        logger.warning('sdm ta import scheduler: DB connectivity issue: %s', e)
                    else:
                        logger.exception('sdm ta import scheduler')
                    _reset_db_connections()
                time.sleep(60)
        threading.Thread(target=_loop, daemon=True, name='dest-db-sync').start()
        _scheduler_started = True


def _staff_required(user):
    return user.is_authenticated and (user.is_superuser or user.is_staff)


@login_required
@user_passes_test(_staff_required)
def destination_db_sync_view(request):
    configs = DestinationDbSyncConfig.objects.all()
    return render(request, 'services/destination_db_sync.html', {
        'configs': configs,
        'default_mappings': DEFAULT_TABLE_MAPPINGS,
        'schedule_choices': DestinationDbSyncConfig.SCHEDULE_CHOICES,
    })


@login_required
@user_passes_test(_staff_required)
@require_POST
def ajax_save_destination_sync_config(request):
    try:
        config_id = (request.POST.get('config_id') or '').strip()
        name = (request.POST.get('name') or '').strip()
        dest_db_name = (request.POST.get('dest_db_name') or '').strip()
        if not name or not dest_db_name:
            return JsonResponse({'success': False, 'message': 'Title and destination database name are required.'})

        mappings_raw = (request.POST.get('table_mappings_json') or '').strip()
        try:
            mappings_list = normalize_table_mappings(parse_table_mappings(mappings_raw))
            mappings_raw = json.dumps(mappings_list, ensure_ascii=False)
        except (json.JSONDecodeError, ValueError) as e:
            msg = str(e) if isinstance(e, ValueError) else 'Invalid table mappings format.'
            return JsonResponse({'success': False, 'message': msg})

        fields = {
            'name': name,
            'dest_db_name': dest_db_name,
            'dest_db_host': (request.POST.get('dest_db_host') or '').strip(),
            'dest_db_port': (request.POST.get('dest_db_port') or '').strip(),
            'dest_db_user': (request.POST.get('dest_db_user') or '').strip(),
            'dest_db_password': request.POST.get('dest_db_password') or '',
            'table_mappings_json': mappings_raw,
            'schedule_mode': (request.POST.get('schedule_mode') or 'manual').strip(),
            'is_enabled': request.POST.get('is_enabled') in ('1', 'true', 'on', 'yes'),
        }
        if fields['schedule_mode'] not in dict(DestinationDbSyncConfig.SCHEDULE_CHOICES):
            fields['schedule_mode'] = DestinationDbSyncConfig.SCHEDULE_MANUAL

        if config_id:
            config = get_object_or_404(DestinationDbSyncConfig, pk=int(config_id))
            if not fields['dest_db_password']:
                del fields['dest_db_password']
            for k, v in fields.items():
                setattr(config, k, v)
            config.save()
        else:
            config = DestinationDbSyncConfig.objects.create(**fields)

        return JsonResponse({
            'success': True,
            'message': 'Configuration saved.',
            'config_id': config.pk,
        })
    except Exception as e:
        logger.exception('ajax_save_destination_sync_config')
        return JsonResponse({'success': False, 'message': str(e)})


@login_required
@user_passes_test(_staff_required)
@require_POST
def ajax_run_destination_sync(request):
    config_id = (request.POST.get('config_id') or '').strip()
    if not config_id:
        return JsonResponse({'success': False, 'message': 'Configuration id is required.'})
    config = get_object_or_404(DestinationDbSyncConfig, pk=int(config_id))
    result = run_destination_sync_safe(config, triggered_by='manual')
    return JsonResponse(result)


@login_required
@user_passes_test(_staff_required)
@require_POST
def ajax_delete_destination_sync_config(request):
    config_id = (request.POST.get('config_id') or '').strip()
    if not config_id:
        return JsonResponse({'success': False, 'message': 'Configuration id is required.'})
    DestinationDbSyncConfig.objects.filter(pk=int(config_id)).delete()
    return JsonResponse({'success': True, 'message': 'Configuration deleted.'})


@login_required
@user_passes_test(_staff_required)
@require_http_methods(['GET'])
def ajax_get_destination_sync_config(request, config_id):
    config = get_object_or_404(DestinationDbSyncConfig, pk=config_id)
    return JsonResponse({
        'success': True,
        'config': {
            'id': config.pk,
            'name': config.name,
            'dest_db_name': config.dest_db_name,
            'dest_db_host': config.dest_db_host,
            'dest_db_port': config.dest_db_port,
            'dest_db_user': config.dest_db_user,
            'dest_db_password': config.dest_db_password,
            'table_mappings': parse_table_mappings(config.table_mappings_json),
            'table_mappings_json': config.table_mappings_json or default_table_mappings_json(),
            'schedule_mode': config.schedule_mode,
            'is_enabled': config.is_enabled,
            'last_run_at': config.last_run_at.isoformat() if config.last_run_at else None,
            'last_run_status': config.last_run_status,
            'last_run_message': config.last_run_message,
            'last_run_rows_updated': config.last_run_rows_updated,
        },
    })
