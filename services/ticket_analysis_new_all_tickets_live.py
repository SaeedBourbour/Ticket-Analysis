"""All Tickets queue over the SFTP CSV tables.

Running tickets whose second workflow step (OPERATETIME ascending) is the
manager, and whose current assignee is the ICS-SM-REQUESTANALYZE group.
The SQL view is the definition. The page reads the narrow live table so a
refresh does not recompute the workflow ranking.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime
from typing import Any
from uuid import uuid4

from django.conf import settings
from contextlib import contextmanager

from django.db import DatabaseError, connection, transaction

from .ticket_analysis_lookup import normalize_ticket_id

logger = logging.getLogger(__name__)


def reconnect_default_db() -> None:
    """Drop a poisoned/closed pyodbc session and open a fresh one."""
    from django.db import close_old_connections

    try:
        close_old_connections()
    except Exception:
        pass
    try:
        connection.close()
    except Exception:
        pass
    connection.ensure_connection()


def _reset_mssql_session_after_ddl() -> None:
    """Clear MARS/pyodbc state after DDL like SELECT INTO (avoids error 3997)."""
    try:
        connection.commit()
    except Exception:
        pass
    reconnect_default_db()


def _exec_ddl_autocommit(sql: str) -> None:
    """Run index/view DDL outside Django's implicit transaction (avoids 3998)."""
    if connection.vendor != 'microsoft':
        with connection.cursor() as cur:
            cur.execute(sql)
        return
    reconnect_default_db()
    raw = connection.connection
    prev = bool(getattr(raw, 'autocommit', False))
    raw.autocommit = True
    try:
        cur = raw.cursor()
        try:
            cur.execute(sql)
        finally:
            cur.close()
    finally:
        try:
            raw.autocommit = prev
        except Exception:
            pass


def _swap_staging_into_live_table(
    *,
    live_table: str,
    staging_table: str,
    columns: tuple[str, ...] | None = None,
) -> None:
    """Replace live rows from staging without raw BEGIN TRANSACTION.

    django-mssql + MARS rejects ``BEGIN TRANSACTION`` after SELECT INTO with:
    ProgrammingError 3997 (transaction still active at end of MARS batch).
    After reconnect, swap with autocommit so a closed session cannot abort
    the copy into tan_all_tickets_live.
    """
    _reset_mssql_session_after_ddl()
    if columns:
        col_sql = ', '.join('[' + c.replace(']', ']]') + ']' for c in columns)
        insert_sql = (
            f"INSERT INTO dbo.[{live_table}] ({col_sql}) "
            f"SELECT {col_sql} FROM dbo.[{staging_table}] WITH (NOLOCK)"
        )
    else:
        insert_sql = (
            f"INSERT INTO dbo.[{live_table}] "
            f"SELECT * FROM dbo.[{staging_table}] WITH (NOLOCK)"
        )
    last_exc: Exception | None = None
    for attempt in range(2):
        try:
            _exec_ddl_autocommit(f'DELETE FROM dbo.[{live_table}]')
            _exec_ddl_autocommit(insert_sql)
            _exec_ddl_autocommit(
                f"IF OBJECT_ID(N'dbo.{staging_table}', N'U') IS NOT NULL "
                f"DROP TABLE dbo.[{staging_table}]"
            )
            return
        except Exception as exc:
            last_exc = exc
            logger.warning(
                'All Tickets live swap attempt %s failed: %s',
                attempt + 1,
                exc,
            )
            reconnect_default_db()
    if last_exc:
        raise last_exc

VIEW_NAME = 'VW_TAN_ALL_TICKETS'
LIVE_TABLE = 'tan_all_tickets_live'
PICKUP_LIVE_TABLE = 'tan_pickup_queue_live'
QUEUE_GROUP = 'ics-sm-requestanalyze'

# Legacy allow-list kept as fallback when WF catalog discovery is empty.
DATASOURCE_TABLES: tuple[str, ...] = (
    'tan_sftp_TBL_WFCDA_DATASOURCE',
    'tan_sftp_TBL_WFDBR_DATASOURCE',
    'tan_sftp_TBL_WFIGM_DATASOURCE',
    'tan_sftp_TBL_WFNR_DATASOURCE',
    'tan_sftp_TBL_WFNSI_DATASOURCE',
    'tan_sftp_TBL_WFOPS_DATASOURCE',
    'tan_sftp_TBL_WFOSR_DATASOURCE',
    'tan_sftp_TBL_WFPMP_DATASOURCE',
    'tan_sftp_TBL_WFPMR_DATASOURCE',
    'tan_sftp_TBL_WFPSR_DATASOURCE',
    'tan_sftp_TBL_WFVDI_DATASOURCE',
    'tan_sftp_TBL_WFVMR_DATASOURCE',
    'tan_sftp_TBL_WFZBX_DATASOURCE',
)


def _datasource_tables_for_queue() -> list[str]:
    """Every TBL_WF*_DATASOURCE on WF (AI/DCIM/HDR/… + legacy list)."""
    try:
        from .ticket_analysis_new_descriptions import discover_wf_datasource_tables

        found = discover_wf_datasource_tables()
        if found:
            return found
    except Exception:
        logger.exception('Datasource discovery failed; using static allow-list')
    return _existing_tables(DATASOURCE_TABLES)


def _q(name: str) -> str:
    return '[' + (name or '').replace(']', ']]') + ']'


def _existing_tables(names: tuple[str, ...]) -> list[str]:
    if connection.vendor != 'microsoft':
        return []
    with connection.cursor() as cur:
        cur.execute(
            """
            SELECT t.name
            FROM sys.tables t
            INNER JOIN sys.schemas s ON s.schema_id = t.schema_id
            WHERE s.name = N'dbo' AND t.name IN ({})
            """.format(','.join(['%s'] * len(names))),
            list(names),
        )
        found = {str(row[0]) for row in cur.fetchall()}
    return [name for name in names if name in found]


