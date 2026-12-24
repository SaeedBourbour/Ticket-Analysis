"""
Ticket Analysis — process path catalog for Bulk Import Excel templates.

Source of truth for the ordered SDM/ISM steps a ticket can travel through.
Seeded from real history export:
  services/data/Data.xlsx  (TicketID = MCI-VMR-20260413-00004)
"""
from __future__ import annotations

import io
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

DATA_DIR = Path(__file__).resolve().parent / 'data'
SDM_HISTORY_SAMPLE_XLSX = DATA_DIR / 'Data.xlsx'
PROCESS_PATHS_XLSX = DATA_DIR / 'ticket_analysis_process_paths.xlsx'

SAMPLE_TICKET_ID = 'MCI-VMR-20260413-00004'
SAMPLE_TICKET_TYPE = 'VMR'


@dataclass(frozen=True)
class ProcessStep:
    """One step on a ticket-type process path (template / Guide reference)."""
    seq: int
    action_raw: str
    comment_label: str
    notes: str = ''


# Ordered VMR path from MCI-VMR-20260413-00004 (unique ActionRaw, first appearance).
VMR_PROCESS_PATH: tuple[ProcessStep, ...] = (
    ProcessStep(1, 'Requester Description', 'Requester Description', 'Ticket opened / requester note'),
    ProcessStep(2, 'to Manager Approve', 'Manager Command', 'Manager approval gate'),
    ProcessStep(3, 'To Analyze 2', 'Analyze VMR Two', 'Analyze VMR Two'),
    ProcessStep(4, 'To Security Check', 'Security Check VMR', 'Security review'),
    ProcessStep(5, 'To Analyze 3', 'Analyze VMR Three', 'Analyze VMR Three'),
    ProcessStep(6, 'To analyze 5', 'Analyze VMR Five', 'Analyze VMR Five'),
    ProcessStep(7, 'To Analyze 6', 'Analyze VMR Six', 'Analyze VMR Six'),
    ProcessStep(8, 'to Storage Analyze', 'Storage Analyze VMR', 'Storage capacity / LUN'),
    ProcessStep(9, 'to Analyze 8', 'Analyze VMR Six', 'Return / continue analyze (often VI)'),
    ProcessStep(10, 'to Technical Inquiry', 'to Technical Inquiry', 'Technical Inquiry (may repeat)'),
    ProcessStep(11, 'To Analyze VMR Eight', 'To Analyze VMR Eight', 'IP / VLAN confirm'),
    ProcessStep(12, 'to Process 2', 'Process VMR', 'Process VMR — step 2'),
    ProcessStep(13, 'To Process 4', 'Process VMR', 'Process VMR — step 4'),
    ProcessStep(14, 'to Process 6', 'Process VMR', 'Process VMR — step 6'),
    ProcessStep(15, 'To Process 7', 'Process VMR', 'Process VMR — step 7'),
    ProcessStep(16, 'To VM Process Step Seven', 'VM Process Step Seven', 'FreeIPA / identity step'),
    ProcessStep(17, 'To Process 8', 'Process VMR', 'Process VMR — step 8 (handover note)'),
    ProcessStep(18, 'To Process 9', 'Process VMR', 'Process VMR — step 9'),
    ProcessStep(19, 'to Process Ten', 'Process VMR', 'Process VMR — step 10 (PMP)'),
    ProcessStep(20, 'to Process 13', 'Process VMR', 'Process VMR — step 13'),
    ProcessStep(21, 'To Pre Confirmation', 'VM Process Step PreConfirmation', 'Pre-confirmation'),
    ProcessStep(22, 'Update', 'Update', 'Final update / close-out comment'),
)

PROCESS_PATHS_BY_TICKET_TYPE: dict[str, tuple[ProcessStep, ...]] = {
    'VMR': VMR_PROCESS_PATH,
}


def get_process_path(ticket_type: str) -> tuple[ProcessStep, ...]:
    key = (ticket_type or '').strip().upper()
    return PROCESS_PATHS_BY_TICKET_TYPE.get(key, ())


def all_process_action_labels(ticket_type: str | None = None) -> list[str]:
    """Flat list of ActionRaw values (for ISM Action / template Guide)."""
    if ticket_type:
        return [s.action_raw for s in get_process_path(ticket_type)]
    out: list[str] = []
    seen = set()
    for steps in PROCESS_PATHS_BY_TICKET_TYPE.values():
        for step in steps:
            if step.action_raw not in seen:
                seen.add(step.action_raw)
                out.append(step.action_raw)
    return out


def _cell_str(value: Any) -> str:
    if value is None:
        return ''
    if isinstance(value, datetime):
        return value.strftime('%Y-%m-%d %H:%M:%S')
    text = str(value).replace('\r\n', '\n').replace('\r', '\n').strip()
    if text.upper() == 'NULL':
        return ''
    return text


