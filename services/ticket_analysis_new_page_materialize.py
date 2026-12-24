"""
Batch materialized page tables on WF SQL Server (filled after SFTP import + combined views).

Read paths for All Tickets, Workflow list, and QA ticket catalog use these tables
instead of Python join engines at request time.
"""
from __future__ import annotations

import logging
import re
from typing import Any

from django.db import connection
from django.utils import timezone

logger = logging.getLogger(__name__)

MAT_ALL_TICKETS = 'TAN_MAT_ALL_TICKETS'
MAT_WORKFLOW = 'TAN_MAT_WORKFLOW'
MAT_QA = 'TAN_MAT_QA'

VIEW_ALL_QUEUE = 'VW_TAN_ALL_TICKETS_QUEUE'
VIEW_WORKFLOW_ALL = 'VW_TAN_TICKET_WORKFLOW_ALL'


def _require_mssql() -> None:
    if connection.vendor != 'microsoft':
        raise RuntimeError('Page materialization requires SQL Server (WF).')


def _view_exists(name: str) -> bool:
    safe = (name or '').strip()
    if not safe or not re.fullmatch(r'[A-Za-z0-9_]+', safe):
        return False
    with connection.cursor() as cur:
        cur.execute(f"SELECT OBJECT_ID(N'dbo.{safe}', N'V')")
        return cur.fetchone()[0] is not None


