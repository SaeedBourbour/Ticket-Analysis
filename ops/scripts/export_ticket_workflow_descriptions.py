# -*- coding: utf-8 -*-
"""Export workflow descriptions for tickets from local TAN SFTP tables.

Primary source: TBL_WF*_DATASOURCE *DESC* columns (same as Ticket Analysis UI).
Also includes process-record steps (WORKITEMNAME / PERFORMMETHOD) for path context.
"""
from __future__ import annotations

import json
import os
import sys
import traceback

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "ServiceManager.settings")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
django.setup()

from django.db import connection  # noqa: E402
from services.ticket_analysis_new_workflow_page import (  # noqa: E402
    _fetch_datasource_descriptions,
    fetch_workflow_path,
)

TICKETS = [
    "MCI-NR-20261027-00002",
    "MCI-NR-20261025-00010",
    "MCI-NR-20261025-00009",
    "MCI-NR-20261025-00006",
    "MCI-NR-20261025-00005",
    "MCI-NR-20261025-00004",
    "MCI-NR-20261025-00003",
    "MCI-NR-20261025-00002",
    "MCI-NR-20261025-00001",
    "MCI-NR-20261024-00030",
    "MCI-OSR-20261024-00018",
    "MCI-NR-20261024-00028",
    "MCI-NR-20261024-00024",
    "MCI-NR-20261024-00019",
    "MCI-NR-20261021-00005",
    "MCI-NR-20261020-00018",
    "MCI-NR-20261019-00013",
    "MCI-NR-20261018-00007",
    "MCI-NR-20261018-00005",
    "MCI-NR-20261014-00023",
    "MCI-NR-20261014-00022",
    "MCI-NR-20261014-00021",
    "MCI-NR-20261014-00004",
    "MCI-NR-20261014-00003",
    "MCI-NR-20261014-00002",
    "MCI-NR-20261014-00001",
    "MCI-NR-20261013-00007",
    "MCI-NR-20261010-00022",
    "MCI-NR-20261005-00017",
    "MCI-NR-20260919-00016",
    "MCI-NR-20260919-00015",
    "MCI-NR-20260913-00007",
    "MCI-NR-20260909-00004",
    "MCI-NR-20260831-00007",
    "MCI-NR-20260831-00005",
    "MCI-NR-20260825-00013",
    "MCI-NR-20260819-00025",
    "MCI-NR-20260714-00008",
    "MCI-IGR-20260615-00002",
    "MCI-IGR-20260610-00020",
    "MCI-IGR-20260610-00013",
    "MCI-IGR-20260610-00012",
    "MCI-NR-20260512-00005",
    "MCI-OSR-20260509-00006",
    "MCI-NR-20260503-00006",
    "MCI-NR-20260429-00006",
    "MCI-NR-20260411-00004",
    "MCI-NR-20260407-00001",
    "MCI-PRJ-20251230-00105",
    "MCI-NR-20251229-00012",
    "MCI-NR-20251011-00001",
]

OUT = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "tmp_workflow_descriptions.json")
)


def _ts(value) -> str | None:
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        try:
            return value.isoformat(sep=" ")
        except TypeError:
            return value.isoformat()
    text = str(value).strip()
    return text or None


def _raw_steps(process_id: str) -> list[dict]:
    with connection.cursor() as c:
        c.execute(
            """
            SELECT OPERATETIME, WORKITEMNAME, PERFORMMETHOD, NEXTSTEP, OPERATORNAME,
                   ASSIGNTO, MEMO, BUSINESSSTATUS, STEPID
            FROM dbo.tan_sftp_NF_SYS_PROCESS_RECORD WITH (NOLOCK)
            WHERE PROCESSID = %s
            ORDER BY TRY_CONVERT(datetime2, NULLIF(LTRIM(RTRIM(OPERATETIME)), N'')),
                     STEPID, tan_row_id
            """,
            [process_id],
        )
        rows = []
        for i, row in enumerate(c.fetchall(), start=1):
            rows.append(
                {
                    "seq_no": i,
                    "operate_time": _ts(row[0]),
                    "workitem_name": (row[1] or "").strip() or None,
                    "perform_method": (row[2] or "").strip() or None,
                    "next_step": (row[3] or "").strip() or None,
                    "operator_name": (row[4] or "").strip() or None,
                    "assign_to": (row[5] or "").strip() or None,
                    "memo": (row[6] or "").strip() or None,
                    "business_status": (row[7] or "").strip() or None,
                    "step_id": row[8],
                }
            )
        return rows


