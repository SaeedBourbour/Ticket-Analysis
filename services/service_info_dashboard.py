"""Service Info dashboard — persisted snapshot from ServiceName + Catalog."""
from collections import defaultdict
from pathlib import Path

SERVICE_INFO_XLSX_NAME = 'critical availability systems mci.v4.xlsx'

SERVICE_GROUP_COLUMNS = [
    ('Name', 'service_name'),
    ('Service Availability', 'service_availability'),
    ('ServiceMode', 'service_mode'),
    ('Sevirity', 'severity'),
    ('Dept', 'dept'),
    ('Owner', 'owner'),
    ('Contractor', 'contractor'),
    ('Mode', 'mode'),
]

INFRA_GROUP_COLUMNS = [
    ('Servers PH', 'servers_ph'),
    ('Servers VM', 'servers_vm'),
    ('Cloud', 'cloud'),
]

DOCUMENTS_GROUP_COLUMNS = [
    ('Document', 'documents'),
]

DOCUMENT_TYPE_LABELS = (
    'HLD',
    'LLD',
    'Disaster MNGMNT',
    'Topology',
    'Deployment Diagram',
)

COLUMN_GROUP_CSS = {
    'Service': 'si-service-group',
    'Infra As-Is': 'si-infra-group',
    'Documents': 'si-docs-group',
}

MEDIATOR_PHM_TABLE = 'Mediator_IRM_PHM_ID'
MEDIATOR_VM_TABLE = 'Mediator_IRM_VM_ID'


def service_info_xlsx_path():
    return Path(__file__).resolve().parent / 'data' / 'Services' / SERVICE_INFO_XLSX_NAME


def _document_type_labels(catalog):
    """Return uploaded document type labels for a catalog (e.g. HLD, LLD)."""
    docs = getattr(catalog, 'service_documents', None) if catalog else None
    if not isinstance(docs, dict) or not docs:
        return []
    labels = []
    for doc_type in DOCUMENT_TYPE_LABELS:
        url = docs.get(doc_type)
        if url and str(url).strip():
            labels.append(doc_type)
    # Include other uploaded file keys (media paths) that are not in the fixed list
    known = set(DOCUMENT_TYPE_LABELS)
    for title, url in docs.items():
        title = str(title or '').strip()
        u = str(url or '').strip()
        if not title or title in known or not u:
            continue
        if '/media/' in u or 'catalog_documents' in u or u.startswith('/'):
            labels.append(title)
    return labels


def _yes_no(flag):
    return 'Yes' if flag else 'No'


def _norm(value):
    return (value or '').strip()


def _availability_key(value):
    return _norm(value).lower().replace(' ', '').replace('_', '').replace('-', '/')


def flags_from_availability(availability):
    key = _availability_key(availability)
    is_aa = key in ('active/active', 'activeactive')
    is_as = key == 'standalone'
    return _yes_no(is_aa), _yes_no(is_as)


def flags_from_service_mode(mode_name):
    mode = _norm(mode_name).upper()
    return _yes_no(mode == 'DR'), _yes_no(mode == 'GDR')


def _map_dc_availability_label(availability_name):
    """Map DataCenter&Mode Info Service Availability → A-A / A-S."""
    raw = _norm(availability_name)
    if not raw:
        return None
    key = raw.lower().replace(' ', '').replace('_', '').replace('-', '/')
    if 'standby' in key:
        return 'A-S'
    if key in ('active', 'a/a', 'aa', 'active/active', 'activeactive'):
        return 'A-A'
    if key.startswith('active') and 'passive' not in key and 'standby' not in key:
        return 'A-A'
    return None


def _map_dc_mode_label(mode_name):
    """Map DataCenter&Mode Info ServiceMode → DR / GDR."""
    mode = _norm(mode_name).upper().replace(' ', '').replace('-', '').replace('_', '')
    if mode == 'DR':
        return 'DR'
    if mode == 'GDR':
        return 'GDR'
    return None


def _ordered_unique_labels(labels, preferred_order):
    seen = set()
    out = []
    for label in preferred_order:
        if label in labels and label not in seen:
            seen.add(label)
            out.append(label)
    for label in labels:
        if label and label not in seen:
            seen.add(label)
            out.append(label)
    return out


