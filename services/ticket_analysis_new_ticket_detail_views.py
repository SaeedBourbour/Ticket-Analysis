"""
Fast ticket detail views for ALL ticket types.

Materialized dims (rebuilt on deploy):
  dbo.tan_dim_wf_step          — step/workitem id → label
  dbo.tan_dim_um_user          — USER_ID → USERNAME / FULLNAME
  dbo.tan_dim_um_group         — GROUP_ID → GROUP_NAME
  dbo.tan_ticket_basic_map     — one row per ticket (type, title, request, project, …)

Views:
  dbo.VW_tan_Ticket_BasicInfo
  dbo.VW_tan_Ticket_Workflow
  dbo.VW_tan_Ticket_Records
  dbo.VW_tan_VMR_Ticket_*      — thin wrappers (TicketType = VMR) for compatibility
"""
from __future__ import annotations

import logging
import re
import time
from typing import Any, Callable

from django.db import connection

from services.ticket_analysis_new_combined_sql import (
    _qident,
    _sql_table,
    discover_existing_tan_sftp_tables,
)
from services.ticket_analysis_new_datasource_registry import (
    datasource_specs_for_deploy,
    get_type_source_spec,
)
from services.ticket_analysis_new_relational import (
    dbo_table_column_map,
    existing_storage_table,
    resolve_sql_column_names,
)
from services.ticket_analysis_new_ticket_type_catalog import (
    FIXED_REQUEST_TYPE,
    NR_DEFAULT_POLICY_COLUMN,
    TICKET_TYPE_META,
    WORKFLOW_OPTION_COLUMN,
    canonicalize_request_type,
)

logger = logging.getLogger(__name__)

BASIC_VIEW = 'VW_tan_Ticket_BasicInfo'
WORKFLOW_VIEW = 'VW_tan_Ticket_Workflow'
RECORDS_VIEW = 'VW_tan_Ticket_Records'

DIM_STEP = 'tan_dim_wf_step'
DIM_USER = 'tan_dim_um_user'
DIM_GROUP = 'tan_dim_um_group'
BASIC_MAP = 'tan_ticket_basic_map'

# Seed labels for known workitem ids (forced over transition inference).
_STEP_SEEDS: dict[str, str] = {
    # VMR
    '5092820': 'Create VMR',
    '5092840': 'Manager Approve VMR',
    '5092950': 'Analyze VMR',
    '5092970': 'Analyze VMR Two',
    '5093010': 'Security Check VMR',
    '5118970': 'Technical Inquiry',
    '5096240': 'Confirm VMR',
    # OCP / OpenShift (ticket id MCI-OCP-*, datasource WFOPS)
    '5362100': 'Create OCP',
    '5362960': 'Manager Approve OCP',
    '5362980': 'Service Analyze OCP',
    '5363000': 'Security Check OCP',
    '5363020': 'Analyze and Process Linux OCP',
    '5363040': 'Resource Check OCP',
    '5363060': 'User Confirmation OCP',
    '-1': 'Completed',
}

_IDENT = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*$')


def _safe_col(name: str) -> str:
    if not _IDENT.match(name or ''):
        raise ValueError(f'bad column {name!r}')
    return name


def _execute(cur, sql: str) -> None:
    """Run SQL via Django mssql cursor; escape % so empty-params formatting is safe."""
    cur.execute(sql.replace('%', '%%'))


def _pick_column(table: str, candidates: tuple[str, ...]) -> str:
    found = resolve_sql_column_names(table, candidates)
    return found[0] if found else ''


def _find_column(table: str, *predicates) -> str:
    cols = list(dbo_table_column_map(table).values())
    for col in cols:
        u = col.upper()
        if any(pred(u) for pred in predicates):
            return col
    return ''


def ensure_option_dim() -> None:
    """Ensure tan_dim_formconf_option exists; never block ticket-view deploy."""
    with connection.cursor() as cur:
        _execute(cur, "SELECT OBJECT_ID(N'dbo.tan_dim_formconf_option', N'U')")
        if cur.fetchone()[0]:
            return
    try:
        from .dw_studio.datasource_option_labels import ensure_formconf_option_dim

        ensure_formconf_option_dim()
        return
    except Exception as exc:  # pragma: no cover - OPS may miss dw_studio helpers
        logger.warning('ensure_formconf_option_dim via dw_studio failed: %s', exc)

    # Minimal inline fallback (same shape as datasource_option_labels).
    with connection.cursor() as cur:
        _execute(cur, "SELECT OBJECT_ID(N'dbo.tan_sftp_TBL_FORMCONF_OPTIONS', N'U')")
        if not cur.fetchone()[0]:
            logger.warning('FORMCONF_OPTIONS missing; skipping option dim')
            return
        _execute(
            cur,
            """
            IF OBJECT_ID(N'dbo.tan_dim_formconf_option', N'U') IS NOT NULL
                DROP TABLE dbo.[tan_dim_formconf_option];
            """,
        )
        _execute(
            cur,
            """
            SELECT
                LTRIM(RTRIM(CONVERT(nvarchar(80), [_csv_ID]))) AS option_id,
                MAX(NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), [DATASOURCEID]))), N'')) AS DATASOURCEID,
                MAX(NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(400), [OPTIONLABEL]))), N'')) AS OPTIONLABEL
            INTO dbo.[tan_dim_formconf_option]
            FROM dbo.[tan_sftp_TBL_FORMCONF_OPTIONS] WITH (NOLOCK)
            WHERE NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), [_csv_ID]))), N'') IS NOT NULL
            GROUP BY LTRIM(RTRIM(CONVERT(nvarchar(80), [_csv_ID])));
            """,
        )
        _execute(
            cur,
            """
            CREATE UNIQUE CLUSTERED INDEX IX_tan_dim_formconf_option_id
                ON dbo.[tan_dim_formconf_option](option_id);
            """,
        )
        _execute(
            cur,
            """
            CREATE NONCLUSTERED INDEX IX_tan_dim_formconf_option_ds
                ON dbo.[tan_dim_formconf_option](DATASOURCEID)
                INCLUDE (OPTIONLABEL);
            """,
        )


