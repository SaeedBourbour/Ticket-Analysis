"""
Ops SQL diagnostics: show effective Django DB settings and test pyodbc directly.

  python manage.py probe_sql
  python manage.py probe_sql --database master
"""
from django.conf import settings
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'Print SQL connection targets and test login (master + app DB) via pyodbc.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--alias',
            default='default',
            help='DATABASES alias (default: default)',
        )
        parser.add_argument(
            '--database',
            default='',
            help='Override catalog for test only (e.g. master)',
        )

    def handle(self, *args, **options):
        alias = options['alias']
        if alias not in settings.DATABASES:
            self.stderr.write(self.style.ERROR(f'Unknown alias {alias!r}'))
            raise SystemExit(2)

        cfg = settings.DATABASES[alias]
        host = cfg.get('HOST')
        port = cfg.get('PORT') or ''
        user = cfg.get('USER') or ''
        name = options['database'] or cfg.get('NAME')
        opts = cfg.get('OPTIONS') or {}

        self.stdout.write(f'Alias: {alias}')
        self.stdout.write(f'  HOST={host!r} PORT={port!r} USER={user!r} NAME={name!r}')
        self.stdout.write(f'  OPTIONS keys: {sorted(opts.keys())}')
        if opts.get('extra_params'):
            self.stdout.write(f'  extra_params: {opts.get("extra_params")!r}')
        pwd = cfg.get('PASSWORD') or ''
        self.stdout.write(f'  PASSWORD set: {"yes" if pwd else "NO"} (len={len(pwd)})')

        try:
            import pyodbc
        except ImportError as exc:
            self.stderr.write(self.style.ERROR(f'pyodbc not available: {exc}'))
            raise SystemExit(1)

        driver = opts.get('driver', 'ODBC Driver 17 for SQL Server')
        server = f'{host},{port}' if port else str(host)
        extra = (opts.get('extra_params') or '').strip()
        base = (
            f'DRIVER={{{driver}}};SERVER={server};DATABASE={name};'
            f'UID={user};PWD=***;'
        )
        self.stdout.write('')
        self.stdout.write('Connection string (password redacted):')
        self.stdout.write(f'  {base}' + (f';{extra}' if extra else ''))

        connstr = (
            f'DRIVER={{{driver}}};SERVER={server};DATABASE={name};'
            f'UID={user};PWD={cfg.get("PASSWORD") or ""};'
        )
        if extra:
            connstr += ';' + extra

        for label, catalog in [('target', name), ('master fallback', 'master')]:
            if label == 'master fallback' and name.lower() == 'master':
                continue
            test_str = connstr.replace(f'DATABASE={name}', f'DATABASE={catalog}', 1)
            self.stdout.write('')
            self.stdout.write(f'--- pyodbc test ({label}, DATABASE={catalog}) ---')
            try:
                conn = pyodbc.connect(test_str, timeout=8)
                cur = conn.cursor()
                cur.execute('SELECT @@VERSION')
                row = cur.fetchone()
                conn.close()
                self.stdout.write(self.style.SUCCESS('  OK'))
                if row:
                    self.stdout.write(f'  {str(row[0])[:120]}...')
            except Exception as exc:
                self.stdout.write(self.style.ERROR(f'  FAIL: {exc}'))
                self._hint(exc)

        self.stdout.write('')
        self.stdout.write(
            'If master OK but WF fails → login exists but no access to DB WF (4060). '
            'If both fail with 18456 → wrong USER/PASSWORD or SQL auth disabled.'
        )

    def _hint(self, exc):
        text = str(exc)
        if '18456' in text:
            self.stdout.write(self.style.WARNING(
                '  18456: Login failed — fix password in SSMS, or set DB_USER/DB_PASSWORD '
                'for the Windows service (not only your PowerShell session).'
            ))
        if '4060' in text:
            self.stdout.write(self.style.WARNING(
                '  4060: Cannot open database — create WF, fix DB_NAME, or map login to WF in SSMS.'
            ))
        if 'Invalid connection string attribute' in text:
            self.stdout.write(self.style.WARNING(
                '  Invalid attribute — set DB_ODBC_MINIMAL=1 and clear DB_EXTRA_PARAMS; '
                'remove AUTOCOMMIT from OPTIONS.'
            ))
