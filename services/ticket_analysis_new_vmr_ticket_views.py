"""
VMR ticket detail views: BasicInfo + Workflow + Records.

Joins:
  tan_sftp_TBL_WFVMR_DATASOURCE  ↔  NF_SYS_PROCESS          ON PROCESSID
  NF_SYS_PROCESS_RECORD          ↔  NF_SYS_PROCESS          ON PROCESSID
  TBL_DATASTORE / TABLECOMPONENT ↔  PROCESS                 ON PROCESSID
  FORMCONF options               ↔  datasource option ids   ON _csv_ID / option_id

Views:
  dbo.VW_tan_VMR_Ticket_BasicInfo
  dbo.VW_tan_VMR_Ticket_Workflow
  dbo.VW_tan_VMR_Ticket_Records
"""
from __future__ import annotations

import logging
from typing import Any

from django.db import connection

logger = logging.getLogger(__name__)

BASIC_VIEW = 'VW_tan_VMR_Ticket_BasicInfo'
WORKFLOW_VIEW = 'VW_tan_VMR_Ticket_Workflow'
RECORDS_VIEW = 'VW_tan_VMR_Ticket_Records'

# Known VMR workitem / step ids → SDM phase labels (fallback before transition inference).
_VMR_STEP_LABELS = {
    '5092820': 'Create VMR',
    '5092840': 'Manager Approve VMR',
    '5092950': 'Analyze VMR',
    '5092970': 'Analyze VMR Two',
    '5093010': 'Security Check VMR',
    '5118970': 'Technical Inquiry',
    '5096240': 'Confirm VMR',
}


def _step_label_values_sql(alias: str = 'step_map') -> str:
    rows = ', '.join(
        f"(N'{sid}', N'{label}')" for sid, label in _VMR_STEP_LABELS.items()
    )
    return f'(VALUES {rows}) AS {alias}(step_id, step_label)'


def _option_label_expr(col: str, alias: str) -> str:
    """Resolve FORMCONF OPTIONLABEL for a datasource option-id column."""
    return f"""
OUTER APPLY (
    SELECT TOP (1)
        NULLIF(NULLIF(LTRIM(RTRIM(dim.OPTIONLABEL)), N''), N'None') AS label
    FROM dbo.tan_dim_formconf_option AS dim WITH (NOLOCK)
    WHERE dim.option_id = LTRIM(RTRIM(CONVERT(nvarchar(80), d.[{col}])))
) AS {alias}
""".rstrip()