def _rebuild_um_dims() -> dict[str, int]:
    user_table = existing_storage_table('TBL_UM_USER.csv') or _sql_table('TBL_UM_USER.csv')
    group_table = existing_storage_table('TBL_UM_GROUP.csv') or _sql_table('TBL_UM_GROUP.csv')
    counts = {'users': 0, 'groups': 0}
    with connection.cursor() as cur:
        _execute(cur, f"IF OBJECT_ID(N'dbo.{DIM_USER}', N'U') IS NOT NULL DROP TABLE dbo.[{DIM_USER}];")
        _execute(cur, f"IF OBJECT_ID(N'dbo.{DIM_GROUP}', N'U') IS NOT NULL DROP TABLE dbo.[{DIM_GROUP}];")
        if user_table and dbo_table_column_map(user_table):
            _execute(cur, 
                f"""
                SELECT
                    LTRIM(RTRIM(CONVERT(nvarchar(80), USER_ID))) AS user_id,
                    MAX(NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(200), USERNAME))), N'')) AS USERNAME,
                    MAX(NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(300), FULLNAME))), N'')) AS FULLNAME
                INTO dbo.[{DIM_USER}]
                FROM dbo.[{user_table}] WITH (NOLOCK)
                WHERE NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), USER_ID))), N'') IS NOT NULL
                GROUP BY LTRIM(RTRIM(CONVERT(nvarchar(80), USER_ID)));
                """
            )
            _execute(cur, 
                f"""
                CREATE UNIQUE CLUSTERED INDEX IX_{DIM_USER}_id ON dbo.[{DIM_USER}](user_id);
                """
            )
            _execute(cur, f'SELECT COUNT(*) FROM dbo.[{DIM_USER}]')
            counts['users'] = int(cur.fetchone()[0] or 0)
        else:
            _execute(cur, 
                f"""
                CREATE TABLE dbo.[{DIM_USER}] (
                    user_id nvarchar(80) NOT NULL PRIMARY KEY,
                    USERNAME nvarchar(200) NULL,
                    FULLNAME nvarchar(300) NULL
                );
                """
            )
        if group_table and dbo_table_column_map(group_table):
            _execute(cur, 
                f"""
                SELECT
                    LTRIM(RTRIM(CONVERT(nvarchar(80), GROUP_ID))) AS group_id,
                    MAX(NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(300), GROUP_NAME))), N'')) AS GROUP_NAME,
                    MAX(NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(300), FULLNAME))), N'')) AS FULLNAME
                INTO dbo.[{DIM_GROUP}]
                FROM dbo.[{group_table}] WITH (NOLOCK)
                WHERE NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), GROUP_ID))), N'') IS NOT NULL
                GROUP BY LTRIM(RTRIM(CONVERT(nvarchar(80), GROUP_ID)));
                """
            )
            _execute(cur, 
                f"""
                CREATE UNIQUE CLUSTERED INDEX IX_{DIM_GROUP}_id ON dbo.[{DIM_GROUP}](group_id);
                """
            )
            _execute(cur, f'SELECT COUNT(*) FROM dbo.[{DIM_GROUP}]')
            counts['groups'] = int(cur.fetchone()[0] or 0)
        else:
            _execute(cur, 
                f"""
                CREATE TABLE dbo.[{DIM_GROUP}] (
                    group_id nvarchar(80) NOT NULL PRIMARY KEY,
                    GROUP_NAME nvarchar(300) NULL,
                    FULLNAME nvarchar(300) NULL
                );
                """
            )
    return counts


def _rebuild_step_dim() -> int:
    rec = existing_storage_table('NF_SYS_PROCESS_RECORD.csv') or _sql_table(
        'NF_SYS_PROCESS_RECORD.csv'
    )
    seed_rows = ', '.join(
        f"(N'{sid}', N'{label.replace(chr(39), chr(39)+chr(39))}')"
        for sid, label in _STEP_SEEDS.items()
    )
    with connection.cursor() as cur:
        _execute(cur, f"IF OBJECT_ID(N'dbo.{DIM_STEP}', N'U') IS NOT NULL DROP TABLE dbo.[{DIM_STEP}];")
        _execute(cur, 
            f"""
            CREATE TABLE dbo.[{DIM_STEP}] (
                step_id nvarchar(80) NOT NULL PRIMARY KEY,
                step_label nvarchar(300) NOT NULL
            );
            """
        )
        # Infer labels from transition text: "to Technical Inquiry" → NEXTSTEP id
        _execute(cur, 
            f"""
            INSERT INTO dbo.[{DIM_STEP}] (step_id, step_label)
            SELECT step_id, step_label
            FROM (
                SELECT
                    LTRIM(RTRIM(CONVERT(nvarchar(80), r.NEXTSTEP))) AS step_id,
                    LTRIM(RTRIM(
                        CASE
                            WHEN LOWER(LEFT(REPLACE(LTRIM(RTRIM(CONVERT(nvarchar(300), r.PERFORMMETHOD))), NCHAR(160), N' '), 3)) = N'to '
                                THEN SUBSTRING(REPLACE(LTRIM(RTRIM(CONVERT(nvarchar(300), r.PERFORMMETHOD))), NCHAR(160), N' '), 4, 300)
                            ELSE REPLACE(LTRIM(RTRIM(CONVERT(nvarchar(300), r.PERFORMMETHOD))), NCHAR(160), N' ')
                        END
                    )) AS step_label,
                    ROW_NUMBER() OVER (
                        PARTITION BY LTRIM(RTRIM(CONVERT(nvarchar(80), r.NEXTSTEP)))
                        ORDER BY LEN(CONVERT(nvarchar(300), r.PERFORMMETHOD)) DESC, r.tan_row_id DESC
                    ) AS rn
                FROM dbo.[{rec}] AS r WITH (NOLOCK)
                WHERE NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), r.NEXTSTEP))), N'') IS NOT NULL
                  AND (
                        LOWER(LEFT(REPLACE(LTRIM(RTRIM(CONVERT(nvarchar(300), r.PERFORMMETHOD))), NCHAR(160), N' '), 3)) = N'to '
                     OR REPLACE(LTRIM(RTRIM(CONVERT(nvarchar(300), r.PERFORMMETHOD))), NCHAR(160), N' ') LIKE (N'To ' + N'%')
                  )
            ) x
            WHERE rn = 1
              AND NULLIF(step_label, N'') IS NOT NULL
              AND LEN(step_label) BETWEEN 2 AND 200
              AND step_label NOT LIKE (N'user:' + N'%')
              AND step_label NOT LIKE (N'group:' + N'%');
            """
        )
        # Seed known ids — force SDM labels (override inference when present)
        _execute(cur, 
            f"""
            MERGE dbo.[{DIM_STEP}] AS t
            USING (VALUES {seed_rows}) AS s(step_id, step_label)
            ON t.step_id = s.step_id
            WHEN MATCHED AND ISNULL(t.step_label, N'') <> s.step_label
                THEN UPDATE SET step_label = s.step_label
            WHEN NOT MATCHED THEN INSERT (step_id, step_label) VALUES (s.step_id, s.step_label);
            """
        )
        # Also map WORKITEMNAME ids that appear as NEXTSTEP labels already learned
        # (no-op if already present). Copy labels onto WORKITEMNAME ids via self-join
        # is not needed — inference on NEXTSTEP covers future WORKITEMNAME values.
        _execute(cur, f'SELECT COUNT(*) FROM dbo.[{DIM_STEP}]')
        return int(cur.fetchone()[0] or 0)


