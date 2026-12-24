"""Fast SQL Server reporting views over the atomically published TAN batch.

The raw ``tan_sftp_*`` tables remain the audit/mirror layer. User-facing views
read the normalized Django projections so page loads do not execute window
functions over every wide CSV row on each request.
"""
from __future__ import annotations


def _active_batch_cte() -> str:
    return """
active_batch AS (
    SELECT TOP (1) NULLIF(LTRIM(RTRIM([active_batch_id])), N'') AS batch_id
    FROM dbo.[ticket_analysis_new_config] WITH (NOLOCK)
    WHERE NULLIF(LTRIM(RTRIM([active_batch_id])), N'') IS NOT NULL
    ORDER BY [id]
)
""".strip()


def _service_catalog_sql(alias: str = 't') -> str:
    return f"""
CASE UPPER(LTRIM(RTRIM({alias}.[ticket_type])))
    WHEN N'NR'  THEN N'Network Requests'
    WHEN N'NSI' THEN N'Network Security Requests'
    WHEN N'VDI' THEN N'VDI Requests'
    WHEN N'VMR' THEN N'VM Requests'
    WHEN N'PMR' THEN N'Physical Machine Requests'
    WHEN N'PSR' THEN N'Platform Service Requests'
    WHEN N'OSR' THEN N'Operational Service Requests'
    WHEN N'OPS' THEN N'OpenShift Requests'
    WHEN N'PMP' THEN N'PMP Requests'
    WHEN N'ZBX' THEN N'Zabbix Requests'
    WHEN N'DR'  THEN N'DR Requests'
    ELSE CONCAT(UPPER(LTRIM(RTRIM({alias}.[ticket_type]))), N' Requests')
END
""".strip()


def _workflow_name_sql(alias: str = 't') -> str:
    return f"""
CASE UPPER(LTRIM(RTRIM({alias}.[ticket_type])))
    WHEN N'NR'  THEN N'Network Request'
    WHEN N'NSI' THEN N'Network Security'
    WHEN N'VDI' THEN N'VDI Allocation'
    WHEN N'VMR' THEN N'VM Allocation'
    WHEN N'PMR' THEN N'Physical Machine'
    WHEN N'PSR' THEN N'Platform Service'
    WHEN N'OSR' THEN N'Operational Service'
    WHEN N'OPS' THEN N'OpenShift'
    ELSE UPPER(LTRIM(RTRIM({alias}.[ticket_type])))
END
""".strip()


def build_fast_ticket_workflow_sql() -> str:
    """One normalized row per current ticket (all statuses/types)."""
    service_catalog = _service_catalog_sql('t')
    workflow_name = _workflow_name_sql('t')
    return f"""
WITH {_active_batch_cte()}
SELECT
    t.[ticket_id] AS TicketId,
    t.[title] AS Title,
    t.[manager] AS Manager,
    t.[creator] AS Creator,
    t.[created_at_source] AS CreateDateGregorian,
    CONVERT(NVARCHAR(19), t.[created_at_source], 120) AS CreateDateGregorianText,
    t.[ticket_type] AS TicketType,
    t.[process_id] AS ProcessId,
    t.[source_table] AS SourceTable,
    t.[status_bucket] AS StatusBucket,
    t.[assignee] AS CurrentParticipant,
    t.[project_name] AS ProjectName,
    t.[request_type] AS RequestType,
    {service_catalog} AS ServiceCatalog,
    {workflow_name} AS WorkflowName,
    t.[last_modified_at] AS LastModifiedAt,
    t.[batch_id] AS BatchId
FROM dbo.[ticket_analysis_new_imported_ticket] AS t WITH (NOLOCK)
INNER JOIN active_batch AS b ON b.batch_id = t.[batch_id]
WHERE NULLIF(LTRIM(RTRIM(t.[ticket_id])), N'') IS NOT NULL
""".strip()


def build_fast_all_tickets_queue_sql() -> str:
    """Current unassigned All Tickets queue; assignment removes the row."""
    return f"""
-- Eligibility was computed from To Manager Approve + To Analyze 1 and
-- ICS-SM-REQUESTANALYZE / ISM-SM-REQUESTANALYZE assignment during import.
WITH {_active_batch_cte()}
SELECT
    t.[ticket_id] AS TicketId,
    t.[title] AS Title,
    t.[manager] AS Manager,
    t.[creator] AS Creator,
    t.[created_at_source] AS CreateDateGregorian,
    CONVERT(NVARCHAR(19), t.[created_at_source], 120) AS CreateDateGregorianText,
    t.[ticket_type] AS TicketType,
    t.[process_id] AS ProcessId,
    t.[source_table] AS SourceTable,
    t.[status_bucket] AS StatusBucket,
    t.[assignee] AS CurrentParticipant,
    t.[project_name] AS ProjectName,
    t.[request_type] AS RequestType,
    t.[last_modified_at] AS LastModifiedAt,
    t.[batch_id] AS BatchId
FROM dbo.[ticket_analysis_new_imported_ticket] AS t WITH (NOLOCK)
INNER JOIN active_batch AS b ON b.batch_id = t.[batch_id]
WHERE t.[queue_eligible] = 1
  AND LOWER(LTRIM(RTRIM(t.[status_bucket]))) = N'running'
  AND NULLIF(LTRIM(RTRIM(t.[ticket_id])), N'') IS NOT NULL
  AND NOT EXISTS (
      SELECT 1
      FROM dbo.[ticket_analysis_new_pickup] AS p WITH (NOLOCK)
      WHERE p.[ticket_id] = t.[ticket_id]
        AND p.[status] = N'active'
  )
""".strip()