def _ensure_datasource_process_indexes(tables: list[str]) -> None:
    """Best-effort PROCESSID indexes — never required for the view to compile."""
    if connection.vendor != 'microsoft' or not tables:
        return
    for table in tables:
        if not re.fullmatch(r'[A-Za-z0-9_]+', table):
            continue
        ix = f'IX_{table}_process'
        try:
            _exec_ddl_autocommit(
                f"""
                IF COL_LENGTH(N'dbo.{table}', N'PROCESSID') IS NOT NULL
                   AND NOT EXISTS (
                        SELECT 1 FROM sys.indexes
                        WHERE object_id = OBJECT_ID(N'dbo.{table}')
                          AND name = N'{ix}'
                   )
                BEGIN
                    CREATE NONCLUSTERED INDEX [{ix}]
                        ON dbo.[{table}] ([PROCESSID])
                        WITH (DATA_COMPRESSION = PAGE, ONLINE = OFF);
                END
                """
            )
        except Exception:
            logger.warning('Datasource index skipped for %s', table, exc_info=True)
            reconnect_default_db()


def _ensure_process_hot_indexes() -> None:
    """Indexes that keep All Tickets / Workflow refresh off full table scans."""
    if connection.vendor != 'microsoft':
        return
    statements = (
        """
        IF COL_LENGTH(N'dbo.tan_sftp_NF_SYS_PROCESS', N'PROCESSSTATUS') IS NOT NULL
           AND NOT EXISTS (
                SELECT 1 FROM sys.indexes
                WHERE object_id = OBJECT_ID(N'dbo.tan_sftp_NF_SYS_PROCESS')
                  AND name = N'IX_tan_process_status_order'
           )
        BEGIN
            BEGIN TRY
                CREATE NONCLUSTERED INDEX IX_tan_process_status_order
                    ON dbo.tan_sftp_NF_SYS_PROCESS ([PROCESSSTATUS], [ORDERID])
                    INCLUDE ([PROCESSID], [TITLE], [CREATORID], [CREATETIME], [PARTICIPANT])
                    WITH (DATA_COMPRESSION = PAGE, ONLINE = OFF);
            END TRY
            BEGIN CATCH
            END CATCH
        END
        """,
        """
        IF COL_LENGTH(N'dbo.tan_sftp_NF_SYS_PROCESS_RECORD', N'PROCESSID') IS NOT NULL
           AND NOT EXISTS (
                SELECT 1 FROM sys.indexes
                WHERE object_id = OBJECT_ID(N'dbo.tan_sftp_NF_SYS_PROCESS_RECORD')
                  AND name = N'IX_tan_record_process_operate'
           )
        BEGIN
            BEGIN TRY
                CREATE NONCLUSTERED INDEX IX_tan_record_process_operate
                    ON dbo.tan_sftp_NF_SYS_PROCESS_RECORD ([PROCESSID], [OPERATETIME])
                    INCLUDE ([OPERATORNAME], [ASSIGNTO], [tan_row_id])
                    WITH (DATA_COMPRESSION = PAGE, ONLINE = OFF);
            END TRY
            BEGIN CATCH
            END CATCH
        END
        """,
        """
        IF OBJECT_ID(N'dbo.tan_sftp_TBL_UM_GROUP', N'U') IS NOT NULL
           AND NOT EXISTS (
                SELECT 1 FROM sys.indexes
                WHERE object_id = OBJECT_ID(N'dbo.tan_sftp_TBL_UM_GROUP')
                  AND name = N'IX_tan_um_group_name'
           )
        BEGIN
            BEGIN TRY
                CREATE NONCLUSTERED INDEX IX_tan_um_group_name
                    ON dbo.tan_sftp_TBL_UM_GROUP ([GROUP_NAME])
                    INCLUDE ([PROCESSID], [GROUP_ID], [FULLNAME])
                    WITH (DATA_COMPRESSION = PAGE, ONLINE = OFF);
            END TRY
            BEGIN CATCH
            END CATCH
        END
        """,
        """
        IF OBJECT_ID(N'dbo.tan_sftp_TBL_UM_USER', N'U') IS NOT NULL
           AND COL_LENGTH(N'dbo.tan_sftp_TBL_UM_USER', N'USER_ID') IS NOT NULL
           AND NOT EXISTS (
                SELECT 1 FROM sys.indexes
                WHERE object_id = OBJECT_ID(N'dbo.tan_sftp_TBL_UM_USER')
                  AND name = N'IX_tan_um_user_process_userid'
           )
        BEGIN
            BEGIN TRY
                CREATE NONCLUSTERED INDEX IX_tan_um_user_process_userid
                    ON dbo.tan_sftp_TBL_UM_USER ([PROCESSID], [USER_ID])
                    INCLUDE ([FULLNAME])
                    WITH (DATA_COMPRESSION = PAGE, ONLINE = OFF);
            END TRY
            BEGIN CATCH
            END CATCH
        END
        """,
        """
        IF OBJECT_ID(N'dbo.tan_sftp_NF_SYS_PROCESS', N'U') IS NOT NULL
           AND NOT EXISTS (
                SELECT 1 FROM sys.indexes
                WHERE object_id = OBJECT_ID(N'dbo.tan_sftp_NF_SYS_PROCESS')
                  AND name = N'IX_tan_process_createtime'
           )
        BEGIN
            BEGIN TRY
                CREATE NONCLUSTERED INDEX IX_tan_process_createtime
                    ON dbo.tan_sftp_NF_SYS_PROCESS ([CREATETIME] DESC)
                    INCLUDE ([PROCESSID], [ORDERID], [PROCESSSTATUS])
                    WITH (DATA_COMPRESSION = PAGE, ONLINE = OFF);
            END TRY
            BEGIN CATCH
            END CATCH
        END
        """,
    )
    for sql in statements:
        try:
            _exec_ddl_autocommit(sql)
        except Exception:
            logger.warning('Hot index DDL skipped (non-fatal)', exc_info=True)
            reconnect_default_db()


def _datasource_exists_predicate(tables: list[str]) -> str:
    """Per-row EXISTS (index-friendly) instead of UNION ALL of every datasource."""
    if not tables:
        return '1 = 0'
    parts = [
        (
            f'EXISTS (SELECT 1 FROM dbo.{_q(table)} AS d WITH (NOLOCK) '
            f'WHERE d.PROCESSID = p.PROCESSID)'
        )
        for table in tables
    ]
    return '(\n        ' + '\n     OR '.join(parts) + '\n      )'