def _option_label_sql(col: str) -> str:
    col = _safe_col(col)
    return f"""
(
    SELECT TOP (1) NULLIF(NULLIF(LTRIM(RTRIM(dim.OPTIONLABEL)), N''), N'None')
    FROM dbo.tan_dim_formconf_option AS dim WITH (NOLOCK)
    WHERE dim.option_id = LTRIM(RTRIM(CONVERT(nvarchar(80), d.[{col}])))
)
""".strip()


def _rebuild_basic_map(*, existing: set[str]) -> int:
    specs = datasource_specs_for_deploy(existing_tables=existing)
    proc = existing_storage_table('NF_SYS_PROCESS.csv') or _sql_table('NF_SYS_PROCESS.csv')
    branches: list[str] = []

    for stem, ticket_type, title_cols in specs:
        table = existing_storage_table(f'{stem}.csv')
        if not table or table not in existing:
            continue
        colmap = dbo_table_column_map(table)
        col_upper = {k.upper(): v for k, v in colmap.items()}
        if 'PROCESSID' not in col_upper:
            continue

        # Title
        title_phys = resolve_sql_column_names(table, title_cols) if title_cols else []
        if not title_phys:
            tcol = _find_column(table, lambda u: u.endswith('TITLE_') or u.endswith('_TITLE'))
            title_phys = [tcol] if tcol else []
        title_parts = [
            f"NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(500), d.[{_safe_col(c)}]))), N'')"
            for c in title_phys
            if c
        ]
        title_parts.append("NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(500), p.TITLE))), N'')")
        title_expr = (
            f"COALESCE({', '.join(title_parts)})"
            if len(title_parts) > 1
            else title_parts[0]
        )

        # Request type: prefer catalog option column, then registry inference.
        spec = get_type_source_spec(f'{stem}.csv') or {}
        req_col = _pick_column(table, (WORKFLOW_OPTION_COLUMN.get(ticket_type, ''),))
        if not req_col:
            req_cands = tuple(spec.get('request') or ())
            req_col = _pick_column(table, req_cands) if req_cands else ''
        if not req_col:
            req_col = _find_column(table, lambda u: 'REQUEST' in u and 'TYPE' in u)

        fixed_req = FIXED_REQUEST_TYPE.get(ticket_type, '')
        if fixed_req and not req_col:
            request_expr = f"N'{fixed_req.replace(chr(39), chr(39)+chr(39))}'"
        elif req_col:
            request_expr = _option_label_sql(req_col)
            if ticket_type == 'NR':
                policy_col = _pick_column(table, (NR_DEFAULT_POLICY_COLUMN,))
                if policy_col:
                    policy_expr = _option_label_sql(policy_col)
                    request_expr = (
                        f"COALESCE({request_expr}, "
                        f"CASE WHEN {policy_expr} = N'Default Policy' "
                        f"THEN N'Default Policy' END)"
                    )
        else:
            request_expr = 'CAST(NULL AS nvarchar(200))'

        # Project
        proj_cands = tuple(spec.get('project') or ())
        proj_col = _pick_column(table, proj_cands) if proj_cands else ''
        if not proj_col:
            proj_col = _find_column(table, lambda u: 'PROJECT' in u and 'NAME' in u)
        if proj_col:
            project_expr = (
                f"COALESCE({_option_label_sql(proj_col)}, "
                f"NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(300), d.[{_safe_col(proj_col)}]))), N''))"
            )
        else:
            project_expr = 'CAST(NULL AS nvarchar(300))'

        # Description
        desc_col = _find_column(
            table,
            lambda u: (
                u.endswith('DECRIPTION_')
                or u.endswith('DESCRIPTION_')
                or u.endswith('DESC_')
            ),
        )
        if desc_col:
            desc_expr = (
                f"NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(max), d.[{_safe_col(desc_col)}]))), N'')"
            )
        else:
            desc_expr = 'CAST(NULL AS nvarchar(max))'

        ticket_parts = [
            "NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(128), p.ORDERID))), N'')",
        ]
        for key in ('ORDERID', 'CUSTOMORDERID'):
            if key in col_upper:
                c = _safe_col(col_upper[key])
                ticket_parts.append(
                    f"NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(128), d.[{c}]))), N'')"
                )
        ticket_parts.append("LTRIM(RTRIM(CONVERT(nvarchar(128), d.PROCESSID)))")
        ticket_expr = f"COALESCE({', '.join(ticket_parts)})"

        # Prefer ticket-id code (MCI-OCP-… → OCP) over datasource stem (WFOPS → OPS).
        type_from_id = """
            COALESCE(
                NULLIF(UPPER(SUBSTRING(
                    LTRIM(RTRIM(CONVERT(nvarchar(128), p.ORDERID))),
                    5,
                    NULLIF(CHARINDEX(N'-', LTRIM(RTRIM(CONVERT(nvarchar(128), p.ORDERID))), 5), 0) - 5
                )), N''),
                N'{fallback}'
            )
        """.replace('{fallback}', ticket_type)

        # Placeholder names; refreshed from catalog after materialize.
        catalog, type_name = TICKET_TYPE_META.get(
            ticket_type, (f'{ticket_type} Requests', ticket_type)
        )
        catalog_sql = catalog.replace("'", "''")
        type_name_sql = type_name.replace("'", "''")

        # OCP/OPS Create-form extras (SDM BasicInfo / Create OCP workflow block).
        ocp_service_expr = 'CAST(NULL AS nvarchar(200))'
        zone_expr = 'CAST(NULL AS nvarchar(80))'
        office_expr = 'CAST(NULL AS nvarchar(300))'
        manager_expr = 'CAST(NULL AS nvarchar(300))'
        link_expr = 'CAST(NULL AS nvarchar(500))'
        docs_expr = 'CAST(NULL AS nvarchar(80))'
        if ticket_type in {'OPS', 'OCP'}:
            if 'CRSERVICEOCP_' in col_upper:
                ocp_service_expr = _option_label_sql(col_upper['CRSERVICEOCP_'])
            if 'COPCGENERALOFFICE_' in col_upper:
                office_expr = _option_label_sql(col_upper['COPCGENERALOFFICE_'])
            if 'COCPLINK_' in col_upper:
                c = _safe_col(col_upper['COCPLINK_'])
                link_expr = (
                    f"NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(500), d.[{c}]))), N'')"
                )
            if 'COCPREADDOCS_' in col_upper:
                docs_expr = _option_label_sql(col_upper['COCPREADDOCS_'])
            if 'COPCMANAGERSELECT_' in col_upper:
                c = _safe_col(col_upper['COPCMANAGERSELECT_'])
                manager_expr = f"""
                COALESCE(
                    (
                        SELECT TOP (1) COALESCE(u.FULLNAME, u.USERNAME)
                        FROM dbo.[{DIM_USER}] AS u WITH (NOLOCK)
                        WHERE u.user_id = REPLACE(REPLACE(
                            LTRIM(RTRIM(CONVERT(nvarchar(80), d.[{c}]))),
                            N'user:', N''), N';', N'')
                    ),
                    NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(300), d.[{c}]))), N'')
                )
                """.strip()

        branches.append(
            f"""
            SELECT
                LTRIM(RTRIM(CONVERT(nvarchar(128), d.PROCESSID))) AS ProcessId,
                {ticket_expr} AS TicketId,
                {type_from_id} AS TicketType,
                N'{type_name_sql}' AS TicketTypeName,
                N'{catalog_sql}' AS ServiceCatalog,
                {title_expr} AS Title,
                {request_expr} AS RequestType,
                {request_expr} AS RequestTypeRaw,
                {project_expr} AS ProjectName,
                {desc_expr} AS Description,
                LTRIM(RTRIM(CONVERT(nvarchar(80), p.PROCESSSTATUS))) AS ProcessStatus,
                CASE LOWER(LTRIM(RTRIM(CONVERT(nvarchar(80), p.PROCESSSTATUS))))
                    WHEN N'completed' THEN N'Completed'
                    WHEN N'running' THEN N'Running'
                    WHEN N'aborted' THEN N'Aborted'
                    ELSE LTRIM(RTRIM(CONVERT(nvarchar(80), p.PROCESSSTATUS)))
                END AS StatusDisplay,
                TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(p.CREATETIME)), N'')) AS CreateTime,
                TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(p.ENDTIME)), N'')) AS EndTime,
                COALESCE(
                    TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(p.ENDTIME)), N'')),
                    TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(p.CREATETIME)), N''))
                ) AS LastModified,
                {ocp_service_expr} AS OcpService,
                {zone_expr} AS Zone,
                {office_expr} AS GeneralOffice,
                {manager_expr} AS ManagerSelect,
                {link_expr} AS LinkDevopsDocs,
                {docs_expr} AS ReadDocsConfirm,
                ROW_NUMBER() OVER (
                    PARTITION BY LTRIM(RTRIM(CONVERT(nvarchar(128), d.PROCESSID)))
                    ORDER BY d.tan_row_id DESC
                ) AS rn
            FROM dbo.[{table}] AS d WITH (NOLOCK)
            INNER JOIN dbo.[{proc}] AS p WITH (NOLOCK)
                ON p.PROCESSID = d.PROCESSID
            WHERE p.ORDERID LIKE (N'MCI-' + N'%')
            """.strip()
        )

    with connection.cursor() as cur:
        _execute(cur, f"IF OBJECT_ID(N'dbo.{BASIC_MAP}', N'U') IS NOT NULL DROP TABLE dbo.[{BASIC_MAP}];")
        if not branches:
            _execute(cur, 
                f"""
                CREATE TABLE dbo.[{BASIC_MAP}] (
                    ProcessId nvarchar(128) NOT NULL PRIMARY KEY,
                    TicketId nvarchar(128) NOT NULL,
                    TicketType nvarchar(16) NOT NULL,
                    TicketTypeName nvarchar(128) NULL,
                    ServiceCatalog nvarchar(128) NULL,
                    Title nvarchar(500) NULL,
                    RequestType nvarchar(200) NULL,
                    RequestTypeRaw nvarchar(200) NULL,
                    ProjectName nvarchar(300) NULL,
                    Description nvarchar(max) NULL,
                    ProcessStatus nvarchar(80) NULL,
                    StatusDisplay nvarchar(80) NULL,
                    CreateTime datetime2 NULL,
                    EndTime datetime2 NULL,
                    LastModified datetime2 NULL,
                    OcpService nvarchar(200) NULL,
                    Zone nvarchar(80) NULL,
                    GeneralOffice nvarchar(300) NULL,
                    ManagerSelect nvarchar(300) NULL,
                    LinkDevopsDocs nvarchar(500) NULL,
                    ReadDocsConfirm nvarchar(80) NULL
                );
                """
            )
            return 0

        union_sql = '\nUNION ALL\n'.join(branches)
        _execute(cur, 
            f"""
            SELECT
                ProcessId, TicketId, TicketType, TicketTypeName, ServiceCatalog, Title,
                RequestType, RequestTypeRaw, ProjectName, Description,
                ProcessStatus, StatusDisplay, CreateTime, EndTime, LastModified,
                OcpService, Zone, GeneralOffice, ManagerSelect,
                LinkDevopsDocs, ReadDocsConfirm
            INTO dbo.[{BASIC_MAP}]
            FROM (
                {union_sql}
            ) u
            WHERE rn = 1;
            """
        )
        _execute(cur, 
            f"""
            CREATE UNIQUE CLUSTERED INDEX IX_{BASIC_MAP}_process
                ON dbo.[{BASIC_MAP}](ProcessId);
            CREATE NONCLUSTERED INDEX IX_{BASIC_MAP}_ticket
                ON dbo.[{BASIC_MAP}](TicketId)
                INCLUDE (TicketType, TicketTypeName, Title, ProcessStatus, LastModified);
            CREATE NONCLUSTERED INDEX IX_{BASIC_MAP}_type
                ON dbo.[{BASIC_MAP}](TicketType, TicketId)
                INCLUDE (RequestType, TicketTypeName);
            """
        )
        _refresh_basic_map_type_names(cur)
        _canonicalize_basic_map_request_types(cur)
        # LastModified stays EndTime/CreateTime from SELECT (fast).
        # Full record-scan refresh is optional — see deploy_ticket_detail_views(refresh_last_modified=True).
        _execute(cur, f'SELECT COUNT(*) FROM dbo.[{BASIC_MAP}]')
        return int(cur.fetchone()[0] or 0)