def _row_from_sdm_cells(headers: list[str], cells: list[Any]) -> dict[str, Any] | None:
    """Map one SDM history-export row into bulk-import field keys."""
    raw = {}
    for i, header in enumerate(headers):
        if not header:
            continue
        raw[str(header).strip()] = cells[i] if i < len(cells) else None

    ticket_id = _cell_str(raw.get('OrderId') or raw.get('Ticket ID') or raw.get('ticket_id'))
    if not ticket_id:
        return None

    action = _cell_str(raw.get('ActionRaw') or raw.get('ISM Action') or raw.get('ism_action'))
    phase = _cell_str(raw.get('CommentLabel') or raw.get('Current Phase') or raw.get('current_phase'))
    description = _cell_str(raw.get('StepComment') or raw.get('ISM Action Description'))
    actioner = _cell_str(raw.get('OperatorName') or raw.get('ISM Actioner'))
    action_time = _cell_str(raw.get('CommentTime') or raw.get('ISM Action Time'))
    title = _cell_str(raw.get('TicketTitle') or raw.get('Ticket Title'))
    status = _cell_str(raw.get('LastTicketStatus') or raw.get('Ticket Status'))
    ticket_type = _cell_str(raw.get('TicketType') or raw.get('Ticket Type'))
    create_date = _cell_str(raw.get('TicketCreateTime') or raw.get('Create Date'))
    last_modified = _cell_str(raw.get('LastUpdateTime') or raw.get('Last Modified Date'))
    seq = raw.get('CommentSeq')

    # Prefer ActionRaw as history action; fall back to CommentLabel.
    ism_action = action or phase
    if not ism_action and not description:
        return None

    return {
        'ticket_id': ticket_id,
        'ticket_type': ticket_type,
        'ticket_title': title,
        'ticket_status': status.capitalize() if status else '',
        'ism_action': ism_action,
        'ism_action_description': description or '—',
        'ism_action_time': action_time,
        'ism_actioner': actioner,
        'current_phase': phase or ism_action,
        'create_date': create_date[:10] if create_date else '',
        'last_modified_date': last_modified[:10] if last_modified else '',
        'comment_seq': seq,
    }


def load_sdm_history_rows_from_xlsx(path: Path | str | None = None) -> list[dict[str, Any]]:
    """Load SDM comment/process history Excel (like Data.xlsx) into bulk-import rows."""
    import openpyxl

    xlsx_path = Path(path) if path else SDM_HISTORY_SAMPLE_XLSX
    if not xlsx_path.is_file():
        return []

    wb = openpyxl.load_workbook(xlsx_path, data_only=True)
    try:
        ws = wb.active
        all_rows = [list(r) for r in ws.iter_rows(values_only=True)]
    finally:
        wb.close()

    if not all_rows:
        return []

    headers = [(_cell_str(c) if c is not None else '') for c in all_rows[0]]
    header_norm = {h.lower(): h for h in headers if h}
    if 'orderid' not in header_norm and 'actionraw' not in header_norm:
        return []

    parsed: list[dict[str, Any]] = []
    for raw in all_rows[1:]:
        if not raw or not any(c is not None and str(c).strip() for c in raw):
            continue
        row = _row_from_sdm_cells(headers, list(raw))
        if row:
            parsed.append(row)

    parsed.sort(key=lambda r: (
        r.get('ticket_id') or '',
        r.get('comment_seq') if isinstance(r.get('comment_seq'), (int, float)) else 10**9,
        r.get('ism_action_time') or '',
    ))
    return parsed


def sample_history_bulk_rows(limit: int | None = None) -> list[dict[str, Any]]:
    """Sample multi-row history for Excel template Data sheet."""
    rows = load_sdm_history_rows_from_xlsx()
    if not rows:
        rows = []
        for step in VMR_PROCESS_PATH:
            rows.append({
                'ticket_id': SAMPLE_TICKET_ID,
                'ticket_type': SAMPLE_TICKET_TYPE,
                'ticket_title': 'Sample VMR — process path template',
                'ticket_status': 'Running',
                'ism_action': step.action_raw,
                'ism_action_description': step.notes or step.comment_label or '—',
                'ism_actioner': '',
                'ism_action_time': '',
                'current_phase': step.comment_label,
                'create_date': '2026-04-13',
            })
    if limit is not None:
        return rows[:limit]
    return rows


