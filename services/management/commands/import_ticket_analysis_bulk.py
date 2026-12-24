"""Import Ticket Analysis rows from tab-separated bulk data (TSV file or transcript)."""
import json
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from services.models import TicketAnalysis
from services.ticket_analysis_bulk_import import parse_tsv_text, run_ticket_analysis_bulk_import


def _resolve_path(path_str):
    p = Path(path_str)
    if not p.is_absolute():
        p = Path(settings.BASE_DIR) / p
    return p.resolve()


def _default_tsv_path():
    return Path(settings.BASE_DIR) / 'services' / 'data' / 'ticket_analysis_bulk.tsv'


def _load_text_from_transcript(path):
    path = Path(path)
    with path.open(encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if obj.get('role') != 'user':
                continue
            msg = obj.get('message') or {}
            parts = msg.get('content') or []
            for part in parts:
                if part.get('type') == 'text' and 'MCI-PMR-20241005' in part.get('text', ''):
                    return part['text']
    raise ValueError(f'No bulk import message found in {path}')


class Command(BaseCommand):
    help = 'Import Ticket Analysis records from TSV bulk file (incremental merge by Ticket ID).'

    def add_arguments(self, parser):
        parser.add_argument(
            '--file',
            type=str,
            default='',
            help='Path to .tsv file (UTF-8, tab-separated).',
        )
        parser.add_argument(
            '--from-transcript',
            type=str,
            default='',
            help='Path to agent transcript .jsonl containing pasted bulk data.',
        )
        parser.add_argument(
            '--clear',
            action='store_true',
            help='Delete all ticket_analysis rows before import.',
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Parse only; do not write to database.',
        )
        parser.add_argument(
            '--username',
            type=str,
            default='',
            help='Required active username to attribute imported records and revisions to.',
        )

    def handle(self, *args, **options):
        if options['from_transcript']:
            text = _load_text_from_transcript(options['from_transcript'])
        elif options['file']:
            file_path = _resolve_path(options['file'])
            if not file_path.is_file():
                self.stderr.write(self.style.ERROR(
                    f'File not found: {file_path}\n'
                    f'Run on dev: python manage.py export_ticket_analysis_bulk\n'
                    f'Then copy services/data/ticket_analysis_bulk.tsv to the server.',
                ))
                return
            text = file_path.read_text(encoding='utf-8')
        else:
            default_tsv = _default_tsv_path()
            if default_tsv.is_file():
                text = default_tsv.read_text(encoding='utf-8')
            else:
                self.stderr.write(self.style.ERROR(
                    f'Default file missing: {default_tsv}\n'
                    'Use --file <path.tsv> or run export_ticket_analysis_bulk on dev first.',
                ))
                return

        rows = parse_tsv_text(text)
        if not rows:
            self.stderr.write(self.style.ERROR('No data rows parsed.'))
            return

        self.stdout.write(f'Parsed {len(rows)} row(s).')

        if options['dry_run']:
            for r in rows[:5]:
                self.stdout.write(f"  {r.get('ticket_id')}: {r.get('ticket_title', '')[:40]}")
            return

        username = (options.get('username') or '').strip()
        if not username:
            raise CommandError('--username is required unless --dry-run is used.')
        User = get_user_model()
        try:
            attribution_user = User.objects.get(username__iexact=username, is_active=True)
        except User.DoesNotExist as exc:
            raise CommandError(f'Active user not found: {username}') from exc

        if options['clear']:
            with transaction.atomic():
                n_del, _ = TicketAnalysis.objects.all().delete()
                self.stdout.write(f'Deleted {n_del} existing record(s).')

        result = run_ticket_analysis_bulk_import(rows, user=attribution_user)
        if result.get('errors'):
            for err in result['errors'][:10]:
                self.stderr.write(self.style.WARNING(
                    f"  {err.get('ticket_id')}: {err.get('error')}",
                ))

        self.stdout.write(self.style.SUCCESS(
            f'Done. attributed_to={attribution_user.get_username()}, '
            f'created={result.get("created")}, updated={result.get("updated")}, '
            f'actions_appended={result.get("actions_appended")}, '
            f'total_in_db={TicketAnalysis.objects.count()}',
        ))