def build_vw_tan_all_tickets_sql() -> str:
    sources = _datasource_tables_for_queue()
    ds_pred = _datasource_exists_predicate(sources)
    # Sargable PROCESSSTATUS (exact IN) — keeps IX_tan_process_status_order usable.
    # OPERATETIME sort stays on running processes only (INNER JOIN running).
    return f"""
WITH running AS (
    SELECT
        p.PROCESSID,
        LTRIM(RTRIM(p.ORDERID)) AS ticket_id,
        LTRIM(RTRIM(p.TITLE)) AS title,
        LTRIM(RTRIM(p.CREATORID)) AS creator_id,
        LTRIM(RTRIM(p.CREATETIME)) AS create_time,
        LTRIM(RTRIM(p.PARTICIPANT)) AS participant
    FROM dbo.tan_sftp_NF_SYS_PROCESS AS p WITH (NOLOCK)
    WHERE p.ORDERID LIKE N'MCI-%%'
      AND p.PROCESSSTATUS IN (N'running', N'Running', N'RUNNING')
),
ranked AS (
    SELECT
        r.PROCESSID,
        LTRIM(RTRIM(r.OPERATORNAME)) AS operator_name,
        LTRIM(RTRIM(r.OPERATETIME)) AS operate_time,
        LTRIM(RTRIM(r.ASSIGNTO)) AS assign_to,
        ROW_NUMBER() OVER (
            PARTITION BY r.PROCESSID
            ORDER BY TRY_CONVERT(DATETIME2, NULLIF(LTRIM(RTRIM(r.OPERATETIME)), N'')),
                     r.tan_row_id
        ) AS step_no,
        ROW_NUMBER() OVER (
            PARTITION BY r.PROCESSID
            ORDER BY TRY_CONVERT(DATETIME2, NULLIF(LTRIM(RTRIM(r.OPERATETIME)), N'')) DESC,
                     r.tan_row_id DESC
        ) AS step_rev
    FROM dbo.tan_sftp_NF_SYS_PROCESS_RECORD AS r WITH (NOLOCK)
    INNER JOIN running AS p ON p.PROCESSID = r.PROCESSID
),
queue_group AS (
    SELECT
        g.PROCESSID,
        LTRIM(RTRIM(g.GROUP_ID)) AS group_id
    FROM dbo.tan_sftp_TBL_UM_GROUP AS g WITH (NOLOCK)
    WHERE g.GROUP_NAME IN (N'{QUEUE_GROUP}', N'ICS-SM-REQUESTANALYZE', N'Ics-Sm-RequestAnalyze')
       OR g.FULLNAME IN (N'{QUEUE_GROUP}', N'ICS-SM-REQUESTANALYZE', N'Ics-Sm-RequestAnalyze')
)
SELECT
    p.ticket_id AS [Ticket ID],
    p.PROCESSID AS [Process ID],
    COALESCE(NULLIF(p.title, N''), N'') AS [Title],
    COALESCE(NULLIF(mgr.operator_name, N''), N'') AS [Manager],
    COALESCE(NULLIF(creator.full_name, N''), NULLIF(origin.operator_name, N''), N'') AS [Creator],
    COALESCE(NULLIF(p.create_time, N''), N'') AS [Create Time]
FROM running AS p
INNER JOIN ranked AS mgr
    ON mgr.PROCESSID = p.PROCESSID
   AND mgr.step_no = 2
   AND NULLIF(mgr.operate_time, N'') IS NOT NULL
INNER JOIN ranked AS latest
    ON latest.PROCESSID = p.PROCESSID
   AND latest.step_rev = 1
LEFT JOIN ranked AS origin
    ON origin.PROCESSID = p.PROCESSID
   AND origin.step_no = 1
OUTER APPLY (
    SELECT TOP (1) LTRIM(RTRIM(u.FULLNAME)) AS full_name
    FROM dbo.tan_sftp_TBL_UM_USER AS u WITH (NOLOCK)
    WHERE u.PROCESSID = p.PROCESSID
      AND LTRIM(RTRIM(u.USER_ID)) = p.creator_id
) AS creator
WHERE {ds_pred}
  AND EXISTS (
        SELECT 1
        FROM queue_group AS g
        WHERE g.PROCESSID = p.PROCESSID
          AND (
                LOWER(latest.assign_to) = N'group:' + g.group_id
             OR LOWER(latest.assign_to) = N'group:' + g.group_id + N';'
             OR LOWER(p.participant) = N'group:' + g.group_id
             OR LOWER(p.participant) = N'group:' + g.group_id + N';'
          )
      )
""".strip()