def ensure_materialized_tables() -> None:
    _require_mssql()
    ddl = f"""
    IF OBJECT_ID(N'dbo.{MAT_ALL_TICKETS}', N'U') IS NULL
    CREATE TABLE dbo.[{MAT_ALL_TICKETS}] (
        [id] BIGINT IDENTITY(1,1) NOT NULL PRIMARY KEY,
        [batch_id] NVARCHAR(36) NOT NULL,
        [ticket_id] NVARCHAR(128) NOT NULL,
        [process_id] NVARCHAR(256) NULL,
        [title] NVARCHAR(MAX) NULL,
        [manager] NVARCHAR(256) NULL,
        [creator] NVARCHAR(256) NULL,
        [create_date_gregorian] DATETIME2 NULL,
        [create_date_text] NVARCHAR(32) NULL,
        [ticket_type] NVARCHAR(32) NULL,
        [source_table] NVARCHAR(128) NULL,
        [status_bucket] NVARCHAR(32) NULL,
        [current_participant] NVARCHAR(512) NULL,
        [materialized_at] DATETIME2 NOT NULL CONSTRAINT DF_{MAT_ALL_TICKETS}_mat DEFAULT SYSUTCDATETIME()
    );
    IF NOT EXISTS (
        SELECT 1 FROM sys.indexes
        WHERE name = N'IX_{MAT_ALL_TICKETS}_batch_ticket'
          AND object_id = OBJECT_ID(N'dbo.{MAT_ALL_TICKETS}')
    )
    CREATE INDEX [IX_{MAT_ALL_TICKETS}_batch_ticket]
        ON dbo.[{MAT_ALL_TICKETS}] ([batch_id], [ticket_id]);

    IF OBJECT_ID(N'dbo.{MAT_WORKFLOW}', N'U') IS NULL
    CREATE TABLE dbo.[{MAT_WORKFLOW}] (
        [id] BIGINT IDENTITY(1,1) NOT NULL PRIMARY KEY,
        [batch_id] NVARCHAR(36) NOT NULL,
        [ticket_id] NVARCHAR(128) NOT NULL,
        [process_id] NVARCHAR(256) NULL,
        [title] NVARCHAR(MAX) NULL,
        [manager] NVARCHAR(256) NULL,
        [creator] NVARCHAR(256) NULL,
        [create_date_gregorian] DATETIME2 NULL,
        [create_date_text] NVARCHAR(32) NULL,
        [ticket_type] NVARCHAR(32) NULL,
        [source_table] NVARCHAR(128) NULL,
        [status_bucket] NVARCHAR(32) NULL,
        [current_participant] NVARCHAR(512) NULL,
        [materialized_at] DATETIME2 NOT NULL CONSTRAINT DF_{MAT_WORKFLOW}_mat DEFAULT SYSUTCDATETIME()
    );
    IF NOT EXISTS (
        SELECT 1 FROM sys.indexes
        WHERE name = N'IX_{MAT_WORKFLOW}_batch_ticket'
          AND object_id = OBJECT_ID(N'dbo.{MAT_WORKFLOW}')
    )
    CREATE INDEX [IX_{MAT_WORKFLOW}_batch_ticket]
        ON dbo.[{MAT_WORKFLOW}] ([batch_id], [ticket_id]);
    IF NOT EXISTS (
        SELECT 1 FROM sys.indexes
        WHERE name = N'IX_{MAT_WORKFLOW}_batch_status'
          AND object_id = OBJECT_ID(N'dbo.{MAT_WORKFLOW}')
    )
    CREATE INDEX [IX_{MAT_WORKFLOW}_batch_status]
        ON dbo.[{MAT_WORKFLOW}] ([batch_id], [status_bucket], [ticket_type]);

    IF OBJECT_ID(N'dbo.{MAT_QA}', N'U') IS NULL
    CREATE TABLE dbo.[{MAT_QA}] (
        [id] BIGINT IDENTITY(1,1) NOT NULL PRIMARY KEY,
        [batch_id] NVARCHAR(36) NOT NULL,
        [ticket_id] NVARCHAR(128) NOT NULL,
        [process_id] NVARCHAR(256) NULL,
        [title] NVARCHAR(MAX) NULL,
        [manager] NVARCHAR(256) NULL,
        [creator] NVARCHAR(256) NULL,
        [create_date_gregorian] DATETIME2 NULL,
        [ticket_type] NVARCHAR(32) NULL,
        [source_table] NVARCHAR(128) NULL,
        [status_bucket] NVARCHAR(32) NULL,
        [project_name] NVARCHAR(512) NULL,
        [request_type] NVARCHAR(512) NULL,
        [materialized_at] DATETIME2 NOT NULL CONSTRAINT DF_{MAT_QA}_mat DEFAULT SYSUTCDATETIME()
    );
    IF NOT EXISTS (
        SELECT 1 FROM sys.indexes
        WHERE name = N'IX_{MAT_QA}_batch_ticket'
          AND object_id = OBJECT_ID(N'dbo.{MAT_QA}')
    )
    CREATE INDEX [IX_{MAT_QA}_batch_ticket]
        ON dbo.[{MAT_QA}] ([batch_id], [ticket_id]);
    """
    with connection.cursor() as cur:
        cur.execute(ddl)


def _delete_batch_rows(table: str, batch_id: str) -> None:
    with connection.cursor() as cur:
        cur.execute(f'DELETE FROM dbo.[{table}] WHERE [batch_id] = %s', [batch_id])


def _insert_all_tickets_from_view(batch_id: str) -> int:
    if not _view_exists(VIEW_ALL_QUEUE):
        return 0
    sql = f"""
    INSERT INTO dbo.[{MAT_ALL_TICKETS}] (
        [batch_id], [ticket_id], [process_id], [title], [manager], [creator],
        [create_date_gregorian], [create_date_text], [ticket_type],
        [source_table], [status_bucket], [current_participant], [materialized_at]
    )
    SELECT
        %s,
        LTRIM(RTRIM(v.TicketId)),
        LTRIM(RTRIM(v.ProcessId)),
        v.Title,
        v.Manager,
        v.Creator,
        v.CreateDateGregorian,
        v.CreateDateGregorianText,
        v.TicketType,
        v.SourceTable,
        v.StatusBucket,
        v.CurrentParticipant,
        SYSUTCDATETIME()
    FROM dbo.[{VIEW_ALL_QUEUE}] AS v
    WHERE NULLIF(LTRIM(RTRIM(v.TicketId)), N'') IS NOT NULL
    """
    with connection.cursor() as cur:
        cur.execute(sql, [batch_id])
        return cur.rowcount if cur.rowcount is not None and cur.rowcount >= 0 else 0


