"""Publish the Workflow list's source details after a successful import."""

from contextlib import contextmanager
from uuid import uuid4

from django.db import connection

from .ticket_analysis_new_relational import existing_storage_table
from .ticket_analysis_new_publish_delta import publish_staged_changes
from .ticket_analysis_new_workflow_page import (
    TAN_WORKFLOW_TICKET_TYPES, WORKFLOW_OPTION_COLUMN, _datasource_table,
    _physical_column, _process_table, _qident, _record_table,
)

WORKFLOW_SNAPSHOT = 'tan_workflow_current_live'
SNAPSHOT_COLUMNS = (
    'ORDERID', 'TITLE', 'PROCESSID', 'CREATETIME', 'ENDTIME', 'PROCESSSTATUS',
    'latest_method', 'assignee', 'recorded_at', 'operator', 'creator',
    'manager', 'request_type', 'refreshed_at',
)


@contextmanager
def _workflow_sync_lock():
    # Keep the lock across the publisher's main-connection reset after DDL.
    lock_connection = connection.copy()
    try:
        with lock_connection.cursor() as cursor:
            cursor.execute("""
                SET NOCOUNT ON;
                DECLARE @result int;
                EXEC @result = sys.sp_getapplock
                    @Resource = N'tan_workflow_current_live', @LockMode = N'Exclusive',
                    @LockOwner = N'Session', @LockTimeout = 0;
                SELECT @result;
            """)
            if cursor.fetchone()[0] < 0:
                raise RuntimeError('Could not acquire the Workflow synchronization lock.')
        try:
            yield
        finally:
            with lock_connection.cursor() as cursor:
                cursor.execute("""
                    EXEC sys.sp_releaseapplock
                        @Resource = N'tan_workflow_current_live', @LockOwner = N'Session';
                """)
    finally:
        lock_connection.close()


def refresh_workflow_snapshot():
    with _workflow_sync_lock():
        return _refresh_workflow_snapshot()


def _refresh_workflow_snapshot():
    process = _qident(_process_table())
    records = _qident(_record_table())
    stage_name = f'{WORKFLOW_SNAPSHOT}__bld_{uuid4().hex}'
    stage = f'dbo.{_qident(stage_name)}'
    candidate_name = stage_name + '_candidates'
    candidates = f'dbo.{_qident(candidate_name)}'
    live = f'dbo.{_qident(WORKFLOW_SNAPSHOT)}'
    codes = (*TAN_WORKFLOW_TICKET_TYPES, 'OCP')
    predicates = ' OR '.join(['p.ORDERID LIKE %s'] * len(codes))
    try:
        _build_stage(process, records, stage, candidates, predicates, codes)
        print("Workflow: resolving assigned group names.", flush=True)
        _resolve_group_assignees(stage)
        print("Workflow: resolving request types and preparing the live table.", flush=True)
        count = _prepare_publication(stage, live)
        print(f"Workflow: publishing {count} staged rows.", flush=True)
        publish_staged_changes(
            live_table=WORKFLOW_SNAPSHOT, staging_table=stage_name,
            keys=('ORDERID',), columns=SNAPSHOT_COLUMNS,
        )
        return count
    finally:
        with connection.cursor() as cursor:
            cursor.execute(f'DROP TABLE IF EXISTS {stage}, {candidates}')


