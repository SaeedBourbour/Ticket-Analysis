"""
Resource ServiceName (ServiceName.irm_service_name) → MagicData resource lookup.

Matching rules (all case-insensitive, LIKE %%name%%, OR across fields):
  - Virtual Machines: existing dbo.IRM_VM / IRM_VM_ASSET → HOST_NAME OR PROJECT_NAME
  - Physical Machines: existing dbo.IRM_PHM_1 / IRM_PHM / IRM_Physical → PROJECT OR HOSTNAME
  - Rack:              dbo.RackDetails  → Macro_service OR MicroService

The live MagicData catalog does not always use the preferred table name
(IRM_VM_ASSET / IRM_PHM_1). Resolve the first table that actually exists and
query only columns that exist, so catalog pages do not raise Invalid object /
Invalid column errors.

Every matching row is returned (no exact/prefix tier filtering).
"""
from __future__ import annotations

import logging
import re
from typing import Any

logger = logging.getLogger(__name__)

_IPV4_SEGMENT_RE = re.compile(
    r'^(?:(?:25[0-5]|2[0-4]\d|[01]?\d?\d)\.){3}'
    r'(?:25[0-5]|2[0-4]\d|[01]?\d?\d)'
    r'(?:/\d{1,2})?$'
)


def _like_escape(value: str) -> str:
    """Escape LIKE wildcards so user input is treated literally."""
    return (
        (value or '')
        .replace('[', '[[]')
        .replace('%', '[%]')
        .replace('_', '[_]')
    )


def _blank_to_dash(value: Any) -> str:
    if value is None:
        return '—'
    text = str(value).strip()
    return text if text else '—'


def resolve_irm_service_name(final_code: str) -> str:
    """Return stored Resource ServiceName (irm_service_name) for a project code."""
    from .models import ServiceName

    code = (final_code or '').strip()
    if not code:
        return ''
    code9 = code[:9] if len(code) > 9 else code
    sn = ServiceName.objects.filter(code_project=code9).first()
    if not sn and code != code9:
        sn = ServiceName.objects.filter(code_project=code).first()
    if not sn:
        return ''
    return (getattr(sn, 'irm_service_name', None) or '').strip()


def parse_ipv4_only(ip_address: Any) -> str:
    """Keep IPv4 addresses only from MagicData IP_ADDRESS blobs."""
    if not ip_address or not isinstance(ip_address, str):
        return ''
    found: list[str] = []
    for segment in ip_address.split(','):
        segment = segment.strip()
        part = (segment.split('|')[0].strip() if '|' in segment else segment).strip()
        if not part or part == '/':
            continue
        if ':' in part:
            continue
        if '.' not in part:
            continue
        addr = part.split('/')[0].strip()
        if _IPV4_SEGMENT_RE.match(addr) or (
            addr.count('.') == 3
            and all(p.isdigit() and 0 <= int(p) <= 255 for p in addr.split('.') if p.isdigit())
        ):
            found.append(addr)
        elif '.' in addr and ':' not in addr:
            found.append(addr)
    out: list[str] = []
    seen = set()
    for item in found:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return ', '.join(out)


def _ci_like_pattern(name: str) -> str:
    """Build '%name%' with LIKE wildcards escaped (case handled in SQL via LOWER)."""
    return f'%{_like_escape((name or "").strip())}%'


_SQL_IDENT_RE = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*$')
_TABLE_RESOLVE_CACHE: dict[tuple, tuple[Any, str, str, str, str | None] | None] = {}
_COLUMN_CACHE: dict[tuple, dict[str, str]] = {}


def _safe_ident(name: str) -> str:
    value = (name or '').strip()
    if not _SQL_IDENT_RE.match(value):
        raise ValueError(f'unsafe SQL identifier: {name!r}')
    return value


def _from_sql(catalog: str | None, schema: str, table: str) -> str:
    schema = _safe_ident(schema)
    table = _safe_ident(table)
    if catalog:
        return f'[{_safe_ident(catalog)}].[{schema}].[{table}]'
    return f'[{schema}].[{table}]'