def _insert_workflow_from_view(batch_id: str) -> int:
    if not _view_exists(VIEW_WORKFLOW_ALL):
        return 0
    sql = f"""
    INSERT INTO dbo.[{MAT_WORKFLOW}] (
        [batch_id], [ticket_id], [process_id], [title], [manager], [creator],
        [create_date_gregorian], [create_date_text], [ticket_type],
        [source_table], [status_bucket], [current_participant], [materialized_at]
    )
    SELECT
        %s,
        LTRIM(RTRIM(v.TicketId)),
        LTRIM(RTRIM(v.ProcessId)),
        v.Title,
        v.Manager,
        v.Creator,
        v.CreateDateGregorian,
        v.CreateDateGregorianText,
        v.TicketType,
        v.SourceTable,
        v.StatusBucket,
        v.CurrentParticipant,
        SYSUTCDATETIME()
    FROM dbo.[{VIEW_WORKFLOW_ALL}] AS v
    WHERE NULLIF(LTRIM(RTRIM(v.TicketId)), N'') IS NOT NULL
    """
    with connection.cursor() as cur:
        cur.execute(sql, [batch_id])
        return cur.rowcount if cur.rowcount is not None and cur.rowcount >= 0 else 0


def _insert_qa_from_workflow_mat(batch_id: str) -> int:
    """QA catalog = workflow materialized row + optional imported project/request."""
    from .models import TicketAnalysisNewImportedTicket

    _delete_batch_rows(MAT_QA, batch_id)
    if not _mat_table_has_batch(MAT_WORKFLOW, batch_id):
        return 0
    sql = f"""
    INSERT INTO dbo.[{MAT_QA}] (
        [batch_id], [ticket_id], [process_id], [title], [manager], [creator],
        [create_date_gregorian], [ticket_type], [source_table], [status_bucket],
        [project_name], [request_type], [materialized_at]
    )
    SELECT
        w.[batch_id], w.[ticket_id], w.[process_id], w.[title], w.[manager], w.[creator],
        w.[create_date_gregorian], w.[ticket_type], w.[source_table], w.[status_bucket],
        CAST(NULL AS NVARCHAR(512)), CAST(NULL AS NVARCHAR(512)), SYSUTCDATETIME()
    FROM dbo.[{MAT_WORKFLOW}] AS w WITH (NOLOCK)
    WHERE w.[batch_id] = %s
    """
    with connection.cursor() as cur:
        cur.execute(sql, [batch_id])
        inserted = cur.rowcount if cur.rowcount is not None and cur.rowcount >= 0 else 0
    imported = {
        t.ticket_id: t
        for t in TicketAnalysisNewImportedTicket.objects.filter(batch_id=batch_id).only(
            'ticket_id', 'project_name', 'request_type',
        )
    }
    if not imported:
        return inserted
    updates = 0
    with connection.cursor() as cur:
        for tid, ticket in imported.items():
            cur.execute(
                f"""
                UPDATE dbo.[{MAT_QA}]
                SET [project_name] = %s, [request_type] = %s
                WHERE [batch_id] = %s AND [ticket_id] = %s
                """,
                [
                    (ticket.project_name or '')[:512],
                    (ticket.request_type or '')[:512],
                    batch_id,
                    tid,
                ],
            )
            updates += cur.rowcount or 0
    return inserted


def _mat_table_has_batch(table: str, batch_id: str) -> bool:
    with connection.cursor() as cur:
        cur.execute(
            f'SELECT TOP (1) 1 FROM dbo.[{table}] WITH (NOLOCK) WHERE [batch_id] = %s',
            [batch_id],
        )
        return cur.fetchone() is not None