def _pickup_queue_cte() -> str:
    """Source eligibility used only for the Ticket Analysis assignment queue."""
    return """
WITH source_rows AS (
    SELECT p.*, UPPER(LTRIM(RTRIM(p.ORDERID))) AS ticket_id,
           ROW_NUMBER() OVER (
               PARTITION BY UPPER(LTRIM(RTRIM(p.ORDERID)))
               ORDER BY TRY_CONVERT(datetime2, p.LASTUPDATETIME) DESC, p.tan_row_id DESC
           ) AS ticket_rank
    FROM dbo.tan_sftp_NF_SYS_PROCESS AS p
    WHERE UPPER(LTRIM(RTRIM(p.ORDERID))) LIKE N'MCI-%%'
),
running AS (
    SELECT PROCESSID, ticket_id, LTRIM(RTRIM(TITLE)) AS title,
           LTRIM(RTRIM(CREATORID)) AS creator_id,
           LTRIM(RTRIM(CREATETIME)) AS create_time
    FROM source_rows
    CROSS APPLY (SELECT CHARINDEX(N'8658', COALESCE(PARTICIPANT, N'')) AS group_position) AS g
    WHERE ticket_rank = 1
      AND LOWER(LTRIM(RTRIM(PROCESSSTATUS))) = N'running'
      AND g.group_position > 0
      AND PATINDEX(N'%%[0-9]%%', COALESCE(STUFF(PARTICIPANT, g.group_position, 4, N''), N'')
                   COLLATE Latin1_General_100_BIN2) = 0
),
ranked AS (
    SELECT r.PROCESSID, LTRIM(RTRIM(r.OPERATORNAME)) AS operator_name,
           ROW_NUMBER() OVER (
               PARTITION BY r.PROCESSID
               ORDER BY TRY_CONVERT(datetime2, r.OPERATETIME), r.tan_row_id
           ) AS step_no
    FROM dbo.tan_sftp_NF_SYS_PROCESS_RECORD AS r
    WHERE EXISTS (SELECT 1 FROM running AS p WHERE p.PROCESSID = r.PROCESSID)
),
queue_rows AS (
SELECT
    p.ticket_id AS [Ticket ID],
    p.PROCESSID AS [Process ID],
    p.title AS [Title],
    mgr.operator_name AS [Manager],
    COALESCE(NULLIF(creator.full_name, N''), origin.operator_name) AS [Creator],
    p.create_time AS [Create Time]
FROM running AS p
LEFT JOIN ranked AS mgr ON mgr.PROCESSID = p.PROCESSID AND mgr.step_no = 2
LEFT JOIN ranked AS origin ON origin.PROCESSID = p.PROCESSID AND origin.step_no = 1
OUTER APPLY (
    SELECT TOP (1) LTRIM(RTRIM(u.FULLNAME)) AS full_name
    FROM dbo.tan_sftp_TBL_UM_USER AS u
    WHERE u.PROCESSID = p.PROCESSID AND LTRIM(RTRIM(u.USER_ID)) = p.creator_id
    ORDER BY u.FULLNAME
) AS creator
)
""".strip()


# Original server version of the queue definition (reference only).
# def build_vw_tan_all_tickets_sql() -> str:
#     show_all = getattr(settings, 'TAN_SHOW_ALL_RUNNING', False)
#     ds_pred = '1 = 1' if show_all else _datasource_exists_predicate(_datasource_tables_for_queue())
#     process_source = 'dbo.tan_sftp_NF_SYS_PROCESS'
#     ticket_filter = "p.ORDERID LIKE N'MCI-%%'"
#     status_filter = "p.PROCESSSTATUS IN (N'running', N'Running', N'RUNNING')"
#     source_hint = 'WITH (NOLOCK)'
#     if show_all:
#         process_source = """(
#             SELECT *, ROW_NUMBER() OVER (
#                 PARTITION BY UPPER(LTRIM(RTRIM(ORDERID)))
#                 ORDER BY TRY_CONVERT(DATETIME2, LASTUPDATETIME) DESC, tan_row_id DESC
#             ) AS ticket_rank
#             FROM dbo.tan_sftp_NF_SYS_PROCESS
#             WHERE NULLIF(LTRIM(RTRIM(ORDERID)), N'') IS NOT NULL
#         )"""
#         ticket_filter = 'p.ticket_rank = 1'
#         status_filter = "LOWER(LTRIM(RTRIM(p.PROCESSSTATUS))) = N'running'"
#         source_hint = ''
#     manager_join = 'LEFT JOIN' if show_all else 'INNER JOIN'
#     queue_filter = '' if show_all else """
#   AND EXISTS (
#         SELECT 1
#         FROM queue_group AS g
#         WHERE g.PROCESSID = p.PROCESSID
#           AND (
#                 LOWER(latest.assign_to) = N'group:' + g.group_id
#              OR LOWER(latest.assign_to) = N'group:' + g.group_id + N';'
#              OR LOWER(p.participant) = N'group:' + g.group_id
#              OR LOWER(p.participant) = N'group:' + g.group_id + N';'
#           )
#       )
# """
#     # Sargable PROCESSSTATUS (exact IN) — keeps IX_tan_process_status_order usable.
#     # OPERATETIME sort stays on running processes only (INNER JOIN running).
#     return f"""
# WITH running AS (
#     SELECT
#         p.PROCESSID,
#         LTRIM(RTRIM(p.ORDERID)) AS ticket_id,
#         LTRIM(RTRIM(p.TITLE)) AS title,
#         LTRIM(RTRIM(p.CREATORID)) AS creator_id,
#         LTRIM(RTRIM(p.CREATETIME)) AS create_time,
#         LTRIM(RTRIM(p.PARTICIPANT)) AS participant
#     FROM {process_source} AS p {source_hint}
#     WHERE {ticket_filter}
#       AND {status_filter}
# ),
# ranked AS (
#     SELECT
#         r.PROCESSID,
#         LTRIM(RTRIM(r.OPERATORNAME)) AS operator_name,
#         LTRIM(RTRIM(r.OPERATETIME)) AS operate_time,
#         LTRIM(RTRIM(r.ASSIGNTO)) AS assign_to,
#         ROW_NUMBER() OVER (
#             PARTITION BY r.PROCESSID
#             ORDER BY TRY_CONVERT(DATETIME2, NULLIF(LTRIM(RTRIM(r.OPERATETIME)), N'')),
#                      r.tan_row_id
#         ) AS step_no,
#         ROW_NUMBER() OVER (
#             PARTITION BY r.PROCESSID
#             ORDER BY TRY_CONVERT(DATETIME2, NULLIF(LTRIM(RTRIM(r.OPERATETIME)), N'')) DESC,
#                      r.tan_row_id DESC
#         ) AS step_rev
#     FROM dbo.tan_sftp_NF_SYS_PROCESS_RECORD AS r WITH (NOLOCK)
#     INNER JOIN running AS p ON p.PROCESSID = r.PROCESSID
# ),
# queue_group AS (
#     SELECT
#         g.PROCESSID,
#         LTRIM(RTRIM(g.GROUP_ID)) AS group_id
#     FROM dbo.tan_sftp_TBL_UM_GROUP AS g WITH (NOLOCK)
#     WHERE g.GROUP_NAME IN (N'{QUEUE_GROUP}', N'ICS-SM-REQUESTANALYZE', N'Ics-Sm-RequestAnalyze')
#        OR g.FULLNAME IN (N'{QUEUE_GROUP}', N'ICS-SM-REQUESTANALYZE', N'Ics-Sm-RequestAnalyze')
# )
# SELECT
#     p.ticket_id AS [Ticket ID],
#     p.PROCESSID AS [Process ID],
#     COALESCE(NULLIF(p.title, N''), N'') AS [Title],
#     COALESCE(NULLIF(mgr.operator_name, N''), N'') AS [Manager],
#     COALESCE(NULLIF(creator.full_name, N''), NULLIF(origin.operator_name, N''), N'') AS [Creator],
#     COALESCE(NULLIF(p.create_time, N''), N'') AS [Create Time]
# FROM running AS p
# {manager_join} ranked AS mgr
#     ON mgr.PROCESSID = p.PROCESSID
#    AND mgr.step_no = 2
#    AND NULLIF(mgr.operate_time, N'') IS NOT NULL
# {manager_join} ranked AS latest
#     ON latest.PROCESSID = p.PROCESSID
#    AND latest.step_rev = 1
# LEFT JOIN ranked AS origin
#     ON origin.PROCESSID = p.PROCESSID
#    AND origin.step_no = 1
# OUTER APPLY (
#     SELECT TOP (1) LTRIM(RTRIM(u.FULLNAME)) AS full_name
#     FROM dbo.tan_sftp_TBL_UM_USER AS u WITH (NOLOCK)
#     WHERE u.PROCESSID = p.PROCESSID
#       AND LTRIM(RTRIM(u.USER_ID)) = p.creator_id
# ) AS creator
# WHERE {ds_pred}
# {queue_filter}
# """.strip()




