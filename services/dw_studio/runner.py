"""Execute a DwEtlPackage end-to-end."""
from __future__ import annotations

import logging
import traceback
from typing import Any, Callable

from django.utils import timezone

from services.models import DwEtlPackage, DwEtlRun

from .ddl import create_missing_tables
from .star import load_dimension, load_fact

logger = logging.getLogger(__name__)


def _append_log(run: DwEtlRun, line: str) -> None:
    stamp = timezone.now().strftime('%H:%M:%S')
    text = f'[{stamp}] {line}'
    run.log_text = ((run.log_text or '') + text + '\n')[-50000:]
    run.save(update_fields=['log_text'])


def run_package(
    package: DwEtlPackage,
    *,
    user=None,
    create_tables: bool = True,
) -> DwEtlRun:
    run = DwEtlRun.objects.create(
        package=package,
        status=DwEtlRun.STATUS_RUNNING,
        started_at=timezone.now(),
        triggered_by=user if getattr(user, 'is_authenticated', False) else None,
        stats_json={},
    )
    definition = package.definition_json if isinstance(package.definition_json, dict) else {}
    profile = package.connection
    if not profile:
        run.status = DwEtlRun.STATUS_FAILED
        run.error_summary = 'Package has no DW connection profile.'
        run.finished_at = timezone.now()
        run.save(update_fields=['status', 'error_summary', 'finished_at'])
        return run

    def log(msg: str) -> None:
        _append_log(run, msg)
        logger.info('DW Studio run %s: %s', run.pk, msg)

    stats: dict[str, Any] = {'dimensions': [], 'facts': [], 'ddl': {}}
    try:
        load_cfg = definition.get('load') if isinstance(definition.get('load'), dict) else {}
        batch_size = int(load_cfg.get('batch_size') or 5000)
        batch_size = max(100, min(batch_size, 20000))
        do_create = create_tables and bool(load_cfg.get('create_if_missing', True))

        log(f'Starting package "{package.name}" → {profile.host}/{profile.database}')
        if do_create:
            log('Creating missing destination tables…')
            stats['ddl'] = create_missing_tables(profile, definition)
            for d in stats['ddl'].get('dimensions') or []:
                log(f'  Dim {d.get("schema")}.{d.get("table")}: created={d.get("created")}')
            for f in stats['ddl'].get('facts') or []:
                log(f'  Fact {f.get("schema")}.{f.get("table")}: created={f.get("created")}')

        for dim in definition.get('dimensions') or []:
            if not isinstance(dim, dict):
                continue
            log(f'Loading dimension {dim.get("id") or dim.get("dest_table")}…')
            result = load_dimension(
                profile, definition, dim, batch_size=batch_size, log=log,
            )
            stats['dimensions'].append(result)

        for fact in definition.get('facts') or []:
            if not isinstance(fact, dict):
                continue
            log(f'Loading fact {fact.get("id") or fact.get("dest_table")}…')
            result = load_fact(
                profile, definition, fact, batch_size=batch_size, log=log,
            )
            stats['facts'].append(result)

        run.status = DwEtlRun.STATUS_SUCCESS
        run.stats_json = stats
        run.finished_at = timezone.now()
        run.save(update_fields=['status', 'stats_json', 'finished_at'])
        log('DONE — success')
        if package.status != DwEtlPackage.STATUS_READY:
            package.status = DwEtlPackage.STATUS_READY
            package.save(update_fields=['status', 'updated_at'])
    except Exception as exc:
        logger.exception('DW Studio package run failed')
        run.status = DwEtlRun.STATUS_FAILED
        run.error_summary = str(exc)[:4000]
        run.stats_json = stats
        run.finished_at = timezone.now()
        _append_log(run, f'FAILED: {exc}')
        _append_log(run, traceback.format_exc()[-2000:])
        run.save(update_fields=['status', 'error_summary', 'stats_json', 'finished_at', 'log_text'])
    return run


def serialize_run(run: DwEtlRun) -> dict[str, Any]:
    return {
        'id': run.pk,
        'package_id': run.package_id,
        'package_name': run.package.name if run.package_id else '',
        'status': run.status,
        'started_at': run.started_at.isoformat(timespec='seconds') if run.started_at else '',
        'finished_at': run.finished_at.isoformat(timespec='seconds') if run.finished_at else '',
        'log_text': run.log_text or '',
        'stats': run.stats_json or {},
        'error_summary': run.error_summary or '',
        'triggered_by': (
            run.triggered_by.get_username() if run.triggered_by_id else ''
        ),
    }