def _refresh_basic_map_type_names(cur) -> None:
    """Align TicketTypeName / ServiceCatalog with ORDERID-derived TicketType."""
    _execute(cur, f'SELECT DISTINCT TicketType FROM dbo.[{BASIC_MAP}] WITH (NOLOCK)')
    for (code,) in cur.fetchall():
        catalog, name = TICKET_TYPE_META.get(code or '', (f'{code} Requests', code or ''))
        cur.execute(
            f"""
            UPDATE dbo.[{BASIC_MAP}]
            SET TicketTypeName = %s, ServiceCatalog = %s
            WHERE TicketType = %s
            """,
            [name[:128], catalog[:128], code],
        )


def _refresh_basic_map_last_modified(cur) -> None:
    """
    LastModified = max(OPERATETIME) per process (one hash aggregate, not nested loops).

    Still expensive on OPS with huge PROCESS_RECORD — only call when explicitly requested.
    """
    rec = existing_storage_table('NF_SYS_PROCESS_RECORD.csv') or _sql_table(
        'NF_SYS_PROCESS_RECORD.csv'
    )
    tmp = 'tan_tmp_last_modified'
    _execute(cur, f"IF OBJECT_ID(N'dbo.{tmp}', N'U') IS NOT NULL DROP TABLE dbo.[{tmp}];")
    _execute(
        cur,
        f"""
        SELECT
            CONVERT(nvarchar(450), LEFT(LTRIM(RTRIM(CONVERT(nvarchar(450), PROCESSID))), 450))
                AS ProcessId,
            MAX(TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(OPERATETIME)), N''))) AS mx
        INTO dbo.[{tmp}]
        FROM dbo.[{rec}] WITH (NOLOCK)
        WHERE NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(450), PROCESSID))), N'') IS NOT NULL
        GROUP BY CONVERT(nvarchar(450), LEFT(LTRIM(RTRIM(CONVERT(nvarchar(450), PROCESSID))), 450));
        """,
    )
    _execute(
        cur,
        f"""
        CREATE UNIQUE CLUSTERED INDEX IX_{tmp}_pid ON dbo.[{tmp}](ProcessId);
        """,
    )
    _execute(
        cur,
        f"""
        UPDATE b
        SET LastModified = COALESCE(lm.mx, b.EndTime, b.CreateTime)
        FROM dbo.[{BASIC_MAP}] AS b
        LEFT JOIN dbo.[{tmp}] AS lm WITH (NOLOCK)
            ON lm.ProcessId = b.ProcessId;
        """,
    )
    _execute(cur, f"DROP TABLE dbo.[{tmp}];")


