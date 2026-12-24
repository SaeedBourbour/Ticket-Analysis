"""Deploy and preview SQL Server views over tan_sftp_* tables."""
from __future__ import annotations

import re

from django.db import connection

from services.data_cleansing.io import assert_readonly_sql
from services.models import TicketAnalysisNewSqlView


def _safe_view_name(name: str) -> str:
    safe = re.sub(r'[^\w]+', '_', (name or '').strip()).strip('_')
    if not safe or not safe[0].isalpha():
        raise ValueError('View name must start with a letter.')
    return safe.upper()


def _assert_not_heavy_dashboard_sql(sql: str) -> None:
    """Refuse preview against definition / full-UNION views that take minutes."""
    checks = (
        (r'\bVW_TAN_ALL_TICKETS\b(?!_LIVE)', 'dbo.VW_TAN_ALL_TICKETS_LIVE or dbo.tan_all_tickets_live'),
        (r'\bVW_TAN_BI_TICKET_STEPS\b(?!_CURRENT)', 'dbo.VW_TAN_BI_TICKET_STEPS_CURRENT'),
        (r'\bVW_TAN_BI_CAPACITY\b(?!_CURRENT)', 'dbo.VW_TAN_BI_CAPACITY_CURRENT'),
    )
    for pattern, replacement in checks:
        if re.search(pattern, sql, re.I):
            raise ValueError(
                f'This query hits a HEAVY view. Use {replacement} instead '
                f'(or dbo.tan_dashboard_sample for ~1000 design rows).'
            )


def preview_sql(sql_body: str, *, limit: int = 200) -> list[dict]:
    sql = (sql_body or '').strip().rstrip(';')
    assert_readonly_sql(sql)
    _assert_not_heavy_dashboard_sql(sql)
    cap = max(1, min(int(limit or 200), 1_000))
    wrapped = f'SELECT TOP ({cap}) * FROM ({sql}) AS _preview'
    with connection.cursor() as cur:
        cur.execute(wrapped)
        cols = [c[0] for c in cur.description]
        rows = cur.fetchall()
    records = []
    for row in rows:
        records.append({cols[i]: row[i] for i in range(len(cols))})
    return records


# Removed from WF until the next reporting list is supplied. A later SQL view
# over tan_sftp_* stays current on its own: it reads the tables, so each
# 5-hour upsert is visible without rebuilding the view.
RETIRED_TAN_REPORTING_VIEWS: tuple[str, ...] = (
    'VW_TAN_ALL_TICKETS_QUEUE',
    'VW_TAN_CDA_TICKET_ANALYSIS',
    'VW_TAN_CSV_DATASOURCE_UNION',
    'VW_TAN_CSV_FORM_VALUES',
    'VW_TAN_CSV_REPORT_JOIN',
    'VW_TAN_CSV_TICKET_MASTER',
    'VW_TAN_CSV_WORKFLOW_STEPS',
    'VW_TAN_DBR_TICKET_ANALYSIS',
    'VW_TAN_DR_TICKET_ANALYSIS',
    'VW_TAN_IGM_TICKET_ANALYSIS',
    'VW_TAN_NR_TICKET_ANALYSIS',
    'VW_TAN_NSI_TICKET_ANALYSIS',
    'VW_TAN_OPS_TICKET_ANALYSIS',
    'VW_TAN_OSR_TICKET_ANALYSIS',
    'VW_TAN_PMP_TICKET_ANALYSIS',
    'VW_TAN_PMR_TICKET_ANALYSIS',
    'VW_TAN_PSR_TICKET_ANALYSIS',
    'VW_TAN_QA_ELIGIBLE',
    'VW_TAN_TICKET_ANALYSIS_STEPS',
    'VW_TAN_TICKET_WORKFLOW_ALL',
    'VW_TAN_VDI_TICKET_ANALYSIS',
    'VW_TAN_VMR_TICKET_ANALYSIS',
    'VW_TAN_ZBX_TICKET_ANALYSIS',
)


def retire_tan_reporting_views() -> list[str]:
    """Drop the retired reporting views so the 5-hour sync cannot recreate them."""
    dropped: list[str] = []
    if connection.vendor == 'microsoft':
        with connection.cursor() as cur:
            for name in RETIRED_TAN_REPORTING_VIEWS:
                if not re.fullmatch(r'[A-Za-z0-9_]+', name):
                    continue
                cur.execute(f'DROP VIEW IF EXISTS dbo.[{name}]')
                dropped.append(name)
    TicketAnalysisNewSqlView.objects.filter(
        db_object_name__in=RETIRED_TAN_REPORTING_VIEWS,
    ).delete()
    return dropped


def deploy_view(
    view: TicketAnalysisNewSqlView,
    *,
    sql_body: str | None = None,
) -> str:
    obj = _safe_view_name(view.db_object_name or view.name)
    if obj in RETIRED_TAN_REPORTING_VIEWS:
        retire_tan_reporting_views()
        return obj
    sql = (sql_body if sql_body is not None else view.sql_body or '').strip().rstrip(';')
    assert_readonly_sql(sql)
    if connection.vendor != 'microsoft':
        raise RuntimeError('SQL views deploy requires SQL Server.')
    ddl = f"CREATE OR ALTER VIEW dbo.[{obj}] AS {sql}"
    with connection.cursor() as cur:
        cur.execute(ddl)
    view.db_object_name = obj
    view.is_published = True
    view.save(update_fields=['db_object_name', 'is_published', 'updated_at'])
    return obj