def _flags_from_dc_assignments(code, dc_by_code=None):
    """
    Build Service Availability (A-A/A-S) and ServiceMode (DR/GDR) labels
    from Service DataCenter&Mode Info rows for this service code.
    """
    rows = _records_for_code(code, dc_by_code or {})
    avail_labels = set()
    mode_labels = set()
    for row in rows:
        avail = getattr(row, 'availability', None)
        avail_name = getattr(avail, 'availability_name', '') if avail else ''
        mapped_avail = _map_dc_availability_label(avail_name)
        if mapped_avail:
            avail_labels.add(mapped_avail)
        mode = getattr(row, 'mode', None)
        mode_name = getattr(mode, 'mode_name', '') if mode else ''
        mapped_mode = _map_dc_mode_label(mode_name)
        if mapped_mode:
            mode_labels.add(mapped_mode)
    avail_list = _ordered_unique_labels(avail_labels, ('A-A', 'A-S'))
    mode_list = _ordered_unique_labels(mode_labels, ('DR', 'GDR'))
    return {
        'availability_labels': avail_list,
        'mode_labels': mode_list,
        'aa': _yes_no('A-A' in avail_labels),
        'as_flag': _yes_no('A-S' in avail_labels),
        'dr': _yes_no('DR' in mode_labels),
        'gdr': _yes_no('GDR' in mode_labels),
    }


def _load_dc_assignments_by_code(codes=None):
    from .models import ServiceDataCenterMode

    qs = ServiceDataCenterMode.objects.filter(is_deleted=False).select_related(
        'availability', 'mode'
    )
    if codes:
        shorts = {str(c).strip()[:9] for c in codes if c}
        qs = qs.filter(service_code__in=list(set(codes) | shorts))
    by_code = defaultdict(list)
    for row in qs.order_by('id'):
        by_code[str(row.service_code or '').strip()].append(row)
    return by_code


def _lookup_service_name(code, name_map):
    code = str(code or '').strip()
    if not code:
        return ''
    if name_map.get(code):
        return name_map[code]
    short = code[:9]
    if name_map.get(short):
        return name_map[short]
    return ''


def compose_name_from_tree(code_proj):
    if not code_proj:
        return ''
    sub = ''
    if getattr(code_proj, 'subservice', None):
        sub = (code_proj.subservice.subservice_name or '').strip()
    micro = ''
    if getattr(code_proj, 'microservice', None):
        micro = (code_proj.microservice.microservice_name or '').strip()
    if not micro:
        return sub
    if micro == sub:
        return sub
    return f"{sub} {micro}".strip()


def resolve_display_name(code, code_proj, name_map):
    return _lookup_service_name(code, name_map) or compose_name_from_tree(code_proj)


def _catalog_for_code(code, catalogs):
    code = str(code or '').strip()
    if code in catalogs:
        return catalogs[code]
    return catalogs.get(code[:9])


def _flags_from_catalog(catalog):
    """Legacy catalog-level flags (fallback when no DataCenter&Mode Info rows)."""
    avail = catalog.service_availability if catalog else ''
    mode_name = ''
    if catalog and catalog.service_mode_id:
        mode_name = getattr(catalog.service_mode, 'mode_name', '') or ''
    aa, as_flag = flags_from_availability(avail)
    dr, gdr = flags_from_service_mode(mode_name)
    return aa, as_flag, dr, gdr


def _join_unique(values):
    out = []
    seen = set()
    for value in values:
        text = _norm(value)
        if not text:
            continue
        key = text.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(text)
    return ', '.join(out)


def _owner_department_name(owner):
    node = getattr(owner, 'department_node', None)
    if node and _norm(getattr(node, 'name', '')):
        return _norm(node.name)
    dept = getattr(owner, 'department', None)
    if dept and _norm(getattr(dept, 'department_name', '')):
        return _norm(dept.department_name)
    return ''


def _records_for_code(code, by_code):
    code = str(code or '').strip()
    return by_code.get(code) or by_code.get(code[:9]) or []


def _owner_snapshot(code, owners_by_code):
    records = _records_for_code(code, owners_by_code)
    dept = _join_unique(_owner_department_name(o) for o in records)
    owner = _join_unique(getattr(o, 'owner_name', '') for o in records)
    return dept, owner


def _contractor_snapshot(code, vendors_by_code):
    records = _records_for_code(code, vendors_by_code)
    return _join_unique(getattr(v, 'project_manager_name', '') for v in records)


def _severity_from_catalog(catalog):
    if not catalog or not getattr(catalog, 'service_priority_id', None):
        return ''
    return _norm(getattr(catalog.service_priority, 'priority_name', ''))


