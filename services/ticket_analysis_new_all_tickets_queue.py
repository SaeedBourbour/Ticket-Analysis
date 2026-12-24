"""All Tickets queue: Running at ICS-SM-REQUESTANALYZE after Manager Approve + Analyze 1 steps."""

from __future__ import annotations



from typing import Any



from .ticket_analysis_new_import import QUEUE_GROUP_NAMES, _clean

from .ticket_analysis_new_relational import existing_storage_table, sql_ident



PERFORM_TO_MANAGER_APPROVE = 'to manager approve'

PERFORM_TO_ANALYZE_1 = 'to analyze 1'





def _norm_perform(value: Any) -> str:

    return _clean(value).casefold().replace('_', ' ')





def workflow_events_match_all_tickets_queue(events: list[dict[str, str]]) -> bool:

    """

    Ticket history must include PERFORMMETHOD *To Manager Approve* and *To Analyze 1*.

    Full NF_SYS_PROCESS_RECORD exports have many rows per ticket — not exactly two.

    """

    if not events:

        return False

    methods = [_norm_perform(row.get('PERFORMMETHOD')) for row in events]

    has_manager = any(PERFORM_TO_MANAGER_APPROVE in m for m in methods)

    has_analyze = any(PERFORM_TO_ANALYZE_1 in m for m in methods)

    return has_manager and has_analyze





def _sql_norm_perform(field_sql: str) -> str:

    return (

        f"LOWER(REPLACE(LTRIM(RTRIM(ISNULL({field_sql}, N''))), N'_', N' '))"

    )





def sql_queue_two_step_cte(rec_table_quoted: str) -> str:

    """CTE ``queue_two_step(process_id)`` — use inside combined SQL views."""

    perform = _sql_norm_perform('r.PERFORMMETHOD')

    return f"""

    queue_two_step AS (

        SELECT LTRIM(RTRIM(r.PROCESSID)) AS process_id

        FROM dbo.{rec_table_quoted} AS r

        WHERE NULLIF(LTRIM(RTRIM(r.PROCESSID)), N'') IS NOT NULL

        GROUP BY LTRIM(RTRIM(r.PROCESSID))

        HAVING SUM(

               CASE WHEN {perform} LIKE N'%to manager approve%' THEN 1 ELSE 0 END

           ) >= 1

           AND SUM(

               CASE WHEN {perform} LIKE N'%to analyze 1%' THEN 1 ELSE 0 END

           ) >= 1

    )

    """.strip()





def sql_um_groups_cte(*, existing_tables: set[str] | None) -> str | None:

    table = (

        existing_storage_table('TBL_UM_GROUP.csv')

        if existing_tables is not None

        else None

    )

    if not table:

        return None

    gt = sql_ident(table)

    return f"""

    tan_um_groups AS (

        SELECT CAST(g.[GROUP_ID] AS NVARCHAR(64)) AS group_id,

               LTRIM(RTRIM(g.[GROUP_NAME])) AS group_name

        FROM dbo.{gt} AS g

        WHERE NULLIF(LTRIM(RTRIM(g.[GROUP_NAME])), N'') IS NOT NULL

    )

    """.strip()





def _queue_name_like_clauses(expr: str) -> str:

    clauses = [

        f"LOWER({expr}) LIKE N'%{name}%'"

        for name in sorted(QUEUE_GROUP_NAMES, key=len, reverse=True)

    ]

    return ' OR '.join(clauses)





def sql_field_matches_queue_principal(field_sql: str, *, use_um_groups: bool) -> str:

    """Match Python ``_is_queue_principal`` / workflow assign checks (text + group:id)."""

    expr = f"LTRIM(RTRIM(ISNULL({field_sql}, N'')))"

    text_match = _queue_name_like_clauses(expr)

    if not use_um_groups:

        return f'({text_match})'

    return f"""(

      {text_match}

      OR EXISTS (

          SELECT 1 FROM tan_um_groups AS ug

          WHERE (

              LOWER({expr}) LIKE N'%group:%' + ug.group_id + N'%'

              OR LOWER({expr}) LIKE N'%group:' + ug.group_id + N'%'

          )

          AND ({_queue_name_like_clauses('LTRIM(RTRIM(ISNULL(ug.group_name, N\'\')))')})

      )

    )"""





def sql_process_assigned_to_request_analyze_queue(

    proc_alias: str,

    rec_table_quoted: str,

    *,

    use_um_groups: bool,

) -> str:

    participant = f'{proc_alias}.PARTICIPANT'

    participant_match = sql_field_matches_queue_principal(participant, use_um_groups=use_um_groups)

    step_text = (

        f"LTRIM(RTRIM(w.OPERATORNAME)) + N' ' + LTRIM(RTRIM(w.WORKITEMNAME)) + N' ' "

        f"+ LTRIM(RTRIM(w.NEXTSTEP)) + N' ' + LTRIM(RTRIM(w.MEMO))"

    )

    wf_match = f"""EXISTS (

        SELECT 1 FROM dbo.{rec_table_quoted} AS w

        WHERE LTRIM(RTRIM(w.PROCESSID)) = LTRIM(RTRIM({proc_alias}.PROCESSID))

          AND (

              {sql_field_matches_queue_principal('w.ASSIGNTO', use_um_groups=use_um_groups)}

              OR {sql_field_matches_queue_principal(step_text, use_um_groups=use_um_groups)}

          )

    )"""

    return f'({participant_match} OR {wf_match})'