def build_fast_ticket_steps_sql(*, ticket_type: str | None = None) -> str:
    """One report row per workflow event with the business columns requested."""
    filter_sql = ''
    code = (ticket_type or '').strip().upper()
    if code:
        safe_code = code.replace("'", "''")
        filter_sql = f"\n  AND UPPER(LTRIM(RTRIM(t.[ticket_type]))) = N'{safe_code}'"
    service_catalog = _service_catalog_sql('t')
    workflow_name = _workflow_name_sql('t')
    return f"""
WITH {_active_batch_cte()},
step_base AS (
    SELECT
        e.*,
        ROW_NUMBER() OVER (
            PARTITION BY e.[batch_id], e.[process_id]
            ORDER BY e.[operation_time], e.[id]
        ) AS step_no,
        ROW_NUMBER() OVER (
            PARTITION BY e.[batch_id], e.[process_id]
            ORDER BY e.[operation_time] DESC, e.[id] DESC
        ) AS step_rev,
        LAG(e.[operation_time]) OVER (
            PARTITION BY e.[batch_id], e.[process_id]
            ORDER BY e.[operation_time], e.[id]
        ) AS previous_step_time,
        MAX(e.[operation_time]) OVER (
            PARTITION BY e.[batch_id], e.[process_id]
        ) AS last_step_time
    FROM dbo.[ticket_analysis_new_workflow_event] AS e WITH (NOLOCK)
    INNER JOIN active_batch AS b ON b.batch_id = e.[batch_id]
)
SELECT
    t.[ticket_id] AS [Ticket ID],
    t.[title] AS [Title],
    {service_catalog} AS [Service Catalog],
    {workflow_name} AS [Workflow Name],
    t.[ticket_type] AS [Ticket Type],
    t.[project_name] AS [Project Name],
    t.[created_at_source] AS [Create Time],
    CAST(N'' AS NVARCHAR(32)) AS [Create Time (Jalali)],
    t.[status_bucket] AS [Current Status],
    t.[assignee] AS [Current Assignee],
    e.[perform_method] AS [Action],
    e.[workitem_name] AS [Phase],
    e.[business_status] AS [Status],
    e.[next_step] AS [Next Phase],
    e.[assign_to_display] AS [Assign To],
    CASE
        WHEN t.[status_bucket] = N'Running' AND e.step_rev = 1
            THEN COALESCE(NULLIF(e.[perform_method], N''), NULLIF(e.[next_step], N''), e.[workitem_name])
        ELSE N''
    END AS [Running Activity],
    t.[manager] AS [Manager],
    e.previous_step_time AS [Start Time],
    CAST(N'' AS NVARCHAR(32)) AS [Start Time (Jalali)],
    e.[operation_time] AS [End Time],
    CAST(N'' AS NVARCHAR(32)) AS [End Time (Jalali)],
    e.last_step_time AS [Last Step Time],
    CAST(N'' AS NVARCHAR(32)) AS [Last Step Time (Jalali)],
    CAST(CASE WHEN e.step_rev = 1 THEN 1 ELSE 0 END AS BIT) AS [Last Step Flag],
    CASE WHEN t.[status_bucket] = N'Completed' THEN t.[closed_at_source] END AS [Finish Time],
    CAST(N'' AS NVARCHAR(32)) AS [Finish Time (Jalali)],
    CASE
        WHEN e.previous_step_time IS NULL THEN 0
        WHEN e.step_rev = 1 AND t.[status_bucket] = N'Running'
            THEN DATEDIFF(SECOND, e.previous_step_time, SYSDATETIME())
        ELSE DATEDIFF(SECOND, e.previous_step_time, e.[operation_time])
    END AS [Step Age],
    DATEDIFF(
        SECOND,
        t.[created_at_source],
        CASE
            WHEN t.[status_bucket] = N'Completed'
                THEN COALESCE(t.[closed_at_source], e.last_step_time)
            ELSE SYSDATETIME()
        END
    ) AS [Age],
    e.step_no AS [Step Number],
    t.[request_type] AS [Request Type],
    t.[process_id] AS [Process ID],
    t.[batch_id] AS [Batch ID]
FROM step_base AS e
INNER JOIN dbo.[ticket_analysis_new_imported_ticket] AS t WITH (NOLOCK)
    ON t.[batch_id] = e.[batch_id]
   AND t.[process_id] = e.[process_id]
WHERE NULLIF(LTRIM(RTRIM(t.[ticket_id])), N'') IS NOT NULL{filter_sql}
""".strip()