def _object_id(cursor, qualified_name: str):
    cursor.execute('SELECT OBJECT_ID(%s)', [qualified_name])
    row = cursor.fetchone()
    return row[0] if row else None


def _candidate_tables(
    preferred_tables: list[str],
    delivery_type_key: str = '',
    table_name_contains: str = '',
) -> list[tuple[str, str]]:
    """Registered name first, then preferred names. Never invent a missing table."""
    from .magicdata_helpers import magicdata_table_sql_ref

    ordered: list[tuple[str, str]] = []
    seen = set()

    def _add(schema: str, table: str) -> None:
        schema = (schema or 'dbo').strip() or 'dbo'
        table = (table or '').strip()
        if not table:
            return
        key = (schema.lower(), table.lower())
        if key in seen:
            return
        seen.add(key)
        ordered.append((schema, table))

    try:
        _alias, schema, table = magicdata_table_sql_ref(
            delivery_type_key=delivery_type_key,
            table_name_fallback=(preferred_tables[0] if preferred_tables else ''),
            table_name_contains=table_name_contains,
        )
        _add(schema or 'dbo', table or '')
    except Exception:
        pass

    for preferred in preferred_tables:
        _add('dbo', preferred)
    return ordered


def _discover_tables(cursor, catalog: str | None, contains: str) -> list[tuple[str, str]]:
    needle = (contains or '').strip().lower()
    if not needle:
        return []
    like = f'%{needle.replace("[", "[[]").replace("%", "[%]").replace("_", "[_]")}%'
    if catalog:
        sql = f"""
            SELECT s.name, t.name
            FROM [{_safe_ident(catalog)}].sys.tables t
            INNER JOIN [{_safe_ident(catalog)}].sys.schemas s ON s.schema_id = t.schema_id
            WHERE LOWER(t.name) LIKE %s
            ORDER BY t.name
        """
    else:
        sql = """
            SELECT s.name, t.name
            FROM sys.tables t
            INNER JOIN sys.schemas s ON s.schema_id = t.schema_id
            WHERE LOWER(t.name) LIKE %s
            ORDER BY t.name
        """
    cursor.execute(sql, [like])
    found = []
    for schema, table in cursor.fetchall() or []:
        try:
            found.append((_safe_ident(schema), _safe_ident(table)))
        except ValueError:
            continue
    return found


def _resolve_existing_magicdata_table(
    preferred_tables: list[str],
    delivery_type_key: str = '',
    table_name_contains: str = '',
    discover_contains: str = '',
) -> tuple[Any, str, str, str, str | None] | None:
    """
    Return (connection, db_alias, schema, table, catalog_or_none) for a table
    that exists on the MagicData server. catalog is set only when the current
    database is not the one that owns the table.
    """
    from django.conf import settings
    from django.db import connections

    cache_key = (
        tuple(preferred_tables or []),
        delivery_type_key or '',
        table_name_contains or '',
        discover_contains or '',
    )
    if cache_key in _TABLE_RESOLVE_CACHE:
        cached = _TABLE_RESOLVE_CACHE[cache_key]
        if cached is None:
            return None
        conn, alias, schema, table, catalog = cached
        return connections['magicdata'], alias, schema, table, catalog

    conn = connections['magicdata']
    conn.ensure_connection()
    magic_name = ''
    try:
        magic_name = str(settings.DATABASES.get('magicdata', {}).get('NAME') or '').strip()
    except Exception:
        magic_name = ''

    candidates = _candidate_tables(
        preferred_tables,
        delivery_type_key=delivery_type_key,
        table_name_contains=table_name_contains,
    )

    resolved = None
    with conn.cursor() as cursor:
        cursor.execute('SELECT DB_NAME()')
        current_db = str((cursor.fetchone() or [''])[0] or '').strip()

        catalogs: list[str | None] = [None]
        if magic_name and current_db and magic_name.lower() != current_db.lower():
            catalogs.append(magic_name)

        for catalog in catalogs:
            for schema, table in candidates:
                try:
                    schema_ok = _safe_ident(schema)
                    table_ok = _safe_ident(table)
                except ValueError:
                    continue
                qualified = (
                    f'{catalog}.{schema_ok}.{table_ok}' if catalog else f'{schema_ok}.{table_ok}'
                )
                if _object_id(cursor, qualified):
                    resolved = (conn, 'magicdata', schema_ok, table_ok, catalog)
                    break
            if resolved:
                break

        if not resolved:
            discover = discover_contains or table_name_contains
            for catalog in catalogs:
                for schema, table in _discover_tables(cursor, catalog, discover):
                    # Prefer IRM_* resource tables over mediator / staging names.
                    if table.upper().startswith('MEDIATOR_'):
                        continue
                    resolved = (conn, 'magicdata', schema, table, catalog)
                    break
                if resolved:
                    break

    if resolved:
        logger.info(
            'MagicData resource table resolved: db=%s catalog=%s table=%s.%s',
            'magicdata',
            resolved[4] or '(current)',
            resolved[2],
            resolved[3],
        )
        _TABLE_RESOLVE_CACHE[cache_key] = resolved
        return resolved

    logger.warning(
        'MagicData resource table not found. preferred=%s contains=%s',
        preferred_tables,
        table_name_contains or discover_contains,
    )
    _TABLE_RESOLVE_CACHE[cache_key] = None
    return None


