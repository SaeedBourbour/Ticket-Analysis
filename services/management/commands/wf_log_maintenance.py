"""
WF transaction log report and shrink (with BACKUP LOG when FULL recovery).

Report:
  python manage.py wf_log_maintenance

Kill blockers:
  python manage.py wf_log_maintenance --kill-open-transactions --execute

Execute (path on SQL Server machine):
  python manage.py wf_log_maintenance --execute --backup-path "F:\\Backup\\WF\\WF_log_maintenance.trn" --target-mb 2048
"""
import json

from django.core.management.base import BaseCommand, CommandError

from services.sql_server_log_maintenance import (
    collect_diagnostics,
    kill_open_wf_transactions,
    run_log_maintenance,
)


class Command(BaseCommand):
    help = 'Diagnose and shrink WF SQL Server transaction log (BACKUP LOG + DBCC SHRINKFILE).'

    def add_arguments(self, parser):
        parser.add_argument(
            '--kill-open-transactions',
            action='store_true',
            help=(
                'KILL other sessions holding open transactions on WF '
                '(unblocks ACTIVE_TRANSACTION before shrink / clear_tan_stuck_import).'
            ),
        )
        parser.add_argument(
            '--execute',
            action='store_true',
            help='Run BACKUP/CHECKPOINT/SHRINK / KILL (default: report only).',
        )
        parser.add_argument(
            '--target-mb',
            type=int,
            default=1024,
            help='Target log file size in MB for final SHRINKFILE.',
        )
        parser.add_argument(
            '--backup-path',
            default='',
            help='BACKUP LOG disk path on SQL Server (required for FULL recovery).',
        )
        parser.add_argument(
            '--log-name',
            default='',
            help='Override log logical name (default: auto from sys.database_files).',
        )
        parser.add_argument(
            '--emergency-simple',
            action='store_true',
            help=(
                'LAST RESORT when no drive has space for BACKUP LOG (.trn): '
                'temporarily SIMPLE → shrink → FULL. Breaks log chain; take FULL backup after.'
            ),
        )

    def handle(self, *args, **options):
        execute = options['execute']
        emergency = bool(options.get('emergency_simple'))
        want_kill = bool(options.get('kill_open_transactions'))
        want_shrink = execute and (emergency or bool(options.get('backup_path')) or not want_kill)

        if want_kill:
            result = kill_open_wf_transactions(dry_run=not execute)
            self.stdout.write(json.dumps(result, indent=2, ensure_ascii=False))
            if not execute:
                self.stdout.write(self.style.NOTICE(
                    'Dry-run only. Re-run with --kill-open-transactions --execute to KILL.'
                ))
            else:
                self.stdout.write(self.style.SUCCESS(
                    f"Killed {result.get('killed_count', 0)} session(s)."
                ))
            # Kill-only: stop here unless shrink was also requested.
            if execute and not emergency and not options.get('backup_path'):
                diag = collect_diagnostics()
                self.stdout.write(json.dumps(diag, indent=2, ensure_ascii=False))
                return
            if not execute and not emergency and not options.get('backup_path'):
                return

        if not execute:
            diag = collect_diagnostics()
            self.stdout.write(json.dumps(diag, indent=2, ensure_ascii=False))
            if diag.get('shrink_blocked_reason'):
                self.stdout.write(self.style.WARNING(diag['shrink_blocked_reason']))
            if options.get('backup_path'):
                self.stdout.write(self.style.NOTICE(
                    f"Requested backup path (SQL host): {options['backup_path']}"
                ))
            self.stdout.write(self.style.NOTICE('Dry-run plan:'))
            plan = run_log_maintenance(
                target_mb=options['target_mb'],
                backup_disk_path=options['backup_path'] or None,
                logical_name=options['log_name'] or None,
                dry_run=True,
                emergency_simple=emergency,
            )
            if plan.get('backup_path'):
                self.stdout.write(self.style.NOTICE(
                    f"Plan will BACKUP LOG to: {plan['backup_path']} ({plan.get('backup_path_note')})"
                ))
            if plan.get('large_log_warning'):
                self.stdout.write(self.style.WARNING(plan['large_log_warning']))
            for step in plan['steps']:
                self.stdout.write(f"  {step['action']}: {step.get('sql') or step.get('note')}")
            return

        if not want_shrink and want_kill:
            return

        if emergency:
            self.stdout.write(self.style.WARNING(
                'EMERGENCY SIMPLE: log chain will break. Take FULL DB backup after shrink.'
            ))

        try:
            result = run_log_maintenance(
                target_mb=options['target_mb'],
                backup_disk_path=options['backup_path'] or None,
                logical_name=options['log_name'] or None,
                dry_run=False,
                emergency_simple=emergency,
            )
        except Exception as exc:
            raise CommandError(str(exc)) from exc

        msg = str(result.get('message', 'Done')).replace('\u2192', '->').replace('\u2014', '-')
        try:
            self.stdout.write(self.style.SUCCESS(msg))
        except UnicodeEncodeError:
            self.stdout.write(msg.encode('ascii', 'replace').decode('ascii'))
        self.stdout.write(json.dumps(result.get('after') or {}, indent=2))
