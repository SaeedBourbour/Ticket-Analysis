"""Soft-delete and relocate Primary / Sub / Micro without reusing retired codes."""
import logging
import os
import shutil

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.utils import timezone

from .models import (
    Service, SubService, MicroService, CodeProj, ServiceName, ServiceCatalog,
    ServiceOwner, ServiceVendor, ServiceDeliveryRecord, ServiceDescriptionMediator,
    TicketAnalysis, WorkGroupServiceListConfig, ServiceDataCenterMode, ServiceInfoRecord,
)

logger = logging.getLogger(__name__)

# SQL Server mediator tables keyed by ProjectId (same set used by delivery history).
_MEDIATOR_PROJECT_ID_TABLES = (
    'Mediator_IRM_PHM_ID', 'Mediator_IRM_VM_ID', 'Mediator_Rack_DataSet_ID',
    'Mediator_RackUnit_ID', 'Mediator_VDI_ID', 'Mediator_NR_ID', 'Mediator_Network_ID',
    'Mediator_DCIM', 'Mediator_SDM_Key', 'Mediator_Service_Descrtption', 'Mediator_IPBB_iPAM',
)

# CodeProj text fields that store FieldValue lists per mediator table.
_CODEPROJ_FIELD_TO_MEDIATOR = {
    'irm_phm_id': 'Mediator_IRM_PHM_ID',
    'irm_vm_id': 'Mediator_IRM_VM_ID',
    'rack_dataset_id': 'Mediator_Rack_DataSet_ID',
    'rackunit_id': 'Mediator_RackUnit_ID',
    'vdi_id': 'Mediator_VDI_ID',
    'nr_id': 'Mediator_NR_ID',
    'network_id': 'Mediator_Network_ID',
    'dcim': 'Mediator_DCIM',
    'prj_sdm_key': 'Mediator_SDM_Key',
    'service_description_id': 'Mediator_Service_Descrtption',
    'ipbb_ipam': 'Mediator_IPBB_iPAM',
}


def _stamp_deleted(obj, user):
    """Tombstone via UPDATE so MicroService.save() ID/prefix rules are not re-run."""
    now = timezone.now()
    type(obj).objects.filter(pk=obj.pk).update(
        is_deleted=True,
        deleted_at=now,
        deleted_by=user,
    )
    obj.is_deleted = True
    obj.deleted_at = now
    obj.deleted_by = user


def _tombstone_micro(micro, user):
    now = timezone.now()
    name = _reserve_unique_name(micro.microservice_name or 'micro', micro.microservice_id)
    MicroService.objects.filter(pk=micro.pk).update(
        microservice_name=name,
        is_deleted=True,
        deleted_at=now,
        deleted_by=user,
    )
    micro.microservice_name = name
    micro.is_deleted = True
    micro.deleted_at = now
    micro.deleted_by = user


def occupied_final_codes(exclude=None):
    occupied = set()
    for fc in CodeProj.objects.values_list('final_code', flat=True):
        if fc:
            occupied.add(str(fc).strip())
    if exclude:
        occupied -= {str(x).strip() for x in exclude if x}
    return occupied


def allocate_unique_final_code(primary_id, sub_id, preferred_mm, occupied, reserved_in_batch):
    """Keep preferred MM when free; otherwise assign the next free 00–99. Never duplicate a 9-digit PK."""
    order = [preferred_mm] + [i for i in range(100) if i != preferred_mm]
    for mm in order:
        code = build_final_code(primary_id, sub_id, mm)
        if code not in occupied and code not in reserved_in_batch:
            return mm, code
    raise ValidationError(
        f'No free 9-digit code under Primary {primary_id} / Sub {sub_id} (00–99 are all taken).'
    )


def _reserve_unique_name(original, code_token):
    marker = f' [DEL {code_token}]'
    base = (original or '').strip() or 'removed'
    max_len = 255
    if len(base) + len(marker) <= max_len:
        return base + marker
    return base[: max_len - len(marker)] + marker


def build_final_code(primary_id, sub_id, mm):
    return f"{str(int(primary_id)).zfill(3)}{str(int(sub_id)).zfill(4)}{str(int(mm)).zfill(2)}"


def mm_from_final_code(final_code):
    code = (final_code or '').strip()
    if len(code) >= 9:
        try:
            return int(code[7:9])
        except ValueError:
            return 0
    return 0