def _table_columns(conn, catalog: str | None, schema: str, table: str) -> dict[str, str]:
    cache_key = ((catalog or '').lower(), schema.lower(), table.lower())
    if cache_key in _COLUMN_CACHE:
        return _COLUMN_CACHE[cache_key]
    if catalog:
        sql = f"""
            SELECT COLUMN_NAME
            FROM [{_safe_ident(catalog)}].INFORMATION_SCHEMA.COLUMNS
            WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s
        """
    else:
        sql = """
            SELECT COLUMN_NAME
            FROM INFORMATION_SCHEMA.COLUMNS
            WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s
        """
    cols: dict[str, str] = {}
    with conn.cursor() as cursor:
        cursor.execute(sql, [schema, table])
        for (name,) in cursor.fetchall() or []:
            text = str(name or '').strip()
            if text:
                cols[text.lower()] = text
    _COLUMN_CACHE[cache_key] = cols
    return cols


def _select_expr(columns: dict[str, str], *names: str, alias: str | None = None) -> str:
    chosen = None
    for name in names:
        real = columns.get((name or '').lower())
        if real:
            chosen = f'[{_safe_ident(real)}]'
            break
    expr = chosen or 'NULL'
    if alias:
        return f'{expr} AS [{_safe_ident(alias)}]'
    return expr


def _like_predicates(columns: dict[str, str], names: list[str]) -> list[str]:
    parts = []
    for name in names:
        real = columns.get((name or '').lower())
        if not real:
            continue
        parts.append(
            "LOWER(LTRIM(RTRIM(ISNULL(CAST(["
            + _safe_ident(real)
            + "] AS NVARCHAR(512)), N'')))) LIKE LOWER(%s)"
        )
    return parts