def _table_exists(name: str) -> bool:
    with connection.cursor() as cur:
        cur.execute("SELECT OBJECT_ID(%s, N'U')", [f'dbo.{name}'])
        row = cur.fetchone()
    return bool(row and row[0])


def _view_exists(name: str) -> bool:
    with connection.cursor() as cur:
        cur.execute("SELECT OBJECT_ID(%s, N'V')", [f'dbo.{name}'])
        row = cur.fetchone()
    return bool(row and row[0])


def _drop_if_exists(table: str) -> None:
    if not re.fullmatch(r'[A-Za-z0-9_]+', table or ''):
        return
    with connection.cursor() as cur:
        cur.execute(
            f'IF OBJECT_ID(N\'dbo.{table}\', N\'U\') IS NOT NULL DROP TABLE dbo.{_q(table)}'
        )


def _rename_pk_if_present(old_name: str, new_name: str) -> None:
    """Constraint names are DB-scoped; rename after accidental stage→live swaps."""
    if not re.fullmatch(r'[A-Za-z0-9_]+', old_name or ''):
        return
    if not re.fullmatch(r'[A-Za-z0-9_]+', new_name or ''):
        return
    with connection.cursor() as cur:
        cur.execute(
            f"""
            IF EXISTS (
                SELECT 1 FROM sys.key_constraints
                WHERE name = N'{old_name}' AND type = N'PK'
            )
            AND NOT EXISTS (
                SELECT 1 FROM sys.key_constraints
                WHERE name = N'{new_name}' AND type = N'PK'
            )
            BEGIN
                BEGIN TRY
                    EXEC sp_rename N'{old_name}', N'{new_name}', N'OBJECT';
                END TRY
                BEGIN CATCH
                END CATCH
            END
            """
        )


def ensure_all_tickets_live_table(*, table: str = LIVE_TABLE) -> None:
    if connection.vendor != 'microsoft':
        return
    # Leftovers from failed stage/swap deploys.
    _drop_if_exists(f'{table}__stg')
    _drop_if_exists(f'{table}__old')
    _rename_pk_if_present(f'PK_{table}__stg', f'PK_{table}')
    with connection.cursor() as cur:
        cur.execute(
            f"""
            IF OBJECT_ID(N'dbo.{table}', N'U') IS NULL
            CREATE TABLE dbo.{_q(table)} (
                [ticket_id] NVARCHAR(128) NOT NULL,
                [process_id] NVARCHAR(256) NOT NULL,
                [title] NVARCHAR(500) NOT NULL,
                [manager] NVARCHAR(256) NOT NULL,
                [creator] NVARCHAR(256) NOT NULL,
                [create_time] NVARCHAR(64) NOT NULL,
                [description] NVARCHAR(MAX) NULL,
                [refreshed_at] DATETIME2 NOT NULL,
                CONSTRAINT [PK_{table}] PRIMARY KEY CLUSTERED ([ticket_id])
            ) WITH (DATA_COMPRESSION = PAGE)
            """
        )
        cur.execute(
            f"""
            IF OBJECT_ID(N'dbo.{table}', N'U') IS NOT NULL
               AND COL_LENGTH(N'dbo.{table}', N'description') IS NULL
            BEGIN
                ALTER TABLE dbo.{_q(table)} ADD [description] NVARCHAR(MAX) NULL;
            END
            """
        )
        cur.execute(
            f"""
            IF OBJECT_ID(N'dbo.{table}', N'U') IS NOT NULL
               AND NOT EXISTS (
                    SELECT 1 FROM sys.indexes
                    WHERE object_id = OBJECT_ID(N'dbo.{table}')
                      AND name = N'IX_tan_all_live_create'
               )
            BEGIN
                BEGIN TRY
                    CREATE NONCLUSTERED INDEX IX_tan_all_live_create
                        ON dbo.{_q(table)} ([create_time] DESC)
                        INCLUDE ([ticket_id], [process_id], [title], [manager], [creator])
                        WITH (DATA_COMPRESSION = PAGE, ONLINE = OFF);
                END TRY
                BEGIN CATCH
                END CATCH
            END
            """
        )