def build_basicinfo_sql() -> str:
    return f"""
CREATE OR ALTER VIEW dbo.[{BASIC_VIEW}] AS
WITH vmr AS (
    SELECT
        d.*,
        ROW_NUMBER() OVER (
            PARTITION BY LTRIM(RTRIM(d.PROCESSID))
            ORDER BY d.tan_row_id DESC
        ) AS rn
    FROM dbo.tan_sftp_TBL_WFVMR_DATASOURCE AS d WITH (NOLOCK)
)
SELECT
    LTRIM(RTRIM(p.ORDERID)) AS [TicketId],
    LTRIM(RTRIM(p.PROCESSID)) AS [ProcessId],
    COALESCE(NULLIF(LTRIM(RTRIM(d.CVMTITLE_)), N''), NULLIF(LTRIM(RTRIM(p.TITLE)), N'')) AS [Title],
    running_ticket.running_ticket_count AS [NumberOfRunningTicket],
    req.label AS [RequestType],
    srv.label AS [ServerType],
    os.label AS [OSType],
    env.label AS [EnvironmentType],
    NULLIF(LTRIM(RTRIM(d.CVMRVMQUANTITY_)), N'') AS [QuantityVM],
    root.label AS [NeedRootAccess],
    flavor.label AS [Flavor],
    NULLIF(LTRIM(RTRIM(d.CVMRHDD_)), N'') AS [HDD_TB_PerVM],
    NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(max), d.CVMRDECRIPTION_))), N'') AS [Description],
    NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(max), d.CVMRSOFTWAREREQUIE_))), N'') AS [SoftwareRequirements],
    COALESCE(
        proj.label,
        proj_ds.label,
        NULLIF(LTRIM(RTRIM(d.CVMRPROJECTNAME_)), N'')
    ) AS [ProjectName],
    zone.label AS [Zone],
    office.label AS [GeneralOffice],
    contacts.contact_json AS [ProjectContactListJson],
    LTRIM(RTRIM(p.PROCESSSTATUS)) AS [ProcessStatus],
    TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(p.CREATETIME)), N'')) AS [CreateTime],
    TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(p.ENDTIME)), N'')) AS [EndTime]
FROM dbo.tan_sftp_NF_SYS_PROCESS AS p WITH (NOLOCK)
INNER JOIN vmr AS d
    ON LTRIM(RTRIM(d.PROCESSID)) = LTRIM(RTRIM(p.PROCESSID))
   AND d.rn = 1
{_option_label_expr('CVMREQUESTTYPE_', 'req')}
{_option_label_expr('CMVRSERVERTYPE_', 'srv')}
{_option_label_expr('CVRMOSTYPE_', 'os')}
{_option_label_expr('CVMRENVIRONMENT_', 'env')}
{_option_label_expr('CVMRNEEDROOT_', 'root')}
{_option_label_expr('CVMRFLAVOR_', 'flavor')}
{_option_label_expr('CVMRPROJECTNAME_', 'proj')}
{_option_label_expr('CVMRZONE_', 'zone')}
{_option_label_expr('CVMRGNRLOFFICEDD_', 'office')}
OUTER APPLY (
    SELECT TOP (1)
        NULLIF(NULLIF(LTRIM(RTRIM(dim.OPTIONLABEL)), N''), N'None') AS label
    FROM dbo.tan_sftp_TBL_DATASTORE AS ds WITH (NOLOCK)
    INNER JOIN dbo.tan_dim_formconf_option AS dim WITH (NOLOCK)
        ON dim.option_id = LTRIM(RTRIM(CONVERT(nvarchar(80), ds.STRINGVALUE)))
    WHERE LTRIM(RTRIM(ds.PROCESSID)) = LTRIM(RTRIM(p.PROCESSID))
      AND dim.OPTIONLABEL LIKE N'Infra-Network%'
    ORDER BY ds.tan_row_id DESC
) AS proj_ds
OUTER APPLY (
    SELECT TOP (1)
        NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), ds.STRINGVALUE))), N'') AS running_ticket_count
    FROM dbo.tan_sftp_TBL_DATASTORE AS ds WITH (NOLOCK)
    WHERE LTRIM(RTRIM(ds.PROCESSID)) = LTRIM(RTRIM(p.PROCESSID))
      AND LTRIM(RTRIM(CONVERT(nvarchar(80), ds.FIELDID))) = N'95897000'
    ORDER BY ds.tan_row_id DESC
) AS running_ticket
OUTER APPLY (
    SELECT TOP (1)
        CONVERT(nvarchar(max), tc.VALUE) AS contact_json
    FROM dbo.tan_sftp_TBL_DATASTORE AS ds WITH (NOLOCK)
    INNER JOIN dbo.tan_sftp_TBL_WF_TABLECOMPONENT_INFO AS tc WITH (NOLOCK)
        ON tc.DATASTORE_ID = CONVERT(nvarchar(200), ds.STRINGVALUE)
    WHERE LTRIM(RTRIM(ds.PROCESSID)) = LTRIM(RTRIM(p.PROCESSID))
      AND CONVERT(nvarchar(max), tc.VALUE) LIKE N'%"mci_email"%'
    ORDER BY ds.tan_row_id DESC
) AS contacts
WHERE p.ORDERID LIKE N'MCI-VMR-%';
""".strip()