def lookup_rack_details_by_irm_name(irm_name: str, limit: int = 2000) -> list[dict]:
    """
    RackDetails WHERE MicroService OR Macro_service LIKE %irm_name% (CI).
    All matching rows (no best-tier filter).
    """
    name = (irm_name or '').strip()
    if not name:
        return []
    like = _ci_like_pattern(name)
    try:
        resolved = _resolve_existing_magicdata_table(
            ['RackDetails'],
            delivery_type_key='rack_dataset_id',
            table_name_contains='rackdetails',
            discover_contains='rackdetails',
        )
        if not resolved:
            return []
        conn, _alias, schema, table, catalog = resolved
        columns = _table_columns(conn, catalog, schema, table)
        predicates = _like_predicates(columns, ['MicroService', 'Macro_Service', 'Macro_service'])
        if not predicates:
            return []
        sql = f"""
            SELECT TOP ({int(limit)})
                {_select_expr(columns, 'Location')},
                {_select_expr(columns, 'DC_Rack')},
                {_select_expr(columns, 'Floor')},
                {_select_expr(columns, 'RackNumber')},
                {_select_expr(columns, 'Phaze')},
                {_select_expr(columns, 'Amp')},
                {_select_expr(columns, 'Volt')},
                {_select_expr(columns, 'Zone')},
                {_select_expr(columns, 'Telco_Tech')},
                {_select_expr(columns, 'MicroService')},
                {_select_expr(columns, 'Macro_Service', 'Macro_service')}
            FROM {_from_sql(catalog, schema, table)}
            WHERE ({' OR '.join(predicates)})
            ORDER BY 1, 2, 4
        """
        with conn.cursor() as cursor:
            cursor.execute(sql, [like] * len(predicates))
            rows = cursor.fetchall()
    except Exception as exc:
        logger.warning('RackDetails Resource ServiceName lookup failed for %r: %s', name, exc, exc_info=True)
        return []

    result: list[dict] = []
    seen = set()
    for row in rows:
        item = {
            'location': _blank_to_dash(row[0] if len(row) > 0 else None),
            'rc_rack': _blank_to_dash(row[1] if len(row) > 1 else None),
            'floor': _blank_to_dash(row[2] if len(row) > 2 else None),
            'rack_number': _blank_to_dash(row[3] if len(row) > 3 else None),
            'phaze': _blank_to_dash(row[4] if len(row) > 4 else None),
            'amp': _blank_to_dash(row[5] if len(row) > 5 else None),
            'volt': _blank_to_dash(row[6] if len(row) > 6 else None),
            'zone': _blank_to_dash(row[7] if len(row) > 7 else None),
            'telco_tech': _blank_to_dash(row[8] if len(row) > 8 else None),
            'micro_service': _blank_to_dash(row[9] if len(row) > 9 else None),
            'macro_service': _blank_to_dash(row[10] if len(row) > 10 else None),
        }
        key = (
            item['location'], item['rc_rack'], item['floor'], item['rack_number'],
            item['phaze'], item['amp'], item['volt'], item['zone'], item['telco_tech'],
        )
        if key in seen:
            continue
        seen.add(key)
        result.append(item)
    return result


def lookup_irm_vm_by_resource_service_name(irm_name: str, limit: int = 2000) -> list[dict]:
    """
    IRM_VM_ASSET WHERE HOST_NAME OR PROJECT_NAME LIKE %irm_name% (CI).
    All matching rows.
    """
    name = (irm_name or '').strip()
    if not name:
        return []
    like = _ci_like_pattern(name)
    try:
        resolved = _resolve_existing_magicdata_table(
            ['IRM_VM_ASSET', 'IRM_VM', 'IRM_VM_New'],
            delivery_type_key='irm_vm_id',
            table_name_contains='irm_vm',
            discover_contains='irm_vm',
        )
        if not resolved:
            return []
        conn, _alias, schema, table, catalog = resolved
        columns = _table_columns(conn, catalog, schema, table)
        predicates = _like_predicates(columns, ['HOST_NAME', 'PROJECT_NAME', 'VM_NAME'])
        if not predicates:
            logger.warning('IRM VM table %s.%s has no HOST_NAME/PROJECT_NAME columns', schema, table)
            return []
        power_expr = _select_expr(columns, 'POWERSTATE', 'VM_POWERSTATE', alias='POWERSTATE')
        sql = f"""
            SELECT TOP ({int(limit)})
                {_select_expr(columns, 'DATA_CENTER')},
                {_select_expr(columns, 'HOST_NAME')},
                {_select_expr(columns, 'VM_NAME')},
                {_select_expr(columns, 'IP_ADDRESS')},
                {_select_expr(columns, 'NUMCPU')},
                {_select_expr(columns, 'MEMORYTOTALGB')},
                {power_expr},
                {_select_expr(columns, 'PROJECT_NAME', 'PROJECT')}
            FROM {_from_sql(catalog, schema, table)}
            WHERE ({' OR '.join(predicates)})
            ORDER BY 1, 2, 3
        """
        with conn.cursor() as cursor:
            cursor.execute(sql, [like] * len(predicates))
            rows = cursor.fetchall()
    except Exception as exc:
        logger.warning('IRM VM Resource ServiceName lookup failed for %r: %s', name, exc, exc_info=True)
        return []

    result: list[dict] = []
    seen = set()
    for row in rows:
        project_name = (row[7] if len(row) > 7 and row[7] is not None else '') or ''
        ip_raw = (row[3] if len(row) > 3 and row[3] is not None else '') or ''
        item = {
            'data_center': _blank_to_dash(row[0] if len(row) > 0 else None),
            'host_name': _blank_to_dash(row[1] if len(row) > 1 else None),
            'vm_name': _blank_to_dash(row[2] if len(row) > 2 else None),
            'ip_address': parse_ipv4_only(str(ip_raw).strip()) or '—',
            'num_cpu': _blank_to_dash(row[4] if len(row) > 4 else None),
            'memory_total_gb': _blank_to_dash(row[5] if len(row) > 5 else None),
            'powerstate': _blank_to_dash(row[6] if len(row) > 6 else None),
            'project_name': _blank_to_dash(project_name),
        }
        key = (
            item['data_center'], item['host_name'], item['vm_name'],
            item['ip_address'], item['project_name'],
        )
        if key in seen:
            continue
        seen.add(key)
        result.append(item)
    return result