def build_process_paths_excel_bytes(include_sample_history: bool = True) -> bytes:
    """
    Build companion Excel used when designing / downloading Bulk Import templates.

    Sheets:
      - Process Paths: ordered steps per ticket type
      - History Sample: real multi-row history (from Data.xlsx when present)
      - Column Map: SDM export → Bulk Import field mapping
    """
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = openpyxl.Workbook()

    ws = wb.active
    ws.title = 'Process Paths'
    header_fill = PatternFill('solid', fgColor='263367')
    header_font = Font(bold=True, color='FFFFFF')
    path_headers = [
        'Ticket Type', 'Seq', 'ISM Action (ActionRaw)', 'Phase (CommentLabel)', 'Notes',
    ]
    for col_idx, title in enumerate(path_headers, start=1):
        cell = ws.cell(1, col_idx, title)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal='center', wrap_text=True)

    row_idx = 2
    for ticket_type, steps in PROCESS_PATHS_BY_TICKET_TYPE.items():
        for step in steps:
            ws.cell(row_idx, 1, ticket_type)
            ws.cell(row_idx, 2, step.seq)
            ws.cell(row_idx, 3, step.action_raw)
            ws.cell(row_idx, 4, step.comment_label)
            ws.cell(row_idx, 5, step.notes)
            row_idx += 1

    widths = [14, 8, 32, 34, 40]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = 'A2'

    if include_sample_history:
        hist = wb.create_sheet('History Sample')
        hist_headers = [
            'Ticket ID', 'Comment Seq', 'ISM Action', 'Phase', 'ISM Action Description',
            'ISM Actioner', 'ISM Action Time', 'Ticket Title', 'Ticket Status', 'Ticket Type',
            'Create Date', 'Last Modified Date',
        ]
        for col_idx, title in enumerate(hist_headers, start=1):
            cell = hist.cell(1, col_idx, title)
            cell.fill = PatternFill('solid', fgColor='0F766E')
            cell.font = header_font
        sample_rows = sample_history_bulk_rows()
        for r_i, row in enumerate(sample_rows, start=2):
            hist.cell(r_i, 1, row.get('ticket_id', ''))
            hist.cell(r_i, 2, row.get('comment_seq', ''))
            hist.cell(r_i, 3, row.get('ism_action', ''))
            hist.cell(r_i, 4, row.get('current_phase', ''))
            hist.cell(r_i, 5, row.get('ism_action_description', ''))
            hist.cell(r_i, 6, row.get('ism_actioner', ''))
            hist.cell(r_i, 7, row.get('ism_action_time', ''))
            hist.cell(r_i, 8, row.get('ticket_title', ''))
            hist.cell(r_i, 9, row.get('ticket_status', ''))
            hist.cell(r_i, 10, row.get('ticket_type', ''))
            hist.cell(r_i, 11, row.get('create_date', ''))
            hist.cell(r_i, 12, row.get('last_modified_date', ''))
        for i in range(1, len(hist_headers) + 1):
            hist.column_dimensions[get_column_letter(i)].width = 22
        hist.freeze_panes = 'A2'

    cmap = wb.create_sheet('Column Map')
    cmap_fill = PatternFill('solid', fgColor='B45309')
    for col_idx, title in enumerate(
        ['SDM / History export column', 'Bulk Import field', 'Rule'], start=1,
    ):
        cell = cmap.cell(1, col_idx, title)
        cell.fill = cmap_fill
        cell.font = header_font
    mapping_rows = [
        ('OrderId', 'Ticket ID', 'Required — groups history rows onto one ticket'),
        ('ActionRaw', 'ISM Action', 'Appended to Action history (one entry per row)'),
        ('CommentLabel', 'Current Phase', 'Phase name; also fallback if ActionRaw empty'),
        ('StepComment', 'ISM Action Description', 'Appended with the Action; empty → "—"'),
        ('OperatorName', 'ISM Actioner', 'Stored on that history entry'),
        ('CommentTime', 'ISM Action Time', 'Stored on that history entry'),
        ('TicketTitle', 'Ticket Title', 'Fill empty on record'),
        ('LastTicketStatus', 'Ticket Status', 'Fill empty on record (Running/Complete/…)'),
        ('TicketType', 'Ticket Type', 'Fill empty; else inferred from Ticket ID'),
        ('TicketCreateTime', 'Create Date', 'Fill empty'),
        ('LastUpdateTime', 'Last Modified Date', 'Fill empty'),
        ('CommentSeq', '(sort only)', 'Used to keep process order when importing history'),
    ]
    for r_i, (src, dst, rule) in enumerate(mapping_rows, start=2):
        cmap.cell(r_i, 1, src)
        cmap.cell(r_i, 2, dst)
        cmap.cell(r_i, 3, rule)
    cmap.column_dimensions['A'].width = 28
    cmap.column_dimensions['B'].width = 24
    cmap.column_dimensions['C'].width = 62
    cmap.append([])
    cmap.append([
        'Notes',
        '',
        (
            f'Reference ticket: {SAMPLE_TICKET_ID}. '
            'Repeat the same Ticket ID on every history row. '
            'Bulk Import merges rows into one Ticket Analysis record and keeps every distinct Action.'
        ),
    ])

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def write_process_paths_excel(path: Path | str | None = None) -> Path:
    """Persist companion Excel under services/data/."""
    target = Path(path) if path else PROCESS_PATHS_XLSX
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(build_process_paths_excel_bytes(include_sample_history=True))
    return target


def iter_process_path_guide_lines() -> Iterable[str]:
    for ticket_type, steps in PROCESS_PATHS_BY_TICKET_TYPE.items():
        yield f'=== {ticket_type} process path ({len(steps)} steps) ==='
        for step in steps:
            yield f'{step.seq:02d}. {step.action_raw}  [{step.comment_label}]'