def build_records_sql() -> str:
    return f"""
CREATE OR ALTER VIEW dbo.[{RECORDS_VIEW}] AS
WITH base AS (
    SELECT
        LTRIM(RTRIM(p.ORDERID)) AS TicketId,
        LTRIM(RTRIM(p.PROCESSID)) AS ProcessId,
        r.tan_row_id AS RecordRowId,
        TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(r.OPERATETIME)), N'')) AS ProcessedTime,
        NULLIF(LTRIM(RTRIM(r.OPERATORNAME)), N'') AS Processor,
        LTRIM(RTRIM(CONVERT(nvarchar(80), r.WORKITEMNAME))) AS PhaseId,
        LTRIM(RTRIM(CONVERT(nvarchar(80), r.NEXTSTEP))) AS NextPhaseId,
        REPLACE(NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(300), r.PERFORMMETHOD))), N''), NCHAR(160), N' ') AS PerformMethod,
        REPLACE(NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(300), r.BUSINESSSTATUS))), N''), NCHAR(160), N' ') AS BusinessStatus,
        NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(300), r.ASSIGNTO))), N'') AS AssignToRaw,
        NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), r.WORKITEMID))), N'') AS WorkItemId,
        ROW_NUMBER() OVER (
            PARTITION BY LTRIM(RTRIM(p.PROCESSID))
            ORDER BY
                TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(r.OPERATETIME)), N'')) DESC,
                r.tan_row_id DESC
        ) AS SeqNoDesc,
        ROW_NUMBER() OVER (
            PARTITION BY LTRIM(RTRIM(p.PROCESSID))
            ORDER BY
                TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(r.OPERATETIME)), N'')) ASC,
                r.tan_row_id ASC
        ) AS SeqNoAsc
    FROM dbo.tan_sftp_NF_SYS_PROCESS AS p WITH (NOLOCK)
    INNER JOIN dbo.tan_sftp_NF_SYS_PROCESS_RECORD AS r WITH (NOLOCK)
        ON LTRIM(RTRIM(r.PROCESSID)) = LTRIM(RTRIM(p.PROCESSID))
    WHERE p.ORDERID LIKE N'MCI-VMR-%'
),
inferred AS (
    SELECT
        ProcessId,
        NextPhaseId AS StepId,
        LTRIM(RTRIM(
            CASE
                WHEN LOWER(LEFT(PerformMethod, 3)) = N'to '
                    THEN SUBSTRING(PerformMethod, 4, 400)
                ELSE PerformMethod
            END
        )) AS InferredLabel
    FROM base
    WHERE NextPhaseId IS NOT NULL
      AND NextPhaseId <> N''
      AND (
            LOWER(LEFT(PerformMethod, 3)) = N'to '
            OR PerformMethod LIKE N'To %'
            OR PerformMethod LIKE N'to %'
      )
),
phase_label AS (
    SELECT StepId, MAX(InferredLabel) AS Label
    FROM inferred
    WHERE NULLIF(InferredLabel, N'') IS NOT NULL
    GROUP BY StepId
)
SELECT
    b.TicketId,
    b.ProcessId,
    b.SeqNoDesc AS [#],
    b.ProcessedTime AS [ProcessedTime],
    b.Processor AS [Processor],
    COALESCE(sm_phase.step_label, pl_phase.Label, b.PhaseId) AS [Phase],
    COALESCE(b.PerformMethod, N'-') AS [Status],
    COALESCE(sm_next.step_label, pl_next.Label, NULLIF(b.NextPhaseId, N''), N'-') AS [NextPhase],
    COALESCE(asg_user.FULLNAME, asg_group.GROUP_NAME, asg_group.FULLNAME, b.AssignToRaw, N'-') AS [AssignTo],
    COALESCE(NULLIF(b.BusinessStatus, N''), N'-') AS [RunningActivity],
    b.PhaseId AS [PhaseId],
    b.NextPhaseId AS [NextPhaseId],
    b.AssignToRaw AS [AssignToRaw],
    b.WorkItemId AS [WorkItemId],
    b.RecordRowId
FROM base AS b
LEFT JOIN {_step_label_values_sql('sm_phase')}
    ON sm_phase.step_id = b.PhaseId
LEFT JOIN {_step_label_values_sql('sm_next')}
    ON sm_next.step_id = b.NextPhaseId
LEFT JOIN phase_label AS pl_phase
    ON pl_phase.StepId = b.PhaseId
LEFT JOIN phase_label AS pl_next
    ON pl_next.StepId = b.NextPhaseId
OUTER APPLY (
    SELECT TOP (1) u.FULLNAME
    FROM dbo.tan_sftp_TBL_UM_USER AS u WITH (NOLOCK)
    WHERE b.AssignToRaw LIKE N'user:%'
      AND LTRIM(RTRIM(u.USER_ID)) = REPLACE(REPLACE(b.AssignToRaw, N'user:', N''), N';', N'')
    ORDER BY CASE WHEN LTRIM(RTRIM(u.PROCESSID)) = b.ProcessId THEN 0 ELSE 1 END, u.tan_row_id DESC
) AS asg_user
OUTER APPLY (
    SELECT TOP (1) g.GROUP_NAME, g.FULLNAME
    FROM dbo.tan_sftp_TBL_UM_GROUP AS g WITH (NOLOCK)
    WHERE b.AssignToRaw LIKE N'group:%'
      AND LTRIM(RTRIM(g.GROUP_ID)) = REPLACE(REPLACE(b.AssignToRaw, N'group:', N''), N';', N'')
    ORDER BY CASE WHEN LTRIM(RTRIM(g.PROCESSID)) = b.ProcessId THEN 0 ELSE 1 END, g.tan_row_id DESC
) AS asg_group
""".strip()


