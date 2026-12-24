import os
import sys

from django.apps import AppConfig


class ServicesConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'services'

    def ready(self):
        from django.utils import timezone as django_timezone
        from .timezone_utils import app_now

        # Unified clock: aware when USE_TZ=True, Tehran-naive when USE_TZ=False
        django_timezone.now = app_now

        if any(x in sys.argv for x in ('migrate', 'makemigrations', 'check', 'test')):
            return
        if 'runserver' in sys.argv and os.environ.get('RUN_MAIN') != 'true':
            return

        # manage.py commands (deploy_*, shell, …) must not start background
        # SFTP/SDM schedulers — they race with the command. runserver and
        # WSGI/waitress/gunicorn still start them normally.
        argv0 = (sys.argv[0] if sys.argv else '').replace('\\', '/').lower()
        is_manage_py = argv0.endswith('manage.py')
        is_runserver = 'runserver' in sys.argv
        start_background_schedulers = (not is_manage_py) or is_runserver

        try:
            from django.db.models.signals import post_save
            from .models import (
                ServiceCatalog, ServiceDataCenterMode, ServiceName, ServiceOwner, ServiceVendor,
            )
            from .service_info_dashboard import upsert_service_info_for_code

            def _on_catalog_save(sender, instance, **kwargs):
                upsert_service_info_for_code(instance.service_code_id)

            def _on_service_name_save(sender, instance, **kwargs):
                upsert_service_info_for_code(instance.code_project)

            def _on_owner_or_vendor_save(sender, instance, **kwargs):
                upsert_service_info_for_code(instance.service_code)

            def _on_dc_mode_save(sender, instance, **kwargs):
                upsert_service_info_for_code(instance.service_code)

            post_save.connect(_on_catalog_save, sender=ServiceCatalog, weak=False)
            post_save.connect(_on_service_name_save, sender=ServiceName, weak=False)
            post_save.connect(_on_owner_or_vendor_save, sender=ServiceOwner, weak=False)
            post_save.connect(_on_owner_or_vendor_save, sender=ServiceVendor, weak=False)
            post_save.connect(_on_dc_mode_save, sender=ServiceDataCenterMode, weak=False)
        except Exception:
            pass
        if not start_background_schedulers:
            return
        # Child SFTP sync subprocesses set this so they never nest another scheduler.
        if os.environ.get('TAN_DISABLE_INAPP_SCHEDULER', '').strip().lower() in (
            '1', 'true', 'yes', 'on',
        ):
            return
        try:
            from .destination_sync_views import start_destination_sync_scheduler
            start_destination_sync_scheduler()
        except Exception:
            pass
        try:
            from .ticket_analysis_new_sync import start_ta_new_sdm_sync_scheduler
            start_ta_new_sdm_sync_scheduler()
        except Exception:
            pass
