"""Excel export builders for application dashboards."""
from __future__ import annotations

import io
from datetime import datetime

from .executive_dashboard_data import (
    apply_filters,
    build_ism_grid_groups,
    load_executive_rows,
    load_ism_rows,
    parse_filter_params,
)
from .ticket_analysis_dashboard import (
    _fv,
    _sk,
    build_dashboard_record_row,
    iter_dashboard_records,
)


def _require_openpyxl():
    try:
        import openpyxl
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter
    except ImportError as exc:
        raise RuntimeError('openpyxl is required. Install with: pip install openpyxl') from exc
    return openpyxl, Alignment, Font, PatternFill, get_column_letter


def make_export_filename(prefix: str) -> str:
    ts = datetime.now().strftime('%Y%m%d_%H%M%S')
    return f'{prefix}_{ts}.xlsx'


def build_workbook_bytes(sheets):
    """
    Build .xlsx bytes from sheet specs.
    Each sheet: {'title': str, 'headers': [str], 'rows': [[values]]}
    """
    openpyxl, Alignment, Font, PatternFill, get_column_letter = _require_openpyxl()

    wb = openpyxl.Workbook()
    wb.remove(wb.active)

    header_fill = PatternFill('solid', fgColor='1E3A5F')
    header_font = Font(bold=True, color='FFFFFF', size=11)

    for sheet_idx, spec in enumerate(sheets):
        title = (spec.get('title') or f'Sheet{sheet_idx + 1}')[:31]
        ws = wb.create_sheet(title=title)
        headers = spec.get('headers') or []
        rows = spec.get('rows') or []

        for col_idx, header in enumerate(headers, start=1):
            cell = ws.cell(row=1, column=col_idx, value=header)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
            width = max(12, min(36, len(str(header)) + 4))
            ws.column_dimensions[get_column_letter(col_idx)].width = width

        for row_idx, row in enumerate(rows, start=2):
            for col_idx, value in enumerate(row, start=1):
                ws.cell(row=row_idx, column=col_idx, value=value)

        if headers:
            ws.freeze_panes = 'A2'
            ws.auto_filter.ref = ws.dimensions

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _rows_from_columns(column_specs, data_rows):
    headers = [label for _key, label in column_specs]
    rows = []
    for item in data_rows:
        if isinstance(item, dict):
            rows.append([item.get(key, '') for key, _label in column_specs])
        else:
            rows.append([getattr(item, key, '') for key, _label in column_specs])
    return headers, rows


TA_DASHBOARD_COLUMNS = [
    ('ticket_id', 'Ticket ID'),
    ('title', 'Ticket Title'),
    ('age', 'Age'),
    ('aging_bucket', 'Aging Bucket'),
    ('ola', 'OLA Breach'),
    ('risk', 'Risk Level'),
    ('pattern', 'Root Cause Pattern'),
    ('root_cause_category', 'Root Cause Category'),
    ('rca_category', 'RCA Category (Tier 1)'),
    ('resolution_category', 'Resolution Category'),
    ('resolution_effectiveness', 'Resolution Effectiveness'),
    ('reoccurrence', 'Reoccurrence'),
    ('aging_owner', 'Aging Owner'),
    ('ticket_type', 'Ticket Type'),
    ('domain_category', 'Domain Category'),
    ('project_name', 'Project Name'),
    ('manager', 'Manager'),
    ('department', 'Department'),
    ('current_processor', 'Current Processor'),
    ('ticket_status', 'Ticket Status'),
    ('create_date', 'Create Date'),
]

CTIO_COLUMNS = [
    ('ticket_id', 'Ticket ID'),
    ('ticket_type_raw', 'Ticket Type'),
    ('request_type', 'Request Type'),
    ('domain_category', 'Infra Domain Category'),
    ('manager', 'Manager'),
    ('project_name', 'Project Name'),
    ('create_date', 'Create Date'),
]

ISM_COLUMNS = [
    ('root_cause_category', 'Root Cause Category'),
    ('root_cause_type', 'Root Cause Type'),
    ('ticket_id', 'Ticket ID'),
    ('ticket_title', 'Ticket Title'),
    ('project_name', 'Project Name'),
    ('age', 'Age'),
    ('domain_category', 'Domain Category'),
    ('manager', 'Manager'),
    ('current_processor', 'Current Processor'),
    ('ticket_type', 'Ticket Type'),
    ('request_type', 'Request Type'),
    ('create_date', 'Create Date'),
]


def _build_ta_dashboard_row(rec):
    from .ticket_analysis_constants import context_field_value
    fv = rec.field_values or {}
    base = build_dashboard_record_row(rec)
    return {
        **base,
        'ticket_type': _fv(rec, _sk('operational_layer', 'context', 'ticket_type')),
        'domain_category': context_field_value(fv, 'infra_domain_category') or _fv(rec, _sk('operational_layer', 'context', 'domain_category')),
        'project_name': _fv(rec, _sk('operational_layer', 'context', 'project_name')),
        'manager': context_field_value(fv, 'originator_manager') or _fv(rec, _sk('operational_layer', 'context', 'manager')),
        'department': context_field_value(fv, 'assigned_team') or _fv(rec, _sk('operational_layer', 'context', 'department')),
        'current_processor': _fv(rec, _sk('operational_layer', 'context', 'current_processor')),
        'ticket_status': _fv(rec, _sk('operational_layer', 'context', 'ticket_status')),
        'create_date': _fv(rec, _sk('operational_layer', 'context', 'create_date')),
    }