def _canonicalize_basic_map_request_types(cur) -> None:
    """Normalize RequestType labels to the ops catalog (keeps RequestTypeRaw)."""
    _execute(
        cur,
        f"""
        SELECT DISTINCT TicketType, RequestTypeRaw
        FROM dbo.[{BASIC_MAP}] WITH (NOLOCK)
        """,
    )
    pairs = [(r[0] or '', r[1]) for r in cur.fetchall()]
    for ttype, raw in pairs:
        canon = canonicalize_request_type(ttype, raw)
        if not canon and ttype in FIXED_REQUEST_TYPE:
            canon = FIXED_REQUEST_TYPE[ttype]
        if not canon:
            continue
        raw_val = raw if raw is not None else ''
        # Parameterized — do not escape %s via _execute.
        cur.execute(
            f"""
            UPDATE dbo.[{BASIC_MAP}]
            SET RequestType = %s
            WHERE TicketType = %s
              AND ISNULL(RequestTypeRaw, N'') = %s
            """,
            [canon[:200], ttype, raw_val[:200]],
        )
    for ttype, label in FIXED_REQUEST_TYPE.items():
        cur.execute(
            f"""
            UPDATE dbo.[{BASIC_MAP}]
            SET RequestType = %s,
                RequestTypeRaw = COALESCE(NULLIF(RequestTypeRaw, N''), %s)
            WHERE TicketType = %s
              AND ISNULL(RequestType, N'') = N''
            """,
            [label, label, ttype],
        )


def _column_is_indexable(cur, table: str, column: str) -> bool:
    """False for nvarchar(max)/varchar(max)/text — cannot be an index key."""
    _execute(
        cur,
        f"""
        SELECT DATA_TYPE, CHARACTER_MAXIMUM_LENGTH
        FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA = N'dbo'
          AND TABLE_NAME = N'{table.replace("'", "''")}'
          AND COLUMN_NAME = N'{column.replace("'", "''")}'
        """,
    )
    row = cur.fetchone()
    if not row:
        return False
    dtype = (row[0] or '').lower()
    length = row[1]
    if dtype in {'text', 'ntext', 'image', 'xml'}:
        return False
    if dtype in {'nvarchar', 'varchar', 'varbinary'} and length in (-1, None):
        return False
    return True


