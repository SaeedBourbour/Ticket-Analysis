"""
Verify MagicData IRM lookup and session-refresh JSON after the catalog/logout fix.

  cd C:\\NewProject\\ServiceManager\\ServiceManager
  C:\\NewProject\\WF\\Scripts\\python.exe manage.py verify_irm_session_fix
  C:\\NewProject\\WF\\Scripts\\python.exe manage.py verify_irm_session_fix --irm-name CVAS
"""
from __future__ import annotations

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import connections
from django.test import Client
from django.urls import reverse


class Command(BaseCommand):
    help = 'Verify IRM MagicData table resolution and session-refresh JSON (no login redirect).'

    def add_arguments(self, parser):
        parser.add_argument('--irm-name', default='CVAS', help='Resource ServiceName to look up')

    def handle(self, *args, **options):
        irm_name = (options.get('irm_name') or 'CVAS').strip() or 'CVAS'
        self.stdout.write('[verify_irm_session_fix] start')

        magic = connections['magicdata']
        magic.ensure_connection()
        with magic.cursor() as cursor:
            cursor.execute('SELECT DB_NAME(), @@SERVERNAME')
            db_name, server_name = cursor.fetchone()
        self.stdout.write(f'  magicdata connected db={db_name} server={server_name}')
        self.stdout.write(
            f'  configured MAGICDATA_DB_NAME={settings.DATABASES["magicdata"].get("NAME")}'
        )

        from services.irm_resource_lookup import (
            _resolve_existing_magicdata_table,
            lookup_irm_phm_by_resource_service_name,
            lookup_irm_vm_by_resource_service_name,
            lookup_rack_details_by_irm_name,
        )

        vm_table = _resolve_existing_magicdata_table(
            ['IRM_VM_ASSET', 'IRM_VM', 'IRM_VM_New'],
            delivery_type_key='irm_vm_id',
            table_name_contains='irm_vm',
            discover_contains='irm_vm',
        )
        phm_table = _resolve_existing_magicdata_table(
            ['IRM_PHM_1', 'IRM_PHM', 'IRM_Physical'],
            delivery_type_key='irm_phm_id',
            table_name_contains='irm_phm',
            discover_contains='irm_ph',
        )
        rack_table = _resolve_existing_magicdata_table(
            ['RackDetails'],
            delivery_type_key='rack_dataset_id',
            table_name_contains='rackdetails',
            discover_contains='rackdetails',
        )
        self.stdout.write(f'  VM table: {vm_table[2] + "." + vm_table[3] if vm_table else "MISSING"}')
        self.stdout.write(f'  PHM table: {phm_table[2] + "." + phm_table[3] if phm_table else "MISSING"}')
        self.stdout.write(f'  Rack table: {rack_table[2] + "." + rack_table[3] if rack_table else "MISSING"}')

        vm_rows = lookup_irm_vm_by_resource_service_name(irm_name)
        phm_rows = lookup_irm_phm_by_resource_service_name(irm_name)
        rack_rows = lookup_rack_details_by_irm_name(irm_name)
        self.stdout.write(
            f'  lookup {irm_name!r}: vm={len(vm_rows)} phm={len(phm_rows)} rack={len(rack_rows)}'
        )

        client = Client()
        for path in ('/services/ajax/session-refresh/', '/services/ajax/session-refresh'):
            response = client.get(
                path,
                HTTP_X_REQUESTED_WITH='XMLHttpRequest',
                HTTP_ACCEPT='application/json',
            )
            self.stdout.write(
                f'  anonymous {path} -> {response.status_code} '
                f'json={response.get("Content-Type", "")}'
            )
            if response.status_code != 401:
                self.stderr.write(self.style.ERROR(f'expected 401 JSON for anonymous {path}'))
                raise SystemExit(1)
            payload = response.json()
            if not payload.get('session_expired'):
                self.stderr.write(self.style.ERROR(f'anonymous {path} missing session_expired'))
                raise SystemExit(1)

        idle = int(getattr(settings, 'SESSION_IDLE_TIMEOUT_SECONDS', 3600))
        self.stdout.write(f'  SESSION_IDLE_TIMEOUT_SECONDS={idle}')
        self.stdout.write(f'  refresh url name={reverse("ajax_session_refresh")}')
        if not vm_table:
            self.stderr.write(self.style.ERROR('VM table was not resolved on MagicData'))
            raise SystemExit(1)
        self.stdout.write(self.style.SUCCESS('[verify_irm_session_fix] OK'))