def build_ticket_analysis_dashboard_bytes():
    data = [_build_ta_dashboard_row(rec) for rec in iter_dashboard_records()]
    headers, rows = _rows_from_columns(TA_DASHBOARD_COLUMNS, data)
    return build_workbook_bytes([{
        'title': 'Ticket Analysis',
        'headers': headers,
        'rows': rows,
    }])


def build_ctio_dashboard_bytes(params=None):
    rows = load_executive_rows()
    flt = parse_filter_params(params or {})
    filtered = apply_filters(rows, flt)
    headers, data_rows = _rows_from_columns(CTIO_COLUMNS, filtered)
    return build_workbook_bytes([{
        'title': 'CTIO Dashboard',
        'headers': headers,
        'rows': data_rows,
    }])


def _flatten_ism_groups(groups):
    flat = []
    for group in groups or []:
        category = group.get('category_label', '')
        for type_block in group.get('types') or []:
            type_label = type_block.get('type_label', '')
            for row in type_block.get('rows') or []:
                flat.append({
                    'root_cause_category': category,
                    'root_cause_type': type_label,
                    **row,
                })
    return flat


def build_ism_dashboard_bytes(params=None):
    rows = load_ism_rows()
    flt = parse_filter_params(params or {})
    from .executive_dashboard_data import apply_filters as _apply

    filtered = _apply(rows, flt)
    groups = build_ism_grid_groups(filtered)
    flat = _flatten_ism_groups(groups)
    headers, data_rows = _rows_from_columns(ISM_COLUMNS, flat)
    return build_workbook_bytes([{
        'title': 'ISM Tickets',
        'headers': headers,
        'rows': data_rows,
    }])


def build_services_dashboard_bytes(service_code=None):
    from .models import CodeProj
    from .views import generate_project_graph

    projects_qs = CodeProj.objects.filter(
        is_deleted=False,
        deleted_at__isnull=True,
    ).select_related('service', 'subservice', 'microservice', 'created_by').order_by('-created_at')

    project_headers = [
        'Project Code', 'Service', 'Sub Service', 'Micro Service',
        'Service Delivery Code', 'Vendor ID', 'Approve Status', 'Created At', 'Created By',
    ]
    project_rows = []
    for project in projects_qs:
        approve_map = {0: 'Pending', 1: 'Approved', 2: 'Rejected'}
        project_rows.append([
            project.final_code,
            project.service.service_name if project.service else '',
            project.subservice.subservice_name if project.subservice else '',
            project.microservice.microservice_name if project.microservice else '',
            project.service_delivery_code or '',
            project.vendor_id or '',
            approve_map.get(project.approve, str(project.approve)),
            project.created_at.strftime('%Y-%m-%d %H:%M') if project.created_at else '',
            (project.created_by.get_full_name() or project.created_by.username) if project.created_by else '',
        ])

    sheets = [{
        'title': 'Projects',
        'headers': project_headers,
        'rows': project_rows,
    }]

    if service_code:
        try:
            selected = projects_qs.get(final_code=service_code)
        except CodeProj.DoesNotExist:
            selected = None
        if selected:
            graph = generate_project_graph(selected)
            node_headers = ['Node ID', 'Label', 'Group', 'Title']
            node_rows = [
                [
                    node.get('id', ''),
                    node.get('label', ''),
                    node.get('group', ''),
                    node.get('title', ''),
                ]
                for node in graph.get('nodes') or []
            ]
            edge_headers = ['From', 'To', 'Label']
            edge_rows = [
                [
                    edge.get('from', ''),
                    edge.get('to', ''),
                    edge.get('label', '') or edge.get('title', ''),
                ]
                for edge in graph.get('edges') or []
            ]
            sheets.append({
                'title': 'Graph Nodes',
                'headers': node_headers,
                'rows': node_rows,
            })
            sheets.append({
                'title': 'Graph Edges',
                'headers': edge_headers,
                'rows': edge_rows,
            })

    return build_workbook_bytes(sheets)


SERVICE_DELIVERY_ACTIVITY_COLUMNS = [
    ('service_name', 'ServiceName'),
    ('service_code', 'ServiceCode'),
    ('sdm_id', 'SDM-ID'),
    ('ip_address', 'IP_Address'),
    ('data_center', 'DataCenter'),
    ('service_delivery_code', 'servicedelivery Code'),
    ('service_delivery_date', 'Servicedelivery Date'),
    ('department_name', 'DepartmentName'),
    ('delivered_by', 'Delivered by'),
]


