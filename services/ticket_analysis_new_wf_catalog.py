"""Catalog of WF dbo objects owned by Ticket Analysis New (SFTP path)."""
from __future__ import annotations

from django.db import connection

from .ticket_analysis_new_bi_periods import bi_create_periods, capacity_table_name, capacity_view_name, steps_table_name, steps_view_name

# ---------------------------------------------------------------------------
# Active objects (created / maintained by deploy_tan_sftp_views)
# ---------------------------------------------------------------------------

ACTIVE_LIVE_TABLES: tuple[tuple[str, str], ...] = (
    ('tan_all_tickets_live', 'All Tickets queue — UI reads this (narrow, fast)'),
    ('tan_qa_tickets_live', 'QA catalog by phase-enter time — UI reads this'),
    ('tan_dashboard_sample', '~1000 newest live rows — use for dashboard design'),
)

ACTIVE_VIEWS: tuple[tuple[str, str], ...] = (
    ('VW_TAN_ALL_TICKETS', 'HEAVY definition — NEVER use in dashboards; refill only'),
    ('VW_TAN_ALL_TICKETS_LIVE', 'FAST — All Tickets for SQL / Power BI / dashboards'),
    ('VW_TAN_DASHBOARD_SAMPLE', 'FAST — ~1000-row sample for building dashboards/queries'),
    ('VW_TAN_WORKFLOW_TICKETS', 'Workflow ticket list columns over NF_SYS_PROCESS'),
    ('VW_TAN_QA_TICKETS', 'Fast read view over tan_qa_tickets_live'),
    ('VW_TAN_BI_TICKET_STEPS_CURRENT', 'FAST BI steps — current 2-year period only (use this)'),
    ('VW_TAN_BI_CAPACITY_CURRENT', 'FAST BI capacity — current 2-year period only (use this)'),
    ('VW_TAN_PBI_WORKFLOW_STEPS_CURRENT', 'Power BI report — workflow steps (Jalali titles)'),
    ('VW_TAN_PBI_DELIVERY_CURRENT', 'Power BI report — delivery to Confirmation (1 row/ticket)'),
    ('VW_TAN_PBI_CAPACITY_CURRENT', 'Power BI report — capacity / infra fields'),
    ('VW_TAN_BI_TICKET_STEPS', 'SLOW full UNION of all period tables — avoid in dashboards'),
    ('VW_TAN_BI_CAPACITY', 'SLOW full UNION of all period tables — avoid in dashboards'),
)

DASHBOARD_READ_OBJECTS: tuple[tuple[str, str, str], ...] = (
    ('TABLE', 'tan_dashboard_sample', '~1000 rows for design (preferred while building)'),
    ('VIEW', 'VW_TAN_DASHBOARD_SAMPLE', 'Sample alias'),
    ('TABLE', 'tan_all_tickets_live', 'All Tickets queue (full live set)'),
    ('VIEW', 'VW_TAN_ALL_TICKETS_LIVE', 'All Tickets alias over live table'),
    ('TABLE', 'tan_qa_tickets_live', 'QA catalog'),
    ('VIEW', 'VW_TAN_QA_TICKETS', 'QA alias over live table'),
    ('VIEW', 'VW_TAN_PBI_WORKFLOW_STEPS_CURRENT', 'Power BI — workflow steps (report fields)'),
    ('VIEW', 'VW_TAN_PBI_DELIVERY_CURRENT', 'Power BI — delivery Confirmation metrics'),
    ('VIEW', 'VW_TAN_PBI_CAPACITY_CURRENT', 'Power BI — capacity / infra'),
    ('VIEW', 'VW_TAN_BI_TICKET_STEPS_CURRENT', 'BI ticket steps current period (raw)'),
    ('VIEW', 'VW_TAN_BI_CAPACITY_CURRENT', 'BI capacity current period (raw)'),
)


