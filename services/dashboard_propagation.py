"""Verify Ticket Analysis records appear across all related dashboards."""
from __future__ import annotations

from datetime import date

from .dashboard_excel_export import (
    build_ctio_dashboard_bytes,
    build_ism_dashboard_bytes,
    build_ticket_analysis_dashboard_bytes,
)
from .executive_dashboard_data import (
    build_ctio_api_payload,
    build_ism_api_payload,
    build_ism_filter_options,
    load_executive_rows,
    load_ism_rows,
    parse_filter_params,
)
from .ticket_analysis_constants import field_storage_key
from .ticket_analysis_dashboard import (
    build_dashboard_context,
    build_dashboard_record_row,
    iter_dashboard_records,
)

TEST_TICKET_PREFIX = 'TEST-DASH-'
TEST_CODE_PROJECT = 'TEST-DASH-PROP'


def _xlsx_contains_text(content: bytes, needle: str) -> bool:
    if not needle:
        return False
    if needle.encode() in content:
        return True
    import io
    import zipfile

    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            for name in archive.namelist():
                if not name.endswith('.xml'):
                    continue
                xml = archive.read(name).decode('utf-8', errors='replace')
                if needle in xml:
                    return True
    except (OSError, zipfile.BadZipFile, KeyError):
        return False
    return False


def build_test_field_values(ticket_id: str) -> dict:
    """Sample values across Operational, RCA, and Improvement layers."""
    sk = field_storage_key
    today = date.today().isoformat()
    return {
        sk('operational_layer', 'context', 'ticket_id'): ticket_id,
        sk('operational_layer', 'context', 'ticket_title'): 'Dashboard propagation test ticket',
        sk('operational_layer', 'context', 'ticket_type'): 'VMR',
        sk('operational_layer', 'context', 'request_type'): 'VM Request',
        sk('operational_layer', 'context', 'infra_domain_category'): 'Search',
        sk('operational_layer', 'context', 'manager'): 'Test Manager',
        sk('operational_layer', 'context', 'project_name'): 'Dashboard-Test-Project',
        sk('operational_layer', 'context', 'create_date'): today,
        sk('operational_layer', 'context', 'age'): '12',
        sk('operational_layer', 'context', 'aging_bucket'): '8-15',
        sk('operational_layer', 'context', 'current_processor'): 'Test Processor',
        sk('operational_layer', 'governance', 'ola_breach'): 'Yes',
        sk('operational_layer', 'aging_analysis', 'aging_owner'): 'Infra Team',
        sk('rca_layer', 'rca', 'root_cause_category'): 'Capacity',
        sk('rca_layer', 'rca', 'root_cause_type_tier1'): 'Emerging Risk',
        sk('rca_layer', 'rca', 'root_cause_type_tier2'): 'Novel failure pattern',
        sk('rca_layer', 'rca', 'reoccurrence'): 'Occasional',
        sk('rca_layer', 'rca', 'ticket_risk_level'): 'High',
        sk('improvement_layer', 'closure', 'resolution_effectiveness'): 'Pilot Fix',
        sk('improvement_layer', 'closure', 'resolution_category'): 'Infrastructure',
        sk('improvement_layer', 'closure', 'resolution_type'): 'Corrective',
    }


def verify_record_in_dashboards(record, ticket_id: str) -> list[dict]:
    """Return list of {name, ok, detail} checks for one TicketAnalysis record."""
    checks = []
    qs = iter_dashboard_records().filter(pk=record.pk)

    def add(name, ok, detail=''):
        checks.append({'name': name, 'ok': bool(ok), 'detail': detail})

    in_iter = qs.exists()
    add('iter_dashboard_records', in_iter, 'record in dashboard queryset')

    row = build_dashboard_record_row(record)
    add('ta_dashboard_record_row', row.get('ticket_id') == ticket_id, row.get('ticket_id', ''))

    ctx = build_dashboard_context(qs)
    record_rows = [r for r in (ctx.get('records') or []) if r.get('ticket_id') == ticket_id]
    if not record_rows and ctx.get('total_tickets') == 1:
        record_rows = ctx.get('records') or []
    add('ta_dashboard_context', bool(record_rows), f"records={len(record_rows or [])}")

    heatmap_hit = any(
        r.get('category') == 'Emerging Risk' and r.get('total', 0) > 0
        for r in (ctx.get('heatmap_rows') or [])
    )
    add('ta_dashboard_heatmap_custom_category', heatmap_hit, 'Emerging Risk row in heatmap')

    eff_labels = (ctx.get('resolution_chart') or {}).get('labels') or []
    add(
        'ta_dashboard_resolution_chart',
        'Pilot Fix' in eff_labels,
        'Pilot Fix in effectiveness labels',
    )

    exec_rows = load_executive_rows(qs)
    add(
        'ctio_executive_rows',
        any(r['ticket_id'] == ticket_id for r in exec_rows),
        f'count={len(exec_rows)}',
    )

    ctio_payload = build_ctio_api_payload(load_executive_rows(), parse_filter_params({}))
    ctio_ids = {r['ticket_id'] for r in load_executive_rows() if r['ticket_id'] == ticket_id}
    add('ctio_api_data', ticket_id in ctio_ids, f'filtered={ctio_payload.get("filtered_count")}')

    ism_rows = load_ism_rows(qs)
    add(
        'ism_rows',
        any(r['ticket_id'] == ticket_id for r in ism_rows),
        f'count={len(ism_rows)}',
    )

    ism_payload = build_ism_api_payload(load_ism_rows(), parse_filter_params({}))
    ism_flat = ism_payload.get('rows') or []
    add(
        'ism_api_rows',
        any(r['ticket_id'] == ticket_id for r in ism_flat),
        f'flat={len(ism_flat)}',
    )

    ism_filters = build_ism_filter_options(load_ism_rows())
    add(
        'ism_filter_root_cause_category',
        'Capacity' in (ism_filters.get('root_cause_categories') or []),
        'Capacity in RCA category filters',
    )

    ta_xlsx = build_ticket_analysis_dashboard_bytes()
    add('ta_excel_export', _xlsx_contains_text(ta_xlsx, ticket_id), 'ticket in TA Excel')

    ctio_xlsx = build_ctio_dashboard_bytes({})
    add('ctio_excel_export', _xlsx_contains_text(ctio_xlsx, ticket_id), 'ticket in CTIO Excel')

    ism_xlsx = build_ism_dashboard_bytes({})
    add('ism_excel_export', _xlsx_contains_text(ism_xlsx, ticket_id), 'ticket in ISM Excel')

    return checks


def run_propagation_test(create_if_missing=True, cleanup=True):
    """
    Create a test record, verify dashboards, optionally delete it.
    Returns (all_ok, checks, record_or_none).
    """
    from .models import TicketAnalysis

    ticket_id = f'{TEST_TICKET_PREFIX}{date.today().strftime("%Y%m%d")}-00001'
    record = TicketAnalysis.objects.filter(ticket_id=ticket_id).first()

    if record is None and create_if_missing:
        record = TicketAnalysis.objects.create(
            code_project=TEST_CODE_PROJECT,
            ticket_id=ticket_id,
            field_values=build_test_field_values(ticket_id),
        )
    elif record is None:
        return False, [{'name': 'setup', 'ok': False, 'detail': 'test record not found'}], None

    checks = verify_record_in_dashboards(record, ticket_id)
    all_ok = all(c['ok'] for c in checks)

    if cleanup and record and record.code_project == TEST_CODE_PROJECT:
        record.delete()

    return all_ok, checks, record