def main() -> None:
    tickets_out = []
    missing = []
    errors = []
    with_desc = 0
    total_desc = 0

    for tid in TICKETS:
        try:
            payload = fetch_workflow_path(tid)
        except Exception as exc:
            errors.append({"ticket_id": tid, "error": str(exc), "trace": traceback.format_exc()[-600:]})
            tickets_out.append({"ticket_id": tid, "found": False, "error": str(exc), "descriptions": [], "workflow_steps": []})
            continue

        ticket = (payload or {}).get("ticket")
        if not ticket:
            missing.append(tid)
            tickets_out.append({"ticket_id": tid, "found": False, "descriptions": [], "workflow_steps": []})
            continue

        process_id = str(ticket.get("process_id") or "").strip()
        ticket_type = str(ticket.get("ticket_type") or "").strip()

        # Descriptions from UI path (already attached) + direct datasource fetch as backup.
        descriptions = []
        seen = set()
        for d in ticket.get("descriptions") or []:
            text = (d.get("text") or "").strip()
            if not text:
                continue
            key = ((d.get("field") or ""), text)
            if key in seen:
                continue
            seen.add(key)
            descriptions.append(
                {
                    "field": d.get("field") or "",
                    "label": d.get("label") or d.get("field") or "Description",
                    "source": d.get("source") or "datasource",
                    "text": text,
                }
            )
        if process_id:
            for d in _fetch_datasource_descriptions(process_id, ticket_type):
                text = (d.get("text") or "").strip()
                if not text:
                    continue
                key = ((d.get("field") or ""), text)
                if key in seen:
                    continue
                seen.add(key)
                descriptions.append(
                    {
                        "field": d.get("field") or "",
                        "label": d.get("label") or d.get("field") or "Description",
                        "source": d.get("source") or "datasource",
                        "text": text,
                    }
                )

        workflow_steps = _raw_steps(process_id) if process_id else []
        # Prefer UI steps if present (with attached description texts).
        ui_steps = []
        for s in ticket.get("steps") or []:
            texts = []
            for d in s.get("descriptions") or []:
                text = (d.get("text") or "").strip()
                if text:
                    texts.append({"label": d.get("label") or "", "field": d.get("field") or "", "text": text})
            primary = (s.get("description") or "").strip()
            if primary and not any(x["text"] == primary for x in texts):
                texts.insert(0, {"label": "Description", "field": "", "text": primary})
            ui_steps.append(
                {
                    "seq_no": s.get("seq_no"),
                    "step": s.get("step"),
                    "operator": s.get("operator"),
                    "operation_time": s.get("operation_time_display"),
                    "descriptions": texts,
                }
            )

        if descriptions:
            with_desc += 1
        total_desc += len(descriptions)

        tickets_out.append(
            {
                "ticket_id": tid,
                "found": True,
                "process_id": process_id,
                "ticket_type": ticket_type,
                "title": ticket.get("title"),
                "status": ticket.get("status"),
                "workflow_name": ticket.get("workflow"),
                "description_count": len(descriptions),
                "descriptions": descriptions,
                "workflow_step_count": len(workflow_steps),
                "workflow_steps": workflow_steps,
                "ui_steps": ui_steps,
            }
        )

    payload = {
        "source": (
            "local WF: tan_sftp_NF_SYS_PROCESS + tan_sftp_TBL_WF*_DATASOURCE (*DESC*) "
            "+ tan_sftp_NF_SYS_PROCESS_RECORD (path)"
        ),
        "ticket_count": len(TICKETS),
        "tickets_found": len(TICKETS) - len(missing) - len(errors),
        "tickets_missing": missing,
        "tickets_errors": errors,
        "tickets_with_descriptions": with_desc,
        "total_description_rows": total_desc,
        "tickets": tickets_out,
    }
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print("wrote", OUT)
    print(
        f"found={payload['tickets_found']}/{payload['ticket_count']} "
        f"with_desc={with_desc} total_desc={total_desc} missing={missing}"
    )


if __name__ == "__main__":
    main()