def build_workflow_sql() -> str:
    """SDM-style workflow cards: one row per process-record step with age + description."""
    return f"""
CREATE OR ALTER VIEW dbo.[{WORKFLOW_VIEW}] AS
WITH base AS (
    SELECT
        LTRIM(RTRIM(p.ORDERID)) AS TicketId,
        LTRIM(RTRIM(p.PROCESSID)) AS ProcessId,
        r.tan_row_id AS RecordRowId,
        TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(r.OPERATETIME)), N'')) AS OperationTime,
        NULLIF(LTRIM(RTRIM(r.OPERATORNAME)), N'') AS OperatorName,
        LTRIM(RTRIM(CONVERT(nvarchar(80), r.WORKITEMNAME))) AS PhaseId,
        LTRIM(RTRIM(CONVERT(nvarchar(80), r.NEXTSTEP))) AS NextPhaseId,
        REPLACE(NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(300), r.PERFORMMETHOD))), N''), NCHAR(160), N' ') AS PerformMethod,
        REPLACE(NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(300), r.BUSINESSSTATUS))), N''), NCHAR(160), N' ') AS BusinessStatus,
        NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(300), r.ASSIGNTO))), N'') AS AssignToRaw,
        NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(80), r.WORKITEMID))), N'') AS WorkItemId,
        ROW_NUMBER() OVER (
            PARTITION BY LTRIM(RTRIM(p.PROCESSID))
            ORDER BY
                TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(r.OPERATETIME)), N'')) DESC,
                r.tan_row_id DESC
        ) AS SeqNo,
        LAG(TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(r.OPERATETIME)), N''))) OVER (
            PARTITION BY LTRIM(RTRIM(p.PROCESSID))
            ORDER BY
                TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(r.OPERATETIME)), N'')) DESC,
                r.tan_row_id DESC
        ) AS NewerOperationTime
    FROM dbo.tan_sftp_NF_SYS_PROCESS AS p WITH (NOLOCK)
    INNER JOIN dbo.tan_sftp_NF_SYS_PROCESS_RECORD AS r WITH (NOLOCK)
        ON LTRIM(RTRIM(r.PROCESSID)) = LTRIM(RTRIM(p.PROCESSID))
    WHERE p.ORDERID LIKE N'MCI-VMR-%'
),
inferred AS (
    SELECT
        ProcessId,
        NextPhaseId AS StepId,
        LTRIM(RTRIM(
            CASE
                WHEN LOWER(LEFT(PerformMethod, 3)) = N'to '
                    THEN SUBSTRING(PerformMethod, 4, 400)
                ELSE PerformMethod
            END
        )) AS InferredLabel
    FROM base
    WHERE NextPhaseId IS NOT NULL
      AND NextPhaseId <> N''
      AND LOWER(LEFT(PerformMethod, 3)) = N'to '
),
phase_label AS (
    SELECT StepId, MAX(InferredLabel) AS Label
    FROM inferred
    WHERE NULLIF(InferredLabel, N'') IS NOT NULL
    GROUP BY StepId
),
named AS (
    SELECT
        b.*,
        COALESCE(step_map.step_label, pl.Label, b.PhaseId) AS PhaseName
    FROM base AS b
    LEFT JOIN {_step_label_values_sql('step_map')}
        ON step_map.step_id = b.PhaseId
    LEFT JOIN phase_label AS pl
        ON pl.StepId = b.PhaseId
),
enriched AS (
    SELECT
        n.*,
        CASE
            WHEN n.PerformMethod IN (
                N'Accept', N'Reject', N'Finish', N'Update', N'Create',
                N'Technical Inquiry'
            ) THEN n.PerformMethod
            WHEN n.PerformMethod LIKE N'Reject%' THEN N'Reject'
            WHEN n.PhaseName = N'Technical Inquiry'
                 AND LOWER(LEFT(n.PerformMethod, 3)) = N'to '
                THEN N'Finish'
            WHEN n.PhaseName LIKE N'Security%'
                 AND n.PerformMethod LIKE N'%Technical%'
                THEN N'Technical Inquiry'
            WHEN n.PhaseName LIKE N'Analyze%'
                 AND (
                    n.PerformMethod LIKE N'%Security%'
                    OR n.BusinessStatus LIKE N'%security%'
                 )
                THEN N'Accept'
            WHEN n.PhaseName LIKE N'Manager%'
                 AND LOWER(LEFT(n.PerformMethod, 3)) = N'to '
                THEN N'Accept'
            WHEN n.PhaseName = N'Create VMR' THEN N'Create'
            WHEN n.BusinessStatus = N'Update' THEN N'Update'
            WHEN LOWER(LEFT(n.PerformMethod, 3)) = N'to '
                THEN LTRIM(SUBSTRING(n.PerformMethod, 4, 400))
            ELSE COALESCE(n.BusinessStatus, n.PerformMethod)
        END AS OperationMode
    FROM named AS n
),
last_seq AS (
    SELECT ProcessId, MAX(SeqNo) AS MaxSeq
    FROM enriched
    GROUP BY ProcessId
),
vmr AS (
    SELECT
        d.PROCESSID,
        d.TECHVMRDESCRIPTION_,
        d.CVMRDECRIPTION_,
        ROW_NUMBER() OVER (
            PARTITION BY LTRIM(RTRIM(d.PROCESSID))
            ORDER BY d.tan_row_id DESC
        ) AS rn
    FROM dbo.tan_sftp_TBL_WFVMR_DATASOURCE AS d WITH (NOLOCK)
)
SELECT
    e.TicketId,
    e.ProcessId,
    e.SeqNo AS [#],
    e.PhaseName AS [Phase],
    CONCAT(e.PhaseName, N' submitted by ', COALESCE(e.OperatorName, N'System')) AS [StepTitle],
    e.OperationTime AS [OperationTime],
    CASE
        WHEN e.OperationTime IS NULL THEN NULL
        WHEN e.SeqNo = 1 THEN
            CONCAT(
                CAST(DATEDIFF(DAY, e.OperationTime, SYSDATETIME()) AS nvarchar(20)), N'd ',
                CAST(DATEDIFF(HOUR, e.OperationTime, SYSDATETIME()) % 24 AS nvarchar(20)), N'h ',
                CAST(DATEDIFF(MINUTE, e.OperationTime, SYSDATETIME()) % 60 AS nvarchar(20)), N'm'
            )
        WHEN e.NewerOperationTime IS NOT NULL THEN
            CONCAT(
                CAST(DATEDIFF(DAY, e.OperationTime, e.NewerOperationTime) AS nvarchar(20)), N'd ',
                CAST(DATEDIFF(HOUR, e.OperationTime, e.NewerOperationTime) % 24 AS nvarchar(20)), N'h ',
                CAST(DATEDIFF(MINUTE, e.OperationTime, e.NewerOperationTime) % 60 AS nvarchar(20)), N'm'
            )
        ELSE NULL
    END AS [StepAge],
    e.OperatorName AS [OperatorName],
    CAST(NULL AS nvarchar(40)) AS [MobilePhone],
    N'ROOT' AS [Department],
    e.OperationMode AS [OperationMode],
    COALESCE(asg_user.FULLNAME, asg_group.GROUP_NAME, asg_group.FULLNAME, e.AssignToRaw) AS [AssignTo],
    COALESCE(
        NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(max), step_desc.STRINGVALUE))), N''),
        CASE
            WHEN e.PhaseName LIKE N'Security%' OR e.PhaseName LIKE N'Technical%'
                THEN NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(max), d.TECHVMRDESCRIPTION_))), N'')
        END,
        CASE WHEN e.SeqNo = ls.MaxSeq
            THEN NULLIF(LTRIM(RTRIM(CONVERT(nvarchar(max), d.CVMRDECRIPTION_))), N'')
        END
    ) AS [Description],
    e.PerformMethod AS [StatusRaw],
    e.PhaseId,
    e.NextPhaseId,
    e.WorkItemId,
    e.RecordRowId
FROM enriched AS e
INNER JOIN last_seq AS ls
    ON ls.ProcessId = e.ProcessId
LEFT JOIN vmr AS d
    ON LTRIM(RTRIM(d.PROCESSID)) = e.ProcessId
   AND d.rn = 1
OUTER APPLY (
    -- Prefer the longest free-text form value for this workitem (comments).
    SELECT TOP (1) ds.STRINGVALUE
    FROM dbo.tan_sftp_TBL_DATASTORE AS ds WITH (NOLOCK)
    WHERE ds.PROCESSID = e.ProcessId
      AND ds.WORKITEMINDEX = e.WorkItemId
      AND ds.FIELDID NOT LIKE N'%[^0-9]%'
      AND LEN(ds.STRINGVALUE) >= 8
      AND CHARINDEX(N' ', ds.STRINGVALUE) > 0
      AND ds.STRINGVALUE NOT LIKE N'user:%'
      AND ds.STRINGVALUE NOT LIKE N'group:%'
      AND ds.STRINGVALUE NOT LIKE N'NEW_TABLE_%'
    ORDER BY LEN(ds.STRINGVALUE) DESC, ds.tan_row_id DESC
) AS step_desc
OUTER APPLY (
    SELECT TOP (1) u.FULLNAME
    FROM dbo.tan_sftp_TBL_UM_USER AS u WITH (NOLOCK)
    WHERE e.AssignToRaw LIKE N'user:%'
      AND LTRIM(RTRIM(u.USER_ID)) = REPLACE(REPLACE(e.AssignToRaw, N'user:', N''), N';', N'')
    ORDER BY CASE WHEN LTRIM(RTRIM(u.PROCESSID)) = e.ProcessId THEN 0 ELSE 1 END, u.tan_row_id DESC
) AS asg_user
OUTER APPLY (
    SELECT TOP (1) g.GROUP_NAME, g.FULLNAME
    FROM dbo.tan_sftp_TBL_UM_GROUP AS g WITH (NOLOCK)
    WHERE e.AssignToRaw LIKE N'group:%'
      AND LTRIM(RTRIM(g.GROUP_ID)) = REPLACE(REPLACE(e.AssignToRaw, N'group:', N''), N';', N'')
    ORDER BY CASE WHEN LTRIM(RTRIM(g.PROCESSID)) = e.ProcessId THEN 0 ELSE 1 END, g.tan_row_id DESC
) AS asg_group
""".strip()