def retarget_code_proj(old_code, new_code, new_service=None, new_sub=None, new_micro=None, keep_micro=True):
    """Clone CodeProj to a new 9-digit PK and retarget related rows. Old PK is removed."""
    old_code = (old_code or '').strip()
    new_code = (new_code or '').strip()
    if not old_code or not new_code:
        raise ValidationError('Invalid service code.')
    if len(new_code) != 9 or not new_code.isdigit():
        raise ValidationError('New service code must be exactly 9 digits.')
    cp = CodeProj.objects.filter(pk=old_code).first()
    if not cp:
        return
    if old_code == new_code:
        updates = {}
        if new_service is not None:
            cp.service = new_service
            updates['service'] = new_service
        if new_sub is not None:
            cp.subservice = new_sub
            updates['subservice'] = new_sub
        if not keep_micro:
            cp.microservice = None
        elif new_micro is not None:
            cp.microservice = new_micro
        if updates or new_micro is not None or not keep_micro:
            cp.save()
        return

    if CodeProj.objects.filter(pk=new_code).exists():
        raise ValidationError(f'Code {new_code} is already in use.')

    field_names = [
        f.name for f in CodeProj._meta.fields
        if f.name != 'final_code'
    ]
    data = {}
    for name in field_names:
        data[name] = getattr(cp, name)
    data['final_code'] = new_code
    if new_service is not None:
        data['service'] = new_service
    if new_sub is not None:
        data['subservice'] = new_sub
    if not keep_micro:
        data['microservice'] = None
    elif new_micro is not None:
        data['microservice'] = new_micro

    CodeProj.objects.create(**data)

    cat = ServiceCatalog.objects.filter(pk=old_code).first()
    if cat:
        cat_fields = [f.name for f in ServiceCatalog._meta.fields if f.name != 'service_code_id']
        cat_data = {n: getattr(cat, n) for n in cat_fields}
        cat_data['service_code_id'] = new_code
        cat_data['service_documents'] = _rewrite_catalog_document_refs(
            cat_data.get('service_documents'), old_code, new_code
        )
        ServiceCatalog.objects.filter(pk=old_code).delete()
        ServiceCatalog.objects.create(**cat_data)
        _move_catalog_document_folder(old_code, new_code)

    # ServiceName may be stored as full code or 9-digit prefix
    sn_upd = {'code_project': new_code[:9]}
    if data.get('service'):
        sn_upd['primary_service_name'] = data['service'].service_name
    if data.get('subservice'):
        sn_upd['sub_service_name'] = data['subservice'].subservice_name
    if data.get('microservice'):
        sn_upd['micro_service_name'] = data['microservice'].microservice_name
    elif not keep_micro:
        sn_upd['micro_service_name'] = None
    ServiceName.objects.filter(code_project__in={old_code, old_code[:9]}).update(**sn_upd)
    ServiceOwner.objects.filter(service_code=old_code).update(service_code=new_code)
    ServiceVendor.objects.filter(service_code=old_code).update(service_code=new_code)
    ServiceDeliveryRecord.objects.filter(final_code=old_code).update(final_code=new_code)
    ServiceDescriptionMediator.objects.filter(project_id=old_code).update(project_id=new_code)
    TicketAnalysis.objects.filter(code_project=old_code).update(code_project=new_code)
    ServiceDataCenterMode.objects.filter(service_code=old_code).update(service_code=new_code)

    # service_info may already exist for new_code: catalog/owner/vendor post_save
    # signals call upsert_service_info_for_code during this same retarget.
    # Never INSERT blindly — that causes PK violation on dbo.service_info.
    info_old = ServiceInfoRecord.objects.filter(pk=old_code).first()
    if info_old:
        info_fields = [f.name for f in ServiceInfoRecord._meta.fields if f.name != 'final_code']
        info_payload = {n: getattr(info_old, n) for n in info_fields}
        ServiceInfoRecord.objects.filter(pk=old_code).delete()
        ServiceInfoRecord.objects.update_or_create(
            final_code=new_code,
            defaults=info_payload,
        )
    else:
        ServiceInfoRecord.objects.filter(pk=old_code).delete()

    for cfg in WorkGroupServiceListConfig.objects.all():
        codes = list(cfg.allowed_service_codes or [])
        if old_code in codes:
            cfg.allowed_service_codes = [new_code if c == old_code else c for c in codes]
            cfg.save(update_fields=['allowed_service_codes', 'updated_at'])

    # Critical for Service Delivery history + Service Details relations
    stats = retarget_all_related_data(old_code, new_code, code_proj=CodeProj.objects.filter(pk=new_code).first())
    logger.info('retarget_code_proj %s → %s related stats: %s', old_code, new_code, stats)
    CodeProj.objects.filter(pk=old_code).delete()


def _split_field_values(raw):
    if raw is None:
        return []
    out = []
    for part in str(raw).replace(';', ',').split(','):
        v = part.strip()
        if v:
            out.append(v)
    return out