def _build_stage(process, records, stage, candidates, predicates, codes):
    with connection.cursor() as cursor:
        for table in (process, records):
            cursor.execute(f'SELECT TOP (1) 1 FROM dbo.{table}')
            if not cursor.fetchone():
                raise RuntimeError(f'Workflow publication skipped because {table} is empty.')
        print("Workflow: selecting the latest process row per ticket.", flush=True)
        cursor.execute(
            f"""
            WITH ranked AS (
                SELECT p.ORDERID, p.TITLE, p.PROCESSID, p.CREATETIME, p.ENDTIME,
                       p.PROCESSSTATUS,
                       ROW_NUMBER() OVER (
                           PARTITION BY UPPER(LTRIM(RTRIM(p.ORDERID)))
                           ORDER BY TRY_CONVERT(datetime2, p.LASTUPDATETIME) DESC,
                                    p.tan_row_id DESC
                       ) AS rn
                FROM dbo.{process} AS p WHERE {predicates}
            )
            SELECT ORDERID, TITLE, PROCESSID, CREATETIME, ENDTIME, PROCESSSTATUS
            INTO {candidates}
            FROM ranked
            WHERE rn = 1 AND LOWER(LTRIM(RTRIM(PROCESSSTATUS))) = N'running'
            """,
            [f'MCI-{code}-%' for code in codes],
        )
        cursor.execute(f"""
            IF EXISTS (
                SELECT 1 FROM sys.columns
                WHERE object_id = OBJECT_ID(%s) AND name = N'PROCESSID'
                  AND max_length BETWEEN 1 AND 900
            )
                CREATE INDEX IX_workflow_candidates_process ON {candidates} (PROCESSID);
        """, [candidates])
        print("Workflow: reading history for the selected processes.", flush=True)
        cursor.execute(
            f"""
            WITH candidate_processes AS (
                SELECT DISTINCT PROCESSID FROM {candidates}
                WHERE PROCESSID IS NOT NULL
            ),
            history AS (
                SELECT r.PROCESSID,
                       CAST(r.ASSIGNTO AS nvarchar(500)) AS ASSIGNTO,
                       CAST(r.OPERATETIME AS nvarchar(64)) AS OPERATETIME,
                       CAST(r.OPERATORNAME AS nvarchar(256)) AS OPERATORNAME,
                       CAST(labels.stage_name AS nvarchar(300)) AS stage_name,
                       CASE WHEN CHARINDEX(N'confirm', LOWER(labels.method_name)) > 0 THEN 1 ELSE 0 END AS is_confirm,
                       ROW_NUMBER() OVER (
                           PARTITION BY r.PROCESSID
                           ORDER BY TRY_CONVERT(datetime2, r.OPERATETIME), r.tan_row_id
                       ) AS step_no,
                       COUNT_BIG(*) OVER (PARTITION BY r.PROCESSID) AS step_count
                FROM dbo.{records} AS r
                INNER JOIN candidate_processes AS p ON p.PROCESSID = r.PROCESSID
                CROSS APPLY (
                    SELECT COALESCE(NULLIF(LTRIM(RTRIM(r.WORKITEMNAME)), N''), LTRIM(RTRIM(r.PERFORMMETHOD)), N'') AS stage_name,
                           COALESCE(LTRIM(RTRIM(r.PERFORMMETHOD)), N'') AS method_name
                ) AS labels
            ),
            record_summary AS (
                SELECT PROCESSID,
                       MAX(CASE WHEN step_no = step_count THEN CAST(stage_name AS nvarchar(300)) END) AS latest_method,
                       MAX(CASE WHEN step_no = step_count THEN is_confirm ELSE 0 END) AS latest_is_confirm,
                       MAX(CASE WHEN step_no = step_count THEN CAST(ASSIGNTO AS nvarchar(500)) END) AS assignee,
                       MAX(CASE WHEN step_no = step_count THEN CAST(OPERATETIME AS nvarchar(64)) END) AS recorded_at,
                       MAX(CASE WHEN step_no = step_count THEN CAST(OPERATORNAME AS nvarchar(256)) END) AS operator,
                       MAX(CASE WHEN step_no = 1 THEN CAST(OPERATORNAME AS nvarchar(256)) END) AS creator,
                       MAX(CASE WHEN step_no = 2 THEN CAST(OPERATORNAME AS nvarchar(256)) END) AS manager
                FROM history
                GROUP BY PROCESSID
            )
            SELECT CAST(UPPER(LTRIM(RTRIM(p.ORDERID))) AS nvarchar(128)) AS ORDERID,
                   CAST(p.TITLE AS nvarchar(500)) AS TITLE, CAST(p.PROCESSID AS nvarchar(256)) AS PROCESSID,
                   CAST(p.CREATETIME AS nvarchar(64)) AS CREATETIME, CAST(p.ENDTIME AS nvarchar(64)) AS ENDTIME,
                   CAST(p.PROCESSSTATUS AS nvarchar(64)) AS PROCESSSTATUS,
                   r.latest_method, r.assignee, r.recorded_at, r.operator, r.creator, r.manager,
                   CAST(NULL AS nvarchar(400)) AS request_type, SYSUTCDATETIME() AS refreshed_at
            INTO {stage}
            FROM {candidates} AS p
            INNER JOIN record_summary AS r ON r.PROCESSID = p.PROCESSID
            WHERE r.latest_is_confirm = 0
              AND LOWER(LTRIM(RTRIM(COALESCE(r.assignee, N'')))) <> N'group:8658;'
            """
        )