def deploy_vw_tan_all_tickets() -> str:
    if connection.vendor != 'microsoft':
        raise RuntimeError('All Tickets view requires SQL Server.')
    sources = _datasource_tables_for_queue()
    try:
        _ensure_datasource_process_indexes(sources)
    except Exception:
        logger.warning('Datasource PROCESSID indexes skipped (non-fatal)', exc_info=True)
    try:
        _ensure_process_hot_indexes()
    except Exception:
        # Index DDL must never abort All Tickets deploy/refresh (ops saw 3998).
        logger.warning('All Tickets hot indexes skipped (non-fatal)', exc_info=True)
    ensure_all_tickets_live_table()
    sql = build_vw_tan_all_tickets_sql()
    with connection.cursor() as cur:
        cur.execute(f'CREATE OR ALTER VIEW dbo.{_q(VIEW_NAME)} AS {sql}')
        # Thin read view for SQL clients / Power BI — always hits the live table.
        cur.execute(
            f"""
            CREATE OR ALTER VIEW dbo.[VW_TAN_ALL_TICKETS_LIVE] AS
            SELECT
                [ticket_id] AS [Ticket ID],
                [process_id] AS [Process ID],
                [title] AS [Title],
                [manager] AS [Manager],
                [creator] AS [Creator],
                [create_time] AS [Create Time],
                [description] AS [Description],
                [refreshed_at] AS [Refreshed At]
            FROM dbo.{_q(LIVE_TABLE)} WITH (NOLOCK)
            """
        )
    return VIEW_NAME


def refresh_all_tickets_live(
    *, redeploy_definition: bool = True, pickup_queue: bool = False,
) -> int:
    """Rebuild the narrow queue from the CSV tables.

    Builds into a staging table FIRST, then swaps into live inside a transaction
    so a failed INSERT never leaves tan_all_tickets_live empty.

    UI / Power BI must read tan_all_tickets_live or VW_TAN_ALL_TICKETS_LIVE —
    never the heavy VW_TAN_ALL_TICKETS definition view.
    """
    if connection.vendor != 'microsoft':
        return 0
    table = PICKUP_LIVE_TABLE if pickup_queue else LIVE_TABLE
    stg = f'{table}__bld_{uuid4().hex}'
    logger.info('All Tickets live: deploying definition view %s …', VIEW_NAME)
    if pickup_queue:
        ensure_all_tickets_live_table(table=table)
    elif redeploy_definition:
        deploy_vw_tan_all_tickets()
    else:
        ensure_all_tickets_live_table()

    # Avoid pyodbc cancelling a long SELECT INTO (default timeout can kill ops refresh).
    try:
        raw = connection.connection
        if raw is not None:
            raw.timeout = 0
    except Exception:
        pass

    definition = 'dbo.' + _q(VIEW_NAME) + ' AS v WITH (NOLOCK)'
    cte = ''
    if pickup_queue:
        cte = _pickup_queue_cte()
        definition = 'queue_rows AS v'

    with connection.cursor() as cur:
        try:
            cur.execute('SET LOCK_TIMEOUT 600000')  # 10 minutes wait on locks
        except Exception:
            pass

        logger.info(
            'All Tickets live: materializing FROM %s INTO %s '
            '(heavy query — often 2–15+ min on ops; wait) …',
            VIEW_NAME,
            stg,
        )
        # SELECT INTO keeps previous live rows intact until this finishes.
        # Description comes from tan_ticket_descriptions_live (refreshed separately).
        try:
            from .ticket_analysis_new_descriptions import DESC_LIVE_TABLE
        except ImportError:
            logger.warning(
                'ticket_analysis_new_descriptions missing — '
                'All Tickets live will build without description join'
            )
            DESC_LIVE_TABLE = 'tan_ticket_descriptions_live'

        desc_join = ''
        desc_select = 'CAST(NULL AS NVARCHAR(MAX)) AS [description]'
        if _table_exists(DESC_LIVE_TABLE):
            desc_select = 'CAST(d.[description] AS NVARCHAR(MAX)) AS [description]'
            desc_join = (
                f'LEFT JOIN dbo.{_q(DESC_LIVE_TABLE)} AS d WITH (NOLOCK) '
                f'ON d.[process_id] = LTRIM(RTRIM(v.[Process ID]))'
            )
        cur.execute(
            f"""
            {cte}
            SELECT
                CAST(LEFT(LTRIM(RTRIM(v.[Ticket ID])), 128) AS NVARCHAR(128)) AS [ticket_id],
                CAST(LEFT(LTRIM(RTRIM(v.[Process ID])), 256) AS NVARCHAR(256)) AS [process_id],
                CAST(LEFT(COALESCE(LTRIM(RTRIM(v.[Title])), N''), 500) AS NVARCHAR(500)) AS [title],
                CAST(LEFT(COALESCE(LTRIM(RTRIM(v.[Manager])), N''), 256) AS NVARCHAR(256)) AS [manager],
                CAST(LEFT(COALESCE(LTRIM(RTRIM(v.[Creator])), N''), 256) AS NVARCHAR(256)) AS [creator],
                CAST(LEFT(COALESCE(LTRIM(RTRIM(v.[Create Time])), N''), 64) AS NVARCHAR(64)) AS [create_time],
                {desc_select},
                SYSUTCDATETIME() AS [refreshed_at]
            INTO dbo.{_q(stg)}
            FROM {definition}
            {desc_join}
            WHERE NULLIF(LTRIM(RTRIM(v.[Ticket ID])), N'') IS NOT NULL
            """
        )
        cur.execute(f'SELECT COUNT(*) FROM dbo.{_q(stg)} WITH (NOLOCK)')
        count = int(cur.fetchone()[0])
        logger.info('All Tickets live: staging ready with %s row(s); swapping into live …', count)

    # Swap OUTSIDE the materialize cursor — SELECT INTO is DDL and leaves MARS
    # in a state where raw BEGIN TRANSACTION fails with SQL error 3997.
    ensure_all_tickets_live_table(table=table)
    columns = (
        'ticket_id',
        'process_id',
        'title',
        'manager',
        'creator',
        'create_time',
        'description',
        'refreshed_at',
    )
    if pickup_queue:
        from .ticket_analysis_new_publish_delta import publish_staged_changes

        publish_staged_changes(
            live_table=table, staging_table=stg, keys=('ticket_id',), columns=columns,
        )
    else:
        _swap_staging_into_live_table(
            live_table=table,
            staging_table=stg,
            columns=columns,
        )
    logger.info('All Tickets live queue refreshed: %s row(s)', count)
    return count