def _discover_project_id_column(cursor, table_name):
    cursor.execute(
        """
        SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = %s
          AND LOWER(REPLACE(COLUMN_NAME, '_', '')) = 'projectid'
        """,
        [table_name],
    )
    row = cursor.fetchone()
    return row[0] if row else None


def _discover_column(cursor, table_name, *canonical_names):
    wanted = {str(n).lower().replace('_', '') for n in canonical_names}
    cursor.execute(
        """
        SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = %s
        """,
        [table_name],
    )
    for (name,) in cursor.fetchall():
        if str(name).lower().replace('_', '') in wanted:
            return name
    return None


def _table_exists(cursor, table_name):
    cursor.execute(
        """
        SELECT COUNT(*) FROM INFORMATION_SCHEMA.TABLES
        WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = %s
        """,
        [table_name],
    )
    return bool(cursor.fetchone()[0])


def _rewrite_catalog_document_refs(docs, old_code, new_code):
    """Rewrite catalog_documents/{old}/… paths inside service_documents JSON."""
    if not docs:
        return docs or {}
    old_code = (old_code or '').strip()
    new_code = (new_code or '').strip()
    if not old_code or not new_code or old_code == new_code:
        return docs

    def _rewrite_str(s):
        if not isinstance(s, str):
            return s
        return s.replace(f'catalog_documents/{old_code}/', f'catalog_documents/{new_code}/').replace(
            f'catalog_documents\\{old_code}\\', f'catalog_documents\\{new_code}\\'
        )

    if isinstance(docs, dict):
        return {k: _rewrite_str(v) if isinstance(v, str) else v for k, v in docs.items()}
    if isinstance(docs, list):
        out = []
        for item in docs:
            if isinstance(item, dict):
                out.append({k: _rewrite_str(v) if isinstance(v, str) else v for k, v in item.items()})
            elif isinstance(item, str):
                out.append(_rewrite_str(item))
            else:
                out.append(item)
        return out
    if isinstance(docs, str):
        return _rewrite_str(docs)
    return docs


def _move_catalog_document_folder(old_code, new_code):
    """Rename media/catalog_documents/{old} → {new} when present."""
    try:
        media_root = getattr(settings, 'MEDIA_ROOT', None) or ''
        if not media_root:
            return
        src = os.path.join(media_root, 'catalog_documents', old_code)
        dst = os.path.join(media_root, 'catalog_documents', new_code)
        if os.path.isdir(src) and not os.path.exists(dst):
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.move(src, dst)
            logger.info('Moved catalog documents folder %s → %s', src, dst)
        elif os.path.isdir(src) and os.path.isdir(dst):
            # Merge files then remove src
            for name in os.listdir(src):
                s = os.path.join(src, name)
                d = os.path.join(dst, name)
                if not os.path.exists(d):
                    shutil.move(s, d)
            try:
                os.rmdir(src)
            except OSError:
                pass
    except Exception as exc:
        logger.warning('Could not move catalog documents folder %s → %s: %s', old_code, new_code, exc)