def _ensure_record_indexes() -> None:
    """
    Optional support indexes. Never ALTER huge SFTP tables (persisted computed
    columns on PROCESS_RECORD can lock OPS for hours).
    """
    stmts: list[tuple[str, str, str]] = [
        (
            'tan_sftp_NF_SYS_PROCESS',
            'ORDERID',
            """
            IF NOT EXISTS (
                SELECT 1 FROM sys.indexes i
                INNER JOIN sys.tables t ON t.object_id = i.object_id
                WHERE t.name = N'tan_sftp_NF_SYS_PROCESS'
                  AND i.name = N'IX_tan_detail_process_orderid'
            )
            CREATE NONCLUSTERED INDEX IX_tan_detail_process_orderid
                ON dbo.tan_sftp_NF_SYS_PROCESS(ORDERID)
                INCLUDE (PROCESSSTATUS, CREATETIME, ENDTIME);
            """,
        ),
        (
            'tan_sftp_NF_SYS_PROCESS_RECORD',
            'PROCESSID',
            """
            IF NOT EXISTS (
                SELECT 1 FROM sys.indexes i
                INNER JOIN sys.tables t ON t.object_id = i.object_id
                WHERE t.name = N'tan_sftp_NF_SYS_PROCESS_RECORD'
                  AND i.name = N'IX_tan_detail_record_process'
            )
            CREATE NONCLUSTERED INDEX IX_tan_detail_record_process
                ON dbo.tan_sftp_NF_SYS_PROCESS_RECORD(PROCESSID)
                INCLUDE (OPERATETIME, WORKITEMNAME, NEXTSTEP, tan_row_id);
            """,
        ),
    ]
    with connection.cursor() as cur:
        for table, column, sql in stmts:
            try:
                if not _column_is_indexable(cur, table, column):
                    logger.info(
                        'detail index skipped: %s.%s is not indexable (likely nvarchar(max))',
                        table,
                        column,
                    )
                    continue
                _execute(cur, sql)
            except Exception as exc:
                logger.warning('detail index skipped: %s', exc)


def build_basicinfo_view_sql() -> str:
    return f"""
CREATE OR ALTER VIEW dbo.[{BASIC_VIEW}] AS
SELECT
    b.TicketId,
    b.ProcessId,
    b.TicketType,
    b.TicketTypeName,
    b.ServiceCatalog,
    b.Title,
    b.RequestType,
    b.RequestTypeRaw,
    b.ProjectName,
    b.Description,
    b.ProcessStatus,
    b.StatusDisplay AS [Status],
    b.LastModified,
    b.CreateTime,
    b.EndTime,
    b.OcpService,
    b.Zone,
    b.GeneralOffice,
    b.ManagerSelect,
    b.LinkDevopsDocs,
    b.ReadDocsConfirm
FROM dbo.[{BASIC_MAP}] AS b WITH (NOLOCK)
""".strip()


