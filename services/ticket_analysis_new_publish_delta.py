"""Publish changes to the dedicated Ticket Analysis read tables."""

from django.db import connection, transaction


def publish_staged_changes(*, live_table, staging_table, keys, columns):
    """Keep unchanged rows and replace only rows whose published values differ."""
    from .ticket_analysis_new_all_tickets_live import _q, _reset_mssql_session_after_ddl

    live = f'dbo.{_q(live_table)}'
    stage = f'dbo.{_q(staging_table)}'
    match = ' AND '.join(f'l.{_q(key)} = s.{_q(key)}' for key in keys)
    values = [column for column in columns if column not in keys and column != 'refreshed_at']
    staged_values = ', '.join(f's.{_q(column)}' for column in values)
    live_values = ', '.join(f'l.{_q(column)}' for column in values)
    insert_columns = ', '.join(map(_q, columns))
    insert_values = ', '.join(f's.{_q(column)}' for column in columns)
    updates = ', '.join(f'{_q(column)} = s.{_q(column)}' for column in (*values, 'refreshed_at'))
    _reset_mssql_session_after_ddl()
    try:
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(
                f'DELETE l FROM {live} AS l '
                f'WHERE NOT EXISTS (SELECT 1 FROM {stage} AS s WHERE {match})'
            )
            cursor.execute(
                f'UPDATE l SET {updates} FROM {live} AS l JOIN {stage} AS s ON {match} '
                f'WHERE EXISTS (SELECT {staged_values} EXCEPT SELECT {live_values})'
            )
            cursor.execute(
                f'INSERT INTO {live} ({insert_columns}) SELECT {insert_values} FROM {stage} AS s '
                f'WHERE NOT EXISTS (SELECT 1 FROM {live} AS l WHERE {match})'
            )
    finally:
        with connection.cursor() as cursor:
            cursor.execute(f'DROP TABLE IF EXISTS {stage}')