def _merge_or_update_mediator_project_id(cursor, tbl, pid_col, fv_col, sd_col, old_code, new_code):
    """
    Move mediator rows from old_code → new_code.
    If (new_code, FieldValue) already exists (UNIQUE), merge delivery fields onto the
    surviving row and delete the old-code duplicate.
    """
    updated = 0
    merged = 0
    # 1) Direct update for FieldValues that do NOT already exist under new_code
    if fv_col:
        cursor.execute(
            f"""
            UPDATE t
            SET t.[{pid_col}] = %s
            FROM [dbo].[{tbl}] AS t
            WHERE LTRIM(RTRIM(CAST(t.[{pid_col}] AS NVARCHAR(100)))) = %s
              AND NOT EXISTS (
                    SELECT 1 FROM [dbo].[{tbl}] AS x
                    WHERE LTRIM(RTRIM(CAST(x.[{pid_col}] AS NVARCHAR(100)))) = %s
                      AND CAST(x.[{fv_col}] AS NVARCHAR(200)) = CAST(t.[{fv_col}] AS NVARCHAR(200))
              )
            """,
            [new_code, old_code, new_code],
        )
        updated += cursor.rowcount if cursor.rowcount is not None else 0
        # 2) For remaining old rows that collide on FieldValue: merge then delete
        cursor.execute(
            f"""
            SELECT t.[{fv_col}]
                 {(', t.[' + sd_col + ']') if sd_col else ', NULL'}
            FROM [dbo].[{tbl}] AS t
            WHERE LTRIM(RTRIM(CAST(t.[{pid_col}] AS NVARCHAR(100)))) = %s
            """,
            [old_code],
        )
        leftovers = cursor.fetchall()
        for row in leftovers:
            fv = row[0]
            old_sd = row[1] if len(row) > 1 else None
            if sd_col and old_sd and str(old_sd).strip():
                cursor.execute(
                    f"""
                    UPDATE [dbo].[{tbl}]
                    SET [{sd_col}] = COALESCE(
                            NULLIF(LTRIM(RTRIM(CAST([{sd_col}] AS NVARCHAR(100)))), ''),
                            %s
                        )
                    WHERE LTRIM(RTRIM(CAST([{pid_col}] AS NVARCHAR(100)))) = %s
                      AND CAST([{fv_col}] AS NVARCHAR(200)) = CAST(%s AS NVARCHAR(200))
                    """,
                    [str(old_sd).strip(), new_code, fv],
                )
            cursor.execute(
                f"""
                DELETE FROM [dbo].[{tbl}]
                WHERE LTRIM(RTRIM(CAST([{pid_col}] AS NVARCHAR(100)))) = %s
                  AND CAST([{fv_col}] AS NVARCHAR(200)) = CAST(%s AS NVARCHAR(200))
                """,
                [old_code, fv],
            )
            merged += cursor.rowcount if cursor.rowcount is not None else 0
    else:
        cursor.execute(
            f"""
            UPDATE [dbo].[{tbl}]
            SET [{pid_col}] = %s
            WHERE LTRIM(RTRIM(CAST([{pid_col}] AS NVARCHAR(100)))) = %s
            """,
            [new_code, old_code],
        )
        updated += cursor.rowcount if cursor.rowcount is not None else 0
    return updated + merged


def _retarget_sql_mediator_project_ids(old_code, new_code):
    """
    Update ProjectId on all known WF mediator tables.
    Returns {table: rows_updated}. Raises ValidationError only on total DB failure.
    """
    old_code = (old_code or '').strip()
    new_code = (new_code or '').strip()
    stats = {}
    if not old_code or not new_code or old_code == new_code:
        return stats
    try:
        with connection.cursor() as cursor:
            for tbl in _MEDIATOR_PROJECT_ID_TABLES:
                try:
                    if not _table_exists(cursor, tbl):
                        continue
                    col = _discover_project_id_column(cursor, tbl)
                    if not col:
                        logger.warning('Mediator table %s has no ProjectId column', tbl)
                        continue
                    fv_col = _discover_column(cursor, tbl, 'FieldValue', 'field_value')
                    sd_col = _discover_column(
                        cursor, tbl, 'servicedeliveryId', 'service_delivery_id', 'servicedeliveryid'
                    )
                    n = _merge_or_update_mediator_project_id(
                        cursor, tbl, col, fv_col, sd_col, old_code, new_code
                    )
                    stats[tbl] = n
                    if n:
                        logger.info('Retargeted %s rows in %s (%s → %s)', n, tbl, old_code, new_code)
                except Exception as exc:
                    logger.exception('Failed retargeting ProjectId on %s: %s', tbl, exc)
                    raise ValidationError(
                        f'Failed to retarget delivery/mediator data on {tbl}: {exc}'
                    )
    except ValidationError:
        raise
    except Exception as exc:
        logger.exception('Mediator ProjectId retarget failed: %s', exc)
        raise ValidationError(f'Failed to retarget mediator ProjectId data: {exc}')
    return stats


