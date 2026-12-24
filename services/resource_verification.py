"""Resource Info row identity and Verify stamps for Service Details."""
import hashlib
import json

from django.utils import timezone

from .models import ServiceResourceVerification

RESOURCE_SECTIONS = ('vm', 'phm', 'rack')

# Columns shown in the Service Details Resource Info grids.
DISPLAY_FIELDS = {
    'vm': ('data_center', 'host_name', 'vm_name', 'ip_address'),
    'phm': ('data_center', 'rack_id', 'unit', 'ip_ilo'),
    'rack': ('location', 'rc_rack', 'floor', 'rack_number', 'zone', 'telco_tech'),
}


def normalize_resource_section(section):
    value = (section or '').strip().lower()
    aliases = {
        'vm': 'vm',
        'resource-vm': 'vm',
        'section-resource-vm': 'vm',
        'phm': 'phm',
        'resource-phm': 'phm',
        'section-resource-phm': 'phm',
        'rack': 'rack',
        'resource-rack': 'rack',
        'section-resource-rack': 'rack',
    }
    return aliases.get(value)


def _cell(value):
    if value is None:
        return ''
    if isinstance(value, (list, tuple)):
        return ', '.join(str(item) for item in value).strip()
    return str(value).strip()


def resource_row_snapshot(section, row):
    fields = DISPLAY_FIELDS[section]
    return {name: _cell((row or {}).get(name)) for name in fields}


def resource_row_key(section, row):
    snapshot = resource_row_snapshot(section, row)
    raw = json.dumps(snapshot, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()


def section_rows(section, data):
    payload = data or {}
    if section == 'vm':
        return list(payload.get('vm_table') or [])
    if section == 'phm':
        return list(payload.get('phm_table') or [])
    if section == 'rack':
        return list(payload.get('rack_table') or [])
    return []


def _format_verified_at(value):
    if not value:
        return ''
    return value.strftime('%Y-%m-%d %H:%M')


def attach_resource_verifications(final_code, section, data):
    """Stamp each displayed row with its key and current Verify state."""
    rows = section_rows(section, data)
    keys = []
    for row in rows:
        key = resource_row_key(section, row)
        row['row_key'] = key
        keys.append(key)

    found = {}
    if keys:
        records = (
            ServiceResourceVerification.objects
            .filter(service_code=final_code, section=section, row_key__in=keys)
            .select_related('verified_by')
        )
        for item in records:
            found[item.row_key] = item

    for row in rows:
        item = found.get(row.get('row_key'))
        if item:
            verifier = ''
            if item.verified_by_id:
                verifier = item.verified_by.get_username()
            row['verified'] = True
            row['verified_by'] = verifier
            row['verified_at'] = _format_verified_at(item.verified_at)
        else:
            row['verified'] = False
            row['verified_by'] = ''
            row['verified_at'] = ''
    return data


def apply_resource_verifications(user, final_code, section, rows, row_keys, verified):
    """
    Mark or clear Verify for displayed rows that still exist in the live section data.
    Returns (updated_rows, missing_keys).
    """
    wanted = []
    seen = set()
    for raw in row_keys or []:
        key = str(raw or '').strip().lower()
        if not key or key in seen:
            continue
        seen.add(key)
        wanted.append(key)
    if not wanted:
        return [], []

    live = {}
    for row in rows or []:
        live[resource_row_key(section, row)] = row

    updated = []
    missing = []
    now = timezone.now()
    for key in wanted:
        row = live.get(key)
        if row is None:
            missing.append(key)
            continue
        snapshot = resource_row_snapshot(section, row)
        if verified:
            ServiceResourceVerification.objects.update_or_create(
                service_code=final_code,
                section=section,
                row_key=key,
                defaults={
                    'snapshot': snapshot,
                    'verified_by': user,
                    'verified_at': now,
                },
            )
            updated.append({
                'row_key': key,
                'verified': True,
                'verified_by': user.get_username(),
                'verified_at': _format_verified_at(now),
            })
        else:
            ServiceResourceVerification.objects.filter(
                service_code=final_code,
                section=section,
                row_key=key,
            ).delete()
            updated.append({
                'row_key': key,
                'verified': False,
                'verified_by': '',
                'verified_at': '',
            })
    return updated, missing