def build_fast_qa_eligible_sql(*, minimum_queue_steps: int = 2) -> str:
    """Ticket-level QA pool with queue movement timestamps and dwell duration."""
    minimum_queue_steps = max(1, int(minimum_queue_steps))
    queue_text = """
LOWER(REPLACE(
    CONCAT(
        ISNULL(e.[assign_to_raw], N''), N' ',
        ISNULL(e.[assign_to_display], N''), N' ',
        ISNULL(e.[workitem_name], N''), N' ',
        ISNULL(e.[next_step], N''), N' ',
        ISNULL(e.[perform_method], N''), N' ',
        ISNULL(e.[operator_name], N''), N' ',
        ISNULL(e.[memo], N'')
    ),
    N'_', N''
))
""".strip()
    return f"""
WITH {_active_batch_cte()},
ordered AS (
    SELECT
        e.[batch_id],
        e.[process_id],
        e.[operation_time],
        e.[id],
        ROW_NUMBER() OVER (
            PARTITION BY e.[batch_id], e.[process_id]
            ORDER BY e.[operation_time], e.[id]
        ) AS step_no,
        CASE
            WHEN {queue_text} LIKE N'%ics-sm-requestanalyze%'
              OR {queue_text} LIKE N'%ism-sm-requestanalyze%'
            THEN 1 ELSE 0
        END AS is_queue_step
    FROM dbo.[ticket_analysis_new_workflow_event] AS e WITH (NOLOCK)
    INNER JOIN active_batch AS b ON b.batch_id = e.[batch_id]
),
queue_stats AS (
    SELECT
        [batch_id],
        [process_id],
        SUM(is_queue_step) AS queue_step_count,
        MIN(CASE WHEN is_queue_step = 1 THEN [operation_time] END) AS queue_entered_at,
        MAX(CASE WHEN is_queue_step = 1 THEN [operation_time] END) AS queue_last_activity_at,
        MAX(CASE WHEN is_queue_step = 1 THEN step_no END) AS last_queue_step_no
    FROM ordered
    GROUP BY [batch_id], [process_id]
),
movement AS (
    SELECT
        q.*,
        MIN(o.[operation_time]) AS first_step_after_queue
    FROM queue_stats AS q
    LEFT JOIN ordered AS o
      ON o.[batch_id] = q.[batch_id]
     AND o.[process_id] = q.[process_id]
     AND o.step_no > q.last_queue_step_no
    GROUP BY
        q.[batch_id], q.[process_id], q.queue_step_count,
        q.queue_entered_at, q.queue_last_activity_at, q.last_queue_step_no
)
SELECT
    t.[ticket_id] AS [Ticket ID],
    t.[title] AS [Title],
    t.[ticket_type] AS [Ticket Type],
    t.[project_name] AS [Project Name],
    t.[request_type] AS [Request Type],
    t.[status_bucket] AS [Current Status],
    t.[assignee] AS [Current Assignee],
    t.[manager] AS [Manager],
    t.[creator] AS [Creator],
    t.[created_at_source] AS [Create Time],
    m.queue_step_count AS [Request Analyze Step Count],
    m.queue_entered_at AS [Request Analyze Entered At],
    m.queue_last_activity_at AS [Request Analyze Last Activity At],
    m.first_step_after_queue AS [Request Analyze Exited At],
    DATEDIFF(
        SECOND,
        m.queue_entered_at,
        COALESCE(m.first_step_after_queue, m.queue_last_activity_at, SYSDATETIME())
    ) AS [Request Analyze Dwell Seconds],
    COALESCE(m.first_step_after_queue, m.queue_last_activity_at) AS [Movement Time],
    t.[process_id] AS [Process ID],
    t.[batch_id] AS [Batch ID]
FROM movement AS m
INNER JOIN dbo.[ticket_analysis_new_imported_ticket] AS t WITH (NOLOCK)
    ON t.[batch_id] = m.[batch_id]
   AND t.[process_id] = m.[process_id]
WHERE m.queue_step_count >= {minimum_queue_steps}
  AND (
      m.first_step_after_queue IS NOT NULL
      OR LOWER(LTRIM(RTRIM(t.[status_bucket]))) = N'completed'
  )
""".strip()