def _load_owners_by_code(codes=None):
    from .models import ServiceOwner

    qs = ServiceOwner.objects.filter(is_deleted=False).select_related(
        'department', 'department_node'
    )
    if codes:
        shorts = {str(c).strip()[:9] for c in codes if c}
        qs = qs.filter(service_code__in=list(set(codes) | shorts))
    by_code = defaultdict(list)
    for owner in qs.order_by('-created_at'):
        by_code[str(owner.service_code or '').strip()].append(owner)
    return by_code


def _load_vendors_by_code(codes=None):
    from .models import ServiceVendor

    qs = ServiceVendor.objects.filter(is_deleted=False)
    if codes:
        shorts = {str(c).strip()[:9] for c in codes if c}
        qs = qs.filter(service_code__in=list(set(codes) | shorts))
    by_code = defaultdict(list)
    for vendor in qs.order_by('-created_at'):
        by_code[str(vendor.service_code or '').strip()].append(vendor)
    return by_code


def _split_ids(text):
    ids = []
    seen = set()
    for part in str(text or '').replace(';', ',').split(','):
        piece = part.strip()
        if not piece:
            continue
        key = piece.lower()
        if key in seen:
            continue
        seen.add(key)
        ids.append(piece)
    return ids


def _count_ids_from_values(values):
    seen = set()
    for value in values:
        for piece in _split_ids(value):
            seen.add(piece.lower())
    return len(seen)


def _lookup_count(code, counts):
    code = str(code or '').strip()
    if not code:
        return 0
    return int(counts.get(code) or counts.get(code[:9]) or 0)


def _load_mediator_id_values(table, codes=None):
    from django.db import connection

    by_code = defaultdict(list)
    try:
        with connection.cursor() as cursor:
            if codes:
                keys = list({str(c).strip() for c in codes if c} | {str(c).strip()[:9] for c in codes if c})
                placeholders = ','.join(['%s'] * len(keys))
                cursor.execute(
                    f"""
                    SELECT [ProjectId], [FieldValue]
                    FROM [dbo].[{table}]
                    WHERE [ProjectId] IN ({placeholders})
                    """,
                    keys,
                )
            else:
                cursor.execute(f"""
                    SELECT [ProjectId], [FieldValue]
                    FROM [dbo].[{table}]
                """)
            for project_id, field_value in cursor.fetchall():
                key = str(project_id or '').strip()
                if key and field_value:
                    by_code[key].append(field_value)
    except Exception:
        return {}
    return {key: _count_ids_from_values(vals) for key, vals in by_code.items()}


def _servers_snapshot(code, code_proj=None, ph_counts=None, vm_counts=None):
    ph = _lookup_count(code, ph_counts or {})
    vm = _lookup_count(code, vm_counts or {})
    if not ph and code_proj:
        ph = _count_ids_from_values([getattr(code_proj, 'irm_phm_id', '')])
    if not vm and code_proj:
        vm = _count_ids_from_values([getattr(code_proj, 'irm_vm_id', '')])
    return str(ph), str(vm), ''


def _row_fields(code, catalog, owners_by_code=None, vendors_by_code=None,
                code_proj=None, ph_counts=None, vm_counts=None, dc_by_code=None):
    if dc_by_code is None:
        dc_by_code = _load_dc_assignments_by_code([code, str(code)[:9]])
    dc_flags = _flags_from_dc_assignments(code, dc_by_code)
    if dc_flags['availability_labels'] or dc_flags['mode_labels']:
        aa, as_flag, dr, gdr = (
            dc_flags['aa'], dc_flags['as_flag'], dc_flags['dr'], dc_flags['gdr']
        )
    else:
        aa, as_flag, dr, gdr = _flags_from_catalog(catalog)
    if owners_by_code is None:
        owners_by_code = _load_owners_by_code([code, str(code)[:9]])
    if vendors_by_code is None:
        vendors_by_code = _load_vendors_by_code([code, str(code)[:9]])
    if ph_counts is None:
        ph_counts = _load_mediator_id_values(MEDIATOR_PHM_TABLE, [code])
    if vm_counts is None:
        vm_counts = _load_mediator_id_values(MEDIATOR_VM_TABLE, [code])
    dept, owner = _owner_snapshot(code, owners_by_code)
    servers_ph, servers_vm, cloud = _servers_snapshot(code, code_proj, ph_counts, vm_counts)
    return {
        'aa': aa,
        'as_flag': as_flag,
        'dr': dr,
        'gdr': gdr,
        'severity': _severity_from_catalog(catalog),
        'dept': dept,
        'owner': owner,
        'contractor': _contractor_snapshot(code, vendors_by_code),
        'mode': '',
        'servers_ph': servers_ph,
        'servers_vm': servers_vm,
        'cloud': cloud,
    }