def _records_or_workflow_core(*, for_workflow: bool) -> str:
    """Shared FROM/WITH for Records and Workflow — equality joins on dims."""
    # SDM Operation Mode: Accept / Update / Create / Reject / Finish (not transition text).
    mode_case = """
        CASE
            WHEN perf IN (N'Accept', N'Reject', N'Finish', N'Update', N'Create', N'Technical Inquiry')
                THEN perf
            WHEN perf LIKE (N'Accept' + N'%') THEN N'Accept'
            WHEN perf LIKE (N'Reject' + N'%') THEN N'Reject'
            WHEN perf = N'Update' OR LOWER(perf) = N'update' THEN N'Update'
            WHEN COALESCE(ph.step_label, x.PhaseId) LIKE (N'Create' + N'%') THEN N'Create'
            WHEN COALESCE(ph.step_label, x.PhaseId) = N'Technical Inquiry'
                 AND LOWER(LEFT(perf, 3)) = N'to '
                THEN N'Finish'
            WHEN LOWER(LEFT(perf, 3)) = N'to ' THEN N'Accept'
            WHEN perf LIKE (N'%' + N'Technical' + N'%') THEN N'Technical Inquiry'
            ELSE COALESCE(x.BusinessStatus, perf)
        END
""".strip()

    # Avoid SQL `%` (modulo) — Django mssql cursor escapes `%` via format_sql.
    age_expr = """
        CASE
            WHEN x.OperationTime IS NULL THEN NULL
            WHEN x.SeqNo = 1 THEN
                CONCAT(
                    CAST(DATEDIFF(DAY, x.OperationTime, SYSDATETIME()) AS nvarchar(12)), N'd ',
                    CAST(DATEDIFF(HOUR, x.OperationTime, SYSDATETIME())
                         - DATEDIFF(DAY, x.OperationTime, SYSDATETIME()) * 24 AS nvarchar(12)), N'h ',
                    CAST(DATEDIFF(MINUTE, x.OperationTime, SYSDATETIME())
                         - DATEDIFF(HOUR, x.OperationTime, SYSDATETIME()) * 60 AS nvarchar(12)), N'm'
                )
            WHEN x.NewerOperationTime IS NOT NULL THEN
                CONCAT(
                    CAST(DATEDIFF(DAY, x.OperationTime, x.NewerOperationTime) AS nvarchar(12)), N'd ',
                    CAST(DATEDIFF(HOUR, x.OperationTime, x.NewerOperationTime)
                         - DATEDIFF(DAY, x.OperationTime, x.NewerOperationTime) * 24 AS nvarchar(12)), N'h ',
                    CAST(DATEDIFF(MINUTE, x.OperationTime, x.NewerOperationTime)
                         - DATEDIFF(HOUR, x.OperationTime, x.NewerOperationTime) * 60 AS nvarchar(12)), N'm'
                )
            ELSE NULL
        END
""".strip()

    if for_workflow:
        select_list = f"""
    x.TicketId,
    x.ProcessId,
    x.TicketType,
    x.TicketTypeName,
    x.RequestType,
    x.SeqNo AS [#],
    COALESCE(ph.step_label, x.PhaseId) AS [Phase],
    CONCAT(COALESCE(ph.step_label, x.PhaseId), N' submitted by ', COALESCE(x.OperatorName, N'System')) AS [StepTitle],
    x.OperationTime,
    {age_expr} AS [StepAge],
    x.OperatorName,
    CAST(NULL AS nvarchar(40)) AS [MobilePhone],
    N'ROOT' AS [Department],
    {mode_case} AS [OperationMode],
    COALESCE(u.FULLNAME, u.USERNAME, g.FULLNAME, g.GROUP_NAME, x.AssignToToken) AS [AssignTo],
    COALESCE(u.USERNAME, g.FULLNAME, g.GROUP_NAME) AS [AssignToRaw],
    u.USERNAME AS [AssignToUsername],
    COALESCE(g.FULLNAME, g.GROUP_NAME) AS [AssignToGroupName],
    x.AssignToToken,
    CASE
        WHEN COALESCE(ph.step_label, x.PhaseId) = N'Create OCP'
            THEN x.CreateFormSummary
        ELSE CAST(NULL AS nvarchar(max))
    END AS [Description],
    -- ID + resolved Value for phase / next / workitem
    x.PhaseId,
    COALESCE(ph.step_label, x.PhaseId) AS [PhaseIdValue],
    x.NextPhaseId,
    CASE
        WHEN x.NextPhaseId IN (N'-1', N'Completed') THEN N'Completed'
        ELSE COALESCE(nx.step_label, x.NextPhaseId)
    END AS [NextPhaseIdValue],
    x.WorkItemId,
    COALESCE(ph.step_label, x.PhaseId, x.WorkItemId) AS [WorkItemIdValue],
    x.StatusRaw,
    x.RunningActivity
"""
    else:
        select_list = f"""
    x.TicketId,
    x.ProcessId,
    x.TicketType,
    x.TicketTypeName,
    x.RequestType,
    x.SeqNo AS [#],
    x.OperationTime AS [ProcessedTime],
    x.OperatorName AS [Processor],
    COALESCE(ph.step_label, x.PhaseId) AS [Phase],
    COALESCE(x.StatusRaw, N'-') AS [Status],
    CASE
        WHEN x.NextPhaseId IN (N'-1', N'Completed') THEN N'Completed'
        ELSE COALESCE(nx.step_label, NULLIF(x.NextPhaseId, N''), N'-')
    END AS [NextPhase],
    COALESCE(u.FULLNAME, u.USERNAME, g.FULLNAME, g.GROUP_NAME, x.AssignToToken, N'-') AS [AssignTo],
    COALESCE(u.USERNAME, g.FULLNAME, g.GROUP_NAME) AS [AssignToRaw],
    u.USERNAME AS [AssignToUsername],
    COALESCE(g.FULLNAME, g.GROUP_NAME) AS [AssignToGroupName],
    x.AssignToToken,
    COALESCE(NULLIF(x.RunningActivity, N''), N'-') AS [RunningActivity],
    x.PhaseId,
    COALESCE(ph.step_label, x.PhaseId) AS [PhaseIdValue],
    x.NextPhaseId,
    CASE
        WHEN x.NextPhaseId IN (N'-1', N'Completed') THEN N'Completed'
        ELSE COALESCE(nx.step_label, x.NextPhaseId)
    END AS [NextPhaseIdValue],
    x.WorkItemId,
    COALESCE(ph.step_label, x.PhaseId, x.WorkItemId) AS [WorkItemIdValue]
"""

    return f"""
WITH x AS (
    SELECT
        b.TicketId,
        b.ProcessId,
        b.TicketType,
        b.TicketTypeName,
        b.RequestType,
        b.Description,
        CONCAT(
            N'Title: ', COALESCE(b.Title, N''), NCHAR(10),
            N'Request Type: ', COALESCE(b.RequestTypeRaw, b.RequestType, N''), NCHAR(10),
            N'OCP Service: ', COALESCE(b.OcpService, N''), NCHAR(10),
            N'Project Name: ', COALESCE(b.ProjectName, N''), NCHAR(10),
            N'Zone: ', COALESCE(b.Zone, N''), NCHAR(10),
            N'Link Devops Docs OCP: ', COALESCE(b.LinkDevopsDocs, N''), NCHAR(10),
            N'I confrim that i have read the MCI DevOps Infra Doc: ', COALESCE(b.ReadDocsConfirm, N''), NCHAR(10),
            N'General Office: ', COALESCE(b.GeneralOffice, N''), NCHAR(10),
            N'Manager Select: ', COALESCE(b.ManagerSelect, N''), NCHAR(10),
            N'Description: ', COALESCE(b.Description, N'')
        ) AS CreateFormSummary,
        r.tan_row_id AS RecordRowId,
        TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(r.OPERATETIME)), N'')) AS OperationTime,
        NULLIF(LTRIM(RTRIM(r.OPERATORNAME)), N'') AS OperatorName,
        LTRIM(RTRIM(CONVERT(nvarchar(80), r.WORKITEMNAME))) AS PhaseId,
        LTRIM(RTRIM(CONVERT(nvarchar(80), r.NEXTSTEP))) AS NextPhaseId,
        REPLACE(NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(300), r.PERFORMMETHOD))), N''), NCHAR(160), N' ') AS perf,
        REPLACE(NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(300), r.PERFORMMETHOD))), N''), NCHAR(160), N' ') AS StatusRaw,
        REPLACE(NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(300), r.BUSINESSSTATUS))), N''), NCHAR(160), N' ') AS BusinessStatus,
        REPLACE(NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(300), r.BUSINESSSTATUS))), N''), NCHAR(160), N' ') AS RunningActivity,
        NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(300), r.ASSIGNTO))), N'') AS AssignToToken,
        NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), r.WORKITEMID))), N'') AS WorkItemId,
        CASE
            WHEN r.ASSIGNTO LIKE (N'user:' + N'%')
                THEN REPLACE(REPLACE(LTRIM(RTRIM(CONVERT(nvarchar(80), r.ASSIGNTO))), N'user:', N''), N';', N'')
            ELSE NULL
        END AS user_id,
        CASE
            WHEN r.ASSIGNTO LIKE (N'group:' + N'%')
                THEN REPLACE(REPLACE(LTRIM(RTRIM(CONVERT(nvarchar(80), r.ASSIGNTO))), N'group:', N''), N';', N'')
            ELSE NULL
        END AS group_id,
        ROW_NUMBER() OVER (
            PARTITION BY b.ProcessId
            ORDER BY
                TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(r.OPERATETIME)), N'')) DESC,
                r.tan_row_id DESC
        ) AS SeqNo,
        LAG(TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(r.OPERATETIME)), N''))) OVER (
            PARTITION BY b.ProcessId
            ORDER BY
                TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(r.OPERATETIME)), N'')) DESC,
                r.tan_row_id DESC
        ) AS NewerOperationTime
    FROM dbo.[{BASIC_MAP}] AS b WITH (NOLOCK)
    INNER JOIN dbo.tan_sftp_NF_SYS_PROCESS_RECORD AS r WITH (NOLOCK)
        ON r.PROCESSID = b.ProcessId
)
SELECT
{select_list}
FROM x
LEFT JOIN dbo.[{DIM_STEP}] AS ph WITH (NOLOCK)
    ON ph.step_id = x.PhaseId
LEFT JOIN dbo.[{DIM_STEP}] AS nx WITH (NOLOCK)
    ON nx.step_id = x.NextPhaseId
LEFT JOIN dbo.[{DIM_USER}] AS u WITH (NOLOCK)
    ON u.user_id = x.user_id
LEFT JOIN dbo.[{DIM_GROUP}] AS g WITH (NOLOCK)
    ON g.group_id = x.group_id
""".strip()