def bi_period_objects(*, current_only: bool = True) -> list[tuple[str, str, str]]:
    """Return (kind, name, note) for BI period tables/views."""
    pairs = bi_create_periods()
    if current_only and pairs:
        pairs = [pairs[0]]
    out: list[tuple[str, str, str]] = []
    for y0, y1 in pairs:
        label = f'{y0}-{y1}'
        out.append(('TABLE', steps_table_name(y0, y1), f'BI ticket steps materialization {label}'))
        out.append(('VIEW', steps_view_name(y0, y1), f'Thin view over steps table {label}'))
        out.append(('TABLE', capacity_table_name(y0, y1), f'BI capacity materialization {label}'))
        out.append(('VIEW', capacity_view_name(y0, y1), f'Thin view over capacity table {label}'))
    return out


def format_catalog_text(*, include_bi_periods: bool = True, bi_current_only: bool = True) -> str:
    lines = [
        'WF database objects — Ticket Analysis New (SFTP)',
        '=' * 60,
        '',
        'DASHBOARD / POWER BI — USE ONLY THESE (fast)',
        '-' * 40,
    ]
    for kind, name, note in DASHBOARD_READ_OBJECTS:
        lines.append(f'  {kind:5} dbo.{name}')
        lines.append(f'         {note}')
    lines.extend([
        '',
        'LIVE TABLES (materialized, UI hot path)',
        '-' * 40,
    ])
    for name, note in ACTIVE_LIVE_TABLES:
        lines.append(f'  TABLE  dbo.{name}')
        lines.append(f'         {note}')
    lines.extend(['', 'VIEWS (after deploy --fast / --with-bi)', '-' * 40])
    for name, note in ACTIVE_VIEWS:
        # BI base views exist only after --with-bi; still document them.
        lines.append(f'  VIEW   dbo.{name}')
        lines.append(f'         {note}')
    if include_bi_periods:
        lines.extend(['', 'BI PERIOD OBJECTS (created with --with-bi / --bi-full)', '-' * 40])
        for kind, name, note in bi_period_objects(current_only=bi_current_only):
            lines.append(f'  {kind:5} dbo.{name}')
            lines.append(f'         {note}')
        if bi_current_only:
            lines.append('  (showing current period only; --bi-full creates every pair since 2017)')
    lines.extend([
        '',
        'SFTP SOURCE TABLES (filled by Full Sync, not by deploy)',
        '-' * 40,
        '  TABLE  dbo.tan_sftp_NF_SYS_PROCESS',
        '  TABLE  dbo.tan_sftp_NF_SYS_PROCESS_RECORD',
        '  TABLE  dbo.tan_sftp_TBL_DATASTORE',
        '  TABLE  dbo.tan_sftp_TBL_UM_USER / TBL_UM_GROUP / TBL_FORMCONF_OPTIONS',
        '  TABLE  dbo.tan_sftp_TBL_WF*_DATASOURCE  (NR, DR, VMR, PMR, …)',
        '',
    ])
    return '\n'.join(lines)


def list_existing_tan_objects() -> dict[str, list[str]]:
    """Inspect WF for existing TAN live tables / views."""
    if connection.vendor != 'microsoft':
        return {'tables': [], 'views': []}
    with connection.cursor() as cur:
        cur.execute(
            """
            SELECT o.type_desc, o.name
            FROM sys.objects o
            INNER JOIN sys.schemas s ON s.schema_id = o.schema_id
            WHERE s.name = N'dbo'
              AND (
                    o.name LIKE N'tan_all_tickets%'
                 OR o.name LIKE N'tan_qa_tickets%'
                 OR o.name LIKE N'tan_bi_%'
                 OR o.name LIKE N'VW_TAN_%'
              )
              AND o.type IN (N'U', N'V')
            ORDER BY o.type_desc, o.name
            """
        )
        tables: list[str] = []
        views: list[str] = []
        for type_desc, name in cur.fetchall():
            if type_desc == 'USER_TABLE':
                tables.append(str(name))
            else:
                views.append(str(name))
    return {'tables': tables, 'views': views}