def upsert_service_info_for_code(final_code, code_proj=None, catalog=None, service_name=None):
    from .models import CodeProj, ServiceCatalog, ServiceInfoRecord, ServiceName

    code = str(final_code or '').strip()
    if not code:
        return None
    if code_proj is None:
        code_proj = (
            CodeProj.objects.filter(pk=code)
            .select_related('subservice', 'microservice')
            .first()
        )
    if code_proj and (code_proj.is_deleted or code_proj.deleted_at):
        ServiceInfoRecord.objects.filter(pk=code).delete()
        return None

    if service_name is None:
        sn = (
            ServiceName.objects.filter(code_project=code).order_by('-id').first()
            or ServiceName.objects.filter(code_project=code[:9]).order_by('-id').first()
        )
        service_name = (sn.service_name if sn else '') or ''
        if not service_name:
            service_name = compose_name_from_tree(code_proj)

    if catalog is None:
        catalog = (
            ServiceCatalog.objects.filter(pk=code, is_deleted=False)
            .select_related('service_mode', 'service_priority')
            .first()
            or ServiceCatalog.objects.filter(pk=code[:9], is_deleted=False)
            .select_related('service_mode', 'service_priority')
            .first()
        )

    fields = _row_fields(code, catalog, code_proj=code_proj)
    obj, _created = ServiceInfoRecord.objects.update_or_create(
        final_code=code,
        defaults={
            'service_name': service_name,
            **fields,
        },
    )
    return obj


def sync_all_service_info():
    from .models import CodeProj, ServiceCatalog, ServiceInfoRecord, ServiceName

    cps = list(
        CodeProj.objects.filter(is_deleted=False, deleted_at__isnull=True)
        .select_related('subservice', 'microservice')
    )
    codes = [str(cp.final_code).strip() for cp in cps if cp.final_code]
    short_codes = list({c[:9] for c in codes})
    lookup_codes = list(set(codes) | set(short_codes))

    name_map = {}
    for sn in ServiceName.objects.filter(code_project__in=lookup_codes).order_by('id'):
        key = str(sn.code_project).strip()
        if sn.service_name:
            name_map[key] = sn.service_name.strip()

    catalogs = {}
    for cat in ServiceCatalog.objects.filter(
        pk__in=lookup_codes, is_deleted=False
    ).select_related('service_mode', 'service_priority'):
        catalogs[str(cat.pk).strip()] = cat

    owners_by_code = _load_owners_by_code()
    vendors_by_code = _load_vendors_by_code()
    ph_counts = _load_mediator_id_values(MEDIATOR_PHM_TABLE)
    vm_counts = _load_mediator_id_values(MEDIATOR_VM_TABLE)
    dc_by_code = _load_dc_assignments_by_code()

    existing = {str(r.pk).strip(): r for r in ServiceInfoRecord.objects.filter(pk__in=codes)}
    to_create = []
    to_update = []
    for cp in cps:
        code = str(cp.final_code).strip()
        cat = _catalog_for_code(code, catalogs)
        fields = _row_fields(
            code, cat, owners_by_code, vendors_by_code,
            code_proj=cp, ph_counts=ph_counts, vm_counts=vm_counts,
            dc_by_code=dc_by_code,
        )
        name = resolve_display_name(code, cp, name_map)
        row = existing.get(code)
        if row is None:
            to_create.append(ServiceInfoRecord(
                final_code=code,
                service_name=name,
                **fields,
            ))
        else:
            row.service_name = name
            for key, value in fields.items():
                setattr(row, key, value)
            to_update.append(row)

    if to_create:
        ServiceInfoRecord.objects.bulk_create(to_create, batch_size=500)
    if to_update:
        ServiceInfoRecord.objects.bulk_update(
            to_update,
            ['service_name'] + list(fields.keys()),
            batch_size=500,
        )
    if codes:
        ServiceInfoRecord.objects.exclude(pk__in=codes).delete()
    else:
        ServiceInfoRecord.objects.all().delete()
    return len(codes)