def freshness_report() -> dict[str, Any]:
    """Compare live queue currency vs source SFTP process table."""
    out: dict[str, Any] = {
        'live_ready': False,
        'live_rows': 0,
        'live_max_create_time': None,
        'live_refreshed_at': None,
        'src_running_rows': 0,
        'src_running_max_createtime': None,
        'src_any_max_createtime': None,
        'hint': '',
    }
    if connection.vendor != 'microsoft':
        out['hint'] = 'SQL Server required'
        return out
    with connection.cursor() as cur:
        if _table_exists(LIVE_TABLE):
            out['live_ready'] = True
            cur.execute(
                f"""
                SELECT
                    COUNT_BIG(*),
                    MAX([create_time]),
                    MAX([refreshed_at])
                FROM dbo.{_q(LIVE_TABLE)} WITH (NOLOCK)
                """
            )
            row = cur.fetchone() or (0, None, None)
            out['live_rows'] = int(row[0] or 0)
            out['live_max_create_time'] = row[1]
            out['live_refreshed_at'] = row[2]
        if _table_exists('tan_sftp_NF_SYS_PROCESS'):
            cur.execute(
                """
                SELECT
                    COUNT_BIG(*),
                    MAX(CREATETIME)
                FROM dbo.tan_sftp_NF_SYS_PROCESS WITH (NOLOCK)
                WHERE ORDERID LIKE N'MCI-%'
                  AND PROCESSSTATUS IN (N'running', N'Running', N'RUNNING')
                """
            )
            row = cur.fetchone() or (0, None)
            out['src_running_rows'] = int(row[0] or 0)
            out['src_running_max_createtime'] = row[1]
            cur.execute(
                """
                SELECT MAX(CREATETIME)
                FROM dbo.tan_sftp_NF_SYS_PROCESS WITH (NOLOCK)
                WHERE ORDERID LIKE N'MCI-%'
                """
            )
            out['src_any_max_createtime'] = (cur.fetchone() or (None,))[0]
    live_max = str(out.get('live_max_create_time') or '')
    src_max = str(out.get('src_running_max_createtime') or '')
    any_max = str(out.get('src_any_max_createtime') or '')
    if not out['live_ready']:
        out['hint'] = 'tan_all_tickets_live missing — run deploy_tan_sftp_views --fast'
    elif out['live_rows'] == 0:
        out['hint'] = 'Live empty — queue filters or empty SFTP tables'
    elif src_max and live_max and src_max[:10] > live_max[:10]:
        out['hint'] = (
            'Source running tickets are newer than live — run '
            'refresh_tan_dashboard_data (or deploy_tan_sftp_views --fast)'
        )
    elif any_max and live_max and any_max[:10] > live_max[:10] and (
        not src_max or any_max[:10] > src_max[:10]
    ):
        out['hint'] = (
            'Newer tickets exist in NF_SYS_PROCESS but are not running / not in '
            'RequestAnalyze queue — expected for closed tickets. If SFTP dump is stale, '
            'run: python manage.py sync_ticket_analysis_new_sftp --full'
        )
    elif not out.get('live_refreshed_at'):
        out['hint'] = 'Live has no refreshed_at — refresh live table'
    else:
        out['hint'] = (
            'OK for queue freshness vs running source. '
            'If ticket IDs still look like 20261017-*, either no newer running '
            'queue tickets exist, or SFTP CSV dumps stopped updating — sync --full.'
        )
    return out


_LIVE_READY_CACHE: tuple[float, bool] | None = None
_LIVE_READY_TTL = 120.0
DEFAULT_ALL_TICKETS_PAGE_SIZE = 75
MAX_ALL_TICKETS_PAGE_SIZE = 200


def live_table_ready() -> bool:
    import time

    global _LIVE_READY_CACHE
    now = time.time()
    if _LIVE_READY_CACHE and (now - _LIVE_READY_CACHE[0]) < _LIVE_READY_TTL:
        return _LIVE_READY_CACHE[1]
    ready = connection.vendor == 'microsoft' and _table_exists(LIVE_TABLE)
    _LIVE_READY_CACHE = (now, ready)
    return ready


def _as_text(value: Any) -> str:
    """SQL drivers may return nvarchar, datetime, or bytes for the same column."""
    if value is None:
        return ''
    if isinstance(value, datetime):
        return value.strftime('%Y-%m-%d %H:%M:%S')
    if isinstance(value, bytes):
        return value.decode('utf-8', 'replace').strip()
    return str(value).strip()


def _format_times(raw: Any) -> tuple[str, str]:
    from .timezone_utils import format_jalali_datetime

    if isinstance(raw, datetime):
        gregorian = raw.strftime('%Y-%m-%d %H:%M:%S')
        shamsi = format_jalali_datetime(raw) or '—'
        return gregorian, shamsi
    text = _as_text(raw)
    if not text:
        return '—', '—'
    parsed = None
    for fmt in ('%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M'):
        try:
            parsed = datetime.strptime(text[:19], fmt)
            break
        except ValueError:
            continue
    if parsed is None:
        return text, '—'
    gregorian = parsed.strftime('%Y-%m-%d %H:%M:%S')
    shamsi = format_jalali_datetime(parsed) or '—'
    return gregorian, shamsi


def _all_tickets_pending_filter(*, normalize_ids=False):
    from .models import TicketAnalysisNewPickup

    pickup_table = _q(TicketAnalysisNewPickup._meta.db_table)
    match = 'pickup.[ticket_id] = live.[ticket_id]'
    if normalize_ids:
        match = 'UPPER(LTRIM(RTRIM(pickup.[ticket_id]))) = UPPER(live.[ticket_id])'
    return f"""NOT EXISTS (
        SELECT 1 FROM {pickup_table} AS pickup
        WHERE {match}
          AND pickup.[status] IN (%s, %s)
    )""", [TicketAnalysisNewPickup.STATUS_ACTIVE, TicketAnalysisNewPickup.STATUS_WORKFLOW]


class AllTicketsQueueBusy(Exception):
    """The live queue is temporarily locked."""


