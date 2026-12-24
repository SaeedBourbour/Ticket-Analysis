"""
Quick SQL connectivity check for ops servers.

Run from ServiceManager project root:
  python manage.py shell < services/check_db_connection_snippet.py
or:
  python -c "import django; ..."

Prefer:
  python manage.py check_db
"""
from django.core.management.base import BaseCommand
from django.conf import settings
from django.db import connection


class Command(BaseCommand):
    help = 'Test default / magicdata / sdm_moj SQL Server connectivity (ops diagnostics).'

    def handle(self, *args, **options):
        aliases = ['default']
        for extra in ('magicdata', 'sdm_moj'):
            if extra in settings.DATABASES:
                aliases.append(extra)

        ok_all = True
        for alias in aliases:
            cfg = settings.DATABASES[alias]
            host = cfg.get('HOST')
            port = cfg.get('PORT') or '(empty)'
            name = cfg.get('NAME')
            user = cfg.get('USER')
            self.stdout.write(
                f'--- {alias}: HOST={host} PORT={port} USER={user} NAME={name}'
            )
            try:
                from django.db import connections
                conn = connections[alias]
                conn.ensure_connection()
                with conn.cursor() as cur:
                    cur.execute('SELECT 1')
                    cur.fetchone()
                self.stdout.write(self.style.SUCCESS(f'  OK  connected to {alias}'))
            except Exception as exc:
                ok_all = False
                self.stdout.write(self.style.ERROR(f'  FAIL {exc}'))

        if not ok_all:
            self.stdout.write('')
            self.stdout.write(self.style.WARNING(
                'Run: python manage.py probe_sql — then fix DB_USER/DB_PASSWORD/DB_NAME '
                'or SQL login mapping on the server. Empty DB_PORT uses SERVER=HOST only (legacy ops).'
            ))
            raise SystemExit(1)