def _retarget_mediators_by_delivery_codes(new_code):
    """
    Repair path: set ProjectId=new_code for mediator rows whose servicedeliveryId
    belongs to ServiceDeliveryRecord rows already keyed by new_code.
    Fixes moves that updated Django tables but left Mediators on the old ProjectId.
    """
    new_code = (new_code or '').strip()
    stats = {}
    if not new_code:
        return stats
    delivery_codes = list(
        ServiceDeliveryRecord.objects.filter(final_code=new_code)
        .exclude(service_delivery_code__isnull=True)
        .exclude(service_delivery_code='')
        .values_list('service_delivery_code', flat=True)
        .distinct()
    )
    cp = CodeProj.objects.filter(pk=new_code).first()
    if cp and (cp.service_delivery_code or '').strip():
        delivery_codes.append(cp.service_delivery_code.strip())
    delivery_codes = sorted({str(c).strip() for c in delivery_codes if c and str(c).strip()})
    if not delivery_codes:
        return stats

    placeholders = ','.join(['%s'] * len(delivery_codes))
    try:
        with connection.cursor() as cursor:
            for tbl in _MEDIATOR_PROJECT_ID_TABLES:
                try:
                    if not _table_exists(cursor, tbl):
                        continue
                    pid_col = _discover_project_id_column(cursor, tbl)
                    sd_col = _discover_column(
                        cursor, tbl, 'servicedeliveryId', 'service_delivery_id', 'servicedeliveryid'
                    )
                    fv_col = _discover_column(cursor, tbl, 'FieldValue', 'field_value')
                    if not pid_col or not sd_col:
                        continue
                    # Find distinct old ProjectIds still holding these delivery codes
                    cursor.execute(
                        f"""
                        SELECT DISTINCT LTRIM(RTRIM(CAST([{pid_col}] AS NVARCHAR(100))))
                        FROM [dbo].[{tbl}]
                        WHERE [{sd_col}] IN ({placeholders})
                          AND LTRIM(RTRIM(CAST([{pid_col}] AS NVARCHAR(100)))) <> %s
                        """,
                        [*delivery_codes, new_code],
                    )
                    old_pids = [r[0] for r in cursor.fetchall() if r and r[0]]
                    n_total = 0
                    for old_pid in old_pids:
                        n_total += _merge_or_update_mediator_project_id(
                            cursor, tbl, pid_col, fv_col, sd_col, old_pid, new_code
                        )
                    if n_total:
                        stats[tbl] = n_total
                        logger.info(
                            'Repaired %s rows in %s via delivery codes → ProjectId=%s',
                            n_total, tbl, new_code,
                        )
                except Exception as exc:
                    logger.warning('Delivery-code repair on %s failed: %s', tbl, exc)
    except Exception as exc:
        logger.warning('Delivery-code mediator repair failed: %s', exc)
    return stats


def _retarget_mediators_by_field_values(new_code, code_proj=None):
    """
    Repair path: for FieldValues stored on the CodeProj row, move orphaned mediator
    rows (ProjectId not an active CodeProj) onto new_code, merging on UNIQUE conflicts.
    """
    new_code = (new_code or '').strip()
    stats = {}
    cp = code_proj or CodeProj.objects.filter(pk=new_code).first()
    if not cp or not new_code:
        return stats
    active_codes = {
        str(c).strip()
        for c in CodeProj.objects.filter(is_deleted=False).values_list('final_code', flat=True)
        if c
    }
    active_codes.add(new_code)
    try:
        with connection.cursor() as cursor:
            for field_name, tbl in _CODEPROJ_FIELD_TO_MEDIATOR.items():
                values = _split_field_values(getattr(cp, field_name, None))
                if not values:
                    continue
                try:
                    if not _table_exists(cursor, tbl):
                        continue
                    pid_col = _discover_project_id_column(cursor, tbl)
                    fv_col = _discover_column(cursor, tbl, 'FieldValue', 'field_value')
                    sd_col = _discover_column(
                        cursor, tbl, 'servicedeliveryId', 'service_delivery_id', 'servicedeliveryid'
                    )
                    if not pid_col or not fv_col:
                        continue
                    placeholders_fv = ','.join(['%s'] * len(values))
                    placeholders_active = ','.join(['%s'] * len(active_codes))
                    cursor.execute(
                        f"""
                        SELECT DISTINCT LTRIM(RTRIM(CAST([{pid_col}] AS NVARCHAR(100))))
                        FROM [dbo].[{tbl}]
                        WHERE CAST([{fv_col}] AS NVARCHAR(200)) IN ({placeholders_fv})
                          AND LTRIM(RTRIM(CAST([{pid_col}] AS NVARCHAR(100)))) <> %s
                          AND LTRIM(RTRIM(CAST([{pid_col}] AS NVARCHAR(100)))) NOT IN ({placeholders_active})
                        """,
                        [*values, new_code, *sorted(active_codes)],
                    )
                    old_pids = [r[0] for r in cursor.fetchall() if r and r[0]]
                    n_total = 0
                    for old_pid in old_pids:
                        n_total += _merge_or_update_mediator_project_id(
                            cursor, tbl, pid_col, fv_col, sd_col, old_pid, new_code
                        )
                    if n_total:
                        stats[tbl] = stats.get(tbl, 0) + n_total
                        logger.info(
                            'Repaired %s orphaned rows in %s via FieldValue list → ProjectId=%s',
                            n_total, tbl, new_code,
                        )
                except Exception as exc:
                    logger.warning('FieldValue repair on %s failed: %s', tbl, exc)
    except Exception as exc:
        logger.warning('FieldValue mediator repair failed: %s', exc)
    return stats


