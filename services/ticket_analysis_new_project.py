"""Resolve ticket project display names from SDM workflow datasource tables."""
from __future__ import annotations

import logging
import re
from collections import defaultdict
from typing import Any

from .ticket_analysis_lookup import normalize_ticket_id
from .ticket_analysis_sdm_import import _cell

logger = logging.getLogger(__name__)

PROJECT_LOOKUP_CHUNK = 80

# ticket_type -> (base table, optional P2 table, candidate project columns on P2/base)
WF_PROJECT_SOURCES: dict[str, tuple[str, str | None, tuple[str, ...]]] = {
    'VMR': ('TBL_WFVMR_DATASOURCE', 'TBL_WFVMR_DATASOURCE__P2', ('CVMRPROJECTNAME', 'CVMROTHERPROJECTNAME')),
    'NR': ('TBL_WFNR_DATASOURCE', 'TBL_WFNR_DATASOURCE__P2', ('CNRPROJECTNAME', 'CNRPROJECTCUSTOM')),
    'NSI': ('TBL_WFNSI_DATASOURCE', None, ('CNSIPROJECTNAME', 'CNSIOTHERPROJECT')),
    'PMR': ('TBL_WFPMR_DATASOURCE', 'TBL_WFPMR_DATASOURCE__P2', ('CPMRPROJECTNAME',)),
    'OPS': ('TBL_WFOPS_DATASOURCE', None, ('COPCPROJECTNAME', 'CROCPPROJECTNAME', 'COPCOTHERPROJECTNAME')),
    'OSR': ('TBL_WFOSR_DATASOURCE', None, ('COSRRELATEDPROJECT',)),
    'PSR': ('TBL_WFPSR_DATASOURCE', None, ('CPSRPROJECTCUSTOM',)),
}

PROJECT_NAME_REJECT = frozenset({
    'approved', 'approve', 'accept', 'accepted', 'reject', 'rejected', 'running',
    'completed', 'aborted', 'pending', 'yes', 'no', 'none', 'null', 'ok', 'cc',
    'skip', 'test', "it's approved", 'تایید',
})

APPROVAL_PHRASE_RE = re.compile(
    r'(مورد\s*تایید|approved|with\s+regards|با\s+سلام|خواهشمند\s*است|تسریع\s*گردد)',
    re.I,
)
UUID_RE = re.compile(
    r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$',
    re.I,
)
IPish_RE = re.compile(r'^\d{1,3}(?:\.\d{1,3}){3}(?:\s|$)')


def _looks_like_garbage_project(raw: str, *, title: str = '') -> bool:
    text = _cell(raw)
    if not text:
        return True
    if title and text.lower() == title.lower():
        return True
    lowered = text.lower()
    if lowered in PROJECT_NAME_REJECT:
        return True
    if len(text) <= 3 and text.isascii():
        return True
    if '\n' in text or '\r' in text:
        return True
    if APPROVAL_PHRASE_RE.search(text):
        return True
    if UUID_RE.match(text):
        return True
    if IPish_RE.match(text):
        return True
    return False


def normalize_project_display(project_name: str | None, title: str | None = None) -> str:
    """Hide bogus SDM project values (approval notes, duplicate title, etc.)."""
    proj = _cell(project_name)
    if _looks_like_garbage_project(proj, title=title or ''):
        return '—'
    return proj


def _pick_project_from_cells(values: list[str], *, title: str = '') -> str:
    for raw in values:
        text = normalize_project_display(raw, title)
        if text != '—':
            return text
    return ''


def _fetch_project_map_for_type(
    conn,
    ticket_type: str,
    *,
    process_ids: list[str],
    ticket_ids: list[str],
) -> dict[str, str]:
    spec = WF_PROJECT_SOURCES.get((ticket_type or '').upper())
    if not spec:
        return {}

    base, p2, cols = spec
    if not cols:
        return {}

    out: dict[str, str] = {}
    keys = sorted({
        *(p for p in process_ids if p),
        *(normalize_ticket_id(t) for t in ticket_ids if normalize_ticket_id(t)),
    })
    if not keys:
        return out

    col_sql = ', '.join(f'[{c}]' for c in cols)
    for start in range(0, len(keys), PROJECT_LOOKUP_CHUNK):
        chunk = keys[start:start + PROJECT_LOOKUP_CHUNK]
        placeholders = ', '.join(['%s'] * len(chunk))
        if p2:
            sql = (
                f'SELECT b.[PROCESSID], b.[ORDERID], {col_sql} '
                f'FROM [dbo].[{base}] b WITH (NOLOCK) '
                f'LEFT JOIN [dbo].[{p2}] p2 WITH (NOLOCK) '
                f'ON p2.[PROCESSID] = b.[PROCESSID] AND p2.[WORKITEMINDEX] = b.[WORKITEMINDEX] '
                f'WHERE b.[PROCESSID] IN ({placeholders}) OR b.[ORDERID] IN ({placeholders})'
            )
            params = chunk + chunk
        else:
            sql = (
                f'SELECT b.[PROCESSID], b.[ORDERID], {col_sql} '
                f'FROM [dbo].[{base}] b WITH (NOLOCK) '
                f'WHERE b.[PROCESSID] IN ({placeholders}) OR b.[ORDERID] IN ({placeholders})'
            )
            params = chunk + chunk

        with conn.cursor() as cursor:
            try:
                cursor.execute(sql, params)
                col_names = [d[0] for d in cursor.description]
                for raw_tuple in cursor.fetchall():
                    raw = {col_names[i]: raw_tuple[i] for i in range(len(col_names))}
                    project = _pick_project_from_cells([_cell(raw.get(c)) for c in cols])
                    if not project:
                        continue
                    pid = _cell(raw.get('PROCESSID'))
                    tid = normalize_ticket_id(_cell(raw.get('ORDERID')))
                    if pid:
                        out[pid] = project
                    if tid:
                        out[tid] = project
            except Exception as exc:
                logger.warning('TA New project lookup failed for %s/%s: %s', ticket_type, base, exc)
                break
    return out


def enrich_project_names(conn, rows: list[dict[str, Any]]) -> None:
    """Fill project_name from SDM workflow datasource tables (authoritative)."""
    from .ticket_analysis_new_source import tan_sftp_only_enabled
    if tan_sftp_only_enabled() or not rows:
        return

    by_type: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        ttype = (row.get('ticket_type') or '').upper()
        if ttype:
            by_type[ttype].append(row)

    for ttype, typed_rows in by_type.items():
        project_map = _fetch_project_map_for_type(
            conn,
            ttype,
            process_ids=[_cell(r.get('process_id')) for r in typed_rows],
            ticket_ids=[_cell(r.get('ticket_id')) for r in typed_rows],
        )
        if not project_map:
            continue

        for row in typed_rows:
            title = _cell(row.get('title'))
            pid = _cell(row.get('process_id'))
            tid = normalize_ticket_id(row.get('ticket_id') or '')
            resolved = project_map.get(pid) or project_map.get(tid) or ''
            if resolved:
                row['project_name'] = resolved
                continue
            row['project_name'] = normalize_project_display(row.get('project_name'), title)

    for row in rows:
        if (row.get('project_name') or '—') == '—':
            row['project_name'] = normalize_project_display(row.get('project_name'), row.get('title'))
