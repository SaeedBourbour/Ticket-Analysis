"""Diagnose TAN SFTP import / lease / cooldown state."""
import os
import sys

import django

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'ServiceManager.settings')
django.setup()

from django.conf import settings
from services.models import TicketAnalysisNewConfig, TicketAnalysisNewImportRun
from services.ticket_analysis_new_import_guard import fail_cooldown_active

db = settings.DATABASES['default']
print('DB_HOST=', db.get('HOST'))
print('DB_NAME=', db.get('NAME'))

cfg = TicketAnalysisNewConfig.objects.first()
if not cfg:
    print('NO_CONFIG')
    sys.exit(0)

print('last_sync_status=', cfg.last_sync_status)
print('last_sync_message=', (cfg.last_sync_message or '')[:500])
print('lease_token_set=', bool((cfg.lease_token or '').strip()))
print('lease_expires_at=', cfg.lease_expires_at)
print('updated_at=', cfg.updated_at)
print('sync_enabled=', getattr(cfg, 'sync_enabled', None))
blocked, why = fail_cooldown_active()
print('cooldown_blocked=', blocked)
print('cooldown_why=', why)
print('--- recent runs ---')
for r in TicketAnalysisNewImportRun.objects.order_by('-started_at')[:8]:
    err = (r.error_summary or '')[:220].replace('\n', ' ')
    print(
        r.started_at,
        r.status,
        getattr(r, 'trigger_source', ''),
        f'files={r.files_imported}/{r.files_discovered}',
        f'rows={r.rows_read}',
        f'tickets={getattr(r, "tickets_upserted", None)}',
        err,
    )