# Back-compat alias used by older call sites
def lookup_irm_vm_by_project_name(irm_name: str, limit: int = 2000) -> list[dict]:
    return lookup_irm_vm_by_resource_service_name(irm_name, limit=limit)


def lookup_irm_phm_by_resource_service_name(irm_name: str, limit: int = 2000) -> list[dict]:
    """
    IRM_PHM_1 WHERE PROJECT OR HOSTNAME LIKE %irm_name% (CI).
    All matching rows.
    """
    name = (irm_name or '').strip()
    if not name:
        return []
    like = _ci_like_pattern(name)
    try:
        resolved = _resolve_existing_magicdata_table(
            ['IRM_PHM_1', 'IRM_PHM', 'IRM_Physical'],
            delivery_type_key='irm_phm_id',
            table_name_contains='irm_phm',
            discover_contains='irm_ph',
        )
        if not resolved:
            return []
        conn, _alias, schema, table, catalog = resolved
        columns = _table_columns(conn, catalog, schema, table)
        predicates = _like_predicates(columns, ['PROJECT', 'HOSTNAME', 'CodeProject', 'PROJECT_NAME'])
        if not predicates:
            logger.warning('IRM PHM table %s.%s has no PROJECT/HOSTNAME columns', schema, table)
            return []
        sql = f"""
            SELECT TOP ({int(limit)})
                {_select_expr(columns, 'DATA_CENTER')},
                {_select_expr(columns, 'PROJECT', 'PROJECT_NAME', 'CodeProject', alias='PROJECT_NAME')},
                {_select_expr(columns, 'RACK_ID')},
                {_select_expr(columns, 'UNIT')},
                {_select_expr(columns, 'HOSTNAME')},
                {_select_expr(columns, 'IP_ILO')}
            FROM {_from_sql(catalog, schema, table)}
            WHERE ({' OR '.join(predicates)})
            ORDER BY 1, 3, 4, 5
        """
        with conn.cursor() as cursor:
            cursor.execute(sql, [like] * len(predicates))
            rows = cursor.fetchall()
    except Exception as exc:
        logger.warning('IRM PHM Resource ServiceName lookup failed for %r: %s', name, exc, exc_info=True)
        return []

    result: list[dict] = []
    seen = set()
    for row in rows:
        item = {
            'data_center': _blank_to_dash(row[0] if len(row) > 0 else None),
            'project_name': _blank_to_dash(row[1] if len(row) > 1 else None),
            'rack_id': _blank_to_dash(row[2] if len(row) > 2 else None),
            'unit': _blank_to_dash(row[3] if len(row) > 3 else None),
            'hostname': _blank_to_dash(row[4] if len(row) > 4 else None),
            'ip_ilo': _blank_to_dash(row[5] if len(row) > 5 else None),
        }
        key = (
            item['data_center'], item['project_name'], item['rack_id'],
            item['unit'], item['hostname'], item['ip_ilo'],
        )
        if key in seen:
            continue
        seen.add(key)
        result.append(item)
    return result