def _resolve_group_assignees(stage):
    group_table = existing_storage_table('TBL_UM_GROUP.csv')
    if not group_table:
        return
    with connection.cursor() as cursor:
        cursor.execute(
            f"""UPDATE s SET assignee = g.group_label
                FROM {stage} AS s
                CROSS APPLY (
                    SELECT TRY_CONVERT(bigint, REPLACE(
                        SUBSTRING(LTRIM(s.assignee), 7, 500), N';', N''
                    )) AS group_id
                    WHERE LOWER(LEFT(LTRIM(s.assignee), 6)) = N'group:'
                ) AS assignment
                CROSS APPLY (
                    SELECT TOP (1) labels.group_label
                    FROM dbo.{_qident(group_table)} AS grp
                    CROSS APPLY (
                        SELECT COALESCE(
                            NULLIF(LTRIM(RTRIM(grp.GROUP_NAME)), N''),
                            NULLIF(LTRIM(RTRIM(grp.FULLNAME)), N'')
                        ) AS group_label
                    ) AS labels
                    WHERE TRY_CONVERT(bigint, grp.GROUP_ID) = assignment.group_id
                      AND labels.group_label IS NOT NULL
                    ORDER BY CASE WHEN grp.PROCESSID = s.PROCESSID THEN 0 ELSE 1 END,
                             labels.group_label
                ) AS g"""
        )


def _prepare_publication(stage, live):
    form_table = existing_storage_table('TBL_FORMCONF_OPTIONS.csv')
    with connection.cursor() as cursor:
        if form_table and all(_physical_column(form_table, col) for col in ('_csv_ID', 'OPTIONLABEL')):
            form = _qident(form_table)
            for code in TAN_WORKFLOW_TICKET_TYPES:
                table = _datasource_table(code)
                option = WORKFLOW_OPTION_COLUMN.get(code)
                column = _physical_column(table, option) if option else None
                if not column:
                    continue
                cursor.execute(
                    f"""UPDATE s SET request_type = labels.label
                        FROM {stage} AS s
                        CROSS APPLY (
                            SELECT MIN(NULLIF(NULLIF(LTRIM(RTRIM(f.OPTIONLABEL)), N''), N'None')) AS label
                            FROM dbo.{_qident(table)} AS d
                            JOIN dbo.{form} AS f
                              ON f._csv_ID = LTRIM(RTRIM(CONVERT(nvarchar(80), d.{_qident(column)})))
                            WHERE d.PROCESSID = s.PROCESSID
                        ) AS labels
                        WHERE s.ORDERID LIKE %s OR s.ORDERID LIKE %s""",
                    [f'MCI-{code}-%', 'MCI-OCP-%' if code == 'OPS' else f'MCI-{code}-%'],
                )
        cursor.execute(f'SELECT COUNT_BIG(*) FROM {stage}')
        count = int(cursor.fetchone()[0])
        cursor.execute(
            f"""IF OBJECT_ID(N'{live.replace('[', '').replace(']', '')}', N'U') IS NULL
            BEGIN
                SELECT TOP (0) * INTO {live} FROM {stage};
                CREATE UNIQUE CLUSTERED INDEX IX_tan_workflow_current_ticket ON {live} (ORDERID);
            END"""
        )
    return count