def ensure_option_dim() -> None:
    with connection.cursor() as cur:
        cur.execute("SELECT OBJECT_ID(N'dbo.tan_dim_formconf_option', N'U')")
        if cur.fetchone()[0]:
            return
    from .dw_studio.datasource_option_labels import ensure_formconf_option_dim

    ensure_formconf_option_dim()


def _ensure_support_indexes() -> None:
    stmts = [
        """
        IF NOT EXISTS (
            SELECT 1 FROM sys.indexes i
            INNER JOIN sys.tables t ON t.object_id = i.object_id
            WHERE t.name = N'tan_sftp_NF_SYS_PROCESS' AND i.name = N'IX_tan_vmr_process_orderid'
        )
            CREATE NONCLUSTERED INDEX IX_tan_vmr_process_orderid
                ON dbo.tan_sftp_NF_SYS_PROCESS (ORDERID)
                INCLUDE (PROCESSID, TITLE, PROCESSSTATUS, CREATETIME, ENDTIME);
        """,
        """
        IF NOT EXISTS (
            SELECT 1 FROM sys.indexes i
            INNER JOIN sys.tables t ON t.object_id = i.object_id
            WHERE t.name = N'tan_sftp_NF_SYS_PROCESS_RECORD' AND i.name = N'IX_tan_vmr_record_process'
        )
            CREATE NONCLUSTERED INDEX IX_tan_vmr_record_process
                ON dbo.tan_sftp_NF_SYS_PROCESS_RECORD (PROCESSID)
                INCLUDE (OPERATETIME, OPERATORNAME, WORKITEMNAME, NEXTSTEP, PERFORMMETHOD, BUSINESSSTATUS, ASSIGNTO, WORKITEMID);
        """,
        """
        IF NOT EXISTS (
            SELECT 1 FROM sys.indexes i
            INNER JOIN sys.tables t ON t.object_id = i.object_id
            WHERE t.name = N'tan_sftp_TBL_DATASTORE' AND i.name = N'IX_tan_vmr_datastore_process'
        )
            CREATE NONCLUSTERED INDEX IX_tan_vmr_datastore_process
                ON dbo.tan_sftp_TBL_DATASTORE (PROCESSID)
                INCLUDE (FIELDID);
        """,
        """
        IF NOT EXISTS (
            SELECT 1 FROM sys.indexes i
            INNER JOIN sys.tables t ON t.object_id = i.object_id
            WHERE t.name = N'tan_sftp_TBL_WFVMR_DATASOURCE' AND i.name = N'IX_tan_vmr_ds_process'
        )
            CREATE NONCLUSTERED INDEX IX_tan_vmr_ds_process
                ON dbo.tan_sftp_TBL_WFVMR_DATASOURCE (PROCESSID);
        """,
    ]
    with connection.cursor() as cur:
        for sql in stmts:
            try:
                cur.execute(sql)
            except Exception as exc:
                logger.warning('VMR view support index skipped: %s', exc)


def deploy_vmr_ticket_views() -> dict[str, Any]:
    ensure_option_dim()
    _ensure_support_indexes()
    results = {}
    with connection.cursor() as cur:
        for name, builder in (
            (BASIC_VIEW, build_basicinfo_sql),
            (RECORDS_VIEW, build_records_sql),
            (WORKFLOW_VIEW, build_workflow_sql),
        ):
            sql = builder()
            cur.execute(sql)
            results[name] = 'ok'
            logger.info('Deployed %s', name)
    return {
        'ok': True,
        'views': results,
        'sample_filter': "TicketId = N'MCI-VMR-20260801-00004'",
    }
