"""
Shrink WF database DATA file (MDF) on SQL Server — dry-run by default.

  python manage.py wf_db_maintenance
  python manage.py wf_db_maintenance --execute --backup-path "F:\\Backup\\WF\\WF_full_backup.bak"
  python manage.py wf_db_maintenance --execute --target-mb 512000 --skip-backup
"""
from django.core.management.base import BaseCommand

from services.sql_server_log_maintenance import collect_diagnostics, run_data_file_maintenance


class Command(BaseCommand):
    help = 'Diagnose and shrink WF SQL Server data file (BACKUP DATABASE + SHRINK).'

    def add_arguments(self, parser):
        parser.add_argument('--execute', action='store_true', help='Run SQL (default: report).')
        parser.add_argument('--target-mb', type=int, default=0, help='SHRINKFILE target MB (0 = SHRINKDATABASE).')
        parser.add_argument('--backup-path', default='', help='BACKUP DATABASE path on SQL Server host.')
        parser.add_argument('--data-name', default='', help='Data file logical name override.')
        parser.add_argument('--skip-backup', action='store_true', help='Skip BACKUP DATABASE step.')

    def handle(self, *args, **options):
        if not options['execute']:
            diag = collect_diagnostics()
            self.stdout.write(self.style.NOTICE('Diagnostics (log + data):'))
            for key in (
                'database', 'host', 'data_logical_name', 'data_size_mb', 'data_used_mb',
                'log_logical_name', 'log_size_mb', 'log_used_mb', 'log_reuse_wait',
            ):
                self.stdout.write(f'  {key}: {diag.get(key)}')
            self.stdout.write(self.style.WARNING('Dry-run plan:'))
        result = run_data_file_maintenance(
            target_mb=options['target_mb'] or None,
            backup_disk_path=options['backup_path'] or None,
            logical_name=options['data_name'] or None,
            dry_run=not options['execute'],
            with_backup=not options['skip_backup'],
        )
        for step in result.get('steps') or []:
            self.stdout.write(f"[{step.get('action')}] {step.get('sql')}")
            if step.get('note'):
                self.stdout.write(f"  note: {step['note']}")
        if result.get('message'):
            self.stdout.write(self.style.SUCCESS(result['message']))