def load_service_info_workbook():
    """Build the dashboard sheet from the service_info table (synced from the app)."""
    from .models import ServiceInfoRecord

    sync_all_service_info()

    columns = [
        {
            'index': 0,
            'group': '',
            'label': 'Name',
            'full_label': 'Name',
            'css': '',
        }
    ]
    grouped_defs = [
        ('Service', SERVICE_GROUP_COLUMNS[1:]),
        ('Infra As-Is', INFRA_GROUP_COLUMNS),
        ('Documents', DOCUMENTS_GROUP_COLUMNS),
    ]
    for group_name, defs in grouped_defs:
        start = len(columns)
        for offset, (label, _field) in enumerate(defs):
            columns.append({
                'index': start + offset,
                'group': group_name,
                'label': label,
                'full_label': f'{group_name} · {label}',
                'css': COLUMN_GROUP_CSS.get(group_name, ''),
            })
    prev_group = None
    for col in columns:
        group = col.get('group') or ''
        col['group_start'] = bool(group and group != prev_group)
        prev_group = group
    for i, col in enumerate(columns):
        nxt = columns[i + 1] if i + 1 < len(columns) else None
        col['group_end'] = bool(col.get('group') and (not nxt or nxt.get('group') != col.get('group')))

    rows = []
    qs = list(ServiceInfoRecord.objects.all().order_by('service_name', 'final_code'))
    codes = [str(rec.final_code).strip() for rec in qs if rec.final_code]
    short_codes = list({c[:9] for c in codes})
    lookup_codes = list(set(codes) | set(short_codes))

    from .models import ServiceCatalog
    catalogs = {}
    for cat in ServiceCatalog.objects.filter(pk__in=lookup_codes, is_deleted=False):
        catalogs[str(cat.pk).strip()] = cat

    dc_by_code = _load_dc_assignments_by_code(lookup_codes)

    for rec in qs:
        code = str(rec.final_code).strip()
        catalog = catalogs.get(code) or catalogs.get(code[:9])
        doc_types = _document_type_labels(catalog)
        dc_flags = _flags_from_dc_assignments(code, dc_by_code)
        if dc_flags['availability_labels'] or dc_flags['mode_labels']:
            avail_labels = dc_flags['availability_labels']
            mode_labels = dc_flags['mode_labels']
            aa = dc_flags['aa']
            as_flag = dc_flags['as_flag']
            dr = dc_flags['dr']
            gdr = dc_flags['gdr']
        else:
            # Fallback to persisted Yes/No snapshot
            aa = rec.aa or 'No'
            as_flag = rec.as_flag or 'No'
            dr = rec.dr or 'No'
            gdr = rec.gdr or 'No'
            avail_labels = []
            if aa == 'Yes':
                avail_labels.append('A-A')
            if as_flag == 'Yes':
                avail_labels.append('A-S')
            mode_labels = []
            if dr == 'Yes':
                mode_labels.append('DR')
            if gdr == 'Yes':
                mode_labels.append('GDR')
        display_name = (rec.service_name or '').strip()
        values = [
            display_name,
            ', '.join(avail_labels),
            ', '.join(mode_labels),
            rec.severity or '',
            rec.dept or '',
            rec.owner or '',
            rec.contractor or '',
            rec.mode or '',
            rec.servers_ph or '0',
            rec.servers_vm or '0',
            rec.cloud or '',
            ', '.join(doc_types),
        ]
        search = ' '.join(v for v in values if v).lower()
        rows.append({
            'values': values,
            'doc_types': doc_types,
            'availability_labels': avail_labels,
            'mode_labels': mode_labels,
            'search': search,
            'dept': rec.dept or '',
            'severity': rec.severity or '',
            'aa': aa,
            'as_flag': as_flag,
            'dr': dr,
            'gdr': gdr,
            'severity_key': (rec.severity or '').strip().lower(),
        })

    sheet = {
        'name': 'Service Info',
        'columns': columns,
        'rows': rows,
        'data_row_count': len(rows),
        'col_count': len(columns),
        'avail_col_index': 1,
        'mode_col_index': 2,
        'sev_col_index': 3,
        'dept_col_index': 4,
        'doc_col_index': 11,
        'service_colspan': max(0, len(SERVICE_GROUP_COLUMNS) - 1),
        'header_groups': [
            {'label': 'Service', 'span': len(SERVICE_GROUP_COLUMNS) - 1, 'css': 'si-service-group'},
            {'label': 'Infra As-Is', 'span': len(INFRA_GROUP_COLUMNS), 'css': 'si-infra-group'},
            {'label': 'Documents', 'span': len(DOCUMENTS_GROUP_COLUMNS), 'css': 'si-docs-group'},
        ],
        'col_map': {
            'name': 0,
            'service_availability': 1,
            'service_mode': 2,
            'aa': 1,
            'as': 1,
            'dr': 2,
            'gdr': 2,
            'severity': 3,
            'dept': 4,
            'servers_ph': 8,
            'servers_vm': 9,
            'cloud': 10,
            'documents': 11,
        },
    }
    return {
        'file_name': 'Service catalog',
        'error': None,
        'sheets': [sheet],
    }