def get_rack_list_section_data(final_code: str) -> dict:
    """Service Details Rack section from Resource ServiceName → RackDetails."""
    irm_name = resolve_irm_service_name(final_code)
    rows = lookup_rack_details_by_irm_name(irm_name) if irm_name else []
    return {
        'irm_service_name': irm_name or '',
        'count_rack': len(rows),
        'rack_table': rows,
        'source': 'RackDetails:MicroService|Macro_Service' if irm_name else '',
        'lazy': False,
    }


def get_vm_section_data_by_irm_name(final_code: str) -> dict | None:
    """
    If Resource ServiceName is set, return VM rows from IRM_VM_ASSET
    (HOST_NAME OR PROJECT_NAME LIKE). None when name empty (mediator fallback).
    """
    irm_name = resolve_irm_service_name(final_code)
    if not irm_name:
        return None
    rows = lookup_irm_vm_by_resource_service_name(irm_name)
    data_centers = sorted({
        r['data_center'] for r in rows
        if r.get('data_center') and r['data_center'] != '—'
    })
    return {
        'irm_service_name': irm_name,
        'count_virtual_server': len(rows),
        'count_host': sum(1 for r in rows if r.get('host_name') and r['host_name'] != '—'),
        'data_center_display': ', '.join(data_centers) if data_centers else '—',
        'vm_table': rows,
        'source': 'IRM_VM_ASSET:HOST_NAME|PROJECT_NAME',
        'lazy': False,
    }


def get_phm_section_data_by_irm_name(final_code: str) -> dict | None:
    """
    If Resource ServiceName is set, return PHM rows from IRM_PHM_1
    (PROJECT OR HOSTNAME LIKE). None when name empty (mediator fallback).
    """
    irm_name = resolve_irm_service_name(final_code)
    if not irm_name:
        return None
    rows = lookup_irm_phm_by_resource_service_name(irm_name)
    data_centers = sorted({
        r['data_center'] for r in rows
        if r.get('data_center') and r['data_center'] != '—'
    })
    rack_ids = {
        r['rack_id'] for r in rows
        if r.get('rack_id') and r['rack_id'] != '—'
    }
    return {
        'irm_service_name': irm_name,
        'count_server': len(rows),
        'count_rack': len(rack_ids),
        'data_center_display': ', '.join(data_centers) if data_centers else '—',
        'phm_table': rows,
        'source': 'IRM_PHM_1:PROJECT|HOSTNAME',
        'lazy': False,
    }


def get_resource_stats_by_irm_name(final_code: str) -> dict | None:
    """Overview card counts when Resource ServiceName is set."""
    irm_name = resolve_irm_service_name(final_code)
    if not irm_name:
        return None
    vm = lookup_irm_vm_by_resource_service_name(irm_name)
    phm = lookup_irm_phm_by_resource_service_name(irm_name)
    rack = lookup_rack_details_by_irm_name(irm_name)
    display_names = set()
    for r in vm:
        dc = (r.get('data_center') or '').strip()
        if dc and dc != '—':
            display_names.add(dc)
    for r in phm:
        dc = (r.get('data_center') or '').strip()
        if dc and dc != '—':
            display_names.add(dc)
    return {
        'count_virtual_server': len(vm),
        'count_physical_server': len(phm),
        'count_rack': len(rack),
        'area_distribution': ', '.join(sorted(display_names)) if display_names else '',
        'irm_service_name': irm_name,
    }
