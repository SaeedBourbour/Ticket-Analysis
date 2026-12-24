"""Rebuild Ticket Analysis tickets from dbo.tan_sftp_* without a full SFTP re-download.

Use after a sync that upserted millions of Rows then failed at ticket publish
(deadlock 1205) leaving Tickets/Events = 0 in Recent runs.
"""
from __future__ import annotations

import uuid

from django.core.management.base import BaseCommand
from django.db import connection
from django.utils import timezone

from services.models import (
    TicketAnalysisNewImportRun,
    TicketAnalysisNewImportedTicket,
    TicketAnalysisNewWorkflowEvent,
)
from services.ticket_analysis_lookup import normalize_ticket_id
from services.ticket_analysis_new_import import (
    _bulk_create_with_deadlock_retry,
    _call_with_sql_retry,
    _is_all_tickets_queue_eligible,
    _new_draft,
    _merge_draft,
    _parse_dt,
    _principal_display,
    _publish_batch,
    _resolve_user,
    _status_bucket,
    _ticket_type,
    _clean,
    _refresh_all_tickets_live_quiet,
)
from services.ticket_analysis_new_source import get_or_create_ta_new_config
from services.ticket_analysis_new_workflow_roles import apply_workflow_roles_to_draft


def _q(name: str) -> str:
    return '[' + str(name).replace(']', ']]') + ']'


