"""Post-cycle check: tan_sftp_NF_SYS_PROCESS_RECORD must contain the downloaded CSV ids."""
from __future__ import annotations

import logging
from typing import Any

from .ticket_analysis_new_csv_load import default_sdm_data_dir, load_csv_file
from .ticket_analysis_new_import import _read_csv_rows
from .ticket_analysis_new_relational import _connection, count_rows, source_table_name
from .ticket_analysis_new_sftp import resolve_sdm_csv_path

logger = logging.getLogger(__name__)

WATCH_TICKET = 'MCI-VMR-20261027-00002'


def _watch_process_id(folder) -> str:
    path = resolve_sdm_csv_path(folder / 'NF_SYS_PROCESS.csv')
    if not path.is_file():
        return ''
    for _number, row in _read_csv_rows(path):
        order_id = (row.get('ORDERID') or '').strip().upper()
        if order_id == WATCH_TICKET:
            return (row.get('PROCESSID') or '').strip()
    return ''


def _csv_record_stats(path, process_id: str) -> tuple[int, int]:
    ids: set[str] = set()
    ticket_rows = 0
    for _number, row in _read_csv_rows(path):
        record_id = (row.get('ID') or '').strip()
        if record_id:
            ids.add(record_id)
        if process_id and (row.get('PROCESSID') or '').strip() == process_id:
            ticket_rows += 1
    return len(ids), ticket_rows


def _table_ticket_rows(process_id: str) -> int:
    if not process_id:
        return 0
    table = source_table_name('NF_SYS_PROCESS_RECORD.csv')
    with _connection().cursor() as cursor:
        cursor.execute(
            f'SELECT COUNT(*) FROM dbo.[{table}] WHERE PROCESSID = %s',
            [process_id],
        )
        row = cursor.fetchone()
    return int(row[0] or 0) if row else 0


def verify_process_record_loaded() -> dict[str, Any]:
    folder = default_sdm_data_dir()
    path = resolve_sdm_csv_path(folder / 'NF_SYS_PROCESS_RECORD.csv')
    if not path.is_file():
        return {
            'ok': False,
            'csv_ids': 0,
            'table_rows': 0,
            'ticket_rows': 0,
            'error': f'NF_SYS_PROCESS_RECORD.csv missing in {folder}',
        }

    process_id = _watch_process_id(folder)
    csv_ids, csv_ticket_rows = _csv_record_stats(path, process_id)
    table_rows = count_rows('NF_SYS_PROCESS_RECORD.csv')
    ticket_rows = _table_ticket_rows(process_id)

    if table_rows < csv_ids or (csv_ticket_rows and ticket_rows != csv_ticket_rows):
        logger.warning(
            'PROCESS_RECORD short after sync (csv_ids=%s table=%s ticket %s/%s); reloading CSV',
            csv_ids,
            table_rows,
            ticket_rows,
            csv_ticket_rows,
        )
        load_csv_file(path)
        table_rows = count_rows('NF_SYS_PROCESS_RECORD.csv')
        ticket_rows = _table_ticket_rows(process_id)

    ok = table_rows >= csv_ids and (not csv_ticket_rows or ticket_rows == csv_ticket_rows)
    error = ''
    if not ok:
        error = (
            f'PROCESS_RECORD mismatch: csv unique ids={csv_ids}, table rows={table_rows}, '
            f'{WATCH_TICKET} csv={csv_ticket_rows} table={ticket_rows}'
        )
    return {
        'ok': ok,
        'csv_ids': csv_ids,
        'table_rows': table_rows,
        'ticket_rows': ticket_rows,
        'csv_ticket_rows': csv_ticket_rows,
        'process_id': process_id,
        'error': error,
    }