def _flatten_trend_drill_nodes(nodes, series, path=None):
    """Flatten drill tree into export rows with user columns."""
    path = path or {}
    rows = []
    for node in nodes or []:
        level = node.get('level') or ''
        label = node.get('label') or ''
        current = dict(path)
        if level:
            current[level] = label
        row = {
            'year': current.get('year', ''),
            'season': current.get('season', ''),
            'month': current.get('month', ''),
            'week': current.get('week', ''),
            'day': current.get('day', ''),
            'granularity': level,
            'period_label': label,
            'total_activity': node.get('total', 0) or 0,
        }
        counts = node.get('counts') or {}
        for s in series or []:
            row[s.get('name') or f"User #{s.get('user_id')}"] = counts.get(str(s.get('user_id')), 0) or 0
        rows.append(row)
        children = node.get('children') or []
        if children:
            rows.extend(_flatten_trend_drill_nodes(children, series, current))
    return rows


def _trend_export_headers(series):
    base = ['Year', 'Season', 'Month', 'Week', 'Day', 'Granularity', 'Period Label', 'Total Activity']
    for s in series or []:
        base.append(s.get('name') or f"User #{s.get('user_id')}")
    return base


def _trend_export_row_dict_to_list(row, series):
    out = [
        row.get('year', ''),
        row.get('season', ''),
        row.get('month', ''),
        row.get('week', ''),
        row.get('day', ''),
        row.get('granularity', ''),
        row.get('period_label', ''),
        row.get('total_activity', 0),
    ]
    for s in series or []:
        key = s.get('name') or f"User #{s.get('user_id')}"
        out.append(row.get(key, 0))
    return out


def build_ticket_analysis_activity_bytes(params=None):
    from .executive_dashboard_data import build_user_activity_trend, parse_filter_params

    flt = parse_filter_params(params or {})
    payload = build_user_activity_trend(flt)
    series = payload.get('series') or []
    flat_rows = _flatten_trend_drill_nodes(payload.get('drill_tree') or [], series)
    headers = _trend_export_headers(series)
    data_rows = [_trend_export_row_dict_to_list(r, series) for r in flat_rows]
    filter_rows = [
        ['Date From', payload.get('date_from', '')],
        ['Date To', payload.get('date_to', '')],
        ['Date Mode', flt.get('date_mode', '')],
        ['Activity Metric', payload.get('metric_label', flt.get('trend_metric', ''))],
        ['Grand Total', payload.get('grand_total', 0)],
    ]
    return build_workbook_bytes([
        {'title': 'Filters', 'headers': ['Setting', 'Value'], 'rows': filter_rows},
        {'title': 'Activity Trend', 'headers': headers, 'rows': data_rows},
    ])


def build_service_delivery_activity_bytes(params=None):
    from .executive_dashboard_data import parse_filter_params
    from .service_delivery_activity_data import build_service_delivery_activity_payload

    params = params or {}
    flt = parse_filter_params(params)
    payload = build_service_delivery_activity_payload(
        service_name=(params.get('service_name') or '').strip(),
        chart_flt=flt,
    )
    rows = payload.get('rows') or []
    headers, data_rows = _rows_from_columns(SERVICE_DELIVERY_ACTIVITY_COLUMNS, rows)
    summary_rows = [
        ['Trend Period Mode', flt.get('date_mode') or 'year'],
        ['Year', flt.get('year') or '—'],
        ['Season', flt.get('season') or '—'],
        ['Month', flt.get('month') or '—'],
        ['Day', flt.get('day') or '—'],
        ['Date From', flt.get('date_from') or '—'],
        ['Date To', flt.get('date_to') or '—'],
        ['Week Filter', '—'],
        ['Month Filter', params.get('trend_month') or flt.get('month') or '—'],
        ['Service Name Filter', params.get('service_name', 'all') or 'all'],
        ['Delivered VMs (filtered)', payload.get('kpi_vms', 0)],
        ['Delivered Services (filtered)', payload.get('kpi_services', 0)],
        ['Row Count', len(rows)],
    ]
    return build_workbook_bytes([
        {'title': 'Summary', 'headers': ['Metric', 'Value'], 'rows': summary_rows},
        {'title': 'Deliveries', 'headers': headers, 'rows': data_rows},
    ])


def build_log_work_activity_bytes(params=None):
    filter_rows = [
        ['Status', 'Dashboard under development'],
        ['Note', 'No filtered data available yet.'],
    ]
    if params:
        try:
            items = params.lists() if hasattr(params, 'lists') else sorted(params.items())
        except Exception:
            items = []
        for key, value in items:
            if isinstance(value, list):
                filter_rows.append([key, ', '.join(str(v) for v in value if v)])
            elif value:
                filter_rows.append([key, value])
    return build_workbook_bytes([
        {'title': 'Log Work Activity', 'headers': ['Field', 'Value'], 'rows': filter_rows},
        {'title': 'Data', 'headers': ['Message'], 'rows': [['No data — coming soon']]},
    ])

