"""Shared helpers for MagicData registration, lookup, and Service Delivery queries."""
from __future__ import annotations

import re

from django.db.models import Q

from .magicdata_constants import resolve_delivery_type_key
from .models import MagicDataDatabaseSource, MagicDataTable

_BUILTIN_ALIASES = frozenset({'default', 'magicdata'})


def is_ip_address_column(column_name):
    """Detect IP-like column names (case/spacing insensitive)."""
    if not column_name:
        return False
    norm = re.sub(r'[\s\-]+', '_', str(column_name).strip().upper())
    if norm in {
        'IP_ADDRESS', 'IPADDRESS', 'IP_ADDR', 'IP_ADDRESSES',
        'MGMT_IP', 'MANAGEMENT_IP', 'PRIMARY_IP', 'IP',
    }:
        return True
    if 'IP' in norm and ('ADDRESS' in norm or 'ADDR' in norm):
        return True
    return False


def ip_address_to_ipv4_only(ip_address_str):
    """Keep only IPv4 segments from compound IP_ADDRESS values."""
    if not ip_address_str or not isinstance(ip_address_str, str):
        return ''
    kept = []
    for segment in ip_address_str.split(','):
        segment = segment.strip()
        if not segment:
            continue
        ip_part = segment.split('|', 1)[0].strip() if '|' in segment else segment.strip()
        if not ip_part or ip_part == '/':
            continue
        if ':' in ip_part:
            continue
        if '.' not in ip_part:
            continue
        kept.append(ip_part)
    if not kept:
        return ''
    return '|'.join(kept) + '|'


def ip_search_variants(search_text):
    """Build LIKE patterns for IP search (raw + normalized IPv4-only)."""
    raw = (search_text or '').strip()
    if not raw:
        return []
    variants = {raw, f'%{raw}%'}
    normalized = ip_address_to_ipv4_only(raw)
    if normalized and normalized != raw:
        for part in normalized.split('|'):
            part = part.strip()
            if part:
                variants.add(f'%{part}%')
    return list(variants)


def repair_magicdata_table_links():
    """Fix legacy registrations: external alias stored in db_alias without source_db_alias."""
    fixed = 0
    for tbl in MagicDataTable.objects.all():
        changed = False
        source_alias = (tbl.source_db_alias or '').strip()
        db_alias = (tbl.db_alias or '').strip()
        if source_alias and db_alias != 'magicdata':
            tbl.db_alias = 'magicdata'
            changed = True
        elif not source_alias and db_alias and db_alias not in _BUILTIN_ALIASES:
            if MagicDataDatabaseSource.objects.filter(alias=db_alias).exists():
                tbl.source_db_alias = db_alias
                tbl.db_alias = 'magicdata'
                changed = True
        if changed:
            tbl.save(update_fields=['db_alias', 'source_db_alias'])
            fixed += 1
    return fixed


def tables_for_source_alias(source_alias):
    """All MagicDataTable rows linked to a custom database source."""
    alias = (source_alias or '').strip()
    if not alias:
        return MagicDataTable.objects.none()
    return MagicDataTable.objects.filter(
        Q(source_db_alias=alias) | Q(db_alias=alias),
    ).exclude(
        db_alias='default',
    ).order_by('table_name')


def group_tables_by_source():
    """source_alias -> [MagicDataTable, ...]"""
    repair_magicdata_table_links()
    grouped = {}
    for tbl in MagicDataTable.objects.all().order_by('table_name'):
        alias = (tbl.source_db_alias or '').strip()
        if not alias:
            db_alias = (tbl.db_alias or '').strip()
            if db_alias and db_alias not in _BUILTIN_ALIASES:
                alias = db_alias
        if alias:
            grouped.setdefault(alias, []).append(tbl)
    return grouped


def resolve_registered_table(
    delivery_type_key='',
    table_name_fallback='',
    table_name_contains='',
):
    qs = MagicDataTable.objects.all()
    key = (delivery_type_key or '').strip()
    if key:
        tbl = qs.filter(delivery_type_key=key).order_by('-id').first()
        if tbl:
            return tbl
    fallback = (table_name_fallback or '').strip()
    if fallback:
        tbl = qs.filter(table_name__iexact=fallback).first()
        if tbl:
            return tbl
    contains = (table_name_contains or table_name_fallback or '').strip().lower()
    if contains:
        for tbl in qs.order_by('-id'):
            if contains in tbl.table_name.lower():
                return tbl
    return None


def magicdata_table_sql_ref(
    delivery_type_key='',
    table_name_fallback='',
    table_name_contains='',
):
    """Return (db_alias, schema, table_name) for SQL queries."""
    tbl = resolve_registered_table(
        delivery_type_key=delivery_type_key,
        table_name_fallback=table_name_fallback,
        table_name_contains=table_name_contains,
    )
    if tbl:
        return (
            (tbl.db_alias or 'magicdata').strip() or 'magicdata',
            (tbl.schema_name or 'dbo').strip() or 'dbo',
            tbl.table_name,
        )
    return 'magicdata', 'dbo', table_name_fallback or ''


def ensure_delivery_type_key(table):
    """Auto-set delivery_type_key from table name when empty."""
    if not table or (table.delivery_type_key or '').strip():
        return
    resolved = resolve_delivery_type_key(table.table_name)
    if resolved:
        table.delivery_type_key = resolved
        table.save(update_fields=['delivery_type_key'])