class Command(BaseCommand):
    help = (
        'Rebuild imported tickets (+ promote active batch) from tan_sftp NF_SYS_PROCESS '
        'after a failed ticket-publish / deadlock.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--batch-id',
            default='',
            help='Batch id to attach tickets to (default: new UUID).',
        )
        parser.add_argument(
            '--limit',
            type=int,
            default=0,
            help='Optional max process rows (0 = all).',
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Count only; do not write tickets.',
        )

    def handle(self, *args, **options):
        if connection.vendor != 'microsoft':
            self.stderr.write(self.style.ERROR('SQL Server required.'))
            raise SystemExit(1)

        batch_id = (options.get('batch_id') or '').strip() or str(uuid.uuid4())
        limit = max(0, int(options.get('limit') or 0))
        dry_run = bool(options.get('dry_run'))

        process_table = 'tan_sftp_NF_SYS_PROCESS'
        record_table = 'tan_sftp_NF_SYS_PROCESS_RECORD'
        user_table = 'tan_sftp_TBL_UM_USER'
        group_table = 'tan_sftp_TBL_UM_GROUP'

        with connection.cursor() as cur:
            for table in (process_table, record_table):
                cur.execute('SELECT OBJECT_ID(%s, N\'U\')', [f'dbo.{table}'])
                if not (cur.fetchone() or (None,))[0]:
                    self.stderr.write(self.style.ERROR(f'Missing dbo.{table}'))
                    raise SystemExit(2)

            users: dict[str, str] = {}
            cur.execute(
                f"""
                SELECT LTRIM(RTRIM(CONVERT(nvarchar(128), USER_ID))),
                       COALESCE(NULLIF(LTRIM(RTRIM(FULLNAME)), N''),
                                NULLIF(LTRIM(RTRIM(USERNAME)), N''),
                                LTRIM(RTRIM(CONVERT(nvarchar(128), USER_ID))))
                FROM dbo.{_q(user_table)} WITH (NOLOCK)
                """
            )
            for uid, name in cur.fetchall():
                if uid:
                    users[str(uid)] = str(name or uid)

            groups: dict[str, str] = {}
            cur.execute(
                f"""
                SELECT LTRIM(RTRIM(CONVERT(nvarchar(128), GROUP_ID))),
                       COALESCE(NULLIF(LTRIM(RTRIM(GROUP_NAME)), N''),
                                NULLIF(LTRIM(RTRIM(FULLNAME)), N''),
                                LTRIM(RTRIM(CONVERT(nvarchar(128), GROUP_ID))))
                FROM dbo.{_q(group_table)} WITH (NOLOCK)
                """
            )
            for gid, name in cur.fetchall():
                if gid:
                    groups[str(gid)] = str(name or gid)

            top = f'TOP ({int(limit)})' if limit else ''
            cur.execute(
                f"""
                SELECT {top}
                    ORDERID, PROCESSID, TITLE, CREATORID, PARTICIPANT,
                    PROCESSSTATUS, CREATETIME, ENDTIME, LASTUPDATETIME
                FROM dbo.{_q(process_table)} WITH (NOLOCK)
                WHERE ORDERID LIKE N'MCI-%'
                ORDER BY CREATETIME DESC
                """
            )
            process_rows = cur.fetchall()

        self.stdout.write(f'Process rows with MCI- tickets: {len(process_rows)}')
        if dry_run:
            self.stdout.write(self.style.WARNING('Dry-run — no writes.'))
            return

        drafts: dict[str, dict] = {}
        process_to_ticket: dict[str, str] = {}
        for (
            order_id,
            process_id,
            title,
            creator_id,
            participant,
            process_status,
            create_time,
            end_time,
            last_update,
        ) in process_rows:
            ticket_id = normalize_ticket_id(order_id or '')
            pid = _clean(process_id)
            if not ticket_id or not ticket_id.upper().startswith('MCI-') or not pid:
                continue
            process_to_ticket[pid] = ticket_id
            draft = drafts.setdefault(ticket_id, _new_draft(ticket_id, pid))
            _merge_draft(draft, {
                'process_id': pid,
                'title': _clean(title)[:500],
                'creator': _resolve_user(users, creator_id)[:256],
                'ticket_type': _ticket_type(ticket_id),
                'status_bucket': _status_bucket(process_status),
                'created_at_source': _parse_dt(create_time),
                'closed_at_source': _parse_dt(end_time),
                'last_modified_at': _parse_dt(last_update),
                'last_modified': _clean(last_update)[:64],
                'source_table': 'NF_SYS_PROCESS',
                '_principal': _clean(participant),
                'assignee': _principal_display(participant, users, groups)[:500],
            })

        # Skip full PROCESS_RECORD scan here (multi-million rows → deadlock risk).
        # Live All Tickets queue uses tan_all_tickets_live / VW path; this command
        # restores ImportedTicket + active_batch so Management/UI counts recover.
        prepared: list[dict] = []
        for draft in drafts.values():
            row = dict(draft)
            principal = row.pop('_principal', '')
            row.pop('_queue_hint', None)
            wf: list[dict[str, str]] = []
            apply_workflow_roles_to_draft(row, wf, overwrite=True)
            row['queue_eligible'] = _is_all_tickets_queue_eligible(
                row, wf, principal=principal, groups=groups,
            )
            prepared.append(row)

        self.stdout.write(f'Prepared tickets: {len(prepared)}')

        config = get_or_create_ta_new_config()
        run = TicketAnalysisNewImportRun.objects.create(
            batch_id=batch_id,
            status='running',
            trigger='command',
            started_at=timezone.now(),
            files_discovered=0,
            rows_read=0,
            rows_imported=0,
            stats_json={'mode': 'republish_tan_tickets_from_sql'},
        )

        TicketAnalysisNewImportedTicket.objects.filter(batch_id=batch_id).delete()
        pending: list[TicketAnalysisNewImportedTicket] = []
        for row in prepared:
            pending.append(TicketAnalysisNewImportedTicket(batch_id=batch_id, **row))
            if len(pending) >= 200:
                _bulk_create_with_deadlock_retry(
                    TicketAnalysisNewImportedTicket.objects,
                    pending,
                    batch_size=100,
                    attempts=8,
                )
                pending = []
        if pending:
            _bulk_create_with_deadlock_retry(
                TicketAnalysisNewImportedTicket.objects,
                pending,
                batch_size=100,
                attempts=8,
            )

        # Optionally attach empty workflow events count (existing batch events stay).
        tickets_n = TicketAnalysisNewImportedTicket.objects.filter(batch_id=batch_id).count()
        events_n = TicketAnalysisNewWorkflowEvent.objects.filter(batch_id=batch_id).count()
        if tickets_n <= 0:
            run.status = 'failed'
            run.finished_at = timezone.now()
            run.error_summary = 'Republish produced zero tickets.'
            run.save()
            self.stderr.write(self.style.ERROR(run.error_summary))
            raise SystemExit(3)

        run.tickets_published = tickets_n
        run.workflow_events_published = events_n
        run.status = 'success'
        run.finished_at = timezone.now()
        run.save()

        _call_with_sql_retry(lambda: _publish_batch(config, run), label='republish_batch')
        _refresh_all_tickets_live_quiet(include_descriptions=False)

        self.stdout.write(self.style.SUCCESS(
            f'OK batch={batch_id} tickets={tickets_n} events={events_n} '
            f'active_batch={get_or_create_ta_new_config().active_batch_id}'
        ))