def mat_row_counts(batch_id: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for table in (MAT_ALL_TICKETS, MAT_WORKFLOW, MAT_QA):
        with connection.cursor() as cur:
            cur.execute(
                f'SELECT COUNT(*) FROM dbo.[{table}] WITH (NOLOCK) WHERE [batch_id] = %s',
                [batch_id],
            )
            row = cur.fetchone()
            out[table] = int(row[0]) if row else 0
    return out


def _insert_mat_row_from_imported_ticket(
    cur,
    *,
    table: str,
    batch_id: str,
    ticket,
    queue_only: bool,
) -> None:
    if queue_only and not ticket.queue_eligible:
        return
    created = ticket.created_at_source
    created_text = created.strftime('%Y-%m-%d %H:%M') if created else ''
    participant = (ticket.assignee or '')[:512]
    sql = f"""
    INSERT INTO dbo.[{table}] (
        [batch_id], [ticket_id], [process_id], [title], [manager], [creator],
        [create_date_gregorian], [create_date_text], [ticket_type],
        [source_table], [status_bucket], [current_participant], [materialized_at]
    ) VALUES (
        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, SYSUTCDATETIME()
    )
    """
    cur.execute(
        sql,
        [
            batch_id,
            ticket.ticket_id[:128],
            (ticket.process_id or '')[:256],
            ticket.title or '',
            ticket.manager or '',
            ticket.creator or '',
            created,
            created_text,
            ticket.ticket_type or '',
            ticket.source_table or '',
            ticket.status_bucket or 'Running',
            participant,
        ],
    )


def _insert_all_tickets_from_import_batch(batch_id: str) -> int:
    """Fill TAN_MAT_ALL_TICKETS from Django queue_eligible when SQL view returns no rows."""
    from .models import TicketAnalysisNewImportedTicket

    inserted = 0
    with connection.cursor() as cur:
        qs = TicketAnalysisNewImportedTicket.objects.filter(
            batch_id=batch_id,
            queue_eligible=True,
        ).order_by('ticket_id')
        for ticket in qs.iterator(chunk_size=300):
            _insert_mat_row_from_imported_ticket(
                cur,
                table=MAT_ALL_TICKETS,
                batch_id=batch_id,
                ticket=ticket,
                queue_only=True,
            )
            inserted += 1
    return inserted


def refresh_page_materialization_from_import_batch(batch_id: str) -> dict[str, Any]:
    """
    Fill TAN_MAT_* from Django imported tickets (no VW_TAN_* required).
    Use on ops when relational SQL tables / views are not ready yet.
    """
    from .models import TicketAnalysisNewImportedTicket

    batch_id = (batch_id or '').strip()
    if not batch_id:
        return {'ok': False, 'error': 'batch_id required'}
    _require_mssql()
    ensure_materialized_tables()
    _delete_batch_rows(MAT_ALL_TICKETS, batch_id)
    _delete_batch_rows(MAT_WORKFLOW, batch_id)

    all_n = 0
    wf_n = 0
    with connection.cursor() as cur:
        qs = TicketAnalysisNewImportedTicket.objects.filter(batch_id=batch_id).order_by('ticket_id')
        for ticket in qs.iterator(chunk_size=300):
            _insert_mat_row_from_imported_ticket(
                cur,
                table=MAT_WORKFLOW,
                batch_id=batch_id,
                ticket=ticket,
                queue_only=False,
            )
            wf_n += 1
            _insert_mat_row_from_imported_ticket(
                cur,
                table=MAT_ALL_TICKETS,
                batch_id=batch_id,
                ticket=ticket,
                queue_only=True,
            )
            if ticket.queue_eligible:
                all_n += 1

    qa_n = _insert_qa_from_workflow_mat(batch_id)
    result = {
        'ok': True,
        'batch_id': batch_id,
        'source': 'django_import_batch',
        'all_tickets_rows': all_n,
        'workflow_rows': wf_n,
        'qa_rows': qa_n,
        'materialized_at': timezone.now().isoformat(),
    }
    logger.info('TAN ORM page materialization batch=%s counts=%s', batch_id, result)
    return result


def refresh_page_materialization(batch_id: str) -> dict[str, Any]:
    """
    Rebuild batch-scoped page tables from deployed SQL views.
    Call after deploy_combined_views() on successful SFTP import.
    """
    batch_id = (batch_id or '').strip()
    if not batch_id:
        return {'ok': False, 'error': 'batch_id required'}
    _require_mssql()
    ensure_materialized_tables()
    _delete_batch_rows(MAT_ALL_TICKETS, batch_id)
    _delete_batch_rows(MAT_WORKFLOW, batch_id)
    logger.info('TAN materialize: filling All Tickets from %s…', VIEW_ALL_QUEUE)
    all_n = _insert_all_tickets_from_view(batch_id)
    all_tickets_source = 'sql_view'
    if all_n <= 0 and _view_exists(VIEW_ALL_QUEUE):
        from .models import TicketAnalysisNewImportedTicket

        eligible = TicketAnalysisNewImportedTicket.objects.filter(
            batch_id=batch_id,
            queue_eligible=True,
        ).count()
        if eligible > 0:
            all_n = _insert_all_tickets_from_import_batch(batch_id)
            all_tickets_source = 'django_import_fallback'
    logger.info('TAN materialize: filling workflow from %s (slow on large WF)…', VIEW_WORKFLOW_ALL)
    wf_n = _insert_workflow_from_view(batch_id)
    logger.info('TAN materialize: workflow rows=%s; building QA mat…', wf_n)
    qa_n = _insert_qa_from_workflow_mat(batch_id)
    result = {
        'ok': True,
        'batch_id': batch_id,
        'all_tickets_rows': all_n,
        'all_tickets_source': all_tickets_source,
        'workflow_rows': wf_n,
        'qa_rows': qa_n,
        'materialized_at': timezone.now().isoformat(),
    }
    logger.info('TAN page materialization batch=%s counts=%s', batch_id, result)
    return result


def materialized_all_tickets_meta(batch_id: str) -> dict[str, Any]:
    """Latest materialized_at for active batch (All Tickets staleness checks)."""
    if not batch_id or connection.vendor != 'microsoft':
        return {'row_count': 0, 'latest_materialized_at': None}
    if not _mat_table_has_batch(MAT_ALL_TICKETS, batch_id):
        return {'row_count': 0, 'latest_materialized_at': None}
    with connection.cursor() as cur:
        cur.execute(
            f"""
            SELECT COUNT(*), MAX([materialized_at])
            FROM dbo.[{MAT_ALL_TICKETS}] WITH (NOLOCK)
            WHERE [batch_id] = %s
            """,
            [batch_id],
        )
        row = cur.fetchone()
    return {
        'row_count': int(row[0]) if row and row[0] is not None else 0,
        'latest_materialized_at': row[1] if row else None,
    }


def count_materialized_all_tickets(batch_id: str) -> int:
    """Row count for batch in TAN_MAT_ALL_TICKETS (cheap sanity check)."""
    if not batch_id or connection.vendor != 'microsoft':
        return 0
    if not _mat_table_has_batch(MAT_ALL_TICKETS, batch_id):
        return 0
    with connection.cursor() as cur:
        cur.execute(
            f'SELECT COUNT(*) FROM dbo.[{MAT_ALL_TICKETS}] WITH (NOLOCK) WHERE [batch_id] = %s',
            [batch_id],
        )
        row = cur.fetchone()
    return int(row[0]) if row else 0


def all_tickets_queue_live_view_rows(
    *,
    search: str = '',
    limit: int = 5000,
) -> list[dict[str, Any]]:
    """Read ICS-SM-REQUESTANALYZE queue directly from VW_TAN_ALL_TICKETS_QUEUE."""
    if connection.vendor != 'microsoft' or not _view_exists(VIEW_ALL_QUEUE):
        return []
    needle = (search or '').strip()
    params: list[Any] = []
    sql = f"""
    SELECT TOP ({int(limit)})
        LTRIM(RTRIM(v.TicketId)) AS ticket_id,
        LTRIM(RTRIM(v.ProcessId)) AS process_id,
        v.Title AS title,
        v.Manager AS manager,
        v.Creator AS creator,
        v.CreateDateGregorian AS create_date_gregorian,
        v.CreateDateGregorianText AS create_date_text
    FROM dbo.[{VIEW_ALL_QUEUE}] AS v WITH (NOLOCK)
    WHERE NULLIF(LTRIM(RTRIM(v.TicketId)), N'') IS NOT NULL
    """
    if needle:
        sql += ' AND (v.TicketId LIKE %s OR v.Title LIKE %s)'
        like = f'%{needle}%'
        params.extend([like, like])
    sql += ' ORDER BY v.CreateDateGregorian DESC, v.TicketId DESC'
    with connection.cursor() as cur:
        cur.execute(sql, params)
        cols = [c[0] for c in cur.description]
        raw = cur.fetchall()
    return [dict(zip(cols, row)) for row in raw]


def materialized_all_tickets_rows(
    batch_id: str,
    *,
    search: str = '',
    limit: int = 25000,
) -> list[dict[str, Any]]:
    if not batch_id or connection.vendor != 'microsoft':
        return []
    if not _mat_table_has_batch(MAT_ALL_TICKETS, batch_id):
        return []
    needle = (search or '').strip()
    params: list[Any] = [batch_id]
    sql = f"""
    SELECT TOP ({int(limit)})
        [ticket_id], [process_id], [title], [manager], [creator],
        [create_date_gregorian], [create_date_text], [ticket_type]
    FROM dbo.[{MAT_ALL_TICKETS}] WITH (NOLOCK)
    WHERE [batch_id] = %s
    """
    if needle:
        sql += " AND ([ticket_id] LIKE %s OR [title] LIKE %s)"
        like = f'%{needle}%'
        params.extend([like, like])
    sql += ' ORDER BY [create_date_gregorian] DESC, [ticket_id] DESC'
    with connection.cursor() as cur:
        cur.execute(sql, params)
        cols = [c[0] for c in cur.description]
        raw = cur.fetchall()
    return [dict(zip(cols, row)) for row in raw]


def materialized_workflow_rows(
    batch_id: str,
    *,
    search: str = '',
    ticket_types: list[str] | None = None,
    status_buckets: list[str] | None = None,
    limit: int = 15000,
) -> list[dict[str, Any]]:
    if not batch_id or connection.vendor != 'microsoft':
        return []
    if not _mat_table_has_batch(MAT_WORKFLOW, batch_id):
        return []
    clauses = ['[batch_id] = %s']
    params: list[Any] = [batch_id]
    needle = (search or '').strip()
    if needle:
        clauses.append('([ticket_id] LIKE %s OR [title] LIKE %s)')
        like = f'%{needle}%'
        params.extend([like, like])
    if ticket_types:
        placeholders = ','.join(['%s'] * len(ticket_types))
        clauses.append(f'[ticket_type] IN ({placeholders})')
        params.extend([t.upper() for t in ticket_types])
    if status_buckets:
        placeholders = ','.join(['%s'] * len(status_buckets))
        clauses.append(f'[status_bucket] IN ({placeholders})')
        params.extend(status_buckets)
    where = ' AND '.join(clauses)
    sql = f"""
    SELECT TOP ({int(limit)})
        [ticket_id], [process_id], [title], [manager], [creator],
        [create_date_gregorian], [create_date_text], [ticket_type],
        [source_table], [status_bucket], [current_participant]
    FROM dbo.[{MAT_WORKFLOW}] WITH (NOLOCK)
    WHERE {where}
    ORDER BY [create_date_gregorian] DESC, [ticket_id] DESC
    """
    with connection.cursor() as cur:
        cur.execute(sql, params)
        cols = [c[0] for c in cur.description]
        raw = cur.fetchall()
    return [dict(zip(cols, row)) for row in raw]