def build_records_view_sql() -> str:
    return f"CREATE OR ALTER VIEW dbo.[{RECORDS_VIEW}] AS\n{_records_or_workflow_core(for_workflow=False)};"


def build_workflow_view_sql() -> str:
    return f"CREATE OR ALTER VIEW dbo.[{WORKFLOW_VIEW}] AS\n{_records_or_workflow_core(for_workflow=True)};"


def build_vmr_wrappers_sql() -> list[str]:
    return [
        f"""
CREATE OR ALTER VIEW dbo.[VW_tan_VMR_Ticket_BasicInfo] AS
SELECT * FROM dbo.[{BASIC_VIEW}] WITH (NOLOCK) WHERE TicketType = N'VMR';
""".strip(),
        f"""
CREATE OR ALTER VIEW dbo.[VW_tan_VMR_Ticket_Records] AS
SELECT * FROM dbo.[{RECORDS_VIEW}] WITH (NOLOCK) WHERE TicketType = N'VMR';
""".strip(),
        f"""
CREATE OR ALTER VIEW dbo.[VW_tan_VMR_Ticket_Workflow] AS
SELECT * FROM dbo.[{WORKFLOW_VIEW}] WITH (NOLOCK) WHERE TicketType = N'VMR';
""".strip(),
        f"""
CREATE OR ALTER VIEW dbo.[VW_tan_OCP_Ticket_BasicInfo] AS
SELECT * FROM dbo.[{BASIC_VIEW}] WITH (NOLOCK) WHERE TicketType IN (N'OCP', N'OPS');
""".strip(),
        f"""
CREATE OR ALTER VIEW dbo.[VW_tan_OCP_Ticket_Records] AS
SELECT * FROM dbo.[{RECORDS_VIEW}] WITH (NOLOCK) WHERE TicketType IN (N'OCP', N'OPS');
""".strip(),
        f"""
CREATE OR ALTER VIEW dbo.[VW_tan_OCP_Ticket_Workflow] AS
SELECT * FROM dbo.[{WORKFLOW_VIEW}] WITH (NOLOCK) WHERE TicketType IN (N'OCP', N'OPS');
""".strip(),
    ]


def deploy_ticket_detail_views(
    *,
    refresh_last_modified: bool = False,
    ensure_indexes: bool = True,
    progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """
    Rebuild dims + basic map + views.

    Default path is OPS-safe (minutes, not hours):
      - no ALTER TABLE on huge SFTP tables
      - no full PROCESS_RECORD scan for LastModified
    """
    def _p(msg: str) -> None:
        logger.info(msg)
        if progress:
            progress(msg)

    t0 = time.perf_counter()
    _p('1/6 ensure_option_dim…')
    ensure_option_dim()
    existing = discover_existing_tan_sftp_tables()
    if ensure_indexes:
        _p('2/6 support indexes (skip nvarchar(max))…')
        _ensure_record_indexes()
    else:
        _p('2/6 support indexes skipped')
    _p('3/6 rebuild UM dims…')
    um = _rebuild_um_dims()
    _p('4/6 rebuild step dim…')
    steps = _rebuild_step_dim()
    _p('5/6 rebuild basic_map (largest step)…')
    basics = _rebuild_basic_map(existing=existing)
    if refresh_last_modified:
        _p('5b/6 refresh LastModified from PROCESS_RECORD (slow)…')
        with connection.cursor() as cur:
            _refresh_basic_map_last_modified(cur)
    _p('6/6 create/alter views…')
    with connection.cursor() as cur:
        _execute(cur, build_basicinfo_view_sql())
        _execute(cur, build_records_view_sql())
        _execute(cur, build_workflow_view_sql())
        for sql in build_vmr_wrappers_sql():
            _execute(cur, sql)
    elapsed = round(time.perf_counter() - t0, 1)
    _p(f'done in {elapsed}s — basic_tickets={basics}')
    return {
        'ok': True,
        'elapsed_sec': elapsed,
        'um_users': um.get('users', 0),
        'um_groups': um.get('groups', 0),
        'step_labels': steps,
        'basic_tickets': basics,
        'views': [
            BASIC_VIEW, WORKFLOW_VIEW, RECORDS_VIEW,
            'VW_tan_VMR_Ticket_BasicInfo', 'VW_tan_VMR_Ticket_Workflow', 'VW_tan_VMR_Ticket_Records',
            'VW_tan_OCP_Ticket_BasicInfo', 'VW_tan_OCP_Ticket_Workflow', 'VW_tan_OCP_Ticket_Records',
        ],
    }