@contextmanager
def _bounded_queue_read():
    with connection.cursor() as cursor:
        cursor.execute('SELECT @@LOCK_TIMEOUT')
        previous_timeout = int(cursor.fetchone()[0])
        cursor.execute('SET LOCK_TIMEOUT 1500')
        try:
            yield
        except DatabaseError as exc:
            if re.search(r'\b1222\b', str(exc)):
                raise AllTicketsQueueBusy() from exc
            raise
        finally:
            cursor.execute(f'SET LOCK_TIMEOUT {previous_timeout}')


def read_published_running_tickets(ticket_ids: list[str]) -> dict[str, dict[str, Any]]:
    """Read tickets that All Tickets currently publishes.

    The page reads tan_all_tickets_live. tan_pickup_queue_live is a separate
    optional table and is often absent, which made every assign fail with
    "Ticket is no longer eligible for All Tickets."
    """
    if not ticket_ids or connection.vendor != 'microsoft':
        return {}

    rows = {}
    with _bounded_queue_read():
        table = LIVE_TABLE if live_table_ready() else ''
        if not table and _table_exists(PICKUP_LIVE_TABLE):
            table = PICKUP_LIVE_TABLE
        if not table:
            return rows
        with connection.cursor() as cursor:
            for offset in range(0, len(ticket_ids), 500):
                ids = [tid.upper() for tid in ticket_ids[offset:offset + 500]]
                placeholders = ', '.join(['%s'] * len(ids))
                cursor.execute(
                    f"""SELECT [ticket_id], [process_id], [title], [manager], [creator]
                        FROM dbo.{_q(table)}
                        WHERE UPPER([ticket_id]) IN ({placeholders})""",
                    ids,
                )
                for ticket_id, process_id, title, manager, creator in cursor.fetchall():
                    tid = normalize_ticket_id(ticket_id)
                    rows[tid.casefold()] = {
                        'ticket_id': tid, 'process_id': process_id, 'title': title,
                        'manager': manager, 'creator': creator, 'status_bucket': 'Running',
                    }
    return rows


def read_all_tickets_live(
    *,
    search: str = '',
    page: int = 1,
    page_size: int = DEFAULT_ALL_TICKETS_PAGE_SIZE,
    include_assigned: bool = False,
    pickup_queue: bool = False,
    created_bounds: tuple[str, str] = ('', ''),
) -> dict[str, Any] | None:
    """Read the published queue with optional exclusion of assigned tickets."""
    if connection.vendor != 'microsoft':
        return None
    from .ticket_analysis_new_cache import _all_tickets_list_row, _sdm_open_url_for_row
    from .ticket_analysis_new_source import get_ta_new_source_info
    from .ticket_analysis_new_sync import get_sync_status_light

    try:
        page = max(1, int(page or 1))
    except (TypeError, ValueError):
        page = 1
    try:
        page_size = int(page_size or DEFAULT_ALL_TICKETS_PAGE_SIZE)
    except (TypeError, ValueError):
        page_size = DEFAULT_ALL_TICKETS_PAGE_SIZE
    page_size = max(1, min(page_size, MAX_ALL_TICKETS_PAGE_SIZE))
    offset = (page - 1) * page_size

    needle = (search or '').strip()
    clauses = ['1 = 1']
    params: list[Any] = []
    if not include_assigned:
        pending_sql, params = _all_tickets_pending_filter(normalize_ids=pickup_queue)
        clauses.append(pending_sql)
    if needle:
        clauses.append('(CHARINDEX(%s, [ticket_id]) > 0 OR CHARINDEX(%s, [title]) > 0)')
        params.extend([needle, needle])
    start, end = created_bounds
    if start:
        clauses.append('TRY_CONVERT(date, live.[create_time]) >= %s')
        params.append(start)
    if end:
        clauses.append('TRY_CONVERT(date, live.[create_time]) <= %s')
        params.append(end)
    where_sql = ' AND '.join(clauses)
    table = PICKUP_LIVE_TABLE if pickup_queue else LIVE_TABLE
    with _bounded_queue_read():
        if not (_table_exists(table) if pickup_queue else live_table_ready()):
            return None
        with connection.cursor() as cur:
            cur.execute(
                f"""
                SELECT COUNT_BIG(1)
                FROM dbo.{_q(table)} AS live
                WHERE {where_sql}
                """,
                params,
            )
            total = int((cur.fetchone() or [0])[0] or 0)
            cur.execute(
                f"""
                SELECT [ticket_id], [process_id], [title], [manager], [creator], [create_time]
                FROM dbo.{_q(table)} AS live
                WHERE {where_sql}
                ORDER BY [create_time] DESC, [ticket_id] DESC
                OFFSET %s ROWS FETCH NEXT %s ROWS ONLY
                """,
                list(params) + [offset, page_size],
            )
            fetched = cur.fetchall()

    rows: list[dict[str, Any]] = []
    for ticket_id, process_id, title, manager, creator, create_time in fetched:
        tid = normalize_ticket_id(_as_text(ticket_id))
        if not tid:
            continue
        gregorian, shamsi = _format_times(create_time)
        row = _all_tickets_list_row({
            'ticket_id': tid,
            'process_id': _as_text(process_id),
            'title': _as_text(title) or '—',
            'manager': _as_text(manager) or '—',
            'creator': _as_text(creator) or '—',
            'project_name': '',
        })
        row['created_at_display'] = gregorian
        row['created_at_jalali'] = shamsi
        row['sdm_open_url'] = _sdm_open_url_for_row(process_id=row['process_id'], ticket_id=tid)
        rows.append(row)
    source_info = get_ta_new_source_info()
    pages = max(1, (total + page_size - 1) // page_size) if total else 1
    return {
        'rows': rows,
        'total': total,
        'page': page,
        'page_size': page_size,
        'pages': pages,
        'has_next': page < pages,
        'has_prev': page > 1,
        'search': (search or '').strip(),
        'sync': {'skipped': True, 'reason': 'all_tickets_live'},
        'sync_status': get_sync_status_light(),
        'source_db_alias': source_info['source_db_alias'],
        'source_label': source_info['source_label'],
        'catalog_name': source_info['catalog_name'],
        'sdm_db': source_info['catalog_name'],
        'errors': [],
        'from_cache': True,
        'from_all_tickets_live': True,
        'queue_view_name': VIEW_NAME,
    }