def _retarget_magicdata_codeproject(old_code, new_code):
    """Update CodeProject columns on MagicData destination tables (IRM_VM, IRM_Physical, …)."""
    old_code = (old_code or '').strip()
    new_code = (new_code or '').strip()
    stats = {}
    if not old_code or not new_code or old_code == new_code:
        return stats
    try:
        from django.db import connections
        from .models import MagicDataTable
    except Exception:
        return stats

    try:
        tables = list(MagicDataTable.objects.all())
    except Exception:
        tables = []

    # Always try common destination names even if MagicDataTable registry is empty
    candidates = {(t.db_alias or 'magicdata', (t.schema_name or 'dbo'), t.table_name) for t in tables}
    for name in ('IRM_VM', 'IRM_Physical', 'IRM_PHM', 'IRM_virtual', 'IRM_Virtual'):
        candidates.add(('magicdata', 'dbo', name))

    for db_alias, schema, table_name in candidates:
        try:
            if not table_name or not str(table_name).replace('_', '').isalnum():
                continue
            if db_alias not in connections.databases and db_alias != 'magicdata':
                continue
            conn = connections[db_alias] if db_alias in connections else connections['default']
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS
                    WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s
                      AND LOWER(REPLACE(COLUMN_NAME, '_', '')) = 'codeproject'
                    """,
                    [schema, table_name],
                )
                row = cursor.fetchone()
                if not row:
                    continue
                col = row[0]
                cursor.execute(
                    f"""
                    UPDATE [{schema}].[{table_name}]
                    SET [{col}] = %s
                    WHERE LTRIM(RTRIM(CAST([{col}] AS NVARCHAR(100)))) = %s
                    """,
                    [new_code, old_code],
                )
                n = cursor.rowcount if cursor.rowcount is not None else 0
                if n:
                    key = f'{db_alias}.{schema}.{table_name}'
                    stats[key] = n
                    logger.info('Retargeted MagicData CodeProject on %s: %s rows', key, n)
        except Exception as exc:
            logger.warning(
                'MagicData CodeProject retarget failed for %s.%s.%s: %s',
                db_alias, schema, table_name, exc,
            )
    return stats


def retarget_all_related_data(old_code, new_code, code_proj=None):
    """
    Ensure Service Delivery history, Service Details relations, and MagicData CodeProject
    follow a CodeProj move. Safe to call again for repair (idempotent for already-fixed rows).
    """
    old_code = (old_code or '').strip()
    new_code = (new_code or '').strip()
    result = {
        'mediator_by_old': {},
        'mediator_by_delivery': {},
        'mediator_by_fieldvalues': {},
        'magicdata_codeproject': {},
    }
    if not new_code:
        return result
    if old_code and old_code != new_code:
        result['mediator_by_old'] = _retarget_sql_mediator_project_ids(old_code, new_code)
        result['magicdata_codeproject'] = _retarget_magicdata_codeproject(old_code, new_code)
    # Always run delivery-code + FieldValue repairs against the new code
    result['mediator_by_delivery'] = _retarget_mediators_by_delivery_codes(new_code)
    result['mediator_by_fieldvalues'] = _retarget_mediators_by_field_values(new_code, code_proj=code_proj)
    return result


def repair_service_related_links(final_code, old_code=None):
    """
    Public repair entry for one service code (after a past move that left Mediators behind).
    """
    final_code = (final_code or '').strip()
    old_code = (old_code or '').strip() or None
    cp = CodeProj.objects.filter(pk=final_code).first()
    if not cp:
        raise ValidationError(f'Service code {final_code} not found.')
    # Also rewrite catalog docs if catalog exists under new code with old paths
    cat = ServiceCatalog.objects.filter(pk=final_code).first()
    if cat and old_code:
        rewritten = _rewrite_catalog_document_refs(cat.service_documents, old_code, final_code)
        if rewritten != cat.service_documents:
            cat.service_documents = rewritten
            cat.save(update_fields=['service_documents'])
        _move_catalog_document_folder(old_code, final_code)
    return retarget_all_related_data(old_code or '', final_code, code_proj=cp)


def preview_move_code_proj(code_proj, new_primary, new_sub, new_micro=None):
    """
    Preview 9-digit code for moving a single CodeProj to a new Primary/Sub/(optional Micro).

    Coding standard: PPP (3) + SSSS (4) + MM (2).
    Same Primary+Sub keeps the same final_code (only Micro FK may change).
    When Primary/Sub change: always allocate a NEW free MM (00–99) under the target
    path — lowest free slot first — so the last two digits are a fresh service code.
    """
    if not code_proj or not new_primary or not new_sub:
        raise ValidationError('Primary Service and Sub Service are required.')
    if new_sub.service_id != new_primary.service_id:
        raise ValidationError('Selected Sub Service does not belong to the selected Primary Service.')
    if getattr(new_primary, 'is_deleted', False) or getattr(new_sub, 'is_deleted', False):
        raise ValidationError('Cannot move into a deleted Primary or Sub Service.')
    if new_micro is not None:
        if getattr(new_micro, 'is_deleted', False):
            raise ValidationError('Cannot attach a deleted Micro Service.')
        if new_micro.subservice_id != new_sub.subservice_id:
            raise ValidationError('Selected Micro Service does not belong to the selected Sub Service.')

    old_code = (code_proj.final_code or '').strip()
    old_mm = mm_from_final_code(old_code)
    same_path = (
        code_proj.service_id == new_primary.service_id
        and code_proj.subservice_id == new_sub.subservice_id
    )
    if same_path:
        return {
            'old': old_code,
            'new': old_code,
            'mm': old_mm,
            'mm_changed': False,
            'code_changed': False,
            'path_changed': False,
            'primary_id': new_primary.service_id,
            'sub_id': new_sub.subservice_id,
            'micro_id': new_micro.microservice_id if new_micro else None,
        }

    occupied = occupied_final_codes(exclude={old_code})
    # Always assign a new free MM under target Primary+Sub (start from 00).
    # Do not reuse the old MM preference — move must create a new last-two-digit slot.
    mm, new_code = allocate_unique_final_code(
        new_primary.service_id, new_sub.subservice_id, 0, occupied, set(),
    )
    return {
        'old': old_code,
        'new': new_code,
        'mm': mm,
        'mm_changed': mm != old_mm,
        'code_changed': new_code != old_code,
        'path_changed': True,
        'primary_id': new_primary.service_id,
        'sub_id': new_sub.subservice_id,
        'micro_id': new_micro.microservice_id if new_micro else None,
        'primary_part': new_code[:3],
        'sub_part': new_code[3:7],
        'mm_part': new_code[7:9],
    }


@transaction.atomic
def apply_move_code_proj(code_proj, new_primary, new_sub, new_micro=None):
    """
    Move one CodeProj to a new tree path.

    - If Primary/Sub change: allocate a new free MM under the target path, retarget all
      relations, free the old code (old CodeProj PK is removed so the slot can be reused).
    - If only Micro changes under the same Primary+Sub: keep the same final_code and update the FK.
    """
    preview = preview_move_code_proj(code_proj, new_primary, new_sub, new_micro)
    old_code = preview['old']
    new_code = preview['new']
    keep_micro = new_micro is not None
    retarget_code_proj(
        old_code,
        new_code,
        new_service=new_primary,
        new_sub=new_sub,
        new_micro=new_micro,
        keep_micro=keep_micro,
    )
    return preview


def preview_move_sub(sub, new_primary):
    qs = list(CodeProj.objects.filter(subservice=sub))
    vacating = {str(cp.final_code).strip() for cp in qs if cp.final_code}
    occupied = occupied_final_codes(exclude=vacating)
    reserved = set()
    mappings = []
    for cp in qs:
        preferred = mm_from_final_code(cp.final_code)
        mm, new_code = allocate_unique_final_code(
            new_primary.service_id, sub.subservice_id, preferred, occupied, reserved,
        )
        reserved.add(new_code)
        mappings.append({
            'old': cp.final_code,
            'new': new_code,
            'mm_changed': mm != preferred,
        })
    return mappings


@transaction.atomic
def apply_move_sub(sub, new_primary, new_name=None):
    mappings = preview_move_sub(sub, new_primary)
    old_primary = sub.service
    if new_name:
        clash = SubService.objects.filter(
            service=new_primary, subservice_name=new_name.strip(), is_deleted=False
        ).exclude(pk=sub.pk).exists()
        if clash:
            raise ValidationError('A Sub Service with this name already exists under the target Primary.')
        sub.subservice_name = new_name.strip()
    sub.service = new_primary
    sub.save()
    for item in mappings:
        retarget_code_proj(
            item['old'], item['new'],
            new_service=new_primary, new_sub=sub, keep_micro=True,
        )
    return {
        'old_primary_id': old_primary.service_id,
        'new_primary_id': new_primary.service_id,
        'mappings': mappings,
    }


def next_micro_sequence_for_sub(sub, skip_zero=False):
    used = set()
    sid = str(sub.subservice_id)
    for micro in MicroService.objects.filter(subservice=sub):
        mid = str(micro.microservice_id)
        if mid.startswith(sid) and len(mid) > len(sid):
            try:
                used.add(int(mid[len(sid):]))
            except ValueError:
                pass
    prefix = f"{str(sub.service.service_id).zfill(3)}{sid.zfill(4)}"
    for fc in CodeProj.objects.values_list('final_code', flat=True):
        c = (fc or '').strip()
        if len(c) >= 9 and c[:7] == prefix:
            try:
                used.add(int(c[7:9]))
            except ValueError:
                pass
    start = 1 if skip_zero else 0
    for s in range(start, 100):
        if s not in used:
            return s
    raise ValidationError('No free Micro sequence (00–99) under the target Sub Service.')


def preview_move_micro(micro, new_sub):
    from .models import micro_sequence_from_id
    new_primary = new_sub.service
    same_sub = new_sub.pk == micro.subservice_id
    if same_sub:
        seq = micro_sequence_from_id(micro.microservice_id, micro.subservice_id) or 0
        new_ms_id = micro.microservice_id
    else:
        # Never reuse 00: MicroService.save() only allows 00 for the unnamed default row.
        seq = next_micro_sequence_for_sub(new_sub, skip_zero=True)
        new_ms_id = new_sub.subservice_id * 100 + seq

    qs = list(CodeProj.objects.filter(microservice=micro))
    vacating = {str(cp.final_code).strip() for cp in qs if cp.final_code}
    occupied = occupied_final_codes(exclude=vacating)
    reserved = set()
    mappings = []
    for cp in qs:
        preferred = seq if not same_sub else mm_from_final_code(cp.final_code)
        mm, new_code = allocate_unique_final_code(
            new_primary.service_id, new_sub.subservice_id, preferred, occupied, reserved,
        )
        reserved.add(new_code)
        mappings.append({
            'old': cp.final_code,
            'new': new_code,
            'mm_changed': mm != preferred,
        })
    return mappings, new_ms_id, seq


@transaction.atomic
def apply_move_micro(micro, new_sub, new_name=None, user=None):
    mappings, new_ms_id, seq = preview_move_micro(micro, new_sub)
    old_id = micro.microservice_id
    name = (new_name if new_name is not None else micro.microservice_name) or ''
    name = name.strip()

    if new_sub.pk == micro.subservice_id and new_ms_id == old_id:
        if name:
            micro.microservice_name = name
            micro.save()
        return {'old_micro_id': old_id, 'new_micro_id': old_id, 'mappings': mappings}

    clash = MicroService.objects.filter(
        subservice=new_sub, microservice_name=name, is_deleted=False,
    ).exists()
    if clash or not name:
        name = (name or 'Moved') + f' {seq:02d}'

    new_micro = MicroService(
        subservice=new_sub,
        microservice_name=name,
        created_by=micro.created_by,
        microservice_id=new_ms_id,
        is_default=False,
    )
    new_micro.save()
    new_primary = new_sub.service
    for item in mappings:
        retarget_code_proj(
            item['old'], item['new'],
            new_service=new_primary, new_sub=new_sub, new_micro=new_micro, keep_micro=True,
        )
    CodeProj.objects.filter(microservice=micro).update(microservice=new_micro)
    _tombstone_micro(micro, user)
    return {
        'old_micro_id': old_id,
        'new_micro_id': new_ms_id,
        'mappings': mappings,
        'reserved': True,
    }


def soft_delete_primary(service, user):
    if service.is_deleted:
        raise ValidationError('This Primary Service is already removed.')
    now = timezone.now()
    for sub in SubService.objects.filter(service=service, is_deleted=False):
        soft_delete_sub(sub, user, cascade_from_parent=True)
    CodeProj.objects.filter(service=service, is_deleted=False).update(
        is_deleted=True, deleted_at=now
    )
    service.service_name = _reserve_unique_name(service.service_name, service.service_id)
    service.is_deleted = True
    service.deleted_at = now
    service.deleted_by = user
    service.save()


def soft_delete_sub(sub, user, cascade_from_parent=False):
    if sub.is_deleted:
        if cascade_from_parent:
            return
        raise ValidationError('This Sub Service is already removed.')
    now = timezone.now()
    for micro in MicroService.objects.filter(subservice=sub, is_deleted=False):
        _tombstone_micro(micro, user)
    CodeProj.objects.filter(subservice=sub, is_deleted=False).update(
        is_deleted=True, deleted_at=now
    )
    sub.subservice_name = _reserve_unique_name(sub.subservice_name, sub.subservice_id)
    sub.is_deleted = True
    sub.deleted_at = now
    sub.deleted_by = user
    sub.save()


def soft_delete_micro(micro, user):
    if micro.is_deleted:
        raise ValidationError('This Micro Service is already removed.')
    now = timezone.now()
    CodeProj.objects.filter(microservice=micro, is_deleted=False).update(
        is_deleted=True, deleted_at=now
    )
    _tombstone_micro(micro, user)
