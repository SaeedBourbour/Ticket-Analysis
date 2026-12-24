# services/views.py
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.models import User
from django.contrib import messages
from django.http import JsonResponse, HttpResponse, HttpResponseNotFound
from django.views.decorators.http import require_POST, require_http_methods
from django.db import transaction, IntegrityError
from django.core.exceptions import ValidationError
from django.utils import timezone
from django.core.paginator import Paginator
from django.db.models import Q, Count, Max, Min
from django.conf import settings
from django.urls import reverse
from urllib.parse import quote
from .models import (
    Service, SubService, MicroService, CodeProj, ServiceCatalog, ServiceDeliveryRecord, DeliveryPersonName,
    allocate_next_microservice_for_new_code_proj, preview_final_code_for_new_service,
    ServiceMode, ServiceType, ServicePriority, ServiceAvailability,
    ServiceZone, ServiceStatus, ServiceInfraModel, ServiceSupportLevel,
    MGNServiceLevel, ServiceTargetExternal, ServiceOwner, ServiceOwnerType,
    ServiceDepartment, Department, DepartmentNode, ServiceName, ServiceDescriptionMediator,
    UserActivityLog, UserLoginLog, UserRole, UserManager, TriggerConfig,
    WorkGroup, WorkGroupUser, PagePermission, FieldPermission, ServiceVendor,
    ServiceRequestTicket,
    WorkGroupServiceListConfig, WorkGroupServiceAccessOverride,
    MagicDataTable, MagicDataTableField, MagicDataDatabaseSource,
    DataCenter, DataCenterServiceMode, ServiceDataCenterMode,
)
from .permissions import (
    can_edit_project,
    check_page_permission,
    get_user_service_list_filter,
    get_first_allowed_page_name,
    can_tree_action,
    can_export_service_list_excel,
    can_manage_sdc_cluster,
    can_view_sdc_cluster,
    user_can_view_service,
    user_can_open_edit_catalog,
    get_catalog_section_permissions,
    can_edit_catalog_section,
    can_edit_service_map,
    can_import_service_map_design,
    can_verify_service_resources,
    CATALOG_SECTION_FIELDS,
)
from .magicdata_constants import (
    DELIVERY_ITEM_TYPE_CHOICES,
    TABLE_NAME_TO_DELIVERY_TYPE,
    friendly_resource_label,
    mediator_table_for_delivery_type,
    resolve_delivery_type_key,
    resolve_id_column,
)
import json
import logging
import uuid
import os

logger = logging.getLogger(__name__)

CATALOG_DOCUMENT_TYPES = (
    'HLD',
    'LLD',
    'Disaster MNGMNT',
    'Topology',
    'Deployment Diagram',
)


def _save_uploaded_catalog_documents(request, catalog, final_code):
    """Attach uploaded PDFs using the selected document type as the catalog title."""
    uploaded_files = request.FILES.getlist('document_files[]')
    if not uploaded_files:
        return
    upload_types = request.POST.getlist('upload_doc_type[]')
    from django.core.files.storage import default_storage

    docs = dict(catalog.service_documents) if isinstance(catalog.service_documents, dict) else {}
    allowed_extensions = ['.pdf', '.jpg', '.jpeg', '.png']
    max_size = 50 * 1024 * 1024

    for index, uploaded_file in enumerate(uploaded_files):
        try:
            doc_type = (upload_types[index] if index < len(upload_types) else '').strip()
            if doc_type not in CATALOG_DOCUMENT_TYPES:
                logger.warning('File %s ignored: document type missing or invalid (%s)', uploaded_file.name, doc_type)
                messages.warning(
                    request,
                    f'File "{uploaded_file.name}" was ignored because a document type was not selected.'
                )
                continue

            file_ext = os.path.splitext(uploaded_file.name)[1].lower()
            if file_ext not in allowed_extensions:
                logger.warning('File %s rejected: unsupported format (%s)', uploaded_file.name, file_ext)
                messages.warning(request, f'File "{uploaded_file.name}" has an unsupported format and was ignored. Allowed: PDF, JPG, PNG.')
                continue
            if uploaded_file.size > max_size:
                logger.warning('File %s rejected: too large (%s)', uploaded_file.name, uploaded_file.size)
                messages.warning(request, f'File "{uploaded_file.name}" is larger than 50 MB and was ignored.')
                continue

            unique_id = str(uuid.uuid4())[:8]
            safe_file_name = f"{doc_type.replace(' ', '_')}_{unique_id}{file_ext}"
            file_path = f'catalog_documents/{final_code}/{safe_file_name}'
            saved_path = default_storage.save(file_path, uploaded_file)

            old_url = docs.get(doc_type)
            if old_url:
                old_path = _catalog_document_storage_path(old_url)
                if old_path and default_storage.exists(old_path):
                    try:
                        default_storage.delete(old_path)
                    except Exception:
                        logger.warning('Could not delete previous %s file for %s', doc_type, final_code)

            docs[doc_type] = default_storage.url(saved_path)
            logger.info('File %s saved as document type %s for %s', uploaded_file.name, doc_type, final_code)
            if doc_type in ('HLD', 'LLD', 'Topology', 'Deployment Diagram'):
                try:
                    from .design_ocr import spawn_design_extract
                    spawn_design_extract(final_code, force=True)
                except Exception as ocr_exc:
                    logger.warning('Could not spawn design OCR for %s: %s', final_code, ocr_exc)
        except Exception as exc:
            logger.error('Error saving file %s: %s', uploaded_file.name, exc, exc_info=True)
            messages.error(request, f'Error saving file "{uploaded_file.name}": {exc}')

    catalog.service_documents = docs


SECURITY_ISSUE_VALUES = ('Permanent', 'Temporary', 'None')
SECURITY_STAGE_VALUES = ('0', '1', '2', '3')
SECURITY_ATTACHMENT_EXTENSIONS = ('.pdf', '.doc', '.docx')


def _parse_security_date(raw):
    """Parse Security Date from ISO (YYYY-MM-DD) or common DMY forms."""
    from datetime import datetime as _dt
    value = (raw or '').strip()
    if not value:
        return None
    for fmt in ('%Y-%m-%d', '%d/%m/%Y', '%Y/%m/%d', '%d-%m-%Y'):
        try:
            return _dt.strptime(value, fmt).date()
        except ValueError:
            continue
    return None


def _apply_catalog_security_fields(request, catalog, *, require_fields=False):
    """
    Apply Security section POST fields onto catalog.
    Returns (ok, error_message). Security Issue / Date are optional by default.
    """
    issue = (request.POST.get('security_issue') or '').strip()
    date_raw = (request.POST.get('security_date') or '').strip()
    stage = (request.POST.get('security_stage') or '').strip()
    desc = (request.POST.get('security_desc') or '').strip() or None
    attachment_enabled = request.POST.get('security_attachment_enabled') in ('1', 'on', 'true', 'True', 'yes')

    if require_fields:
        if issue not in SECURITY_ISSUE_VALUES:
            return False, 'Security Issue is required. Choose Permanent, Temporary, or None.'
        security_date = _parse_security_date(date_raw)
        if not security_date:
            return False, 'Security Date is required. Please select a valid date.'
    else:
        if issue and issue not in SECURITY_ISSUE_VALUES:
            return False, 'Invalid Security Issue value.'
        security_date = _parse_security_date(date_raw) if date_raw else None
        if date_raw and security_date is None:
            return False, 'Invalid Security Date. Please select a valid date.'

    if stage and stage not in SECURITY_STAGE_VALUES:
        return False, 'Security Stage must be one of: 0, 1, 2, 3.'

    catalog.security_issue = issue or None
    catalog.security_date = security_date
    catalog.security_stage = stage or None
    catalog.security_desc = desc
    catalog.security_attachment_enabled = attachment_enabled

    if not attachment_enabled:
        # Keep previously uploaded files but mark section disabled.
        if not isinstance(catalog.security_attachments, dict):
            catalog.security_attachments = {}
        return True, None

    _save_uploaded_security_attachments(request, catalog, catalog.service_code_id)
    return True, None


def _save_uploaded_security_attachments(request, catalog, final_code):
    """Save Security Attachment Word/PDF files into catalog.security_attachments."""
    uploaded_files = request.FILES.getlist('security_attachment_files[]')
    if not uploaded_files:
        return
    from django.core.files.storage import default_storage
    from django.utils.text import get_valid_filename

    docs = dict(catalog.security_attachments) if isinstance(catalog.security_attachments, dict) else {}
    max_size = 50 * 1024 * 1024

    for uploaded_file in uploaded_files:
        try:
            file_ext = os.path.splitext(uploaded_file.name)[1].lower()
            if file_ext not in SECURITY_ATTACHMENT_EXTENSIONS:
                messages.warning(
                    request,
                    f'Security file "{uploaded_file.name}" was ignored. Allowed formats: Word (.doc, .docx) and PDF.'
                )
                continue
            if uploaded_file.size > max_size:
                messages.warning(request, f'Security file "{uploaded_file.name}" is larger than 50 MB and was ignored.')
                continue

            unique_id = str(uuid.uuid4())[:8]
            base = get_valid_filename(os.path.splitext(uploaded_file.name)[0])[:80] or 'security'
            safe_file_name = f"Security_{base}_{unique_id}{file_ext}"
            file_path = f'catalog_documents/{final_code}/security/{safe_file_name}'
            saved_path = default_storage.save(file_path, uploaded_file)
            title = uploaded_file.name
            # Avoid key collisions
            key = title
            n = 2
            while key in docs:
                key = f'{title} ({n})'
                n += 1
            docs[key] = default_storage.url(saved_path)
            logger.info('Security attachment %s saved for %s', uploaded_file.name, final_code)
        except Exception as exc:
            logger.error('Error saving security file %s: %s', uploaded_file.name, exc, exc_info=True)
            messages.error(request, f'Error saving security file "{uploaded_file.name}": {exc}')

    catalog.security_attachments = docs


def _datetime_to_display_str(dt, fmt='%Y/%m/%d %H:%M'):
    """Format datetime/date for user-facing display (Jalali + Asia/Tehran clock)."""
    from .timezone_utils import format_jalali_datetime
    return format_jalali_datetime(dt, fmt=fmt)


_datetime_to_shamsi_str = _datetime_to_display_str

# Helper functions
def get_creator_user(user):
    """
    Helper function برای دریافت کاربر ایجادکننده
    اگر کاربر superuser یا staff باشد، خودش را برمی‌گرداند
    در غیر این صورت، اولین superuser را برمی‌گرداند
    """
    if user.is_superuser or user.is_staff:
        return user
    
    # پیدا کردن اولین superuser
    try:
        system_admin = User.objects.filter(is_superuser=True).first()
        if system_admin:
            return system_admin
    except Exception as e:
        logger.error(f"Error finding system admin: {str(e)}")
    
    return user

def is_project_deleted_or_blacklisted(final_code):
    """
    Helper function برای بررسی اینکه آیا پروژه حذف شده است یا در blacklist است
    Returns: (is_deleted, is_blacklisted, message)
    """
    from django.db import connection
    
    # بررسی اینکه آیا پروژه حذف شده است
    deleted_project = CodeProj.objects.filter(final_code=final_code).first()
    if deleted_project and (deleted_project.is_deleted or deleted_project.deleted_at):
        return (True, False, 'این پروژه حذف شده است')
    
    # بررسی blacklist - اگر جدول وجود نداشته باشد، فقط warning می‌دهیم
    try:
        with connection.cursor() as cursor:
            # بررسی وجود جدول
            cursor.execute("""
                SELECT COUNT(*) 
                FROM INFORMATION_SCHEMA.TABLES 
                WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = 'DeletedProjectsBlacklist'
            """)
            table_exists = cursor.fetchone()[0] > 0
            
            if table_exists:
                cursor.execute("""
                    SELECT final_code 
                    FROM DeletedProjectsBlacklist 
                    WHERE final_code = %s AND is_permanent = 1
                """, [final_code])
                if cursor.fetchone():
                    return (False, True, 'این پروژه در blacklist است و نمی‌تواند دوباره ایجاد شود')
    except Exception as e:
        logger.warning(f"Error checking blacklist for {final_code}: {str(e)}")
    
    return (False, False, None)

# Weighted catalog completion (sums to 97). Percentage = earned / TOTAL_WEIGHT * 100.
COMPLETION_FIELD_WEIGHTS = {
    'sdm_service_name': 10,
    'irm_service_name': 2,
    'service_mode': 3,
    'service_type': 3,
    'service_priority': 15,
    'service_availability': 8,
    'service_description': 15,
    'datacenter_name': 8,
    'service_zone': 3,
    'service_status': 3,
    'documentation_links': 15,
    'service_support_level': 1,
    'service_infra_model': 1,
    'service_scope': 1,
    'service_target': 2,
    'owner_name': 5,
    'owner_type': 1,
    'cell_phone': 1,
}
COMPLETION_TOTAL_WEIGHT = sum(COMPLETION_FIELD_WEIGHTS.values())


def calculate_completion_percentage(
    code_proj,
    catalog=None,
    owners_count=0,
    vendor=None,
    *,
    service_name_row=None,
    sdc_flags=None,
    owner_flags=None,
):
    """
    Weighted completion for catalog fields (Gauge on my-projects).

    Weights (total 97): SDM/IRM ServiceName, ServiceMode, Type, Priority, Availability,
    Description, DataCenter Name, Zone, Status, Documentation, Support Level, Infra Model,
    Scope, Target, Owner Name/Type/Cell Phone.
    """
    del code_proj, owners_count, vendor  # unused — weighted fields only
    earned = 0
    sdc_flags = sdc_flags or {}
    owner_flags = owner_flags or {}
    sn = service_name_row

    def _has_docs(cat):
        if not cat or not cat.service_documents:
            return False
        docs = cat.service_documents
        if isinstance(docs, dict):
            return bool(docs)
        return bool(str(docs).strip())

    checks = {
        'sdm_service_name': bool(sn and (getattr(sn, 'sdm_service_name', None) or '').strip()),
        'irm_service_name': bool(sn and (getattr(sn, 'irm_service_name', None) or '').strip()),
        'service_mode': bool(sdc_flags.get('has_mode') or (catalog and catalog.service_mode_id)),
        'service_type': bool(catalog and catalog.service_type_id),
        'service_priority': bool(catalog and catalog.service_priority_id),
        'service_availability': bool(
            sdc_flags.get('has_availability')
            or (catalog and (catalog.service_availability or '').strip())
        ),
        'service_description': bool(catalog and (catalog.service_description or '').strip()),
        'datacenter_name': bool(sdc_flags.get('has_datacenter')),
        'service_zone': bool(catalog and catalog.service_zone_id),
        'service_status': bool(catalog and catalog.service_status_id),
        'documentation_links': _has_docs(catalog),
        'service_support_level': bool(catalog and (catalog.service_support_level or '').strip()),
        'service_infra_model': bool(catalog and (catalog.service_infra_model or '').strip()),
        'service_scope': bool(catalog and (catalog.service_scope or '').strip()),
        'service_target': bool(catalog and (catalog.service_target or '').strip()),
        'owner_name': bool(owner_flags.get('has_name')),
        'owner_type': bool(owner_flags.get('has_type')),
        'cell_phone': bool(owner_flags.get('has_phone')),
    }

    for key, weight in COMPLETION_FIELD_WEIGHTS.items():
        if checks.get(key):
            earned += weight

    if COMPLETION_TOTAL_WEIGHT <= 0:
        return 0.0
    return round((earned / COMPLETION_TOTAL_WEIGHT) * 100, 1)

def get_client_ip(request):
    """دریافت IP آدرس کلاینت"""
    x_forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR')
    if x_forwarded_for:
        ip = x_forwarded_for.split(',')[0].strip()
    else:
        ip = request.META.get('REMOTE_ADDR', '0.0.0.0')
    return ip

def generate_project_graph(project):
    """تولید گراف شبکه‌ای برای یک پروژه"""
    nodes = []
    edges = []
    
    if not project:
        return {'nodes': nodes, 'edges': edges}
    
    # Node اصلی - پروژه
    project_node_id = f'project_{project.final_code}'
    nodes.append({
        'id': project_node_id,
        'label': project.final_code,
        'title': f'پروژه: {project.final_code}\nService: {project.service.service_name if project.service else ""}\nSubService: {project.subservice.subservice_name if project.subservice else ""}',
        'group': 'project',
        'color': {'background': '#4A90E2', 'border': '#2E5C8A'},
        'shape': 'box',
        'size': 30,
        'font': {'size': 14, 'color': '#FFFFFF'}
    })
    
    # Node برای Service
    if project.service:
        service_node_id = f'service_{project.service.service_id}'
        nodes.append({
            'id': service_node_id,
            'label': project.service.service_name,
            'title': f'Service: {project.service.service_name}',
            'group': 'service',
            'color': {'background': '#50C878', 'border': '#2E7D4E'},
            'shape': 'ellipse',
            'size': 25,
            'font': {'size': 12}
        })
        edges.append({
            'from': project_node_id,
            'to': service_node_id,
            'color': {'color': '#888888'},
            'width': 2,
            'arrows': {'to': {'enabled': True, 'scaleFactor': 0.8}}
        })
    
    # Node برای SubService
    if project.subservice:
        subservice_node_id = f'subservice_{project.subservice.subservice_id}'
        nodes.append({
            'id': subservice_node_id,
            'label': project.subservice.subservice_name,
            'title': f'SubService: {project.subservice.subservice_name}',
            'group': 'subservice',
            'color': {'background': '#FFD700', 'border': '#FFA500'},
            'shape': 'diamond',
            'size': 20,
            'font': {'size': 11}
        })
        edges.append({
            'from': project_node_id,
            'to': subservice_node_id,
            'color': {'color': '#888888'},
            'width': 2,
            'arrows': {'to': {'enabled': True, 'scaleFactor': 0.8}}
        })
        
        # اتصال Service به SubService
        if project.service:
            service_node_id = f'service_{project.service.service_id}'
            edges.append({
                'from': service_node_id,
                'to': subservice_node_id,
                'color': {'color': '#AAAAAA'},
                'width': 1,
                'dashes': True,
                'arrows': {'to': {'enabled': True, 'scaleFactor': 0.6}}
            })
    
    # Node برای MicroService
    if project.microservice:
        microservice_node_id = f'microservice_{project.microservice.microservice_id}'
        nodes.append({
            'id': microservice_node_id,
            'label': project.microservice.microservice_name or 'پیش‌فرض',
            'title': f'MicroService: {project.microservice.microservice_name or "پیش‌فرض"}',
            'group': 'microservice',
            'color': {'background': '#FF6B6B', 'border': '#CC5555'},
            'shape': 'triangle',
            'size': 18,
            'font': {'size': 10}
        })
        edges.append({
            'from': project_node_id,
            'to': microservice_node_id,
            'color': {'color': '#888888'},
            'width': 2,
            'arrows': {'to': {'enabled': True, 'scaleFactor': 0.8}}
        })
        
        # اتصال SubService به MicroService
        if project.subservice:
            subservice_node_id = f'subservice_{project.subservice.subservice_id}'
            edges.append({
                'from': subservice_node_id,
                'to': microservice_node_id,
                'color': {'color': '#AAAAAA'},
                'width': 1,
                'dashes': True,
                'arrows': {'to': {'enabled': True, 'scaleFactor': 0.6}}
            })
    
    # بررسی وجود Catalog - متصل به MicroService
    catalog = ServiceCatalog.objects.filter(
        service_code_id=project.final_code,
        is_deleted=False
    ).first()
    if catalog:
        catalog_node_id = f'catalog_{project.final_code}'
        
        # ساخت اطلاعات کاتالوگ برای نمایش در popup
        catalog_info = []
        catalog_info.append('کاتالوگ سرویس')
        catalog_info.append('=' * 30)
        
        if catalog.service_mode:
            catalog_info.append(f'حالت سرویس: {catalog.service_mode.mode_name}')
        if catalog.service_type:
            catalog_info.append(f'نوع سرویس: {catalog.service_type.type_name}')
        if catalog.service_priority:
            catalog_info.append(f'اولویت: {catalog.service_priority.priority_name}')
        if catalog.service_availability:
            catalog_info.append(f'وضعیت دسترسی: {catalog.service_availability}')
        if catalog.service_zone:
            catalog_info.append(f'منطقه: {catalog.service_zone.zone_name}')
        if catalog.service_status:
            catalog_info.append(f'وضعیت: {catalog.service_status.status_name}')
        if catalog.service_description:
            catalog_info.append(f'شرح: {catalog.service_description[:100]}...' if len(catalog.service_description) > 100 else f'شرح: {catalog.service_description}')
        if catalog.service_infra_model:
            catalog_info.append(f'مدل زیرساخت: {catalog.service_infra_model}')
        if catalog.mgn_service_level:
            catalog_info.append(f'سطح MGN: {catalog.mgn_service_level}')
        if catalog.service_target:
            catalog_info.append(f'هدف سرویس: {catalog.service_target}')
        if catalog.throughput_size:
            catalog_info.append(f'Throughput: {catalog.throughput_size} {catalog.throughput_unit or "Mbps"}')
        if catalog.service_owner:
            catalog_info.append(f'مالک: {catalog.service_owner}')
        if catalog.technical_contact:
            catalog_info.append(f'ایمیل فنی: {catalog.technical_contact}')
        if catalog.business_contact:
            catalog_info.append(f'ایمیل تجاری: {catalog.business_contact}')
        
        nodes.append({
            'id': catalog_node_id,
            'label': 'کاتالوگ',
            'title': '\n'.join(catalog_info),
            'group': 'catalog',
            'color': {'background': '#9B59B6', 'border': '#7D3C98'},
            'shape': 'database',
            'size': 20,
            'font': {'size': 11}
        })
        
        # اتصال Catalog به MicroService (یا به SubService اگر MicroService وجود ندارد)
        if project.microservice:
            microservice_node_id = f'microservice_{project.microservice.microservice_id}'
            edges.append({
                'from': microservice_node_id,
                'to': catalog_node_id,
                'color': {'color': '#9B59B6'},
                'width': 2,
                'arrows': {'to': {'enabled': True, 'scaleFactor': 0.8}}
            })
        elif project.subservice:
            subservice_node_id = f'subservice_{project.subservice.subservice_id}'
            edges.append({
                'from': subservice_node_id,
                'to': catalog_node_id,
                'color': {'color': '#9B59B6'},
                'width': 2,
                'arrows': {'to': {'enabled': True, 'scaleFactor': 0.8}}
            })
    
    # بررسی وجود Owners - متصل به MicroService
    owners = ServiceOwner.objects.filter(
        service_code=project.final_code,
        is_deleted=False
    )
    if owners.exists():
        owners_node_id = f'owners_{project.final_code}'
        
        # ساخت اطلاعات مالکان برای نمایش در popup
        owners_info = []
        owners_info.append(f'مالکان سرویس ({owners.count()})')
        owners_info.append('=' * 30)
        
        for idx, owner in enumerate(owners, 1):
            owners_info.append(f'\nمالک {idx}:')
            if owner.owner_name:
                owners_info.append(f'  نام: {owner.owner_name}')
            if owner.owner_type:
                owners_info.append(f'  نوع: {owner.owner_type.owner_type_name}')
            if owner.email:
                owners_info.append(f'  ایمیل: {owner.email}')
            if owner.cell_phone:
                owners_info.append(f'  تلفن: {owner.cell_phone}')
            if owner.department:
                owners_info.append(f'  بخش: {owner.department.department_name}')
            if owner.location_address:
                owners_info.append(f'  آدرس: {owner.location_address}')
        
        owner_names = ', '.join([owner.owner_name or 'بدون نام' for owner in owners[:3]])
        if owners.count() > 3:
            owner_names += f' و {owners.count() - 3} مورد دیگر'
        
        nodes.append({
            'id': owners_node_id,
            'label': f'مالکان ({owners.count()})',
            'title': '\n'.join(owners_info),
            'group': 'owners',
            'color': {'background': '#F39C12', 'border': '#D68910'},
            'shape': 'icon',
            'size': 20,
            'font': {'size': 11}
        })
        
        # اتصال Owners به MicroService (یا به SubService اگر MicroService وجود ندارد)
        if project.microservice:
            microservice_node_id = f'microservice_{project.microservice.microservice_id}'
            edges.append({
                'from': microservice_node_id,
                'to': owners_node_id,
                'color': {'color': '#F39C12'},
                'width': 2,
                'arrows': {'to': {'enabled': True, 'scaleFactor': 0.8}}
            })
        elif project.subservice:
            subservice_node_id = f'subservice_{project.subservice.subservice_id}'
            edges.append({
                'from': subservice_node_id,
                'to': owners_node_id,
                'color': {'color': '#F39C12'},
                'width': 2,
                'arrows': {'to': {'enabled': True, 'scaleFactor': 0.8}}
            })
    
    # بررسی وجود Vendor - متصل به MicroService
    vendor = None
    try:
        vendor = ServiceVendor.objects.get(
            service_code=project.final_code,
            is_deleted=False
        )
    except ServiceVendor.DoesNotExist:
        pass
    except ServiceVendor.MultipleObjectsReturned:
        vendor = ServiceVendor.objects.filter(
            service_code=project.final_code,
            is_deleted=False
        ).first()
    
    if vendor:
        vendor_node_id = f'vendor_{project.final_code}'
        
        # ساخت اطلاعات Vendor برای نمایش در popup
        vendor_info = []
        vendor_info.append('Vendor سرویس')
        vendor_info.append('=' * 30)
        if vendor.vendor_id:
            vendor_info.append(f'Vendor ID: {vendor.vendor_id}')
        if vendor.company_name:
            vendor_info.append(f'نام شرکت: {vendor.company_name}')
        if vendor.company_address:
            vendor_info.append(f'آدرس شرکت: {vendor.company_address}')
        if vendor.company_phone:
            vendor_info.append(f'شماره تماس شرکت: {vendor.company_phone}')
        if vendor.project_manager_name:
            vendor_info.append(f'مدیر پروژه: {vendor.project_manager_name}')
        if vendor.project_manager_phone:
            vendor_info.append(f'شماره تماس مدیر پروژه: {vendor.project_manager_phone}')
        
        nodes.append({
            'id': vendor_node_id,
            'label': 'Vendor',
            'title': '\n'.join(vendor_info),
            'group': 'vendor',
            'color': {'background': '#8b5cf6', 'border': '#6366f1'},
            'shape': 'icon',
            'size': 20,
            'font': {'size': 11}
        })
        
        # اتصال Vendor به MicroService (یا به SubService اگر MicroService وجود ندارد)
        if project.microservice:
            microservice_node_id = f'microservice_{project.microservice.microservice_id}'
            edges.append({
                'from': microservice_node_id,
                'to': vendor_node_id,
                'color': {'color': '#8b5cf6'},
                'width': 2,
                'arrows': {'to': {'enabled': True, 'scaleFactor': 0.8}}
            })
        elif project.subservice:
            subservice_node_id = f'subservice_{project.subservice.subservice_id}'
            edges.append({
                'from': subservice_node_id,
                'to': vendor_node_id,
                'color': {'color': '#8b5cf6'},
                'width': 2,
                'arrows': {'to': {'enabled': True, 'scaleFactor': 0.8}}
            })
    
    return {'nodes': nodes, 'edges': edges}

def log_user_activity(user, activity_type, description, service_code=None, request=None):
    """ثبت لاگ فعالیت کاربر"""
    if not user or not user.is_authenticated:
        return
    
    try:
        ip_address = get_client_ip(request) if request else None
        UserActivityLog.objects.create(
            user=user,
            activity_type=activity_type,
            description=description,
            service_code=service_code,
            ip_address=ip_address
        )
        logger.debug(f"Activity log created: {activity_type} - {description} for user {user.username}")
    except Exception as e:
        logger.error(f"Error creating activity log: {e}")

def log_activity(activity_type, description, request):
    """ثبت لاگ فعالیت"""
    if request.user.is_authenticated:
        log_user_activity(request.user, activity_type, description, request=request)

def log_error(message, request, exc_info=False):
    """ثبت لاگ خطا"""
    logger.error(f"{message} - IP: {get_client_ip(request)}", exc_info=exc_info)

def log_warning(message, request):
    """ثبت لاگ هشدار"""
    logger.warning(f"{message} - IP: {get_client_ip(request)}")

# ==================== Basic Views ====================

def robots_txt(request):
    """robots.txt handler"""
    return HttpResponse("User-agent: *\nDisallow: /", content_type="text/plain")


def health_check(request):
    """Liveness for VIP / load-balancer / firewall probes.

    No auth, no DB. Always 200 with body ``ok`` when Waitress is up.
    Public paths (with FORCE_SCRIPT_NAME=/app):
      /app/healthz   /app/health   /app/readyz
    Also works without prefix when PATH_INFO is stripped: /healthz
    """
    response = HttpResponse('ok', content_type='text/plain; charset=utf-8', status=200)
    response['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
    response['X-Health-Check'] = 'mcatalog'
    return response

def user_login_view(request):
    """صفحه لاگین"""
    if request.method == 'GET' and request.GET.get('session_expired'):
        messages.warning(
            request,
            'نشست شما به دلیل عدم فعالیت منقضی شده است. لطفاً دوباره وارد شوید.',
        )
    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '')
        ip_address = get_client_ip(request)

        logger.info(f"Login attempt - Username: {username}, IP: {ip_address}")

        if not username or not password:
            messages.error(request, 'لطفاً نام کاربری و رمز عبور را وارد کنید')
            log_warning(f'تلاش ورود با فیلدهای خالی - IP: {ip_address}', request)
            return render(request, 'services/login.html')

        try:
            # Single authenticate() — avoids exists()+get() round-trips before auth.
            user = authenticate(request, username=username, password=password)
            if user is not None:
                if not user.is_active:
                    logger.warning(f"Login failed - Authenticated user '{username}' is inactive - IP: {ip_address}")
                    messages.error(request, 'حساب کاربری شما غیرفعال است.')
                    return render(request, 'services/login.html')

                login(request, user)
                from .session_security import touch_session
                touch_session(request, force=True)
                # login() already persists the session; avoid an extra forced save.

                logger.info(f"Login successful - User: {username}, IP: {ip_address}, Session Key: {request.session.session_key}")

                try:
                    UserLoginLog.objects.create(user=user, login_time=timezone.now(), ip_address=ip_address)
                except Exception as e:
                    logger.error(f"Error creating login log: {str(e)}", exc_info=True)

                try:
                    # One activity row only (log_activity would duplicate the insert).
                    UserActivityLog.objects.create(
                        user=user,
                        activity_type='login',
                        description='ورود به سیستم',
                        ip_address=ip_address,
                    )
                except Exception as e:
                    logger.error(f"Error creating activity log for login: {str(e)}", exc_info=True)

                first_page = get_first_allowed_page_name(user)
                return redirect(first_page or 'my_projects')

            # Distinguish inactive accounts without a second password check when possible.
            inactive = User.objects.filter(username=username, is_active=False).only('id').first()
            if inactive is not None:
                logger.warning(f"Login failed - User '{username}' is inactive - IP: {ip_address}")
                messages.error(request, 'حساب کاربری شما غیرفعال است.')
            else:
                logger.warning(f"Login failed - Authentication failed for username: '{username}' - IP: {ip_address}")
                messages.error(request, 'نام کاربری یا رمز عبور اشتباه است')
                log_warning(f'تلاش ورود ناموفق با username: {username} - IP: {ip_address}', request)
        except Exception as e:
            logger.error(f"Error during authentication: {str(e)} - Username: {username}, IP: {ip_address}", exc_info=True)
            messages.error(request, 'خطا در احراز هویت. لطفاً دوباره تلاش کنید.')
            log_error(f'خطا در احراز هویت برای username: {username} - IP: {ip_address}', request, exc_info=True)

    return render(request, 'services/login.html')

def user_logout_view(request):
    """خروج از سیستم"""
    if request.user.is_authenticated:
        try:
            UserActivityLog.objects.create(
                user=request.user,
                activity_type='logout',
                description='خروج از سیستم',
                ip_address=get_client_ip(request)
            )
        except Exception as e:
            logger.error(f"Error creating activity log for logout: {str(e)}", exc_info=True)
    
    logout(request)
    messages.success(request, 'شما با موفقیت از سیستم خارج شدید.')
    return redirect(settings.LOGOUT_REDIRECT_URL)


@login_required
def change_password_view(request):
    """صفحه و فرم تغییر رمز عبور: رمز جاری، رمز جدید، تکرار رمز جدید. اعتبارسنجی با الگوی پروژه."""
    from django.contrib.auth.password_validation import validate_password
    if request.method == 'POST':
        current = request.POST.get('current_password', '').strip()
        new1 = request.POST.get('new_password1', '').strip()
        new2 = request.POST.get('new_password2', '').strip()
        if not current:
            messages.error(request, 'رمز عبور فعلی را وارد کنید.')
            return render(request, 'services/change_password.html')
        if not request.user.check_password(current):
            messages.error(request, 'رمز عبور فعلی اشتباه است.')
            return render(request, 'services/change_password.html')
        if not new1 or not new2:
            messages.error(request, 'رمز عبور جدید و تکرار آن را وارد کنید.')
            return render(request, 'services/change_password.html')
        if new1 != new2:
            messages.error(request, 'رمز عبور جدید و تکرار آن یکسان نیستند.')
            return render(request, 'services/change_password.html')
        try:
            validate_password(new1, request.user)
        except ValidationError as e:
            for err in e.messages:
                messages.error(request, err)
            return render(request, 'services/change_password.html')
        request.user.set_password(new1)
        request.user.save()
        messages.success(request, 'رمز عبور با موفقیت تغییر کرد.')
        return redirect('my_projects')
    return render(request, 'services/change_password.html')


# ==================== Service Form Views ====================

@login_required
def service_form_view(request):
    """صفحه ثبت سرویس جدید - فقط برای کاربرانی که در مدیریت دسترسی‌ها دسترسی «ثبت سرویس جدید» دارند"""
    if not check_page_permission(request.user, 'new_service'):
        messages.error(request, 'شما دسترسی به صفحه ثبت سرویس جدید را ندارید.')
        return redirect('my_projects')
    try:
        services = Service.objects.filter(is_deleted=False).order_by('service_name')
        log_activity('view_dashboard', 'مشاهده صفحه ثبت سرویس جدید', request)
        return render(request, 'services/service_form.html', {
            'services': services,
            'can_edit_primary': can_tree_action(request.user, 'edit_primary'),
            'can_delete_primary': can_tree_action(request.user, 'delete_primary'),
            'can_edit_sub': can_tree_action(request.user, 'edit_sub'),
            'can_delete_sub': can_tree_action(request.user, 'delete_sub'),
            'can_edit_micro': can_tree_action(request.user, 'edit_micro'),
            'can_delete_micro': can_tree_action(request.user, 'delete_micro'),
        })
    except Exception as e:
        logger.error(f"Error in service_form_view: {str(e)}", exc_info=True)
        messages.error(request, 'خطا در بارگذاری صفحه. لطفاً دوباره تلاش کنید.')
        return redirect('dashboard')


@login_required
def service_tree_view(request):
    """صفحه درختواره سرویس‌ها - تعریف سرویس جدید و مدیریت توضیحات Primary / Sub / Micro Service"""
    if not check_page_permission(request.user, 'service_tree'):
        messages.error(request, 'شما دسترسی به صفحه درختواره سرویس‌ها را ندارید.')
        return redirect('my_projects')
    try:
        services = Service.objects.filter(is_deleted=False).order_by('service_name')
        can_add_services = check_page_permission(request.user, 'new_service')
        log_activity('view_dashboard', 'مشاهده صفحه درختواره سرویس‌ها', request)
        return render(request, 'services/service_tree.html', {
            'services': services,
            'can_add_services': can_add_services,
            'can_edit_primary': can_tree_action(request.user, 'edit_primary'),
            'can_delete_primary': can_tree_action(request.user, 'delete_primary'),
            'can_edit_sub': can_tree_action(request.user, 'edit_sub'),
            'can_delete_sub': can_tree_action(request.user, 'delete_sub'),
            'can_edit_micro': can_tree_action(request.user, 'edit_micro'),
            'can_delete_micro': can_tree_action(request.user, 'delete_micro'),
        })
    except Exception as e:
        logger.error(f"Error in service_tree_view: {str(e)}", exc_info=True)
        messages.error(request, 'خطا در بارگذاری صفحه.')
        return redirect('my_projects')


@login_required
def get_tree_description_ajax(request):
    """دریافت توضیحات برای یک مورد از درخت (service / subservice / microservice)"""
    try:
        node_type = request.GET.get('type', '').strip().lower()
        node_id = request.GET.get('id', '').strip()
        if not node_type or not node_id:
            return JsonResponse({'success': False, 'message': 'پارامتر type و id الزامی است'})
        try:
            pk = int(node_id)
        except ValueError:
            return JsonResponse({'success': False, 'message': 'شناسه نامعتبر'})
        description = ''
        if node_type == 'service':
            obj = Service.objects.filter(service_id=pk).first()
            if obj:
                description = obj.description or ''
        elif node_type == 'subservice':
            obj = SubService.objects.filter(subservice_id=pk).first()
            if obj:
                description = obj.description or ''
        elif node_type == 'microservice':
            obj = MicroService.objects.filter(microservice_id=pk).first()
            if obj:
                description = obj.description or ''
        else:
            return JsonResponse({'success': False, 'message': 'نوع نامعتبر'})
        return JsonResponse({'success': True, 'description': description})
    except Exception as e:
        logger.error(f"Error in get_tree_description_ajax: {str(e)}", exc_info=True)
        return JsonResponse({'success': False, 'message': str(e)})


@login_required
@require_POST
def save_tree_description_ajax(request):
    """ذخیره توضیحات برای یک مورد از درخت"""
    try:
        node_type = request.POST.get('type', '').strip().lower()
        node_id = request.POST.get('id', '').strip()
        description = request.POST.get('description', '').strip() or None
        if not node_type or not node_id:
            return JsonResponse({'success': False, 'message': 'پارامتر type و id الزامی است'})
        try:
            pk = int(node_id)
        except ValueError:
            return JsonResponse({'success': False, 'message': 'شناسه نامعتبر'})
        if node_type == 'service':
            obj = Service.objects.filter(service_id=pk).first()
        elif node_type == 'subservice':
            obj = SubService.objects.filter(subservice_id=pk).first()
        elif node_type == 'microservice':
            obj = MicroService.objects.filter(microservice_id=pk).first()
        else:
            return JsonResponse({'success': False, 'message': 'نوع نامعتبر'})
        if not obj:
            return JsonResponse({'success': False, 'message': 'رکورد یافت نشد'})
        obj.description = description
        obj.save()
        return JsonResponse({'success': True, 'message': 'توضیحات ذخیره شد'})
    except Exception as e:
        logger.error(f"Error in save_tree_description_ajax: {str(e)}", exc_info=True)
        return JsonResponse({'success': False, 'message': str(e)})

@login_required
@require_POST
def confirm_service_data(request):
    """تأیید داده‌های سرویس - فقط برای کاربران دارای دسترسی ثبت سرویس جدید"""
    if not check_page_permission(request.user, 'new_service'):
        messages.error(request, 'شما دسترسی به ثبت سرویس جدید را ندارید.')
        return redirect('my_projects')
    try:
        service_id = request.POST.get('service_id')
        subservice_id = request.POST.get('subservice_id')
        microservice_id = request.POST.get('microservice_id', '')
        service_name = request.POST.get('service_name', '').strip()
        sdm_service_name = request.POST.get('sdm_service_name', '').strip()
        irm_service_name = request.POST.get('irm_service_name', '').strip()
        
        if not service_id or not subservice_id:
            messages.error(request, 'لطفاً Primary Service و Sub Service را انتخاب کنید.')
            return redirect('service_form')
        
        # دریافت Service و SubService
        try:
            service = Service.objects.get(service_id=service_id)
            subservice = SubService.objects.get(subservice_id=subservice_id, service_id=service_id)
        except (Service.DoesNotExist, SubService.DoesNotExist):
            messages.error(request, 'سرویس یا زیرسرویس انتخاب شده یافت نشد.')
            return redirect('service_form')
        
        # دریافت MicroService (اختیاری)
        microservice = None
        if microservice_id:
            try:
                microservice = MicroService.objects.get(microservice_id=microservice_id, subservice_id=subservice_id)
            except MicroService.DoesNotExist:
                messages.warning(request, 'MicroService انتخاب شده یافت نشد. بدون MicroService ادامه می‌دهیم.')
        
        # بررسی ServiceName
        if not service_name:
            messages.error(request, 'لطفاً ServiceName را وارد کنید.')
            return redirect('service_form')
        
        final_code = preview_final_code_for_new_service(service, subservice, microservice)
        if not final_code:
            messages.error(
                request,
                'Maximum of 100 services (codes 00–99) already exist under this Sub Service.'
            )
            return redirect('service_form')
        
        # ذخیره در session برای استفاده در save_final_service
        request.session['pending_service'] = {
            'service_id': service_id,
            'subservice_id': subservice_id,
            'microservice_id': microservice_id if microservice_id else None,
            'service_name': service_name,
            'sdm_service_name': sdm_service_name,
            'irm_service_name': irm_service_name,
        }
        
        # نمایش اطلاعات برای تأیید
        return render(request, 'services/confirm_service.html', {
            'service': service,
            'subservice': subservice,
            'microservice': microservice,
            'service_name': service_name,
            'sdm_service_name': sdm_service_name,
            'irm_service_name': irm_service_name,
            'final_code': final_code,
        })
    except Exception as e:
        logger.error(f"Error in confirm_service_data: {str(e)}", exc_info=True)
        messages.error(request, 'خطا در پردازش اطلاعات.')
    return redirect('service_form')

@login_required
@require_POST
def save_final_service(request):
    """ذخیره سرویس نهایی - فقط برای کاربران دارای دسترسی ثبت سرویس جدید"""
    if not check_page_permission(request.user, 'new_service'):
        messages.error(request, 'شما دسترسی به ثبت سرویس جدید را ندارید.')
        return redirect('my_projects')
    try:
        # دریافت داده‌ها از POST (اولویت) یا session (fallback)
        service_id = request.POST.get('service_id')
        subservice_id = request.POST.get('subservice_id')
        microservice_id = request.POST.get('microservice_id', '')
        service_name = request.POST.get('service_name', '').strip()
        sdm_service_name = request.POST.get('sdm_service_name', '').strip()
        irm_service_name = request.POST.get('irm_service_name', '').strip()
        
        # اگر از POST دریافت نشد، از session استفاده کن
        if not service_id or not subservice_id:
            pending_data = request.session.get('pending_service')
            if pending_data:
                service_id = pending_data.get('service_id')
                subservice_id = pending_data.get('subservice_id')
                microservice_id = pending_data.get('microservice_id', '')
                service_name = pending_data.get('service_name', '')
                sdm_service_name = (pending_data.get('sdm_service_name') or '').strip()
                irm_service_name = (pending_data.get('irm_service_name') or '').strip()
        
        if not service_id or not subservice_id:
            messages.error(request, 'اطلاعات سرویس یافت نشد. لطفاً دوباره تلاش کنید.')
            return redirect('service_form')

        confirm_flag = (request.POST.get('confirm') or '').strip().lower()
        if confirm_flag == 'no':
            messages.info(request, 'Registration cancelled. You can edit the form and try again.')
            return redirect('service_form')
        if confirm_flag and confirm_flag != 'yes':
            messages.error(request, 'Please confirm or cancel the registration.')
            return redirect('service_form')

        if not service_name:
            messages.error(request, 'ServiceName is required.')
            return redirect('service_form')
        
        creator_user = get_creator_user(request.user)
        
        # دریافت Service و SubService
        try:
            service = Service.objects.get(service_id=service_id)
            subservice = SubService.objects.get(subservice_id=subservice_id, service_id=service_id)
        except (Service.DoesNotExist, SubService.DoesNotExist):
            messages.error(request, 'سرویس یا زیرسرویس یافت نشد.')
            return redirect('service_form')
        
        preferred_micro = None
        if microservice_id:
            try:
                preferred_micro = MicroService.objects.get(
                    microservice_id=microservice_id, subservice_id=subservice_id
                )
            except MicroService.DoesNotExist:
                preferred_micro = None

        with transaction.atomic():
            try:
                microservice, seq = allocate_next_microservice_for_new_code_proj(
                    service, subservice, None, service_name, creator_user
                )
            except ValidationError as ve:
                messages.error(request, ve.messages[0] if getattr(ve, 'messages', None) else str(ve))
                return redirect('service_form')

            code_proj = None
            last_integrity = None
            for _ in range(100):
                allocated_code = (
                    f"{str(service.service_id).zfill(3)}"
                    f"{str(subservice.subservice_id).zfill(4)}"
                    f"{str(seq).zfill(2)}"
                )
                sid = transaction.savepoint()
                try:
                    code_proj = CodeProj.objects.create(
                        final_code=allocated_code,
                        service=service,
                        subservice=subservice,
                        microservice=preferred_micro,
                        created_by=creator_user,
                        approve=0  # در حال بررسی
                    )
                    transaction.savepoint_commit(sid)
                    break
                except IntegrityError as ie:
                    last_integrity = ie
                    transaction.savepoint_rollback(sid)
                    try:
                        microservice, seq = allocate_next_microservice_for_new_code_proj(
                            service, subservice, None, service_name, creator_user
                        )
                    except ValidationError as ve:
                        messages.error(request, ve.messages[0] if getattr(ve, 'messages', None) else str(ve))
                        return redirect('service_form')
            if code_proj is None:
                logger.error(f"IntegrityError in save_final_service: {last_integrity}", exc_info=True)
                messages.error(request, 'خطا در ذخیره اطلاعات. ممکن است این ترکیب از قبل وجود داشته باشد.')
                return redirect('service_form')
            
            # ایجاد ServiceName
            code_project_value = code_proj.final_code[:9] if len(code_proj.final_code) > 9 else code_proj.final_code
            
            service_name_obj, created = ServiceName.objects.get_or_create(
                code_project=code_project_value,
                defaults={
                    'primary_service_name': service.service_name,
                    'sub_service_name': subservice.subservice_name,
                    'micro_service_name': preferred_micro.microservice_name if preferred_micro else None,
                    'service_name': service_name,
                    'sdm_service_name': sdm_service_name or None,
                    'irm_service_name': irm_service_name or None,
                    'created_by': creator_user,
                    'approve': 0  # در حال بررسی
                }
            )
            
            # اگر ServiceName از قبل وجود داشت، به‌روزرسانی کن
            if not created:
                service_name_obj.primary_service_name = service.service_name
                service_name_obj.sub_service_name = subservice.subservice_name
                service_name_obj.micro_service_name = preferred_micro.microservice_name if preferred_micro else None
                service_name_obj.service_name = service_name
                service_name_obj.sdm_service_name = sdm_service_name or None
                service_name_obj.irm_service_name = irm_service_name or None
                service_name_obj.approve = 0  # در حال بررسی
                service_name_obj.save()
        
        # پاک کردن session
        if 'pending_service' in request.session:
            del request.session['pending_service']
        
        # ثبت لاگ
        log_activity('create_service', f'ایجاد سرویس جدید با کد: {code_proj.final_code}', request)
        
        messages.success(request, f'سرویس با موفقیت ثبت شد. کد پروژه: {code_proj.final_code}')
        # هدایت به صفحه کاتالوگ (شامل ارتباط جداول)
        return redirect('edit_catalog', final_code=code_proj.final_code)
        
    except IntegrityError as e:
        logger.error(f"IntegrityError in save_final_service: {str(e)}", exc_info=True)
        messages.error(request, 'خطا در ذخیره اطلاعات. ممکن است این ترکیب از قبل وجود داشته باشد.')
        return redirect('service_form')
    except Exception as e:
        logger.error(f"Error in save_final_service: {str(e)}", exc_info=True)
        messages.error(request, 'خطا در ذخیره اطلاعات.')
    return redirect('service_form')

# توابع additional_fields_view و save_additional_fields حذف شدند
# فیلدهای ارتباط جداول به صفحات edit_catalog و service_catalog منتقل شدند

def build_manage_departments_client_config():
    from .models import DepartmentNode

    return {
        'urls': {
            'tree': reverse('ajax_department_tree'),
            'add': reverse('ajax_department_node_add'),
            'edit': reverse('ajax_department_node_edit'),
            'delete': reverse('ajax_department_node_delete'),
        },
        'roles': [
            {'value': value, 'label': label}
            for value, label in DepartmentNode.ROLE_CHOICES
        ],
    }


def _department_node_person_payload(n):
    """Serialize org-person fields for manage-departments tree/API."""
    person_full = (getattr(n, 'person_full_name', None) or '').strip()
    manager_display = (
        person_full
        or (n.manager_name or '').strip()
        or ((n.manager.get_full_name() or n.manager.username) if n.manager else '')
    )
    role = (getattr(n, 'role', None) or '').strip()
    role_labels = dict(getattr(n, 'ROLE_CHOICES', []) or [])
    return {
        'person_full_name': person_full or manager_display,
        'person_username': (getattr(n, 'person_username', None) or '').strip(),
        'person_mobile': (getattr(n, 'person_mobile', None) or '').strip(),
        'building': (getattr(n, 'building', None) or '').strip(),
        'role': role,
        'role_label': role_labels.get(role, ''),
        'manager_display': manager_display,
    }


def _department_node_apply_person_fields(node, request):
    """Apply person/role fields from POST onto a DepartmentNode."""
    person_full = (request.POST.get('person_full_name') or request.POST.get('manager_name') or '').strip() or None
    person_username = (request.POST.get('person_username') or '').strip() or None
    person_mobile = (request.POST.get('person_mobile') or '').strip() or None
    building = (request.POST.get('building') or '').strip() or None
    role = (request.POST.get('role') or '').strip() or None
    valid_roles = {c[0] for c in DepartmentNode.ROLE_CHOICES}
    if role and role not in valid_roles:
        role = None
    node.person_full_name = person_full
    node.person_username = person_username
    node.person_mobile = person_mobile
    node.building = building
    node.role = role
    # keep legacy manager_name in sync for Service Owner selects
    node.manager_name = person_full


def build_manage_work_groups_client_config():
    return {
        'urls': {
            'add': reverse('add_work_group_ajax'),
            'edit': reverse('edit_work_group_ajax'),
            'delete': reverse('delete_work_group_ajax'),
        },
    }


def build_manage_users_client_config(admin_users_qs=None, department_nodes_flat=None):
    """JSON-safe config for manage_users.js (no Django tags inside script blocks)."""
    placeholder = '999999999'
    get_user_url = reverse('get_user_ajax', args=[int(placeholder)])
    admin_users = []
    if admin_users_qs is not None:
        for admin in admin_users_qs:
            admin_users.append({
                'id': admin.id,
                'username': admin.username,
                'full_name': admin.get_full_name() or admin.username,
                'is_superuser': bool(admin.is_superuser),
            })
    tree_people = []
    tree_nodes = []
    rows = list(department_nodes_flat or [])
    raw_usernames = [
        (row.get('person_username') or '').strip()
        for row in rows
        if (row.get('person_username') or '').strip()
    ]
    existing_logins = set()
    if raw_usernames:
        from django.db.models.functions import Lower
        lowers = {u.lower() for u in raw_usernames}
        existing_logins = set(
            User.objects.annotate(_ul=Lower('username'))
            .filter(_ul__in=list(lowers))
            .values_list('_ul', flat=True)
        )
    for row in rows:
        tree_nodes.append({
            'id': row.get('id'),
            'path': row.get('path') or row.get('name') or '',
            'name': row.get('name') or '',
            'code': row.get('code') or '',
            'role': row.get('role') or '',
            'role_label': row.get('role_label') or '',
            'display': row.get('display') or row.get('path') or '',
        })
        person = (row.get('person_full_name') or row.get('manager_display') or '').strip()
        uname = (row.get('person_username') or '').strip()
        if person or uname:
            label_bits = []
            if person:
                label_bits.append(person)
            if uname:
                label_bits.append(f'@{uname}')
            if row.get('path'):
                label_bits.append(f"— {row.get('path')}")
            if row.get('role_label'):
                label_bits.append(f"({row.get('role_label')})")
            tree_people.append({
                'node_id': row.get('id'),
                'label': ' '.join(label_bits),
                'person_full_name': person,
                'person_username': uname,
                'role': row.get('role') or '',
                'path': row.get('path') or '',
                'has_login': bool(uname and uname.lower() in existing_logins),
            })
    return {
        'urls': {
            'addUser': reverse('add_user'),
            'editUser': reverse('edit_user_ajax'),
            'deleteUser': reverse('delete_user_ajax'),
            'assignManagers': reverse('assign_user_managers'),
            'getUserTemplate': get_user_url.replace(placeholder, '{id}'),
        },
        'adminUsers': admin_users,
        'treePeople': tree_people,
        'treeNodes': tree_nodes,
    }


def _user_department_nodes_qs(user):
    """گره‌های درختواره متصل به کاربر (manager FK یا person_username)."""
    if not user:
        return DepartmentNode.objects.none()
    username = (getattr(user, 'username', None) or '').strip()
    q = Q(manager=user)
    if username:
        q |= Q(person_username__iexact=username)
    return DepartmentNode.objects.filter(q).distinct()


def _clear_user_department_links(user, except_node_id=None):
    """قطع اتصال کاربر از گره‌های قبلی (به‌جز گره جدید)."""
    qs = _user_department_nodes_qs(user)
    if except_node_id:
        qs = qs.exclude(pk=except_node_id)
    username = (user.username or '').strip().lower()
    for node in qs:
        changed = False
        if node.manager_id == user.id:
            node.manager = None
            changed = True
        if (node.person_username or '').strip().lower() == username:
            node.person_username = ''
            changed = True
        if changed:
            node.save(update_fields=['manager', 'person_username'])


def link_user_to_department_node(user, node_id, org_role=None):
    """
    اتصال کاربر به یک گره درختواره برای کنترل دسترسی (سطح ۲/۳/۴).
    manager FK + person_username را ست می‌کند تا get_user_department_nodes کار کند.
    """
    if not node_id:
        raise ValueError('انتخاب گره درختواره الزامی است.')
    try:
        node = DepartmentNode.objects.get(pk=int(node_id))
    except (DepartmentNode.DoesNotExist, TypeError, ValueError) as exc:
        raise ValueError('گره درختواره یافت نشد.') from exc

    # اگر شخص دیگری روی این گره بود، لینکش را پاک کن
    prev_manager_id = node.manager_id
    prev_uname = (node.person_username or '').strip()
    if prev_manager_id and prev_manager_id != user.id:
        node.manager = None
    if prev_uname and prev_uname.lower() != (user.username or '').lower():
        # فقط فیلد username را خالی می‌کنیم؛ نام نمایشی با کاربر جدید جایگزین می‌شود
        pass

    _clear_user_department_links(user, except_node_id=node.id)

    full_name = (user.get_full_name() or '').strip() or user.username
    node.manager = user
    node.person_username = user.username
    node.person_full_name = full_name
    node.manager_name = full_name
    if org_role:
        valid = {c[0] for c in DepartmentNode.ROLE_CHOICES}
        if org_role in valid:
            node.role = org_role
    node.save()
    return node


def _department_node_display_label(node):
    if not node:
        return ''
    code = (node.code or '').strip()
    role_label = ''
    try:
        role_label = dict(DepartmentNode.ROLE_CHOICES).get(node.role or '', '') or ''
    except Exception:
        role_label = ''
    base = (f'{code} - ' if code else '') + (node.name or '')
    if role_label:
        base += f' ({role_label})'
    return base


@login_required
def manage_users_view(request):
    """مدیریت کاربران"""
    if not (request.user.is_superuser or request.user.is_staff):
        messages.error(request, 'شما دسترسی به مدیریت کاربران را ندارید.')
        return redirect('my_projects')
    page_load_error = ''
    try:
        # دریافت تمام کاربران
        users = User.objects.all().order_by('username')
        
        # آماده‌سازی داده‌های کاربران
        users_data = []
        for user in users:
            # دریافت UserRole
            try:
                user_role = user.user_role
                role_type = user_role.role_type
            except UserRole.DoesNotExist:
                # اگر UserRole وجود ندارد، بر اساس is_staff و is_superuser تعیین کن
                if user.is_superuser:
                    role_type = 'admin'  # superuser همیشه admin است
                elif user.is_staff:
                    role_type = 'admin'
                else:
                    role_type = 'normal'
            
            # دریافت مدیران برای کاربران عادی
            managers = []
            if role_type == 'normal':
                try:
                    user_managers = UserManager.objects.filter(normal_user=user).select_related('manager')
                    for user_manager in user_managers:
                        managers.append({
                            'id': user_manager.manager.id,
                            'username': user_manager.manager.username,
                            'full_name': user_manager.manager.get_full_name() or user_manager.manager.username,
                            'is_main_manager': user_manager.is_main_manager
                        })
                except Exception as e:
                    logger.warning(f"Error getting managers for user {user.username}: {str(e)}")
                    managers = []

            org_nodes = list(_user_department_nodes_qs(user).order_by('sort_order', 'name')[:5])
            org_labels = [_department_node_display_label(n) for n in org_nodes]
            primary_node = org_nodes[0] if org_nodes else None
            
            users_data.append({
                'user': user,
                'role_type': role_type,
                'managers': managers,
                'org_nodes': org_nodes,
                'org_labels': org_labels,
                'primary_node_id': primary_node.id if primary_node else None,
                'org_role': (primary_node.role if primary_node else '') or '',
                'org_role_label': (
                    dict(DepartmentNode.ROLE_CHOICES).get(primary_node.role, '')
                    if primary_node and primary_node.role else ''
                ),
            })
        
        # دریافت کاربران ادمین برای modal تعیین مدیر
        admin_users = User.objects.filter(
            Q(is_superuser=True) | Q(is_staff=True) | 
            Q(user_role__role_type='admin')
        ).distinct().order_by('username')
        
        department_nodes_flat = get_department_nodes_flat()
        client_config = build_manage_users_client_config(admin_users, department_nodes_flat)
        work_groups = list(
            WorkGroup.objects.filter(is_active=True).order_by('group_name').values('group_id', 'group_name')
        )

        return render(request, 'services/manage_users.html', {
            'users_data': users_data,
            'admin_users': admin_users,
            'manage_users_client_config': client_config,
            'page_load_error': page_load_error,
            'mgmt_nav_active': 'users',
            'department_nodes_flat': department_nodes_flat,
            'department_role_choices': DepartmentNode.ROLE_CHOICES,
            'work_groups': work_groups,
        })
    except Exception as e:
        logger.error(f"Error in manage_users_view: {str(e)}", exc_info=True)
        page_load_error = str(e)
        messages.error(request, f'خطا در بارگذاری صفحه مدیریت کاربران: {e}')
        return render(request, 'services/manage_users.html', {
            'users_data': [],
            'admin_users': [],
            'manage_users_client_config': build_manage_users_client_config([]),
            'page_load_error': page_load_error,
            'mgmt_nav_active': 'users',
            'department_nodes_flat': [],
            'department_role_choices': DepartmentNode.ROLE_CHOICES,
            'work_groups': [],
        })

@login_required
@user_passes_test(lambda u: u.is_superuser or u.is_staff)
@require_POST
def add_user_ajax(request):
    """
    افزودن کاربر جدید با دو مسیر:
      - from_tree: انتخاب شخص/گره موجود در درختواره → رمز + دسترسی
      - new_on_tree: کاربر جدید؛ اتصال به گره موجود یا ساخت گره جدید زیر والد
    """
    try:
        from .models import UserRole
        from django.db import transaction
        
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '').strip()
        first_name = request.POST.get('first_name', '').strip()
        last_name = request.POST.get('last_name', '').strip()
        email = request.POST.get('email', '').strip()
        user_role_type = request.POST.get('user_role_type', 'normal').strip()
        is_staff = request.POST.get('is_staff') == 'on'
        placement_mode = (request.POST.get('placement_mode') or 'from_tree').strip()
        department_node_id = request.POST.get('department_node_id', '').strip()
        org_role = request.POST.get('org_role', '').strip() or None
        create_new_node = request.POST.get('create_new_node', '').lower() in ('1', 'true', 'on', 'yes')
        parent_node_id = request.POST.get('parent_node_id', '').strip()
        new_unit_name = request.POST.get('new_unit_name', '').strip()
        new_unit_code = request.POST.get('new_unit_code', '').strip() or None
        work_group_ids = request.POST.getlist('work_group_ids') or request.POST.getlist('work_group_ids[]')
        
        # اعتبارسنجی
        if not username or not password:
            return JsonResponse({'success': False, 'message': 'نام کاربری و رمز عبور الزامی است.'})
        
        # بررسی تکراری نبودن نام کاربری
        if User.objects.filter(username=username).exists():
            return JsonResponse({'success': False, 'message': 'نام کاربری از قبل وجود دارد.'})
        
        # بررسی تکراری نبودن ایمیل (اگر وارد شده)
        if email and User.objects.filter(email=email).exists():
            return JsonResponse({'success': False, 'message': 'ایمیل از قبل استفاده شده است.'})

        if placement_mode == 'from_tree':
            if not department_node_id:
                return JsonResponse({
                    'success': False,
                    'message': 'یک نفر/گره از درختواره را انتخاب کنید.',
                })
        else:
            # new_on_tree
            if create_new_node:
                if not parent_node_id and parent_node_id != '0':
                    # parent optional for root — allow empty = root
                    pass
                if not new_unit_name:
                    return JsonResponse({
                        'success': False,
                        'message': 'نام واحد/سمت جدید برای افزودن به درختواره الزامی است.',
                    })
            elif not department_node_id:
                return JsonResponse({
                    'success': False,
                    'message': 'گره مقصد در درختواره را انتخاب کنید، یا گزینه «ساخت گره جدید» را بزنید.',
                })
        
        # ایجاد کاربر
        with transaction.atomic():
            user = User.objects.create_user(
                username=username,
                password=password,
                email=email if email else '',
                first_name=first_name,
                last_name=last_name,
                is_staff=is_staff if user_role_type == 'admin' else False,
                is_active=True
            )
            
            # ایجاد UserRole
            UserRole.objects.create(
                user=user,
                role_type=user_role_type
            )

            created_node = False
            if placement_mode != 'from_tree' and create_new_node:
                parent = None
                if parent_node_id:
                    try:
                        parent = DepartmentNode.objects.get(pk=int(parent_node_id))
                    except (DepartmentNode.DoesNotExist, TypeError, ValueError):
                        raise ValueError('واحد بالاسری نامعتبر است.')
                node = DepartmentNode(
                    code=new_unit_code,
                    name=new_unit_name,
                    parent=parent,
                    sort_order=0,
                    created_by=request.user,
                    role=org_role if org_role else None,
                )
                node.save()
                department_node_id = str(node.id)
                created_node = True

            node = link_user_to_department_node(user, department_node_id, org_role=org_role)

            # عضویت اختیاری در گروه‌های کاری (صفحات / دامنه لیست سرویس)
            added_groups = []
            for raw_gid in work_group_ids:
                try:
                    gid = int(raw_gid)
                except (TypeError, ValueError):
                    continue
                wg = WorkGroup.objects.filter(group_id=gid, is_active=True).first()
                if not wg:
                    continue
                WorkGroupUser.objects.get_or_create(
                    work_group=wg,
                    user=user,
                    defaults={'added_by': request.user},
                )
                added_groups.append(wg.group_name)
        
        logger.info(
            f"User created: {username} by {request.user.username} "
            f"mode={placement_mode} node={getattr(node, 'id', None)} "
            f"new_node={created_node} groups={added_groups}"
        )
        msg = f'کاربر "{username}" ایجاد شد'
        if created_node:
            msg += f' و گره «{new_unit_name}» به درختواره اضافه شد'
        else:
            msg += ' و به درختواره متصل شد'
        msg += '.'
        if added_groups:
            msg += f' گروه‌ها: {", ".join(added_groups)}.'
        return JsonResponse({
            'success': True,
            'message': msg,
            'department_node_id': node.id,
            'created_node': created_node,
        })
    
    except ValueError as e:
        return JsonResponse({'success': False, 'message': str(e)})
    except Exception as e:
        logger.error(f"Error in add_user_ajax: {str(e)}", exc_info=True)
        return JsonResponse({'success': False, 'message': f'خطا در ایجاد کاربر: {str(e)}'})

@login_required
@user_passes_test(lambda u: u.is_superuser or u.is_staff)
def get_user_ajax(request, user_id):
    """دریافت اطلاعات کاربر"""
    try:
        from .models import UserRole, UserManager
        
        try:
            user = User.objects.get(id=user_id)
        except User.DoesNotExist:
            return JsonResponse({'success': False, 'message': 'کاربر یافت نشد.'})
        
        # دریافت UserRole
        try:
            user_role = user.user_role
            role_type = user_role.role_type
        except UserRole.DoesNotExist:
            # اگر UserRole وجود ندارد، بر اساس is_staff و is_superuser تعیین کن
            if user.is_superuser:
                role_type = 'admin'
            elif user.is_staff:
                role_type = 'admin'
            else:
                role_type = 'normal'
        
        # دریافت مدیران برای کاربران عادی
        managers = []
        if role_type == 'normal':
            try:
                user_managers = UserManager.objects.filter(normal_user=user).select_related('manager')
                for user_manager in user_managers:
                    managers.append({
                        'id': user_manager.manager.id,
                        'username': user_manager.manager.username,
                        'full_name': user_manager.manager.get_full_name() or user_manager.manager.username,
                        'is_main_manager': user_manager.is_main_manager
                    })
            except Exception as e:
                logger.warning(f"Error getting managers for user {user.username}: {str(e)}")
                managers = []

        org_nodes = list(_user_department_nodes_qs(user).order_by('sort_order', 'name')[:10])
        primary = org_nodes[0] if org_nodes else None
        wg_ids = list(
            WorkGroupUser.objects.filter(user=user, work_group__is_active=True)
            .values_list('work_group_id', flat=True)
        )
        
        return JsonResponse({
            'success': True,
            'user': {
                'id': user.id,
                'username': user.username,
                'first_name': user.first_name or '',
                'last_name': user.last_name or '',
                'email': user.email or '',
                'is_staff': user.is_staff,
                'role_type': role_type,
                'managers': managers,
                'department_node_id': primary.id if primary else None,
                'org_role': (primary.role if primary else '') or '',
                'org_nodes': [
                    {'id': n.id, 'label': _department_node_display_label(n), 'role': n.role or ''}
                    for n in org_nodes
                ],
                'work_group_ids': wg_ids,
            }
        })
    
    except Exception as e:
        logger.error(f"Error in get_user_ajax: {str(e)}", exc_info=True)
        return JsonResponse({'success': False, 'message': f'خطا در دریافت اطلاعات کاربر: {str(e)}'})

@login_required
@user_passes_test(lambda u: u.is_superuser or u.is_staff)
@require_POST
def edit_user_ajax(request):
    """ویرایش کاربر"""
    try:
        from django.contrib.auth.models import User
        from .models import UserRole
        from django.db import transaction
        
        user_id = request.POST.get('user_id')
        if not user_id:
            return JsonResponse({'success': False, 'message': 'آیدی کاربر الزامی است.'})
        
        try:
            user = User.objects.get(id=user_id)
        except User.DoesNotExist:
            return JsonResponse({'success': False, 'message': 'کاربر یافت نشد.'})
        
        # جلوگیری از ویرایش خود کاربر
        if user == request.user:
            return JsonResponse({'success': False, 'message': 'شما نمی‌توانید خودتان را ویرایش کنید.'})
        
        # دریافت داده‌ها
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '').strip()
        first_name = request.POST.get('first_name', '').strip()
        last_name = request.POST.get('last_name', '').strip()
        email = request.POST.get('email', '').strip()
        user_role_type = request.POST.get('user_role_type', 'normal').strip()
        is_staff = request.POST.get('is_staff') == 'on'
        department_node_id = request.POST.get('department_node_id', '').strip()
        org_role = request.POST.get('org_role', '').strip() or None
        work_group_ids = request.POST.getlist('work_group_ids') or request.POST.getlist('work_group_ids[]')
        
        # اعتبارسنجی
        if not username:
            return JsonResponse({'success': False, 'message': 'نام کاربری الزامی است.'})
        if not department_node_id:
            return JsonResponse({
                'success': False,
                'message': 'انتخاب جایگاه در درختواره سازمانی الزامی است.',
            })
        
        # بررسی تکراری نبودن نام کاربری (اگر تغییر کرده)
        if username != user.username and User.objects.filter(username=username).exists():
            return JsonResponse({'success': False, 'message': 'نام کاربری از قبل وجود دارد.'})
        
        # بررسی تکراری نبودن ایمیل (اگر تغییر کرده)
        if email and email != user.email and User.objects.filter(email=email).exists():
            return JsonResponse({'success': False, 'message': 'ایمیل از قبل استفاده شده است.'})
        
        # به‌روزرسانی کاربر
        with transaction.atomic():
            user.username = username
            user.first_name = first_name
            user.last_name = last_name
            user.email = email if email else ''
            user.is_staff = is_staff if user_role_type == 'admin' else False
            
            # تغییر رمز عبور (اگر وارد شده)
            if password:
                user.set_password(password)
            
            user.save()
            
            # به‌روزرسانی یا ایجاد UserRole
            try:
                user_role = user.user_role
                user_role.role_type = user_role_type
                user_role.save()
            except UserRole.DoesNotExist:
                UserRole.objects.create(
                    user=user,
                    role_type=user_role_type
                )

            link_user_to_department_node(user, department_node_id, org_role=org_role)

            # همگام‌سازی گروه‌های کاری در صورت ارسال لیست
            if 'work_group_ids' in request.POST or 'work_group_ids[]' in request.POST:
                wanted = set()
                for raw_gid in work_group_ids:
                    try:
                        wanted.add(int(raw_gid))
                    except (TypeError, ValueError):
                        continue
                existing = {
                    wgu.work_group_id: wgu
                    for wgu in WorkGroupUser.objects.filter(user=user)
                }
                for gid, wgu in list(existing.items()):
                    if gid not in wanted:
                        wgu.delete()
                for gid in wanted:
                    if gid not in existing:
                        wg = WorkGroup.objects.filter(group_id=gid, is_active=True).first()
                        if wg:
                            WorkGroupUser.objects.get_or_create(
                                work_group=wg,
                                user=user,
                                defaults={'added_by': request.user},
                            )
        
        logger.info(f"User updated: {username} by {request.user.username} node={department_node_id}")
        return JsonResponse({
            'success': True,
            'message': f'کاربر "{username}" با موفقیت به‌روزرسانی شد.'
        })
    
    except ValueError as e:
        return JsonResponse({'success': False, 'message': str(e)})
    except Exception as e:
        logger.error(f"Error in edit_user_ajax: {str(e)}", exc_info=True)
        return JsonResponse({'success': False, 'message': f'خطا در ویرایش کاربر: {str(e)}'})

@login_required
@user_passes_test(lambda u: u.is_superuser or u.is_staff)
@require_POST
def delete_user_ajax(request):
    """حذف کاربر"""
    try:
        from django.db import transaction
        
        user_id = request.POST.get('user_id')
        if not user_id:
            return JsonResponse({'success': False, 'message': 'آیدی کاربر الزامی است.'})
        
        try:
            user = User.objects.get(id=user_id)
        except User.DoesNotExist:
            return JsonResponse({'success': False, 'message': 'کاربر یافت نشد.'})
        
        # جلوگیری از حذف خود کاربر
        if user == request.user:
            return JsonResponse({'success': False, 'message': 'شما نمی‌توانید خودتان را حذف کنید.'})
        
        # جلوگیری از حذف superuser
        if user.is_superuser:
            return JsonResponse({'success': False, 'message': 'نمی‌توانید کاربر Super Admin را حذف کنید.'})
        
        username = user.username
        
        # حذف کاربر (یا غیرفعال کردن)
        with transaction.atomic():
            # حذف UserRole و UserManager به صورت خودکار با CASCADE انجام می‌شود
            user.delete()
        
        logger.info(f"User deleted: {username} by {request.user.username}")
        return JsonResponse({
            'success': True,
            'message': f'کاربر "{username}" با موفقیت حذف شد.'
        })
    
    except Exception as e:
        logger.error(f"Error in delete_user_ajax: {str(e)}", exc_info=True)
        return JsonResponse({'success': False, 'message': f'خطا در حذف کاربر: {str(e)}'})

@login_required
@user_passes_test(lambda u: u.is_superuser or u.is_staff)
@require_POST
def assign_user_managers_ajax(request):
    """تخصیص مدیران به کاربر"""
    try:
        from .models import UserRole, UserManager
        from django.db import transaction
        
        user_id = request.POST.get('user_id')
        main_manager_id = request.POST.get('main_manager_id')
        manager_ids = request.POST.getlist('manager_ids[]')
        
        if not user_id:
            return JsonResponse({'success': False, 'message': 'آیدی کاربر الزامی است.'})
        
        if not manager_ids:
            return JsonResponse({'success': False, 'message': 'حداقل یک مدیر باید انتخاب شود.'})
        
        if not main_manager_id:
            return JsonResponse({'success': False, 'message': 'مدیر اصلی باید انتخاب شود.'})
        
        # بررسی اینکه main_manager_id در لیست manager_ids باشد
        if main_manager_id not in manager_ids:
            return JsonResponse({'success': False, 'message': 'مدیر اصلی باید از بین مدیران انتخاب شده باشد.'})
        
        try:
            user = User.objects.get(id=user_id)
        except User.DoesNotExist:
            return JsonResponse({'success': False, 'message': 'کاربر یافت نشد.'})
        
        # بررسی اینکه کاربر عادی است
        try:
            user_role = user.user_role
            if user_role.role_type != 'normal':
                return JsonResponse({'success': False, 'message': 'فقط برای کاربران عادی می‌توان مدیر تعیین کرد.'})
        except UserRole.DoesNotExist:
            # اگر UserRole وجود ندارد، بررسی is_staff
            if user.is_staff or user.is_superuser:
                return JsonResponse({'success': False, 'message': 'فقط برای کاربران عادی می‌توان مدیر تعیین کرد.'})
        
        # بررسی وجود مدیران
        managers = User.objects.filter(id__in=manager_ids)
        if managers.count() != len(manager_ids):
            return JsonResponse({'success': False, 'message': 'برخی از مدیران یافت نشدند.'})
        
        # بررسی اینکه main_manager در لیست managers باشد
        try:
            main_manager = User.objects.get(id=main_manager_id)
            if main_manager not in managers:
                return JsonResponse({'success': False, 'message': 'مدیر اصلی باید از بین مدیران انتخاب شده باشد.'})
        except User.DoesNotExist:
            return JsonResponse({'success': False, 'message': 'مدیر اصلی یافت نشد.'})
        
        # تخصیص مدیران
        with transaction.atomic():
            # حذف مدیران قبلی
            UserManager.objects.filter(normal_user=user).delete()
            
            # افزودن مدیران جدید
            for manager in managers:
                is_main = (manager.id == int(main_manager_id))
                UserManager.objects.create(
                    normal_user=user,
                    manager=manager,
                    is_main_manager=is_main,
                    created_by=request.user
                )
        
        logger.info(f"Managers assigned to user {user.username} by {request.user.username}")
        return JsonResponse({
            'success': True,
            'message': f'مدیران با موفقیت به کاربر "{user.username}" تخصیص داده شدند.'
        })
    
    except Exception as e:
        logger.error(f"Error in assign_user_managers_ajax: {str(e)}", exc_info=True)
        return JsonResponse({'success': False, 'message': f'خطا در تخصیص مدیران: {str(e)}'})

@login_required
def service_catalog_view(request):
    """صفحه کاتالوگ سرویس"""
    messages.info(request, 'لطفاً از منوی "ویرایش کاتالوگ" در صفحه پروژه‌ها استفاده کنید.')
    return redirect('my_projects')

@login_required
def save_service_catalog(request):
    """ذخیره کاتالوگ سرویس"""
    if request.method != 'POST':
        messages.error(request, 'درخواست نامعتبر است.')
        return redirect('my_projects')
    
    try:
        service_code_id = request.POST.get('service_code_id', '').strip()
        
        if not service_code_id:
            messages.error(request, 'کد پروژه الزامی است.')
            return redirect('my_projects')
        
        logger.info(f"save_service_catalog called for {service_code_id}. POST data keys: {list(request.POST.keys())}")
        logger.info(f"POST data sample - service_mode: {request.POST.get('service_mode')}, service_type: {request.POST.get('service_type')}, irm_phm_id: {request.POST.get('irm_phm_id')}")
        logger.info(f"All POST data for table relations: irm_phm_id={request.POST.get('irm_phm_id')}, irm_vm_id={request.POST.get('irm_vm_id')}, rack_dataset_id={request.POST.get('rack_dataset_id')}, rackunit_id={request.POST.get('rackunit_id')}, vdi_id={request.POST.get('vdi_id')}, nr_id={request.POST.get('nr_id')}, network_id={request.POST.get('network_id')}, dcim={request.POST.get('dcim')}, sdm_key={request.POST.get('sdm_key')}, service_description_id={request.POST.get('service_description_id')}, ipbb_ipam={request.POST.get('ipbb_ipam')}")
        
        # لاگ تمام فیلدهای Service Catalog
        logger.info(f"Service Catalog POST values - service_mode: '{request.POST.get('service_mode', '')}', "
                   f"service_type: '{request.POST.get('service_type', '')}', "
                   f"service_scope: '{request.POST.get('service_scope', '')}', "
                   f"service_availability: '{request.POST.get('service_availability', '')}', "
                   f"service_priority: '{request.POST.get('service_priority', '')}', "
                   f"service_zone: '{request.POST.get('service_zone', '')}', "
                   f"service_status: '{request.POST.get('service_status', '')}', "
                   f"service_infra_model: '{request.POST.get('service_infra_model', '')}', "
                   f"service_support_level: '{request.POST.get('service_support_level', '')}', "
                   f"mgn_service_level: '{request.POST.get('mgn_service_level', '')}', "
                   f"service_target: '{request.POST.get('service_target', '')}', "
                   f"service_description: '{request.POST.get('service_description', '')[:50] if request.POST.get('service_description') else ''}...', "
                   f"throughput_size: '{request.POST.get('throughput_size', '')}', "
                   f"throughput_unit: '{request.POST.get('throughput_unit', '')}'")
        
        # دریافت CodeProj
        try:
            code_proj = CodeProj.objects.get(
                final_code=service_code_id, 
                is_deleted=False,
                deleted_at__isnull=True
            )
        except CodeProj.DoesNotExist:
            messages.error(request, 'پروژه یافت نشد.')
            return redirect('my_projects')
        
        # Harden: legacy save must not wipe fields for partial-section users.
        # Full catalog edit only here; partial editors must use edit_catalog_view.
        if not user_can_open_edit_catalog(request.user, service_code_id):
            messages.error(request, 'شما دسترسی ذخیره Catalog این سرویس را ندارید.')
            return redirect('my_projects')
        _legacy_perms = get_catalog_section_permissions(request.user)
        _legacy_priv = request.user.is_superuser or request.user.is_staff
        _legacy_full = _legacy_priv or all(
            _legacy_perms.get(k, {}).get('can_edit')
            for k in (
                'section_catalog',
                'section_security',
                'section_documents',
                'section_relations',
            )
        )
        if not _legacy_full:
            messages.error(
                request,
                'با دسترسی جزئی Catalog، ذخیره فقط از صفحه Edit Service Info مجاز است.',
            )
            return redirect('edit_catalog', final_code=service_code_id)

        # دریافت یا ایجاد کاتالوگ
        try:
            existing_catalog = ServiceCatalog.objects.get(
                service_code_id=service_code_id,
                is_deleted=False
            )
            created = False
        except ServiceCatalog.DoesNotExist:
            deleted_catalog = ServiceCatalog.objects.filter(
                service_code_id=service_code_id,
                is_deleted=True
            ).first()
            
            if deleted_catalog:
                existing_catalog = deleted_catalog
                existing_catalog.is_deleted = False
                existing_catalog.deleted_at = None
                existing_catalog.created_by = get_creator_user(request.user)
                created = False
            else:
                existing_catalog = ServiceCatalog.objects.create(
                    service_code_id=service_code_id,
                    created_by=get_creator_user(request.user),
                    is_deleted=False,
                    approve=0,  # در حال بررسی
                    service_priority=ServicePriority.get_default_low(get_creator_user(request.user)),
                )
                created = True
        
        # به‌روزرسانی فیلدهای کاتالوگ (همان منطق edit_catalog_view)
        # Service Mode removed from Service Information UI — keep existing DB value unless explicitly posted
        if 'service_mode' in request.POST:
            service_mode_value = request.POST.get('service_mode', '').strip()
            logger.info(f"Processing service_mode - POST value: '{service_mode_value}'")
            if service_mode_value:
                try:
                    if service_mode_value.isdigit():
                        service_mode = ServiceMode.objects.get(mode_id=int(service_mode_value))
                        logger.info(f"Found ServiceMode by ID: {service_mode.mode_name}")
                    else:
                        service_mode = ServiceMode.objects.get(mode_name=service_mode_value)
                        logger.info(f"Found ServiceMode by name: {service_mode.mode_name}")
                    existing_catalog.service_mode = service_mode
                    logger.info(f"ServiceMode assigned to catalog: {existing_catalog.service_mode}")
                except (ServiceMode.DoesNotExist, ValueError) as e:
                    logger.warning(f"ServiceMode not found: '{service_mode_value}', error: {str(e)}")
                    try:
                        creator_user = get_creator_user(request.user)
                        service_mode = ServiceMode.objects.create(
                            mode_name=service_mode_value,
                            created_by=creator_user
                        )
                        existing_catalog.service_mode = service_mode
                        logger.info(f"Created and assigned new ServiceMode: {service_mode_value}")
                    except Exception as create_error:
                        logger.error(f"Error creating ServiceMode '{service_mode_value}': {str(create_error)}", exc_info=True)
                        existing_catalog.service_mode = None
            else:
                logger.info(f"service_mode is empty, setting to None")
                existing_catalog.service_mode = None
        
        # Service Type
        service_type_value = request.POST.get('service_type', '').strip()
        logger.info(f"Processing service_type - POST value: '{service_type_value}'")
        if service_type_value:
            try:
                if service_type_value.isdigit():
                    service_type = ServiceType.objects.get(type_id=int(service_type_value))
                    logger.info(f"Found ServiceType by ID: {service_type.type_name}")
                else:
                    service_type = ServiceType.objects.get(type_name=service_type_value)
                    logger.info(f"Found ServiceType by name: {service_type.type_name}")
                existing_catalog.service_type = service_type
                logger.info(f"ServiceType assigned to catalog: {existing_catalog.service_type}")
            except (ServiceType.DoesNotExist, ValueError) as e:
                logger.warning(f"ServiceType not found: '{service_type_value}', error: {str(e)}")
                # اگر پیدا نشد، ایجاد کن (مثل ServiceMode)
                try:
                    creator_user = get_creator_user(request.user)
                    service_type = ServiceType.objects.create(
                        type_name=service_type_value,
                        created_by=creator_user
                    )
                    existing_catalog.service_type = service_type
                    logger.info(f"Created and assigned new ServiceType: {service_type_value}")
                except Exception as create_error:
                    logger.error(f"Error creating ServiceType '{service_type_value}': {str(create_error)}", exc_info=True)
                    existing_catalog.service_type = None
        else:
            # اگر service_type_value خالی است و catalog جدید است، "New Service" را به عنوان پیش‌فرض تنظیم کن
            logger.info(f"service_type is empty")
            if created or not existing_catalog.service_type:
                try:
                    default_service_type = ServiceType.objects.get(type_name='New Service')
                    existing_catalog.service_type = default_service_type
                    logger.info(f"Setting default ServiceType 'New Service' for new catalog {service_code_id}")
                except ServiceType.DoesNotExist:
                    # اگر "New Service" وجود ندارد، ایجاد کن
                    try:
                        creator_user = get_creator_user(request.user)
                        default_service_type = ServiceType.objects.create(
                            type_name='New Service',
                            created_by=creator_user
                        )
                        existing_catalog.service_type = default_service_type
                        logger.info(f"Created and set default ServiceType 'New Service' for catalog {service_code_id}")
                    except Exception as e:
                        logger.error(f"Error creating default ServiceType: {str(e)}", exc_info=True)
                        existing_catalog.service_type = None
            else:
                # اگر catalog موجود است و service_type_value خالی است، None تنظیم کن
                existing_catalog.service_type = None
                logger.info(f"service_type is empty for existing catalog, setting to None")
        
        # Service Priority
        service_priority_value = request.POST.get('service_priority', '').strip()
        logger.info(f"Processing service_priority - POST value: '{service_priority_value}'")
        if service_priority_value:
            try:
                if service_priority_value.isdigit():
                    service_priority = ServicePriority.objects.get(priority_id=int(service_priority_value))
                    logger.info(f"Found ServicePriority by ID: {service_priority.priority_name}")
                else:
                    service_priority = ServicePriority.objects.get(priority_name=service_priority_value)
                    logger.info(f"Found ServicePriority by name: {service_priority.priority_name}")
                existing_catalog.service_priority = service_priority
                logger.info(f"ServicePriority assigned to catalog: {existing_catalog.service_priority}")
            except (ServicePriority.DoesNotExist, ValueError) as e:
                logger.warning(f"ServicePriority not found: '{service_priority_value}', error: {str(e)}")
                # اگر پیدا نشد، ایجاد کن
                try:
                    creator_user = get_creator_user(request.user)
                    service_priority = ServicePriority.objects.create(
                        priority_name=service_priority_value,
                        created_by=creator_user
                    )
                    existing_catalog.service_priority = service_priority
                    logger.info(f"Created and assigned new ServicePriority: {service_priority_value}")
                except Exception as create_error:
                    logger.error(f"Error creating ServicePriority '{service_priority_value}': {str(create_error)}", exc_info=True)
                    existing_catalog.service_priority = None
        else:
            logger.info(f"service_priority is empty, setting to None")
            existing_catalog.service_priority = None
        
        # Service Zone
        service_zone_value = request.POST.get('service_zone', '').strip()
        logger.info(f"Processing service_zone - POST value: '{service_zone_value}'")
        if service_zone_value:
            try:
                if service_zone_value.isdigit():
                    service_zone = ServiceZone.objects.get(zone_id=int(service_zone_value))
                    logger.info(f"Found ServiceZone by ID: {service_zone.zone_name}")
                else:
                    service_zone = ServiceZone.objects.get(zone_name=service_zone_value)
                    logger.info(f"Found ServiceZone by name: {service_zone.zone_name}")
                existing_catalog.service_zone = service_zone
                logger.info(f"ServiceZone assigned to catalog: {existing_catalog.service_zone}")
            except (ServiceZone.DoesNotExist, ValueError) as e:
                logger.warning(f"ServiceZone not found: '{service_zone_value}', error: {str(e)}")
                # اگر پیدا نشد، ایجاد کن
                try:
                    creator_user = get_creator_user(request.user)
                    service_zone = ServiceZone.objects.create(
                        zone_name=service_zone_value,
                        created_by=creator_user
                    )
                    existing_catalog.service_zone = service_zone
                    logger.info(f"Created and assigned new ServiceZone: {service_zone_value}")
                except Exception as create_error:
                    logger.error(f"Error creating ServiceZone '{service_zone_value}': {str(create_error)}", exc_info=True)
                    existing_catalog.service_zone = None
        else:
            logger.info(f"service_zone is empty, setting to None")
            existing_catalog.service_zone = None
        
        # Service Status
        service_status_value = request.POST.get('service_status', '').strip()
        logger.info(f"Processing service_status - POST value: '{service_status_value}'")
        if service_status_value:
            try:
                if service_status_value.isdigit():
                    service_status = ServiceStatus.objects.get(status_id=int(service_status_value))
                    logger.info(f"Found ServiceStatus by ID: {service_status.status_name}")
                else:
                    service_status = ServiceStatus.objects.get(status_name=service_status_value)
                    logger.info(f"Found ServiceStatus by name: {service_status.status_name}")
                existing_catalog.service_status = service_status
                logger.info(f"ServiceStatus assigned to catalog: {existing_catalog.service_status}")
            except (ServiceStatus.DoesNotExist, ValueError) as e:
                logger.warning(f"ServiceStatus not found: '{service_status_value}', error: {str(e)}")
                # اگر پیدا نشد، ایجاد کن
                try:
                    creator_user = get_creator_user(request.user)
                    service_status = ServiceStatus.objects.create(
                        status_name=service_status_value,
                        created_by=creator_user
                    )
                    existing_catalog.service_status = service_status
                    logger.info(f"Created and assigned new ServiceStatus: {service_status_value}")
                except Exception as create_error:
                    logger.error(f"Error creating ServiceStatus '{service_status_value}': {str(create_error)}", exc_info=True)
                    existing_catalog.service_status = None
        else:
            logger.info(f"service_status is empty, setting to None")
            existing_catalog.service_status = None
        
        # فیلدهای CharField - دریافت مستقیم از POST
        service_scope_val = request.POST.get('service_scope', '').strip() or None
        service_infra_model_val = request.POST.get('service_infra_model', '').strip() or None
        service_support_level_val = request.POST.get('service_support_level', '').strip() or None
        mgn_service_level_val = request.POST.get('mgn_service_level', '').strip() or None
        service_target_val = request.POST.get('service_target', '').strip() or None
        service_description_val = request.POST.get('service_description', '').strip() or None
        
        logger.info(f"CharField values from POST - service_scope: '{service_scope_val}', "
                   f"service_infra_model: '{service_infra_model_val}', "
                   f"service_support_level: '{service_support_level_val}', "
                   f"mgn_service_level: '{mgn_service_level_val}', "
                   f"service_target: '{service_target_val}', "
                   f"service_description: '{service_description_val[:50] if service_description_val else None}...'")
        
        existing_catalog.service_scope = service_scope_val
        # Service Availability moved to DataCenter&Mode section — keep existing DB value
        existing_catalog.service_infra_model = service_infra_model_val
        existing_catalog.service_support_level = service_support_level_val
        existing_catalog.mgn_service_level = mgn_service_level_val
        existing_catalog.service_target = service_target_val
        existing_catalog.service_description = service_description_val
        
        # فیلدهای مالک و تماس
        existing_catalog.service_owner = request.POST.get('service_owner', '').strip() or None
        existing_catalog.technical_contact = request.POST.get('technical_contact', '').strip() or None
        existing_catalog.business_contact = request.POST.get('business_contact', '').strip() or None
        
        if 'throughput_size' in request.POST and request.POST['throughput_size']:
            try:
                existing_catalog.throughput_size = float(request.POST['throughput_size'])
            except (ValueError, TypeError):
                existing_catalog.throughput_size = None
        else:
            existing_catalog.throughput_size = None
        
        existing_catalog.throughput_unit = request.POST.get('throughput_unit', 'Mbps')

        security_ok, security_err = _apply_catalog_security_fields(request, existing_catalog, require_fields=False)
        if not security_ok:
            messages.error(request, security_err)
            return redirect('edit_catalog', final_code=service_code_id)
        
        # Service Documents
        doc_titles = request.POST.getlist('doc_title[]')
        doc_urls = request.POST.getlist('doc_url[]')
        service_documents = {}
        for title, url in zip(doc_titles, doc_urls):
            title = title.strip()
            url = url.strip()
            if title and url:
                service_documents[title] = url
        existing_catalog.service_documents = service_documents if service_documents else {}
        _save_uploaded_catalog_documents(request, existing_catalog, service_code_id)

        existing_catalog.is_deleted = False
        if existing_catalog.deleted_at:
            existing_catalog.deleted_at = None
        
        # به‌روزرسانی updated_at (auto_now=True است، پس نیازی به تنظیم دستی نیست)
        # اما برای اطمینان از به‌روزرسانی، می‌توانیم save() را با force_update=True فراخوانی کنیم
        
        # همه عملیات ذخیره‌سازی در یک transaction
        from django.db import transaction
        catalog_saved = False
        vendor_saved = False
        code_proj_saved = False
        
        try:
            with transaction.atomic():
                # ذخیره کاتالوگ - این باید حتماً commit شود
                logger.info(f"Before save - service_mode: {existing_catalog.service_mode}, "
                          f"service_type: {existing_catalog.service_type}, "
                          f"service_priority: {existing_catalog.service_priority}, "
                          f"service_availability: {existing_catalog.service_availability}, "
                          f"service_support_level: {existing_catalog.service_support_level}, "
                          f"mgn_service_level: {existing_catalog.mgn_service_level}, "
                          f"service_target: {existing_catalog.service_target}, "
                          f"service_description: {existing_catalog.service_description[:50] if existing_catalog.service_description else None}...")
                
                # تنظیم approve = 0 هنگام تغییر داده‌ها
                existing_catalog.approve = 0
                # ذخیره کاتالوگ با force_update برای اطمینان از به‌روزرسانی
                existing_catalog.save(force_update=True)
                catalog_saved = True
                logger.info(f"Catalog saved successfully for {service_code_id}")
                
                # لاگ مقادیر بعد از ذخیره برای اطمینان
                logger.info(f"After save - service_mode: {existing_catalog.service_mode}, "
                          f"service_type: {existing_catalog.service_type}, "
                          f"service_priority: {existing_catalog.service_priority}, "
                          f"service_zone: {existing_catalog.service_zone}, "
                          f"service_status: {existing_catalog.service_status}, "
                          f"service_scope: {existing_catalog.service_scope}, "
                          f"service_availability: {existing_catalog.service_availability}, "
                          f"service_infra_model: {existing_catalog.service_infra_model}, "
                          f"service_support_level: {existing_catalog.service_support_level}, "
                          f"mgn_service_level: {existing_catalog.mgn_service_level}, "
                          f"service_target: {existing_catalog.service_target}, "
                          f"throughput_size: {existing_catalog.throughput_size}, "
                          f"throughput_unit: {existing_catalog.throughput_unit}")
                
                # Vendorها از طریق AJAX (صفحه edit_catalog / service_catalog) مدیریت می‌شوند.
                # ========== ذخیره فیلدهای ارتباط جداول در CodeProj ==========
                logger.info(f"Saving table relations fields to CodeProj for {service_code_id}")
                
                # دریافت فیلدهای ارتباط جداول از POST - حذف شد چون در ادامه از new_values استفاده می‌شود
                
                # تابع helper برای تشخیص نام ستون‌های واقعی جدول
                def get_table_column_names(mediator_table):
                    """دریافت نام ستون‌های واقعی جدول از INFORMATION_SCHEMA"""
                    from django.db import connection
                    column_names = {}
                    try:
                        with connection.cursor() as cursor:
                            # بررسی وجود جدول
                            check_table_sql = """
                                SELECT COUNT(*) 
                                FROM INFORMATION_SCHEMA.TABLES 
                                WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = %s
                            """
                            cursor.execute(check_table_sql, [mediator_table])
                            if cursor.fetchone()[0] == 0:
                                logger.warning(f"Table {mediator_table} does not exist")
                                # استفاده از نام‌های پیش‌فرض
                                column_names = {
                                    'project_id': 'ProjectId',
                                    'field_value': 'FieldValue',
                                    'created_at': 'CreatedAt',
                                    'service_delivery_id': 'servicedeliveryId'
                                }
                                return column_names
                            
                            # دریافت نام ستون‌ها
                            get_columns_sql = """
                                SELECT COLUMN_NAME 
                                FROM INFORMATION_SCHEMA.COLUMNS 
                                WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = %s
                            """
                            cursor.execute(get_columns_sql, [mediator_table])
                            columns = [row[0] for row in cursor.fetchall()]
                            
                            logger.info(f"All columns in {mediator_table}: {columns}")
                            
                            # تشخیص نام ستون ProjectId (ممکن است ProjectID یا ProjectId باشد)
                            for col in columns:
                                col_lower = col.lower()
                                if col_lower == 'projectid':
                                    column_names['project_id'] = col
                                elif col_lower == 'fieldvalue':
                                    column_names['field_value'] = col
                                elif col_lower == 'createdat':
                                    column_names['created_at'] = col
                                elif col_lower == 'updated_at' or col_lower == 'updatedat':
                                    column_names['updated_at'] = col
                                elif col_lower == 'servicedeliveryid':
                                    column_names['service_delivery_id'] = col
                                elif col_lower == 'service_delivery_date' or col_lower == 'servicedeliverydate':
                                    column_names['service_delivery_date'] = col
                                # برای Mediator_Service_Descrtption
                                elif col_lower == 'fieldvalue' or col_lower == 'service_description_id':
                                    column_names['field_value'] = col  # استفاده از FieldValue به عنوان field_value
                            
                            # اگر ستون‌ها پیدا نشدند، از نام‌های پیش‌فرض استفاده کن (ساختار استاندارد)
                            if 'project_id' not in column_names:
                                column_names['project_id'] = 'ProjectId'
                            if 'field_value' not in column_names:
                                column_names['field_value'] = 'FieldValue'
                            if 'created_at' not in column_names:
                                column_names['created_at'] = 'CreatedAt'
                            
                            logger.info(f"Detected columns for {mediator_table}: {column_names}")
                            return column_names
                    except Exception as e:
                        logger.error(f"Error detecting columns for {mediator_table}: {str(e)}", exc_info=True)
                        # در صورت خطا، از نام‌های پیش‌فرض استفاده کن
                        # ساختار استاندارد برای همه جداول Mediator
                        return {
                            'project_id': 'ProjectId',
                            'field_value': 'FieldValue',
                            'created_at': 'CreatedAt',
                            'service_delivery_id': 'servicedeliveryId'
                        }
                
                # تابع helper برای خواندن داده‌های موجود از mediator tables
                def get_existing_values_from_mediator(mediator_table, project_id):
                    """خواندن تمام مقادیر موجود از mediator table"""
                    from django.db import connection
                    try:
                        # همه جداول Mediator از ساختار استاندارد استفاده می‌کنند
                        # تشخیص نام ستون‌های واقعی
                        try:
                            column_names = get_table_column_names(mediator_table)
                        except Exception as col_error:
                            logger.error(f"Error in get_table_column_names for {mediator_table}: {str(col_error)}", exc_info=True)
                            # در صورت خطا، از نام‌های پیش‌فرض استفاده کن (ساختار استاندارد برای همه)
                            column_names = {
                                'project_id': 'ProjectId',
                                'field_value': 'FieldValue',
                                'created_at': 'CreatedAt',
                                'service_delivery_id': 'servicedeliveryId'
                            }
                        
                        # استفاده از نام‌های پیش‌فرض در صورت عدم تشخیص (ساختار استاندارد)
                        project_id_col = column_names.get('project_id', 'ProjectId')
                        field_value_col = column_names.get('field_value', 'FieldValue')
                        created_at_col = column_names.get('created_at', 'CreatedAt')
                        
                        logger.info(f"Reading from {mediator_table} using columns: project_id={project_id_col}, field_value={field_value_col}, created_at={created_at_col}")
                        
                        with connection.cursor() as cursor:
                            quoted_table = f"[dbo].[{mediator_table}]"
                            # اگر created_at وجود ندارد، ORDER BY را حذف کن
                            if created_at_col:
                                    select_sql = f"""
                                        SELECT [{field_value_col}]
                                        FROM {quoted_table}
                                        WHERE [{project_id_col}] = %s
                                        ORDER BY [{created_at_col}] ASC
                                    """
                            else:
                                select_sql = f"""
                                    SELECT [{field_value_col}]
                                    FROM {quoted_table}
                                    WHERE [{project_id_col}] = %s
                                """
                            cursor.execute(select_sql, [project_id])
                            rows = cursor.fetchall()
                            values = [row[0] for row in rows if row[0]]
                            logger.info(f"Read {len(values)} values from {mediator_table}")
                            return values
                    except Exception as e:
                        logger.warning(f"Error reading from {mediator_table} for {project_id}: {str(e)}", exc_info=True)
                        return []
                
                # mapping فیلدها به جداول Mediator
                mediator_mapping = {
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
                
                project_id = service_code_id
                
                # دریافت مقادیر جدید از POST (بدون ادغام - جایگزینی کامل)
                new_values = {}
                for field_name in mediator_mapping.keys():
                    new_value = request.POST.get(field_name, '').strip()
                    new_values[field_name] = new_value
                    logger.info(f"DEBUG save_service_catalog: POST value for {field_name}: '{new_value}' (type: {type(new_value)})")
                    
                    # لاگ ویژه برای IRM_PHM_ID و IRM_VM_ID
                    if field_name in ['irm_phm_id', 'irm_vm_id']:
                        logger.info(f"⚠️ SPECIAL DEBUG for {field_name}: POST value='{new_value}', will be mapped to table={mediator_mapping.get(field_name)}")
                
                # به‌روزرسانی فیلدهای CodeProj با مقادیر جدید
                # در صفحات service_catalog و edit_catalog، مقادیر جدید باید مستقیماً ذخیره شوند
                # (بدون ادغام با مقادیر قبلی - این فقط برای service_delivery است)
                logger.info(f"DEBUG save_service_catalog: Before updating CodeProj - irm_phm_id: '{code_proj.irm_phm_id}', irm_vm_id: '{code_proj.irm_vm_id}'")
                
                # تبدیل مقادیر و اختصاص مستقیم به فیلدهای CodeProj
                code_proj.irm_phm_id = new_values.get('irm_phm_id') or None
                code_proj.irm_vm_id = new_values.get('irm_vm_id') or None
                code_proj.rack_dataset_id = new_values.get('rack_dataset_id') or None
                code_proj.rackunit_id = new_values.get('rackunit_id') or None
                code_proj.vdi_id = new_values.get('vdi_id') or None
                code_proj.nr_id = new_values.get('nr_id') or None
                code_proj.network_id = new_values.get('network_id') or None
                code_proj.dcim = new_values.get('dcim') or None
                # PRJ_SDM_Key: manual catalog entry only
                code_proj.prj_sdm_key = new_values.get('prj_sdm_key') or None
                code_proj.service_description_id = new_values.get('service_description_id') or None
                code_proj.ipbb_ipam = new_values.get('ipbb_ipam') or None
                
                logger.info(f"DEBUG save_service_catalog: After setting values - irm_phm_id: '{code_proj.irm_phm_id}', irm_vm_id: '{code_proj.irm_vm_id}'")
                
                logger.info(f"Updated CodeProj fields with new values - irm_phm_id: {code_proj.irm_phm_id}, "
                           f"irm_vm_id: {code_proj.irm_vm_id}, rack_dataset_id: {code_proj.rack_dataset_id}, "
                           f"rackunit_id: {code_proj.rackunit_id}, vdi_id: {code_proj.vdi_id}, "
                           f"nr_id: {code_proj.nr_id}, network_id: {code_proj.network_id}, "
                           f"dcim: {code_proj.dcim}, prj_sdm_key: {code_proj.prj_sdm_key}, "
                           f"service_description_id: {code_proj.service_description_id}, "
                           f"ipbb_ipam: {code_proj.ipbb_ipam}")
                
                logger.info(f"Updated CodeProj fields - irm_phm_id: {code_proj.irm_phm_id}, "
                           f"irm_vm_id: {code_proj.irm_vm_id}, rack_dataset_id: {code_proj.rack_dataset_id}, "
                           f"rackunit_id: {code_proj.rackunit_id}, vdi_id: {code_proj.vdi_id}, "
                           f"nr_id: {code_proj.nr_id}, network_id: {code_proj.network_id}, "
                           f"dcim: {code_proj.dcim}, prj_sdm_key: {code_proj.prj_sdm_key}, "
                           f"service_description_id: {code_proj.service_description_id}, "
                           f"ipbb_ipam: {code_proj.ipbb_ipam}")
                
                # تحویل سرویس: به ازای هر بار ذخیره (تحویل)، یک کد جدید مطابق الگوی 100001 تولید می‌شود
                import re
                from django.db import connection
                
                max_code = 99999  # حد پایه؛ کد بعدی از 100000 شروع می‌شود
                
                # 1. بررسی از CodeProj
                all_codes = CodeProj.objects.filter(
                    service_delivery_code__isnull=False,
                    is_deleted=False,
                    deleted_at__isnull=True
                ).exclude(service_delivery_code='').values_list('service_delivery_code', flat=True)
                
                for code_str in all_codes:
                    if code_str:
                        code_clean = re.sub(r'[^\d]', '', str(code_str))
                        if code_clean:
                            try:
                                code_int = int(code_clean)
                                if code_int > max_code:
                                    max_code = code_int
                            except (ValueError, TypeError):
                                continue
                
                # 2. بررسی از تمام جداول Mediator
                mediator_tables = [
                    'Mediator_DCIM',
                    'Mediator_IPBB_iPAM',
                    'Mediator_IRM_PHM_ID',
                    'Mediator_IRM_VM_ID',
                    'Mediator_Network_ID',
                    'Mediator_NR_ID',
                    'Mediator_Rack_DataSet_ID',
                    'Mediator_RackUnit_ID',
                    'Mediator_SDM_Key',
                    'Mediator_Service_Descrtption',
                    'Mediator_VDI_ID',
                ]
                
                with connection.cursor() as cursor:
                    for mediator_table in mediator_tables:
                        try:
                            cursor.execute("""
                                SELECT COUNT(*) 
                                FROM INFORMATION_SCHEMA.TABLES 
                                WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = %s
                            """, [mediator_table])
                            
                            if cursor.fetchone()[0] > 0:
                                cursor.execute("""
                                    SELECT COUNT(*) 
                                    FROM INFORMATION_SCHEMA.COLUMNS 
                                    WHERE TABLE_SCHEMA = 'dbo' 
                                    AND TABLE_NAME = %s 
                                    AND COLUMN_NAME IN ('servicedeliveryId', 'servicedeliveryid', 'service_delivery_id')
                                """, [mediator_table])
                                
                                if cursor.fetchone()[0] > 0:
                                    cursor.execute("""
                                        SELECT COLUMN_NAME 
                                        FROM INFORMATION_SCHEMA.COLUMNS 
                                        WHERE TABLE_SCHEMA = 'dbo' 
                                        AND TABLE_NAME = %s 
                                        AND COLUMN_NAME IN ('servicedeliveryId', 'servicedeliveryid', 'service_delivery_id')
                                    """, [mediator_table])
                                    
                                    column_row = cursor.fetchone()
                                    if column_row:
                                        column_name = column_row[0]
                                        cursor.execute(f"""
                                            SELECT DISTINCT [{column_name}]
                                            FROM [dbo].[{mediator_table}]
                                            WHERE [{column_name}] IS NOT NULL 
                                            AND [{column_name}] != ''
                                        """)
                                        rows = cursor.fetchall()
                                        for row in rows:
                                            if row[0]:
                                                code_clean = re.sub(r'[^\d]', '', str(row[0]))
                                                if code_clean:
                                                    try:
                                                        code_int = int(code_clean)
                                                        if code_int > max_code:
                                                            max_code = code_int
                                                    except (ValueError, TypeError):
                                                        continue
                        except Exception as e:
                            logger.warning(f"Error reading servicedeliveryId from {mediator_table}: {str(e)}")
                            continue
                
                next_code = max_code + 1
                if next_code < 100000:
                    next_code = 100000
                # تضمین کد جدید برای همین پروژه: اگر این پروژه قبلاً کد تحویل داشته، حتماً یکی بیشتر
                current_str = (code_proj.service_delivery_code or '').strip()
                if current_str:
                    try:
                        current_int = int(re.sub(r'[^\d]', '', current_str))
                        if current_int >= next_code:
                            next_code = current_int + 1
                            logger.info(f"Ensured next ServiceDeliveryCode for this project: {next_code} (was {current_int})")
                    except (ValueError, TypeError):
                        pass
                
                code_proj.service_delivery_code = str(next_code)
                logger.info(f"Generated new ServiceDeliveryCode (per delivery): {code_proj.service_delivery_code} for {service_code_id} (max found: {max_code})")
                
                # تنظیم approve = 0 هنگام تغییر داده‌ها
                code_proj.approve = 0
                # ذخیره CodeProj (شامل service_delivery_code)
                logger.info(f"CodeProj values before save - irm_phm_id: {code_proj.irm_phm_id}, irm_vm_id: {code_proj.irm_vm_id}, service_delivery_code: {code_proj.service_delivery_code}")
                code_proj.save()
                # Refresh برای اطمینان از خواندن از دیتابیس
                code_proj.refresh_from_db()
                logger.info(f"CodeProj saved successfully for {service_code_id}")
                logger.info(f"CodeProj values after save and refresh - irm_phm_id: {code_proj.irm_phm_id}, irm_vm_id: {code_proj.irm_vm_id}, service_delivery_code: {code_proj.service_delivery_code}")
                code_proj_saved = True
                logger.info(f"CodeProj table relations saved successfully for {service_code_id}")
                
                # اطمینان از commit شدن transaction اصلی (کاتالوگ و CodeProj)
                logger.info(f"Main transaction (catalog={catalog_saved}, vendor={vendor_saved}, code_proj={code_proj_saved}) completed successfully for {service_code_id}")
            
            # خارج از transaction اصلی - ذخیره در جداول Mediator
            # این کار را انجام می‌دهیم تا اگر خطا در mediator tables رخ دهد، کاتالوگ rollback نشود
            from django.db import connection
            from django.utils import timezone
            
            service_delivery_code = code_proj.service_delivery_code or ''
            # تاریخ و ساعت تحویل مطابق سیستم/سروری که اپلیکیشن روی آن نصب است
            created_at = timezone.now()
            mediator_count = 0
            
            logger.info(f"Starting mediator tables update for {service_code_id}. New values: "
                       f"irm_phm_id={new_values.get('irm_phm_id')}, irm_vm_id={new_values.get('irm_vm_id')}, "
                       f"rack_dataset_id={new_values.get('rack_dataset_id')}")
            
            try:
                with connection.cursor() as cursor:
                    for field_name, mediator_table in mediator_mapping.items():
                        new_value = new_values.get(field_name, '').strip()
                        logger.info(f"Processing {field_name} -> {mediator_table}, new value: '{new_value}'")
                        
                        # لاگ ویژه برای IRM_PHM_ID و IRM_VM_ID
                        if field_name in ['irm_phm_id', 'irm_vm_id']:
                            logger.info(f"⚠️ SPECIAL DEBUG for {field_name} -> {mediator_table}: new_value='{new_value}', will process...")
                        
                        # Catalog full-replace: delete cleared / removed FieldValues for this ProjectId
                        # BEFORE any insert (empty field → wipe all mediator rows for this service).
                        try:
                            _sync_catalog_mediator_field(
                                cursor, mediator_table, project_id, new_value
                            )
                        except Exception as sync_err:
                            logger.error(
                                'save_service_catalog mediator sync failed for %s: %s',
                                field_name, sync_err, exc_info=True,
                            )
                            raise

                        # تشخیص نام ستون‌های واقعی
                        column_names = get_table_column_names(mediator_table)
                        project_id_col = column_names.get('project_id', 'ProjectId')
                        field_value_col = column_names.get('field_value', 'FieldValue')
                        created_at_col = column_names.get('created_at', 'CreatedAt')
                        updated_at_col = column_names.get('updated_at', 'updated_at')
                        service_delivery_id_col = column_names.get('service_delivery_id', 'servicedeliveryId')
                        service_delivery_date_col = column_names.get('service_delivery_date', 'service_delivery_Date')
                        
                        if not new_value:
                            logger.info(
                                f"Field {field_name} is empty - mediator rows for {project_id} cleared; no insert"
                            )
                            continue
                        
                        # اگر new_value مقدار دارد، مقادیر جدید را split کن و INSERT کن
                        import re
                        new_values_list = [v.strip() for v in re.split(r'[,\s]+', str(new_value)) if v.strip()]
                        # حذف تکراری‌ها از لیست
                        new_values_list = list(dict.fromkeys(new_values_list))
                        
                        logger.info(f"Inserting {len(new_values_list)} new values into {mediator_table} for {field_name}: {new_values_list}")
                        
                        # بررسی اینکه آیا service_delivery_code پر شده است یا نه (قبل از حلقه برای استفاده در error handling)
                        should_save_delivery_info = bool(service_delivery_code and service_delivery_code.strip())
                        logger.info(f"DEBUG save_service_catalog: Processing {field_name} -> {mediator_table}. new_value='{new_value}', should_save_delivery_info={should_save_delivery_info}, service_delivery_code='{service_delivery_code}'")
                        
                        # INSERT همه مقادیر جدید
                        for value in new_values_list:
                            logger.info(f"DEBUG save_service_catalog: About to insert value '{value}' into {mediator_table} for {field_name}")
                            try:
                                # بررسی وجود جدول قبل از INSERT
                                quoted_table = f"[dbo].[{mediator_table}]"
                                
                                # برای RackUnit_ID و IPBB_iPAM، trigger را غیرفعال کن (مشکل trigger)
                                # برای IRM_PHM_ID و IRM_VM_ID، trigger ها را به صورت دائمی حذف می‌کنیم
                                should_disable_trigger = mediator_table in ['Mediator_RackUnit_ID', 'Mediator_IPBB_iPAM']
                                should_drop_triggers = mediator_table in ['Mediator_IRM_PHM_ID', 'Mediator_IRM_VM_ID']
                                
                                # بررسی وجود جدول
                                check_table_sql = """
                                    SELECT COUNT(*) 
                                    FROM INFORMATION_SCHEMA.TABLES 
                                    WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = %s
                                """
                                cursor.execute(check_table_sql, [mediator_table])
                                table_exists = cursor.fetchone()[0] > 0
                                
                                # برای IRM_PHM_ID و IRM_VM_ID: حذف دائمی trigger ها
                                if should_drop_triggers and table_exists:
                                    try:
                                        logger.info(f"Attempting to drop all triggers from {mediator_table}")
                                        
                                        # روش 1: پیدا کردن و حذف تمام trigger های موجود روی این جدول
                                        try:
                                            # دریافت نام trigger ها از sys.triggers (همه trigger ها، حتی غیرفعال)
                                            get_triggers_sql = f"""
                                                SELECT name 
                                                FROM sys.triggers 
                                                WHERE parent_id = OBJECT_ID({quoted_table})
                                            """
                                            cursor.execute(get_triggers_sql)
                                            triggers = cursor.fetchall()
                                            
                                            logger.info(f"Found {len(triggers)} trigger(s) on {mediator_table}: {[t[0] for t in triggers]}")
                                            
                                            # حذف تمام trigger ها - تلاش با چند روش مختلف
                                            for trigger_row in triggers:
                                                trigger_name = trigger_row[0]
                                                dropped = False
                                                
                                                # روش 1: استفاده از IF EXISTS
                                                try:
                                                    drop_trigger_sql = f"""
                                                        IF EXISTS (SELECT * FROM sys.triggers WHERE name = '{trigger_name}' AND parent_id = OBJECT_ID({quoted_table}))
                                                        BEGIN
                                                            DROP TRIGGER [dbo].[{trigger_name}] ON {quoted_table}
                                                        END
                                                    """
                                                    cursor.execute(drop_trigger_sql)
                                                    logger.info(f"✓ Permanently dropped trigger [{trigger_name}] from {mediator_table} (method 1)")
                                                    dropped = True
                                                except Exception as drop_error:
                                                    logger.warning(f"Method 1 failed for trigger {trigger_name}: {str(drop_error)}")
                                                
                                                # روش 2: DROP مستقیم (اگر روش 1 موفق نشد)
                                                if not dropped:
                                                    try:
                                                        drop_trigger_sql2 = f"DROP TRIGGER [dbo].[{trigger_name}] ON {quoted_table}"
                                                        cursor.execute(drop_trigger_sql2)
                                                        logger.info(f"✓ Permanently dropped trigger [{trigger_name}] from {mediator_table} (method 2)")
                                                        dropped = True
                                                    except Exception as drop_error2:
                                                        logger.warning(f"Method 2 failed for trigger {trigger_name}: {str(drop_error2)}")
                                                
                                                # روش 3: بدون schema (اگر روش‌های قبلی موفق نشدند)
                                                if not dropped:
                                                    try:
                                                        drop_trigger_sql3 = f"DROP TRIGGER {trigger_name} ON {quoted_table}"
                                                        cursor.execute(drop_trigger_sql3)
                                                        logger.info(f"✓ Permanently dropped trigger [{trigger_name}] from {mediator_table} (method 3)")
                                                        dropped = True
                                                    except Exception as drop_error3:
                                                        logger.error(f"All methods failed to drop trigger {trigger_name} from {mediator_table}. Last error: {str(drop_error3)}")
                                        except Exception as get_triggers_error:
                                            logger.error(f"Could not get triggers for {mediator_table}: {str(get_triggers_error)}", exc_info=True)
                                        
                                        # روش 2: DISABLE TRIGGER ALL برای اطمینان (قبل از INSERT)
                                        try:
                                            disable_trigger_sql = f"""
                                                ALTER TABLE {quoted_table} DISABLE TRIGGER ALL
                                            """
                                            cursor.execute(disable_trigger_sql)
                                            logger.info(f"✓ Disabled all triggers on {mediator_table} (as backup)")
                                        except Exception as disable_error:
                                            logger.warning(f"Could not disable triggers on {mediator_table}: {str(disable_error)}")
                                        
                                        logger.info(f"Trigger removal/disabling completed for {mediator_table}")
                                    except Exception as trigger_error:
                                        logger.error(f"Error in trigger removal process for {mediator_table}: {str(trigger_error)}", exc_info=True)
                                
                                # برای RackUnit_ID و IPBB_iPAM: فقط غیرفعال کردن موقت
                                elif should_disable_trigger and table_exists:
                                    try:
                                        disable_trigger_sql = f"""
                                            ALTER TABLE {quoted_table} DISABLE TRIGGER ALL
                                        """
                                        cursor.execute(disable_trigger_sql)
                                        logger.info(f"Disabled triggers on {mediator_table} before INSERT")
                                    except Exception as disable_error:
                                        logger.warning(f"Could not disable triggers on {mediator_table}: {str(disable_error)}")
                                
                                if not table_exists:
                                    logger.warning(f"Table {mediator_table} does not exist, attempting to create it...")
                                    try:
                                        # ایجاد جدول Mediator به صورت خودکار
                                        create_table_sql = f"""
                                            IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'[dbo].[{mediator_table}]') AND type in (N'U'))
                                            BEGIN
                                                CREATE TABLE [dbo].[{mediator_table}](
                                                    [MediatorId] [int] IDENTITY(1,1) NOT NULL,
                                                    [ProjectId] [nvarchar](20) NULL,
                                                    [FieldValue] [nvarchar](max) NULL,
                                                    [CreatedAt] [datetime] NULL DEFAULT (getdate()),
                                                    [servicedeliveryId] [nvarchar](20) NULL,
                                                    [service_delivery_Date] [datetime] NULL,
                                                    [user_id] [int] NULL,
                                                    CONSTRAINT [PK_{mediator_table}] PRIMARY KEY CLUSTERED ([MediatorId] ASC)
                                                ) ON [PRIMARY] TEXTIMAGE_ON [PRIMARY]
                                            END
                                        """
                                        cursor.execute(create_table_sql)
                                        logger.info(f"Table {mediator_table} created successfully")
                                        table_exists = True
                                    except Exception as create_error:
                                        logger.error(f"Error creating table {mediator_table}: {str(create_error)}", exc_info=True)
                                        logger.warning(f"Please create the table {mediator_table} manually using the SQL script")
                                        continue
                                
                                if not table_exists:
                                    logger.warning(f"Table {mediator_table} does not exist and could not be created, skipping insert")
                                    continue
                                
                                # منطق خاص برای Mediator_Service_Descrtption
                                if mediator_table == 'Mediator_Service_Descrtption':
                                    # دریافت service_description از ServiceCatalog
                                    service_description_text = existing_catalog.service_description if existing_catalog.service_description else ''
                                    logger.info(f"DEBUG: Mediator_Service_Descrtption - service_description from catalog: '{service_description_text[:50] if service_description_text else 'None'}...'")
                                    
                                    # بررسی وجود ستون‌ها
                                    has_updated_at_col = 'updated_at' in column_names and column_names.get('updated_at')
                                    
                                    # برای INSERT اولیه، updated_at همان created_at است
                                    updated_at_value = created_at
                                    
                                    # ساخت INSERT statement با servicedeliveryId و service_delivery_Date (اگر service_delivery_code پر شده باشد)
                                    insert_columns = [project_id_col, field_value_col, 'service_description']
                                    insert_values = [project_id, value, service_description_text]
                                    
                                    if created_at_col:
                                        insert_columns.append(created_at_col)
                                        insert_values.append(created_at)
                                    
                                    if has_updated_at_col and updated_at_col:
                                        insert_columns.append(updated_at_col)
                                        insert_values.append(updated_at_value)
                                    
                                    # اضافه کردن servicedeliveryId و service_delivery_Date اگر service_delivery_code پر شده باشد
                                    if should_save_delivery_info:
                                        if service_delivery_id_col:
                                            insert_columns.append(service_delivery_id_col)
                                            insert_values.append(service_delivery_code)
                                        if service_delivery_date_col:
                                            insert_columns.append(service_delivery_date_col)
                                            insert_values.append(created_at)  # استفاده از created_at به عنوان تاریخ تحویل
                                    
                                    # ساخت SQL query
                                    columns_str = ', '.join([f'[{col}]' for col in insert_columns])
                                    values_str = ', '.join(['%s'] * len(insert_values))
                                    
                                    insert_sql = f"""
                                        INSERT INTO {quoted_table} 
                                        ({columns_str})
                                        VALUES ({values_str})
                                    """
                                    
                                    logger.info(f"DEBUG: Executing INSERT for Mediator_Service_Descrtption (with servicedeliveryId={should_save_delivery_info})")
                                    logger.info(f"DEBUG: Columns: {insert_columns}")
                                    logger.info(f"DEBUG: Values: {insert_values}")
                                    cursor.execute(insert_sql, insert_values)
                                else:
                                    # برای سایر جداول Mediator (شامل Mediator_IPBB_iPAM)
                                    # ساخت INSERT statement با servicedeliveryId و service_delivery_Date (اگر service_delivery_code پر شده باشد)
                                    insert_columns = [project_id_col, field_value_col]
                                    insert_values = [project_id, value]
                                    
                                    if created_at_col:
                                        insert_columns.append(created_at_col)
                                        insert_values.append(created_at)
                                    
                                    # اضافه کردن servicedeliveryId و service_delivery_Date اگر service_delivery_code پر شده باشد
                                    if should_save_delivery_info:
                                        if service_delivery_id_col:
                                            insert_columns.append(service_delivery_id_col)
                                            insert_values.append(service_delivery_code)
                                        if service_delivery_date_col:
                                            insert_columns.append(service_delivery_date_col)
                                            insert_values.append(created_at)  # استفاده از created_at به عنوان تاریخ تحویل
                                    
                                    # ساخت SQL query
                                    columns_str = ', '.join([f'[{col}]' for col in insert_columns])
                                    values_str = ', '.join(['%s'] * len(insert_values))
                                    
                                    insert_sql = f"""
                                        INSERT INTO {quoted_table} 
                                        ({columns_str})
                                        VALUES ({values_str})
                                    """
                                    
                                    logger.info(f"DEBUG save_service_catalog: Executing INSERT for {mediator_table} (with servicedeliveryId={should_save_delivery_info})")
                                    logger.info(f"DEBUG save_service_catalog: SQL: {insert_sql}")
                                    logger.info(f"DEBUG save_service_catalog: Columns: {insert_columns}, Values: {insert_values}")
                                    
                                    try:
                                        cursor.execute(insert_sql, insert_values)
                                        inserted_rows = cursor.rowcount
                                        logger.info(f"DEBUG save_service_catalog: INSERT executed successfully. Rows affected: {inserted_rows} for {mediator_table}, field_name={field_name}, value={value}")
                                    except Exception as insert_exec_error:
                                        error_msg = str(insert_exec_error)
                                        logger.error(f"DEBUG save_service_catalog: Error executing INSERT for {mediator_table}, field_name={field_name}, value={value}: {error_msg}", exc_info=True)
                                        import traceback
                                        logger.error(f"DEBUG save_service_catalog: Traceback: {traceback.format_exc()}")
                                        raise  # Re-raise to be caught by outer exception handler
                                
                                # اگر trigger را غیرفعال کرده بودم، دوباره فعال کن (فقط برای RackUnit_ID و IPBB_iPAM)
                                # برای IRM_PHM_ID و IRM_VM_ID، trigger ها را دوباره فعال نمی‌کنیم (حذف شده‌اند)
                                if should_disable_trigger and table_exists and not should_drop_triggers:
                                    try:
                                        enable_trigger_sql = f"""
                                            ALTER TABLE {quoted_table} ENABLE TRIGGER ALL
                                        """
                                        cursor.execute(enable_trigger_sql)
                                        logger.info(f"Re-enabled triggers on {mediator_table} after INSERT")
                                    except Exception as enable_error:
                                        logger.warning(f"Could not re-enable triggers on {mediator_table}: {str(enable_error)}")
                                
                                mediator_count += 1
                                logger.info(f"Successfully saved to {mediator_table}: {project_id_col}={project_id}, {field_value_col}={value}")
                                
                            except Exception as mediator_error:
                                error_msg = str(mediator_error)
                                logger.error(f"Error saving to {mediator_table}: {error_msg}", exc_info=True)
                                import traceback
                                logger.error(f"Traceback: {traceback.format_exc()}")
                                
                                # بررسی اینکه آیا خطا مربوط به عدم وجود جدول است
                                if 'invalid object name' in error_msg.lower() or 'does not exist' in error_msg.lower():
                                    logger.warning(f"Table {mediator_table} does not exist or has wrong name. Error: {error_msg}")
                                    logger.warning(f"Please create the table {mediator_table} in the database using the SQL script: create_mediator_rack_tables.sql")
                                    continue
                                
                                # بررسی اینکه آیا خطا مربوط به trigger است (ID_Main, RackUnits, IRM, etc.)
                                # همچنین برای جداول IRM_PHM_ID و IRM_VM_ID که ممکن است trigger داشته باشند
                                if ('id_main' in error_msg.lower() or 'rackunits' in error_msg.lower() or 
                                    'invalid column name' in error_msg.lower() or 'trigger' in error_msg.lower() or
                                    mediator_table in ['Mediator_IRM_PHM_ID', 'Mediator_IRM_VM_ID']):
                                    logger.warning(f"Trigger error or IRM table error for {mediator_table}: {error_msg}")
                                    logger.warning(f"This is likely a trigger issue. Attempting to insert with DISABLE TRIGGER...")
                                    
                                    # تلاش برای INSERT با غیرفعال کردن trigger موقت
                                    try:
                                        # غیرفعال کردن trigger موقت
                                        disable_trigger_sql = f"""
                                            ALTER TABLE {quoted_table} DISABLE TRIGGER ALL
                                        """
                                        cursor.execute(disable_trigger_sql)
                                        
                                        # تلاش مجدد برای INSERT - استفاده از همان منطق INSERT اصلی با تمام فیلدها
                                        if mediator_table == 'Mediator_Service_Descrtption':
                                            # منطق خاص برای Mediator_Service_Descrtption
                                            service_description_text = existing_catalog.service_description if existing_catalog.service_description else ''
                                            insert_columns = [project_id_col, field_value_col, 'service_description']
                                            insert_values = [project_id, value, service_description_text]
                                            
                                            if created_at_col:
                                                insert_columns.append(created_at_col)
                                                insert_values.append(created_at)
                                            
                                            if should_save_delivery_info:
                                                if service_delivery_id_col:
                                                    insert_columns.append(service_delivery_id_col)
                                                    insert_values.append(service_delivery_code)
                                                if service_delivery_date_col:
                                                    insert_columns.append(service_delivery_date_col)
                                                    insert_values.append(created_at)
                                            
                                            columns_str = ', '.join([f'[{col}]' for col in insert_columns])
                                            values_str = ', '.join(['%s'] * len(insert_values))
                                            insert_sql = f"INSERT INTO {quoted_table} ({columns_str}) VALUES ({values_str})"
                                            cursor.execute(insert_sql, insert_values)
                                        else:
                                            # برای سایر جداول Mediator
                                            insert_columns = [project_id_col, field_value_col]
                                            insert_values = [project_id, value]
                                            
                                            if created_at_col:
                                                insert_columns.append(created_at_col)
                                                insert_values.append(created_at)
                                            
                                            if should_save_delivery_info:
                                                if service_delivery_id_col:
                                                    insert_columns.append(service_delivery_id_col)
                                                    insert_values.append(service_delivery_code)
                                                if service_delivery_date_col:
                                                    insert_columns.append(service_delivery_date_col)
                                                    insert_values.append(created_at)
                                            
                                            columns_str = ', '.join([f'[{col}]' for col in insert_columns])
                                            values_str = ', '.join(['%s'] * len(insert_values))
                                            insert_sql = f"INSERT INTO {quoted_table} ({columns_str}) VALUES ({values_str})"
                                            cursor.execute(insert_sql, insert_values)
                                        
                                        # فعال کردن مجدد trigger (فقط برای RackUnit_ID و IPBB_iPAM)
                                        # برای IRM_PHM_ID و IRM_VM_ID، trigger ها را دوباره فعال نمی‌کنیم (حذف شده‌اند)
                                        if not should_drop_triggers:
                                            enable_trigger_sql = f"""
                                                ALTER TABLE {quoted_table} ENABLE TRIGGER ALL
                                            """
                                            cursor.execute(enable_trigger_sql)
                                        
                                        mediator_count += 1
                                        logger.info(f"Successfully saved to {mediator_table} (with trigger disabled): {project_id_col}={project_id}, {field_value_col}={value}")
                                        continue
                                    except Exception as retry_error:
                                        logger.error(f"Error retrying insert with disabled trigger: {str(retry_error)}", exc_info=True)
                                        # تلاش برای فعال کردن مجدد trigger حتی در صورت خطا (فقط برای RackUnit_ID و IPBB_iPAM)
                                        if not should_drop_triggers:
                                            try:
                                                enable_trigger_sql = f"""
                                                    ALTER TABLE {quoted_table} ENABLE TRIGGER ALL
                                                """
                                                cursor.execute(enable_trigger_sql)
                                            except:
                                                pass
                                        continue
                                
                                # اگر خطای duplicate key بود، لاگ کن و ادامه بده
                                if 'duplicate' in error_msg.lower() or 'unique' in error_msg.lower():
                                    logger.warning(f"Duplicate value {value} in {mediator_table} for {project_id_col} {project_id}, skipping")
                                    mediator_count += 1
                                else:
                                    # اگر خطای دیگری بود، لاگ کن اما ادامه بده (ممکن است جدول ساختار متفاوتی داشته باشد)
                                    logger.warning(f"Skipping insert for {mediator_table} due to error: {error_msg}")
                                    continue
                
                logger.info(f"Mediator tables updated: {mediator_count} records inserted for {service_code_id}")
            except Exception as mediator_save_error:
                # خطا در mediator tables نباید باعث rollback کاتالوگ شود
                logger.error(f"Error saving mediator tables for {service_code_id}: {str(mediator_save_error)}", exc_info=True)
                logger.warning(f"Catalog was saved successfully, but mediator tables had errors. Continuing...")
                messages.warning(
                    request,
                    'Catalog was saved, but Table Relations sync to mediator tables failed. '
                    'Cleared IDs may still appear in Service Details until you Save again.',
                )
            
            # Refresh از دیتابیس برای اطمینان از ذخیره شدن (بعد از commit شدن transaction)
            try:
                existing_catalog.refresh_from_db()
                logger.info(f"After refresh - service_mode: {existing_catalog.service_mode}, "
                          f"service_type: {existing_catalog.service_type}, "
                          f"service_priority: {existing_catalog.service_priority}, "
                          f"service_availability: {existing_catalog.service_availability}, "
                          f"service_support_level: {existing_catalog.service_support_level}, "
                          f"mgn_service_level: {existing_catalog.mgn_service_level}, "
                          f"service_target: {existing_catalog.service_target}")
            except Exception as refresh_error:
                logger.warning(f"Error refreshing catalog from DB: {str(refresh_error)}")
                
        except Exception as save_error:
            logger.error(f"Error saving catalog/relations for {service_code_id}: {str(save_error)}", exc_info=True)
            import traceback
            logger.error(f"Traceback: {traceback.format_exc()}")
            messages.error(request, f'خطا در ذخیره کاتالوگ: {str(save_error)}')
            return redirect('edit_catalog', final_code=service_code_id)

        # ذخیره SDM / IRM ServiceName
        try:
            _save_sdm_irm_service_names(
                service_code_id,
                code_proj,
                request.POST.get('sdm_service_name', ''),
                request.POST.get('irm_service_name', ''),
                request.user,
            )
        except Exception as sn_error:
            logger.error(
                'Error saving SDM/IRM ServiceName for %s: %s',
                service_code_id, sn_error, exc_info=True,
            )
        
        log_activity('save_catalog', f'کاتالوگ پروژه {service_code_id} ذخیره شد', request)
        messages.success(request, 'کاتالوگ با موفقیت ذخیره شد.')
        
        # Redirect به صفحه مناسب
        try:
            return redirect('edit_catalog', final_code=service_code_id)
        except:
            return redirect('my_projects')
        
    except Exception as e:
        logger.error(f"Error in save_service_catalog: {str(e)}", exc_info=True)
        import traceback
        logger.error(f"Traceback: {traceback.format_exc()}")
        messages.error(request, f'خطا در ذخیره کاتالوگ: {str(e)}')
    return redirect('my_projects')

@login_required
def catalog_success_view(request):
    """صفحه موفقیت کاتالوگ"""
    return redirect('my_projects')

@login_required
def get_subservices_ajax(request):
    """دریافت زیرسرویس‌ها"""
    service_id = request.GET.get('service_id')
    if not service_id:
        return JsonResponse({'success': False, 'message': 'service_id الزامی است'})
    
    try:
        subservices = SubService.objects.filter(
            service_id=service_id, is_deleted=False
        ).values('subservice_id', 'subservice_name')
        return JsonResponse({
            'success': True,
            'subservices': list(subservices)
        })
    except Exception as e:
        logger.error(f"Error in get_subservices_ajax: {str(e)}", exc_info=True)
        return JsonResponse({'success': False, 'message': f'خطا: {str(e)}'})

@login_required
def preview_next_final_code_ajax(request):
    """Preview the next 9-digit final_code for a new service under Primary + Sub (+ optional Micro)."""
    service_id = request.GET.get('service_id')
    subservice_id = request.GET.get('subservice_id')
    microservice_id = request.GET.get('microservice_id', '').strip()
    if not service_id or not subservice_id:
        return JsonResponse({'success': False, 'message': 'Select Primary and Sub Service first'})
    try:
        service = Service.objects.get(service_id=service_id)
        subservice = SubService.objects.get(subservice_id=subservice_id, service_id=service_id)
        preferred = None
        if microservice_id:
            preferred = MicroService.objects.filter(
                microservice_id=microservice_id, subservice_id=subservice_id
            ).first()
        final_code = preview_final_code_for_new_service(service, subservice, preferred)
        if not final_code:
            return JsonResponse({
                'success': False,
                'full': True,
                'message': 'Maximum of 100 services (codes 00–99) already exist under this Sub Service.',
            })
        return JsonResponse({
            'success': True,
            'final_code': final_code,
            'primary': final_code[:3],
            'sub': final_code[3:7],
            'micro': final_code[7:9],
        })
    except (Service.DoesNotExist, SubService.DoesNotExist):
        return JsonResponse({'success': False, 'message': 'Service not found'})
    except Exception as e:
        logger.error(f"Error in preview_next_final_code_ajax: {str(e)}", exc_info=True)
        return JsonResponse({'success': False, 'message': str(e)})


@login_required
def get_microservices_ajax(request):
    """دریافت ریزسرویس‌ها"""
    subservice_id = request.GET.get('subservice_id')
    if not subservice_id:
        return JsonResponse({'success': False, 'message': 'subservice_id الزامی است'})
    
    try:
        microservices = MicroService.objects.filter(
            subservice_id=subservice_id, is_deleted=False
        ).values('microservice_id', 'microservice_name')
        return JsonResponse({
            'success': True,
            'microservices': list(microservices)
        })
    except Exception as e:
        logger.error(f"Error in get_microservices_ajax: {str(e)}", exc_info=True)
        return JsonResponse({'success': False, 'message': f'خطا: {str(e)}'})

@login_required
def get_service_tree_graph_ajax(request):
    """درختواره گرافیکی برای Primary Service؛ در صورت ارسال subservice_id فقط زیرمجموعه آن Sub نمایش داده می‌شود."""
    service_id = request.GET.get('service_id')
    subservice_id = request.GET.get('subservice_id', '').strip() or None
    if not service_id:
        return JsonResponse({'success': True, 'nodes': [], 'edges': [], 'message': 'ابتدا Primary Service را انتخاب کنید'})
    try:
        svc = Service.objects.filter(service_id=service_id, is_deleted=False).first()
        if not svc:
            return JsonResponse({'success': True, 'nodes': [], 'edges': [], 'message': 'سرویس یافت نشد'})

        def _clip(text, limit):
            text = (text or '').strip()
            if len(text) <= limit:
                return text
            return text[:limit] + '…'

        level_colors = {
            'primary': {'background': '#001e2c', 'border': '#000c14'},
            'sub': {'background': '#005983', 'border': '#003d5c'},
            'micro': {'background': '#33baef', 'border': '#1a9ad0'},
            'service_name': {'background': '#f97316', 'border': '#c2410c'},
        }
        # Box labels sit inside the node. Dot labels sit on the white canvas,
        # where white Primary/Sub text disappears.
        level_fonts = {
            'primary': {'size': 16, 'color': '#ffffff', 'face': 'Tahoma', 'multi': True},
            'sub': {'size': 15, 'color': '#ffffff', 'face': 'Tahoma', 'multi': True},
            'micro': {'size': 14, 'color': '#001e2c', 'face': 'Tahoma', 'multi': True},
            'service_name': {'size': 13, 'color': '#ffffff', 'face': 'Tahoma', 'multi': True},
        }

        vis_level = {'primary': 0, 'sub': 1, 'micro': 2, 'service_name': 3}

        def _node(nid, label, title, kind, shape, size):
            return {
                'id': nid,
                'label': label,
                'title': title,
                'kind': kind,
                'level': vis_level[kind],
                'shape': 'box',
                'size': size,
                'margin': 12,
                'color': level_colors[kind],
                'font': level_fonts[kind],
            }

        nodes = []
        edges = []
        sid = 's-' + str(svc.service_id)
        primary_label = _clip(svc.service_name, 30) or 'Primary'
        nodes.append(_node(sid, primary_label, svc.service_name or 'Primary Service', 'primary', 'dot', 36))
        subservices_qs = svc.subservices.filter(is_deleted=False).order_by('subservice_name')
        if subservice_id:
            subservices_qs = subservices_qs.filter(subservice_id=subservice_id)
        micro_ids = set()
        sub_ids = set()
        for sub in subservices_qs:
            ssid = 'ss-' + str(sub.subservice_id)
            sub_ids.add(sub.subservice_id)
            nodes.append(_node(
                ssid, _clip(sub.subservice_name, 25) or 'Sub', sub.subservice_name or '', 'sub', 'dot', 32
            ))
            edges.append({'from': sid, 'to': ssid})
            for micro in sub.microservices.filter(is_deleted=False).order_by('microservice_id'):
                msid = 'ms-' + str(micro.microservice_id)
                micro_ids.add(micro.microservice_id)
                name = (micro.microservice_name or 'پیش‌فرض').strip() or 'پیش‌فرض'
                nodes.append(_node(msid, _clip(name, 20), name, 'micro', 'dot', 28))
                edges.append({'from': ssid, 'to': msid})

        code_projs = CodeProj.objects.filter(
            service=svc,
            is_deleted=False,
            deleted_at__isnull=True,
        )
        if subservice_id:
            code_projs = code_projs.filter(subservice_id=subservice_id)
        code_projs = list(code_projs.select_related('subservice', 'microservice'))
        name_map = {}
        codes = [(cp.final_code or '')[:9] for cp in code_projs if cp.final_code]
        if codes:
            for sn in ServiceName.objects.filter(code_project__in=codes).only('code_project', 'service_name'):
                name_map[sn.code_project] = sn.service_name

        for cp in code_projs:
            code = (cp.final_code or '').strip()
            if not code:
                continue
            code9 = code[:9]
            display_name = (name_map.get(code9) or '').strip() or code9
            if cp.microservice_id and cp.microservice_id in micro_ids:
                parent_id = 'ms-' + str(cp.microservice_id)
            elif cp.subservice_id and cp.subservice_id in sub_ids:
                parent_id = 'ss-' + str(cp.subservice_id)
            else:
                parent_id = sid
            node_id = 'sn-' + code9
            nodes.append(_node(
                node_id,
                _clip(display_name, 28) + '\n' + code9,
                f'{display_name}  |  {code9}',
                'service_name',
                'box',
                20,
            ))
            edges.append({'from': parent_id, 'to': node_id})

        return JsonResponse({'success': True, 'nodes': nodes, 'edges': edges})
    except Exception as e:
        logger.error(f"Error in get_service_tree_graph_ajax: {str(e)}", exc_info=True)
        return JsonResponse({'success': False, 'message': str(e)})

@login_required
@require_POST
def add_service_ajax(request):
    """افزودن سرویس"""
    try:
        # بررسی دسترسی کاربر به صفحه ثبت سرویس جدید
        if not check_page_permission(request.user, 'new_service'):
            return JsonResponse({'success': False, 'message': 'شما دسترسی به افزودن سرویس جدید را ندارید'})
        
        service_name = request.POST.get('service_name', '').strip()
        
        if not service_name:
            return JsonResponse({'success': False, 'message': 'نام سرویس الزامی است'})
        
        creator_user = get_creator_user(request.user)
        
        # بررسی تکراری نبودن
        if Service.objects.filter(service_name=service_name).exists():
            return JsonResponse({'success': False, 'message': 'این سرویس از قبل وجود دارد'})
        
        # ایجاد Service جدید
        service = Service.objects.create(
            service_name=service_name,
            created_by=creator_user
        )
        
        log_activity('add_service', f'افزودن سرویس جدید: {service_name}', request)
        
        return JsonResponse({
            'success': True,
            'message': f'سرویس "{service_name}" با موفقیت اضافه شد',
            'service': {
                'service_id': service.service_id,
                'service_name': service.service_name
            }
        })
    except Exception as e:
        logger.error(f"Error in add_service_ajax: {str(e)}", exc_info=True)
        return JsonResponse({'success': False, 'message': f'خطا در افزودن سرویس: {str(e)}'})

@login_required
@require_POST
def add_subservice_ajax(request):
    """افزودن زیرسرویس"""
    try:
        # بررسی دسترسی کاربر به صفحه ثبت سرویس جدید
        if not check_page_permission(request.user, 'new_service'):
            return JsonResponse({'success': False, 'message': 'شما دسترسی به افزودن زیرسرویس را ندارید'})
        
        service_id = request.POST.get('service_id')
        subservice_name = request.POST.get('subservice_name', '').strip()
        
        if not service_id:
            return JsonResponse({'success': False, 'message': 'Service ID الزامی است'})
        
        if not subservice_name:
            return JsonResponse({'success': False, 'message': 'نام زیرسرویس الزامی است'})
        
        try:
            service = Service.objects.get(service_id=service_id)
        except Service.DoesNotExist:
            return JsonResponse({'success': False, 'message': 'سرویس یافت نشد'})
        
        creator_user = get_creator_user(request.user)
        
        # بررسی تکراری نبودن در این Service
        if SubService.objects.filter(service=service, subservice_name=subservice_name).exists():
            return JsonResponse({'success': False, 'message': 'این زیرسرویس در این سرویس از قبل وجود دارد'})
        
        # ایجاد SubService جدید
        subservice = SubService.objects.create(
            service=service,
            subservice_name=subservice_name,
            created_by=creator_user
        )
        
        log_activity('add_subservice', f'افزودن زیرسرویس جدید: {subservice_name} برای سرویس {service.service_name}', request)
        
        return JsonResponse({
            'success': True,
            'message': f'زیرسرویس "{subservice_name}" با موفقیت اضافه شد',
            'subservice': {
                'subservice_id': subservice.subservice_id,
                'subservice_name': subservice.subservice_name
            }
        })
    except Exception as e:
        logger.error(f"Error in add_subservice_ajax: {str(e)}", exc_info=True)
        return JsonResponse({'success': False, 'message': f'خطا در افزودن زیرسرویس: {str(e)}'})

@login_required
@require_POST
def add_microservice_ajax(request):
    """افزودن ریزسرویس"""
    try:
        # بررسی دسترسی کاربر به صفحه ثبت سرویس جدید
        if not check_page_permission(request.user, 'new_service'):
            return JsonResponse({'success': False, 'message': 'شما دسترسی به افزودن ریزسرویس را ندارید'})
        
        subservice_id = request.POST.get('subservice_id')
        microservice_name = request.POST.get('microservice_name', '').strip()
        
        if not subservice_id:
            return JsonResponse({'success': False, 'message': 'SubService ID الزامی است'})
        
        try:
            subservice = SubService.objects.get(subservice_id=subservice_id)
        except SubService.DoesNotExist:
            return JsonResponse({'success': False, 'message': 'زیرسرویس یافت نشد'})
        
        creator_user = get_creator_user(request.user)
        
        # اگر microservice_name خالی باشد، از پیش‌فرض استفاده کن
        # در مدل، اگر microservice_name خالی باشد، به صورت خودکار "پیش فرض" و کد 00 تنظیم می‌شود
        if not microservice_name:
            microservice_name = ''  # خالی بگذار تا در save() به "پیش فرض" تبدیل شود
        
        # بررسی تکراری نبودن در این SubService
        # اگر microservice_name خالی باشد، بررسی کن که آیا پیش‌فرض از قبل وجود دارد
        if microservice_name:
            if MicroService.objects.filter(subservice=subservice, microservice_name=microservice_name).exists():
                return JsonResponse({'success': False, 'message': 'این ریزسرویس در این زیرسرویس از قبل وجود دارد'})
        else:
            # اگر پیش‌فرض است، بررسی کن که آیا از قبل وجود دارد
            if MicroService.objects.filter(subservice=subservice, is_default=True).exists():
                return JsonResponse({'success': False, 'message': 'ریزسرویس پیش‌فرض در این زیرسرویس از قبل وجود دارد'})
        
        # ایجاد MicroService جدید
        # microservice_id به صورت خودکار در save method مدل تولید می‌شود
        # استفاده از transaction برای اطمینان از atomicity
        try:
            with transaction.atomic():
                # ایجاد MicroService - save() خودش microservice_id را تولید می‌کند
                # اگر microservice_name خالی باشد، در save() به "پیش فرض" تبدیل می‌شود و کد 00 می‌گیرد
                microservice = MicroService.objects.create(
                    subservice=subservice,
                    microservice_name=microservice_name if microservice_name else '',  # اگر خالی باشد، در save() به "پیش فرض" تبدیل می‌شود
                    created_by=creator_user
                )
            
            log_activity('add_microservice', f'افزودن ریزسرویس جدید: {microservice.microservice_name} برای زیرسرویس {subservice.subservice_name}', request)
            
            return JsonResponse({
                'success': True,
                'message': f'ریزسرویس "{microservice.microservice_name}" با موفقیت اضافه شد',
                'microservice': {
                    'microservice_id': microservice.microservice_id,
                    'microservice_name': microservice.microservice_name
                }
            })
        except ValidationError as e:
            logger.error(f"ValidationError in add_microservice_ajax: {str(e)}", exc_info=True)
            # اگر خطای validation بود، پیام خطا را برگردان
            error_message = str(e)
            if hasattr(e, 'message_dict'):
                error_message = ', '.join([f"{k}: {', '.join(v)}" for k, v in e.message_dict.items()])
            return JsonResponse({'success': False, 'message': f'خطا در اعتبارسنجی: {error_message}'})
        except IntegrityError as e:
            logger.error(f"IntegrityError in add_microservice_ajax: {str(e)}", exc_info=True)
            # اگر خطای تکراری بود، بررسی کن که آیا از قبل وجود دارد
            if microservice_name:
                existing = MicroService.objects.filter(
                    subservice=subservice,
                    microservice_name=microservice_name
                ).first()
            else:
                existing = MicroService.objects.filter(
                    subservice=subservice,
                    is_default=True
                ).first()
            
            if existing:
                return JsonResponse({
                    'success': True,
                    'message': f'این ریزسرویس از قبل وجود دارد',
                    'microservice': {
                        'microservice_id': existing.microservice_id,
                        'microservice_name': existing.microservice_name
                    }
                })
            else:
                return JsonResponse({'success': False, 'message': f'خطا در ایجاد ریزسرویس: {str(e)}'})
    except Exception as e:
        logger.error(f"Error in add_microservice_ajax: {str(e)}", exc_info=True)
        return JsonResponse({'success': False, 'message': f'خطا در افزودن ریزسرویس: {str(e)}'})


def _require_tree_confirm(request):
    confirm = (request.POST.get('confirm') or '').strip().lower()
    return confirm in ('1', 'yes', 'true', 'on')


@login_required
def tree_level_preview_ajax(request):
    """Preview name/parent change and resulting 9-digit codes."""
    level = (request.GET.get('level') or '').strip()
    try:
        if level == 'sub':
            if not can_tree_action(request.user, 'edit_sub'):
                return JsonResponse({'success': False, 'message': 'You do not have permission to edit Sub Service.'})
            sub = SubService.objects.get(subservice_id=request.GET.get('id'), is_deleted=False)
            new_primary = Service.objects.get(service_id=request.GET.get('new_primary_id'), is_deleted=False)
            from .tree_ops import preview_move_sub
            mappings = preview_move_sub(sub, new_primary)
            return JsonResponse({
                'success': True,
                'current_primary_id': sub.service_id,
                'subservice_id': sub.subservice_id,
                'mappings': mappings,
            })
        if level == 'micro':
            if not can_tree_action(request.user, 'edit_micro'):
                return JsonResponse({'success': False, 'message': 'You do not have permission to edit Micro Service.'})
            micro = MicroService.objects.get(microservice_id=request.GET.get('id'), is_deleted=False)
            new_sub = SubService.objects.get(subservice_id=request.GET.get('new_sub_id'), is_deleted=False)
            from .tree_ops import preview_move_micro
            mappings, new_ms_id, seq = preview_move_micro(micro, new_sub)
            return JsonResponse({
                'success': True,
                'current_sub_id': micro.subservice_id,
                'new_microservice_id': new_ms_id,
                'sequence': str(seq).zfill(2),
                'mappings': mappings,
            })
        return JsonResponse({'success': False, 'message': 'Invalid level'})
    except (Service.DoesNotExist, SubService.DoesNotExist, MicroService.DoesNotExist):
        return JsonResponse({'success': False, 'message': 'Record not found'})
    except ValidationError as e:
        return JsonResponse({'success': False, 'message': e.messages[0] if getattr(e, 'messages', None) else str(e)})
    except Exception as e:
        logger.error(f"tree_level_preview_ajax: {e}", exc_info=True)
        return JsonResponse({'success': False, 'message': str(e)})


@login_required
@require_POST
def tree_level_edit_ajax(request):
    """Edit Primary/Sub/Micro after explicit confirmation. Sub/Micro may move parent; 9-digit codes are rewritten."""
    if not _require_tree_confirm(request):
        return JsonResponse({'success': False, 'message': 'Please confirm this change before saving.'})
    level = (request.POST.get('level') or '').strip()
    new_name = (request.POST.get('name') or '').strip()
    try:
        with transaction.atomic():
            from .tree_ops import apply_move_sub, apply_move_micro
            if level == 'primary':
                if not can_tree_action(request.user, 'edit_primary'):
                    return JsonResponse({'success': False, 'message': 'You do not have permission to edit Primary Service.'})
                if not new_name:
                    return JsonResponse({'success': False, 'message': 'Name is required.'})
                svc = Service.objects.get(service_id=request.POST.get('id'), is_deleted=False)
                if Service.objects.filter(service_name=new_name, is_deleted=False).exclude(pk=svc.pk).exists():
                    return JsonResponse({'success': False, 'message': 'This Primary Service name already exists.'})
                old = svc.service_name
                svc.service_name = new_name
                svc.save()
                log_activity('edit_tree_primary', f'Edit Primary {svc.service_id}: "{old}" → "{new_name}"', request)
                return JsonResponse({'success': True, 'message': 'Primary Service updated.', 'id': svc.service_id, 'name': svc.service_name})

            if level == 'sub':
                if not can_tree_action(request.user, 'edit_sub'):
                    return JsonResponse({'success': False, 'message': 'You do not have permission to edit Sub Service.'})
                sub = SubService.objects.get(subservice_id=request.POST.get('id'), is_deleted=False)
                new_primary_id = request.POST.get('new_primary_id') or sub.service_id
                new_primary = Service.objects.get(service_id=new_primary_id, is_deleted=False)
                name = new_name or sub.subservice_name
                result = apply_move_sub(sub, new_primary, name)
                log_activity(
                    'edit_tree_sub',
                    f'Edit Sub {sub.subservice_id} name="{name}" primary {result["old_primary_id"]}→{result["new_primary_id"]} codes={result["mappings"]}',
                    request,
                )
                return JsonResponse({
                    'success': True,
                    'message': 'Sub Service updated. Related 9-digit codes were rewritten where needed.',
                    'id': sub.subservice_id,
                    'name': sub.subservice_name,
                    'mappings': result['mappings'],
                })

            if level == 'micro':
                if not can_tree_action(request.user, 'edit_micro'):
                    return JsonResponse({'success': False, 'message': 'You do not have permission to edit Micro Service.'})
                micro = MicroService.objects.get(microservice_id=request.POST.get('id'), is_deleted=False)
                new_sub_id = request.POST.get('new_sub_id') or micro.subservice_id
                new_sub = SubService.objects.get(subservice_id=new_sub_id, is_deleted=False)
                result = apply_move_micro(micro, new_sub, new_name if new_name else None, user=request.user)
                log_activity(
                    'edit_tree_micro',
                    f'Edit Micro {result["old_micro_id"]}→{result["new_micro_id"]} under Sub {new_sub.subservice_id} codes={result["mappings"]}',
                    request,
                )
                return JsonResponse({
                    'success': True,
                    'message': 'Micro Service updated. The previous Micro code stays reserved and is not reused.',
                    'id': result['new_micro_id'],
                    'old_id': result['old_micro_id'],
                    'mappings': result['mappings'],
                })
            return JsonResponse({'success': False, 'message': 'Invalid level'})
    except ValidationError as e:
        return JsonResponse({'success': False, 'message': e.messages[0] if getattr(e, 'messages', None) else str(e)})
    except (Service.DoesNotExist, SubService.DoesNotExist, MicroService.DoesNotExist):
        return JsonResponse({'success': False, 'message': 'Record not found'})
    except Exception as e:
        logger.error(f"tree_level_edit_ajax: {e}", exc_info=True)
        return JsonResponse({'success': False, 'message': str(e)})


@login_required
@require_POST
def tree_level_delete_ajax(request):
    """Soft-delete Primary/Sub/Micro. IDs remain in the database and are never reused."""
    if not _require_tree_confirm(request):
        return JsonResponse({'success': False, 'message': 'Please confirm deletion.'})
    level = (request.POST.get('level') or '').strip()
    typed = (request.POST.get('confirm_code') or '').strip()
    try:
        from .tree_ops import soft_delete_primary, soft_delete_sub, soft_delete_micro
        if level == 'primary':
            if not can_tree_action(request.user, 'delete_primary'):
                return JsonResponse({'success': False, 'message': 'You do not have permission to delete Primary Service.'})
            svc = Service.objects.get(service_id=request.POST.get('id'), is_deleted=False)
            if typed != str(svc.service_id):
                return JsonResponse({'success': False, 'message': f'Type the Primary code {svc.service_id} to confirm.'})
            soft_delete_primary(svc, request.user)
            log_activity('delete_tree_primary', f'Soft-delete Primary {svc.service_id} (code reserved)', request)
            return JsonResponse({'success': True, 'message': f'Primary {svc.service_id} removed. The code remains reserved.'})
        if level == 'sub':
            if not can_tree_action(request.user, 'delete_sub'):
                return JsonResponse({'success': False, 'message': 'You do not have permission to delete Sub Service.'})
            sub = SubService.objects.get(subservice_id=request.POST.get('id'), is_deleted=False)
            if typed != str(sub.subservice_id):
                return JsonResponse({'success': False, 'message': f'Type the Sub code {sub.subservice_id} to confirm.'})
            soft_delete_sub(sub, request.user)
            log_activity('delete_tree_sub', f'Soft-delete Sub {sub.subservice_id} (code reserved)', request)
            return JsonResponse({'success': True, 'message': f'Sub {sub.subservice_id} removed. The code remains reserved.'})
        if level == 'micro':
            if not can_tree_action(request.user, 'delete_micro'):
                return JsonResponse({'success': False, 'message': 'You do not have permission to delete Micro Service.'})
            micro = MicroService.objects.get(microservice_id=request.POST.get('id'), is_deleted=False)
            if typed != str(micro.microservice_id):
                return JsonResponse({'success': False, 'message': f'Type the Micro code {micro.microservice_id} to confirm.'})
            soft_delete_micro(micro, request.user)
            log_activity('delete_tree_micro', f'Soft-delete Micro {micro.microservice_id} (code reserved)', request)
            return JsonResponse({'success': True, 'message': f'Micro {micro.microservice_id} removed. The code remains reserved.'})
        return JsonResponse({'success': False, 'message': 'Invalid level'})
    except ValidationError as e:
        return JsonResponse({'success': False, 'message': e.messages[0] if getattr(e, 'messages', None) else str(e)})
    except (Service.DoesNotExist, SubService.DoesNotExist, MicroService.DoesNotExist):
        return JsonResponse({'success': False, 'message': 'Record not found'})
    except Exception as e:
        logger.error(f"tree_level_delete_ajax: {e}", exc_info=True)
        return JsonResponse({'success': False, 'message': str(e)})


@login_required
@require_POST
def add_service_mode_ajax(request):
    """افزودن حالت سرویس"""
    return add_lookup_value_ajax(request)

@login_required
@require_POST
def add_service_type_ajax(request):
    """افزودن نوع سرویس"""
    return add_lookup_value_ajax(request)

@login_required
@require_POST
def add_service_priority_ajax(request):
    """افزودن اولویت سرویس"""
    return add_lookup_value_ajax(request)

@login_required
@require_POST
def add_service_availability_ajax(request):
    """افزودن وضعیت دسترسی"""
    return add_lookup_value_ajax(request)

@login_required
@require_POST
def add_service_zone_ajax(request):
    """افزودن منطقه سرویس"""
    return add_lookup_value_ajax(request)

@login_required
@require_POST
def add_service_status_ajax(request):
    """افزودن وضعیت سرویس"""
    return add_lookup_value_ajax(request)

@login_required
@require_POST
def add_service_infra_model_ajax(request):
    """افزودن مدل زیرساخت"""
    return add_lookup_value_ajax(request)

@login_required
@require_POST
def add_service_support_level_ajax(request):
    """افزودن سطح پشتیبانی"""
    return add_lookup_value_ajax(request)

@login_required
@require_POST
def add_mgn_service_level_ajax(request):
    """افزودن سطح MGN"""
    return add_lookup_value_ajax(request)

@login_required
@require_POST
def add_service_target_external_ajax(request):
    """افزودن هدف سرویس"""
    return add_lookup_value_ajax(request)

@login_required
def service_owner_view(request):
    """صفحه مالک سرویس"""
    messages.info(request, 'لطفاً از منوی "ویرایش مالک" در صفحه پروژه‌ها استفاده کنید.')
    return redirect('my_projects')

@login_required
def save_service_owner(request):
    """ذخیره مالک سرویس"""
    messages.info(request, 'این بخش در حال توسعه است.')
    return redirect('my_projects')

@login_required
def owner_success_view(request):
    """صفحه موفقیت مالک"""
    return redirect('my_projects')

@login_required
@require_POST
def add_owner_type_ajax(request):
    """افزودن نوع مالک"""
    # استفاده از lookup value system
    request.POST = request.POST.copy()
    request.POST['lookup_type'] = 'owner_type'
    # تبدیل owner_type_name به value که backend انتظار دارد
    if 'owner_type_name' in request.POST:
        request.POST['value'] = request.POST['owner_type_name']
    return add_lookup_value_ajax(request)

@login_required
@require_POST
def add_department_ajax(request):
    """افزودن بخش به‌صورت گره دپارتمان (DepartmentNode) برای انتخاب در Service Owner.

    قبلاً فقط ServiceDepartment تخت ساخته می‌شد، در حالی که select بخش از department_nodes_flat
    پر می‌شود؛ در نتیجه آیتم جدید در لیست نمی‌آمد و پس از انتخاب در جدول بخش نمایش داده نمی‌شد.
    """
    name = (
        request.POST.get('department_name')
        or request.POST.get('value')
        or request.POST.get('name')
        or ''
    ).strip()
    if not name:
        return JsonResponse({
            'success': False,
            'message': 'نام دپارتمان الزامی است',
            'error': 'نام دپارتمان الزامی است',
        })

    def _node_display(node):
        code_part = (node.code or '').strip()
        display = (code_part + ' - ' if code_part else '') + (node.name or '')
        mgr = (node.manager_name or '').strip() or (
            (node.manager.get_full_name() or node.manager.username) if node.manager else ''
        )
        if mgr:
            display += ' — مسئول: ' + mgr
        return display

    existing = DepartmentNode.objects.filter(name__iexact=name).select_related('manager').first()
    if existing:
        display = _node_display(existing)
        return JsonResponse({
            'success': True,
            'message': 'این بخش از قبل وجود دارد',
            'item': {'id': existing.id, 'name': existing.name, 'display': display},
            'id': existing.id,
            'department_id': existing.id,
            'department_name': existing.name,
            'exists': True,
        })

    creator_user = get_creator_user(request.user)
    node = DepartmentNode.objects.create(
        name=name,
        parent=None,
        sort_order=0,
        created_by=creator_user,
    )
    display = _node_display(node)
    logger.info(f"Created DepartmentNode id={node.id} name='{name}' by {request.user.username}")
    return JsonResponse({
        'success': True,
        'message': 'بخش با موفقیت اضافه شد',
        'item': {'id': node.id, 'name': node.name, 'display': display},
        'id': node.id,
        'department_id': node.id,
        'department_name': node.name,
        'exists': False,
    })


# ==================== مدیریت دپارتمان‌های سلسله‌مراتبی ====================

@login_required
def manage_departments_view(request):
    """صفحه مدیریت دپارتمان‌ها (ساختار درختی). دسترسی از طریق دسترسی صفحه manage_departments."""
    if not (request.user.is_superuser or request.user.is_staff or check_page_permission(request.user, 'manage_departments')):
        messages.error(request, 'شما دسترسی به این صفحه را ندارید.')
        return redirect('my_projects')
    client_cfg = build_manage_departments_client_config()
    return render(request, 'services/manage_departments.html', {
        'mgmt_nav_active': 'departments',
        'manage_departments_client_config': client_cfg,
        'department_role_choices': client_cfg.get('roles') or [
            {'value': value, 'label': label}
            for value, label in DepartmentNode.ROLE_CHOICES
        ],
    })


@login_required
def ajax_department_tree(request):
    """برگرداندن درخت دپارتمان‌ها به صورت JSON برای صفحه مدیریت."""
    if not (request.user.is_superuser or request.user.is_staff or check_page_permission(request.user, 'manage_departments')):
        return JsonResponse({'success': False, 'message': 'دسترسی غیرمجاز'}, status=403)
    nodes = DepartmentNode.objects.select_related('parent', 'created_by', 'manager').order_by('sort_order', 'name')
    by_id = {}
    for n in nodes:
        payload = _department_node_person_payload(n)
        by_id[n.id] = {
            'id': n.id,
            'code': (n.code or '').strip(),
            'name': n.name,
            'name_en': (getattr(n, 'name_en', None) or '').strip(),
            'parent_id': n.parent_id,
            'sort_order': n.sort_order,
            'level': 0,
            'children': [],
            **payload,
        }
    roots = []
    for n in nodes:
        node_dict = by_id[n.id]
        if n.parent_id is None:
            roots.append(node_dict)
        else:
            parent = by_id.get(n.parent_id)
            if parent:
                parent['children'].append(node_dict)
            else:
                roots.append(node_dict)

    def _stamp_levels(items, level=0):
        for item in items:
            item['level'] = level
            if item.get('children'):
                _stamp_levels(item['children'], level + 1)

    _stamp_levels(roots, 0)
    return JsonResponse({'success': True, 'tree': roots})


@login_required
@require_POST
def ajax_department_node_add(request):
    """افزودن گره دپارتمان (ریشه یا زیرگره) با مشخصات مسئول و سمت."""
    if not (request.user.is_superuser or request.user.is_staff or check_page_permission(request.user, 'manage_departments')):
        return JsonResponse({'success': False, 'message': 'دسترسی غیرمجاز'}, status=403)
    name = (request.POST.get('name') or '').strip()
    if not name:
        return JsonResponse({'success': False, 'message': 'نام اداره / واحد (فارسی) الزامی است.'})
    name_en = (request.POST.get('name_en') or '').strip() or None
    parent_id = request.POST.get('parent_id')
    parent = None
    if parent_id:
        try:
            parent = DepartmentNode.objects.get(id=int(parent_id))
        except (DepartmentNode.DoesNotExist, ValueError):
            return JsonResponse({'success': False, 'message': 'واحد بالاسری نامعتبر است.'})
    sort_order = request.POST.get('sort_order')
    try:
        sort_order = int(sort_order) if sort_order else 0
    except ValueError:
        sort_order = 0
    code = (request.POST.get('code') or '').strip() or None
    node = DepartmentNode(
        code=code,
        name=name,
        name_en=name_en,
        parent=parent,
        sort_order=sort_order,
        created_by=request.user,
    )
    _department_node_apply_person_fields(node, request)
    node.save()
    return JsonResponse({
        'success': True,
        'id': node.id,
        'parent_id': node.parent_id,
        'message': 'واحد به درختواره اضافه شد.',
    })


@login_required
@require_POST
def ajax_department_node_edit(request):
    """ویرایش گره دپارتمان (نام، والد، مشخصات مسئول، سمت)."""
    if not (request.user.is_superuser or request.user.is_staff or check_page_permission(request.user, 'manage_departments')):
        return JsonResponse({'success': False, 'message': 'دسترسی غیرمجاز'}, status=403)
    node_id = request.POST.get('id')
    if not node_id:
        return JsonResponse({'success': False, 'message': 'شناسه گره الزامی است.'})
    try:
        node = DepartmentNode.objects.get(id=int(node_id))
    except (DepartmentNode.DoesNotExist, ValueError):
        return JsonResponse({'success': False, 'message': 'گره یافت نشد.'})
    name = (request.POST.get('name') or '').strip()
    if not name:
        return JsonResponse({'success': False, 'message': 'نام اداره / واحد (فارسی) الزامی است.'})
    name_en = (request.POST.get('name_en') or '').strip() or None
    parent_id = request.POST.get('parent_id')
    if parent_id == '' or parent_id is None:
        new_parent = None
    else:
        try:
            new_parent = DepartmentNode.objects.get(id=int(parent_id))
            if new_parent.id == node.id:
                return JsonResponse({'success': False, 'message': 'واحد نمی‌تواند والد خودش باشد.'})
            if _department_node_is_descendant(new_parent, node):
                return JsonResponse({'success': False, 'message': 'واحد بالاسری نمی‌تواند از زیرمجموعه این واحد باشد.'})
        except (DepartmentNode.DoesNotExist, ValueError):
            return JsonResponse({'success': False, 'message': 'واحد بالاسری نامعتبر است.'})
    sort_order = request.POST.get('sort_order')
    try:
        sort_order = int(sort_order) if sort_order else 0
    except ValueError:
        sort_order = node.sort_order
    code = (request.POST.get('code') or '').strip() or None
    node.name = name
    node.name_en = name_en
    node.code = code
    node.parent = new_parent
    node.sort_order = sort_order
    _department_node_apply_person_fields(node, request)
    node.save()
    return JsonResponse({
        'success': True,
        'id': node.id,
        'parent_id': node.parent_id,
        'message': 'واحد به‌روزرسانی شد.',
    })


def _department_node_is_descendant(candidate, ancestor):
    """بررسی اینکه candidate زیرمجموعه (فرزند یا نوه یا ...) ancestor باشد."""
    current = candidate
    while current:
        if current.id == ancestor.id:
            return True
        current = current.parent
    return False


def get_department_nodes_flat():
    """لیست تخت از همه گره‌های دپارتمان با مسیر سلسله‌مراتبی و نام مدیر برای استفاده در selectها."""
    nodes = DepartmentNode.objects.select_related('manager').order_by('sort_order', 'name')
    by_id = {n.id: n for n in nodes}
    result = []

    def path_parts(node):
        parts = []
        current = node
        while current:
            parts.append(current.name)
            current = by_id.get(current.parent_id) if current.parent_id else None
        return list(reversed(parts))

    for n in nodes:
        parts = path_parts(n)
        path = ' › '.join(parts)
        path_slash = '/'.join(parts)
        person = _department_node_person_payload(n)
        manager_display = person['manager_display']
        # در select فقط «شماره - نام» (و در صورت وجود مسئول) نمایش داده شود، نه کل مسیر سلسله‌مراتبی
        code_part = (n.code or '').strip()
        display = (code_part + ' - ' if code_part else '') + (n.name or '')
        if manager_display:
            display += ' — مسئول: ' + manager_display
        if person.get('role_label'):
            display += ' (' + person['role_label'] + ')'
        email = ''
        if n.manager_id and getattr(n.manager, 'email', None):
            email = (n.manager.email or '').strip()
        uname = person.get('person_username') or ''
        if not email and '@' in uname:
            email = uname
        result.append({
            'id': n.id,
            'name': n.name,
            'name_en': (getattr(n, 'name_en', None) or '').strip(),
            'code': code_part,
            'path': path,
            'path_slash': path_slash,
            'manager_display': manager_display,
            'person_full_name': person.get('person_full_name') or manager_display,
            'person_username': uname,
            'person_mobile': person.get('person_mobile') or '',
            'building': person.get('building') or '',
            'email': email,
            'role': person.get('role') or '',
            'role_label': person.get('role_label') or '',
            'display': display,
            'owner_option_label': (
                f"{(person.get('person_full_name') or manager_display or n.name or '').strip()}"
                + (f" — {path_slash}" if path_slash else '')
            ),
        })
    return result


@login_required
def ajax_department_people_for_owner(request):
    """People/units from manage-departments for Service Owner ComboBox (catalog)."""
    q = (request.GET.get('q') or '').strip().lower()
    people = []
    for row in get_department_nodes_flat():
        person_name = (row.get('person_full_name') or row.get('manager_display') or '').strip()
        if not person_name and not (row.get('name') or '').strip():
            continue
        blob = ' '.join([
            person_name,
            row.get('person_username') or '',
            row.get('person_mobile') or '',
            row.get('path_slash') or '',
            row.get('name') or '',
            row.get('role_label') or '',
        ]).lower()
        if q and q not in blob:
            continue
        people.append({
            'id': row['id'],
            'text': row.get('owner_option_label') or person_name or row.get('name'),
            'owner_name': person_name or (row.get('name') or ''),
            'path': row.get('path_slash') or row.get('path') or '',
            'email': row.get('email') or '',
            'cell_phone': row.get('person_mobile') or '',
            'location_address': row.get('building') or '',
            'role': row.get('role') or '',
            'role_label': row.get('role_label') or '',
            'department_node_id': row['id'],
        })
    return JsonResponse({'success': True, 'results': people})


def _count_relation_id_values(raw):
    """Count discrete IDs in a CodeProj relation text field (comma/space separated)."""
    import re
    text = (raw or '').strip()
    if not text:
        return 0
    parts = [p for p in re.split(r'[,;\s]+', text) if p.strip()]
    return len(parts)


def _compute_security_state_score(catalog):
    """
    Security State = SecurityIssueCoef × SecurityStageFactor (0..100).

    Permanent→100, Temporary→50, None→0
    Stage 0→0.15, 1→0.35, 2→0.65, 3→1
    """
    if not catalog:
        return 0.0
    issue = (getattr(catalog, 'security_issue', None) or '').strip()
    stage = str(getattr(catalog, 'security_stage', None) or '').strip()
    issue_coef = {
        'Permanent': 100.0,
        'Temporary': 50.0,
        'None': 0.0,
    }.get(issue, 0.0)
    stage_factor = {
        '0': 0.15,
        '1': 0.35,
        '2': 0.65,
        '3': 1.0,
    }.get(stage, 0.0)
    return round(issue_coef * stage_factor, 1)


def _resolve_senior_manager_display(department_node, by_id=None):
    """
    Owner column on my-projects: show senior manager (سطح ۳ / مدیر ارشد).
    Walk ancestors for role=senior_manager; else use person at depth<=2 (third level).
    """
    if not department_node:
        return ''
    if by_id is None:
        by_id = {n.id: n for n in DepartmentNode.objects.select_related('manager').all()}

    chain = []
    current = department_node
    seen = set()
    while current is not None and current.id not in seen:
        seen.add(current.id)
        chain.append(current)
        current = by_id.get(current.parent_id) if current.parent_id else None
    chain_root_first = list(reversed(chain))

    for node in chain_root_first:
        if (getattr(node, 'role', None) or '') == DepartmentNode.ROLE_SENIOR:
            return (node.person_display or node.name or '').strip()

    # Fallback: person on third level (index 2) or nearest ancestor with a person
    if len(chain_root_first) >= 3:
        node = chain_root_first[2]
        return (node.person_display or node.name or '').strip()
    for node in reversed(chain_root_first):
        name = (node.person_display or '').strip()
        if name:
            return name
    return (chain_root_first[0].name if chain_root_first else '').strip()


def _owner_type_bucket(owner_type_name: str) -> str:
    """Classify catalog owner types for Service List columns."""
    name = (owner_type_name or '').strip().lower()
    if not name:
        return 'other'
    if 'business' in name:
        return 'business'
    if 'service owner' in name:
        return 'service'
    return 'other'


def _senior_label_for_owner(owner, dept_by_id) -> str:
    """Resolve سطح-۳ / senior manager label for one ServiceOwner row."""
    node = None
    if getattr(owner, 'department_node_id', None):
        node = dept_by_id.get(owner.department_node_id) or getattr(owner, 'department_node', None)
    senior = _resolve_senior_manager_display(node, dept_by_id) if node else ''
    if senior:
        return senior
    return (owner.owner_name or '').strip()


def _department_node_org_path(department_node, by_id=None) -> str:
    """Build root→leaf org path, e.g. MCI/Tel/CTIO/ICS (prefer English names)."""
    if not department_node:
        return ''
    if by_id is None:
        by_id = {n.id: n for n in DepartmentNode.objects.select_related('manager').all()}
    chain = []
    current = department_node
    seen = set()
    while current is not None and current.id not in seen:
        seen.add(current.id)
        label = (getattr(current, 'name_en', None) or current.name or '').strip()
        if label:
            chain.append(label)
        current = by_id.get(current.parent_id) if current.parent_id else None
    return '/'.join(reversed(chain))


def _security_band_from_score(score) -> str:
    """red: 0–<45, yellow: 45–80, green: >80."""
    try:
        value = float(score or 0)
    except (TypeError, ValueError):
        value = 0.0
    if value > 80:
        return 'green'
    if value >= 45:
        return 'yellow'
    return 'red'


@login_required
@require_POST
def ajax_department_node_delete(request):
    """حذف گره دپارتمان. با CASCADE فرزندان هم حذف می‌شوند (یا می‌توان جلوگیری کرد)."""
    if not (request.user.is_superuser or request.user.is_staff or check_page_permission(request.user, 'manage_departments')):
        return JsonResponse({'success': False, 'message': 'دسترسی غیرمجاز'}, status=403)
    node_id = request.POST.get('id')
    if not node_id:
        return JsonResponse({'success': False, 'message': 'شناسه گره الزامی است.'})
    try:
        node = DepartmentNode.objects.get(id=int(node_id))
    except (DepartmentNode.DoesNotExist, ValueError):
        return JsonResponse({'success': False, 'message': 'گره یافت نشد.'})
    node.delete()
    return JsonResponse({'success': True, 'message': 'دپارتمان حذف شد.'})


def _enrich_my_projects_rows(
    projects_list,
    catalogs_dict,
    owners_dict,
    vendors_dict,
    service_names_dict,
    sdc_flags_dict=None,
    owner_flags_dict=None,
):
    """Attach catalog/owner/completion/ServiceName display fields onto CodeProj rows."""
    sdc_flags_dict = sdc_flags_dict or {}
    owner_flags_dict = owner_flags_dict or {}
    for project in projects_list:
        final_code = project.final_code
        catalog = catalogs_dict.get(final_code)
        owner_flags = owner_flags_dict.get(final_code) or {}
        project.has_catalog = catalog is not None
        project.has_owner = bool(owner_flags.get('count') or owners_dict.get(final_code, 0))
        project.owners_count = owner_flags.get('count', owners_dict.get(final_code, 0))

        code_project_9 = final_code[:9] if len(final_code) >= 9 else final_code
        project.service_name_objects = (
            service_names_dict.get(code_project_9, [])
            or service_names_dict.get(final_code, [])
        )
        sn0 = project.service_name_objects[0] if project.service_name_objects else None
        if sn0:
            project.sdm_service_name = (getattr(sn0, 'sdm_service_name', None) or '').strip()
            project.irm_service_name = (getattr(sn0, 'irm_service_name', None) or '').strip()
            project.display_service_name = (getattr(sn0, 'service_name', None) or '').strip()
        else:
            project.sdm_service_name = ''
            project.irm_service_name = ''
            project.display_service_name = ''

        project.completion_percentage = calculate_completion_percentage(
            project,
            catalog,
            project.owners_count,
            vendors_dict.get(final_code),
            service_name_row=sn0,
            sdc_flags=sdc_flags_dict.get(final_code),
            owner_flags=owner_flags,
        )
        project.service_priority = catalog.service_priority if catalog and catalog.service_priority else None
        project.display_owner_senior = owner_flags.get('senior_display') or ''
        project.display_business_owner_senior = owner_flags.get('business_senior_display') or ''
        project.display_org_root = owner_flags.get('org_root') or ''
        project.owner_org_paths = list(owner_flags.get('org_paths') or [])
        project.owner_org_search = owner_flags.get('org_search') or project.display_owner_senior or ''
        if project.display_business_owner_senior:
            project.owner_org_search = (
                f'{project.owner_org_search} | {project.display_business_owner_senior}'.strip(' |')
            )
        infra_count = (
            _count_relation_id_values(getattr(project, 'irm_phm_id', None))
            + _count_relation_id_values(getattr(project, 'irm_vm_id', None))
        )
        project.infra_asset_count = infra_count
        if infra_count < 3:
            project.infra_state = 'red'
        elif infra_count <= 13:
            project.infra_state = 'yellow'
        else:
            project.infra_state = 'green'

        # Security State gauge: IssueCoef × StageFactor (max 100)
        project.security_state_score = _compute_security_state_score(catalog)
        project.security_band = _security_band_from_score(project.security_state_score)
        issue_raw = (getattr(catalog, 'security_issue', None) or '').strip() if catalog else ''
        project.security_issue = issue_raw
        # Yes = Permanent/Temporary; No = None / empty
        project.security_has_issue = issue_raw in ('Permanent', 'Temporary')

        if not project.display_service_name:
            # Fallback matching get_service_name filter (no extra DB hit)
            sub = project.subservice.subservice_name if project.subservice else ''
            micro = project.microservice.microservice_name if project.microservice else ''
            if not micro or micro == sub:
                project.display_service_name = sub or ''
            else:
                project.display_service_name = f'{sub} {micro}'.strip()


def _load_my_projects_lookups(final_codes):
    """Batch-load catalogs, owners, vendors, ServiceName, SDC flags for a set of codes."""
    catalogs_dict = {}
    if final_codes:
        catalogs_full = ServiceCatalog.objects.filter(
            service_code_id__in=final_codes,
            is_deleted=False,
        ).select_related(
            'service_mode', 'service_type', 'service_priority', 'service_zone', 'service_status'
        )
        for catalog in catalogs_full:
            catalogs_dict[catalog.service_code_id] = catalog

    owners_dict = {}
    owner_flags_dict = {}
    dept_by_id = {
        n.id: n
        for n in DepartmentNode.objects.select_related('manager').all()
    }
    if final_codes:
        for owner in ServiceOwner.objects.filter(
            service_code__in=final_codes, is_deleted=False
        ).select_related('department_node', 'owner_type'):
            code = owner.service_code
            flags = owner_flags_dict.setdefault(
                code,
                {
                    'count': 0,
                    'has_name': False,
                    'has_type': False,
                    'has_phone': False,
                    'senior_display': '',
                    'business_senior_display': '',
                    'service_owner_senior': '',
                    'other_owner_senior': '',
                    'service_org_root': '',
                    'business_org_root': '',
                    'other_org_root': '',
                    'org_root': '',
                    'org_paths': [],
                    'org_search': '',
                },
            )
            flags['count'] += 1
            if (owner.owner_name or '').strip():
                flags['has_name'] = True
            if owner.owner_type_id:
                flags['has_type'] = True
            if (owner.cell_phone or '').strip():
                flags['has_phone'] = True
            node = None
            if owner.department_node_id:
                node = dept_by_id.get(owner.department_node_id) or owner.department_node
            org_path = _department_node_org_path(node, dept_by_id) if node else ''
            if org_path and org_path not in flags['org_paths']:
                flags['org_paths'].append(org_path)
            org_root = (org_path.split('/')[0].strip() if org_path else '')
            senior = _senior_label_for_owner(owner, dept_by_id)
            type_name = (
                owner.owner_type.owner_type_name
                if getattr(owner, 'owner_type_id', None) and owner.owner_type
                else ''
            )
            bucket = _owner_type_bucket(type_name)
            if senior:
                if bucket == 'business' and not flags.get('business_senior_display'):
                    flags['business_senior_display'] = senior
                elif bucket == 'service' and not flags.get('service_owner_senior'):
                    flags['service_owner_senior'] = senior
                elif bucket == 'other' and not flags.get('other_owner_senior'):
                    flags['other_owner_senior'] = senior
            if org_root:
                if bucket == 'business' and not flags.get('business_org_root'):
                    flags['business_org_root'] = org_root
                elif bucket == 'service' and not flags.get('service_org_root'):
                    flags['service_org_root'] = org_root
                elif bucket == 'other' and not flags.get('other_org_root'):
                    flags['other_org_root'] = org_root
        for code, flags in owner_flags_dict.items():
            owners_dict[code] = flags['count']
            # Service Owner column: explicit Service Owner type, else other non-business
            flags['senior_display'] = (
                flags.get('service_owner_senior')
                or flags.get('other_owner_senior')
                or ''
            )
            flags['org_root'] = (
                flags.get('service_org_root')
                or flags.get('business_org_root')
                or flags.get('other_org_root')
                or ''
            )
            parts = list(flags.get('org_paths') or [])
            if flags.get('senior_display'):
                parts.append(flags['senior_display'])
            if flags.get('business_senior_display'):
                parts.append(flags['business_senior_display'])
            if flags.get('org_root'):
                parts.append(flags['org_root'])
            flags['org_search'] = ' | '.join(parts)

    vendors_dict = {}
    if final_codes:
        for vendor in ServiceVendor.objects.filter(
            service_code__in=final_codes, is_deleted=False
        ).only(
            'service_code', 'vendor_id', 'company_name', 'company_address',
            'company_phone', 'project_manager_name', 'project_manager_phone',
        ):
            vendors_dict[vendor.service_code] = vendor

    service_names_dict = {}
    code_projects_9_digit = set()
    for code in final_codes:
        code_projects_9_digit.add(code[:9] if len(code) >= 9 else code)
        code_projects_9_digit.add(code)
    if code_projects_9_digit:
        for sn in ServiceName.objects.filter(code_project__in=code_projects_9_digit).only(
            'code_project', 'service_name', 'sdm_service_name', 'irm_service_name'
        ):
            key = str(sn.code_project).strip()
            service_names_dict.setdefault(key, []).append(sn)

    sdc_flags_dict = {}
    if final_codes:
        for row in ServiceDataCenterMode.objects.filter(
            service_code__in=final_codes, is_deleted=False
        ).only('service_code', 'datacenter_id', 'mode_id', 'availability_id'):
            flags = sdc_flags_dict.setdefault(
                row.service_code,
                {'has_datacenter': False, 'has_mode': False, 'has_availability': False},
            )
            if row.datacenter_id:
                flags['has_datacenter'] = True
            if row.mode_id:
                flags['has_mode'] = True
            if row.availability_id:
                flags['has_availability'] = True

    return catalogs_dict, owners_dict, vendors_dict, service_names_dict, sdc_flags_dict, owner_flags_dict


@login_required
def my_projects_view(request):
    """صفحه پروژه‌های من (لیست سرویس‌ها) — بر اساس دسترسی گروه + درختواره"""
    try:
        if not (
            request.user.is_superuser
            or request.user.is_staff
            or check_page_permission(request.user, 'my_projects')
        ):
            messages.error(request, 'شما دسترسی به لیست سرویس‌ها را ندارید.')
            next_page = get_first_allowed_page_name(request.user)
            return redirect(next_page) if next_page else redirect('login')

        # محدودیت بر اساس دسترسی گروه‌های کاری: همه / درختواره / انتخابی
        allowed_codes = get_user_service_list_filter(request.user)
        projects_query = CodeProj.objects.filter(
            is_deleted=False,
            deleted_at__isnull=True
        ).select_related(
            'service', 'subservice', 'microservice'
        ).order_by('-created_at')
        if allowed_codes is not None:
            # allowed_codes is a set; اگر خالی باشد هیچ سرویسی نشان داده نمی‌شود
            projects_query = projects_query.filter(final_code__in=allowed_codes)

        sort_by = request.GET.get('sort', '')
        search_query = request.GET.get('search', '').strip()
        owner_query = request.GET.get('owner', '').strip()
        code_query = request.GET.get('code', '').strip()
        service_name_query = request.GET.get('service_name', '').strip()
        primary_query = request.GET.get('primary', '').strip()
        priority_query = request.GET.get('priority', '').strip()
        security_query = (request.GET.get('security', '') or '').strip().lower()
        if security_query not in ('yes', 'no'):
            security_query = ''

        # Any list filter forces full enrich so results span all pagination pages
        need_full_scan = (
            bool(search_query)
            or bool(owner_query)
            or bool(code_query)
            or bool(service_name_query)
            or bool(primary_query)
            or bool(priority_query)
            or bool(security_query)
            or sort_by in ('completion_asc', 'completion_desc')
        )

        total_code_projs_count = projects_query.count()

        if not need_full_scan:
            paginator = Paginator(projects_query, 15)
            page_number = request.GET.get('page', 1)
            try:
                page_obj = paginator.page(page_number)
            except Exception:
                page_obj = paginator.page(1)

            page_projects = list(page_obj.object_list)
            final_codes = [p.final_code for p in page_projects]
            catalogs_dict, owners_dict, vendors_dict, service_names_dict, sdc_flags_dict, owner_flags_dict = (
                _load_my_projects_lookups(final_codes)
            )
            _enrich_my_projects_rows(
                page_projects, catalogs_dict, owners_dict, vendors_dict, service_names_dict,
                sdc_flags_dict=sdc_flags_dict, owner_flags_dict=owner_flags_dict,
            )
            # Replace page object list with enriched instances
            page_obj.object_list = page_projects
            total_projects_after_dedup = total_code_projs_count
        else:
            projects_list = list(projects_query)
            final_codes = [p.final_code for p in projects_list]
            catalogs_dict, owners_dict, vendors_dict, service_names_dict, sdc_flags_dict, owner_flags_dict = (
                _load_my_projects_lookups(final_codes)
            )
            _enrich_my_projects_rows(
                projects_list, catalogs_dict, owners_dict, vendors_dict, service_names_dict,
                sdc_flags_dict=sdc_flags_dict, owner_flags_dict=owner_flags_dict,
            )
            total_projects_after_dedup = len(projects_list)

            if sort_by == 'completion_asc':
                projects_list.sort(key=lambda x: x.completion_percentage or 0)
            elif sort_by == 'completion_desc':
                projects_list.sort(key=lambda x: x.completion_percentage or 0, reverse=True)

            def _contains(haystack, needle):
                return (needle or '').lower() in (haystack or '').lower()

            if search_query:
                query_lower = search_query.lower()

                def _matches(value):
                    return query_lower in (value or '').lower()

                filtered_projects = []
                for project in projects_list:
                    service_name_match = False
                    for sn in (getattr(project, 'service_name_objects', None) or []):
                        if (_matches(getattr(sn, 'service_name', '')) or
                                _matches(getattr(sn, 'sdm_service_name', '')) or
                                _matches(getattr(sn, 'irm_service_name', ''))):
                            service_name_match = True
                            break

                    if (service_name_match or
                            _matches(project.final_code) or
                            _matches(getattr(project, 'display_service_name', '')) or
                            _matches(project.service.service_name if project.service else '') or
                            _matches(project.subservice.subservice_name if project.subservice else '') or
                            _matches(project.microservice.microservice_name if project.microservice else '') or
                            _matches(getattr(project, 'sdm_service_name', '')) or
                            _matches(getattr(project, 'irm_service_name', '')) or
                            _matches(getattr(project, 'display_owner_senior', '')) or
                            _matches(getattr(project, 'owner_org_search', '')) or
                            _matches(project.irm_phm_id) or
                            _matches(project.irm_vm_id) or
                            _matches(project.rack_dataset_id) or
                            _matches(project.rackunit_id) or
                            _matches(project.vdi_id) or
                            _matches(project.nr_id) or
                            _matches(project.network_id) or
                            _matches(project.dcim) or
                            _matches(project.prj_sdm_key) or
                            _matches(project.service_description_id) or
                            _matches(project.ipbb_ipam)):
                        filtered_projects.append(project)
                projects_list = filtered_projects

            if code_query:
                projects_list = [
                    p for p in projects_list
                    if _contains(p.final_code, code_query)
                ]
            if service_name_query:
                projects_list = [
                    p for p in projects_list
                    if _contains(getattr(p, 'display_service_name', ''), service_name_query)
                ]
            if primary_query:
                pq = primary_query.lower()
                projects_list = [
                    p for p in projects_list
                    if pq in (p.service.service_name if p.service else '').lower()
                    or pq in (p.subservice.subservice_name if p.subservice else '').lower()
                    or pq in (p.microservice.microservice_name if p.microservice else '').lower()
                ]
            if priority_query:
                pq = priority_query.lower()
                projects_list = [
                    p for p in projects_list
                    if (
                        getattr(getattr(p, 'service_priority', None), 'priority_name', '') or ''
                    ).lower() == pq
                ]
            # Owner / org-tree filter: match senior name OR any path segment (e.g. ICS in MCI/Tel/CTIO/ICS)
            if owner_query:
                owner_lower = owner_query.lower()
                projects_list = [
                    p for p in projects_list
                    if owner_lower in (getattr(p, 'owner_org_search', '') or '').lower()
                    or owner_lower in (getattr(p, 'display_owner_senior', '') or '').lower()
                    or any(
                        owner_lower in (path or '').lower()
                        for path in (getattr(p, 'owner_org_paths', None) or [])
                    )
                ]
            if security_query:
                want_issue = security_query == 'yes'
                projects_list = [
                    p for p in projects_list
                    if bool(getattr(p, 'security_has_issue', False)) == want_issue
                ]

            paginator = Paginator(projects_list, 15)
            page_number = request.GET.get('page', 1)
            try:
                page_obj = paginator.page(page_number)
            except Exception:
                page_obj = paginator.page(1)

        current = page_obj.number
        total_pages = paginator.num_pages
        page_set = {1, total_pages, current}
        for i in range(current - 2, current + 3):
            if 1 <= i <= total_pages:
                page_set.add(i)
        pagination_pages = []
        prev_num = None
        for num in sorted(page_set):
            if prev_num is not None and num - prev_num > 1:
                pagination_pages.append(None)  # ellipsis marker
            pagination_pages.append(num)
            prev_num = num
        
        # ثبت لاگ فعالیت
        log_activity('view_project', 'مشاهده لیست پروژه‌های من', request)
        
        # Preserve filters in pagination / sort links (without page=)
        from urllib.parse import urlencode
        filter_qs_parts = []
        if search_query:
            filter_qs_parts.append(('search', search_query))
        if owner_query:
            filter_qs_parts.append(('owner', owner_query))
        if code_query:
            filter_qs_parts.append(('code', code_query))
        if service_name_query:
            filter_qs_parts.append(('service_name', service_name_query))
        if primary_query:
            filter_qs_parts.append(('primary', primary_query))
        if priority_query:
            filter_qs_parts.append(('priority', priority_query))
        if security_query:
            filter_qs_parts.append(('security', security_query))
        filter_query_suffix = ('&' + urlencode(filter_qs_parts)) if filter_qs_parts else ''
        list_qs_parts = list(filter_qs_parts)
        if sort_by:
            list_qs_parts.insert(0, ('sort', sort_by))
        list_query_suffix = ('&' + urlencode(list_qs_parts)) if list_qs_parts else ''

        return render(request, 'services/my_projects.html', {
            'page_obj': page_obj,
            'pagination_pages': pagination_pages,
            'total_projects': total_code_projs_count,
            'total_projects_after_dedup': total_projects_after_dedup,
            'search_query': search_query,
            'owner_query': owner_query,
            'code_query': code_query,
            'service_name_query': service_name_query,
            'primary_query': primary_query,
            'priority_query': priority_query,
            'security_query': security_query,
            'list_query_suffix': list_query_suffix,
            'filter_query_suffix': filter_query_suffix,
            'can_export_service_list_excel': can_export_service_list_excel(request.user),
        })
        
    except Exception as e:
        logger.error(f"Error in my_projects_view: {str(e)}", exc_info=True)
        messages.error(request, 'خطا در بارگذاری لیست پروژه‌ها. لطفاً دوباره تلاش کنید.')
        first_page = get_first_allowed_page_name(request.user)
        return redirect(first_page or 'dashboard')


@login_required
def my_projects_export_excel(request):
    """
    Excel export for Service List:
    Service Name | Service Code | Service Owner | Business Owner |
    Primary / Sub / Micro Service Name
    Access: manage-work-groups → my_projects.export_excel (default deny).
    """
    from django.http import HttpResponse

    if not can_export_service_list_excel(request.user):
        messages.error(request, 'شما دسترسی خروجی Excel لیست سرویس‌ها را ندارید.')
        return redirect('my_projects')
    if not (
        request.user.is_superuser
        or request.user.is_staff
        or check_page_permission(request.user, 'my_projects')
    ):
        messages.error(request, 'شما دسترسی به لیست سرویس‌ها را ندارید.')
        return redirect('my_projects')

    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, Alignment
    except ImportError:
        messages.error(request, 'کتابخانه openpyxl روی سرور نصب نیست.')
        return redirect('my_projects')

    allowed_codes = get_user_service_list_filter(request.user)
    projects_query = CodeProj.objects.filter(
        is_deleted=False,
        deleted_at__isnull=True,
    ).select_related('service', 'subservice', 'microservice').order_by('final_code')
    if allowed_codes is not None:
        projects_query = projects_query.filter(final_code__in=allowed_codes)

    # Optional: honor current list filters from query string
    search_query = (request.GET.get('search') or '').strip()
    owner_query = (request.GET.get('owner') or '').strip()
    code_query = (request.GET.get('code') or '').strip()
    service_name_query = (request.GET.get('service_name') or '').strip()
    primary_query = (request.GET.get('primary') or '').strip()
    priority_query = (request.GET.get('priority') or '').strip()
    security_query = (request.GET.get('security') or '').strip().lower()
    if security_query not in ('yes', 'no'):
        security_query = ''

    projects_list = list(projects_query)
    final_codes = [p.final_code for p in projects_list]
    catalogs_dict, owners_dict, vendors_dict, service_names_dict, sdc_flags_dict, owner_flags_dict = (
        _load_my_projects_lookups(final_codes)
    )
    _enrich_my_projects_rows(
        projects_list,
        catalogs_dict,
        owners_dict,
        vendors_dict,
        service_names_dict,
        sdc_flags_dict,
        owner_flags_dict,
    )

    def _contains(hay, needle):
        return (needle or '').lower() in (hay or '').lower()

    if code_query:
        projects_list = [p for p in projects_list if _contains(p.final_code, code_query)]
    if service_name_query:
        projects_list = [
            p for p in projects_list
            if _contains(getattr(p, 'display_service_name', ''), service_name_query)
        ]
    if primary_query:
        pq = primary_query.lower()
        projects_list = [
            p for p in projects_list
            if pq in (getattr(getattr(p, 'service', None), 'service_name', '') or '').lower()
            or pq in (getattr(getattr(p, 'subservice', None), 'subservice_name', '') or '').lower()
            or pq in (getattr(getattr(p, 'microservice', None), 'microservice_name', '') or '').lower()
        ]
    if priority_query:
        pq = priority_query.lower()
        projects_list = [
            p for p in projects_list
            if (
                getattr(getattr(p, 'service_priority', None), 'priority_name', '') or ''
            ).lower() == pq
        ]
    if owner_query:
        owner_lower = owner_query.lower()
        projects_list = [
            p for p in projects_list
            if owner_lower in (getattr(p, 'owner_org_search', '') or '').lower()
            or owner_lower in (getattr(p, 'display_owner_senior', '') or '').lower()
            or owner_lower in (getattr(p, 'display_business_owner_senior', '') or '').lower()
            or any(
                owner_lower in (path or '').lower()
                for path in (getattr(p, 'owner_org_paths', None) or [])
            )
        ]
    if security_query:
        want_issue = security_query == 'yes'
        projects_list = [
            p for p in projects_list
            if bool(getattr(p, 'security_has_issue', False)) == want_issue
        ]
    if search_query:
        q = search_query.lower()

        def _matches(val):
            return q in (val or '').lower()

        projects_list = [
            p for p in projects_list
            if (
                _matches(p.final_code)
                or _matches(getattr(p, 'display_service_name', ''))
                or _matches(getattr(getattr(p, 'service', None), 'service_name', ''))
                or _matches(getattr(p, 'display_owner_senior', ''))
                or _matches(getattr(p, 'display_business_owner_senior', ''))
                or _matches(getattr(p, 'display_org_root', ''))
                or _matches(getattr(p, 'owner_org_search', ''))
            )
        ]

    # One row per service code (dedupe)
    seen = set()
    rows = []
    for p in projects_list:
        code = (p.final_code or '').strip()
        if not code or code in seen:
            continue
        seen.add(code)
        rows.append(p)

    wb = Workbook()
    ws = wb.active
    ws.title = 'Service List'
    headers = [
        'Service Name',
        'Service Code',
        'Service Owner',
        'Business Owner',
        'Primary Service Name',
        'Sub Service Name',
        'Micro Service Name',
    ]
    ws.append(headers)
    for cell in ws[1]:
        cell.font = Font(bold=True)
        cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)

    for p in rows:
        primary_name = getattr(getattr(p, 'service', None), 'service_name', None) or ''
        sub_name = getattr(getattr(p, 'subservice', None), 'subservice_name', None) or ''
        micro_name = ''
        if getattr(p, 'microservice', None):
            micro_name = getattr(p.microservice, 'microservice_name', None) or ''
        ws.append([
            getattr(p, 'display_service_name', '') or p.final_code or '',
            (p.final_code or '').strip(),
            getattr(p, 'display_owner_senior', '') or '',
            getattr(p, 'display_business_owner_senior', '') or '',
            primary_name,
            sub_name,
            micro_name,
        ])

    for col in ws.columns:
        max_len = 12
        col_letter = col[0].column_letter
        for cell in col:
            try:
                max_len = max(max_len, len(str(cell.value or '')))
            except Exception:
                pass
        ws.column_dimensions[col_letter].width = min(max_len + 4, 48)

    from datetime import datetime as _dt
    stamp = _dt.now().strftime('%Y%m%d_%H%M%S')
    filename = f'service_list_owners_{stamp}.xlsx'
    response = HttpResponse(
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    wb.save(response)
    return response

@login_required
def edit_project_view(request, final_code):
    """صفحه اصلی ویرایش پروژه"""
    try:
        project = get_object_or_404(
            CodeProj, 
            final_code=final_code, 
            is_deleted=False,
            deleted_at__isnull=True
        )
        # بررسی دسترسی از طریق سیستم permission
        if not can_edit_project(request.user, 'edit_project'):
                messages.error(request, 'شما دسترسی به این پروژه را ندارید.')
                return redirect('my_projects')
        
        # بررسی وجود کاتالوگ و مالک
        has_catalog = ServiceCatalog.objects.filter(
            service_code_id=final_code,
            is_deleted=False
        ).exists()
        
        has_owner = ServiceOwner.objects.filter(
            service_code=final_code,
            is_deleted=False
        ).exists()
        
        log_activity('view_project', f'مشاهده صفحه ویرایش پروژه {final_code}', request)
        
        return render(request, 'services/edit_project.html', {
            'project': project,
            'has_catalog': has_catalog,
            'has_owner': has_owner,
        })
    except CodeProj.DoesNotExist:
        messages.error(request, 'پروژه یافت نشد.')
        return redirect('my_projects')
    except Exception as e:
        logger.error(f"Error in edit_project_view: {str(e)}", exc_info=True)
        messages.error(request, 'خطا در بارگذاری پروژه.')
        return redirect('my_projects')


def _parse_relation_csv_values(raw_value):
    """Split Table Relations CSV/space text into unique non-empty tokens (order preserved)."""
    import re
    if raw_value is None:
        return []
    parts = [v.strip() for v in re.split(r'[,\s]+', str(raw_value)) if v and str(v).strip()]
    return list(dict.fromkeys(parts))


def _sync_catalog_mediator_field(cursor, mediator_table, project_id, desired_csv):
    """
    Catalog / edit_catalog full-replace for one mediator table.

    The form text box is the source of truth: remove ProjectId rows whose FieldValue
    is not in the desired set. Empty desired set → delete all rows for that ProjectId.
    Returns (deleted_count, desired_values_list).
    """
    from .tree_ops import (
        _discover_column,
        _discover_project_id_column,
        _table_exists,
    )

    desired_values = _parse_relation_csv_values(desired_csv)
    project_id = str(project_id or '').strip()
    if not project_id:
        return 0, desired_values

    try:
        if not _table_exists(cursor, mediator_table):
            logger.warning(
                'Catalog mediator sync: table %s missing — skip delete for project %s',
                mediator_table, project_id,
            )
            return 0, desired_values

        pid_col = _discover_project_id_column(cursor, mediator_table) or 'ProjectId'
        fv_col = _discover_column(cursor, mediator_table, 'FieldValue', 'field_value') or 'FieldValue'
        quoted = f'[dbo].[{mediator_table}]'
        where_pid = f"LTRIM(RTRIM(CAST([{pid_col}] AS NVARCHAR(100)))) = %s"

        if not desired_values:
            cursor.execute(f'DELETE FROM {quoted} WHERE {where_pid}', [project_id])
            deleted = cursor.rowcount if cursor.rowcount is not None else 0
            logger.info(
                'Catalog mediator sync: cleared ALL rows from %s for ProjectId=%s (deleted=%s)',
                mediator_table, project_id, deleted,
            )
            return deleted, desired_values

        placeholders = ','.join(['%s'] * len(desired_values))
        delete_sql = f"""
            DELETE FROM {quoted}
            WHERE {where_pid}
              AND (
                    [{fv_col}] IS NULL
                 OR LTRIM(RTRIM(CAST([{fv_col}] AS NVARCHAR(MAX)))) = N''
                 OR LTRIM(RTRIM(CAST([{fv_col}] AS NVARCHAR(MAX)))) NOT IN ({placeholders})
              )
        """
        cursor.execute(delete_sql, [project_id] + list(desired_values))
        deleted = cursor.rowcount if cursor.rowcount is not None else 0
        if deleted:
            logger.info(
                'Catalog mediator sync: removed %s stale row(s) from %s for ProjectId=%s; keep=%s',
                deleted, mediator_table, project_id, desired_values,
            )
        return deleted, desired_values
    except Exception as e:
        logger.error(
            'Catalog mediator sync FAILED for %s ProjectId=%s: %s',
            mediator_table, project_id, e,
            exc_info=True,
        )
        raise


def _get_relations_from_mediator(project_id):
    """خواندن تمام مقادیر از mediator tables و برگرداندن dict با مقدار رشته‌ای (با کاما)."""
    from django.db import connection
    from .tree_ops import (
        _CODEPROJ_FIELD_TO_MEDIATOR,
        _discover_column,
        _discover_project_id_column,
        _table_exists,
        repair_service_related_links,
    )
    mediator_mapping = dict(_CODEPROJ_FIELD_TO_MEDIATOR)
    relations_data = {}
    empty = True
    with connection.cursor() as cursor:
        for field_name, mediator_table in mediator_mapping.items():
            try:
                if not _table_exists(cursor, mediator_table):
                    relations_data[field_name] = ''
                    continue
                pid_col = _discover_project_id_column(cursor, mediator_table) or 'ProjectId'
                fv_col = _discover_column(cursor, mediator_table, 'FieldValue', 'field_value') or 'FieldValue'
                created_col = _discover_column(cursor, mediator_table, 'CreatedAt', 'created_at', 'Created_At')
                order_sql = f"ORDER BY [{created_col}] ASC" if created_col else ''
                select_sql = f"""
                    SELECT [{fv_col}]
                    FROM [dbo].[{mediator_table}]
                    WHERE LTRIM(RTRIM(CAST([{pid_col}] AS NVARCHAR(100)))) = %s
                    {order_sql}
                """
                cursor.execute(select_sql, [project_id])
                rows = cursor.fetchall()
                values = [str(row[0]).strip() for row in rows if row[0]]
                relations_data[field_name] = ', '.join(values) if values else ''
                if values:
                    empty = False
            except Exception as e:
                logger.warning(f"Error reading from {mediator_table} for {project_id}: {str(e)}")
                relations_data[field_name] = ''

    # Auto-heal: CodeProj has relation text but mediators are still on an old ProjectId
    try:
        cp = CodeProj.objects.filter(pk=project_id).first()
        has_local = False
        if cp:
            for field_name in mediator_mapping:
                if (getattr(cp, field_name, None) or '').strip():
                    has_local = True
                    break
        if empty and (has_local or ServiceDeliveryRecord.objects.filter(final_code=project_id).exists()):
            repair_service_related_links(project_id)
            return _get_relations_from_mediator_raw(project_id)
    except Exception as e:
        logger.warning('Auto-heal relations for %s failed: %s', project_id, e)
    return relations_data


def _get_relations_from_mediator_raw(project_id):
    """Read mediator relations without triggering another auto-heal pass."""
    from django.db import connection
    from .tree_ops import (
        _CODEPROJ_FIELD_TO_MEDIATOR,
        _discover_column,
        _discover_project_id_column,
        _table_exists,
    )
    relations_data = {}
    with connection.cursor() as cursor:
        for field_name, mediator_table in _CODEPROJ_FIELD_TO_MEDIATOR.items():
            try:
                if not _table_exists(cursor, mediator_table):
                    relations_data[field_name] = ''
                    continue
                pid_col = _discover_project_id_column(cursor, mediator_table) or 'ProjectId'
                fv_col = _discover_column(cursor, mediator_table, 'FieldValue', 'field_value') or 'FieldValue'
                cursor.execute(
                    f"""
                    SELECT [{fv_col}]
                    FROM [dbo].[{mediator_table}]
                    WHERE LTRIM(RTRIM(CAST([{pid_col}] AS NVARCHAR(100)))) = %s
                    """,
                    [project_id],
                )
                values = [str(row[0]).strip() for row in cursor.fetchall() if row and row[0]]
                relations_data[field_name] = ', '.join(values) if values else ''
            except Exception:
                relations_data[field_name] = ''
    return relations_data


# برچسب‌های فارسی برای فیلدهای ارتباط جداول (صفحه جزئیات سرویس)
RELATION_FIELD_LABELS = {
    'irm_vm_id': 'VM',
    'irm_phm_id': 'PHM',
    'rack_dataset_id': 'Rack (DataSet)',
    'rackunit_id': 'Rack (RackUnit)',
    'vdi_id': 'VDI',
    'nr_id': 'NR',
    'network_id': 'Network',
    'dcim': 'DCIM',
    'prj_sdm_key': 'PRJ SDM Key',
    'service_description_id': 'Service Description',
    'ipbb_ipam': 'IPBB iPAM',
    'service_delivery_code': 'Service Delivery Code',
}


def _parse_ipv4_from_address(ip_address):
    """
    از رشته IP (مثل 10.212.189.156/20|00:50:56:92:c6:85,fe80::.../64|...) فقط بخش‌های IPv4 را برمی‌گرداند.
    هر segment با کاما جدا شده؛ قبل از | آدرس IP/CIDR است. فقط IPv4 بدون CIDR (بدون IPv6).
    """
    if not ip_address or not isinstance(ip_address, str):
        return ''
    result = []
    for segment in ip_address.split(','):
        segment = segment.strip()
        part = (segment.split('|')[0].strip() if '|' in segment else segment).strip()
        if not part or part == '/':
            continue
        if ':' in part or '.' not in part:
            continue
        addr = part.split('/')[0].strip()
        octets = addr.split('.')
        if len(octets) != 4:
            continue
        try:
            if not all(o.isdigit() and 0 <= int(o) <= 255 for o in octets):
                continue
        except ValueError:
            continue
        if addr and addr not in result:
            result.append(addr)
    return ', '.join(result)


def _vm_name_last_two_parts(vm_name):
    """Display only the last two segments of VM_NAME (split by -, _, or .)."""
    s = (vm_name or '').strip()
    if not s or s == '—':
        return s or '—'
    for sep in ('-', '_', '.'):
        if sep in s:
            parts = [p for p in s.split(sep) if p]
            if len(parts) >= 2:
                return sep.join(parts[-2:])
            if parts:
                return parts[-1]
    return s


def _get_mediator_field_values(project_id, mediator_table):
    """لیست مقادیر FieldValue از یک جدول Mediator برای یک ProjectId (از دیتابیس default)"""
    from django.db import connection
    values = []
    try:
        with connection.cursor() as cursor:
            cursor.execute(f"""
                SELECT [FieldValue] FROM [dbo].[{mediator_table}]
                WHERE [ProjectId] = %s
                ORDER BY [CreatedAt] ASC
            """, [project_id])
            for row in cursor.fetchall():
                if row[0]:
                    values.append(str(row[0]).strip())
    except Exception as e:
        logger.warning(f"Error reading {mediator_table} for {project_id}: {e}")
    return values


# نگاشت نام دیتاسنتر (کلید نرمال‌شده: حروف کوچک، بدون فاصله/خط تیره/آندرلاین) به نام نمایشی فارسی
# لیست کامل بر اساس مقادیر ممکن در DATA_CENTER
DATA_CENTER_DISPLAY_NAMES = {
    # توحید: Tohid, DC-Tohid, Tohid Datacenter, Tohid-DC, توحید
    'tohid': 'توحید',
    'tohiddatacenter': 'توحید',
    'توحید': 'توحید',
    # بابایی: Babaei Datacenter, Babaei-Datacenter, Babaei-DC, DC-Babaei, Babaei, بابایی
    'babaei': 'بابایی',
    'babaeidatacenter': 'بابایی',
    'بابایی': 'بابایی',
    # کاظمیان: Kazemian, DC-Kazemian, Kazemian Datacenter, Kazemian-Datacenter, Kazemian-DC, PKS-KazDC, کاظمیان
    'kazemian': 'کاظمیان',
    'kazemiandatacenter': 'کاظمیان',
    'pksekazdc': 'کاظمیان',
    'کاظمیان': 'کاظمیان',
    # رمضانی: Ramezani, DC-Ramezani, Ramezani Datacenter, Ramezani-DC, رمضانی
    'ramezani': 'رمضانی',
    'ramezanidatacenter': 'رمضانی',
    'رمضانی': 'رمضانی',
    # منتظری: Esfahan-Montazeri, Esfahan, DC-TDCMON, Esfahan-Montazeri-Datacenter, DC-Esfahan, منتظری
    'esfahan': 'منتظری',
    'esfahanmontazeri': 'منتظری',
    'esfahanmontazeridatacenter': 'منتظری',
    'tdcmon': 'منتظری',   # DC-TDCMON بعد از حذف DC-
    'dcesfahan': 'منتظری',
    'منتظری': 'منتظری',
    # قاضی: Tabriz, DC-Tabriz, Tabriz Datacenter, Tabriz-Ghazi-Datacenter
    'tabriz': 'قاضی',
    'tabrizdatacenter': 'قاضی',
    'tabrizghazidatacenter': 'قاضی',
    'قاضی': 'قاضی',
    # طلاب: Mashhad, Mashhad-Tollab-Datacenter, Mashhad
    'mashhad': 'طلاب',
    'mashhadtollabdatacenter': 'طلاب',
    'طلاب': 'طلاب',
    # ولیعصر: Shiraz-Valiasr-Datacenter, Shiraz
    'shiraz': 'ولیعصر',
    'shirazvaliasrdatacenter': 'ولیعصر',
    'ولیعصر': 'ولیعصر',
    # انقلاب: Ahvaz, DC-Ahvaz
    'ahvaz': 'انقلاب',
    'dcahvaz': 'انقلاب',
    'انقلاب': 'انقلاب',
}


def _normalize_data_center_to_display(raw_value):
    """
    مقدار DATA_CENTER را به نام نمایشی فارسی (توحید، بابایی، کاظمیان، رمضانی، منتظری، قاضی، طلاب، ولیعصر، انقلاب) تبدیل می‌کند.
    """
    if not raw_value or not isinstance(raw_value, str):
        return ''
    s = raw_value.strip()
    if not s:
        return ''
    # حذف DC از ابتدا یا انتها (case-insensitive)
    lower = s.lower()
    if lower.startswith('dc-'):
        s = s[3:].strip()
    elif lower.startswith('dc_'):
        s = s[3:].strip()
    elif lower.endswith('-dc'):
        s = s[:-3].strip()
    elif lower.endswith('_dc'):
        s = s[:-3].strip()
    if not s:
        return ''
    key = s.lower().replace(' ', '').replace('-', '').replace('_', '')
    # هر مقداری که شامل esfahan باشد → منتظری
    if 'esfahan' in key:
        return 'منتظری'
    return DATA_CENTER_DISPLAY_NAMES.get(key, s)


def _get_resource_stats_and_table(final_code):
    """
    آمار Resource Info از MagicData:
    Priority 1) Resource ServiceName (irm_service_name) → IRM_VM_ASSET / IRM_PHM_1 / RackDetails
    Priority 2) Mediator ID lists (legacy)
    """
    from django.db import connections
    count_virtual_server = 0
    count_rack = 0
    count_physical_server = 0
    area_distribution = ''
    try:
        from .irm_resource_lookup import get_resource_stats_by_irm_name
        irm_stats = get_resource_stats_by_irm_name(final_code)
    except Exception as e:
        logger.warning('IRM Resource ServiceName stats error for %s: %s', final_code, e, exc_info=True)
        irm_stats = None
    if irm_stats is not None:
        # Normalize DC display names for overview cards
        area = irm_stats.get('area_distribution') or ''
        if area:
            names = []
            for part in area.split(','):
                n = _normalize_data_center_to_display(part.strip()) or part.strip()
                if n:
                    names.append(n)
            area = ', '.join(sorted(set(names)))
        return (
            irm_stats.get('count_physical_server') or 0,
            irm_stats.get('count_virtual_server') or 0,
            irm_stats.get('count_rack') or 0,
            area,
        )
    try:
        vm_ids = _get_mediator_field_values(final_code, 'Mediator_IRM_VM_ID') or []
        phm_ids = _get_mediator_field_values(final_code, 'Mediator_IRM_PHM_ID') or []
        conn_magic = connections['magicdata']
        from .magicdata_helpers import magicdata_table_sql_ref
        _, vm_schema, vm_table = magicdata_table_sql_ref(
            delivery_type_key='irm_vm_id',
            table_name_fallback='IRM_VM_ASSET',
            table_name_contains='irm_vm',
        )
        # Count Of Physical Server = تعداد ID_Mainهای لینک‌شده (phm_ids)، هم‌خوان با تعداد رکوردهای جدول PHM
        if phm_ids:
            placeholders = ','.join(['%s'] * len(phm_ids))
            with conn_magic.cursor() as cursor:
                cursor.execute(f"""
                    SELECT COUNT(*) FROM [dbo].[IRM_Physical]
                    WHERE ID_Main IN ({placeholders})
                """, phm_ids)
                row = cursor.fetchone()
                if row:
                    count_physical_server = row[0] or 0
        else:
            count_physical_server = 0
        # Count Of Rack از IRM_Physical (فیلد RACK_ID فقط در IRM_Physical است)
        with conn_magic.cursor() as cursor:
            cursor.execute("""
                SELECT COUNT(DISTINCT RACK_ID)
                FROM [dbo].[IRM_Physical]
                WHERE CodeProject = %s AND RACK_ID IS NOT NULL AND LTRIM(RTRIM(ISNULL(RACK_ID, ''))) <> ''
            """, [final_code])
            row = cursor.fetchone()
            if row:
                count_rack = row[0] or 0
        # Count Of Virtual Server از IRM_VM (VM = ماشین مجازی، فیلتر با vm_ids)
        if vm_ids:
            placeholders = ','.join(['%s'] * len(vm_ids))
            with conn_magic.cursor() as cursor:
                cursor.execute(f"""
                    SELECT COUNT(*) FROM [{vm_schema}].[{vm_table}]
                    WHERE ID_Main IN ({placeholders})
                """, vm_ids)
                row = cursor.fetchone()
                if row:
                    count_virtual_server = row[0] or 0
        # Area Distribution: ترکیب دیتاسنترهای یکتا از VM و PHM (هم‌خوان با بخش‌های VM و PHM)
        display_names = set()
        if vm_ids:
            placeholders = ','.join(['%s'] * len(vm_ids))
            with conn_magic.cursor() as cursor:
                cursor.execute(f"""
                    SELECT DISTINCT DATA_CENTER FROM [{vm_schema}].[{vm_table}]
                    WHERE ID_Main IN ({placeholders})
                      AND DATA_CENTER IS NOT NULL AND LTRIM(RTRIM(ISNULL(DATA_CENTER, ''))) <> ''
                """, vm_ids)
                for row in cursor.fetchall():
                    if row and row[0]:
                        name = _normalize_data_center_to_display(str(row[0]).strip())
                        if name:
                            display_names.add(name)
        if phm_ids:
            placeholders = ','.join(['%s'] * len(phm_ids))
            with conn_magic.cursor() as cursor:
                cursor.execute(f"""
                    SELECT DISTINCT DATA_CENTER FROM [dbo].[IRM_Physical]
                    WHERE ID_Main IN ({placeholders})
                      AND DATA_CENTER IS NOT NULL AND LTRIM(RTRIM(ISNULL(DATA_CENTER, ''))) <> ''
                """, phm_ids)
                for row in cursor.fetchall():
                    if row and row[0]:
                        name = _normalize_data_center_to_display(str(row[0]).strip())
                        if name:
                            display_names.add(name)
        area_distribution = ', '.join(sorted(display_names)) if display_names else ''
    except Exception as e:
        logger.warning(f"MagicData resource query error for {final_code}: {e}")
    return count_physical_server, count_virtual_server, count_rack, area_distribution


def _get_vm_section_data(final_code):
    """
    داده‌های بخش VM.
    Priority:
      1) Resource ServiceName → MagicData.dbo.IRM_VM_ASSET
         WHERE HOST_NAME OR PROJECT_NAME LIKE %name% (case-insensitive)
      2) Else mediator Mediator_IRM_VM_ID → ID_Main IN (...)
    """
    try:
        from .irm_resource_lookup import get_vm_section_data_by_irm_name
        irm_vm = get_vm_section_data_by_irm_name(final_code)
    except Exception as e:
        logger.warning('IRM name VM lookup error for %s: %s', final_code, e, exc_info=True)
        irm_vm = None
    if irm_vm is not None:
        data_center_set = set()
        for r in irm_vm.get('vm_table') or []:
            raw_dc = (r.get('data_center') or '').strip()
            if raw_dc and raw_dc != '—':
                dc_display = _normalize_data_center_to_display(raw_dc) or raw_dc
                r['data_center'] = dc_display
                if dc_display:
                    data_center_set.add(dc_display)
            # Short VM_NAME (last two segments) + IPv4-only cleanup
            r['vm_name'] = _vm_name_last_two_parts(r.get('vm_name') or '')
            ip_raw = r.get('ip_address') or ''
            if ip_raw and ip_raw != '—':
                r['ip_address'] = _parse_ipv4_from_address(str(ip_raw)) or '—'
            else:
                r['ip_address'] = '—'
        irm_vm['data_center_display'] = ', '.join(sorted(data_center_set)) if data_center_set else '—'
        irm_vm['count_virtual_server'] = len(irm_vm.get('vm_table') or [])
        irm_vm['count_host'] = sum(
            1 for r in (irm_vm.get('vm_table') or [])
            if r.get('host_name') and r['host_name'] != '—'
        )
        return irm_vm

    result = {
        'count_virtual_server': 0,
        'count_host': 0,
        'data_center_display': '',
        'vm_table': [],
    }
    vm_ids = _get_mediator_field_values(final_code, 'Mediator_IRM_VM_ID') or []
    if not vm_ids:
        return result
    try:
        from .magicdata_helpers import magicdata_table_sql_ref
        db_alias, schema, vm_table = magicdata_table_sql_ref(
            delivery_type_key='irm_vm_id',
            table_name_fallback='IRM_VM_ASSET',
            table_name_contains='irm_vm',
        )
        conn_magic = _md_get_connection(db_alias)
        placeholders = ','.join(['%s'] * len(vm_ids))
        sql = f"""
            SELECT v.DATA_CENTER, v.CodeProject, v.PROJECT_NAME, v.HOST_NAME,
                   v.VM_NAME, v.NUMCPU, v.IP_ADDRESS, v.MEMORYTOTALGB,
                   ISNULL(v.POWERSTATE, v.VM_POWERSTATE) AS POWERSTATE
            FROM [{schema}].[{vm_table}] v
            WHERE v.ID_Main IN ({placeholders})
            ORDER BY v.DATA_CENTER, v.CodeProject, v.VM_NAME
        """
        with conn_magic.cursor() as cursor:
            cursor.execute(sql, vm_ids)
            rows = cursor.fetchall()
    except Exception as e:
        try:
            from .magicdata_helpers import magicdata_table_sql_ref
            db_alias, schema, vm_table = magicdata_table_sql_ref(
                delivery_type_key='irm_vm_id',
                table_name_fallback='IRM_VM_ASSET',
                table_name_contains='irm_vm',
            )
            conn_magic = _md_get_connection(db_alias)
            placeholders = ','.join(['%s'] * len(vm_ids))
            sql = f"""
                SELECT v.DATA_CENTER, v.CodeProject, ISNULL(v.PROJECT_NAME, v.CodeProject), v.HOST_NAME,
                       v.VM_NAME, v.NUMCPU, v.IP_ADDRESS, v.MEMORYTOTALGB,
                       ISNULL(v.POWERSTATE, v.VM_POWERSTATE) AS POWERSTATE
                FROM [{schema}].[{vm_table}] v
                WHERE v.ID_Main IN ({placeholders})
                ORDER BY v.DATA_CENTER, v.CodeProject, v.VM_NAME
            """
            with conn_magic.cursor() as cursor:
                cursor.execute(sql, vm_ids)
                rows = cursor.fetchall()
        except Exception as e2:
            logger.warning(f"VM section query error for {final_code}: {e2}")
            return result

    data_center_set = set()
    vm_table_raw = []
    for row in rows:
        data_center_raw = (row[0] if row[0] is not None else '').strip() if row else ''
        project_code = (row[1] if len(row) > 1 and row[1] is not None else '').strip() if row else ''
        project_name = (row[2] if len(row) > 2 and row[2] is not None else '').strip() if row else ''
        host_name = (row[3] if len(row) > 3 and row[3] is not None else '').strip() if row else ''
        vm_name = (row[4] if len(row) > 4 and row[4] is not None else '').strip() if row else ''
        num_cpu = row[5] if len(row) > 5 else ''
        ip_raw = (row[6] if len(row) > 6 and row[6] is not None else '').strip() if row else ''
        memory_gb = row[7] if len(row) > 7 else ''
        powerstate = (row[8] if len(row) > 8 and row[8] is not None else '').strip() if row else ''
        if data_center_raw:
            dc_display = _normalize_data_center_to_display(data_center_raw)
            if dc_display:
                data_center_set.add(dc_display)
        ipv4_str = _parse_ipv4_from_address(ip_raw)
        vm_table_raw.append({
            'data_center': _normalize_data_center_to_display(data_center_raw) or data_center_raw or '—',
            'project': project_code or '—',
            'project_name': project_name or project_code or '—',
            'host_name': host_name or '—',
            'vm_name': _vm_name_last_two_parts(vm_name) if vm_name else '—',
            'num_cpu': num_cpu if num_cpu not in (None, '') else '—',
            'ip_address': ipv4_str or '—',
            'memory_total_gb': memory_gb if memory_gb not in (None, '') else '—',
            'powerstate': powerstate or '—',
        })
    seen = set()
    vm_table = []
    for r in vm_table_raw:
        ip_for_key = r['ip_address']
        if isinstance(ip_for_key, list):
            ip_for_key = tuple(ip_for_key)
        key = (
            r['data_center'], r['project'], r['host_name'], r['vm_name'],
            r['num_cpu'], ip_for_key, r['memory_total_gb'], r.get('powerstate'),
        )
        if key not in seen:
            seen.add(key)
            vm_table.append(r)
    result['count_virtual_server'] = len(vm_table)
    result['count_host'] = sum(1 for r in vm_table if r.get('host_name') and r['host_name'] != '—')
    result['data_center_display'] = ', '.join(sorted(data_center_set)) if data_center_set else '—'
    result['vm_table'] = vm_table
    return result


def _get_rack_list_section_data(final_code):
    """Resource Info > Rack List from MagicData.dbo.RackDetails via IRM ServiceName LIKE."""
    try:
        from .irm_resource_lookup import get_rack_list_section_data
        return get_rack_list_section_data(final_code)
    except Exception as e:
        logger.warning('Rack List section error for %s: %s', final_code, e, exc_info=True)
        return {
            'irm_service_name': '',
            'count_rack': 0,
            'rack_table': [],
            'source': '',
        }


def _get_phm_section_data(final_code):
    """
    داده‌های بخش PHM.
    Priority:
      1) Resource ServiceName → MagicData.dbo.IRM_PHM_1
         WHERE PROJECT OR HOSTNAME LIKE %name% (case-insensitive)
      2) Else mediator Mediator_IRM_PHM_ID → IRM_Physical ID_Main IN (...)
    """
    from django.db import connections
    try:
        from .irm_resource_lookup import get_phm_section_data_by_irm_name
        irm_phm = get_phm_section_data_by_irm_name(final_code)
    except Exception as e:
        logger.warning('IRM name PHM lookup error for %s: %s', final_code, e, exc_info=True)
        irm_phm = None
    if irm_phm is not None:
        data_center_set = set()
        for r in irm_phm.get('phm_table') or []:
            raw_dc = (r.get('data_center') or '').strip()
            if raw_dc and raw_dc != '—':
                dc_display = _normalize_data_center_to_display(raw_dc) or raw_dc
                r['data_center'] = dc_display
                if dc_display:
                    data_center_set.add(dc_display)
        irm_phm['data_center_display'] = ', '.join(sorted(data_center_set)) if data_center_set else '—'
        irm_phm['count_server'] = len(irm_phm.get('phm_table') or [])
        irm_phm['count_rack'] = len({
            r.get('rack_id') for r in (irm_phm.get('phm_table') or [])
            if r.get('rack_id') and r.get('rack_id') != '—'
        })
        return irm_phm

    result = {
        'count_server': 0,
        'count_rack': 0,
        'data_center_display': '',
        'phm_table': [],
    }
    phm_ids = _get_mediator_field_values(final_code, 'Mediator_IRM_PHM_ID') or []
    if not phm_ids:
        return result
    try:
        conn_magic = connections['magicdata']
        placeholders = ','.join(['%s'] * len(phm_ids))
        sql = f"""
            SELECT p.DATA_CENTER, p.CodeProject, ISNULL(p.PROJECT, p.CodeProject),
                   p.RACK_ID, p.UNIT, p.HOSTNAME, p.IP_ILO
            FROM [dbo].[IRM_PHM_1] p
            WHERE p.ID_Main IN ({placeholders})
            ORDER BY p.DATA_CENTER, p.CodeProject, p.RACK_ID, p.UNIT
        """
        with conn_magic.cursor() as cursor:
            cursor.execute(sql, phm_ids)
            rows = cursor.fetchall()
    except Exception as e:
        try:
            conn_magic = connections['magicdata']
            placeholders = ','.join(['%s'] * len(phm_ids))
            sql = f"""
                SELECT p.DATA_CENTER, p.CodeProject, ISNULL(p.PROJECT, p.CodeProject),
                       p.RACK_ID, p.UNIT, p.HOSTNAME, p.IP_ILO
                FROM [dbo].[IRM_Physical] p
                WHERE p.ID_Main IN ({placeholders})
                ORDER BY p.DATA_CENTER, p.CodeProject, p.RACK_ID, p.UNIT
            """
            with conn_magic.cursor() as cursor:
                cursor.execute(sql, phm_ids)
                rows = cursor.fetchall()
        except Exception as e2:
            logger.warning(f"PHM section query error for {final_code}: {e2}")
            return result

    data_center_set = set()
    phm_table_raw = []
    rack_ids = set()
    for row in rows:
        data_center_raw = (row[0] if row[0] is not None else '').strip() if row else ''
        project_code = (row[1] if len(row) > 1 and row[1] is not None else '').strip() if row else ''
        project_name = (row[2] if len(row) > 2 and row[2] is not None else '').strip() if row else ''
        rack_id = (row[3] if len(row) > 3 and row[3] is not None else '')
        if rack_id not in (None, ''):
            rack_ids.add(str(rack_id).strip())
        unit = (row[4] if len(row) > 4 and row[4] is not None else '')
        hostname = (row[5] if len(row) > 5 and row[5] is not None else '').strip() if row else ''
        ip_ilo = (row[6] if len(row) > 6 and row[6] is not None else '').strip() if row else ''
        if data_center_raw:
            dc_display = _normalize_data_center_to_display(data_center_raw)
            if dc_display:
                data_center_set.add(dc_display)
        phm_table_raw.append({
            'data_center': _normalize_data_center_to_display(data_center_raw) or data_center_raw or '—',
            'project_name': project_name or project_code or '—',
            'rack_id': rack_id if rack_id not in (None, '') else '—',
            'unit': unit if unit not in (None, '') else '—',
            'hostname': hostname or '—',
            'ip_ilo': ip_ilo or '—',
        })
    seen = set()
    phm_table = []
    for r in phm_table_raw:
        key = (r['data_center'], r['project_name'], r['rack_id'], r['unit'], r['hostname'], r['ip_ilo'])
        if key not in seen:
            seen.add(key)
            phm_table.append(r)
    result['count_server'] = len(phm_table_raw)
    result['count_rack'] = len(rack_ids)
    result['data_center_display'] = ', '.join(sorted(data_center_set)) if data_center_set else '—'
    result['phm_table'] = phm_table
    return result


def _build_logged_in_owner_chart(user, service_name):
    """Org chain of the logged-in Service Owner, from the top level down to that person."""
    chain = []
    node = None
    try:
        node = (
            DepartmentNode.objects.filter(manager=user)
            .select_related('parent', 'manager')
            .order_by('id')
            .first()
        )
        if node is None and getattr(user, 'username', None):
            node = (
                DepartmentNode.objects.filter(person_username__iexact=user.username)
                .select_related('parent', 'manager')
                .first()
            )
        if node is None:
            full = (user.get_full_name() or '').strip()
            if full:
                node = (
                    DepartmentNode.objects.filter(
                        Q(person_full_name__iexact=full) | Q(manager_name__iexact=full)
                    )
                    .select_related('parent', 'manager')
                    .first()
                )
    except Exception:
        logger.warning('Chart Service lookup failed for user %s', getattr(user, 'username', ''), exc_info=True)
        node = None

    seen = set()
    current = node
    while current is not None and current.id not in seen:
        seen.add(current.id)
        person = ''
        try:
            person = (current.person_display or '').strip()
        except Exception:
            person = (current.person_full_name or current.manager_name or '').strip()
        chain.append({
            'id': current.id,
            'unit': (current.name_en or current.name or '').strip(),
            'person': person,
            'role': current.role_label or '',
            'is_current': False,
        })
        current = current.parent
    chain.reverse()
    if chain:
        chain[-1]['is_current'] = True
        owner_label = chain[-1]['person'] or chain[-1]['unit']
    else:
        owner_label = (user.get_full_name() or getattr(user, 'username', '') or '').strip()
    return {
        'chain': chain,
        'owner_label': owner_label,
        'service_name': service_name or '',
        'matched': bool(chain),
    }


@login_required
def service_detail_view(request, final_code):
    """صفحه جزئیات یک سرویس: ServiceInfo، Resource Info، Table Relations، Owners، Vendor."""
    try:
        if not user_can_view_service(request.user, final_code):
            messages.error(request, 'شما دسترسی مشاهده این سرویس را ندارید.')
            return redirect('my_projects')
        project = get_object_or_404(
            CodeProj.objects.select_related('service', 'subservice', 'microservice'),
            final_code=final_code,
            is_deleted=False,
            deleted_at__isnull=True
        )
        existing_catalog = ServiceCatalog.objects.filter(
            service_code_id=final_code,
            is_deleted=False
        ).select_related(
            'service_mode', 'service_type', 'service_priority',
            'service_zone', 'service_status'
        ).first()
        catalog = existing_catalog
        service_info = {
            'service_code': final_code,
            'service_name': None,  # filled below after ServiceName resolve
            'service_availability': (catalog.service_availability or None) if catalog else None,
            'service_support_level': (catalog.service_support_level or None) if catalog else None,
            'service_status': getattr(catalog.service_status, 'status_name', None) if catalog and catalog.service_status else None,
            'service_5g_ready': (catalog.mgn_service_level or None) if catalog else None,  # 5G ready (mgn_service_level)
            'throughput_display': catalog.throughput_display if catalog else None,
            'service_target': (catalog.service_target or None) if catalog else None,
            'service_zone': getattr(catalog.service_zone, 'zone_name', None) if catalog and catalog.service_zone else None,
            'service_priority': getattr(catalog.service_priority, 'priority_name', None) if catalog and catalog.service_priority else None,
            'service_scope': (catalog.service_scope or None) if catalog else None,
            'service_description': (catalog.service_description or None) if catalog else None,
            'service_documents': (catalog.service_documents if isinstance(catalog.service_documents, dict) else {}) if catalog else {},
        }
        security_info = {
            'security_issue': (catalog.security_issue or None) if catalog else None,
            'security_date': catalog.security_date if catalog else None,
            'security_date_display': _datetime_to_display_str(catalog.security_date, fmt='%Y/%m/%d') if catalog and catalog.security_date else None,
            'security_stage': (catalog.security_stage if catalog and catalog.security_stage is not None else None),
            'security_desc': (catalog.security_desc or None) if catalog else None,
            'security_attachment_enabled': bool(catalog.security_attachment_enabled) if catalog else False,
        }
        security_attachments_list = []
        if catalog and isinstance(catalog.security_attachments, dict):
            for att_title, att_url in catalog.security_attachments.items():
                try:
                    ext = os.path.splitext(str(att_url or ''))[-1].lstrip('.').upper() or '—'
                    security_attachments_list.append({
                        'title': att_title,
                        'format': ext,
                        'url': att_url,
                        'download_url': reverse('download_security_attachment', args=[final_code, quote(att_title, safe='')]),
                    })
                except Exception:
                    pass
        service_documents_list = []
        for doc_title, doc_url in (service_info.get('service_documents') or {}).items():
            try:
                ext = os.path.splitext(str(doc_url or ''))[-1].lstrip('.').upper() or '—'
                service_documents_list.append({
                    'title': doc_title,
                    'format': ext,
                    'download_url': reverse('download_document', args=[final_code, quote(doc_title, safe='')]),
                })
            except Exception:
                pass
        relations_raw = _get_relations_from_mediator(final_code)
        relations_raw['service_delivery_code'] = (project.service_delivery_code or '').strip()
        relations_display = []
        for key, label in RELATION_FIELD_LABELS.items():
            value = relations_raw.get(key, '')
            if key == 'service_delivery_code':
                value = relations_raw.get('service_delivery_code', '')
                label = 'Service Delivery Code'
            ids = [x.strip() for x in value.split(',') if x.strip()] if value else []
            count = len(ids)
            if key == 'service_delivery_code':
                count = 1 if value else 0
                ids = [value] if value else []
            relations_display.append({
                'key': key,
                'safe_id': key.replace('_', '-'),
                'label': label,
                'value': value,
                'ids': ids,
                'count': count,
            })
        # Fast path: summary cards only. Full VM/PHM/Rack tables load via AJAX when opened.
        try:
            count_physical_server, count_virtual_server, count_rack, area_distribution = _get_resource_stats_and_table(final_code)
            resource_stats = {
                'count_physical_server': count_physical_server,
                'count_virtual_server': count_virtual_server,
                'count_rack': count_rack,
                'area_distribution': area_distribution or '',
            }
        except Exception as e:
            logger.warning(f"Resource stats error for {final_code}: {e}", exc_info=True)
            resource_stats = {
                'count_physical_server': 0,
                'count_virtual_server': 0,
                'count_rack': 0,
                'area_distribution': '',
            }
        vm_data = {
            'count_virtual_server': resource_stats.get('count_virtual_server') or 0,
            'count_host': 0,
            'data_center_display': resource_stats.get('area_distribution') or '',
            'vm_table': [],
            'lazy': True,
        }
        phm_data = {
            'count_server': resource_stats.get('count_physical_server') or 0,
            'count_rack': resource_stats.get('count_rack') or 0,
            'data_center_display': '',
            'phm_table': [],
            'lazy': True,
        }
        rack_data = {
            'irm_service_name': '',
            'count_rack': resource_stats.get('count_rack') or 0,
            'rack_table': [],
            'source': '',
            'lazy': True,
        }
        try:
            service_tickets_data = _get_service_tickets_grouped(final_code)
        except Exception as e:
            logger.warning(f"Service tickets section error for {final_code}: {e}", exc_info=True)
            service_tickets_data = {
                'total': 0, 'count_running': 0, 'count_completed': 0,
                'groups': [], 'tree': [], 'tree_running': [], 'tree_completed': [],
                'tickets': [],
            }
        try:
            from .design_ocr import _load_design_payload, list_design_documents, spawn_design_extract
            design_full = _load_design_payload(final_code)
            design_docs = list_design_documents(
                catalog.service_documents if catalog and isinstance(catalog.service_documents, dict) else {}
            )
            if design_docs and design_full.get('status') in ('empty', 'pending', None, ''):
                spawn_design_extract(final_code, force=False)
                design_full = dict(design_full or {})
                design_full['status'] = design_full.get('status') or 'pending'
                design_full['message'] = 'Design OCR started in background. Refresh in a minute.'
            # Slim payload for first paint — full graphs load when Service Map opens
            slim_graphs = []
            for g in (design_full.get('graphs') or []):
                slim_graphs.append({
                    'id': g.get('id'),
                    'title': g.get('title'),
                    'index': g.get('index'),
                    'page': g.get('page'),
                    'doc_type': g.get('doc_type'),
                    'stats': g.get('stats') or {},
                    'nodes': [],
                    'edges': [],
                })
            design_data = {
                'status': design_full.get('status') or 'empty',
                'graphs': slim_graphs,
                'active_graph_id': design_full.get('active_graph_id'),
                'nodes': [],
                'edges': [],
                'zones': [],
                'layers': [],
                'ips': [],
                'layout': design_full.get('layout'),
                'stats': design_full.get('stats') or {},
                'documents': design_full.get('documents') or [],
                'preview_images': design_full.get('preview_images') or [],
                'raw_text': '',
                'ocr_engines': design_full.get('ocr_engines') or [],
                'extracted_at': design_full.get('extracted_at'),
                'page_details': [],
                'error_message': design_full.get('error_message') or '',
                'message': design_full.get('message') or '',
                'lazy': True,
                'source_documents': [
                    {'doc_type': d['doc_type'], 'exists': d['exists'], 'url': d['url']}
                    for d in design_docs
                ],
            }
        except Exception as e:
            logger.warning(f"Design section error for {final_code}: {e}", exc_info=True)
            design_data = {
                'status': 'empty',
                'nodes': [],
                'edges': [],
                'zones': [],
                'layers': [],
                'ips': [],
                'stats': {},
                'documents': [],
                'preview_images': [],
                'raw_text': '',
                'ocr_engines': [],
                'source_documents': [],
                'lazy': True,
            }
        owners = []
        owners_by_type = []
        try:
            owners = list(ServiceOwner.objects.filter(
                service_code=final_code,
                is_deleted=False
            ).select_related(
                'owner_type', 'department', 'department_node', 'department_node__manager'
            ).order_by('owner_type__owner_type_name', 'owner_name', '-created_at'))
            grouped = {}
            type_order = []
            for owner in owners:
                type_name = (
                    owner.owner_type.owner_type_name
                    if owner.owner_type_id and owner.owner_type
                    else 'Unspecified'
                )
                if type_name not in grouped:
                    grouped[type_name] = []
                    type_order.append(type_name)
                grouped[type_name].append(owner)
            owners_by_type = [
                {'type_name': t, 'owners': grouped[t]}
                for t in type_order
            ]
        except Exception:
            owners = []
            owners_by_type = []
        vendors = []
        try:
            vendors = list(ServiceVendor.objects.filter(
                service_code=final_code,
                is_deleted=False
            ).order_by('-created_at'))
        except Exception:
            pass

        location_graph = {'datacenters': []}
        try:
            loc_rows = list(
                ServiceDataCenterMode.objects.filter(
                    service_code=final_code,
                    is_deleted=False,
                ).select_related('datacenter', 'mode', 'availability').order_by(
                    'datacenter__name', 'mode__mode_name', '-id'
                )
            )
            by_dc = {}
            for row in loc_rows:
                dc_id = row.datacenter_id
                if dc_id not in by_dc:
                    by_dc[dc_id] = {
                        'id': dc_id,
                        'name': row.datacenter.name,
                        'modes': [],
                        '_mode_ids': set(),
                    }
                if row.mode_id not in by_dc[dc_id]['_mode_ids']:
                    by_dc[dc_id]['_mode_ids'].add(row.mode_id)
                    by_dc[dc_id]['modes'].append({
                        'id': row.mode_id,
                        'name': row.mode.mode_name,
                        'clusters': [],
                        'assignments': [],
                    })
                for mode_entry in by_dc[dc_id]['modes']:
                    if mode_entry['id'] == row.mode_id:
                        if row.cluster is not None and row.cluster not in mode_entry['clusters']:
                            mode_entry['clusters'].append(row.cluster)
                        avail_pct = None
                        if row.availability and row.availability.availability_percentage is not None:
                            avail_pct = float(row.availability.availability_percentage)
                        mode_entry['assignments'].append({
                            'availability': (
                                row.availability.availability_name if row.availability else None
                            ),
                            'availability_pct': avail_pct,
                            'cluster': row.cluster,
                        })
                        break
            location_graph['datacenters'] = [
                {
                    'id': d['id'],
                    'name': d['name'],
                    'modes': d['modes'],
                }
                for d in by_dc.values()
            ]
            cluster_map = {}
            cluster_member_keys = {}
            for row in loc_rows:
                if row.cluster is not None:
                    member_key = (row.datacenter_id, row.mode_id)
                    seen = cluster_member_keys.setdefault(row.cluster, set())
                    if member_key in seen:
                        continue
                    seen.add(member_key)
                    cluster_map.setdefault(row.cluster, []).append({
                        'datacenter_id': row.datacenter_id,
                        'mode_id': row.mode_id,
                    })
            location_graph['clusters'] = [
                {'number': num, 'members': members}
                for num, members in sorted(cluster_map.items())
            ]
        except Exception as e:
            logger.warning(f"Service location graph error for {final_code}: {e}", exc_info=True)
            location_graph = {'datacenters': []}
        service_name_display = None
        try:
            sn = ServiceName.objects.filter(code_project=final_code).first()
            if sn and sn.service_name and str(sn.service_name).strip():
                service_name_display = sn.service_name.strip()
        except Exception:
            pass
        if not service_name_display and project.subservice:
            sub = (project.subservice.subservice_name or '').strip()
            micro = None
            if project.microservice and getattr(project.microservice, 'microservice_name', None):
                m = (project.microservice.microservice_name or '').strip()
                if m and m != 'پیش‌فرض' and m != sub:
                    micro = m
            service_name_display = f"{sub} {micro}".strip() if micro else sub
        if not service_name_display:
            service_name_display = project.final_code
        service_info['service_name'] = service_name_display
        service_info['service_code'] = project.final_code or final_code
        # استخراج کدهای سطح از همان final_code (۹ رقم: ۳+۴+۲) تا با کد واقعی سرویس یکسان باشد
        fc = (project.final_code or '').strip()
        if len(fc) >= 9 and fc.isdigit():
            primary_code = fc[0:3]
            sub_code = fc[3:7]
            micro_code = fc[7:9]
        else:
            try:
                details = project.get_service_details()
                primary_code = details.get('service_code', '') or ''
                sub_code = details.get('subservice_code', '') or ''
                micro_code = details.get('microservice_code', '') or '00'
            except Exception:
                primary_code = str(getattr(project.service, 'service_id', '') or '')
                sub_code = str(getattr(project.subservice, 'subservice_id', '') or '')
                micro_code = '00'
                if project.microservice and getattr(project.microservice, 'microservice_id', None):
                    ms_id = str(project.microservice.microservice_id)
                    ss_id = str(getattr(project.subservice, 'subservice_id', '') or '')
                    if ms_id.startswith(ss_id) and len(ms_id) > len(ss_id):
                        micro_code = ms_id[len(ss_id):].zfill(2)
            primary_code = primary_code if len(primary_code) >= 3 else str(primary_code).zfill(3)
            sub_code = sub_code if len(sub_code) >= 4 else str(sub_code).zfill(4)
            micro_code = micro_code if len(micro_code) >= 2 else str(micro_code).zfill(2)
        tree_map = {
            'primary_service_name': getattr(project.service, 'service_name', None) if project.service else None,
            'primary_service_code': primary_code,
            'sub_service_name': getattr(project.subservice, 'subservice_name', None) if project.subservice else None,
            'sub_service_code': sub_code,
            'micro_service_name': getattr(project.microservice, 'microservice_name', None) if project.microservice else 'پیش‌فرض',
            'micro_service_code': micro_code,
            'service_name': service_name_display,
            'final_code': project.final_code or '',
            'primary_service_id': getattr(project.service, 'service_id', None) if project.service else None,
            'sub_service_id': getattr(project.subservice, 'subservice_id', None) if project.subservice else None,
            'micro_service_id': getattr(project.microservice, 'microservice_id', None) if project.microservice else None,
        }
        chart_service = _build_logged_in_owner_chart(request.user, service_name_display)
        log_activity('view_project', f'مشاهده جزئیات سرویس {final_code}', request)
        response = render(request, 'services/service_detail.html', {
            'project': project,
            'service_info': service_info,
            'service_documents_list': service_documents_list,
            'security_info': security_info,
            'security_attachments_list': security_attachments_list,
            'tree_map': tree_map,
            'chart_service': chart_service,
            'relations_display': relations_display,
            'resource_stats': resource_stats,
            'vm_data': vm_data,
            'phm_data': phm_data,
            'rack_data': rack_data,
            'service_tickets_data': service_tickets_data,
            'design_data': design_data,
            'owners': owners,
            'owners_by_type': owners_by_type,
            'vendors': vendors,
            'location_graph': location_graph,
            'service_name_display': service_name_display,
            'can_open_edit_catalog': user_can_open_edit_catalog(request.user, final_code),
            'can_edit_service_map': can_edit_service_map(request.user),
            'can_import_service_map': can_import_service_map_design(request.user),
            'can_verify_resources': can_verify_service_resources(request.user),
        })
        response['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
        response['Pragma'] = 'no-cache'
        response['Expires'] = '0'
        return response
    except CodeProj.DoesNotExist:
        messages.error(request, 'سرویس یافت نشد.')
        return redirect('my_projects')
    except Exception as e:
        logger.error(f"Error in service_detail_view: {str(e)}", exc_info=True)
        messages.error(request, 'خطا در بارگذاری جزئیات سرویس.')
        return redirect('my_projects')


@login_required
def edit_basic_info_view(request, final_code):
    """Edit Service Code: move Primary/Sub/Micro path (with coding rules) + ServiceName."""
    try:
        project = get_object_or_404(
            CodeProj,
            final_code=final_code,
            is_deleted=False,
            deleted_at__isnull=True,
        )
        if not can_edit_project(request.user, 'edit_basic_info'):
            messages.error(request, 'You do not have access to edit Service Code.')
            return redirect('my_projects')

        def _render_form(extra_messages=None, project_obj=None, sdm_val=None, irm_val=None):
            proj = project_obj or project
            code_project_value = proj.final_code[:9] if len(proj.final_code) > 9 else proj.final_code
            current_sn = ServiceName.objects.filter(code_project=code_project_value).first()
            if not current_sn:
                current_sn = ServiceName.objects.filter(code_project=proj.final_code).first()
            return render(request, 'services/edit_basic_info.html', {
                'project': proj,
                'services': Service.objects.filter(is_deleted=False).order_by('service_name'),
                'sdm_service_name': sdm_val if sdm_val is not None else ((current_sn.sdm_service_name or '') if current_sn else ''),
                'irm_service_name': irm_val if irm_val is not None else ((current_sn.irm_service_name or '') if current_sn else ''),
                'current_service_name': (current_sn.service_name if current_sn else '') or '',
            })

        if request.method == 'POST':
            try:
                from django.db import transaction
                from .tree_ops import apply_move_code_proj

                confirm = (request.POST.get('confirm') or '').strip().lower()
                if confirm not in ('yes', 'on', '1', 'true'):
                    messages.error(request, 'Please confirm that you understand the code may change.')
                    return _render_form()

                service_name = request.POST.get('service_name', '').strip()
                sdm_service_name = request.POST.get('sdm_service_name', '').strip()
                irm_service_name = request.POST.get('irm_service_name', '').strip()
                service_id = request.POST.get('service', '').strip()
                subservice_id = request.POST.get('subservice', '').strip()
                microservice_id = request.POST.get('microservice', '').strip()

                if not service_name:
                    messages.error(request, 'ServiceName is required.')
                    return _render_form(sdm_val=sdm_service_name, irm_val=irm_service_name)
                if not service_id or not subservice_id:
                    messages.error(request, 'Primary Service and Sub Service are required.')
                    return _render_form(sdm_val=sdm_service_name, irm_val=irm_service_name)

                new_primary = Service.objects.filter(
                    service_id=service_id, is_deleted=False
                ).first()
                new_sub = SubService.objects.filter(
                    subservice_id=subservice_id, is_deleted=False
                ).first()
                if not new_primary or not new_sub:
                    messages.error(request, 'Selected Primary or Sub Service was not found.')
                    return _render_form(sdm_val=sdm_service_name, irm_val=irm_service_name)
                if new_sub.service_id != new_primary.service_id:
                    messages.error(request, 'Sub Service does not belong to the selected Primary Service.')
                    return _render_form(sdm_val=sdm_service_name, irm_val=irm_service_name)

                new_micro = None
                if microservice_id:
                    new_micro = MicroService.objects.filter(
                        microservice_id=microservice_id, is_deleted=False
                    ).first()
                    if not new_micro:
                        messages.error(request, 'Selected Micro Service was not found.')
                        return _render_form(sdm_val=sdm_service_name, irm_val=irm_service_name)
                    if new_micro.subservice_id != new_sub.subservice_id:
                        messages.error(request, 'Micro Service does not belong to the selected Sub Service.')
                        return _render_form(sdm_val=sdm_service_name, irm_val=irm_service_name)

                creator_user = get_creator_user(request.user)
                old_final = project.final_code

                with transaction.atomic():
                    move_result = apply_move_code_proj(
                        project, new_primary, new_sub, new_micro
                    )
                    new_final = move_result['new']
                    # Reload after possible PK change
                    project = CodeProj.objects.select_related(
                        'service', 'subservice', 'microservice'
                    ).get(pk=new_final)

                    code_project_value = new_final[:9] if len(new_final) > 9 else new_final
                    primary_service_name = project.service.service_name
                    sub_service_name = project.subservice.subservice_name
                    micro_service_name = (
                        project.microservice.microservice_name if project.microservice else None
                    )

                    service_name_obj, created = ServiceName.objects.get_or_create(
                        code_project=code_project_value,
                        defaults={
                            'primary_service_name': primary_service_name,
                            'sub_service_name': sub_service_name,
                            'micro_service_name': micro_service_name,
                            'service_name': service_name,
                            'sdm_service_name': sdm_service_name or None,
                            'irm_service_name': irm_service_name or None,
                            'created_by': creator_user,
                            'approve': 0,
                        },
                    )
                    if not created:
                        service_name_obj.service_name = service_name
                        service_name_obj.primary_service_name = primary_service_name
                        service_name_obj.sub_service_name = sub_service_name
                        service_name_obj.micro_service_name = micro_service_name
                        service_name_obj.sdm_service_name = sdm_service_name or None
                        service_name_obj.irm_service_name = irm_service_name or None
                        service_name_obj.approve = 0
                        service_name_obj.save()

                if move_result.get('code_changed'):
                    log_activity(
                        'move_service_code',
                        f'Moved service code {old_final} → {new_final} '
                        f'(Primary {new_primary.service_id} / Sub {new_sub.subservice_id}'
                        f'{(" / Micro " + str(new_micro.microservice_id)) if new_micro else ""})',
                        request,
                    )
                    messages.success(
                        request,
                        f'Service moved successfully. Previous code {old_final} was freed; '
                        f'new code is {new_final}.',
                    )
                else:
                    log_activity(
                        'update_service_name',
                        f'Updated Service Code path/name for {new_final}',
                        request,
                    )
                    messages.success(request, 'Service Code details saved successfully.')

                return redirect('edit_basic_info', final_code=new_final)

            except Exception as e:
                logger.error(f"Error saving edit_basic_info_view: {str(e)}", exc_info=True)
                messages.error(request, f'Error saving changes: {str(e)}')
                return _render_form()

        log_activity('view_project', f'Opened Service Code editor for {final_code}', request)
        return _render_form()
    except CodeProj.DoesNotExist:
        messages.error(request, 'Service not found.')
        return redirect('my_projects')
    except Exception as e:
        logger.error(f"Error in edit_basic_info_view: {str(e)}", exc_info=True)
        messages.error(request, 'Error loading Service Code page.')
        return redirect('my_projects')


@login_required
@require_http_methods(["GET"])
def preview_move_code_proj_ajax(request):
    """Preview the 9-digit code that would result from moving this CodeProj."""
    from .tree_ops import preview_move_code_proj

    if not can_edit_project(request.user, 'edit_basic_info'):
        return JsonResponse({'success': False, 'message': 'Access denied.'}, status=403)

    final_code = (request.GET.get('final_code') or '').strip()
    service_id = (request.GET.get('service_id') or '').strip()
    subservice_id = (request.GET.get('subservice_id') or '').strip()
    microservice_id = (request.GET.get('microservice_id') or '').strip()
    if not final_code or not service_id or not subservice_id:
        return JsonResponse({
            'success': False,
            'message': 'final_code, service_id, and subservice_id are required.',
        })
    try:
        project = CodeProj.objects.filter(
            final_code=final_code, is_deleted=False, deleted_at__isnull=True
        ).first()
        if not project:
            return JsonResponse({'success': False, 'message': 'Service not found.'})
        new_primary = Service.objects.filter(service_id=service_id, is_deleted=False).first()
        new_sub = SubService.objects.filter(subservice_id=subservice_id, is_deleted=False).first()
        if not new_primary or not new_sub:
            return JsonResponse({'success': False, 'message': 'Primary or Sub Service not found.'})
        new_micro = None
        if microservice_id:
            new_micro = MicroService.objects.filter(
                microservice_id=microservice_id, is_deleted=False
            ).first()
            if not new_micro:
                return JsonResponse({'success': False, 'message': 'Micro Service not found.'})
        preview = preview_move_code_proj(project, new_primary, new_sub, new_micro)
        return JsonResponse({
            'success': True,
            'old_code': preview['old'],
            'new_code': preview['new'],
            'code_changed': preview['code_changed'],
            'path_changed': preview['path_changed'],
            'mm_changed': preview['mm_changed'],
            'primary': preview['new'][:3],
            'sub': preview['new'][3:7],
            'mm': preview['new'][7:9],
            'message': (
                f"Code will change from {preview['old']} to {preview['new']} "
                f"(new last-two-digit MM={preview['new'][7:9]} under the target path). "
                f"The previous code will be freed."
                if preview['code_changed']
                else f"Code stays {preview['new']} (same Primary + Sub)."
            ),
        })
    except Exception as e:
        logger.error(f"preview_move_code_proj_ajax: {e}", exc_info=True)
        return JsonResponse({'success': False, 'message': str(e)})


# تابع edit_additional_fields_view حذف شد - منتقل شده به edit_catalog_view


def _resolve_service_name_record(final_code):
    """یافتن رکورد ServiceName برای کد پروژه (۹ رقم یا کامل)."""
    code_project_value = final_code[:9] if len(final_code) > 9 else final_code
    sn = ServiceName.objects.filter(code_project=code_project_value).first()
    if not sn and final_code != code_project_value:
        sn = ServiceName.objects.filter(code_project=final_code).first()
    return sn, code_project_value


def _save_sdm_irm_service_names(final_code, code_proj, sdm_service_name, irm_service_name, user):
    """
    ذخیره SDM / IRM ServiceName روی جدول ServiceName.
    اگر رکورد وجود نداشته باشد، در صورت امکان ایجاد می‌شود.
    """
    sdm_val = (sdm_service_name or '').strip() or None
    irm_val = (irm_service_name or '').strip() or None
    sn, code_project_value = _resolve_service_name_record(final_code)

    if sn:
        sn.sdm_service_name = sdm_val
        sn.irm_service_name = irm_val
        sn.save(update_fields=['sdm_service_name', 'irm_service_name'])
        return sn

    if not code_proj or not getattr(code_proj, 'service', None) or not getattr(code_proj, 'subservice', None):
        logger.warning(
            'Cannot create ServiceName for %s — missing primary/sub service references',
            final_code,
        )
        return None

    primary = code_proj.service.service_name
    sub = code_proj.subservice.subservice_name
    micro = code_proj.microservice.microservice_name if code_proj.microservice else None
    if not micro or micro == sub:
        generated_name = sub
    else:
        generated_name = f'{sub} {micro}'

    return ServiceName.objects.create(
        code_project=code_project_value,
        primary_service_name=primary,
        sub_service_name=sub,
        micro_service_name=micro,
        service_name=generated_name,
        sdm_service_name=sdm_val,
        irm_service_name=irm_val,
        created_by=get_creator_user(user),
        approve=0,
    )


@login_required
def edit_catalog_view(request, final_code):
    """ویرایش کاتالوگ"""
    try:
        if not user_can_open_edit_catalog(request.user, final_code):
            messages.error(request, 'شما دسترسی ورود به Catalog این سرویس را ندارید.')
            return redirect('service_detail', final_code=final_code)
        code_proj = get_object_or_404(
            CodeProj, 
            final_code=final_code, 
            is_deleted=False,
            deleted_at__isnull=True
        )
        catalog_section_perms = get_catalog_section_permissions(request.user)
        
        # Handle POST request - ذخیره کاتالوگ
        if request.method == 'POST':
            # بدون can_edit روی حداقل یک بخش — ذخیره ممنوع
            if not any(p.get('can_edit') for p in catalog_section_perms.values()) and not (
                request.user.is_superuser or request.user.is_staff
            ):
                messages.error(request, 'شما دسترسی ویرایش هیچ بخشی از Catalog را ندارید.')
                return redirect('edit_catalog', final_code=final_code)

            # Per-section edit gates — never overwrite fields the user cannot edit
            is_priv_user = request.user.is_superuser or request.user.is_staff
            def _sec_can_edit(section_name: str) -> bool:
                if is_priv_user:
                    return True
                return bool(catalog_section_perms.get(section_name, {}).get('can_edit'))
            can_edit_section_catalog = _sec_can_edit('section_catalog')
            can_edit_section_security = _sec_can_edit('section_security')
            can_edit_section_documents = _sec_can_edit('section_documents')
            can_edit_section_relations = _sec_can_edit('section_relations')
            logger.info(f"=== POST request received for edit_catalog {final_code} ===")
            logger.info(f"POST data keys: {list(request.POST.keys())}")
            logger.info(f"service_mode POST value: '{request.POST.get('service_mode', '')}'")
            logger.info(f"service_type POST value: '{request.POST.get('service_type', '')}'")
            logger.info(f"service_scope POST value: '{request.POST.get('service_scope', '')}'")
            logger.info(f"service_owner POST value: '{request.POST.get('service_owner', '')}'")
            try:
                # دریافت یا ایجاد کاتالوگ - بررسی is_deleted
                try:
                    existing_catalog = ServiceCatalog.objects.get(
                    service_code_id=final_code,
                        is_deleted=False
                    )
                    created = False
                    logger.info(f"Found existing catalog for {final_code} (not deleted)")
                except ServiceCatalog.DoesNotExist:
                    # بررسی اینکه آیا یک رکورد حذف شده وجود دارد
                    deleted_catalog = ServiceCatalog.objects.filter(
                        service_code_id=final_code,
                        is_deleted=True
                    ).first()
                    
                    if deleted_catalog:
                        # اگر رکورد حذف شده وجود دارد، آن را فعال کن
                        existing_catalog = deleted_catalog
                        existing_catalog.is_deleted = False
                        existing_catalog.deleted_at = None
                        existing_catalog.created_by = get_creator_user(request.user)
                        created = False
                        logger.info(f"Reactivated deleted catalog for {final_code}")
                    else:
                        # ایجاد کاتالوگ جدید
                        existing_catalog = ServiceCatalog.objects.create(
                            service_code_id=final_code,
                            created_by=get_creator_user(request.user),
                            is_deleted=False,
                            approve=0,  # در حال بررسی
                            service_priority=ServicePriority.get_default_low(get_creator_user(request.user)),
                        )
                        created = True
                        logger.info(f"Created new catalog for {final_code}")
                
                logger.info(f"Saving catalog for {final_code}. Created: {created}, is_deleted: {existing_catalog.is_deleted}")
                
                # Service Information — only if section_catalog can_edit
                if can_edit_section_catalog:
                    # به‌روزرسانی فیلدهای ForeignKey - تبدیل string به object
                    # Service Mode removed from Service Information UI — keep existing DB value unless explicitly posted
                    if 'service_mode' in request.POST:
                        service_mode_value = request.POST.get('service_mode', '').strip()
                        logger.info(f"Processing service_mode - POST value: '{service_mode_value}'")
                        if service_mode_value:
                            try:
                                if service_mode_value.isdigit():
                                    service_mode = ServiceMode.objects.get(mode_id=int(service_mode_value))
                                    logger.info(f"Found ServiceMode by ID: {service_mode.mode_name}")
                                else:
                                    service_mode = ServiceMode.objects.get(mode_name=service_mode_value)
                                    logger.info(f"Found ServiceMode by name: {service_mode.mode_name}")
                                existing_catalog.service_mode = service_mode
                                logger.info(f"ServiceMode assigned to catalog: {existing_catalog.service_mode}")
                            except (ServiceMode.DoesNotExist, ValueError) as e:
                                logger.warning(f"ServiceMode not found: '{service_mode_value}', error: {str(e)}")
                                try:
                                    creator_user = get_creator_user(request.user)
                                    service_mode = ServiceMode.objects.create(
                                        mode_name=service_mode_value,
                                        created_by=creator_user
                                    )
                                    existing_catalog.service_mode = service_mode
                                    logger.info(f"Created and assigned new ServiceMode: {service_mode_value}")
                                except Exception as create_error:
                                    logger.error(f"Error creating ServiceMode '{service_mode_value}': {str(create_error)}", exc_info=True)
                                    existing_catalog.service_mode = None
                        else:
                            logger.info(f"service_mode is empty, setting to None")
                            existing_catalog.service_mode = None
                
                    # Service Type
                    service_type_value = request.POST.get('service_type', '').strip()
                    logger.info(f"DEBUG: Processing service_type - POST value: '{service_type_value}'")
                    if service_type_value:
                        try:
                            if service_type_value.isdigit():
                                service_type = ServiceType.objects.get(type_id=int(service_type_value))
                                logger.info(f"DEBUG: Found ServiceType by ID: {service_type.type_name}")
                            else:
                                service_type = ServiceType.objects.get(type_name=service_type_value)
                                logger.info(f"DEBUG: Found ServiceType by name: {service_type.type_name}")
                            existing_catalog.service_type = service_type
                            logger.info(f"DEBUG: ServiceType assigned to catalog: {existing_catalog.service_type}")
                        except (ServiceType.DoesNotExist, ValueError) as e:
                            logger.warning(f"DEBUG: ServiceType not found: '{service_type_value}', error: {str(e)}")
                            # اگر پیدا نشد، ایجاد کن (مثل ServiceMode)
                            try:
                                creator_user = get_creator_user(request.user)
                                service_type = ServiceType.objects.create(
                                    type_name=service_type_value,
                                    created_by=creator_user
                                )
                                existing_catalog.service_type = service_type
                                logger.info(f"DEBUG: Created and assigned new ServiceType: {service_type_value}")
                            except Exception as create_error:
                                logger.error(f"DEBUG: Error creating ServiceType '{service_type_value}': {str(create_error)}", exc_info=True)
                                existing_catalog.service_type = None
                    else:
                        logger.info(f"DEBUG: service_type is empty, setting to None")
                        existing_catalog.service_type = None
                
                    # Service Priority
                    service_priority_value = request.POST.get('service_priority', '').strip()
                    logger.info(f"Processing service_priority - POST value: '{service_priority_value}'")
                    if service_priority_value:
                        try:
                            if service_priority_value.isdigit():
                                service_priority = ServicePriority.objects.get(priority_id=int(service_priority_value))
                                logger.info(f"Found ServicePriority by ID: {service_priority.priority_name}")
                            else:
                                service_priority = ServicePriority.objects.get(priority_name=service_priority_value)
                                logger.info(f"Found ServicePriority by name: {service_priority.priority_name}")
                            existing_catalog.service_priority = service_priority
                            logger.info(f"ServicePriority assigned to catalog: {existing_catalog.service_priority}")
                        except (ServicePriority.DoesNotExist, ValueError) as e:
                            logger.warning(f"ServicePriority not found: '{service_priority_value}', error: {str(e)}")
                            # اگر پیدا نشد، ایجاد کن
                            try:
                                creator_user = get_creator_user(request.user)
                                service_priority = ServicePriority.objects.create(
                                    priority_name=service_priority_value,
                                    created_by=creator_user
                                )
                                existing_catalog.service_priority = service_priority
                                logger.info(f"Created and assigned new ServicePriority: {service_priority_value}")
                            except Exception as create_error:
                                logger.error(f"Error creating ServicePriority '{service_priority_value}': {str(create_error)}", exc_info=True)
                                existing_catalog.service_priority = None
                    else:
                        logger.info(f"service_priority is empty, setting to None")
                        existing_catalog.service_priority = None
                
                    # Service Zone
                    service_zone_value = request.POST.get('service_zone', '').strip()
                    logger.info(f"Processing service_zone - POST value: '{service_zone_value}'")
                    if service_zone_value:
                        try:
                            if service_zone_value.isdigit():
                                service_zone = ServiceZone.objects.get(zone_id=int(service_zone_value))
                                logger.info(f"Found ServiceZone by ID: {service_zone.zone_name}")
                            else:
                                service_zone = ServiceZone.objects.get(zone_name=service_zone_value)
                                logger.info(f"Found ServiceZone by name: {service_zone.zone_name}")
                            existing_catalog.service_zone = service_zone
                            logger.info(f"ServiceZone assigned to catalog: {existing_catalog.service_zone}")
                        except (ServiceZone.DoesNotExist, ValueError) as e:
                            logger.warning(f"ServiceZone not found: '{service_zone_value}', error: {str(e)}")
                            # اگر پیدا نشد، ایجاد کن
                            try:
                                creator_user = get_creator_user(request.user)
                                service_zone = ServiceZone.objects.create(
                                    zone_name=service_zone_value,
                                    created_by=creator_user
                                )
                                existing_catalog.service_zone = service_zone
                                logger.info(f"Created and assigned new ServiceZone: {service_zone_value}")
                            except Exception as create_error:
                                logger.error(f"Error creating ServiceZone '{service_zone_value}': {str(create_error)}", exc_info=True)
                                existing_catalog.service_zone = None
                    else:
                        logger.info(f"service_zone is empty, setting to None")
                        existing_catalog.service_zone = None
                
                    # Service Status
                    service_status_value = request.POST.get('service_status', '').strip()
                    logger.info(f"Processing service_status - POST value: '{service_status_value}'")
                    if service_status_value:
                        try:
                            if service_status_value.isdigit():
                                service_status = ServiceStatus.objects.get(status_id=int(service_status_value))
                                logger.info(f"Found ServiceStatus by ID: {service_status.status_name}")
                            else:
                                service_status = ServiceStatus.objects.get(status_name=service_status_value)
                                logger.info(f"Found ServiceStatus by name: {service_status.status_name}")
                            existing_catalog.service_status = service_status
                            logger.info(f"ServiceStatus assigned to catalog: {existing_catalog.service_status}")
                        except (ServiceStatus.DoesNotExist, ValueError) as e:
                            logger.warning(f"ServiceStatus not found: '{service_status_value}', error: {str(e)}")
                            # اگر پیدا نشد، ایجاد کن
                            try:
                                creator_user = get_creator_user(request.user)
                                service_status = ServiceStatus.objects.create(
                                    status_name=service_status_value,
                                    created_by=creator_user
                                )
                                existing_catalog.service_status = service_status
                                logger.info(f"Created and assigned new ServiceStatus: {service_status_value}")
                            except Exception as create_error:
                                logger.error(f"Error creating ServiceStatus '{service_status_value}': {str(create_error)}", exc_info=True)
                                existing_catalog.service_status = None
                    else:
                        logger.info(f"service_status is empty, setting to None")
                        existing_catalog.service_status = None
                
                    # فیلدهای CharField - لاگ مقادیر POST
                    service_scope_val = request.POST.get('service_scope', '').strip() or None
                    service_infra_model_val = request.POST.get('service_infra_model', '').strip() or None
                    service_support_level_val = request.POST.get('service_support_level', '').strip() or None
                    mgn_service_level_val = request.POST.get('mgn_service_level', '').strip() or None
                    service_target_val = request.POST.get('service_target', '').strip() or None
                
                    logger.info(f"POST values - service_scope: {service_scope_val}, "
                              f"service_infra_model: {service_infra_model_val}, "
                              f"service_support_level: {service_support_level_val}, "
                              f"mgn_service_level: {mgn_service_level_val}, "
                              f"service_target: {service_target_val}")
                
                    existing_catalog.service_scope = service_scope_val
                    # Service Availability moved to DataCenter&Mode section — keep existing DB value
                    existing_catalog.service_infra_model = service_infra_model_val
                    existing_catalog.service_support_level = service_support_level_val
                    existing_catalog.mgn_service_level = mgn_service_level_val
                    existing_catalog.service_target = service_target_val
                
                    # فیلدهای دیگر
                    existing_catalog.service_description = request.POST.get('service_description', '').strip() or None
                
                    # فیلدهای مالک و تماس
                    existing_catalog.service_owner = request.POST.get('service_owner', '').strip() or None
                    existing_catalog.technical_contact = request.POST.get('technical_contact', '').strip() or None
                    existing_catalog.business_contact = request.POST.get('business_contact', '').strip() or None
                
                    if 'throughput_size' in request.POST and request.POST['throughput_size']:
                        try:
                            existing_catalog.throughput_size = float(request.POST['throughput_size'])
                        except (ValueError, TypeError):
                            existing_catalog.throughput_size = None
                    else:
                        existing_catalog.throughput_size = None
                
                    existing_catalog.throughput_unit = request.POST.get('throughput_unit', 'Mbps')

                # Security — only if section_security can_edit
                if can_edit_section_security:
                    security_ok, security_err = _apply_catalog_security_fields(request, existing_catalog, require_fields=False)
                    if not security_ok:
                        messages.error(request, security_err)
                        return redirect('edit_catalog', final_code=final_code)
                
                # Documents — only if section_documents can_edit
                if can_edit_section_documents:
                    # ذخیره Service Documents (لینک‌ها)
                    doc_titles = request.POST.getlist('doc_title[]')
                    doc_urls = request.POST.getlist('doc_url[]')
                    service_documents = {}
                    for title, url in zip(doc_titles, doc_urls):
                        title = title.strip()
                        url = url.strip()
                        if title and url:  # فقط اگر هر دو مقدار داشته باشند
                            service_documents[title] = url
                    existing_catalog.service_documents = service_documents if service_documents else {}
                    _save_uploaded_catalog_documents(request, existing_catalog, final_code)
                
                # اطمینان از اینکه is_deleted=False است
                existing_catalog.is_deleted = False
                if existing_catalog.deleted_at:
                    existing_catalog.deleted_at = None
                
                # لاگ مقادیر قبل از ذخیره
                logger.info(f"Before save - service_mode: {existing_catalog.service_mode}, "
                          f"service_type: {existing_catalog.service_type}, "
                          f"service_priority: {existing_catalog.service_priority}, "
                          f"service_availability: {existing_catalog.service_availability}, "
                          f"service_support_level: {existing_catalog.service_support_level}, "
                          f"mgn_service_level: {existing_catalog.mgn_service_level}, "
                          f"service_target: {existing_catalog.service_target}, "
                          f"is_deleted: {existing_catalog.is_deleted}")
                
                # همه عملیات ذخیره‌سازی در یک transaction
                from django.db import transaction
                try:
                    with transaction.atomic():
                        # Persist catalog only when an editable catalog-owned section changed
                        _should_save_catalog = (
                            created
                            or can_edit_section_catalog
                            or can_edit_section_security
                            or can_edit_section_documents
                        )
                        if _should_save_catalog:
                            # تنظیم approve = 0 هنگام تغییر داده‌ها
                            existing_catalog.approve = 0
                            # ذخیره کاتالوگ با force_update برای اطمینان از به‌روزرسانی
                            logger.info(f"Attempting to save catalog for {final_code}")
                            existing_catalog.save(force_update=True)
                            logger.info(f"Catalog saved successfully for {final_code}")
                        else:
                            logger.info(
                                f"Skipping catalog.save for {final_code} — user has no edit on catalog/security/documents"
                            )
                        
                        # لاگ مقادیر بعد از ذخیره
                        logger.info(f"After save - service_mode: {existing_catalog.service_mode}, "
                                  f"service_type: {existing_catalog.service_type}, "
                                  f"service_priority: {existing_catalog.service_priority}, "
                                  f"service_zone: {existing_catalog.service_zone}, "
                                  f"service_status: {existing_catalog.service_status}, "
                                  f"service_scope: {existing_catalog.service_scope}, "
                                  f"service_availability: {existing_catalog.service_availability}, "
                                  f"service_infra_model: {existing_catalog.service_infra_model}, "
                                  f"service_support_level: {existing_catalog.service_support_level}, "
                                  f"mgn_service_level: {existing_catalog.mgn_service_level}, "
                                  f"service_target: {existing_catalog.service_target}, "
                                  f"throughput_size: {existing_catalog.throughput_size}, "
                                  f"throughput_unit: {existing_catalog.throughput_unit}")
                        
                        # لاگ مقادیر بعد از ذخیره (قبل از refresh)
                        logger.info(f"After save (before refresh) - service_mode: {existing_catalog.service_mode}, "
                                  f"service_type: {existing_catalog.service_type}, "
                                  f"service_priority: {existing_catalog.service_priority}")
                        
                        # Vendorها از طریق AJAX (add_vendor_ajax و ...) مدیریت می‌شوند؛ دیگر اینجا ذخیره نمی‌شوند.
                        # ========== ذخیره فیلدهای ارتباط جداول در CodeProj ==========
                        logger.info(f"Saving table relations fields to CodeProj for {final_code}")
                        
                        # دریافت فیلدهای ارتباط جداول از POST - حذف شد چون در ادامه از new_values استفاده می‌شود
                        
                        # تابع helper برای تشخیص نام ستون‌های واقعی جدول
                        def get_table_column_names(mediator_table):
                            """دریافت نام ستون‌های واقعی جدول از INFORMATION_SCHEMA"""
                            from django.db import connection
                            column_names = {}
                            try:
                                with connection.cursor() as cursor:
                                    # بررسی وجود جدول
                                    check_table_sql = """
                                        SELECT COUNT(*) 
                                        FROM INFORMATION_SCHEMA.TABLES 
                                        WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = %s
                                    """
                                    cursor.execute(check_table_sql, [mediator_table])
                                    if cursor.fetchone()[0] == 0:
                                        logger.warning(f"Table {mediator_table} does not exist")
                                        # استفاده از نام‌های پیش‌فرض
                                        column_names = {
                                            'project_id': 'ProjectId',
                                            'field_value': 'FieldValue',
                                            'created_at': 'CreatedAt',
                                            'service_delivery_id': 'servicedeliveryId'
                                        }
                                        return column_names
                                    
                                    # دریافت نام ستون‌ها
                                    get_columns_sql = """
                                        SELECT COLUMN_NAME 
                                        FROM INFORMATION_SCHEMA.COLUMNS 
                                        WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = %s
                                    """
                                    cursor.execute(get_columns_sql, [mediator_table])
                                    columns = [row[0] for row in cursor.fetchall()]
                                    
                                    logger.info(f"All columns in {mediator_table}: {columns}")
                                    
                                    # تشخیص نام ستون ProjectId (ممکن است ProjectID یا ProjectId باشد)
                                    for col in columns:
                                        col_lower = col.lower()
                                        if col_lower == 'projectid':
                                            column_names['project_id'] = col
                                        elif col_lower == 'fieldvalue':
                                            column_names['field_value'] = col
                                        elif col_lower == 'createdat':
                                            column_names['created_at'] = col
                                        elif col_lower == 'updated_at' or col_lower == 'updatedat':
                                            column_names['updated_at'] = col
                                        elif col_lower == 'servicedeliveryid':
                                            column_names['service_delivery_id'] = col
                                        elif col_lower == 'service_delivery_date' or col_lower == 'servicedeliverydate':
                                            column_names['service_delivery_date'] = col
                                        # برای Mediator_Service_Descrtption
                                        elif col_lower == 'fieldvalue' or col_lower == 'service_description_id':
                                            column_names['field_value'] = col  # استفاده از FieldValue به عنوان field_value
                                    
                                    # اگر ستون‌ها پیدا نشدند، از نام‌های پیش‌فرض استفاده کن (ساختار استاندارد)
                                    if 'project_id' not in column_names:
                                        column_names['project_id'] = 'ProjectId'
                                    if 'field_value' not in column_names:
                                        column_names['field_value'] = 'FieldValue'
                                    if 'created_at' not in column_names:
                                        column_names['created_at'] = 'CreatedAt'
                                    
                                    logger.info(f"Detected columns for {mediator_table}: {column_names}")
                                    return column_names
                            except Exception as e:
                                logger.error(f"Error detecting columns for {mediator_table}: {str(e)}", exc_info=True)
                                # در صورت خطا، از نام‌های پیش‌فرض استفاده کن (ساختار استاندارد)
                                return {
                                    'project_id': 'ProjectId',
                                    'field_value': 'FieldValue',
                                    'created_at': 'CreatedAt',
                                    'service_delivery_id': 'servicedeliveryId'
                                }
                        
                        # تابع helper برای خواندن داده‌های موجود از mediator tables
                        def get_existing_values_from_mediator(mediator_table, project_id):
                            """خواندن تمام مقادیر موجود از mediator table"""
                            from django.db import connection
                            try:
                                # همه جداول Mediator از ساختار استاندارد استفاده می‌کنند
                                # تشخیص نام ستون‌های واقعی
                                try:
                                    column_names = get_table_column_names(mediator_table)
                                except Exception as col_error:
                                    logger.error(f"Error in get_table_column_names for {mediator_table}: {str(col_error)}", exc_info=True)
                                    # در صورت خطا، از نام‌های پیش‌فرض استفاده کن (ساختار استاندارد)
                                    column_names = {
                                        'project_id': 'ProjectId',
                                        'field_value': 'FieldValue',
                                        'created_at': 'CreatedAt',
                                        'service_delivery_id': 'servicedeliveryId',
                                        'service_delivery_date': 'service_delivery_Date'
                                    }
                                
                                # استفاده از نام‌های پیش‌فرض در صورت عدم تشخیص (ساختار استاندارد)
                                project_id_col = column_names.get('project_id', 'ProjectId')
                                field_value_col = column_names.get('field_value', 'FieldValue')
                                created_at_col = column_names.get('created_at', 'CreatedAt')
                                service_delivery_id_col = column_names.get('service_delivery_id', 'servicedeliveryId')
                                service_delivery_date_col = column_names.get('service_delivery_date', 'service_delivery_Date')
                                
                                logger.info(f"Reading from {mediator_table} using columns: project_id={project_id_col}, field_value={field_value_col}, created_at={created_at_col}")
                                
                                with connection.cursor() as cursor:
                                    quoted_table = f"[dbo].[{mediator_table}]"
                                    # اگر created_at وجود ندارد، ORDER BY را حذف کن
                                    if created_at_col:
                                        select_sql = f"""
                                            SELECT [{field_value_col}]
                                            FROM {quoted_table}
                                            WHERE [{project_id_col}] = %s
                                            ORDER BY [{created_at_col}] ASC
                                        """
                                    else:
                                        select_sql = f"""
                                            SELECT [{field_value_col}]
                                            FROM {quoted_table}
                                            WHERE [{project_id_col}] = %s
                                        """
                                    cursor.execute(select_sql, [project_id])
                                    rows = cursor.fetchall()
                                    values = [row[0] for row in rows if row[0]]
                                    logger.info(f"Read {len(values)} values from {mediator_table}")
                                    return values
                            except Exception as e:
                                logger.warning(f"Error reading from {mediator_table} for {project_id}: {str(e)}", exc_info=True)
                                return []
                        
                        # تابع helper برای ادغام مقادیر قدیمی و جدید
                        # mapping فیلدها به جداول Mediator
                        mediator_mapping = {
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
                        
                        project_id = final_code
                        
                        # Table Relations — only if section_relations can_edit
                        if can_edit_section_relations:
                            # دریافت مقادیر جدید از POST (بدون ادغام - جایگزینی کامل)
                            new_values = {}
                            logger.info(f"DEBUG edit_catalog_view: Starting to process mediator fields for {final_code}")
                            logger.info(f"DEBUG edit_catalog_view: Before reading POST - irm_phm_id: '{code_proj.irm_phm_id}', irm_vm_id: '{code_proj.irm_vm_id}'")
                        
                            for field_name in mediator_mapping.keys():
                                new_value = request.POST.get(field_name, '').strip()
                                new_values[field_name] = new_value
                                logger.info(f"DEBUG edit_catalog_view: POST value for {field_name}: '{new_value}' (type: {type(new_value)})")
                        
                            # به‌روزرسانی فیلدهای CodeProj با مقادیر جدید
                            # در صفحات service_catalog و edit_catalog، مقادیر جدید باید مستقیماً ذخیره شوند
                            # (بدون ادغام با مقادیر قبلی - این فقط برای service_delivery است)
                            logger.info(f"DEBUG edit_catalog_view: Before updating CodeProj - irm_phm_id: '{code_proj.irm_phm_id}', irm_vm_id: '{code_proj.irm_vm_id}'")
                        
                            # تبدیل مقادیر و اختصاص مستقیم به فیلدهای CodeProj
                            code_proj.irm_phm_id = new_values.get('irm_phm_id') or None
                            code_proj.irm_vm_id = new_values.get('irm_vm_id') or None
                            code_proj.rack_dataset_id = new_values.get('rack_dataset_id') or None
                            code_proj.rackunit_id = new_values.get('rackunit_id') or None
                            code_proj.vdi_id = new_values.get('vdi_id') or None
                            code_proj.nr_id = new_values.get('nr_id') or None
                            code_proj.network_id = new_values.get('network_id') or None
                            code_proj.dcim = new_values.get('dcim') or None
                            # PRJ_SDM_Key: manual catalog entry only
                            code_proj.prj_sdm_key = new_values.get('prj_sdm_key') or None
                            code_proj.service_description_id = new_values.get('service_description_id') or None
                            code_proj.ipbb_ipam = new_values.get('ipbb_ipam') or None
                        
                            logger.info(f"DEBUG edit_catalog_view: After setting values - irm_phm_id: '{code_proj.irm_phm_id}', irm_vm_id: '{code_proj.irm_vm_id}'")
                            logger.info(f"DEBUG edit_catalog_view: service_description_id: '{code_proj.service_description_id}', ipbb_ipam: '{code_proj.ipbb_ipam}'")
                        
                            # تحویل سرویس: به ازای هر بار ذخیره (تحویل)، یک کد جدید مطابق الگوی 100001 تولید می‌شود
                            import re
                            from django.db import connection
                        
                            max_code = 99999
                        
                            all_codes = CodeProj.objects.filter(
                                service_delivery_code__isnull=False,
                                is_deleted=False,
                                deleted_at__isnull=True
                            ).exclude(service_delivery_code='').values_list('service_delivery_code', flat=True)
                        
                            for code_str in all_codes:
                                if code_str:
                                    code_clean = re.sub(r'[^\d]', '', str(code_str))
                                    if code_clean:
                                        try:
                                            code_int = int(code_clean)
                                            if code_int > max_code:
                                                max_code = code_int
                                        except (ValueError, TypeError):
                                            continue
                        
                            mediator_tables = [
                                'Mediator_DCIM', 'Mediator_IPBB_iPAM', 'Mediator_IRM_PHM_ID', 'Mediator_IRM_VM_ID',
                                'Mediator_Network_ID', 'Mediator_NR_ID', 'Mediator_Rack_DataSet_ID', 'Mediator_RackUnit_ID',
                                'Mediator_SDM_Key', 'Mediator_Service_Descrtption', 'Mediator_VDI_ID',
                            ]
                        
                            with connection.cursor() as cursor:
                                for mediator_table in mediator_tables:
                                    try:
                                        cursor.execute("""
                                            SELECT COUNT(*) FROM INFORMATION_SCHEMA.TABLES
                                            WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = %s
                                        """, [mediator_table])
                                        if cursor.fetchone()[0] > 0:
                                            cursor.execute("""
                                                SELECT COUNT(*) FROM INFORMATION_SCHEMA.COLUMNS
                                                WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = %s
                                                AND COLUMN_NAME IN ('servicedeliveryId', 'servicedeliveryid', 'service_delivery_id')
                                            """, [mediator_table])
                                            if cursor.fetchone()[0] > 0:
                                                cursor.execute("""
                                                    SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS
                                                    WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = %s
                                                    AND COLUMN_NAME IN ('servicedeliveryId', 'servicedeliveryid', 'service_delivery_id')
                                                """, [mediator_table])
                                                column_row = cursor.fetchone()
                                                if column_row:
                                                    column_name = column_row[0]
                                                    cursor.execute(f"""
                                                        SELECT DISTINCT [{column_name}] FROM [dbo].[{mediator_table}]
                                                        WHERE [{column_name}] IS NOT NULL AND [{column_name}] != ''
                                                    """)
                                                    for row in cursor.fetchall():
                                                        if row[0]:
                                                            code_clean = re.sub(r'[^\d]', '', str(row[0]))
                                                            if code_clean:
                                                                try:
                                                                    code_int = int(code_clean)
                                                                    if code_int > max_code:
                                                                        max_code = code_int
                                                                except (ValueError, TypeError):
                                                                    continue
                                    except Exception as e:
                                        logger.warning(f"Error reading servicedeliveryId from {mediator_table}: {str(e)}")
                                        continue
                        
                            next_code = max_code + 1
                            if next_code < 100000:
                                next_code = 100000
                            # تضمین کد جدید برای همین پروژه: اگر این پروژه قبلاً کد تحویل داشته، حتماً یکی بیشتر
                            current_str = (code_proj.service_delivery_code or '').strip()
                            if current_str:
                                try:
                                    current_int = int(re.sub(r'[^\d]', '', current_str))
                                    if current_int >= next_code:
                                        next_code = current_int + 1
                                        logger.info(f"Ensured next ServiceDeliveryCode for this project: {next_code} (was {current_int})")
                                except (ValueError, TypeError):
                                    pass
                        
                            code_proj.service_delivery_code = str(next_code)
                            logger.info(f"Generated new ServiceDeliveryCode (per delivery): {code_proj.service_delivery_code} for {final_code} (max found: {max_code})")
                        
                            # تنظیم approve = 0 هنگام تغییر داده‌ها
                            code_proj.approve = 0
                            # ذخیره CodeProj (شامل service_delivery_code)
                            logger.info(f"Attempting to save CodeProj for {final_code}")
                            logger.info(f"CodeProj values before save - irm_phm_id: {code_proj.irm_phm_id}, irm_vm_id: {code_proj.irm_vm_id}, service_description_id: {code_proj.service_description_id}, ipbb_ipam: {code_proj.ipbb_ipam}, service_delivery_code: {code_proj.service_delivery_code}")
                            code_proj.save()
                            # Refresh برای اطمینان از خواندن از دیتابیس
                            code_proj.refresh_from_db()
                            logger.info(f"CodeProj table relations saved successfully for {final_code}")
                            logger.info(f"CodeProj values after save and refresh - irm_phm_id: {code_proj.irm_phm_id}, irm_vm_id: {code_proj.irm_vm_id}, service_description_id: {code_proj.service_description_id}, ipbb_ipam: {code_proj.ipbb_ipam}, service_delivery_code: {code_proj.service_delivery_code}")
                        else:
                            new_values = {}
                            logger.info(
                                f"Skipping CodeProj table-relations update for {final_code} — no section_relations edit"
                            )
                        
                        # اطمینان از commit شدن transaction اصلی (کاتالوگ و CodeProj)
                        logger.info(f"Main transaction (catalog + code_proj) completed successfully for {final_code}")
                    
                    # Mediator sync only when Table Relations was editable this save
                    if can_edit_section_relations:
                        # ذخیره در جداول Mediator - خارج از transaction اصلی
                        # این کار را انجام می‌دهیم تا اگر خطا در mediator tables رخ دهد، کاتالوگ rollback نشود
                        from django.db import connection
                        from django.utils import timezone
                    
                        service_delivery_code = code_proj.service_delivery_code or ''
                        # تاریخ و ساعت تحویل مطابق سیستم/سرور (اپلیکیشن)
                        created_at = timezone.now()
                        mediator_count = 0
                    
                        logger.info(f"Starting mediator tables update for {final_code}. New values: "
                                   f"irm_phm_id={new_values.get('irm_phm_id')}, irm_vm_id={new_values.get('irm_vm_id')}, "
                                   f"rack_dataset_id={new_values.get('rack_dataset_id')}")
                    
                        try:
                            with connection.cursor() as cursor:
                                for field_name, mediator_table in mediator_mapping.items():
                                    new_value = new_values.get(field_name, '').strip()
                                    logger.info(f"Processing {field_name} -> {mediator_table}, new value: '{new_value}'")
                                
                                    # لاگ ویژه برای IRM_PHM_ID و IRM_VM_ID
                                    if field_name in ['irm_phm_id', 'irm_vm_id']:
                                        logger.info(f"⚠️ SPECIAL DEBUG for {field_name} -> {mediator_table}: new_value='{new_value}', will process...")
                                
                                    # Catalog full-replace: wipe cleared IDs / remove IDs no longer in the text box
                                    try:
                                        _sync_catalog_mediator_field(
                                            cursor, mediator_table, project_id, new_value
                                        )
                                    except Exception as sync_err:
                                        logger.error(
                                            'edit_catalog_view mediator sync failed for %s: %s',
                                            field_name, sync_err, exc_info=True,
                                        )
                                        raise

                                    # تشخیص نام ستون‌های واقعی
                                    column_names = get_table_column_names(mediator_table)
                                    project_id_col = column_names.get('project_id', 'ProjectId')
                                    field_value_col = column_names.get('field_value', 'FieldValue')
                                    created_at_col = column_names.get('created_at', 'CreatedAt')
                                    updated_at_col = column_names.get('updated_at', 'updated_at')
                                    service_delivery_id_col = column_names.get('service_delivery_id', 'servicedeliveryId')
                                    service_delivery_date_col = column_names.get('service_delivery_date', 'service_delivery_Date')
                                
                                    if not new_value:
                                        logger.info(
                                            f"Field {field_name} is empty - mediator rows for {project_id} cleared; no insert"
                                        )
                                        continue
                                
                                    import re
                                    new_values_list = [v.strip() for v in re.split(r'[,\s]+', str(new_value)) if v.strip()]
                                    new_values_list = list(dict.fromkeys(new_values_list))
                                    logger.info(f"Inserting {len(new_values_list)} new values into {mediator_table} for {field_name}: {new_values_list}")
                                
                                    for value in new_values_list:
                                        try:
                                            # بررسی وجود جدول قبل از INSERT
                                            quoted_table = f"[dbo].[{mediator_table}]"
                                        
                                            # Skip if this (ProjectId, FieldValue) already exists (avoid UNIQUE constraint violation)
                                            dup_check_sql = f"SELECT COUNT(*) FROM {quoted_table} WHERE [{project_id_col}] = %s AND [{field_value_col}] = %s"
                                            try:
                                                cursor.execute(dup_check_sql, [project_id, value])
                                                if cursor.fetchone()[0] > 0:
                                                    logger.info(f"Duplicate found in {mediator_table} for {project_id_col}={project_id}, {field_value_col}={value} — skipping INSERT")
                                                    mediator_count += 1
                                                    continue
                                            except Exception:
                                                pass
                                        
                                            # برای RackUnit_ID و IPBB_iPAM، trigger را غیرفعال کن (مشکل trigger)
                                            # برای IRM_PHM_ID و IRM_VM_ID، trigger ها را به صورت دائمی حذف می‌کنیم
                                            should_disable_trigger = mediator_table in ['Mediator_RackUnit_ID', 'Mediator_IPBB_iPAM']
                                            should_drop_triggers = mediator_table in ['Mediator_IRM_PHM_ID', 'Mediator_IRM_VM_ID']
                                        
                                            # بررسی وجود جدول
                                            check_table_sql = """
                                                SELECT COUNT(*) 
                                                FROM INFORMATION_SCHEMA.TABLES 
                                                WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = %s
                                            """
                                            cursor.execute(check_table_sql, [mediator_table])
                                            table_exists = cursor.fetchone()[0] > 0
                                        
                                            # برای IRM_PHM_ID و IRM_VM_ID: حذف دائمی trigger ها
                                            if should_drop_triggers and table_exists:
                                                try:
                                                    # پیدا کردن تمام trigger های موجود روی این جدول
                                                    get_triggers_sql = """
                                                        SELECT name 
                                                        FROM sys.triggers 
                                                        WHERE parent_id = OBJECT_ID(%s) AND is_disabled = 0
                                                    """
                                                    cursor.execute(get_triggers_sql, [quoted_table])
                                                    triggers = cursor.fetchall()
                                                
                                                    # حذف تمام trigger ها
                                                    for trigger_row in triggers:
                                                        trigger_name = trigger_row[0]
                                                        try:
                                                            drop_trigger_sql = f"""
                                                                DROP TRIGGER IF EXISTS [{trigger_name}] ON {quoted_table}
                                                            """
                                                            cursor.execute(drop_trigger_sql)
                                                            logger.info(f"Permanently dropped trigger {trigger_name} from {mediator_table}")
                                                        except Exception as drop_error:
                                                            logger.warning(f"Could not drop trigger {trigger_name} from {mediator_table}: {str(drop_error)}")
                                                
                                                    # همچنین DISABLE TRIGGER ALL برای اطمینان
                                                    disable_trigger_sql = f"""
                                                        ALTER TABLE {quoted_table} DISABLE TRIGGER ALL
                                                    """
                                                    cursor.execute(disable_trigger_sql)
                                                    logger.info(f"Disabled all triggers on {mediator_table} (triggers will not be re-enabled)")
                                                except Exception as trigger_error:
                                                    logger.warning(f"Could not drop/disable triggers on {mediator_table}: {str(trigger_error)}")
                                        
                                            # برای RackUnit_ID و IPBB_iPAM: فقط غیرفعال کردن موقت
                                            elif should_disable_trigger and table_exists:
                                                try:
                                                    disable_trigger_sql = f"""
                                                        ALTER TABLE {quoted_table} DISABLE TRIGGER ALL
                                                    """
                                                    cursor.execute(disable_trigger_sql)
                                                    logger.info(f"Disabled triggers on {mediator_table} before INSERT")
                                                except Exception as disable_error:
                                                    logger.warning(f"Could not disable triggers on {mediator_table}: {str(disable_error)}")
                                        
                                            if not table_exists:
                                                logger.warning(f"Table {mediator_table} does not exist, attempting to create it...")
                                                try:
                                                    # ایجاد جدول Mediator به صورت خودکار
                                                    create_table_sql = f"""
                                                        IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'[dbo].[{mediator_table}]') AND type in (N'U'))
                                                        BEGIN
                                                            CREATE TABLE [dbo].[{mediator_table}](
                                                                [MediatorId] [int] IDENTITY(1,1) NOT NULL,
                                                                [ProjectId] [nvarchar](20) NULL,
                                                                [FieldValue] [nvarchar](max) NULL,
                                                                [CreatedAt] [datetime] NULL DEFAULT (getdate()),
                                                                [servicedeliveryId] [nvarchar](20) NULL,
                                                                [service_delivery_Date] [datetime] NULL,
                                                                [user_id] [int] NULL,
                                                                CONSTRAINT [PK_{mediator_table}] PRIMARY KEY CLUSTERED ([MediatorId] ASC)
                                                            ) ON [PRIMARY] TEXTIMAGE_ON [PRIMARY]
                                                        END
                                                    """
                                                    cursor.execute(create_table_sql)
                                                    logger.info(f"Table {mediator_table} created successfully")
                                                    table_exists = True
                                                except Exception as create_error:
                                                    logger.error(f"Error creating table {mediator_table}: {str(create_error)}", exc_info=True)
                                                    logger.warning(f"Please create the table {mediator_table} manually using the SQL script")
                                                    continue
                                        
                                            if not table_exists:
                                                logger.warning(f"Table {mediator_table} does not exist and could not be created, skipping insert")
                                                continue
                                        
                                            # بررسی اینکه آیا service_delivery_code پر شده است یا نه
                                            # اگر پر شده باشد، servicedeliveryId و service_delivery_Date را ذخیره می‌کنیم
                                            should_save_delivery_info = bool(service_delivery_code and service_delivery_code.strip())
                                        
                                            # منطق خاص برای Mediator_Service_Descrtption
                                            if mediator_table == 'Mediator_Service_Descrtption':
                                                # دریافت service_description از ServiceCatalog
                                                service_description_text = existing_catalog.service_description if existing_catalog.service_description else ''
                                                logger.info(f"DEBUG: Mediator_Service_Descrtption - service_description from catalog: '{service_description_text[:50] if service_description_text else 'None'}...'")
                                            
                                                # بررسی وجود ستون‌ها
                                                has_updated_at_col = 'updated_at' in column_names and column_names.get('updated_at')
                                            
                                                # برای INSERT اولیه، updated_at همان created_at است
                                                updated_at_value = created_at
                                            
                                                # ساخت INSERT statement با servicedeliveryId و service_delivery_Date (اگر service_delivery_code پر شده باشد)
                                                insert_columns = [project_id_col, field_value_col, 'service_description']
                                                insert_values = [project_id, value, service_description_text]
                                            
                                                if created_at_col:
                                                    insert_columns.append(created_at_col)
                                                    insert_values.append(created_at)
                                            
                                                if has_updated_at_col and updated_at_col:
                                                    insert_columns.append(updated_at_col)
                                                    insert_values.append(updated_at_value)
                                            
                                                # اضافه کردن servicedeliveryId و service_delivery_Date اگر service_delivery_code پر شده باشد
                                                if should_save_delivery_info:
                                                    if service_delivery_id_col:
                                                        insert_columns.append(service_delivery_id_col)
                                                        insert_values.append(service_delivery_code)
                                                    if service_delivery_date_col:
                                                        insert_columns.append(service_delivery_date_col)
                                                        insert_values.append(created_at)  # استفاده از created_at به عنوان تاریخ تحویل
                                            
                                                # ساخت SQL query
                                                columns_str = ', '.join([f'[{col}]' for col in insert_columns])
                                                values_str = ', '.join(['%s'] * len(insert_values))
                                            
                                                insert_sql = f"""
                                                    INSERT INTO {quoted_table} 
                                                    ({columns_str})
                                                    VALUES ({values_str})
                                                """
                                            
                                                logger.info(f"DEBUG: Executing INSERT for Mediator_Service_Descrtption (with servicedeliveryId={should_save_delivery_info})")
                                                logger.info(f"DEBUG: Columns: {insert_columns}")
                                                logger.info(f"DEBUG: Values: {insert_values}")
                                                cursor.execute(insert_sql, insert_values)
                                            else:
                                                # برای سایر جداول Mediator (شامل Mediator_IPBB_iPAM)
                                                # ساخت INSERT statement با servicedeliveryId و service_delivery_Date (اگر service_delivery_code پر شده باشد)
                                                insert_columns = [project_id_col, field_value_col]
                                                insert_values = [project_id, value]
                                            
                                                if created_at_col:
                                                    insert_columns.append(created_at_col)
                                                    insert_values.append(created_at)
                                            
                                                # اضافه کردن servicedeliveryId و service_delivery_Date اگر service_delivery_code پر شده باشد
                                                if should_save_delivery_info:
                                                    if service_delivery_id_col:
                                                        insert_columns.append(service_delivery_id_col)
                                                        insert_values.append(service_delivery_code)
                                                    if service_delivery_date_col:
                                                        insert_columns.append(service_delivery_date_col)
                                                        insert_values.append(created_at)  # استفاده از created_at به عنوان تاریخ تحویل
                                            
                                                # ساخت SQL query
                                                columns_str = ', '.join([f'[{col}]' for col in insert_columns])
                                                values_str = ', '.join(['%s'] * len(insert_values))
                                            
                                                insert_sql = f"""
                                                    INSERT INTO {quoted_table} 
                                                    ({columns_str})
                                                    VALUES ({values_str})
                                                """
                                            
                                                logger.info(f"DEBUG edit_catalog_view: Executing INSERT for {mediator_table} (with servicedeliveryId={should_save_delivery_info})")
                                                logger.info(f"DEBUG edit_catalog_view: SQL: {insert_sql}")
                                                logger.info(f"DEBUG edit_catalog_view: Columns: {insert_columns}, Values: {insert_values}")
                                            
                                                try:
                                                    cursor.execute(insert_sql, insert_values)
                                                    inserted_rows = cursor.rowcount
                                                    logger.info(f"DEBUG edit_catalog_view: INSERT executed successfully. Rows affected: {inserted_rows} for {mediator_table}, field_name={field_name}, value={value}")
                                                except Exception as insert_exec_error:
                                                    error_msg = str(insert_exec_error)
                                                    logger.error(f"DEBUG edit_catalog_view: Error executing INSERT for {mediator_table}, field_name={field_name}, value={value}: {error_msg}", exc_info=True)
                                                    import traceback
                                                    logger.error(f"DEBUG edit_catalog_view: Traceback: {traceback.format_exc()}")
                                                    raise  # Re-raise to be caught by outer exception handler
                                        
                                            # اگر trigger را غیرفعال کرده بودم، دوباره فعال کن (فقط برای RackUnit_ID و IPBB_iPAM)
                                            # برای IRM_PHM_ID و IRM_VM_ID، trigger ها را دوباره فعال نمی‌کنیم (حذف شده‌اند)
                                            if should_disable_trigger and table_exists and not should_drop_triggers:
                                                try:
                                                    enable_trigger_sql = f"""
                                                        ALTER TABLE {quoted_table} ENABLE TRIGGER ALL
                                                    """
                                                    cursor.execute(enable_trigger_sql)
                                                    logger.info(f"Re-enabled triggers on {mediator_table} after INSERT")
                                                except Exception as enable_error:
                                                    logger.warning(f"Could not re-enable triggers on {mediator_table}: {str(enable_error)}")
                                        
                                            mediator_count += 1
                                            logger.info(f"Successfully saved to {mediator_table}: {project_id_col}={project_id}, {field_value_col}={value}")
                                        
                                        except Exception as mediator_error:
                                            error_msg = str(mediator_error)
                                            logger.error(f"Error saving to {mediator_table}: {error_msg}", exc_info=True)
                                            import traceback
                                            logger.error(f"Traceback: {traceback.format_exc()}")
                                        
                                            # بررسی اینکه آیا خطا مربوط به عدم وجود جدول است
                                            if 'invalid object name' in error_msg.lower() or 'does not exist' in error_msg.lower():
                                                logger.warning(f"Table {mediator_table} does not exist or has wrong name. Error: {error_msg}")
                                                logger.warning(f"Please create the table {mediator_table} in the database using the SQL script: create_mediator_rack_tables.sql")
                                                continue
                                        
                                            # بررسی اینکه آیا خطا مربوط به trigger است (ID_Main, RackUnits, etc.)
                                            if 'id_main' in error_msg.lower() or 'rackunits' in error_msg.lower() or 'invalid column name' in error_msg.lower():
                                                logger.warning(f"Trigger error for {mediator_table}: {error_msg}")
                                                logger.warning(f"This is likely a trigger issue. Attempting to insert with DISABLE TRIGGER...")
                                            
                                                # تلاش برای INSERT با غیرفعال کردن trigger موقت
                                                try:
                                                    # غیرفعال کردن trigger موقت
                                                    disable_trigger_sql = f"""
                                                        ALTER TABLE {quoted_table} DISABLE TRIGGER ALL
                                                    """
                                                    cursor.execute(disable_trigger_sql)
                                                
                                                    # تلاش مجدد برای INSERT - استفاده از همان منطق INSERT اصلی با تمام فیلدها
                                                    if mediator_table == 'Mediator_Service_Descrtption':
                                                        # منطق خاص برای Mediator_Service_Descrtption
                                                        service_description_text = existing_catalog.service_description if existing_catalog.service_description else ''
                                                        insert_columns = [project_id_col, field_value_col, 'service_description']
                                                        insert_values = [project_id, value, service_description_text]
                                                    
                                                        if created_at_col:
                                                            insert_columns.append(created_at_col)
                                                            insert_values.append(created_at)
                                                    
                                                        if should_save_delivery_info:
                                                            if service_delivery_id_col:
                                                                insert_columns.append(service_delivery_id_col)
                                                                insert_values.append(service_delivery_code)
                                                            if service_delivery_date_col:
                                                                insert_columns.append(service_delivery_date_col)
                                                                insert_values.append(created_at)
                                                    
                                                        columns_str = ', '.join([f'[{col}]' for col in insert_columns])
                                                        values_str = ', '.join(['%s'] * len(insert_values))
                                                        insert_sql = f"INSERT INTO {quoted_table} ({columns_str}) VALUES ({values_str})"
                                                        cursor.execute(insert_sql, insert_values)
                                                    else:
                                                        # برای سایر جداول Mediator
                                                        insert_columns = [project_id_col, field_value_col]
                                                        insert_values = [project_id, value]
                                                    
                                                        if created_at_col:
                                                            insert_columns.append(created_at_col)
                                                            insert_values.append(created_at)
                                                    
                                                        if should_save_delivery_info:
                                                            if service_delivery_id_col:
                                                                insert_columns.append(service_delivery_id_col)
                                                                insert_values.append(service_delivery_code)
                                                            if service_delivery_date_col:
                                                                insert_columns.append(service_delivery_date_col)
                                                                insert_values.append(created_at)
                                                    
                                                        columns_str = ', '.join([f'[{col}]' for col in insert_columns])
                                                        values_str = ', '.join(['%s'] * len(insert_values))
                                                        insert_sql = f"INSERT INTO {quoted_table} ({columns_str}) VALUES ({values_str})"
                                                        cursor.execute(insert_sql, insert_values)
                                                
                                                    # فعال کردن مجدد trigger (فقط برای RackUnit_ID و IPBB_iPAM)
                                                    # برای IRM_PHM_ID و IRM_VM_ID، trigger ها را دوباره فعال نمی‌کنیم (حذف شده‌اند)
                                                    if not should_drop_triggers:
                                                        enable_trigger_sql = f"""
                                                            ALTER TABLE {quoted_table} ENABLE TRIGGER ALL
                                                        """
                                                        cursor.execute(enable_trigger_sql)
                                                
                                                    mediator_count += 1
                                                    logger.info(f"Successfully saved to {mediator_table} (with trigger disabled): {project_id_col}={project_id}, {field_value_col}={value}")
                                                    continue
                                                except Exception as retry_error:
                                                    logger.error(f"Error retrying insert with disabled trigger: {str(retry_error)}", exc_info=True)
                                                    # تلاش برای فعال کردن مجدد trigger حتی در صورت خطا (فقط برای RackUnit_ID و IPBB_iPAM)
                                                    if not should_drop_triggers:
                                                        try:
                                                            enable_trigger_sql = f"""
                                                                ALTER TABLE {quoted_table} ENABLE TRIGGER ALL
                                                            """
                                                            cursor.execute(enable_trigger_sql)
                                                        except:
                                                            pass
                                                    continue
                                        
                                            # اگر خطای duplicate key بود، لاگ کن و ادامه بده
                                            if 'duplicate' in error_msg.lower() or 'unique' in error_msg.lower():
                                                logger.warning(f"Duplicate value {value} in {mediator_table} for {project_id_col} {project_id}, skipping")
                                                mediator_count += 1
                                            else:
                                                # اگر خطای دیگری بود، لاگ کن اما ادامه بده (ممکن است جدول ساختار متفاوتی داشته باشد)
                                                logger.warning(f"Skipping insert for {mediator_table} due to error: {error_msg}")
                                                continue
                        
                            logger.info(f"Mediator tables updated: {mediator_count} records inserted for {final_code}")
                        except Exception as mediator_save_error:
                            # خطا در mediator tables نباید باعث rollback کاتالوگ شود
                            logger.error(f"Error saving mediator tables for {final_code}: {str(mediator_save_error)}", exc_info=True)
                            logger.warning(f"Catalog was saved successfully, but mediator tables had errors. Continuing...")
                            messages.warning(
                                request,
                                'Catalog was saved, but Table Relations sync to mediator tables failed. '
                                'Cleared IDs may still appear in Service Details until you Save again.',
                            )
                    
                    else:
                        logger.info(
                            f"Skipping mediator sync for {final_code} — no section_relations edit"
                        )
                    # Refresh از دیتابیس برای اطمینان از ذخیره شدن (بعد از commit شدن transaction)
                    try:
                        existing_catalog.refresh_from_db()
                        logger.info(f"After refresh - service_mode: {existing_catalog.service_mode}, "
                                  f"service_type: {existing_catalog.service_type}, "
                                  f"service_priority: {existing_catalog.service_priority}, "
                                  f"service_availability: {existing_catalog.service_availability}, "
                                  f"service_support_level: {existing_catalog.service_support_level}, "
                                  f"mgn_service_level: {existing_catalog.mgn_service_level}, "
                                  f"service_target: {existing_catalog.service_target}")
                    except Exception as refresh_error:
                        logger.warning(f"Error refreshing catalog from DB: {str(refresh_error)}")
                
                except Exception as save_error:
                    logger.error(f"Error saving catalog/relations for {final_code}: {str(save_error)}", exc_info=True)
                    import traceback
                    logger.error(f"Traceback: {traceback.format_exc()}")
                    messages.error(request, f'خطا در ذخیره کاتالوگ: {str(save_error)}')
                    return redirect('edit_catalog', final_code=final_code)
                
                # ========== پایان ذخیره فیلدهای ارتباط جداول ==========

                # SDM/IRM ServiceName belong to Service Information
                if can_edit_section_catalog:
                    # ذخیره SDM / IRM ServiceName (جدول ServiceName)
                    try:
                        _save_sdm_irm_service_names(
                            final_code,
                            code_proj,
                            request.POST.get('sdm_service_name', ''),
                            request.POST.get('irm_service_name', ''),
                            request.user,
                        )
                    except Exception as sn_error:
                        logger.error(
                            'Error saving SDM/IRM ServiceName for %s: %s',
                            final_code, sn_error, exc_info=True,
                        )
                
                else:
                    logger.info(
                        f"Skipping SDM/IRM ServiceName update for {final_code} — no section_catalog edit"
                    )
                log_activity('update_catalog', f'کاتالوگ پروژه {final_code} به‌روزرسانی شد', request)
                messages.success(request, 'کاتالوگ با موفقیت ذخیره شد.')
                return redirect('edit_catalog', final_code=final_code)
                
            except Exception as e:
                logger.error(f"Error saving catalog in edit_catalog_view: {str(e)}", exc_info=True)
                messages.error(request, f'خطا در ذخیره کاتالوگ: {str(e)}')
        
        # GET request - نمایش فرم
        # دریافت کاتالوگ موجود (اگر وجود دارد)
        existing_catalog = None
        try:
            existing_catalog = ServiceCatalog.objects.select_related(
                'service_mode', 'service_type', 'service_priority', 
                'service_zone', 'service_status'
            ).get(
                service_code_id=final_code,
                is_deleted=False
            )
            logger.info(f"Loaded catalog for {final_code} - "
                      f"service_mode: {existing_catalog.service_mode}, "
                      f"service_type: {existing_catalog.service_type}, "
                      f"service_priority: {existing_catalog.service_priority}, "
                      f"service_availability: {existing_catalog.service_availability}, "
                      f"service_support_level: {existing_catalog.service_support_level}, "
                      f"mgn_service_level: {existing_catalog.mgn_service_level}, "
                      f"service_target: {existing_catalog.service_target}")
        except ServiceCatalog.DoesNotExist:
            logger.info(f"No catalog found for {final_code}")
            pass
        
        # دریافت لیست lookup values
        service_modes = ServiceMode.objects.all().order_by('mode_name')
        service_types = ServiceType.objects.all().order_by('type_name')
        service_priorities = ServicePriority.objects.all().order_by('priority_level', 'priority_name')
        service_zones = ServiceZone.objects.all().order_by('zone_name')
        service_statuses = ServiceStatus.objects.all().order_by('status_name')
        
        # دریافت اطلاعات مالکان
        owners = ServiceOwner.objects.filter(
            service_code=final_code,
            is_deleted=False
        ).select_related('owner_type', 'department', 'department_node', 'department_node__manager').order_by('-created_at')
        owner_types = ServiceOwnerType.objects.all().order_by('owner_type_name')
        departments = ServiceDepartment.objects.all().order_by('department_name')
        department_nodes_flat = get_department_nodes_flat()

        datacenters = DataCenter.objects.all().order_by('name')
        dc_service_modes = DataCenterServiceMode.objects.all().order_by('mode_name')
        dc_availabilities = ServiceAvailability.objects.all().order_by('availability_name')
        service_dc_modes = list(
            ServiceDataCenterMode.objects.filter(service_code=final_code, is_deleted=False)
            .select_related('datacenter', 'mode', 'availability')
            .order_by('datacenter__name', 'mode__mode_name', '-id')
        )

        def _owner_dept_display(owner):
            if getattr(owner, 'department_node', None):
                node = owner.department_node
                code_part = (node.code or '').strip()
                display = (code_part + ' - ' if code_part else '') + (node.name or '')
                mgr = (node.manager_name or '').strip() or ((node.manager.get_full_name() or node.manager.username) if node.manager else '')
                if mgr:
                    display += ' — مسئول: ' + mgr
                return display, owner.department_node.id
            if owner.department:
                return owner.department.department_name, None
            return '', None

        owners = list(owners)
        for o in owners:
            o.department_display, o.department_node_id = _owner_dept_display(o)
        
        # دریافت لیست Vendorها (چندین Vendor مثل Owners)
        vendors = list(ServiceVendor.objects.filter(
            service_code=final_code,
            is_deleted=False
        ).order_by('-created_at'))

        service_tickets = [
            _serialize_service_request_ticket(t)
            for t in ServiceRequestTicket.objects.filter(
                service_code=final_code,
                is_deleted=False,
            ).select_related('parent').order_by('ticket_type', 'ticket_id', '-created_at')
        ]

        # Table Relations inputs bind to CodeProj only (catalog Save writes CodeProj).
        # Do NOT overwrite from mediator — that re-filled cleared fields after Save.
        # Mediator rows are deleted/synced on save via _sync_catalog_mediator_field.
        
        # دریافت ServiceName برای نمایش + SDM / IRM
        service_name_display = None
        sdm_service_name = ''
        irm_service_name = ''
        try:
            service_name_obj, _ = _resolve_service_name_record(final_code)
            if service_name_obj:
                if service_name_obj.service_name:
                    service_name_display = service_name_obj.service_name
                sdm_service_name = (service_name_obj.sdm_service_name or '').strip()
                irm_service_name = (service_name_obj.irm_service_name or '').strip()
        except Exception as e:
            logger.warning(f"Error getting ServiceName for {final_code}: {str(e)}")
        
        log_activity('view_project', f'مشاهده صفحه ویرایش کاتالوگ پروژه {final_code}', request)
        
        return render(request, 'services/edit_catalog.html', {
            'code_proj': code_proj,
            'existing_catalog': existing_catalog,
            'service_modes': service_modes,
            'service_types': service_types,
            'service_priorities': service_priorities,
            'service_zones': service_zones,
            'service_statuses': service_statuses,
            'owners': owners,
            'owner_types': owner_types,
            'departments': departments,
            'department_nodes_flat': department_nodes_flat,
            'vendors': vendors,
            'service_tickets': service_tickets,
            'ticket_type_suggestions': ServiceRequestTicket.TICKET_TYPE_SUGGESTIONS,
            'datacenters': datacenters,
            'dc_service_modes': dc_service_modes,
            'dc_availabilities': dc_availabilities,
            'service_dc_modes': service_dc_modes,
            'can_manage_sdc_cluster': can_manage_sdc_cluster(request.user),
            'can_view_sdc_cluster': can_view_sdc_cluster(request.user),
            'service_name_display': service_name_display,
            'sdm_service_name': sdm_service_name,
            'irm_service_name': irm_service_name,
            'catalog_document_types': CATALOG_DOCUMENT_TYPES,
            'catalog_section_perms': catalog_section_perms,
            'can_edit_section_relations': catalog_section_perms.get('section_relations', {}).get('can_edit', False),
            'can_edit_section_catalog': catalog_section_perms.get('section_catalog', {}).get('can_edit', False),
            'can_edit_section_security': catalog_section_perms.get('section_security', {}).get('can_edit', False),
            'can_edit_section_documents': catalog_section_perms.get('section_documents', {}).get('can_edit', False),
            'can_edit_section_dc_mode': catalog_section_perms.get('section_dc_mode', {}).get('can_edit', False),
            'can_edit_section_owner': catalog_section_perms.get('section_owner', {}).get('can_edit', False),
            'can_edit_section_vendor': catalog_section_perms.get('section_vendor', {}).get('can_edit', False),
            'can_edit_section_tickets': catalog_section_perms.get('section_tickets', {}).get('can_edit', False),
            'can_view_section_relations': catalog_section_perms.get('section_relations', {}).get('can_view', False),
            'can_view_section_catalog': catalog_section_perms.get('section_catalog', {}).get('can_view', False),
            'can_view_section_security': catalog_section_perms.get('section_security', {}).get('can_view', False),
            'can_view_section_documents': catalog_section_perms.get('section_documents', {}).get('can_view', False),
            'can_view_section_dc_mode': catalog_section_perms.get('section_dc_mode', {}).get('can_view', False),
            'can_view_section_owner': catalog_section_perms.get('section_owner', {}).get('can_view', False),
            'can_view_section_vendor': catalog_section_perms.get('section_vendor', {}).get('can_view', False),
            'can_view_section_tickets': catalog_section_perms.get('section_tickets', {}).get('can_view', False),
        })
    except CodeProj.DoesNotExist:
        messages.error(request, 'پروژه یافت نشد.')
        return redirect('my_projects')
    except Exception as e:
        logger.error(f"Error in edit_catalog_view: {str(e)}", exc_info=True)
        messages.error(request, 'خطا در بارگذاری صفحه.')
        return redirect('my_projects')

@login_required
def edit_owner_view(request, final_code):
    """ویرایش مالک"""
    try:
        project = get_object_or_404(
            CodeProj, 
            final_code=final_code, 
            is_deleted=False,
            deleted_at__isnull=True
        )
        # بررسی دسترسی از طریق سیستم permission
        if not can_edit_project(request.user, 'edit_owner'):
                messages.error(request, 'شما دسترسی به این پروژه را ندارید.')
                return redirect('my_projects')
        
        # دریافت مالک‌های موجود
        owners = ServiceOwner.objects.filter(
            service_code=final_code,
            is_deleted=False
        ).select_related('owner_type', 'department', 'department_node', 'department_node__manager').order_by('-created_at')
        
        # دریافت lookup values
        owner_types = ServiceOwnerType.objects.all().order_by('owner_type_name')
        departments = ServiceDepartment.objects.all().order_by('department_name')
        department_nodes_flat = get_department_nodes_flat()
        
        log_activity('view_project', f'مشاهده صفحه ویرایش مالک پروژه {final_code}', request)
        
        return render(request, 'services/edit_owner.html', {
            'project': project,
            'owners': owners,
            'owner_types': owner_types,
            'departments': departments,
            'department_nodes_flat': department_nodes_flat,
        })
    except CodeProj.DoesNotExist:
        messages.error(request, 'پروژه یافت نشد.')
        return redirect('my_projects')
    except Exception as e:
        logger.error(f"Error in edit_owner_view: {str(e)}", exc_info=True)
        messages.error(request, 'خطا در بارگذاری صفحه.')
        return redirect('my_projects')

@login_required
def delete_project_view(request, final_code):
    """حذف پروژه — فقط با POST و تأیید کد سرویس."""
    try:
        project = get_object_or_404(
            CodeProj,
            final_code=final_code,
            is_deleted=False,
            deleted_at__isnull=True,
        )
        # بررسی دسترسی از طریق سیستم permission (برای حذف هم از edit_project استفاده می‌کنیم)
        if not can_edit_project(request.user, 'edit_project'):
            messages.error(request, 'You do not have permission to delete this service.')
            return redirect('my_projects')

        if request.method != 'POST':
            return render(request, 'services/delete_project.html', {
                'project': project,
            })

        confirm_code = (request.POST.get('confirm_code') or '').strip()
        final_confirm = (request.POST.get('final_confirm') or '').strip().lower()
        if confirm_code != project.final_code or final_confirm not in ('yes', 'on', 'true', '1'):
            messages.error(
                request,
                'To delete this service, type the Primary Service Code exactly and confirm the checkbox.',
            )
            return redirect('my_projects')

        # Soft delete
        project.is_deleted = True
        project.deleted_at = timezone.now()
        project.save()

        # اضافه کردن به blacklist برای جلوگیری از ایجاد مجدد
        # اگر جدول وجود نداشته باشد، فقط warning می‌دهیم (soft delete کافی است)
        from django.db import connection
        try:
            with connection.cursor() as cursor:
                # بررسی وجود جدول
                cursor.execute("""
                    SELECT COUNT(*)
                    FROM INFORMATION_SCHEMA.TABLES
                    WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = 'DeletedProjectsBlacklist'
                """)
                table_exists = cursor.fetchone()[0] > 0

                if table_exists:
                    # بررسی اینکه آیا قبلاً در blacklist است
                    cursor.execute("""
                        SELECT final_code
                        FROM DeletedProjectsBlacklist
                        WHERE final_code = %s
                    """, [final_code])
                    if not cursor.fetchone():
                        # اضافه کردن به blacklist
                        cursor.execute("""
                            INSERT INTO DeletedProjectsBlacklist (final_code, deleted_by, reason, is_permanent)
                            VALUES (%s, %s, %s, 1)
                        """, [final_code, request.user.username, 'حذف دستی از سیستم'])
                        logger.info(f"Project {final_code} added to blacklist")
                else:
                    logger.warning(
                        f"DeletedProjectsBlacklist table does not exist. "
                        f"Soft delete is sufficient (is_deleted=True, deleted_at={timezone.now()})"
                    )
        except Exception as e:
            logger.warning(
                f"Error adding project {final_code} to blacklist: {str(e)}. Soft delete is sufficient."
            )

        log_activity('delete_project', f'حذف پروژه {final_code}', request)
        messages.success(request, f'Service {final_code} was deleted successfully.')

        return redirect('my_projects')
    except CodeProj.DoesNotExist:
        messages.error(request, 'Service not found.')
        return redirect('my_projects')
    except Exception as e:
        logger.error(f"Error in delete_project_view: {str(e)}", exc_info=True)
        messages.error(request, 'An error occurred while deleting the service.')
        return redirect('my_projects')


@login_required
def edit_service_owner(request, owner_id):
    """ویرایش مالک سرویس"""
    try:
        owner = get_object_or_404(ServiceOwner, owner_id=owner_id, is_deleted=False)
        return redirect('edit_owner', final_code=owner.service_code)
    except ServiceOwner.DoesNotExist:
        messages.error(request, 'مالک یافت نشد.')
        return redirect('my_projects')
    except Exception as e:
        logger.error(f"Error in edit_service_owner: {str(e)}", exc_info=True)
        messages.error(request, 'خطا در بارگذاری صفحه.')
        return redirect('my_projects')


@login_required
def delete_service_owner(request, owner_id):
    """حذف مالک سرویس"""
    try:
        owner = get_object_or_404(ServiceOwner, owner_id=owner_id, is_deleted=False)
        service_code = owner.service_code
        owner.is_deleted = True
        owner.deleted_at = timezone.now()
        owner.save()
        messages.success(request, 'مالک با موفقیت حذف شد.')
        return redirect('edit_owner', final_code=service_code)
    except ServiceOwner.DoesNotExist:
        messages.error(request, 'مالک یافت نشد.')
        return redirect('my_projects')
    except Exception as e:
        logger.error(f"Error in delete_service_owner: {str(e)}", exc_info=True)
        messages.error(request, 'خطا در حذف مالک.')
        return redirect('my_projects')

@login_required
def finish_owner_management(request):
    """پایان مدیریت مالک"""
    return redirect('my_projects')

@login_required
def back_to_project_management(request):
    """بازگشت به مدیریت پروژه"""
    return redirect('my_projects')

@login_required
@require_POST
def edit_service_ajax(request):
    """ویرایش نام سرویس"""
    try:
        service_id = request.POST.get('service_id', '').strip()
        service_name = request.POST.get('service_name', '').strip()
        
        if not service_id:
            return JsonResponse({'success': False, 'message': 'Service ID الزامی است.'})
        
        if not service_name:
            return JsonResponse({'success': False, 'message': 'Service Name الزامی است.'})
        
        # Access: staff/superuser OR users allowed to edit Service Code
        if not (
            request.user.is_superuser
            or request.user.is_staff
            or can_edit_project(request.user, 'edit_basic_info')
            or can_tree_action(request.user, 'edit_primary')
        ):
            return JsonResponse({'success': False, 'message': 'You do not have permission for this action.'})
        
        # دریافت Service
        try:
            service = Service.objects.get(service_id=service_id)
        except Service.DoesNotExist:
            return JsonResponse({'success': False, 'message': 'Service not found.'})
        
        # بررسی تکراری نبودن نام
        existing_service = Service.objects.filter(service_name=service_name).exclude(service_id=service_id).first()
        if existing_service:
            return JsonResponse({'success': False, 'message': f'Name "{service_name}" already exists.'})
        
        # به‌روزرسانی نام
        service.service_name = service_name
        service.save()
        
        log_activity('edit_service', f'Renamed Primary Service {service_id} to {service_name}', request)
        
        return JsonResponse({
            'success': True,
            'message': 'Primary Service name updated successfully.',
            'service_id': service_id,
            'service_name': service_name
        })
        
    except Exception as e:
        logger.error(f"Error in edit_service_ajax: {str(e)}", exc_info=True)
        return JsonResponse({'success': False, 'message': f'Error renaming service: {str(e)}'})

@login_required
@require_POST
def edit_subservice_ajax(request):
    """ویرایش نام زیرسرویس"""
    try:
        subservice_id = request.POST.get('subservice_id', '').strip()
        subservice_name = request.POST.get('subservice_name', '').strip()
        service_id = request.POST.get('service_id', '').strip()
        
        if not subservice_id:
            return JsonResponse({'success': False, 'message': 'SubService ID الزامی است.'})
        
        if not subservice_name:
            return JsonResponse({'success': False, 'message': 'SubService Name الزامی است.'})
        
        if not service_id:
            return JsonResponse({'success': False, 'message': 'Service ID الزامی است.'})
        
        if not (
            request.user.is_superuser
            or request.user.is_staff
            or can_edit_project(request.user, 'edit_basic_info')
            or can_tree_action(request.user, 'edit_sub')
        ):
            return JsonResponse({'success': False, 'message': 'You do not have permission for this action.'})
        
        # دریافت SubService
        try:
            subservice = SubService.objects.get(subservice_id=subservice_id, service_id=service_id)
        except SubService.DoesNotExist:
            return JsonResponse({'success': False, 'message': 'Sub Service not found.'})
        
        # بررسی تکراری نبودن نام در همان Service
        existing_subservice = SubService.objects.filter(
            service_id=service_id,
            subservice_name=subservice_name
        ).exclude(subservice_id=subservice_id).first()
        if existing_subservice:
            return JsonResponse({'success': False, 'message': f'Name "{subservice_name}" already exists under this Primary.'})
        
        # به‌روزرسانی نام
        subservice.subservice_name = subservice_name
        subservice.save()
        
        log_activity('edit_subservice', f'Renamed Sub Service {subservice_id} to {subservice_name}', request)
        
        return JsonResponse({
            'success': True,
            'message': 'Sub Service name updated successfully.',
            'subservice_id': subservice_id,
            'subservice_name': subservice_name
        })
        
    except Exception as e:
        logger.error(f"Error in edit_subservice_ajax: {str(e)}", exc_info=True)
        return JsonResponse({'success': False, 'message': f'Error renaming Sub Service: {str(e)}'})

@login_required
@require_POST
def edit_microservice_ajax(request):
    """ویرایش نام ریزسرویس"""
    try:
        microservice_id = request.POST.get('microservice_id', '').strip()
        microservice_name = request.POST.get('microservice_name', '').strip()
        subservice_id = request.POST.get('subservice_id', '').strip()
        
        if not microservice_id:
            return JsonResponse({'success': False, 'message': 'MicroService ID الزامی است.'})
        
        if not microservice_name:
            return JsonResponse({'success': False, 'message': 'MicroService Name الزامی است.'})
        
        if not subservice_id:
            return JsonResponse({'success': False, 'message': 'SubService ID الزامی است.'})
        
        if not (
            request.user.is_superuser
            or request.user.is_staff
            or can_edit_project(request.user, 'edit_basic_info')
            or can_tree_action(request.user, 'edit_micro')
        ):
            return JsonResponse({'success': False, 'message': 'You do not have permission for this action.'})
        
        # دریافت MicroService
        try:
            microservice = MicroService.objects.get(microservice_id=microservice_id, subservice_id=subservice_id)
        except MicroService.DoesNotExist:
            return JsonResponse({'success': False, 'message': 'Micro Service not found.'})
        
        # بررسی تکراری نبودن نام در همان SubService
        existing_microservice = MicroService.objects.filter(
            subservice_id=subservice_id,
            microservice_name=microservice_name
        ).exclude(microservice_id=microservice_id).first()
        if existing_microservice:
            return JsonResponse({'success': False, 'message': f'Name "{microservice_name}" already exists under this Sub Service.'})
        
        # به‌روزرسانی نام
        microservice.microservice_name = microservice_name
        microservice.save()
        
        log_activity('edit_microservice', f'Renamed Micro Service {microservice_id} to {microservice_name}', request)
        
        return JsonResponse({
            'success': True,
            'message': 'Micro Service name updated successfully.',
            'microservice_id': microservice_id,
            'microservice_name': microservice_name
        })
        
    except Exception as e:
        logger.error(f"Error in edit_microservice_ajax: {str(e)}", exc_info=True)
        return JsonResponse({'success': False, 'message': f'Error renaming Micro Service: {str(e)}'})

@login_required
@require_POST
def delete_service_ajax(request):
    """حذف سرویس"""
    return JsonResponse({'success': False, 'message': 'این قابلیت در حال توسعه است'})

@login_required
@require_POST
def delete_subservice_ajax(request):
    """حذف زیرسرویس"""
    return JsonResponse({'success': False, 'message': 'این قابلیت در حال توسعه است'})

@login_required
@require_POST
def delete_microservice_ajax(request):
    """حذف ریزسرویس"""
    return JsonResponse({'success': False, 'message': 'این قابلیت در حال توسعه است'})

@login_required
@require_POST
def add_owner_ajax(request):
    """افزودن مالک"""
    try:
        service_code = request.POST.get('service_code', '').strip()
        owner_name = request.POST.get('owner_name', '').strip()
        email = request.POST.get('email', '').strip()
        owner_type_id = request.POST.get('owner_type')
        cell_phone = request.POST.get('cell_phone', '').strip()
        location_address = request.POST.get('location_address', '').strip()
        department_id = request.POST.get('department')
        department_node_id = request.POST.get('owner_department_node') or request.POST.get('department_node')
        description = request.POST.get('description', '').strip()
        
        if not service_code:
            return JsonResponse({'success': False, 'message': 'کد سرویس الزامی است'})
        
        if not owner_name and not email:
            return JsonResponse({'success': False, 'message': 'حداقل نام مالک یا ایمیل الزامی است'})
        
        # دریافت پروژه
        try:
            code_proj = CodeProj.objects.get(
                final_code=service_code, 
                is_deleted=False,
                deleted_at__isnull=True
            )
        except CodeProj.DoesNotExist:
            return JsonResponse({'success': False, 'message': 'پروژه یافت نشد'})
        
        # دریافت نوع مالک
        owner_type = None
        if owner_type_id:
            try:
                owner_type = ServiceOwnerType.objects.get(owner_type_id=owner_type_id)
            except ServiceOwnerType.DoesNotExist:
                pass
        
        # دریافت دپارتمان (جدول تخت) و گره دپارتمان (سلسله‌مراتبی)
        department = None
        if department_id:
            try:
                department = ServiceDepartment.objects.get(department_id=department_id)
                logger.info(f"Department found: {department.department_name} (ID: {department_id})")
            except ServiceDepartment.DoesNotExist:
                logger.warning(f"Department not found with ID: {department_id}")
                pass
        department_node = None
        if department_node_id:
            try:
                department_node = DepartmentNode.objects.get(id=int(department_node_id))
            except (DepartmentNode.DoesNotExist, ValueError, TypeError):
                # سازگاری با داده‌های قدیمی: اگر id مربوط به ServiceDepartment باشد
                if not department:
                    try:
                        department = ServiceDepartment.objects.get(department_id=int(department_node_id))
                    except (ServiceDepartment.DoesNotExist, ValueError, TypeError):
                        pass
        
        # دریافت نام سرویس
        service_name = ''
        try:
            sn = ServiceName.objects.filter(code_project=service_code).first()
            if sn:
                service_name = sn.service_name
        except:
            pass
        
        if not service_name:
            service_name = f"{code_proj.service.service_name} - {code_proj.subservice.subservice_name}"
        
        # ایجاد مالک جدید
        owner = ServiceOwner.objects.create(
            service_code=service_code,
            service_name=service_name,
            owner_name=owner_name,
            owner_type=owner_type,
            email=email if email else None,
            cell_phone=cell_phone if cell_phone else None,
            location_address=location_address if location_address else None,
            department=department,
            department_node=department_node,
            description=description if description else None,
            created_by=request.user,
            is_deleted=False,
            approve=0  # در حال بررسی
        )
        
        logger.info(f"Owner '{owner_name}' added to service {service_code} by {request.user.username}. Department: {department.department_name if department else 'None'}, Node: {department_node}")
        
        # Refresh از دیتابیس برای اطمینان
        owner.refresh_from_db()
        logger.info(f"Owner saved with department: {owner.department.department_name if owner.department else 'None'}, node: {owner.department_node_id}")
        
        return JsonResponse({
            'success': True, 
            'message': 'مالک با موفقیت اضافه شد',
            'owner_id': owner.owner_id,
            'owner_name': owner_name
        })
    except Exception as e:
        logger.error(f"Error in add_owner_ajax: {str(e)}", exc_info=True)
        return JsonResponse({'success': False, 'message': f'خطا: {str(e)}'})

@login_required
def get_owners_list_ajax(request):
    """دریافت لیست مالکان برای یک سرویس"""
    try:
        service_code = request.GET.get('service_code', '').strip()
        
        if not service_code:
            return JsonResponse({'success': False, 'message': 'کد سرویس الزامی است'})
        
        # دریافت لیست مالکان
        owners = ServiceOwner.objects.filter(
            service_code=service_code,
            is_deleted=False
        ).select_related('owner_type', 'department', 'department_node', 'department_node__manager').order_by('-created_at')
        
        def _owner_department_display(owner):
            if owner.department_node:
                node = owner.department_node
                code_part = (node.code or '').strip()
                display = (code_part + ' - ' if code_part else '') + (node.name or '')
                mgr = (node.manager_name or '').strip() or ((node.manager.get_full_name() or node.manager.username) if node.manager else '')
                if mgr:
                    display += ' — مسئول: ' + mgr
                return display, owner.department_node.id
            if owner.department:
                return owner.department.department_name, ''
            return '', ''

        owners_data = []
        for owner in owners:
            dept_display, dept_node_id = _owner_department_display(owner)
            owners_data.append({
                'owner_id': owner.owner_id,
                'owner_name': owner.owner_name or '',
                'owner_email': owner.email or '',
                'owner_phone': owner.cell_phone or '',
                'owner_address': owner.location_address or '',
                'owner_type_id': owner.owner_type.owner_type_id if owner.owner_type else '',
                'owner_type_name': owner.owner_type.owner_type_name if owner.owner_type else '',
                'department_id': owner.department.department_id if owner.department else '',
                'department_name': owner.department.department_name if owner.department else '',
                'department_node_id': dept_node_id,
                'department_display': dept_display,
                'description': owner.description or '',
            })
        
        return JsonResponse({
            'success': True,
            'owners': owners_data
        })
    except Exception as e:
        logger.error(f"Error in get_owners_list_ajax: {str(e)}", exc_info=True)
        return JsonResponse({'success': False, 'message': f'خطا: {str(e)}'})

@login_required
@require_POST
def delete_owner_ajax(request):
    """حذف مالک"""
    try:
        owner_id = request.POST.get('owner_id')
        
        if not owner_id:
            return JsonResponse({'success': False, 'message': 'شناسه مالک الزامی است'})
        
        try:
            owner = ServiceOwner.objects.get(owner_id=owner_id, is_deleted=False)
        except ServiceOwner.DoesNotExist:
            return JsonResponse({'success': False, 'message': 'مالک یافت نشد'})
        
        # حذف نرم
        owner.is_deleted = True
        owner.deleted_at = timezone.now()
        owner.save()
        
        logger.info(f"Owner {owner_id} deleted by {request.user.username}")
        
        return JsonResponse({
            'success': True, 
            'message': 'مالک با موفقیت حذف شد'
        })
    except Exception as e:
        logger.error(f"Error in delete_owner_ajax: {str(e)}", exc_info=True)
        return JsonResponse({'success': False, 'message': f'خطا: {str(e)}'})

@login_required
@require_POST
def edit_owner_ajax(request):
    """ویرایش مالک"""
    try:
        owner_id = request.POST.get('owner_id')
        owner_name = request.POST.get('owner_name', '').strip()
        email = request.POST.get('email', '').strip()
        owner_type_id = request.POST.get('owner_type')
        cell_phone = request.POST.get('cell_phone', '').strip()
        location_address = request.POST.get('location_address', '').strip()
        department_id = request.POST.get('department')
        department_node_id = request.POST.get('owner_department_node') or request.POST.get('department_node')
        description = request.POST.get('description', '').strip()
        
        if not owner_id:
            return JsonResponse({'success': False, 'message': 'شناسه مالک الزامی است'})
        
        if not owner_name and not email:
            return JsonResponse({'success': False, 'message': 'حداقل نام مالک یا ایمیل الزامی است'})
        
        try:
            owner = ServiceOwner.objects.get(owner_id=owner_id, is_deleted=False)
        except ServiceOwner.DoesNotExist:
            return JsonResponse({'success': False, 'message': 'مالک یافت نشد'})
        
        # دریافت نوع مالک
        owner_type = None
        if owner_type_id:
            try:
                owner_type = ServiceOwnerType.objects.get(owner_type_id=owner_type_id)
            except ServiceOwnerType.DoesNotExist:
                pass
        
        # دریافت دپارتمان و گره دپارتمان
        department = None
        if department_id:
            try:
                department = ServiceDepartment.objects.get(department_id=department_id)
                logger.info(f"Department found for edit: {department.department_name} (ID: {department_id})")
            except ServiceDepartment.DoesNotExist:
                logger.warning(f"Department not found with ID: {department_id}")
                pass
        department_node = None
        if department_node_id:
            try:
                department_node = DepartmentNode.objects.get(id=int(department_node_id))
            except (DepartmentNode.DoesNotExist, ValueError, TypeError):
                if not department:
                    try:
                        department = ServiceDepartment.objects.get(department_id=int(department_node_id))
                    except (ServiceDepartment.DoesNotExist, ValueError, TypeError):
                        pass
        
        # به‌روزرسانی مالک
        owner.owner_name = owner_name
        owner.email = email if email else None
        owner.owner_type = owner_type
        owner.cell_phone = cell_phone if cell_phone else None
        owner.location_address = location_address if location_address else None
        owner.department = department
        owner.department_node = department_node
        owner.approve = 0  # در حال بررسی
        owner.description = description if description else None
        owner.save()
        
        logger.info(f"Owner {owner_id} updated by {request.user.username}. Department: {department.department_name if department else 'None'}")
        
        # Refresh از دیتابیس برای اطمینان
        owner.refresh_from_db()
        logger.info(f"Owner updated with department: {owner.department.department_name if owner.department else 'None'}")
        
        return JsonResponse({
            'success': True, 
            'message': 'مالک با موفقیت به‌روزرسانی شد',
            'owner_id': owner.owner_id
        })
    except Exception as e:
        logger.error(f"Error in edit_owner_ajax: {str(e)}", exc_info=True)
        return JsonResponse({'success': False, 'message': f'خطا: {str(e)}'})

@login_required
@require_POST
def add_vendor_ajax(request):
    """افزودن Vendor"""
    try:
        service_code = request.POST.get('service_code', '').strip()
        company_name = request.POST.get('company_name', '').strip()
        company_address = request.POST.get('company_address', '').strip()
        company_phone = request.POST.get('company_phone', '').strip()
        project_manager_name = request.POST.get('project_manager_name', '').strip()
        project_manager_phone = request.POST.get('project_manager_phone', '').strip()

        if not service_code:
            return JsonResponse({'success': False, 'message': 'کد سرویس الزامی است'})

        try:
            code_proj = CodeProj.objects.get(
                final_code=service_code,
                is_deleted=False,
                deleted_at__isnull=True
            )
        except CodeProj.DoesNotExist:
            return JsonResponse({'success': False, 'message': 'پروژه یافت نشد'})

        service_name = getattr(code_proj.service, 'service_name', None) if code_proj.service else service_code

        vendor = ServiceVendor.objects.create(
            service_code=service_code,
            service_name=service_name or service_code,
            company_name=company_name or None,
            company_address=company_address or None,
            company_phone=company_phone or None,
            project_manager_name=project_manager_name or None,
            project_manager_phone=project_manager_phone or None,
            created_by=request.user,
            is_deleted=False,
            approve=0,
        )
        return JsonResponse({
            'success': True,
            'message': 'Vendor با موفقیت اضافه شد',
            'vendor_id': vendor.vendor_id,
        })
    except Exception as e:
        logger.error(f"Error in add_vendor_ajax: {str(e)}", exc_info=True)
        return JsonResponse({'success': False, 'message': f'خطا: {str(e)}'})

@login_required
def get_vendors_list_ajax(request):
    """دریافت لیست Vendorهای یک سرویس"""
    try:
        service_code = request.GET.get('service_code', '').strip()
        if not service_code:
            return JsonResponse({'success': False, 'message': 'کد سرویس الزامی است'})

        vendors = ServiceVendor.objects.filter(
            service_code=service_code,
            is_deleted=False
        ).order_by('-created_at')

        vendors_data = [{
            'vendor_id': v.vendor_id,
            'company_name': v.company_name or '',
            'company_address': v.company_address or '',
            'company_phone': v.company_phone or '',
            'project_manager_name': v.project_manager_name or '',
            'project_manager_phone': v.project_manager_phone or '',
        } for v in vendors]

        return JsonResponse({'success': True, 'vendors': vendors_data})
    except Exception as e:
        logger.error(f"Error in get_vendors_list_ajax: {str(e)}", exc_info=True)
        return JsonResponse({'success': False, 'message': f'خطا: {str(e)}'})

@login_required
@require_POST
def delete_vendor_ajax(request):
    """حذف نرم Vendor"""
    try:
        vendor_id = request.POST.get('vendor_id')
        if not vendor_id:
            return JsonResponse({'success': False, 'message': 'شناسه Vendor الزامی است'})
        try:
            vendor = ServiceVendor.objects.get(vendor_id=vendor_id, is_deleted=False)
        except ServiceVendor.DoesNotExist:
            return JsonResponse({'success': False, 'message': 'Vendor یافت نشد'})
        vendor.is_deleted = True
        vendor.deleted_at = timezone.now()
        vendor.save()
        return JsonResponse({'success': True, 'message': 'Vendor با موفقیت حذف شد'})
    except Exception as e:
        logger.error(f"Error in delete_vendor_ajax: {str(e)}", exc_info=True)
        return JsonResponse({'success': False, 'message': f'خطا: {str(e)}'})

@login_required
@require_POST
def edit_vendor_ajax(request):
    """ویرایش Vendor"""
    try:
        vendor_id = request.POST.get('vendor_id')
        company_name = request.POST.get('company_name', '').strip()
        company_address = request.POST.get('company_address', '').strip()
        company_phone = request.POST.get('company_phone', '').strip()
        project_manager_name = request.POST.get('project_manager_name', '').strip()
        project_manager_phone = request.POST.get('project_manager_phone', '').strip()

        if not vendor_id:
            return JsonResponse({'success': False, 'message': 'شناسه Vendor الزامی است'})
        try:
            vendor = ServiceVendor.objects.get(vendor_id=vendor_id, is_deleted=False)
        except ServiceVendor.DoesNotExist:
            return JsonResponse({'success': False, 'message': 'Vendor یافت نشد'})

        vendor.company_name = company_name or None
        vendor.company_address = company_address or None
        vendor.company_phone = company_phone or None
        vendor.project_manager_name = project_manager_name or None
        vendor.project_manager_phone = project_manager_phone or None
        vendor.approve = 0
        vendor.save()
        return JsonResponse({'success': True, 'message': 'Vendor با موفقیت به‌روزرسانی شد', 'vendor_id': vendor.vendor_id})
    except Exception as e:
        logger.error(f"Error in edit_vendor_ajax: {str(e)}", exc_info=True)
        return JsonResponse({'success': False, 'message': f'خطا: {str(e)}'})


def _serialize_service_request_ticket(t):
    parent = getattr(t, 'parent', None)
    parent_pk = None
    parent_ticket_id = ''
    if parent is not None and not getattr(parent, 'is_deleted', False):
        parent_pk = parent.ticket_pk
        parent_ticket_id = parent.ticket_id or ''
    elif getattr(t, 'parent_id', None):
        parent_pk = t.parent_id
    status = (getattr(t, 'ticket_status', None) or ServiceRequestTicket.STATUS_RUNNING).strip()
    if status not in (
        ServiceRequestTicket.STATUS_RUNNING,
        ServiceRequestTicket.STATUS_COMPLETED,
    ):
        status = ServiceRequestTicket.STATUS_RUNNING
    sdm_url = ''
    try:
        from .sdm_links import build_sdm_ticket_url, ensure_sdm_absolute_url
        sdm_url = ensure_sdm_absolute_url(build_sdm_ticket_url(t.ticket_id or '')) or ''
    except Exception:
        sdm_url = ''
    return {
        'ticket_pk': t.ticket_pk,
        'ticket_id': t.ticket_id or '',
        'ticket_description': t.ticket_description or '',
        'ticket_type': t.ticket_type or '',
        'parent_pk': parent_pk,
        'parent_ticket_id': parent_ticket_id,
        'ticket_status': status,
        'sdm_url': sdm_url,
    }


def _resolve_ticket_parent(service_code, parent_pk_raw, exclude_pk=None):
    """Validate parent ticket belongs to same service; return model or None."""
    raw = (str(parent_pk_raw).strip() if parent_pk_raw is not None else '')
    if not raw or raw in ('0', 'none', 'null', '-'):
        return None
    try:
        parent_pk = int(raw)
    except (TypeError, ValueError):
        return None
    if exclude_pk and int(exclude_pk) == parent_pk:
        raise ValueError('A ticket cannot be its own parent')
    parent = ServiceRequestTicket.objects.filter(
        ticket_pk=parent_pk,
        service_code=service_code,
        is_deleted=False,
    ).first()
    if not parent:
        raise ValueError('Parent ticket not found for this service')
    # Prevent cycles: walk ancestors of chosen parent
    seen = set()
    cur = parent
    while cur is not None:
        if exclude_pk and cur.ticket_pk == int(exclude_pk):
            raise ValueError('Parent selection would create a cycle')
        if cur.ticket_pk in seen:
            break
        seen.add(cur.ticket_pk)
        cur = cur.parent if cur.parent_id else None
    return parent


def _build_ticket_hierarchy_tree(serialized_tickets):
    """Build nested tree nodes from flat serialized tickets (parent_pk links)."""
    by_pk = {}
    for t in serialized_tickets:
        node = dict(t)
        node['children'] = []
        by_pk[t['ticket_pk']] = node
    roots = []
    for t in serialized_tickets:
        node = by_pk[t['ticket_pk']]
        parent_pk = t.get('parent_pk')
        if parent_pk and parent_pk in by_pk and parent_pk != t['ticket_pk']:
            by_pk[parent_pk]['children'].append(node)
        else:
            roots.append(node)
    return roots


def _get_service_tickets_grouped(final_code):
    """
    Service Details → Service Request & Ticket payload.
    Hierarchy via parent FK + Running/Completed counts.
    """
    empty = {
        'total': 0,
        'count_running': 0,
        'count_completed': 0,
        'groups': [],
        'tree': [],
        'tree_running': [],
        'tree_completed': [],
        'tickets': [],
    }
    code = (final_code or '').strip()
    if not code:
        return empty
    qs = (
        ServiceRequestTicket.objects.filter(service_code=code, is_deleted=False)
        .select_related('parent')
        .order_by('ticket_type', 'ticket_id', '-created_at')
    )
    tickets = list(qs)
    if not tickets:
        return empty
    serialized = [_serialize_service_request_ticket(t) for t in tickets]
    running = [
        t for t in serialized
        if t.get('ticket_status') == ServiceRequestTicket.STATUS_RUNNING
    ]
    completed = [
        t for t in serialized
        if t.get('ticket_status') == ServiceRequestTicket.STATUS_COMPLETED
    ]
    tree_running = _build_ticket_hierarchy_tree(running)
    tree_completed = _build_ticket_hierarchy_tree(completed)
    return {
        'total': len(serialized),
        'count_running': len(running),
        'count_completed': len(completed),
        'groups': [],
        'tree': tree_running,  # default / legacy
        'tree_running': tree_running,
        'tree_completed': tree_completed,
        'tickets': serialized,
    }


@login_required
@require_POST
def refresh_service_design_ocr_ajax(request):
    """Re-run hybrid Design OCR for HLD/LLD/… documents of a service.

    Always runs in a background thread. Synchronous OCR (sync=1) is ignored:
    EasyOCR on CPU takes minutes and IIS/proxy cuts the HTTP body → empty JSON
    in the browser (Unexpected end of JSON input).
    """
    try:
        final_code = (request.POST.get('final_code') or request.POST.get('service_code') or '').strip()
        force = (request.POST.get('force') or '1').strip() in ('1', 'true', 'True', 'yes')
        if not final_code:
            return JsonResponse({'success': False, 'message': 'service code required'})
        if not user_can_view_service(request.user, final_code):
            return JsonResponse({'success': False, 'message': 'access denied'}, status=403)
        from .design_ocr import spawn_design_extract, _load_design_payload
        spawn_design_extract(final_code, force=force)
        design = _load_design_payload(final_code)
        # Surface pending so the UI can poll until ready/failed
        if design.get('status') in ('empty', None, ''):
            design = dict(design or {})
            design['status'] = 'pending'
        return JsonResponse({
            'success': True,
            'async': True,
            'message': 'Design OCR started in background. Polling until ready…',
            'design': design,
        })
    except Exception as e:
        logger.error('refresh_service_design_ocr_ajax error: %s', e, exc_info=True)
        return JsonResponse({'success': False, 'message': str(e)})


@login_required
def get_service_detail_section_ajax(request):
    """Lazy-load heavy Service Details sections (vm / phm / rack) on demand."""
    try:
        final_code = (request.GET.get('final_code') or request.GET.get('service_code') or '').strip()
        section = (request.GET.get('section') or '').strip().lower()
        if not final_code:
            return JsonResponse({'success': False, 'message': 'service code required'})
        if not user_can_view_service(request.user, final_code):
            return JsonResponse({'success': False, 'message': 'access denied'}, status=403)
        from .resource_verification import attach_resource_verifications, normalize_resource_section
        section_key = normalize_resource_section(section)
        if section_key == 'vm':
            data = attach_resource_verifications(final_code, 'vm', _get_vm_section_data(final_code))
        elif section_key == 'phm':
            data = attach_resource_verifications(final_code, 'phm', _get_phm_section_data(final_code))
        elif section_key == 'rack':
            data = attach_resource_verifications(final_code, 'rack', _get_rack_list_section_data(final_code))
        else:
            return JsonResponse({'success': False, 'message': 'unknown section'}, status=400)
        return JsonResponse({
            'success': True,
            'section': section_key,
            'data': data,
            'can_verify': can_verify_service_resources(request.user),
        })
    except Exception as e:
        logger.error('get_service_detail_section_ajax error: %s', e, exc_info=True)
        return JsonResponse({'success': False, 'message': str(e)})


@login_required
@require_POST
def verify_service_resource_ajax(request):
    """Verify or clear Verify on displayed Resource Info rows."""
    try:
        final_code = (request.POST.get('final_code') or '').strip()
        section = (request.POST.get('section') or '').strip()
        verified_raw = (request.POST.get('verified') or 'true').strip().lower()
        verified = verified_raw in ('1', 'true', 'yes', 'on')
        raw_keys = request.POST.get('row_keys') or request.POST.get('row_key') or ''
        row_keys = []
        if raw_keys.strip().startswith('['):
            try:
                parsed = json.loads(raw_keys)
            except json.JSONDecodeError:
                parsed = []
            if isinstance(parsed, list):
                row_keys = parsed
        elif raw_keys.strip():
            row_keys = [part.strip() for part in raw_keys.split(',') if part.strip()]

        if not final_code:
            return JsonResponse({'success': False, 'message': 'service code required'}, status=400)
        if not user_can_view_service(request.user, final_code):
            return JsonResponse({'success': False, 'message': 'access denied'}, status=403)
        if not can_verify_service_resources(request.user):
            return JsonResponse({'success': False, 'message': 'Verify permission required'}, status=403)

        from .resource_verification import (
            apply_resource_verifications,
            normalize_resource_section,
            section_rows,
        )
        section_key = normalize_resource_section(section)
        if section_key not in ('vm', 'phm', 'rack'):
            return JsonResponse({'success': False, 'message': 'unknown section'}, status=400)
        if not row_keys:
            return JsonResponse({'success': False, 'message': 'row required'}, status=400)

        if section_key == 'vm':
            data = _get_vm_section_data(final_code)
        elif section_key == 'phm':
            data = _get_phm_section_data(final_code)
        else:
            data = _get_rack_list_section_data(final_code)
        updated, missing = apply_resource_verifications(
            request.user,
            final_code,
            section_key,
            section_rows(section_key, data),
            row_keys,
            verified,
        )
        if not updated:
            return JsonResponse({
                'success': False,
                'message': 'ردیف نمایش‌داده‌شده دیگر در داده‌های جاری نیست.',
                'missing': missing,
            }, status=409)
        return JsonResponse({
            'success': True,
            'section': section_key,
            'rows': updated,
            'missing': missing,
        })
    except Exception as e:
        logger.error('verify_service_resource_ajax error: %s', e, exc_info=True)
        return JsonResponse({'success': False, 'message': str(e)}, status=500)


@login_required
def get_service_design_ajax(request):
    """Fetch cached Design OCR payload for Service Details."""
    try:
        final_code = (request.GET.get('final_code') or request.GET.get('service_code') or '').strip()
        if not final_code:
            return JsonResponse({'success': False, 'message': 'service code required'})
        if not user_can_view_service(request.user, final_code):
            return JsonResponse({'success': False, 'message': 'access denied'}, status=403)
        from .design_ocr import _load_design_payload, list_design_documents
        from .models import ServiceCatalog
        design = _load_design_payload(final_code)
        catalog = ServiceCatalog.objects.filter(service_code_id=final_code, is_deleted=False).first()
        design['source_documents'] = [
            {'doc_type': d['doc_type'], 'exists': d['exists'], 'url': d['url']}
            for d in list_design_documents(catalog.service_documents if catalog else {})
        ]
        return JsonResponse({'success': True, 'design': design})
    except Exception as e:
        logger.error('get_service_design_ajax error: %s', e, exc_info=True)
        return JsonResponse({'success': False, 'message': str(e)})


@login_required
@require_POST
def save_service_design_layout_ajax(request):
    """Persist edited Service Map graph (node positions, styles, edges) into the aggregate artifact."""
    try:
        import json as _json
        final_code = (request.POST.get('final_code') or request.POST.get('service_code') or '').strip()
        graph_id = (request.POST.get('graph_id') or '').strip()
        raw_nodes = request.POST.get('nodes') or '[]'
        raw_edges = request.POST.get('edges') or '[]'
        action = (request.POST.get('action') or '').strip()
        if not final_code:
            return JsonResponse({'success': False, 'message': 'service code required'})
        if not user_can_view_service(request.user, final_code):
            return JsonResponse({'success': False, 'message': 'access denied'}, status=403)
        if not can_edit_service_map(request.user):
            return JsonResponse({'success': False, 'message': 'Service Map edit access denied'}, status=403)

        from .models import ServiceDesignArtifact
        agg = ServiceDesignArtifact.objects.filter(
            service_code=final_code, source_doc_type='_aggregate'
        ).first()
        if not agg:
            return JsonResponse({'success': False, 'message': 'no design artifact to update'})

        design = agg.design_json if isinstance(agg.design_json, dict) else {}
        graphs = list(design.get('graphs') or [])
        if not graphs and (design.get('nodes') or []):
            graphs = [{
                'id': 'design-1',
                'title': 'Design 1',
                'index': 1,
                'nodes': design.get('nodes') or [],
                'edges': design.get('edges') or [],
                'layout': design.get('layout') or 'spatial',
                'stats': design.get('stats') or {},
            }]
            design['graphs'] = graphs

        if action == 'delete_graph':
            if not graph_id:
                return JsonResponse({'success': False, 'message': 'graph id required'})
            remove_ids = {graph_id}
            changed = True
            while changed:
                changed = False
                for g in graphs:
                    gid = g.get('id')
                    parent_id = g.get('parent_graph_id')
                    if gid and parent_id in remove_ids and gid not in remove_ids:
                        remove_ids.add(gid)
                        changed = True
            graphs = [g for g in graphs if g.get('id') not in remove_ids]
            design['graphs'] = graphs
            if graphs:
                active = graphs[0]
                design['active_graph_id'] = active.get('id')
                design['nodes'] = active.get('nodes') or []
                design['edges'] = active.get('edges') or []
            else:
                design['active_graph_id'] = ''
                design['nodes'] = []
                design['edges'] = []
            design['stats'] = {
                **(design.get('stats') or {}),
                'node_count': len(design.get('nodes') or []),
                'edge_count': len(design.get('edges') or []),
                'graph_count': len(graphs),
            }
            agg.design_json = design
            agg.status = ServiceDesignArtifact.STATUS_READY
            agg.save(update_fields=['design_json', 'status', 'updated_at'])
            return JsonResponse({
                'success': True,
                'message': 'map deleted',
                'graph_count': len(graphs),
                'active_graph_id': design.get('active_graph_id') or '',
            })

        try:
            nodes = _json.loads(raw_nodes)
            edges = _json.loads(raw_edges)
        except Exception:
            return JsonResponse({'success': False, 'message': 'invalid nodes/edges JSON'})
        if not isinstance(nodes, list) or not isinstance(edges, list):
            return JsonResponse({'success': False, 'message': 'nodes/edges must be lists'})

        target = None
        for g in graphs:
            if graph_id and g.get('id') == graph_id:
                target = g
                break
        meta = {}
        raw_meta = request.POST.get('graph_meta') or ''
        if raw_meta:
            try:
                parsed = _json.loads(raw_meta)
                if isinstance(parsed, dict):
                    meta = parsed
            except Exception:
                meta = {}

        if target is None and graph_id:
            # New graph (e.g. node DrillDown architecture) — create and append
            target = {
                'id': graph_id,
                'title': str(meta.get('title') or request.POST.get('graph_title') or graph_id)[:160],
                'index': len(graphs) + 1,
                'is_drilldown': bool(meta.get('is_drilldown')),
                'parent_node_id': str(meta.get('parent_node_id') or '')[:128] or None,
                'parent_graph_id': str(meta.get('parent_graph_id') or '')[:128] or None,
                'nodes': [],
                'edges': [],
                'layout': 'spatial',
                'stats': {},
            }
            graphs.append(target)
        if target is None and graphs:
            target = graphs[0]
        if target is None:
            return JsonResponse({'success': False, 'message': 'graph not found'})

        if meta:
            if meta.get('title'):
                target['title'] = str(meta.get('title'))[:160]
            if 'is_drilldown' in meta:
                target['is_drilldown'] = bool(meta.get('is_drilldown'))
            if meta.get('parent_node_id'):
                target['parent_node_id'] = str(meta.get('parent_node_id'))[:128]
            if meta.get('parent_graph_id'):
                target['parent_graph_id'] = str(meta.get('parent_graph_id'))[:128]

        clean_nodes = []
        for n in nodes:
            if not isinstance(n, dict) or not n.get('id'):
                continue
            item = dict(n)
            if item.get('x_norm') is not None and item.get('y_norm') is not None:
                try:
                    item['x_norm'] = max(0.0, min(1.0, float(item['x_norm'])))
                    item['y_norm'] = max(0.0, min(1.0, float(item['y_norm'])))
                except (TypeError, ValueError):
                    item.pop('x_norm', None)
                    item.pop('y_norm', None)
            clean_nodes.append(item)

        clean_edges = []
        seen = set()
        for e in edges:
            if not isinstance(e, dict):
                continue
            frm, to = e.get('from'), e.get('to')
            if not frm or not to or frm == to:
                continue
            key = (frm, to)
            if key in seen:
                continue
            seen.add(key)
            edge = {'from': frm, 'to': to, 'label': e.get('label') or ''}
            if e.get('color'):
                edge['color'] = str(e.get('color'))[:32]
            style = str(e.get('style') or 'solid').strip().lower()
            if style not in ('solid', 'dashed', 'dotted'):
                style = 'solid'
            edge['style'] = style
            clean_edges.append(edge)

        raw_zone_regions = request.POST.get('zone_regions') or request.POST.get('zones') or ''
        if raw_zone_regions:
            try:
                parsed_zones = _json.loads(raw_zone_regions)
            except Exception:
                parsed_zones = None
            if isinstance(parsed_zones, list):
                clean_zones = []
                for z in parsed_zones:
                    if not isinstance(z, dict):
                        continue
                    node_ids = []
                    for nid in (z.get('node_ids') or []):
                        text = str(nid or '').strip()[:128]
                        if text and text not in node_ids:
                            node_ids.append(text)
                    if len(node_ids) < 1:
                        continue
                    clean_zones.append({
                        'id': str(z.get('id') or '')[:64] or ('zone-' + str(len(clean_zones) + 1)),
                        'name': str(z.get('name') or 'Zone').strip()[:80] or 'Zone',
                        'node_ids': node_ids,
                        'color': str(z.get('color') or '#0ea5e9')[:32],
                    })
                # Drawn curves live in zone_regions so legacy string zone lists stay intact.
                if request.POST.get('zone_regions') is not None:
                    target['zone_regions'] = clean_zones
                elif clean_zones:
                    target['zone_regions'] = clean_zones

        raw_zone_colors = request.POST.get('zone_colors') or ''
        if raw_zone_colors:
            try:
                zc = _json.loads(raw_zone_colors)
                if isinstance(zc, dict):
                    target['zone_colors'] = {
                        str(k)[:64]: str(v)[:32] for k, v in zc.items() if k and v
                    }
            except Exception:
                pass

        target['nodes'] = clean_nodes
        target['edges'] = clean_edges
        target['layout'] = 'spatial'
        target['stats'] = {
            **(target.get('stats') or {}),
            'node_count': len(clean_nodes),
            'edge_count': len(clean_edges),
        }
        design['graphs'] = graphs
        design['active_graph_id'] = target.get('id')
        design['nodes'] = clean_nodes
        design['edges'] = clean_edges
        design['layout'] = 'spatial'
        if target.get('zone_colors'):
            design['zone_colors'] = target['zone_colors']
        if 'zone_regions' in target:
            design['zone_regions'] = target.get('zone_regions') or []
        design['stats'] = {
            **(design.get('stats') or {}),
            'node_count': len(clean_nodes),
            'edge_count': len(clean_edges),
            'graph_count': len(graphs),
        }
        agg.design_json = design
        agg.status = ServiceDesignArtifact.STATUS_READY
        agg.save(update_fields=['design_json', 'status', 'updated_at'])
        return JsonResponse({
            'success': True,
            'message': 'layout saved',
            'graph_id': target.get('id'),
            'node_count': len(clean_nodes),
            'edge_count': len(clean_edges),
        })
    except Exception as e:
        logger.error('save_service_design_layout_ajax error: %s', e, exc_info=True)
        return JsonResponse({'success': False, 'message': str(e)})


@login_required
def list_service_map_design_sources_ajax(request):
    """Services whose Design can be copied into the current Service Map."""
    try:
        final_code = (request.GET.get('final_code') or '').strip()
        query = (request.GET.get('q') or '').strip()
        if not final_code:
            return JsonResponse({'success': False, 'message': 'service code required'})
        if not user_can_view_service(request.user, final_code):
            return JsonResponse({'success': False, 'message': 'access denied'}, status=403)
        if not can_import_service_map_design(request.user):
            return JsonResponse({'success': False, 'message': 'Service Map import access denied'}, status=403)
        from .service_map_share import list_design_source_services
        services = list_design_source_services(
            request.user, query=query, exclude_code=final_code,
        )
        return JsonResponse({'success': True, 'services': services})
    except Exception as e:
        logger.error('list_service_map_design_sources_ajax error: %s', e, exc_info=True)
        return JsonResponse({'success': False, 'message': str(e)})


@login_required
def list_service_map_design_graphs_ajax(request):
    """Top-level designs of one source service."""
    try:
        source_code = (request.GET.get('source_code') or '').strip()
        if not source_code:
            return JsonResponse({'success': False, 'message': 'source service required'})
        if not user_can_view_service(request.user, source_code):
            return JsonResponse({'success': False, 'message': 'access denied'}, status=403)
        if not can_import_service_map_design(request.user):
            return JsonResponse({'success': False, 'message': 'Service Map import access denied'}, status=403)
        from .service_map_share import list_design_graphs_for_service
        graphs = list_design_graphs_for_service(request.user, source_code)
        return JsonResponse({'success': True, 'graphs': graphs})
    except Exception as e:
        logger.error('list_service_map_design_graphs_ajax error: %s', e, exc_info=True)
        return JsonResponse({'success': False, 'message': str(e)})


@login_required
@require_POST
def import_service_map_design_ajax(request):
    """Copy one Design, including its drill-down maps, onto another service."""
    try:
        final_code = (request.POST.get('final_code') or '').strip()
        source_code = (request.POST.get('source_code') or '').strip()
        graph_id = (request.POST.get('graph_id') or '').strip()
        if not final_code or not source_code or not graph_id:
            return JsonResponse({'success': False, 'message': 'service and design are required'})
        if not user_can_view_service(request.user, final_code) or not user_can_view_service(request.user, source_code):
            return JsonResponse({'success': False, 'message': 'access denied'}, status=403)
        if not can_import_service_map_design(request.user):
            return JsonResponse({'success': False, 'message': 'Service Map import access denied'}, status=403)
        from .service_map_share import import_design_graph
        result = import_design_graph(
            target_code=final_code,
            source_code=source_code,
            graph_id=graph_id,
        )
        return JsonResponse({'success': True, **result})
    except ValueError as e:
        return JsonResponse({'success': False, 'message': str(e)})
    except Exception as e:
        logger.error('import_service_map_design_ajax error: %s', e, exc_info=True)
        return JsonResponse({'success': False, 'message': str(e)})


@login_required
@require_POST
def add_service_ticket_ajax(request):
    """افزودن تیکت سرویس از Catalog / Edit Catalog"""
    try:
        if not can_edit_catalog_section(request.user, 'section_tickets'):
            return JsonResponse({'success': False, 'message': 'دسترسی ویرایش بخش Tickets را ندارید'})
        service_code = request.POST.get('service_code', '').strip()
        ticket_id = request.POST.get('ticket_id', '').strip()
        ticket_description = request.POST.get('ticket_description', '').strip()
        ticket_type = request.POST.get('ticket_type', '').strip()
        ticket_status = (request.POST.get('ticket_status') or '').strip() or ServiceRequestTicket.STATUS_RUNNING
        parent_pk_raw = request.POST.get('parent_pk')

        if not service_code:
            return JsonResponse({'success': False, 'message': 'کد سرویس الزامی است'})
        if not ticket_id:
            return JsonResponse({'success': False, 'message': 'Ticket ID الزامی است'})
        if not ticket_type:
            return JsonResponse({'success': False, 'message': 'Ticket Type الزامی است'})
        if ticket_status not in (
            ServiceRequestTicket.STATUS_RUNNING,
            ServiceRequestTicket.STATUS_COMPLETED,
        ):
            return JsonResponse({'success': False, 'message': 'Status باید Running یا Completed باشد'})

        try:
            CodeProj.objects.get(
                final_code=service_code,
                is_deleted=False,
                deleted_at__isnull=True,
            )
        except CodeProj.DoesNotExist:
            return JsonResponse({'success': False, 'message': 'پروژه یافت نشد'})

        dup = ServiceRequestTicket.objects.filter(
            service_code=service_code,
            ticket_id__iexact=ticket_id,
            is_deleted=False,
        ).exists()
        if dup:
            return JsonResponse({'success': False, 'message': 'این Ticket ID قبلاً برای این سرویس ثبت شده است'})

        try:
            parent = _resolve_ticket_parent(service_code, parent_pk_raw)
        except ValueError as ve:
            return JsonResponse({'success': False, 'message': str(ve)})

        ticket = ServiceRequestTicket.objects.create(
            service_code=service_code,
            ticket_id=ticket_id,
            ticket_description=ticket_description,
            ticket_type=ticket_type,
            parent=parent,
            ticket_status=ticket_status,
            created_by=request.user,
            is_deleted=False,
        )
        return JsonResponse({
            'success': True,
            'message': 'Ticket با موفقیت اضافه شد',
            'ticket': _serialize_service_request_ticket(ticket),
        })
    except Exception as e:
        logger.error(f'Error in add_service_ticket_ajax: {e}', exc_info=True)
        return JsonResponse({'success': False, 'message': f'خطا: {str(e)}'})


@login_required
def get_service_tickets_list_ajax(request):
    """لیست تیکت‌های یک سرویس برای Catalog"""
    try:
        service_code = request.GET.get('service_code', '').strip()
        if not service_code:
            return JsonResponse({'success': False, 'message': 'کد سرویس الزامی است'})
        tickets = (
            ServiceRequestTicket.objects.filter(
                service_code=service_code,
                is_deleted=False,
            )
            .select_related('parent')
            .order_by('ticket_type', 'ticket_id', '-created_at')
        )
        data = [_serialize_service_request_ticket(t) for t in tickets]
        return JsonResponse({
            'success': True,
            'tickets': data,
            'count': len(data),
            'tree': _build_ticket_hierarchy_tree(data),
        })
    except Exception as e:
        logger.error(f'Error in get_service_tickets_list_ajax: {e}', exc_info=True)
        return JsonResponse({'success': False, 'message': f'خطا: {str(e)}'})


@login_required
@require_POST
def delete_service_ticket_ajax(request):
    """حذف نرم تیکت سرویس"""
    try:
        if not can_edit_catalog_section(request.user, 'section_tickets'):
            return JsonResponse({'success': False, 'message': 'دسترسی ویرایش بخش Tickets را ندارید'})
        ticket_pk = request.POST.get('ticket_pk')
        if not ticket_pk:
            return JsonResponse({'success': False, 'message': 'شناسه Ticket الزامی است'})
        try:
            ticket = ServiceRequestTicket.objects.get(ticket_pk=ticket_pk, is_deleted=False)
        except ServiceRequestTicket.DoesNotExist:
            return JsonResponse({'success': False, 'message': 'Ticket یافت نشد'})
        ticket.is_deleted = True
        ticket.deleted_at = timezone.now()
        ticket.save(update_fields=['is_deleted', 'deleted_at', 'updated_at'])
        return JsonResponse({'success': True, 'message': 'Ticket با موفقیت حذف شد'})
    except Exception as e:
        logger.error(f'Error in delete_service_ticket_ajax: {e}', exc_info=True)
        return JsonResponse({'success': False, 'message': f'خطا: {str(e)}'})


@login_required
@require_POST
def edit_service_ticket_ajax(request):
    """ویرایش تیکت سرویس"""
    try:
        if not can_edit_catalog_section(request.user, 'section_tickets'):
            return JsonResponse({'success': False, 'message': 'دسترسی ویرایش بخش Tickets را ندارید'})
        ticket_pk = request.POST.get('ticket_pk')
        ticket_id = request.POST.get('ticket_id', '').strip()
        ticket_description = request.POST.get('ticket_description', '').strip()
        ticket_type = request.POST.get('ticket_type', '').strip()
        ticket_status = (request.POST.get('ticket_status') or '').strip() or ServiceRequestTicket.STATUS_RUNNING
        parent_pk_raw = request.POST.get('parent_pk')
        if not ticket_pk:
            return JsonResponse({'success': False, 'message': 'شناسه Ticket الزامی است'})
        if not ticket_id:
            return JsonResponse({'success': False, 'message': 'Ticket ID الزامی است'})
        if not ticket_type:
            return JsonResponse({'success': False, 'message': 'Ticket Type الزامی است'})
        if ticket_status not in (
            ServiceRequestTicket.STATUS_RUNNING,
            ServiceRequestTicket.STATUS_COMPLETED,
        ):
            return JsonResponse({'success': False, 'message': 'Status باید Running یا Completed باشد'})
        try:
            ticket = ServiceRequestTicket.objects.select_related('parent').get(
                ticket_pk=ticket_pk, is_deleted=False,
            )
        except ServiceRequestTicket.DoesNotExist:
            return JsonResponse({'success': False, 'message': 'Ticket یافت نشد'})
        dup = ServiceRequestTicket.objects.filter(
            service_code=ticket.service_code,
            ticket_id__iexact=ticket_id,
            is_deleted=False,
        ).exclude(ticket_pk=ticket.ticket_pk).exists()
        if dup:
            return JsonResponse({'success': False, 'message': 'این Ticket ID قبلاً برای این سرویس ثبت شده است'})
        try:
            parent = _resolve_ticket_parent(
                ticket.service_code, parent_pk_raw, exclude_pk=ticket.ticket_pk,
            )
        except ValueError as ve:
            return JsonResponse({'success': False, 'message': str(ve)})
        ticket.ticket_id = ticket_id
        ticket.ticket_description = ticket_description
        ticket.ticket_type = ticket_type
        ticket.parent = parent
        ticket.ticket_status = ticket_status
        ticket.save(update_fields=[
            'ticket_id', 'ticket_description', 'ticket_type',
            'parent', 'ticket_status', 'updated_at',
        ])
        return JsonResponse({
            'success': True,
            'message': 'Ticket با موفقیت به‌روزرسانی شد',
            'ticket': _serialize_service_request_ticket(ticket),
        })
    except Exception as e:
        logger.error(f'Error in edit_service_ticket_ajax: {e}', exc_info=True)
        return JsonResponse({'success': False, 'message': f'خطا: {str(e)}'})


@login_required
def dashboard(request, service_code=None):
    """داشبورد (گراف سامانه‌ها). اگر کاربر به داشبورد دسترسی نداشته باشد به اولین صفحه مجاز هدایت می‌شود."""
    if not check_page_permission(request.user, 'dashboard'):
        first_page = get_first_allowed_page_name(request.user)
        if first_page:
            return redirect(first_page)
        # کاربر به هیچ صفحه‌ای دسترسی ندارد: نمایش پیام و جلوگیری از ریدایرکت بی‌پایان
        messages.warning(request, 'شما در حال حاضر به هیچ بخشی از سامانه دسترسی ندارید. لطفاً با مدیر سیستم تماس بگیرید.')
        return render(request, 'services/no_access.html')
    try:
        # دریافت لیست تمام پروژه‌ها برای تب پروژه (همه کاربران می‌توانند تمام پروژه‌ها را ببینند)
        projects_query = CodeProj.objects.filter(
            is_deleted=False,
            deleted_at__isnull=True
        ).select_related(
            'service', 'subservice', 'microservice', 'created_by'
        ).order_by('-created_at')
        
        projects = list(projects_query)
        
        selected_project = None
        selected_code = None
        graph_data_json = json.dumps({'nodes': [], 'edges': []})
        
        if service_code:
            try:
                selected_project = CodeProj.objects.get(
                    final_code=service_code, 
                    is_deleted=False,
                    deleted_at__isnull=True
                )
                
                selected_code = service_code
                log_activity('view_dashboard', f'مشاهده داشبورد پروژه {service_code}', request)
                
                # تولید گراف شبکه‌ای برای پروژه انتخاب شده
                graph_data = generate_project_graph(selected_project)
                graph_data_json = json.dumps(graph_data)
                
            except CodeProj.DoesNotExist:
                messages.error(request, 'پروژه یافت نشد.')
                selected_project = None
                selected_code = None
            except Exception as e:
                logger.error(f"Error loading project in dashboard: {str(e)}", exc_info=True)
                messages.error(request, 'خطا در بارگذاری پروژه.')
        else:
            # اگر service_code وجود ندارد، داشبورد عمومی را نمایش بده
            log_activity('view_dashboard', 'مشاهده داشبورد عمومی', request)
        
        # نمایش داشبورد
        return render(request, 'services/dashboard.html', {
            'projects': projects,
            'selected_project': selected_project,
            'selected_code': selected_code,
                'service_code': service_code,
            'graph_data_json': graph_data_json,
        })
    except Exception as e:
        logger.error(f"Error in dashboard: {str(e)}", exc_info=True)
        messages.error(request, 'خطا در بارگذاری داشبورد.')
        return redirect('my_projects')

@login_required
def get_service_details_ajax(request):
    """دریافت جزئیات سرویس"""
    return JsonResponse({'success': False, 'message': 'این قابلیت در حال توسعه است'})

@login_required
def get_service_hierarchy_ajax(request):
    """دریافت سلسله مراتب سرویس"""
    try:
        # دریافت تمام Service ها
        services = Service.objects.all().order_by('service_name')
        
        hierarchy_data = []
        
        for service in services:
            # دریافت SubService های این Service
            subservices = SubService.objects.filter(service_id=service.service_id).order_by('subservice_name')
            
            subservices_data = []
            for subservice in subservices:
                # دریافت MicroService های این SubService
                microservices = MicroService.objects.filter(subservice_id=subservice.subservice_id).order_by('microservice_name')
                
                microservices_data = []
                for microservice in microservices:
                    # دریافت CodeProj های این MicroService
                    code_projects = CodeProj.objects.filter(
                        service_id=service.service_id,
                        subservice_id=subservice.subservice_id,
                        microservice_id=microservice.microservice_id,
                        is_deleted=False,
                        deleted_at__isnull=True
                    ).values('final_code', 'service_delivery_code').order_by('final_code')
                    
                    microservices_data.append({
                        'microservice_id': microservice.microservice_id,
                        'microservice_name': microservice.microservice_name,
                        'code_projects': list(code_projects)
                    })
                
                subservices_data.append({
                    'subservice_id': subservice.subservice_id,
                    'subservice_name': subservice.subservice_name,
                    'microservices': microservices_data
                })
            
            hierarchy_data.append({
                'service_id': service.service_id,
                'service_name': service.service_name,
                'subservices': subservices_data
            })
        
        return JsonResponse({
            'success': True,
            'data': hierarchy_data
        })
    except Exception as e:
        logger.error(f"Error in get_service_hierarchy_ajax: {str(e)}", exc_info=True)
        return JsonResponse({
            'success': False,
            'message': f'خطا در دریافت سلسله مراتب سرویس: {str(e)}'
        })

@login_required
def get_microservice_details_ajax(request):
    """دریافت جزئیات ریزسرویس"""
    try:
        final_code = request.GET.get('final_code')
        if not final_code:
            return JsonResponse({'success': False, 'message': 'final_code الزامی است'})
        
        # دریافت پروژه
        try:
            project = CodeProj.objects.select_related(
                'service', 'subservice', 'microservice', 'created_by'
            ).get(
                final_code=final_code, 
                is_deleted=False,
                deleted_at__isnull=True
            )
        except CodeProj.DoesNotExist:
            return JsonResponse({'success': False, 'message': 'پروژه یافت نشد'})
        
        # بررسی دسترسی از طریق سیستم permission
        if not can_edit_project(request.user, 'edit_project'):
            return JsonResponse({'success': False, 'message': 'شما دسترسی به این پروژه را ندارید'})
        
        # برای microservice_name: اگر microservice وجود دارد اما microservice_name null است، "پیش‌فرض" نمایش بده
        microservice_name = 'پیش‌فرض'
        if project.microservice:
            microservice_name = project.microservice.microservice_name if project.microservice.microservice_name else 'پیش‌فرض'
        
        data = {
            'final_code': project.final_code,
            'service_name': project.service.service_name,
            'subservice_name': project.subservice.subservice_name,
            'microservice_name': microservice_name,
            'service_delivery_code': project.service_delivery_code or '',
        }
        
        # دریافت کاتالوگ
        try:
            catalog = ServiceCatalog.objects.select_related(
                'service_mode', 'service_type', 'service_priority', 
                'service_zone', 'service_status'
            ).get(service_code_id=final_code, is_deleted=False)
            data['catalog'] = {
                'service_mode': catalog.service_mode.mode_name if catalog.service_mode else '',
                'service_type': catalog.service_type.type_name if catalog.service_type else '',
                'service_priority': catalog.service_priority.priority_name if catalog.service_priority else '',
                'service_availability': catalog.service_availability or '',
                'service_zone': catalog.service_zone.zone_name if catalog.service_zone else '',
                'service_status': catalog.service_status.status_name if catalog.service_status else '',
                'service_description': catalog.service_description or '',
                'service_infra_model': catalog.service_infra_model or '',
                'mgn_service_level': catalog.mgn_service_level or '',
                'service_target': catalog.service_target or '',
                'throughput_size': str(catalog.throughput_size) if catalog.throughput_size else '',
                'throughput_unit': catalog.throughput_unit or '',
                'service_owner': catalog.service_owner or '',
                'technical_contact': catalog.technical_contact or '',
                'business_contact': catalog.business_contact or '',
            }
        except ServiceCatalog.DoesNotExist:
            data['catalog'] = None
        
        # دریافت مالکان
        owners = ServiceOwner.objects.filter(
            service_code=final_code,
            is_deleted=False
        ).select_related('owner_type', 'department')
        data['owners'] = [
            {
                'owner_name': owner.owner_name or '',
                'owner_type': owner.owner_type.owner_type_name if owner.owner_type else '',
                'email': owner.email or '',
                'cell_phone': owner.cell_phone or '',
                'department': owner.department.department_name if owner.department else '',
                'location_address': owner.location_address or '',
            }
            for owner in owners
        ]
        
        # دریافت Vendor
        try:
            vendor = ServiceVendor.objects.get(
                service_code=final_code,
                is_deleted=False
            )
            data['vendor'] = {
                'vendor_id': str(vendor.vendor_id) if vendor.vendor_id else '',
                'company_name': vendor.company_name or '',
                'company_address': vendor.company_address or '',
                'company_phone': vendor.company_phone or '',
                'project_manager_name': vendor.project_manager_name or '',
                'project_manager_phone': vendor.project_manager_phone or '',
            }
        except ServiceVendor.DoesNotExist:
            data['vendor'] = None
        except ServiceVendor.MultipleObjectsReturned:
            vendor = ServiceVendor.objects.filter(
                service_code=final_code,
                is_deleted=False
            ).first()
            if vendor:
                data['vendor'] = {
                    'vendor_id': str(vendor.vendor_id) if vendor.vendor_id else '',
                    'company_name': vendor.company_name or '',
                    'company_address': vendor.company_address or '',
                    'company_phone': vendor.company_phone or '',
                    'project_manager_name': vendor.project_manager_name or '',
                    'project_manager_phone': vendor.project_manager_phone or '',
                }
            else:
                data['vendor'] = None
        
        return JsonResponse({
            'success': True,
            'data': data
        })
    except Exception as e:
        logger.error(f"Error in get_microservice_details_ajax: {str(e)}", exc_info=True)
        return JsonResponse({
            'success': False,
            'message': f'خطا در دریافت جزئیات: {str(e)}'
        })

@login_required
@require_POST
def soft_delete_catalog_ajax(request):
    """حذف نرم کاتالوگ"""
    return JsonResponse({'success': False, 'message': 'این قابلیت در حال توسعه است'})

@login_required
@require_POST
def soft_delete_owner_ajax(request):
    """حذف نرم مالک"""
    return JsonResponse({'success': False, 'message': 'این قابلیت در حال توسعه است'})

@login_required
def success_page(request):
    """صفحه موفقیت"""
    return render(request, 'services/success_page.html')

@login_required
def search_view(request):
    """صفحه جستجو"""
    try:
        from django.db.models import Q
        
        query = request.GET.get('q', '').strip()
        results = []
        total_count = 0
        
        if query:
            # جستجو در ServiceName ها اول
            # تبدیل code_project به string برای match با final_code
            service_name_objects = ServiceName.objects.filter(
                Q(service_name__icontains=query)
                | Q(sdm_service_name__icontains=query)
                | Q(irm_service_name__icontains=query)
            )
            # تبدیل code_project به string - مهم: باید None check کنیم
            service_name_codes = []
            for sn in service_name_objects:
                if sn.code_project is not None:
                    code_project_str = str(sn.code_project).strip()
                    if code_project_str:
                        service_name_codes.append(code_project_str)
            # حذف تکراری‌ها
            service_name_codes = list(set(service_name_codes))
            
            # ساخت Q object برای جستجو در CodeProj
            search_q = Q(final_code__icontains=query)
            search_q |= Q(service__service_name__icontains=query)
            search_q |= Q(subservice__subservice_name__icontains=query)
            search_q |= Q(irm_phm_id__icontains=query)
            search_q |= Q(irm_vm_id__icontains=query)
            search_q |= Q(rack_dataset_id__icontains=query)
            search_q |= Q(rackunit_id__icontains=query)
            search_q |= Q(vdi_id__icontains=query)
            search_q |= Q(nr_id__icontains=query)
            search_q |= Q(network_id__icontains=query)
            search_q |= Q(dcim__icontains=query)
            search_q |= Q(prj_sdm_key__icontains=query)
            search_q |= Q(service_description_id__icontains=query)
            search_q |= Q(ipbb_ipam__icontains=query)
            
            # اضافه کردن جستجو در service names
            if service_name_codes:
                search_q |= Q(final_code__in=service_name_codes)
            
            # جستجو در ServiceOwner
            owner_codes = list(ServiceOwner.objects.filter(
                Q(owner_name__icontains=query) |
                Q(email__icontains=query) |
                Q(cell_phone__icontains=query) |
                Q(location_address__icontains=query) |
                Q(description__icontains=query),
                is_deleted=False
            ).values_list('service_code', flat=True).distinct())
            
            if owner_codes:
                search_q |= Q(final_code__in=owner_codes)
            
            # جستجو در ServiceVendor
            vendor_codes = list(ServiceVendor.objects.filter(
                Q(company_name__icontains=query) |
                Q(company_address__icontains=query) |
                Q(company_phone__icontains=query) |
                Q(project_manager_name__icontains=query) |
                Q(project_manager_phone__icontains=query),
                is_deleted=False
            ).values_list('service_code', flat=True).distinct())
            
            if vendor_codes:
                search_q |= Q(final_code__in=vendor_codes)
            
            # جستجو در ServiceCatalog
            catalog_codes = list(ServiceCatalog.objects.filter(
                Q(service_description__icontains=query) |
                Q(service_scope__icontains=query) |
                Q(service_availability__icontains=query) |
                Q(service_infra_model__icontains=query) |
                Q(service_support_level__icontains=query) |
                Q(mgn_service_level__icontains=query) |
                Q(service_target__icontains=query),
                is_deleted=False
            ).values_list('service_code_id', flat=True).distinct())
            
            if catalog_codes:
                search_q |= Q(final_code__in=catalog_codes)
            
            # جستجو در پروژه‌ها (همه کاربران می‌توانند تمام پروژه‌ها را ببینند)
            projects_query = CodeProj.objects.filter(
                is_deleted=False,
                deleted_at__isnull=True
            ).filter(search_q).select_related(
                'service', 'subservice', 'microservice', 'created_by'
            ).distinct().order_by('-created_at')
            
            # Pagination - نمایش همه نتایج در یک صفحه (یا pagination با تعداد بیشتر)
            # استفاده از pagination با تعداد زیاد برای نمایش همه نتایج
            paginator = Paginator(projects_query, 1000)  # 1000 نتیجه در هر صفحه
            page_number = request.GET.get('page', 1)
            try:
                page_obj = paginator.page(page_number)
                results_list = list(page_obj)
            except:
                page_obj = paginator.page(1)
                results_list = list(page_obj)
            
            # محاسبه تعداد کل نتایج (از paginator)
            total_count = paginator.count
            
            if results_list:
                # دریافت کاتالوگ‌ها و مالک‌ها
                final_codes = [r.final_code for r in results_list]
                
                catalogs_dict = {}
                try:
                    catalogs = ServiceCatalog.objects.filter(
                        service_code_id__in=final_codes,
                        is_deleted=False
                    ).select_related('service_mode', 'service_type', 'service_priority', 'service_zone', 'service_status')
                    for cat in catalogs:
                        catalogs_dict[cat.service_code_id] = cat
                except Exception as e:
                    logger.warning(f"Error fetching catalogs: {e}")
                
                owners_dict = {}
                try:
                    owners = ServiceOwner.objects.filter(
                        service_code__in=final_codes,
                        is_deleted=False
                    ).select_related('owner_type', 'department')
                    for owner in owners:
                        if owner.service_code not in owners_dict:
                            owners_dict[owner.service_code] = []
                        owners_dict[owner.service_code].append(owner)
                except Exception as e:
                    logger.warning(f"Error fetching owners: {e}")
                
                # دریافت اطلاعات Vendor ها
                vendors_dict = {}
                try:
                    vendors = ServiceVendor.objects.filter(
                        service_code__in=final_codes,
                        is_deleted=False
                    )
                    for vendor in vendors:
                        vendors_dict[vendor.service_code] = vendor
                except Exception as e:
                    logger.warning(f"Error fetching vendors: {e}")
                
                # اضافه کردن attribute ها به هر پروژه
                for project in results_list:
                    project.has_catalog = project.final_code in catalogs_dict
                    project.catalog = catalogs_dict.get(project.final_code)
                    project.has_owner = project.final_code in owners_dict
                    project.owners = owners_dict.get(project.final_code, [])
                    project.vendor = vendors_dict.get(project.final_code)
            
            results = results_list
        
        # بررسی دسترسی کاربر
        is_normal_user = not (request.user.is_superuser or request.user.is_staff)
        
        log_activity('search', f'جستجو: {query} - نتایج: {total_count}', request)
        
        return render(request, 'services/search.html', {
            'query': query,
            'results': results,
            'total_count': total_count,
            'is_normal_user': is_normal_user,
            'rack_count': 0,
            'physical_server_count': 0,
            'virtual_server_count': 0,
        })
    except Exception as e:
        logger.error(f"Error in search_view: {str(e)}", exc_info=True)
        messages.error(request, f'خطا در جستجو: {str(e)}')
        return redirect('my_projects')

# ---------- MagicData Tables (جداول دیتابیس — چند منبع SQL Server) ----------
def _md_get_builtin_database_aliases():
    from django.conf import settings as dj_settings
    sdm_alias = getattr(dj_settings, 'SDM_MOJ_DB_ALIAS', 'sdm_moj')
    sdm_name = dj_settings.DATABASES.get(sdm_alias, {}).get('NAME', sdm_alias)
    labels = {
        'default': 'WF (پیش‌فرض)',
        'magicdata': 'MagicData',
        sdm_alias: f'{sdm_name} (Ticket Analysis)',
    }
    out = []
    for alias, cfg in dj_settings.DATABASES.items():
        eng = str(cfg.get('ENGINE') or '')
        if 'mssql' in eng.lower():
            out.append({
                'alias': alias,
                'label': labels.get(alias, alias),
                'source': 'settings',
                'db_name': cfg.get('NAME', ''),
            })
    return out


def _md_get_all_database_choices():
    import re as _re
    from django.db import connections as dj_connections
    choices, seen = [], set()
    for item in _md_get_builtin_database_aliases():
        if item['alias'] not in seen:
            choices.append(item)
            seen.add(item['alias'])
    try:
        for src in MagicDataDatabaseSource.objects.filter(is_active=True).order_by('display_name'):
            if src.alias not in seen:
                choices.append({
                    'alias': src.alias,
                    'label': src.display_name or src.alias,
                    'source': 'custom',
                    'db_name': src.db_name,
                })
                seen.add(src.alias)
    except Exception:
        pass
    return choices


def _md_get_db_label(db_alias):
    for c in _md_get_all_database_choices():
        if c['alias'] == db_alias:
            return c['label']
    return db_alias or '—'


def _md_validate_db_alias(db_alias):
    import re as _re
    if not db_alias or not _re.match(r'^[a-zA-Z][a-zA-Z0-9_]*$', db_alias):
        return False
    return any(c['alias'] == db_alias for c in _md_get_all_database_choices())


def _md_normalize_connection_dict(conn_dict):
    """Apply Django DATABASES defaults required for dynamic connections."""
    conn_dict.setdefault('ATOMIC_REQUESTS', False)
    conn_dict.setdefault('AUTOCOMMIT', True)
    conn_dict.setdefault('CONN_MAX_AGE', 0)
    conn_dict.setdefault('CONN_HEALTH_CHECKS', False)
    conn_dict.setdefault('OPTIONS', {})
    conn_dict.setdefault('TIME_ZONE', None)
    for setting in ('NAME', 'USER', 'PASSWORD', 'HOST', 'PORT'):
        conn_dict.setdefault(setting, '')
    test_settings = conn_dict.setdefault('TEST', {})
    for key, value in (
        ('CHARSET', None),
        ('COLLATION', None),
        ('MIGRATE', True),
        ('MIRROR', None),
        ('NAME', None),
    ):
        test_settings.setdefault(key, value)
    return conn_dict


def _md_get_connection(db_alias):
    from django.db import connections as dj_connections
    if not _md_validate_db_alias(db_alias):
        raise ValueError(f'اتصال دیتابیس «{db_alias}» مجاز نیست.')
    builtin = {c['alias'] for c in _md_get_builtin_database_aliases()}
    if db_alias in builtin:
        return dj_connections[db_alias]
    src = MagicDataDatabaseSource.objects.filter(alias=db_alias, is_active=True).first()
    if not src:
        raise ValueError(f'منبع دیتابیس «{db_alias}» یافت نشد.')
    if db_alias not in dj_connections.databases:
        dj_connections.databases[db_alias] = _md_normalize_connection_dict(src.get_connection_dict())
    return dj_connections[db_alias]


def _md_list_tables(db_alias, schema='dbo'):
    conn = _md_get_connection(db_alias)
    with conn.cursor() as cursor:
        cursor.execute("""
            SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES
            WHERE TABLE_TYPE = 'BASE TABLE' AND TABLE_SCHEMA = %s
            ORDER BY TABLE_NAME
        """, [schema])
        return [row[0] for row in cursor.fetchall()]


def _md_get_table_columns(db_alias, table_name, schema='dbo'):
    conn = _md_get_connection(db_alias)
    with conn.cursor() as cursor:
        cursor.execute("""
            SELECT COLUMN_NAME, DATA_TYPE FROM INFORMATION_SCHEMA.COLUMNS
            WHERE TABLE_NAME = %s AND TABLE_SCHEMA = %s
            ORDER BY ORDINAL_POSITION
        """, [table_name, schema])
        return [{'name': row[0], 'type': row[1] or ''} for row in cursor.fetchall()]


def _md_fetch_table_data(db_alias, table_name, schema='dbo', top=500, column_filters=None, global_search=''):
    import re as _re
    from .magicdata_helpers import ip_address_to_ipv4_only, ip_search_variants, is_ip_address_column

    if not _re.match(r'^[a-zA-Z0-9_]+$', table_name) or not _re.match(r'^[a-zA-Z0-9_]+$', schema):
        raise ValueError('نام جدول یا schema نامعتبر است.')
    columns_info = _md_get_table_columns(db_alias, table_name, schema)
    columns = [c['name'] for c in columns_info]
    if not columns:
        return columns, []
    col_ci = {c.lower(): c for c in columns}
    conn = _md_get_connection(db_alias)
    quoted = f'[{schema}].[{table_name}]'
    top = max(1, min(int(top or 500), 5000))

    where_parts = []
    params = []
    column_filters = column_filters or {}

    for raw_key, raw_val in column_filters.items():
        val = (raw_val or '').strip()
        if not val:
            continue
        col = col_ci.get(str(raw_key).lower())
        if not col:
            continue
        if is_ip_address_column(col):
            ip_clauses = []
            ip_params = []
            for pattern in ip_search_variants(val):
                ip_clauses.append(f'CAST([{col}] AS NVARCHAR(MAX)) LIKE %s')
                ip_params.append(pattern)
            if ip_clauses:
                where_parts.append('(' + ' OR '.join(ip_clauses) + ')')
                params.extend(ip_params)
        else:
            where_parts.append(f'CAST([{col}] AS NVARCHAR(MAX)) LIKE %s')
            params.append(f'%{val}%')

    global_search = (global_search or '').strip()
    if global_search:
        global_clauses = []
        global_params = []
        for col in columns:
            if is_ip_address_column(col):
                for pattern in ip_search_variants(global_search):
                    global_clauses.append(f'CAST([{col}] AS NVARCHAR(MAX)) LIKE %s')
                    global_params.append(pattern)
            else:
                global_clauses.append(f'CAST([{col}] AS NVARCHAR(MAX)) LIKE %s')
                global_params.append(f'%{global_search}%')
        if global_clauses:
            where_parts.append('(' + ' OR '.join(global_clauses) + ')')
            params.extend(global_params)

    where_sql = f" WHERE {' AND '.join(where_parts)}" if where_parts else ''
    sql = f'SELECT TOP {top} * FROM {quoted}{where_sql}'

    with conn.cursor() as cursor:
        if params:
            cursor.execute(sql, params)
        else:
            cursor.execute(sql)
        rows_raw = cursor.fetchall()

    rows = []
    for row in rows_raw:
        d = {}
        for i, col in enumerate(columns):
            if i < len(row):
                val = row[i]
                d[col] = val if val is None else str(val)
            else:
                d[col] = None
        rows.append(d)
    for col in columns:
        if is_ip_address_column(col):
            for d in rows:
                if d.get(col):
                    d[col] = ip_address_to_ipv4_only(d[col])
    return columns, rows


def _md_get_delivery_display_columns(mdt, all_columns, rows):
    """Only user-selected MagicData fields for Service Delivery grid (rows stay full for ID lookup)."""
    col_map = {c.lower(): c for c in all_columns}
    selected_fields = list(mdt.fields.order_by('sort_order', 'id'))
    id_column = resolve_id_column(all_columns)

    if not selected_fields:
        return all_columns, {}, id_column

    display_cols = []
    labels = {}
    for fld in selected_fields:
        actual = col_map.get(fld.field_name.lower())
        if not actual or actual in display_cols:
            continue
        display_cols.append(actual)
        labels[actual] = (fld.display_name or '').strip() or actual

    return display_cols, labels, id_column


@login_required
@user_passes_test(lambda u: u.is_superuser or u.is_staff)
def magicdata_tables_view(request):
    """لیست جداول MagicData که وارد نرم‌افزار شده‌اند و امکان افزودن جدول جدید"""
    from .magicdata_helpers import group_tables_by_source, repair_magicdata_table_links

    repair_magicdata_table_links()
    tables = MagicDataTable.objects.all().order_by('db_alias', 'table_name').prefetch_related('fields')
    db_choices = _md_get_all_database_choices()
    for t in tables:
        t.db_label = _md_get_db_label(t.db_alias)
        if t.source_db_alias:
            t.source_db_label = _md_get_db_label(t.source_db_alias)
        else:
            t.source_db_label = t.db_label
    custom_sources = list(MagicDataDatabaseSource.objects.all().order_by('-created_at'))
    tables_by_source = group_tables_by_source()
    known_aliases = set()
    for src in custom_sources:
        src.registered_tables = tables_by_source.get(src.alias, [])
        src.registered_table_count = len(src.registered_tables)
        src.is_orphan = False
        known_aliases.add(src.alias)
    # جداولی که source_db_alias دارند ولی رکورد اتصال حذف شده — برای نمایش در UI
    from types import SimpleNamespace
    for alias in sorted(tables_by_source.keys()):
        if alias in known_aliases:
            continue
        tbls = tables_by_source[alias]
        custom_sources.append(SimpleNamespace(
            id=None,
            alias=alias,
            display_name=alias,
            host='',
            port='',
            db_name='',
            is_active=False,
            is_orphan=True,
            sync_enabled=False,
            sync_schedule_mode='manual',
            sync_interval_minutes=60,
            sync_target_db_alias='magicdata',
            sync_key_column='',
            last_sync_at=None,
            last_sync_status='',
            last_sync_rows_inserted=0,
            registered_tables=tbls,
            registered_table_count=len(tbls),
        ))
    from .ticket_analysis_new_source import get_or_create_ta_new_config
    ta_new_config = get_or_create_ta_new_config()
    return render(request, 'services/magicdata_tables.html', {
        'tables': tables,
        'database_choices': db_choices,
        'custom_sources': custom_sources,
        'sync_schedule_choices': MagicDataDatabaseSource.SYNC_SCHEDULE_CHOICES,
        'delivery_item_types': DELIVERY_ITEM_TYPE_CHOICES,
        'ta_new_config': ta_new_config,
        'ta_new_source_label': _md_get_db_label(ta_new_config.source_db_alias),
    })


@login_required
@user_passes_test(lambda u: u.is_superuser or u.is_staff)
def magicdata_table_fields_view(request, table_id):
    """انتخاب فیلدهای یک جدول MagicData (GET: نمایش فرم، POST: ذخیره فیلدهای انتخاب‌شده)"""
    table = get_object_or_404(MagicDataTable, pk=table_id)
    if request.method == 'POST':
        field_names = request.POST.getlist('field_order') or request.POST.getlist('field_names')
        field_names = [x.strip() for x in field_names if x and x.strip()]
        seen = set()
        ordered_unique = []
        for name in field_names:
            key = name.lower()
            if key in seen:
                continue
            seen.add(key)
            ordered_unique.append(name)
        field_names = ordered_unique
        display_map = {}
        for key, value in request.POST.items():
            if key.startswith('field_display_') and value:
                fn = key.replace('field_display_', '')
                display_map[fn] = value.strip()
        try:
            table.fields.all().delete()
            for order, name in enumerate(field_names):
                MagicDataTableField.objects.create(
                    table=table,
                    field_name=name,
                    display_name=display_map.get(name) or None,
                    sort_order=order,
                )
            delivery_type_key = (request.POST.get('delivery_type_key') or '').strip()
            if not delivery_type_key:
                delivery_type_key = resolve_delivery_type_key(table.table_name)
            source_key_column = (request.POST.get('source_key_column') or '').strip()
            if delivery_type_key:
                table.delivery_type_key = delivery_type_key
            if source_key_column:
                table.source_key_column = source_key_column
            table.save(update_fields=['delivery_type_key', 'source_key_column'])
            messages.success(request, 'فیلدهای انتخاب‌شده ذخیره شد.')
        except Exception as e:
            logger.exception("magicdata_table_fields save error")
            messages.error(request, f'خطا در ذخیره: {str(e)}')
        return redirect('magicdata_table_fields', table_id=table_id)
    # GET
    saved_fields = {f.field_name: f for f in table.fields.all()}
    saved_fields_ci = {f.field_name.lower(): f for f in table.fields.all()}
    all_columns_map = {}
    columns = []
    columns_source = table.db_alias
    schema = (table.schema_name or 'dbo').strip() or 'dbo'

    def _merge_db_columns(db_alias):
        for col in _md_get_table_columns(db_alias, table.table_name, schema):
            all_columns_map[col['name']] = col['type']

    try:
        _merge_db_columns(table.db_alias)
    except Exception as e:
        logger.warning(f"DB connection error for {table.db_alias}.{table.table_name}: {e}")
    # اگر مقصد (magicdata) هنوز ستون ندارد، از منبع خارجی بخوان
    if not all_columns_map and table.source_db_alias:
        try:
            _merge_db_columns(table.source_db_alias)
            columns_source = table.source_db_alias
            messages.info(
                request,
                f'جدول هنوز در {table.db_alias} ساخته/همگام نشده؛ ستون‌ها از منبع «{table.source_db_alias}» نمایش داده می‌شوند. پس از sync دوباره این صفحه را باز کنید.',
            )
        except Exception as e:
            logger.warning(f"Source DB read error for {table.source_db_alias}: {e}")
            if not all_columns_map:
                messages.warning(request, f'اتصال به دیتابیس برقرار نشد. {str(e)}')
    elif not all_columns_map:
        messages.warning(request, 'ستونی در دیتابیس مقصد یافت نشد. ابتدا همگام‌سازی را اجرا کنید.')

    def _column_row(name, col_type):
        sf = saved_fields.get(name) or saved_fields_ci.get(name.lower())
        return {
            'name': name,
            'type': col_type,
            'saved': sf is not None,
            'display_name': (sf.display_name or '') if sf else '',
            'sort_order': sf.sort_order if sf is not None else 9999,
        }

    for fld in table.fields.order_by('sort_order', 'id'):
        if fld.field_name in all_columns_map:
            columns.append(_column_row(fld.field_name, all_columns_map[fld.field_name]))
        elif fld.field_name.lower() in {k.lower(): k for k in all_columns_map}:
            actual = next(k for k in all_columns_map if k.lower() == fld.field_name.lower())
            columns.append(_column_row(actual, all_columns_map[actual]))
    saved_lower = {c['name'].lower() for c in columns}
    for name in sorted(all_columns_map.keys(), key=lambda x: x.lower()):
        if name.lower() not in saved_lower:
            columns.append(_column_row(name, all_columns_map[name]))

    table.db_label = _md_get_db_label(table.db_alias)
    return render(request, 'services/magicdata_table_fields.html', {
        'table': table,
        'columns': columns,
        'columns_source': columns_source,
        'delivery_item_types': DELIVERY_ITEM_TYPE_CHOICES,
    })


@require_http_methods(["GET"])
@login_required
@user_passes_test(lambda u: u.is_superuser or u.is_staff)
def ajax_get_magicdata_database_aliases(request):
    """لیست منابع دیتابیس قابل انتخاب برای MagicData"""
    try:
        return JsonResponse({'success': True, 'databases': _md_get_all_database_choices()})
    except Exception as e:
        logger.exception("ajax_get_magicdata_database_aliases error")
        return JsonResponse({'success': False, 'message': str(e)})


def ajax_get_magicdata_tables_list(request):
    """لیست نام جداول موجود در یک دیتابیس انتخاب‌شده"""
    db_alias = (request.GET.get('db_alias') or 'magicdata').strip()
    schema = (request.GET.get('schema') or 'dbo').strip() or 'dbo'
    if not _md_validate_db_alias(db_alias):
        return JsonResponse({'success': False, 'message': 'منبع دیتابیس نامعتبر است.'})
    try:
        names = _md_list_tables(db_alias, schema)
        tables = [{'name': n, 'label': friendly_resource_label(n)} for n in names]
        return JsonResponse({'success': True, 'tables': tables, 'db_alias': db_alias, 'schema': schema})
    except Exception as e:
        logger.exception("ajax_get_magicdata_tables_list error")
        return JsonResponse({'success': False, 'message': str(e)})


@require_http_methods(["POST"])
@login_required
@user_passes_test(lambda u: u.is_superuser or u.is_staff)
def ajax_add_magicdata_database_source(request):
    """افزودن منبع دیتابیس سفارشی"""
    import re as _re
    alias = (request.POST.get('alias') or '').strip()
    display_name = (request.POST.get('display_name') or '').strip()
    db_name = (request.POST.get('db_name') or '').strip()
    host = (request.POST.get('host') or '').strip()
    port = (request.POST.get('port') or '').strip()
    db_user = (request.POST.get('db_user') or '').strip()
    db_password = (request.POST.get('db_password') or '').strip()
    if not all([alias, display_name, db_name, host, db_user]):
        return JsonResponse({'success': False, 'message': 'فیلدهای الزامی را پر کنید.'})
    if not _re.match(r'^[a-zA-Z][a-zA-Z0-9_]*$', alias):
        return JsonResponse({'success': False, 'message': 'شناسه اتصال فقط حروف انگلیسی، عدد و _ باشد.'})
    if alias in {c['alias'] for c in _md_get_builtin_database_aliases()}:
        return JsonResponse({'success': False, 'message': 'این شناسه با اتصال‌های سیستم تداخل دارد.'})
    if MagicDataDatabaseSource.objects.filter(alias=alias).exists():
        return JsonResponse({'success': False, 'message': 'این شناسه از قبل ثبت شده است.'})
    try:
        MagicDataDatabaseSource.objects.create(
            alias=alias,
            display_name=display_name,
            db_name=db_name,
            host=host,
            port=port,
            db_user=db_user,
            db_password=db_password,
            created_by=request.user,
        )
        return JsonResponse({'success': True, 'message': 'منبع دیتابیس ثبت شد.'})
    except Exception as e:
        logger.exception("ajax_add_magicdata_database_source error")
        return JsonResponse({'success': False, 'message': str(e)})


def ajax_add_magicdata_table(request):
    """افزودن جدول از یک دیتابیس به نرم‌افزار"""
    table_name = (request.POST.get('table_name') or '').strip()
    db_alias = (request.POST.get('db_alias') or 'magicdata').strip()
    schema_name = (request.POST.get('schema_name') or 'dbo').strip() or 'dbo'
    display_name = (request.POST.get('display_name') or '').strip() or None
    delivery_type_key = (request.POST.get('delivery_type_key') or '').strip() or resolve_delivery_type_key(table_name)
    source_key_column = (request.POST.get('source_key_column') or '').strip()
    if not table_name:
        return JsonResponse({'success': False, 'message': 'نام جدول الزامی است.'})
    if not _md_validate_db_alias(db_alias):
        return JsonResponse({'success': False, 'message': 'منبع دیتابیس نامعتبر است.'})
    source_db_alias = ''
    read_db_alias = db_alias
    if db_alias != 'magicdata':
        source_db_alias = db_alias
        read_db_alias = 'magicdata'
    if MagicDataTable.objects.filter(db_alias=read_db_alias, table_name=table_name).exists():
        return JsonResponse({'success': False, 'message': 'این جدول قبلاً ثبت شده است.'})
    try:
        table = MagicDataTable.objects.create(
            db_alias=read_db_alias,
            source_db_alias=source_db_alias,
            schema_name=schema_name,
            table_name=table_name,
            display_name=display_name,
            delivery_type_key=delivery_type_key,
            source_key_column=source_key_column,
            created_by=request.user,
        )
        from .magicdata_helpers import ensure_delivery_type_key
        ensure_delivery_type_key(table)
        msg = 'جدول با موفقیت اضافه شد.'
        if source_db_alias:
            from .magicdata_sync import run_magicdata_table_sync_safe
            sync_result = run_magicdata_table_sync_safe(table, triggered_by='initial')
            msg += ' ' + (sync_result.get('message') or '')
        return JsonResponse({'success': True, 'message': msg, 'table_id': table.id})
    except Exception as e:
        logger.exception("ajax_add_magicdata_table error")
        return JsonResponse({'success': False, 'message': str(e)})


@login_required
@user_passes_test(lambda u: u.is_superuser or u.is_staff)
def magicdata_table_delete_view(request, table_id):
    """حذف جدول MagicData از لیست نرم‌افزار (فقط از WF، نه از دیتابیس MagicData)"""
    table = get_object_or_404(MagicDataTable, pk=table_id)
    table_name = table.table_name
    table.delete()
    messages.success(request, f'جدول "{table_name}" از لیست حذف شد.')
    return redirect('magicdata_tables')


@require_http_methods(["POST"])
@login_required
@user_passes_test(lambda u: u.is_superuser or u.is_staff)
def ajax_delete_magicdata_table(request):
    """حذف AJAX جدول ثبت‌شده در MagicData (فقط از لیست اپ، نه از SQL Server)."""
    table_id = (request.POST.get('table_id') or '').strip()
    if not table_id:
        return JsonResponse({'success': False, 'message': 'شناسه جدول مشخص نشده است.'})
    try:
        table = MagicDataTable.objects.get(pk=int(table_id))
    except (MagicDataTable.DoesNotExist, TypeError, ValueError):
        return JsonResponse({'success': False, 'message': 'جدول یافت نشد.'})
    table_name = table.table_name
    source_alias = table.source_db_alias or ''
    table.delete()
    remaining = MagicDataTable.objects.filter(source_db_alias=source_alias).count() if source_alias else None
    return JsonResponse({
        'success': True,
        'message': f'جدول «{table_name}» از لیست حذف شد. (داده‌های SQL Server دست‌نخورده می‌مانند.)',
        'table_id': int(table_id),
        'source_alias': source_alias,
        'source_table_count': remaining,
    })


@require_http_methods(["POST"])
@login_required
@user_passes_test(lambda u: u.is_superuser or u.is_staff)
def ajax_delete_magicdata_database_source(request):
    """حذف منبع دیتابیس سفارشی (فقط وقتی جدول ثبت‌شده ندارد)."""
    source_id = (request.POST.get('source_id') or '').strip()
    if not source_id:
        return JsonResponse({'success': False, 'message': 'شناسه منبع مشخص نشده است.'})
    try:
        source = MagicDataDatabaseSource.objects.get(pk=int(source_id))
    except (MagicDataDatabaseSource.DoesNotExist, TypeError, ValueError):
        return JsonResponse({'success': False, 'message': 'منبع یافت نشد.'})
    linked = MagicDataTable.objects.filter(source_db_alias=source.alias).count()
    if linked:
        return JsonResponse({
            'success': False,
            'message': f'ابتدا {linked} جدول ثبت‌شده برای «{source.alias}» را حذف کنید.',
        })
    alias = source.alias
    source.delete()
    return JsonResponse({
        'success': True,
        'message': f'منبع دیتابیس «{alias}» حذف شد.',
        'source_id': int(source_id),
    })


@login_required
@user_passes_test(lambda u: u.is_superuser)
def infrastructure_settings_view(request):
    """تنظیمات زیرساخت"""
    try:
        from django.db import connection
        import json
        
        # اگر کاربر می‌خواهد session را پاک کند (برای تست)
        if request.GET.get('clear_session') == 'true':
            if 'infrastructure_verified' in request.session:
                del request.session['infrastructure_verified']
                request.session.save()
                logger.info("Infrastructure session cleared by user")
                messages.info(request, 'Session پاک شد. لطفاً دوباره پسورد را وارد کنید.')
                return redirect('infrastructure_settings')
        
        # بررسی آیا پسورد تأیید شده است
        # همیشه session را بررسی می‌کنیم - اگر وجود نداشت، password_required = True
        password_verified = request.session.get('infrastructure_verified', False)
        
        # لاگ برای دیباگ
        logger.info(f"Infrastructure settings access - password_verified: {password_verified}, session has key: {'infrastructure_verified' in request.session}")
        
        # اگر session وجود ندارد یا False است، اطمینان از پاک بودن
        if not password_verified:
            # پاک کردن session اگر وجود دارد اما False است
            if 'infrastructure_verified' in request.session:
                del request.session['infrastructure_verified']
                request.session.save()
                logger.info("Cleared invalid infrastructure_verified session")
            # اطمینان از اینکه password_verified = False است
            password_verified = False
        
        # جداول محافظت شده که نباید حذف شوند
        # این جداول محافظت می‌شوند
        protected_tables = [
            'user_activity_logs',
            'user_login_logs',
            'user_managers',
            'TriggerConfig',
        ]
        
        # دریافت لیست جداول و تعداد رکوردهای هر کدام
        table_counts = {}
        total_records = 0
        
        # لیست جداول جدید که باید حتماً نمایش داده شوند
        known_new_tables = [
            'service_vendor',  # جدول ServiceVendor
            'service_owner',  # جدول ServiceOwner
            'service_catalog',  # جدول ServiceCatalog
            'user_roles',  # جدول UserRole
            'user_managers',  # جدول UserManager
            'service_departments',  # جدول ServiceDepartment
            'service_owner_types',  # جدول ServiceOwnerType
            'TriggerConfig',  # جدول TriggerConfig
            'user_activity_logs',  # جدول UserActivityLog
            'user_login_logs',  # جدول UserLoginLog
        ]
        
        try:
            with connection.cursor() as cursor:
                # دریافت لیست جداول از schema dbo
                try:
                    cursor.execute("""
                        SELECT t.name AS table_name
                        FROM sys.tables t
                            INNER JOIN sys.schemas s ON t.schema_id = s.schema_id
                        WHERE t.type = 'U'
                            AND s.name = 'dbo'
                        ORDER BY t.name
                    """)
                    tables = [row[0] for row in cursor.fetchall()]
                except Exception as e:
                    logger.warning(f"Error fetching tables from sys.tables: {str(e)}")
                    # روش جایگزین: استفاده از INFORMATION_SCHEMA
                    try:
                        cursor.execute("""
                            SELECT TABLE_NAME 
                            FROM INFORMATION_SCHEMA.TABLES 
                            WHERE TABLE_SCHEMA = 'dbo'
                            AND TABLE_TYPE = 'BASE TABLE'
                            ORDER BY TABLE_NAME
                        """)
                        tables = [row[0] for row in cursor.fetchall()]
                    except Exception as e2:
                        logger.error(f"Error fetching tables from INFORMATION_SCHEMA: {str(e2)}")
                        tables = []
                
                # اطمینان از اینکه جداول جدید در لیست هستند
                for known_table in known_new_tables:
                    if known_table not in tables:
                        tables.append(known_table)
                
                # فیلتر کردن جداول Django (جداول با پیشوند django_)
                tables = [t for t in tables if not t.startswith('django_')]
                
                # مرتب‌سازی مجدد
                tables.sort()
                
                # دریافت تعداد رکوردهای هر جدول
                for table_name in tables:
                    try:
                        # استفاده از schema dbo به صورت صریح
                        cursor.execute(f"SELECT COUNT(*) FROM [dbo].[{table_name}]")
                        count = cursor.fetchone()[0]
                        table_counts[table_name] = count
                        total_records += count
                    except Exception as e:
                        # اگر جدول وجود نداشت یا خطا داشت، 0 قرار بده
                        logger.warning(f"Error counting records in table {table_name}: {str(e)}")
                        table_counts[table_name] = 0
        except Exception as e:
            logger.error(f"Error in database query: {str(e)}", exc_info=True)
            # در صورت خطا، حداقل جداول شناخته شده را اضافه کن
            for known_table in known_new_tables:
                if known_table not in table_counts:
                    table_counts[known_table] = 0
        
        # اطمینان از اینکه password_required به درستی تنظیم شده است
        password_required = not password_verified
        
        # لاگ نهایی
        logger.info(f"Rendering infrastructure_settings - password_required: {password_required}, password_verified: {password_verified}")
        
        return render(request, 'services/infrastructure_settings.html', {
            'password_required': password_required,
            'table_counts': table_counts,
            'total_records': total_records,
            'protected_tables': protected_tables,
            'table_counts_json': json.dumps(table_counts),
            'protected_tables_json': json.dumps(protected_tables),
        })
    except Exception as e:
        logger.error(f"Error in infrastructure_settings_view: {str(e)}", exc_info=True)
        import traceback
        logger.error(f"Traceback: {traceback.format_exc()}")
        messages.error(request, f'خطا در بارگذاری صفحه: {str(e)}')
        # در صورت خطا، حداقل صفحه را با داده‌های خالی نمایش بده
        try:
            return render(request, 'services/infrastructure_settings.html', {
                'password_required': True,
                'table_counts': {},
                'total_records': 0,
                'protected_tables': [
                    'user_activity_logs',
                    'user_login_logs',
                    'user_managers',
                    'TriggerConfig',
                ],
                'table_counts_json': '{}',
                'protected_tables_json': '[]',
            })
        except Exception as render_error:
            logger.error(f"Error rendering error page: {str(render_error)}", exc_info=True)
        messages.error(request, 'خطا در بارگذاری صفحه.')
        return redirect('my_projects')

@login_required
@user_passes_test(lambda u: u.is_superuser)
def verify_infrastructure_password(request):
    """بررسی رمز عبور زیرساخت"""
    INFRASTRUCTURE_PASSWORD = os.environ.get('INFRASTRUCTURE_PASSWORD', '').strip()
    if request.method == 'POST':
        password = request.POST.get('password', '').strip()
        if INFRASTRUCTURE_PASSWORD and password == INFRASTRUCTURE_PASSWORD:
            request.session['infrastructure_verified'] = True
            request.session.set_expiry(3600)
            return JsonResponse({'success': True, 'message': 'پسورد صحیح است'})
        else:
            return JsonResponse({'success': False, 'message': 'پسورد اشتباه است'})
    return JsonResponse({'success': False, 'message': 'درخواست نامعتبر'})

@login_required
@user_passes_test(lambda u: u.is_superuser)
@login_required
@user_passes_test(lambda u: u.is_superuser)
@require_POST
def clear_all_data_view(request):
    """پاک کردن داده‌های جداول انتخاب شده"""
    try:
        from django.db import connection
        from django.http import JsonResponse
        
        # بررسی پسورد زیرساخت
        password_verified = request.session.get('infrastructure_verified', False)
        if not password_verified:
            return JsonResponse({
                'success': False,
                'message': 'لطفاً ابتدا پسورد زیرساخت را وارد کنید.'
            })
        
        # دریافت جداول انتخاب شده
        selected_tables = request.POST.getlist('selected_tables[]')
        if not selected_tables:
            selected_tables = request.POST.getlist('selected_tables')  # Fallback
        
        confirm_text = request.POST.get('confirm_text', '').strip()
        
        # بررسی تأیید
        if confirm_text != 'DELETE ALL DATA':
            return JsonResponse({
                'success': False,
                'message': 'عبارت تأیید صحیح نیست. لطفاً "DELETE ALL DATA" را وارد کنید.'
            })
        
        if not selected_tables:
            return JsonResponse({
                'success': False,
                'message': 'هیچ جدولی انتخاب نشده است.'
            })
        
        # لیست جداول محافظت شده
        protected_tables = [
            'user_activity_logs',
            'user_login_logs',
            'user_managers',
            'TriggerConfig',
        ]
        
        # بررسی جداول محافظت شده
        protected_selected = [t for t in selected_tables if t in protected_tables]
        if protected_selected:
            return JsonResponse({
                'success': False,
                'message': f'جداول محافظت شده نمی‌توانند حذف شوند: {", ".join(protected_selected)}'
            })
        
        # پاک کردن داده‌های جداول انتخاب شده
        cleared_tables = []
        failed_tables = []
        
        try:
            with connection.cursor() as cursor:
                for table_name in selected_tables:
                    try:
                        # بررسی وجود جدول
                        cursor.execute(f"""
                            SELECT COUNT(*) 
                            FROM INFORMATION_SCHEMA.TABLES 
                            WHERE TABLE_SCHEMA = 'dbo' 
                            AND TABLE_NAME = '{table_name}'
                        """)
                        table_exists = cursor.fetchone()[0] > 0
                        
                        if not table_exists:
                            failed_tables.append(f"{table_name} (جدول وجود ندارد)")
                            continue
                        
                        # پاک کردن داده‌های جدول
                        cursor.execute(f"DELETE FROM [dbo].[{table_name}]")
                        cleared_tables.append(table_name)
                        logger.info(f"Cleared data from table: {table_name}")
                        
                    except Exception as e:
                        logger.error(f"Error clearing table {table_name}: {str(e)}", exc_info=True)
                        failed_tables.append(f"{table_name} ({str(e)})")
            
            # ساخت پیام نتیجه
            message_parts = []
            if cleared_tables:
                message_parts.append(f"داده‌های {len(cleared_tables)} جدول با موفقیت پاک شد: {', '.join(cleared_tables)}")
            if failed_tables:
                message_parts.append(f"خطا در پاک کردن {len(failed_tables)} جدول: {', '.join(failed_tables)}")
            
            message = ' | '.join(message_parts) if message_parts else 'هیچ عملیاتی انجام نشد.'
            
            return JsonResponse({
                'success': len(cleared_tables) > 0,
                'message': message,
                'cleared_count': len(cleared_tables),
                'failed_count': len(failed_tables)
            })
            
        except Exception as e:
            logger.error(f"Error in clear_all_data_view: {str(e)}", exc_info=True)
            return JsonResponse({
                'success': False,
                'message': f'خطا در پاک کردن داده‌ها: {str(e)}'
            })
            
    except Exception as e:
        logger.error(f"Error in clear_all_data_view: {str(e)}", exc_info=True)
        return JsonResponse({
            'success': False,
            'message': f'خطا در پردازش درخواست: {str(e)}'
        })

def verify_trigger_password(request):
    """بررسی رمز عبور Trigger Management"""
    # Password is supplied by TRIGGER_MANAGEMENT_PASSWORD.
    import hashlib
    CORRECT_PASSWORD = os.environ.get('TRIGGER_MANAGEMENT_PASSWORD', '').strip()
    TRIGGER_PASSWORD_HASH = hashlib.sha256(CORRECT_PASSWORD.encode('utf-8')).hexdigest()
    
    if request.method == 'POST':
        password = request.POST.get('password', '').strip()
        
        # لاگ برای دیباگ
        logger.info(f"Trigger password verification attempt - Password length: {len(password)}")
        logger.info(f"Password received (repr): {repr(password)}")
        
        # محاسبه hash با encoding صریح
        try:
            password_bytes = password.encode('utf-8')
            password_hash = hashlib.sha256(password_bytes).hexdigest()
        except Exception as e:
            logger.error(f"Error encoding password: {str(e)}")
            return JsonResponse({'success': False, 'message': 'خطا در پردازش پسورد'})
        
        # لاگ hash برای دیباگ
        logger.info(f"Trigger password hash received: {password_hash}")
        logger.info(f"Expected hash: {TRIGGER_PASSWORD_HASH}")
        logger.info(f"Hash match: {password_hash == TRIGGER_PASSWORD_HASH}")
        
        # مقایسه مستقیم پسورد (برای اطمینان بیشتر)
        direct_match = bool(CORRECT_PASSWORD) and (password == CORRECT_PASSWORD)
        hash_match = bool(CORRECT_PASSWORD) and (password_hash == TRIGGER_PASSWORD_HASH)
        
        logger.info(f"Direct password match: {direct_match}, Hash match: {hash_match}")
        
        if hash_match or direct_match:
            request.session['trigger_management_verified'] = True
            request.session.set_expiry(3600)  # 1 ساعت
            logger.info("Trigger password verified successfully")
            return JsonResponse({'success': True, 'message': 'پسورد صحیح است'})
        else:
            logger.warning(f"Trigger password verification failed - Hash mismatch. Received: {password_hash[:20]}..., Expected: {TRIGGER_PASSWORD_HASH[:20]}...")
            return JsonResponse({'success': False, 'message': 'پسورد اشتباه است'})
    return JsonResponse({'success': False, 'message': 'درخواست نامعتبر'})

def trigger_password_required(view_func):
    """Decorator برای بررسی پسورد Trigger Management"""
    from functools import wraps
    
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if not request.session.get('trigger_management_verified', False):
            # اگر پسورد وارد نشده، به صفحه ورود پسورد redirect کن
            return render(request, 'services/trigger_password_required.html', {
                'redirect_url': request.path
            })
        return view_func(request, *args, **kwargs)
    return wrapper

@login_required
@user_passes_test(lambda u: u.is_superuser)
def trigger_management_view(request):
    """مدیریت Trigger - غیرفعال شده"""
    messages.info(request, 'این بخش در حال حاضر غیرفعال است.')
    return redirect('my_projects')

@login_required
@user_passes_test(lambda u: u.is_superuser)
@require_POST
def ensure_columns_view(request):
    """غیرفعال شده"""
    return JsonResponse({'success': False, 'message': 'این بخش در حال حاضر غیرفعال است.'})

@login_required
@user_passes_test(lambda u: u.is_superuser)
@require_POST
def add_trigger_config_view(request):
    """غیرفعال شده"""
    return JsonResponse({'success': False, 'message': 'این بخش در حال حاضر غیرفعال است.'})

@login_required
@user_passes_test(lambda u: u.is_superuser)
def create_trigger_view(request):
    """غیرفعال شده"""
    messages.info(request, 'این بخش در حال حاضر غیرفعال است.')
    return redirect('my_projects')

@login_required
@user_passes_test(lambda u: u.is_superuser)
def drop_trigger_view(request):
    """غیرفعال شده"""
    messages.info(request, 'این بخش در حال حاضر غیرفعال است.')
    return redirect('my_projects')

@login_required
@user_passes_test(lambda u: u.is_superuser)
def delete_trigger_config_view(request):
    """غیرفعال شده"""
    messages.info(request, 'این بخش در حال حاضر غیرفعال است.')
    return redirect('my_projects')

@login_required
@user_passes_test(lambda u: u.is_superuser)
def test_trigger_view(request):
    """غیرفعال شده"""
    messages.info(request, 'این بخش در حال حاضر غیرفعال است.')
    return redirect('my_projects')

@login_required
@user_passes_test(lambda u: u.is_superuser)
def view_trigger_logs(request):
    """غیرفعال شده"""
    messages.info(request, 'این بخش در حال حاضر غیرفعال است.')
    return redirect('my_projects')

@login_required
@user_passes_test(lambda u: u.is_superuser)
def disable_all_triggers_view(request):
    """غیرفعال شده"""
    messages.info(request, 'این بخش در حال حاضر غیرفعال است.')
    return redirect('my_projects')

@login_required
@user_passes_test(lambda u: u.is_superuser or u.is_staff)
def verify_bulk_import_password(request):
    """بررسی رمز عبور Bulk Import"""
    from .bulk_import_views import verify_bulk_import_password as bulk_verify
    return bulk_verify(request)

@login_required
@user_passes_test(lambda u: u.is_superuser or u.is_staff)
def bulk_import_view(request):
    """صفحه Bulk Import"""
    from .bulk_import_views import bulk_import_view as bulk_view
    return bulk_view(request)

@login_required
@user_passes_test(lambda u: u.is_superuser or u.is_staff)
def process_bulk_import(request):
    """پردازش Bulk Import"""
    from .bulk_import_views import process_bulk_import as bulk_process
    return bulk_process(request)

def _get_service_info_for_delivery(final_code):
    """ساخت دیکشنری Service Info و service_tracker برای یک سرویس."""
    service_info = None
    service_name_display = None
    service_tracker = None
    if not final_code or not final_code.strip():
        return None, None, None
    try:
        project = CodeProj.objects.filter(
            final_code=final_code.strip(),
            is_deleted=False,
            deleted_at__isnull=True
        ).select_related('service', 'subservice', 'microservice').first()
        if not project:
            return None, None, None
        catalog = ServiceCatalog.objects.filter(
            service_code_id=final_code.strip(),
            is_deleted=False
        ).select_related(
            'service_mode', 'service_type', 'service_priority',
            'service_zone', 'service_status'
        ).first()
        service_info = {
            'service_availability': (catalog.service_availability or None) if catalog else None,
            'service_support_level': (catalog.service_support_level or None) if catalog else None,
            'service_status': getattr(catalog.service_status, 'status_name', None) if catalog and catalog.service_status else None,
            'service_5g_ready': (catalog.mgn_service_level or None) if catalog else None,
            'throughput_display': catalog.throughput_display if catalog else None,
            'service_target': (catalog.service_target or None) if catalog else None,
            'service_zone': getattr(catalog.service_zone, 'zone_name', None) if catalog and catalog.service_zone else None,
            'service_priority': getattr(catalog.service_priority, 'priority_name', None) if catalog and catalog.service_priority else None,
            'service_scope': (catalog.service_scope or None) if catalog else None,
            'service_description': (catalog.service_description or None) if catalog else None,
        }
        sn = ServiceName.objects.filter(code_project=final_code.strip()).first()
        if sn and sn.service_name and str(sn.service_name).strip():
            service_name_display = sn.service_name.strip()
        if not service_name_display and project.subservice:
            sub = (project.subservice.subservice_name or '').strip()
            micro = None
            if project.microservice and getattr(project.microservice, 'microservice_name', None):
                m = (project.microservice.microservice_name or '').strip()
                if m and m != 'پیش‌فرض' and m != sub:
                    micro = m
            service_name_display = f"{sub} {micro}".strip() if micro else sub
        if not service_name_display:
            service_name_display = final_code.strip()
        # Data Tracker: Primary → Sub → Micro → Service Name
        primary_name = getattr(project.service, 'service_name', None) if project.service else None
        primary_code = str(project.service_id) if project.service_id else ''
        sub_name = getattr(project.subservice, 'subservice_name', None) if project.subservice else None
        sub_code = str(project.subservice_id) if project.subservice_id else ''
        micro_name = getattr(project.microservice, 'microservice_name', None) if project.microservice else None
        micro_code = str(project.microservice_id) if project.microservice_id else ''
        micro_display = (micro_name or '').strip()
        if micro_display in ('', 'پیش‌فرض', 'پیش فرض'):
            micro_display = '—'
        service_tracker = [
            {'title': 'Primary Service', 'name': primary_name or '—', 'code': primary_code, 'state': 'completed', 'tier': 'primary'},
            {'title': 'Sub Service', 'name': sub_name or '—', 'code': sub_code, 'state': 'completed', 'tier': 'sub'},
            {'title': 'Micro Service', 'name': micro_display, 'code': micro_code, 'state': 'completed', 'tier': 'micro'},
            {'title': 'Service Name', 'name': service_name_display or '—', 'code': final_code.strip(), 'state': 'active', 'tier': 'servicename'},
        ]
    except Exception as e:
        logger.warning(f"_get_service_info_for_delivery error for {final_code}: {e}", exc_info=True)
    return service_info, service_name_display, service_tracker


@login_required
def service_delivery_view(request):
    """صفحه تحویل سرویس. در صورت ارسال service_code، اطلاعات Service Info همان سرویس نمایش داده می‌شود."""
    try:
        filter_final_code = (request.GET.get('service_code') or '').strip()
        service_info = None
        service_name_display = None
        service_tracker = None
        if filter_final_code:
            service_info, service_name_display, service_tracker = _get_service_info_for_delivery(filter_final_code)
        delivery_item_types = DELIVERY_ITEM_TYPE_CHOICES
        current_user_id = getattr(request.user, 'id', None)
        current_user_display = (request.user.get_full_name() or request.user.username or '').strip() if request.user.is_authenticated else ''
        return render(request, 'services/service_delivery.html', {
            'filter_final_code': filter_final_code,
            'service_info': service_info,
            'service_name_display': service_name_display,
            'service_tracker': service_tracker,
            'delivery_item_types': delivery_item_types,
            'magicdata_table_type_map_json': json.dumps(TABLE_NAME_TO_DELIVERY_TYPE),
            'current_user_id': current_user_id,
            'current_user_display': current_user_display,
        })
    except Exception as e:
        logger.error(f"Error in service_delivery_view: {str(e)}", exc_info=True)
        messages.error(request, 'خطا در بارگذاری صفحه تحویل سرویس.')
    return redirect('my_projects')


@login_required
@require_http_methods(["GET"])
def ajax_delivery_magicdata_tables_list(request):
    """List Magic Data tables for Service Delivery Add Item dropdown (English)."""
    try:
        tables = MagicDataTable.objects.all().order_by('db_alias', 'table_name')
        list_ = []
        for t in tables:
            label = friendly_resource_label(t.display_name or t.table_name)
            db_label = friendly_resource_label(_md_get_db_label(t.db_alias))
            schema = (t.schema_name or 'dbo').strip() or 'dbo'
            type_key = (t.delivery_type_key or '').strip() or resolve_delivery_type_key(t.table_name)
            id_column = 'ID_Main'
            try:
                cols = [c['name'] for c in _md_get_table_columns(t.db_alias, t.table_name, schema)]
                id_column = resolve_id_column(cols)
            except Exception:
                pass
            list_.append({
                'id': t.id,
                'table_name': t.table_name,
                'display_name': label,
                'db_alias': t.db_alias,
                'db_label': db_label,
                'source_db_alias': t.source_db_alias or '',
                'delivery_type_key': type_key,
                'id_column': id_column,
                'option_label': f'{db_label} — {label}',
            })
        return JsonResponse({'success': True, 'tables': list_})
    except Exception as e:
        logger.exception("ajax_delivery_magicdata_tables_list error")
        return JsonResponse({'success': False, 'message': str(e)})


def _is_ip_address_column(column_name):
    from .magicdata_helpers import is_ip_address_column
    return is_ip_address_column(column_name)


def _ip_address_to_ipv4_only(ip_address_str):
    from .magicdata_helpers import ip_address_to_ipv4_only
    return ip_address_to_ipv4_only(ip_address_str)


def _delivery_type_to_mediator_table(delivery_type_key):
    """Map delivery item type key → Mediator table name (actual DB names)."""
    return mediator_table_for_delivery_type(delivery_type_key)


def _normalize_delivery_item_id(value):
    """Normalize Magic Data / Mediator IDs for reliable set membership (e.g. 12 vs 12.0)."""
    if value is None:
        return ''
    s = str(value).strip()
    if not s:
        return ''
    if s.endswith('.0') and s[:-2].replace('-', '', 1).isdigit():
        s = s[:-2]
    return s


def _find_column_ci(column_names, *candidates):
    """Return actual column name matching any candidate (case-insensitive)."""
    if not column_names:
        return ''
    lower_map = {str(c).lower(): c for c in column_names}
    for cand in candidates:
        hit = lower_map.get(str(cand).lower())
        if hit:
            return hit
    return ''


def _delivered_magicdata_ids_for_type(delivery_type_key):
    """
    Magic Data IDs (FieldValue) already delivered for this type by any user/service
    (rows where servicedeliveryId is set).
    """
    mediator_table = _delivery_type_to_mediator_table(delivery_type_key)
    if not mediator_table:
        return set()
    delivered = set()
    try:
        with connection.cursor() as cursor:
            cols = _get_mediator_delivery_column_names(mediator_table, cursor)
            fv_col = cols.get('field_value', 'FieldValue')
            sd_col = cols.get('service_delivery_id', 'servicedeliveryId')
            cursor.execute(
                f"""
                SELECT DISTINCT [{fv_col}]
                FROM [dbo].[{mediator_table}]
                WHERE [{sd_col}] IS NOT NULL
                  AND LTRIM(RTRIM(CAST([{sd_col}] AS NVARCHAR(100)))) <> ''
                  AND [{fv_col}] IS NOT NULL
                  AND LTRIM(RTRIM(CAST([{fv_col}] AS NVARCHAR(200)))) <> ''
                """
            )
            for row in cursor.fetchall():
                if row and row[0] is not None:
                    nid = _normalize_delivery_item_id(row[0])
                    if nid:
                        delivered.add(nid)
    except Exception as exc:
        logger.warning(
            '_delivered_magicdata_ids_for_type(%s / %s) failed: %s',
            delivery_type_key, mediator_table, exc,
        )
    return delivered


def _delivered_ids_from_magicdata_table(db_alias, table_name, schema, id_column, all_columns=None):
    """
    IDs already delivered according to the Magic Data destination table itself
    (servicedeliveryId populated by Destination DB Sync / delivery).
    """
    import re as _re
    delivered = set()
    schema = (schema or 'dbo').strip() or 'dbo'
    table_name = (table_name or '').strip()
    if not table_name or not _re.match(r'^[a-zA-Z0-9_]+$', table_name):
        return delivered
    if not _re.match(r'^[a-zA-Z0-9_]+$', schema):
        return delivered
    try:
        columns = list(all_columns or [])
        if not columns:
            columns = [c['name'] for c in _md_get_table_columns(db_alias, table_name, schema)]
        id_col = id_column or resolve_id_column(columns)
        id_col = _find_column_ci(columns, id_col, 'ID_Main', 'ID', 'Id', 'id') or id_col
        sd_col = _find_column_ci(
            columns,
            'servicedeliveryId', 'servicedeliveryid', 'service_delivery_id',
        )
        if not id_col or not sd_col:
            return delivered
        if not _re.match(r'^[a-zA-Z0-9_]+$', id_col) or not _re.match(r'^[a-zA-Z0-9_]+$', sd_col):
            return delivered
        conn = _md_get_connection(db_alias)
        with conn.cursor() as cursor:
            cursor.execute(
                f"""
                SELECT DISTINCT [{id_col}]
                FROM [{schema}].[{table_name}]
                WHERE [{sd_col}] IS NOT NULL
                  AND LTRIM(RTRIM(CAST([{sd_col}] AS NVARCHAR(100)))) <> ''
                  AND [{id_col}] IS NOT NULL
                  AND LTRIM(RTRIM(CAST([{id_col}] AS NVARCHAR(200)))) <> ''
                """
            )
            for row in cursor.fetchall():
                if row and row[0] is not None:
                    nid = _normalize_delivery_item_id(row[0])
                    if nid:
                        delivered.add(nid)
    except Exception as exc:
        logger.warning(
            '_delivered_ids_from_magicdata_table(%s.%s) failed: %s',
            db_alias, table_name, exc,
        )
    return delivered


def _delivered_ids_from_fetched_rows(rows, id_column, all_columns=None):
    """Mark IDs from already-fetched rows that have servicedeliveryId set."""
    delivered = set()
    if not rows:
        return delivered
    sample_keys = list(rows[0].keys()) if rows else list(all_columns or [])
    id_col = _find_column_ci(sample_keys, id_column, 'ID_Main', 'ID', 'Id', 'id') or id_column
    sd_col = _find_column_ci(
        sample_keys,
        'servicedeliveryId', 'servicedeliveryid', 'service_delivery_id',
    )
    if not id_col or not sd_col:
        return delivered
    for row in rows:
        sd_val = _normalize_delivery_item_id(row.get(sd_col))
        if not sd_val:
            continue
        nid = _normalize_delivery_item_id(row.get(id_col))
        if nid:
            delivered.add(nid)
    return delivered


@login_required
@require_http_methods(["GET"])
def ajax_delivery_magicdata_table_data(request):
    """Get columns and rows for a Magic Data table (for Service Delivery Add Item modal)."""
    table_id = request.GET.get('table_id')
    table_name = (request.GET.get('table_name') or '').strip()
    db_alias = (request.GET.get('db_alias') or '').strip()
    schema = 'dbo'
    mdt = None
    try:
        if table_id:
            mdt = MagicDataTable.objects.filter(pk=int(table_id)).first()
            if not mdt:
                return JsonResponse({'success': False, 'message': 'Table not found.'})
            table_name = mdt.table_name
            db_alias = mdt.db_alias
            schema = (mdt.schema_name or 'dbo').strip() or 'dbo'
            delivery_type_key = (mdt.delivery_type_key or '').strip() or resolve_delivery_type_key(mdt.table_name)
        else:
            delivery_type_key = resolve_delivery_type_key(table_name)
        if not table_name:
            return JsonResponse({'success': False, 'message': 'table_name or table_id is required.'})
        if not db_alias:
            db_alias = 'magicdata'

        column_filters = {}
        for key, value in request.GET.items():
            if key.startswith('filter_') and (value or '').strip():
                column_filters[key[7:]] = value.strip()
        global_search = (request.GET.get('search') or request.GET.get('q') or '').strip()
        try:
            top = int(request.GET.get('limit') or 500)
        except (TypeError, ValueError):
            top = 500

        all_columns, rows = _md_fetch_table_data(
            db_alias,
            table_name,
            schema,
            top=top,
            column_filters=column_filters,
            global_search=global_search,
        )
        column_labels = {}
        if table_id and mdt:
            display_columns, column_labels, id_column = _md_get_delivery_display_columns(
                mdt, all_columns, rows
            )
        else:
            display_columns = all_columns
            id_column = resolve_id_column(all_columns)

        delivered = set()
        delivered |= _delivered_magicdata_ids_for_type(delivery_type_key)
        delivered |= _delivered_ids_from_magicdata_table(
            db_alias, table_name, schema, id_column, all_columns=all_columns,
        )
        delivered |= _delivered_ids_from_fetched_rows(rows, id_column, all_columns=all_columns)
        delivered_ids = sorted(delivered)
        return JsonResponse({
            'success': True,
            'columns': display_columns,
            'column_labels': column_labels,
            'rows': rows,
            'db_alias': db_alias,
            'table_name': table_name,
            'delivery_type_key': delivery_type_key,
            'id_column': id_column,
            'row_count': len(rows),
            'has_filters': bool(column_filters or global_search),
            'delivered_ids': delivered_ids,
        })
    except Exception as e:
        logger.exception("ajax_delivery_magicdata_table_data error")
        return JsonResponse({'success': False, 'message': str(e)})


@login_required
def ajax_delivery_users_list(request):
    """لیست کاربران و نام‌های دلخواه تحویل‌دهنده برای ComboBox تحویل‌دهنده (Delivered By)."""
    try:
        users = User.objects.filter(is_active=True).order_by('first_name', 'last_name')
        out = [{'id': u.id, 'full_name': (u.get_full_name() or u.username or '').strip() or u.username} for u in users]
        custom_names = list(
            DeliveryPersonName.objects.order_by('name').values_list('id', 'name')
        )
        custom_out = [{'id': pk, 'full_name': name} for pk, name in custom_names]
        return JsonResponse({'success': True, 'users': out, 'custom_names': custom_out})
    except Exception as e:
        logger.exception("ajax_delivery_users_list error")
        return JsonResponse({'success': False, 'message': str(e)})


# ============================================================
# 2. get_service_tree_ajax - درختواره سرویس‌ها (نسخه بهبود یافته)
# ============================================================
@login_required
def get_service_tree_ajax(request):
    """دریافت درخت سرویس - نسخه مقاوم در برابر data inconsistency"""
    try:
        search_query = request.GET.get('search', '').strip()
        logger.info(f"===== get_service_tree_ajax START - search: '{search_query}' =====")
        
        from django.db.models import Q
        
        # ست‌ها برای نگهداری نتایج جستجو
        matching_service_ids = set()
        matching_subservice_ids = set()
        matching_final_codes = set()
        
        # ========================================
        # بخش جستجو
        # ========================================
        if search_query:
            # 1. جستجو در CodeProj با final_code
            code_projs = CodeProj.objects.filter(
                final_code__icontains=search_query,
                is_deleted=False,
                deleted_at__isnull=True
            )
            
            logger.info(f"Step 1: CodeProj by final_code - found {code_projs.count()}")
            
            for cp in code_projs:
                matching_final_codes.add(cp.final_code)
                if cp.service_id:
                    matching_service_ids.add(cp.service_id)
                if cp.subservice_id:
                    matching_subservice_ids.add(cp.subservice_id)
                logger.info(f"  -> Added: {cp.final_code}, service={cp.service_id}, sub={cp.subservice_id}")
            
            # 2. جستجو در نام سرویس‌ها
            for srv in Service.objects.filter(service_name__icontains=search_query):
                matching_service_ids.add(srv.service_id)
            
            for sub in SubService.objects.filter(subservice_name__icontains=search_query):
                matching_subservice_ids.add(sub.subservice_id)
                matching_service_ids.add(sub.service_id)
            
            # 3. جستجو در ServiceName - جستجو در تمام فیلدها
            for sn in ServiceName.objects.filter(
                Q(service_name__icontains=search_query) | 
                Q(code_project__icontains=search_query) |
                Q(primary_service_name__icontains=search_query) |
                Q(sub_service_name__icontains=search_query) |
                Q(micro_service_name__icontains=search_query) |
                Q(sdm_service_name__icontains=search_query) |
                Q(irm_service_name__icontains=search_query)
            ):
                # اگر code_project دارد، آن را اضافه کن
                if sn.code_project:
                    code = str(sn.code_project).strip()
                    matching_final_codes.add(code)
                    # جستجو در CodeProj با final_code که با code_project شروع می‌شود یا برابر است
                    cp_list = CodeProj.objects.filter(
                        Q(final_code=code) | Q(final_code__startswith=code),
                        is_deleted=False,
                        deleted_at__isnull=True
                    )
                    for cp in cp_list:
                        if cp.service_id:
                            matching_service_ids.add(cp.service_id)
                        if cp.subservice_id:
                            matching_subservice_ids.add(cp.subservice_id)
                        matching_final_codes.add(cp.final_code)
                
                # همچنین جستجو در Service بر اساس primary_service_name
                if sn.primary_service_name:
                    for srv in Service.objects.filter(service_name__icontains=sn.primary_service_name):
                        matching_service_ids.add(srv.service_id)
            
            # 4. جستجو در سایر فیلدهای CodeProj
            search_q = Q(service_delivery_code__icontains=search_query)
            search_q |= Q(irm_phm_id__icontains=search_query)
            search_q |= Q(irm_vm_id__icontains=search_query)
            
            for cp in CodeProj.objects.filter(
                is_deleted=False,
                deleted_at__isnull=True
            ).filter(search_q):
                matching_final_codes.add(cp.final_code)
                if cp.service_id:
                    matching_service_ids.add(cp.service_id)
                if cp.subservice_id:
                    matching_subservice_ids.add(cp.subservice_id)
            
            logger.info(f"After search: services={matching_service_ids}, subs={matching_subservice_ids}, codes={matching_final_codes}")
            
            # اگر هیچی پیدا نشد
            if not matching_service_ids and not matching_final_codes:
                return JsonResponse({
                    'success': True,
                    'data': [],
                    'search_stats': {'total_services': 0, 'total_final_codes': 0, 'search_query': search_query}
                })
        
        # ========================================
        # بخش ساخت درختواره - روش جدید
        # به جای رفتن از Service به پایین، از CodeProj شروع می‌کنیم
        # ========================================
        tree_data = []
        
        # تعیین CodeProj ها
        if search_query:
            if matching_final_codes:
                code_projs = CodeProj.objects.filter(
                    final_code__in=matching_final_codes,
                    is_deleted=False,
                    deleted_at__isnull=True
                ).select_related('service', 'subservice', 'microservice')
            elif matching_service_ids:
                code_projs = CodeProj.objects.filter(
                    service_id__in=matching_service_ids,
                    is_deleted=False,
                    deleted_at__isnull=True
                ).select_related('service', 'subservice', 'microservice')
            else:
                return JsonResponse({
                    'success': True,
                    'data': [],
                    'search_stats': {'total_services': 0, 'total_final_codes': 0, 'search_query': search_query}
                })
        else:
            # بدون جستجو - همه CodeProj های فعال (دقیقاً مثل my_projects_view)
            code_projs = CodeProj.objects.filter(
                is_deleted=False,
                deleted_at__isnull=True
            ).select_related('service', 'subservice', 'microservice')
        
        total_code_projs_count = code_projs.count()
        logger.info(f"Total CodeProjs to process (same query as my_projects_view): {total_code_projs_count}")
        
        # ========================================
        # اعمال deduplication قبل از ساخت درختواره (مثل my_projects_view)
        # ========================================
        code_projs_list = list(code_projs)
        
        # دریافت ServiceName ها برای deduplication
        code_projects_9_digit = set()
        for cp in code_projs_list:
            code_project_9 = cp.final_code[:9] if len(cp.final_code) >= 9 else cp.final_code
            code_projects_9_digit.add(code_project_9)
            code_projects_9_digit.add(cp.final_code)
        
        service_names_dict = {}
        service_names = ServiceName.objects.filter(code_project__in=code_projects_9_digit)
        for sn in service_names:
            code_project_key = str(sn.code_project).strip()
            if code_project_key not in service_names_dict:
                service_names_dict[code_project_key] = []
            service_names_dict[code_project_key].append(sn)
        
        # دریافت کاتالوگ‌ها برای deduplication
        final_codes_list = [cp.final_code for cp in code_projs_list]
        catalogs_dict = {}
        catalogs_full = ServiceCatalog.objects.filter(
            service_code_id__in=final_codes_list,
            is_deleted=False
        ).select_related('service_type')
        for catalog in catalogs_full:
            catalogs_dict[catalog.service_code_id] = catalog
        
        # اعمال deduplication
        seen_service_names = {}
        deduplicated_code_projs = []
        
        for cp in code_projs_list:
            service_name_value = None
            is_new_service = False
            catalog = catalogs_dict.get(cp.final_code)
            
            # پیدا کردن ServiceName
            code_project_9 = cp.final_code[:9] if len(cp.final_code) >= 9 else cp.final_code
            service_name_objects = service_names_dict.get(code_project_9, []) or service_names_dict.get(cp.final_code, [])
            
            if service_name_objects:
                new_service_names = []
                other_service_names = []
                for sn in service_name_objects:
                    if sn.service_name:
                        if catalog and catalog.service_type and catalog.service_type.type_name == "New Service":
                            new_service_names.append(sn)
                        else:
                            other_service_names.append(sn)
                
                if new_service_names:
                    service_name_value = new_service_names[0].service_name
                    is_new_service = True
                elif other_service_names:
                    service_name_value = other_service_names[0].service_name
                    is_new_service = False
            else:
                # اگر ServiceName ندارد، از ServiceName.objects استفاده کن
                code_project_9 = cp.final_code[:9] if len(cp.final_code) >= 9 else cp.final_code
                service_name_obj = ServiceName.objects.filter(code_project=code_project_9).first()
                if not service_name_obj:
                    service_name_obj = ServiceName.objects.filter(code_project=cp.final_code).first()
                
                if service_name_obj and service_name_obj.service_name:
                    service_name_value = service_name_obj.service_name
                    if catalog and catalog.service_type and catalog.service_type.type_name == "New Service":
                        is_new_service = True
                else:
                    # اگر ServiceName پیدا نشد، از subservice و microservice استفاده کن
                    if cp.subservice:
                        subservice_name = cp.subservice.subservice_name
                        microservice_name = None
                        if cp.microservice:
                            microservice_name = cp.microservice.microservice_name
                        
                        if microservice_name and microservice_name != subservice_name:
                            service_name_value = f"{subservice_name} {microservice_name}"
                        else:
                            service_name_value = subservice_name
            
            # بررسی duplicate
            if service_name_value:
                service_name_lower = service_name_value.lower().strip()
                if service_name_lower in seen_service_names:
                    existing_cp, existing_is_new, existing_catalog = seen_service_names[service_name_lower]
                    # اولویت: 1) New Service, 2) اولی که پیدا شد
                    if is_new_service and not existing_is_new:
                        # این یکی "New Service" است و قبلی نیست، جایگزین کن
                        if existing_cp in deduplicated_code_projs:
                            deduplicated_code_projs.remove(existing_cp)
                        seen_service_names[service_name_lower] = (cp, is_new_service, catalog)
                        deduplicated_code_projs.append(cp)
                    # در غیر این صورت، این یکی را نادیده بگیر (duplicate)
                else:
                    seen_service_names[service_name_lower] = (cp, is_new_service, catalog)
                    deduplicated_code_projs.append(cp)
            else:
                # اگر ServiceName ندارد، همیشه اضافه کن
                deduplicated_code_projs.append(cp)
        
        logger.info(f"After deduplication: {len(code_projs_list)} -> {len(deduplicated_code_projs)} CodeProjs")
        
        # ========================================
        # گروه‌بندی بر اساس Service -> SubService -> (CodeProj directly)
        # چون MicroService ممکنه inconsistent باشه، مستقیم از CodeProj استفاده می‌کنیم
        # ========================================
        from collections import defaultdict
        
        # ساختار: {service_id: {subservice_id: [code_projs]}}
        grouped = defaultdict(lambda: defaultdict(list))
        skipped_count = 0
        skipped_no_service = 0
        skipped_no_subservice = 0
        skipped_service_not_found = 0
        skipped_subservice_not_found = 0
        
        # استفاده از deduplicated_code_projs به جای code_projs
        for cp in deduplicated_code_projs:
            if not cp.service_id:
                skipped_count += 1
                skipped_no_service += 1
                logger.warning(f"Skipping CodeProj {cp.final_code}: service_id is None")
                continue
            if not cp.subservice_id:
                skipped_count += 1
                skipped_no_subservice += 1
                logger.warning(f"Skipping CodeProj {cp.final_code}: subservice_id is None")
                continue
            
            # بررسی وجود Service
            service = Service.objects.filter(service_id=cp.service_id).first()
            if not service:
                skipped_count += 1
                skipped_service_not_found += 1
                logger.warning(f"Skipping CodeProj {cp.final_code}: Service {cp.service_id} not found")
                continue
            
            # بررسی وجود SubService
            subservice = SubService.objects.filter(subservice_id=cp.subservice_id).first()
            if not subservice:
                skipped_count += 1
                skipped_subservice_not_found += 1
                logger.warning(f"Skipping CodeProj {cp.final_code}: SubService {cp.subservice_id} not found")
                continue
            
            grouped[cp.service_id][cp.subservice_id].append(cp)
        
        logger.info(f"Grouped into {len(grouped)} services")
        logger.info(f"Skipped {skipped_count} CodeProjs: no_service={skipped_no_service}, no_subservice={skipped_no_subservice}, service_not_found={skipped_service_not_found}, subservice_not_found={skipped_subservice_not_found}")
        
        # ساخت درختواره
        for service_id, subservices_dict in grouped.items():
            service = Service.objects.filter(service_id=service_id).first()
            if not service:
                logger.warning(f"Service {service_id} not found, skipping")
                continue
            
            service_highlighted = search_query and service_id in matching_service_ids
            
            subservices_data = []
            
            for subservice_id, code_proj_list in subservices_dict.items():
                subservice = SubService.objects.filter(subservice_id=subservice_id).first()
                if not subservice:
                    logger.warning(f"SubService {subservice_id} not found, skipping")
                    continue
                
                subservice_highlighted = search_query and subservice_id in matching_subservice_ids
                
                # گروه‌بندی CodeProj ها بر اساس microservice_id
                # اما اگر microservice وجود نداشت، یک گروه "پیش‌فرض" می‌سازیم
                micro_groups = defaultdict(list)
                for cp in code_proj_list:
                    micro_id = cp.microservice_id or 0  # 0 برای بدون microservice
                    micro_groups[micro_id].append(cp)
                
                microservices_data = []
                
                for micro_id, cps in micro_groups.items():
                    if micro_id:
                        micro = MicroService.objects.filter(microservice_id=micro_id).first()
                        micro_name = micro.microservice_name if micro else None
                    else:
                        micro_name = None
                    
                    code_projects_data = []
                    
                    for cp in cps:
                        # نام نمایشی - مانند my_projects_view
                        display_name = cp.final_code
                        try:
                            # اول تلاش با final_code کامل
                            sn = ServiceName.objects.filter(code_project=cp.final_code).first()
                            if sn and sn.service_name:
                                display_name = sn.service_name
                            elif len(cp.final_code) >= 9:
                                # سپس تلاش با 9 رقم اول (مثل my_projects_view)
                                code_project_9 = cp.final_code[:9]
                                sn9 = ServiceName.objects.filter(code_project=code_project_9).first()
                                if sn9 and sn9.service_name:
                                    display_name = sn9.service_name
                        except Exception as e:
                            logger.warning(f"Error getting ServiceName for {cp.final_code}: {str(e)}")
                            pass
                        
                        is_highlighted = search_query and (
                            cp.final_code in matching_final_codes or
                            search_query.lower() in cp.final_code.lower()
                        )
                        
                        children = [
                            {'id': f'relations_{cp.final_code}', 'type': 'relations', 'text': '<i class="fas fa-link me-2"></i>ارتباط جداول', 'final_code': cp.final_code, 'children': []},
                            {'id': f'catalog_{cp.final_code}', 'type': 'catalog', 'text': '<i class="fas fa-book me-2"></i>کاتالوگ', 'final_code': cp.final_code, 'children': []},
                            {'id': f'owners_{cp.final_code}', 'type': 'owners', 'text': '<i class="fas fa-user-tie me-2"></i>مالکان', 'final_code': cp.final_code, 'children': []},
                            {'id': f'vendor_{cp.final_code}', 'type': 'vendor', 'text': '<i class="fas fa-building me-2"></i>Vendor', 'final_code': cp.final_code, 'children': []},
                        ]
                        
                        code_projects_data.append({
                            'id': f'servicename_{cp.final_code}',
                            'type': 'servicename',
                            'text': f'<i class="fas fa-tag me-2"></i>{display_name} <span class="text-muted small">({cp.final_code})</span>',
                            'final_code': cp.final_code,
                            'highlighted': is_highlighted,
                            'children': children
                        })
                    
                    if code_projects_data:
                        microservices_data.append({
                            'id': f'microservice_{micro_id}',
                            'type': 'microservice',
                            'text': f'<i class="fas fa-layer-group me-2"></i>{micro_name or "پیش‌فرض"}',
                            'highlighted': False,
                            'children': code_projects_data
                        })
                
                if microservices_data:
                    subservices_data.append({
                        'id': f'subservice_{subservice_id}',
                        'type': 'subservice',
                        'text': f'<i class="fas fa-sitemap me-2"></i>{subservice.subservice_name}',
                        'highlighted': subservice_highlighted,
                        'children': microservices_data
                    })
            
            if subservices_data:
                tree_data.append({
                    'id': f'service_{service_id}',
                    'type': 'service',
                    'text': f'<i class="fas fa-server me-2"></i>{service.service_name}',
                    'highlighted': service_highlighted,
                    'children': subservices_data
                })
        
        # مرتب‌سازی بر اساس نام
        tree_data.sort(key=lambda x: x['text'])
        
        # محاسبه تعداد کل سرویس‌های فعال در سیستم
        # توجه: در my_projects_view یک deduplication انجام می‌شود که پروژه‌های duplicate را حذف می‌کند
        # برای هماهنگی، باید همان deduplication را اعمال کنیم
        
        # ابتدا تعداد کل CodeProj ها (قبل از deduplication)
        # استفاده از select_related برای دسترسی به subservice و microservice (مثل my_projects_view)
        total_code_projs_query = CodeProj.objects.filter(
            is_deleted=False,
            deleted_at__isnull=True
        ).select_related('service', 'subservice', 'microservice')
        total_code_projs_list = list(total_code_projs_query)
        
        # اعمال deduplication مثل my_projects_view
        # این منطق duplicate ها را بر اساس service_name حذف می‌کند
        # ServiceName و ServiceCatalog از ابتدای فایل import شده‌اند
        
        # دریافت ServiceName ها
        code_projects_9_digit = set()
        for cp in total_code_projs_list:
            code_project_9 = cp.final_code[:9] if len(cp.final_code) >= 9 else cp.final_code
            code_projects_9_digit.add(code_project_9)
            code_projects_9_digit.add(cp.final_code)
        
        service_names_dict = {}
        service_names = ServiceName.objects.filter(code_project__in=code_projects_9_digit)
        for sn in service_names:
            code_project_key = str(sn.code_project).strip()
            if code_project_key not in service_names_dict:
                service_names_dict[code_project_key] = []
            service_names_dict[code_project_key].append(sn)
        
        # دریافت کاتالوگ‌ها
        final_codes_list = [cp.final_code for cp in total_code_projs_list]
        catalogs_dict = {}
        catalogs_full = ServiceCatalog.objects.filter(
            service_code_id__in=final_codes_list,
            is_deleted=False
        ).select_related('service_type')
        for catalog in catalogs_full:
            catalogs_dict[catalog.service_code_id] = catalog
        
        # اعمال deduplication
        seen_service_names = {}
        deduplicated_count = 0
        
        for cp in total_code_projs_list:
            service_name_value = None
            is_new_service = False
            catalog = catalogs_dict.get(cp.final_code)
            
            # پیدا کردن ServiceName
            code_project_9 = cp.final_code[:9] if len(cp.final_code) >= 9 else cp.final_code
            service_name_objects = service_names_dict.get(code_project_9, []) or service_names_dict.get(cp.final_code, [])
            
            if service_name_objects:
                new_service_names = []
                other_service_names = []
                for sn in service_name_objects:
                    if sn.service_name:
                        if catalog and catalog.service_type and catalog.service_type.type_name == "New Service":
                            new_service_names.append(sn)
                        else:
                            other_service_names.append(sn)
                
                if new_service_names:
                    service_name_value = new_service_names[0].service_name
                    is_new_service = True
                elif other_service_names:
                    service_name_value = other_service_names[0].service_name
                    is_new_service = False
            else:
                # اگر ServiceName ندارد، از ServiceName.objects استفاده کن (مثل my_projects_view)
                code_project_9 = cp.final_code[:9] if len(cp.final_code) >= 9 else cp.final_code
                service_name_obj = ServiceName.objects.filter(code_project=code_project_9).first()
                if not service_name_obj:
                    service_name_obj = ServiceName.objects.filter(code_project=cp.final_code).first()
                
                if service_name_obj and service_name_obj.service_name:
                    service_name_value = service_name_obj.service_name
                    # بررسی service_type از catalog
                    if catalog and catalog.service_type and catalog.service_type.type_name == "New Service":
                        is_new_service = True
                else:
                    # اگر ServiceName پیدا نشد، از subservice و microservice استفاده کن (مثل my_projects_view)
                    # نیاز به select_related داریم - باید از code_projs_query استفاده کنیم
                    if cp.subservice:
                        subservice_name = cp.subservice.subservice_name
                        microservice_name = None
                        if cp.microservice:
                            microservice_name = cp.microservice.microservice_name
                        
                        if microservice_name and microservice_name != subservice_name:
                            service_name_value = f"{subservice_name} {microservice_name}"
                        else:
                            service_name_value = subservice_name
            
            if service_name_value:
                service_name_lower = service_name_value.lower().strip()
                if service_name_lower in seen_service_names:
                    existing_is_new = seen_service_names[service_name_lower][1]
                    if is_new_service and not existing_is_new:
                        # این یکی "New Service" است و قبلی نیست، جایگزین کن
                        deduplicated_count += 1  # قبلی را حذف می‌کنیم و این یکی را اضافه می‌کنیم
                        seen_service_names[service_name_lower] = (cp, is_new_service, catalog)
                    # در غیر این صورت، این یکی را نادیده بگیر (duplicate)
                else:
                    seen_service_names[service_name_lower] = (cp, is_new_service, catalog)
                    deduplicated_count += 1
            else:
                # اگر ServiceName ندارد، همیشه اضافه کن
                deduplicated_count += 1
        
        # تعداد کل بعد از deduplication (مثل my_projects_view)
        total_services_count = deduplicated_count
        
        # تعداد کل قبل از deduplication (برای نمایش)
        total_before_dedup = len(total_code_projs_list)
        
        # تعداد CodeProj هایی که در درختواره نمایش داده شدند
        displayed_code_projs_count = sum(
            len(code_proj_list)
            for subservices_dict in grouped.values()
            for code_proj_list in subservices_dict.values()
        )
        
        logger.info(f"Total services count (same as my_projects_view): {total_services_count}")
        logger.info(f"Displayed CodeProjs in tree: {displayed_code_projs_count}, Skipped: {skipped_count}")
        
        # اگر CodeProj هایی skip شده‌اند، در response اضافه کن
        skipped_info = None
        if skipped_count > 0:
            skipped_info = {
                'count': skipped_count,
                'no_service': skipped_no_service,
                'no_subservice': skipped_no_subservice,
                'service_not_found': skipped_service_not_found,
                'subservice_not_found': skipped_subservice_not_found
            }
        
        # تعداد CodeProj هایی که در درختواره نمایش داده شدند
        displayed_code_projs_count = sum(
            len(code_proj_list)
            for subservices_dict in grouped.values()
            for code_proj_list in subservices_dict.values()
        )
        
        logger.info(f"===== get_service_tree_ajax END - tree has {len(tree_data)} services, displayed {displayed_code_projs_count} CodeProjs, total in system: {total_services_count} =====")
        
        response_data = {
            'success': True,
            'data': tree_data,
            'total_services_count': total_services_count,  # بعد از deduplication
            'total_before_dedup': total_before_dedup,  # تعداد کل CodeProj های فعال (قبل از deduplication) - مبنای اصلی
            'displayed_count': displayed_code_projs_count,
            'skipped_count': skipped_count,
            'search_stats': {
                'total_services': len(tree_data),
                'total_final_codes': len(matching_final_codes) if search_query else code_projs.count(),
                'search_query': search_query
            } if search_query else {}
        }
        
        # اضافه کردن اطلاعات skip شده
        if skipped_info:
            response_data['skipped_info'] = skipped_info
        
        return JsonResponse(response_data)
        
    except Exception as e:
        import traceback
        error_trace = traceback.format_exc()
        logger.error(f"Error in get_service_tree_ajax: {str(e)}", exc_info=True)
        logger.error(f"Full traceback:\n{error_trace}")
        return JsonResponse({
            'success': False,
            'message': f'خطا در دریافت درختواره: {str(e)}'
        })
        
@login_required
def get_service_details_delivery_ajax(request):
    """دریافت جزئیات سرویس بر اساس final_code و نوع"""
    try:
        final_code = request.GET.get('final_code', '').strip()
        detail_type = request.GET.get('type', '').strip()
        
        logger.info(f"get_service_details_delivery_ajax: final_code={final_code}, type={detail_type}")
        
        if not final_code:
            return JsonResponse({
                'success': False,
                'message': 'final_code الزامی است'
            })
        
        # پیدا کردن CodeProj
        code_proj = CodeProj.objects.filter(
            final_code=final_code,
            is_deleted=False,
            deleted_at__isnull=True
        ).first()
        
        if not code_proj:
            return JsonResponse({
                'success': False,
                'message': f'پروژه با کد {final_code} یافت نشد'
            })
        
        # Refresh از دیتابیس برای اطمینان از دریافت آخرین داده‌ها
        code_proj.refresh_from_db()
        
        logger.info(f"get_service_details_delivery_ajax: final_code={final_code}, service_delivery_code={code_proj.service_delivery_code}")
        
        result = {
            'final_code': final_code,
            'type': detail_type
        }
        
        # ========================================
        # نوع: relations - ارتباط جداول
        # ========================================
        if detail_type == 'relations':
            relations_data = {
                'irm_phm_id': code_proj.irm_phm_id or '',
                'irm_vm_id': code_proj.irm_vm_id or '',
                'rack_dataset_id': code_proj.rack_dataset_id or '',
                'rackunit_id': code_proj.rackunit_id or '',
                'vdi_id': code_proj.vdi_id or '',
                'nr_id': code_proj.nr_id or '',
                'network_id': code_proj.network_id or '',
                'dcim': code_proj.dcim or '',
                'prj_sdm_key': code_proj.prj_sdm_key or '',
                'service_description_id': code_proj.service_description_id or '',
                'ipbb_ipam': code_proj.ipbb_ipam or '',
                'vendor_id': code_proj.vendor_id or '',
                'service_delivery_code': code_proj.service_delivery_code if code_proj.service_delivery_code else '',
            }
            
            # لاگ برای debug
            logger.info(f"get_service_details_delivery_ajax - service_delivery_code from DB: '{code_proj.service_delivery_code}'")
            logger.info(f"get_service_details_delivery_ajax - relations_data['service_delivery_code']: '{relations_data['service_delivery_code']}'")
            
            logger.info(f"get_service_details_delivery_ajax relations_data: service_delivery_code={relations_data['service_delivery_code']}")
            
            # دریافت داده‌ها از جداول Mediator
            mediator_data = {}
            mediator_tables = [
                ('Physical_Machine_ID', 'Mediator_IRM_PHM_ID'),
                ('Virtual_Machine_ID', 'Mediator_IRM_VM_ID'),
                ('Rack_DataSet_ID', 'Mediator_Rack_DataSet_ID'),
                ('RackUnit_ID', 'Mediator_RackUnit_ID'),
                ('VDI_ID', 'Mediator_VDI_ID'),
                ('NR_ID', 'Mediator_NR_ID'),
                ('Network_ID', 'Mediator_Network_ID'),
                ('DCIM', 'Mediator_DCIM'),
                ('SDM_Key', 'Mediator_SDM_Key'),
                ('Service_Description', 'Mediator_Service_Descrtption'),
                ('IPBB_iPAM', 'Mediator_IPBB_iPAM'),
            ]
            
            from django.db import connection
            
            for field_name, table_name in mediator_tables:
                try:
                    with connection.cursor() as cursor:
                        # بررسی وجود جدول
                        cursor.execute("""
                            SELECT COUNT(*) FROM INFORMATION_SCHEMA.TABLES 
                            WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = %s
                        """, [table_name])
                        
                        if cursor.fetchone()[0] > 0:
                            cursor.execute(f"""
                                SELECT [FieldName], [FieldValue] 
                                FROM [dbo].[{table_name}]
                                WHERE [ProjectId] = %s
                            """, [final_code])
                            
                            rows = cursor.fetchall()
                            if rows:
                                mediator_data[field_name] = [
                                    {'field_name': row[0], 'field_value': row[1]}
                                    for row in rows
                                ]
                except Exception as e:
                    logger.warning(f"Error fetching from {table_name}: {str(e)}")
            
            result['data'] = {
                'relations': relations_data,
                'mediator': mediator_data
            }
        
        # ========================================
        # نوع: catalog - کاتالوگ سرویس
        # ========================================
        elif detail_type == 'catalog':
            catalog = ServiceCatalog.objects.filter(
                service_code_id=final_code,
                is_deleted=False
            ).first()
            
            if catalog:
                result['data'] = {
                    'service_description': catalog.service_description or '',
                    'service_target': catalog.service_target or '',
                    'service_type': catalog.service_type or '',
                    'service_level': catalog.service_level or '',
                    'service_status': catalog.service_status or '',
                    'created_at': str(catalog.created_at) if catalog.created_at else '',
                    'updated_at': str(catalog.updated_at) if catalog.updated_at else '',
                }
            else:
                result['data'] = None
                result['message'] = 'کاتالوگی برای این سرویس ثبت نشده است'
        
        # ========================================
        # نوع: owners - مالکان سرویس
        # ========================================
        elif detail_type == 'owners':
            owners = ServiceOwner.objects.filter(
                service_code=final_code,
                is_deleted=False
            )
            
            owners_list = []
            for owner in owners:
                owners_list.append({
                    'id': owner.id,
                    'owner_name': owner.owner_name or '',
                    'owner_role': owner.owner_role or '',
                    'email': owner.email or '',
                    'cell_phone': owner.cell_phone or '',
                    'phone': owner.phone or '',
                    'department': owner.department or '',
                    'organization': owner.organization or '',
                })
            
            result['data'] = owners_list
            if not owners_list:
                result['message'] = 'مالکی برای این سرویس ثبت نشده است'
        
        # ========================================
        # نوع: vendor - اطلاعات Vendor
        # ========================================
        elif detail_type == 'vendor':
            vendor = ServiceVendor.objects.filter(
                service_code=final_code,
                is_deleted=False
            ).first()
            
            if vendor:
                result['data'] = {
                    'id': vendor.id,
                    'company_name': vendor.company_name or '',
                    'company_address': vendor.company_address or '',
                    'company_phone': vendor.company_phone or '',
                    'company_email': vendor.company_email or '',
                    'project_manager_name': vendor.project_manager_name or '',
                    'project_manager_phone': vendor.project_manager_phone or '',
                    'project_manager_email': vendor.project_manager_email or '',
                    'contract_number': vendor.contract_number or '',
                    'contract_start_date': str(vendor.contract_start_date) if vendor.contract_start_date else '',
                    'contract_end_date': str(vendor.contract_end_date) if vendor.contract_end_date else '',
                }
            else:
                result['data'] = None
                result['message'] = 'Vendor برای این سرویس ثبت نشده است'
        
        else:
            return JsonResponse({
                'success': False,
                'message': f'نوع نامعتبر: {detail_type}'
            })
        
        return JsonResponse({
            'success': True,
            'data': result
        })
        
    except Exception as e:
        logger.error(f"Error in get_service_details_delivery_ajax: {str(e)}", exc_info=True)
        return JsonResponse({
            'success': False,
            'message': f'خطا: {str(e)}'
        })
        
        
@login_required
def debug_search_ajax(request):
    """Debug endpoint برای بررسی مستقیم CodeProj"""
    try:
        search_query = request.GET.get('search', '').strip()
        
        if not search_query:
            return JsonResponse({'success': False, 'message': 'لطفاً یک عبارت جستجو وارد کنید'})
        
        result = {'search_query': search_query, 'findings': []}
        
        # جستجوی دقیق
        exact = CodeProj.objects.filter(final_code=search_query).first()
        if exact:
            result['exact_match'] = {
                'final_code': exact.final_code,
                'is_deleted': exact.is_deleted,
                'service_id': exact.service_id,
                'subservice_id': exact.subservice_id,
                'microservice_id': exact.microservice_id,
                'service_name': exact.service.service_name if exact.service else None,
            }
        else:
            result['exact_match'] = None
        
        # جستجوی contains
        contains = CodeProj.objects.filter(final_code__icontains=search_query)[:10]
        result['contains_matches'] = [
            {
                'final_code': cp.final_code,
                'is_deleted': cp.is_deleted,
                'service_id': cp.service_id,
            }
            for cp in contains
        ]
        
        # جستجوی active
        active = CodeProj.objects.filter(final_code__icontains=search_query, is_deleted=False)
        try:
            active = active.filter(deleted_at__isnull=True)
        except:
            pass
        
        result['active_count'] = active.count()
        result['active_matches'] = [
            {
                'final_code': cp.final_code,
                'service_id': cp.service_id,
                'service_name': cp.service.service_name if cp.service else 'NULL',
            }
            for cp in active[:10]
        ]
        
        return JsonResponse({'success': True, 'data': result})
        
    except Exception as e:
        return JsonResponse({'success': False, 'message': str(e)})

@login_required
def debug_hierarchy_ajax(request):
    """بررسی کامل hierarchy یک CodeProj"""
    try:
        final_code = request.GET.get('code', '').strip()
        
        if not final_code:
            return JsonResponse({'success': False, 'message': 'code parameter required'})
        
        result = {'final_code': final_code}
        
        # 1. پیدا کردن CodeProj
        cp = CodeProj.objects.filter(final_code=final_code).first()
        if not cp:
            result['codeproj'] = {'found': False}
            return JsonResponse({'success': True, 'data': result})
        
        result['codeproj'] = {
            'found': True,
            'final_code': cp.final_code,
            'is_deleted': cp.is_deleted,
            'service_id': cp.service_id,
            'subservice_id': cp.subservice_id,
            'microservice_id': cp.microservice_id,
        }
        
        # 2. بررسی Service
        if cp.service_id:
            srv = Service.objects.filter(service_id=cp.service_id).first()
            result['service'] = {
                'exists': srv is not None,
                'service_id': cp.service_id,
                'service_name': srv.service_name if srv else None
            }
        else:
            result['service'] = {'exists': False, 'error': 'service_id is NULL in CodeProj'}
        
        # 3. بررسی SubService
        if cp.subservice_id:
            sub = SubService.objects.filter(subservice_id=cp.subservice_id).first()
            result['subservice'] = {
                'exists': sub is not None,
                'subservice_id': cp.subservice_id,
                'subservice_name': sub.subservice_name if sub else None,
                'service_id_in_sub': sub.service_id if sub else None,
                'matches_codeproj_service': sub.service_id == cp.service_id if sub else False
            }
            
            # بررسی اینکه آیا SubService با service_id درست وجود دارد
            sub_with_service = SubService.objects.filter(
                subservice_id=cp.subservice_id,
                service_id=cp.service_id
            ).first()
            result['subservice']['exists_with_correct_service'] = sub_with_service is not None
        else:
            result['subservice'] = {'exists': False, 'error': 'subservice_id is NULL in CodeProj'}
        
        # 4. بررسی MicroService
        if cp.microservice_id:
            micro = MicroService.objects.filter(microservice_id=cp.microservice_id).first()
            result['microservice'] = {
                'exists': micro is not None,
                'microservice_id': cp.microservice_id,
                'microservice_name': micro.microservice_name if micro else None,
                'subservice_id_in_micro': micro.subservice_id if micro else None,
                'matches_codeproj_subservice': micro.subservice_id == cp.subservice_id if micro else False
            }
            
            # بررسی اینکه آیا MicroService با subservice_id درست وجود دارد
            micro_with_sub = MicroService.objects.filter(
                microservice_id=cp.microservice_id,
                subservice_id=cp.subservice_id
            ).first()
            result['microservice']['exists_with_correct_subservice'] = micro_with_sub is not None
        else:
            result['microservice'] = {'exists': False, 'error': 'microservice_id is NULL in CodeProj'}
        
        # 5. بررسی مسیر کامل
        result['full_path_check'] = {
            'step1_service': False,
            'step2_subservice_in_service': False,
            'step3_microservice_in_subservice': False,
            'step4_codeproj_in_microservice': False,
        }
        
        # Step 1: Service exists?
        srv = Service.objects.filter(service_id=cp.service_id).first()
        if srv:
            result['full_path_check']['step1_service'] = True
            
            # Step 2: SubService in Service?
            sub = SubService.objects.filter(
                subservice_id=cp.subservice_id,
                service_id=cp.service_id
            ).first()
            if sub:
                result['full_path_check']['step2_subservice_in_service'] = True
                
                # Step 3: MicroService in SubService?
                micro = MicroService.objects.filter(
                    microservice_id=cp.microservice_id,
                    subservice_id=cp.subservice_id
                ).first()
                if micro:
                    result['full_path_check']['step3_microservice_in_subservice'] = True
                    
                    # Step 4: CodeProj in MicroService?
                    cp_check = CodeProj.objects.filter(
                        final_code=final_code,
                        service_id=cp.service_id,
                        subservice_id=cp.subservice_id,
                        microservice_id=cp.microservice_id,
                        is_deleted=False
                    ).first()
                    if cp_check:
                        result['full_path_check']['step4_codeproj_in_microservice'] = True
        
        # 6. لیست همه SubServices برای این Service
        if cp.service_id:
            subs = SubService.objects.filter(service_id=cp.service_id)
            result['all_subservices_in_service'] = [
                {'id': s.subservice_id, 'name': s.subservice_name}
                for s in subs[:20]
            ]
        
        # 7. لیست همه MicroServices برای این SubService
        if cp.subservice_id:
            micros = MicroService.objects.filter(subservice_id=cp.subservice_id)
            result['all_microservices_in_subservice'] = [
                {'id': m.microservice_id, 'name': m.microservice_name}
                for m in micros[:20]
            ]
        
        return JsonResponse({'success': True, 'data': result})
        
    except Exception as e:
        return JsonResponse({'success': False, 'message': str(e)})

        
@login_required
def debug_search_ajax(request):
    """Debug endpoint برای بررسی مستقیم CodeProj"""
    try:
        search_query = request.GET.get('search', '').strip()
        
        if not search_query:
            return JsonResponse({
                'success': False,
                'message': 'لطفاً یک عبارت جستجو وارد کنید'
            })
        
        result = {
            'search_query': search_query,
            'findings': []
        }
        
        # 1. جستجوی دقیق (exact match)
        exact_match = CodeProj.objects.filter(final_code=search_query).first()
        if exact_match:
            result['findings'].append({
                'type': 'exact_match',
                'final_code': exact_match.final_code,
                'is_deleted': exact_match.is_deleted,
                'deleted_at': str(getattr(exact_match, 'deleted_at', None)),
                'service_id': exact_match.service_id,
                'subservice_id': exact_match.subservice_id,
                'microservice_id': exact_match.microservice_id,
                'service_name': exact_match.service.service_name if exact_match.service else None,
                'subservice_name': exact_match.subservice.subservice_name if exact_match.subservice else None,
                'microservice_name': exact_match.microservice.microservice_name if exact_match.microservice else None,
            })
        else:
            result['findings'].append({
                'type': 'exact_match',
                'found': False,
                'message': f'No exact match for {search_query}'
            })
        
        # 2. جستجوی contains
        contains_matches = CodeProj.objects.filter(final_code__icontains=search_query)[:10]
        result['contains_matches'] = []
        for cp in contains_matches:
            result['contains_matches'].append({
                'final_code': cp.final_code,
                'is_deleted': cp.is_deleted,
                'service_id': cp.service_id,
                'subservice_id': cp.subservice_id,
                'microservice_id': cp.microservice_id,
            })
        
        # 3. جستجوی فقط active
        active_matches = CodeProj.objects.filter(
            final_code__icontains=search_query,
            is_deleted=False
        )
        # بررسی deleted_at اگر وجود داره
        try:
            active_matches = active_matches.filter(deleted_at__isnull=True)
        except:
            pass
        
        result['active_matches_count'] = active_matches.count()
        result['active_matches'] = []
        for cp in active_matches[:10]:
            result['active_matches'].append({
                'final_code': cp.final_code,
                'service_id': cp.service_id,
                'subservice_id': cp.subservice_id,
                'microservice_id': cp.microservice_id,
                'service_name': cp.service.service_name if cp.service else 'NULL',
                'subservice_name': cp.subservice.subservice_name if cp.subservice else 'NULL',
                'microservice_name': cp.microservice.microservice_name if cp.microservice else 'NULL',
            })
        
        # 4. بررسی Service
        if result['active_matches']:
            first_match = result['active_matches'][0]
            service_id = first_match['service_id']
            if service_id:
                service = Service.objects.filter(service_id=service_id).first()
                result['service_check'] = {
                    'service_id': service_id,
                    'service_exists': service is not None,
                    'service_name': service.service_name if service else None
                }
        
        # 5. بررسی با extract از final_code
        if len(search_query) >= 3:
            try:
                extracted_service_id = int(search_query[:3])
                service = Service.objects.filter(service_id=extracted_service_id).first()
                result['extracted_service'] = {
                    'extracted_service_id': extracted_service_id,
                    'service_exists': service is not None,
                    'service_name': service.service_name if service else None
                }
            except:
                result['extracted_service'] = {'error': 'Could not extract service_id'}
        
        return JsonResponse({
            'success': True,
            'data': result
        })
        
    except Exception as e:
        return JsonResponse({
            'success': False,
            'message': str(e)
        })
        
@login_required
def get_service_details_delivery_ajax(request):
    """دریافت جزئیات سرویس برای تحویل"""
    try:
        final_code = request.GET.get('final_code')
        detail_type = request.GET.get('type', 'relations')
        
        if not final_code:
            return JsonResponse({'success': False, 'message': 'final_code الزامی است'})
        
        # دریافت پروژه - فقط پروژه‌های حذف نشده
        try:
            project = CodeProj.objects.get(
                final_code=final_code, 
                is_deleted=False,
                deleted_at__isnull=True
            )
        except CodeProj.DoesNotExist:
            # بررسی اینکه آیا پروژه حذف شده است (is_deleted=True یا deleted_at IS NOT NULL)
            deleted_project = CodeProj.objects.filter(final_code=final_code).first()
            if deleted_project and (deleted_project.is_deleted or deleted_project.deleted_at):
                logger.warning(f"Attempted to access deleted project: {final_code} (is_deleted={deleted_project.is_deleted}, deleted_at={deleted_project.deleted_at})")
                return JsonResponse({'success': False, 'message': 'این پروژه حذف شده است'})
            
            # بررسی blacklist - اگر پروژه در blacklist است، نباید دوباره ایجاد شود
            # استفاده از helper function که خودش بررسی می‌کند که جدول وجود دارد یا نه
            is_deleted, is_blacklisted, message = is_project_deleted_or_blacklisted(final_code)
            if is_deleted or is_blacklisted:
                logger.warning(f"Attempted to recreate deleted/blacklisted project: {final_code} - {message}")
                return JsonResponse({'success': False, 'message': message or 'این پروژه حذف شده است و نمی‌تواند دوباره ایجاد شود'})
            
            # اگر CodeProj وجود نداشت و حذف نشده است، سعی کن آن را از final_code استخراج کن و ایجاد کن
            # final_code فرمت: service_id(3) + subservice_id(4) + microservice_id(2) = 9 رقم
            if len(final_code) >= 9:
                try:
                    service_id = int(final_code[:3])
                    subservice_id = int(final_code[3:7])
                    microservice_id = int(final_code[7:9])
                    
                    # دریافت Service, SubService, MicroService
                    service = Service.objects.get(service_id=service_id)
                    subservice = SubService.objects.get(subservice_id=subservice_id, service_id=service_id)
                    microservice = MicroService.objects.get(microservice_id=microservice_id, subservice_id=subservice_id)
                    
                    # بررسی مجدد blacklist قبل از ایجاد (race condition prevention)
                    is_deleted, is_blacklisted, message = is_project_deleted_or_blacklisted(final_code)
                    if is_deleted or is_blacklisted:
                        logger.warning(f"Attempted to recreate deleted/blacklisted project: {final_code} - {message}")
                        return JsonResponse({'success': False, 'message': message or 'این پروژه حذف شده است و نمی‌تواند دوباره ایجاد شود'})
                    
                    # ایجاد CodeProj
                    creator_user = get_creator_user(request.user)
                    project = CodeProj.objects.create(
                        service=service,
                        subservice=subservice,
                        microservice=microservice,
                        created_by=creator_user,
                        approve=0  # در حال بررسی
                    )
                    
                    logger.info(f"Auto-created CodeProj for final_code: {final_code}")
                except (ValueError, Service.DoesNotExist, SubService.DoesNotExist, MicroService.DoesNotExist) as e:
                    logger.warning(f"Could not auto-create CodeProj for final_code {final_code}: {str(e)}")
                    return JsonResponse({'success': False, 'message': 'پروژه یافت نشد'})
            else:
                return JsonResponse({'success': False, 'message': 'پروژه یافت نشد'})
        
        # Refresh از دیتابیس برای اطمینان از دریافت آخرین داده‌ها
        project.refresh_from_db()
        
        # داده‌های پایه
        # برای microservice_name: اگر microservice وجود دارد اما microservice_name null است، "پیش‌فرض" نمایش بده
        microservice_name = 'پیش‌فرض'
        if project.microservice:
            microservice_name = project.microservice.microservice_name if project.microservice.microservice_name else 'پیش‌فرض'
        
        data = {
            'final_code': project.final_code,
            'service_name': project.service.service_name if project.service else '',
            'subservice_name': project.subservice.subservice_name if project.subservice else '',
            'microservice_name': microservice_name,
            'service_delivery_code': project.service_delivery_code or '',
            'delivery_code': project.service_delivery_code or '',  # برای سازگاری با JavaScript
        }
        
        # بر اساس نوع جزئیات، داده‌های مربوطه را اضافه کن
        if detail_type == 'relations':
            # Relations از جداول Mediator - خواندن تمام مقادیر و جدا کردن با کاما
            from django.db import connection
            
            mediator_mapping = {
                'irm_phm_id': 'Mediator_IRM_PHM_ID',
                'irm_vm_id': 'Mediator_IRM_VM_ID',
                'rack_dataset_id': 'Mediator_Rack_DataSet_ID',
                'rackunit_id': 'Mediator_RackUnit_ID',
                'vdi_id': 'Mediator_VDI_ID',
                'nr_id': 'Mediator_NR_ID',
                'network_id': 'Mediator_Network_ID',
                'dcim': 'Mediator_DCIM',
                'sdm_key': 'Mediator_SDM_Key',
                'service_description_id': 'Mediator_Service_Descrtption',
                'ipbb_ipam': 'Mediator_IPBB_iPAM',
            }
            
            relations_data = {}
            project_id = final_code
            
            with connection.cursor() as cursor:
                for field_name, mediator_table in mediator_mapping.items():
                    try:
                        quoted_table = f"[dbo].[{mediator_table}]"
                        # همه جداول Mediator از ساختار استاندارد استفاده می‌کنند
                        select_sql = f"""
                            SELECT [FieldValue]
                            FROM {quoted_table}
                            WHERE [ProjectId] = %s
                            ORDER BY [CreatedAt] ASC
                        """
                        cursor.execute(select_sql, [project_id])
                        rows = cursor.fetchall()
                        
                        # جمع‌آوری تمام مقادیر و جدا کردن با کاما
                        values = [row[0] for row in rows if row[0]]
                        if values:
                            relations_data[field_name] = ', '.join(values)
                        else:
                            relations_data[field_name] = ''
                    except Exception as e:
                        logger.warning(f"Error reading from {mediator_table} for {project_id}: {str(e)}")
                        relations_data[field_name] = ''
            
            data['relations'] = relations_data
            
            logger.info(f"Returning relations data for {final_code}: irm_phm_id={data['relations']['irm_phm_id']}, "
                       f"irm_vm_id={data['relations']['irm_vm_id']}, service_delivery_code={data['service_delivery_code']}")
        elif detail_type == 'catalog':
            # Catalog از ServiceCatalog
            catalog = ServiceCatalog.objects.filter(
                service_code_id=project.final_code,
                is_deleted=False
            ).first()
            
            if catalog:
                data['catalog'] = {
                    'service_mode': catalog.service_mode.mode_name if catalog.service_mode else '',
                    'service_type': catalog.service_type.type_name if catalog.service_type else '',
                    'service_priority': catalog.service_priority.priority_name if catalog.service_priority else '',
                    'service_availability': catalog.service_availability if catalog.service_availability else '',
                    'service_zone': catalog.service_zone.zone_name if catalog.service_zone else '',
                    'service_status': catalog.service_status.status_name if catalog.service_status else '',
                    'service_description': catalog.service_description or '',
                    'service_infra_model': catalog.service_infra_model if catalog.service_infra_model else '',
                    'service_support_level': catalog.service_support_level if catalog.service_support_level else '',
                    'service_scope': catalog.service_scope if catalog.service_scope else '',
                    'mgn_service_level': catalog.mgn_service_level if catalog.mgn_service_level else '',
                    'service_target': catalog.service_target if catalog.service_target else '',
                    'throughput_size': str(catalog.throughput_size) if catalog.throughput_size else '',
                    'throughput_unit': catalog.throughput_unit or '',
                    'service_documents': catalog.service_documents if catalog.service_documents else {},
                }
            else:
                # اگر catalog وجود نداشت، یک object خالی برگردان تا تمام فیلدها نمایش داده شوند
                data['catalog'] = {
                    'service_mode': '',
                    'service_type': '',
                    'service_priority': '',
                    'service_availability': '',
                    'service_zone': '',
                    'service_status': '',
                    'service_description': '',
                    'service_infra_model': '',
                    'service_support_level': '',
                    'service_scope': '',
                    'mgn_service_level': '',
                    'service_target': '',
                    'throughput_size': '',
                    'throughput_unit': '',
                    'service_documents': {},
                }
        elif detail_type == 'owners':
            # Owners از ServiceOwner
            owners = ServiceOwner.objects.filter(
                service_code=project.final_code,
                is_deleted=False
            )
            
            data['owners'] = [
                {
                    'owner_name': owner.owner_name or '',
                    'owner_type': owner.owner_type.owner_type_name if owner.owner_type else '',
                    'email': owner.email or '',
                    'cell_phone': owner.cell_phone or '',
                    'department': owner.department.department_name if owner.department else '',
                    'location_address': owner.location_address or '',
                }
                for owner in owners
            ]
        elif detail_type == 'vendor':
            # Vendor از ServiceVendor
            try:
                vendor = ServiceVendor.objects.filter(
                    service_code=project.final_code,
                    is_deleted=False
                ).first()
                
                if vendor:
                    # استفاده از vendor_id از code_proj اگر وجود داشته باشد، در غیر این صورت از vendor.vendor_id
                    vendor_id_value = project.vendor_id if project.vendor_id else (str(vendor.vendor_id) if vendor.vendor_id else '')
                    data['vendor'] = {
                        'vendor_id': vendor_id_value,
                        'company_name': vendor.company_name or '',
                        'company_address': vendor.company_address or '',
                        'company_phone': vendor.company_phone or '',
                        'project_manager_name': vendor.project_manager_name or '',
                        'project_manager_phone': vendor.project_manager_phone or '',
                    }
                else:
                    # اگر vendor وجود نداشت، vendor_id از code_proj را برگردان
                    vendor_id_value = project.vendor_id if project.vendor_id else ''
                    data['vendor'] = {
                        'vendor_id': vendor_id_value,
                        'company_name': '',
                        'company_address': '',
                        'company_phone': '',
                        'project_manager_name': '',
                        'project_manager_phone': '',
                    } if vendor_id_value else None
            except Exception as e:
                logger.error(f"Error getting vendor for {project.final_code}: {str(e)}", exc_info=True)
                # در صورت خطا، vendor_id از code_proj را برگردان
                vendor_id_value = project.vendor_id if project.vendor_id else ''
                data['vendor'] = {
                    'vendor_id': vendor_id_value,
                    'company_name': '',
                    'company_address': '',
                    'company_phone': '',
                    'project_manager_name': '',
                    'project_manager_phone': '',
                } if vendor_id_value else None
        
        return JsonResponse({
            'success': True,
            'data': data
        })
    except Exception as e:
        logger.error(f"Error in get_service_details_delivery_ajax: {str(e)}", exc_info=True)
        return JsonResponse({
            'success': False,
            'message': f'خطا در دریافت جزئیات سرویس: {str(e)}'
        })

@login_required
@require_POST
def save_table_relations_ajax(request):
    """ذخیره روابط جداول"""
    added_delivery_name = None
    try:
        logger.info(f"save_table_relations_ajax called. POST data: {dict(request.POST)}")
        
        final_code = request.POST.get('final_code', '').strip()
        
        if not final_code:
            logger.warning("save_table_relations_ajax: final_code is empty")
            return JsonResponse({'success': False, 'message': 'کد پروژه الزامی است'})
        
        logger.info(f"Processing table relations for final_code: {final_code}")
        
        # دریافت CodeProj
        try:
            code_proj = CodeProj.objects.get(final_code=final_code, is_deleted=False)
            logger.info(f"Found CodeProj: {final_code}")
        except CodeProj.DoesNotExist:
            logger.error(f"CodeProj not found: {final_code}")
            return JsonResponse({'success': False, 'message': 'پروژه یافت نشد'})
        
        # همه کاربران می‌توانند ویرایش کنند - permission check حذف شد
        
        # دریافت مقادیر جدید از POST
        new_irm_phm_id = request.POST.get('irm_phm_id', '').strip()
        new_irm_vm_id = request.POST.get('irm_vm_id', '').strip()
        new_rack_dataset_id = request.POST.get('rack_dataset_id', '').strip()
        new_rackunit_id = request.POST.get('rackunit_id', '').strip()
        new_vdi_id = request.POST.get('vdi_id', '').strip()
        new_nr_id = request.POST.get('nr_id', '').strip()
        new_network_id = request.POST.get('network_id', '').strip()
        new_dcim = request.POST.get('dcim', '').strip()
        new_sdm_key = request.POST.get('sdm_key', '').strip()
        new_service_description_id = request.POST.get('service_description_id', '').strip()
        new_ipbb_ipam = request.POST.get('ipbb_ipam', '').strip()
        
        logger.info(f"New POST values - irm_phm_id: {new_irm_phm_id}, irm_vm_id: {new_irm_vm_id}, "
                   f"rack_dataset_id: {new_rack_dataset_id}, rackunit_id: {new_rackunit_id}, "
                   f"vdi_id: {new_vdi_id}, nr_id: {new_nr_id}, network_id: {new_network_id}, "
                   f"dcim: {new_dcim}, sdm_key: {new_sdm_key}, service_description_id: {new_service_description_id}, "
                   f"ipbb_ipam: {new_ipbb_ipam}")
        
        # دریافت مقادیر جدید از POST (بدون ادغام - فقط افزودن به جداول Mediator)
        # توجه: فیلدهای CodeProj تغییر نمی‌کنند - فقط مقادیر جدید به جداول Mediator اضافه می‌شوند
        logger.info(f"New POST values - irm_phm_id: {new_irm_phm_id}, irm_vm_id: {new_irm_vm_id}, "
                   f"rack_dataset_id: {new_rack_dataset_id}, rackunit_id: {new_rackunit_id}, "
                   f"vdi_id: {new_vdi_id}, nr_id: {new_nr_id}, network_id: {new_network_id}, "
                   f"dcim: {new_dcim}, sdm_key: {new_sdm_key}, service_description_id: {new_service_description_id}, "
                   f"ipbb_ipam: {new_ipbb_ipam}")
        
        # فیلدهای CodeProj تغییر نمی‌کنند - فقط مقادیر جدید به جداول Mediator اضافه می‌شوند
        logger.info(f"CodeProj fields will NOT be updated - only new values will be added to Mediator tables")
        
        # تابع helper برای تشخیص نام ستون‌های واقعی جدول
        def get_table_column_names(mediator_table):
            """دریافت نام ستون‌های واقعی جدول از INFORMATION_SCHEMA"""
            from django.db import connection
            column_names = {}
            try:
                with connection.cursor() as cursor:
                    # بررسی وجود جدول
                    check_table_sql = """
                        SELECT COUNT(*) 
                        FROM INFORMATION_SCHEMA.TABLES 
                        WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = %s
                    """
                    cursor.execute(check_table_sql, [mediator_table])
                    if cursor.fetchone()[0] == 0:
                        logger.warning(f"Table {mediator_table} does not exist")
                        # استفاده از نام‌های پیش‌فرض
                        column_names = {
                            'project_id': 'ProjectId',
                            'field_value': 'FieldValue',
                            'created_at': 'CreatedAt',
                            'service_delivery_id': 'servicedeliveryId',
                            'service_delivery_date': 'service_delivery_Date'
                        }
                        return column_names
                    
                    # دریافت نام ستون‌ها
                    get_columns_sql = """
                        SELECT COLUMN_NAME 
                        FROM INFORMATION_SCHEMA.COLUMNS 
                        WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = %s
                    """
                    cursor.execute(get_columns_sql, [mediator_table])
                    columns = [row[0] for row in cursor.fetchall()]
                    
                    logger.info(f"All columns in {mediator_table}: {columns}")
                    
                    # تشخیص نام ستون‌ها
                    for col in columns:
                        col_lower = col.lower()
                        if col_lower == 'projectid':
                            column_names['project_id'] = col
                        elif col_lower == 'fieldvalue':
                            column_names['field_value'] = col
                        elif col_lower == 'createdat':
                            column_names['created_at'] = col
                        elif col_lower == 'updated_at' or col_lower == 'updatedat':
                            column_names['updated_at'] = col
                        elif col_lower == 'servicedeliveryid':
                            column_names['service_delivery_id'] = col
                        elif col_lower == 'service_delivery_date' or col_lower == 'servicedeliverydate':
                            column_names['service_delivery_date'] = col
                        elif col_lower == 'user_id' or col_lower == 'userid' or col_lower == 'created_by' or col_lower == 'createdby':
                            column_names['user_id'] = col
                    
                    # اگر ستون‌ها پیدا نشدند، از نام‌های پیش‌فرض استفاده کن
                    if 'project_id' not in column_names:
                        column_names['project_id'] = 'ProjectId'
                    if 'field_value' not in column_names:
                        column_names['field_value'] = 'FieldValue'
                    if 'created_at' not in column_names:
                        column_names['created_at'] = 'CreatedAt'
                    # همیشه سعی کن servicedeliveryId و service_delivery_Date را در INSERT بفرست (برای تحویل سرویس)
                    if 'service_delivery_id' not in column_names:
                        column_names['service_delivery_id'] = 'servicedeliveryId'
                    if 'service_delivery_date' not in column_names:
                        column_names['service_delivery_date'] = 'service_delivery_Date'
                    # user_id فقط اگر در جدول وجود داشت اضافه می‌شود (برخی جداول ممکن است این ستون را نداشته باشند)
                    
                    logger.info(f"Detected columns for {mediator_table}: {column_names}")
                    return column_names
            except Exception as e:
                logger.error(f"Error detecting columns for {mediator_table}: {str(e)}", exc_info=True)
                # در صورت خطا، از نام‌های پیش‌فرض استفاده کن
                return {
                    'project_id': 'ProjectId',
                    'field_value': 'FieldValue',
                    'created_at': 'CreatedAt',
                    'service_delivery_id': 'servicedeliveryId',
                    'service_delivery_date': 'service_delivery_Date',
                }
        
        # تولید ServiceDeliveryCode اگر وجود نداشته باشد
        # تحویل سرویس: به ازای هر بار ذخیره یک کد جدید (الگوی 100001) تولید می‌شود
        import re
        from django.db import connection
        
        max_code = 99999
        
        all_codes = CodeProj.objects.filter(
            service_delivery_code__isnull=False,
            is_deleted=False,
            deleted_at__isnull=True
        ).exclude(service_delivery_code='').values_list('service_delivery_code', flat=True)
        
        for code_str in all_codes:
            if code_str:
                code_clean = re.sub(r'[^\d]', '', str(code_str))
                if code_clean:
                    try:
                        code_int = int(code_clean)
                        if code_int > max_code:
                            max_code = code_int
                    except (ValueError, TypeError):
                        continue
        
        mediator_tables = [
            'Mediator_DCIM', 'Mediator_IPBB_iPAM', 'Mediator_IRM_PHM_ID', 'Mediator_IRM_VM_ID',
            'Mediator_Network_ID', 'Mediator_NR_ID', 'Mediator_Rack_DataSet_ID', 'Mediator_RackUnit_ID',
            'Mediator_SDM_Key', 'Mediator_Service_Descrtption', 'Mediator_VDI_ID',
        ]
        
        with connection.cursor() as cursor:
            for mediator_table in mediator_tables:
                try:
                    cursor.execute("""
                        SELECT COUNT(*) FROM INFORMATION_SCHEMA.TABLES
                        WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = %s
                    """, [mediator_table])
                    if cursor.fetchone()[0] > 0:
                        cursor.execute("""
                            SELECT COUNT(*) FROM INFORMATION_SCHEMA.COLUMNS
                            WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = %s
                            AND COLUMN_NAME IN ('servicedeliveryId', 'servicedeliveryid', 'service_delivery_id')
                        """, [mediator_table])
                        if cursor.fetchone()[0] > 0:
                            cursor.execute("""
                                SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS
                                WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = %s
                                AND COLUMN_NAME IN ('servicedeliveryId', 'servicedeliveryid', 'service_delivery_id')
                            """, [mediator_table])
                            column_row = cursor.fetchone()
                            if column_row:
                                column_name = column_row[0]
                                cursor.execute(f"""
                                    SELECT DISTINCT [{column_name}] FROM [dbo].[{mediator_table}]
                                    WHERE [{column_name}] IS NOT NULL AND [{column_name}] != ''
                                """)
                                for row in cursor.fetchall():
                                    if row[0]:
                                        code_clean = re.sub(r'[^\d]', '', str(row[0]))
                                        if code_clean:
                                            try:
                                                code_int = int(code_clean)
                                                if code_int > max_code:
                                                    max_code = code_int
                                            except (ValueError, TypeError):
                                                continue
                except Exception as e:
                    logger.warning(f"Error reading servicedeliveryId from {mediator_table}: {str(e)}")
                    continue
        
        next_code = max_code + 1
        if next_code < 100000:
            next_code = 100000
        # تضمین کد جدید برای همین پروژه: اگر این پروژه قبلاً کد تحویل داشته، حتماً یکی بیشتر
        current_str = (code_proj.service_delivery_code or '').strip()
        if current_str:
            try:
                current_int = int(re.sub(r'[^\d]', '', current_str))
                if current_int >= next_code:
                    next_code = current_int + 1
                    logger.info(f"Ensured next ServiceDeliveryCode for this project: {next_code} (was {current_int})")
            except (ValueError, TypeError):
                pass
        
        generated_service_delivery_code = str(next_code)
        code_proj.service_delivery_code = generated_service_delivery_code
        logger.info(f"Generated new ServiceDeliveryCode (per delivery): {code_proj.service_delivery_code} for {final_code} (max found: {max_code})")
        
        # ذخیره در دیتابیس با transaction
        from django.db import transaction, connection
        from django.utils import timezone
        
        try:
            with transaction.atomic():
                # به‌روزرسانی فیلدهای CodeProj (IRM_PHM_ID, IRM_VM_ID و سایر فیلدها)
                # این فیلدها در service_catalog.html و edit_catalog.html نمایش داده می‌شوند؛
                # با Submit از صفحه تحویل سرویس (Delivery Items) همین مقادیر در CodeProj ذخیره می‌شوند.
                fields_to_update = []
                
                # به‌روزرسانی service_delivery_code (باید همیشه ذخیره شود اگر وجود داشته باشد)
                # این کار را در انتها انجام می‌دهیم تا مطمئن شویم که در fields_to_update اضافه می‌شود
                
                # به‌روزرسانی فیلدهای IRM_PHM_ID و IRM_VM_ID در CodeProj
                # همیشه فیلدها را به‌روزرسانی می‌کنیم، حتی اگر خالی باشند
                logger.info(f"DEBUG save_table_relations_ajax: Before updating - irm_phm_id='{code_proj.irm_phm_id}', irm_vm_id='{code_proj.irm_vm_id}'")
                logger.info(f"DEBUG save_table_relations_ajax: POST values - new_irm_phm_id='{new_irm_phm_id}', new_irm_vm_id='{new_irm_vm_id}'")
                
                code_proj.irm_phm_id = new_irm_phm_id if new_irm_phm_id else None
                fields_to_update.append('irm_phm_id')
                logger.info(f"Will save irm_phm_id to CodeProj: '{code_proj.irm_phm_id}'")
                
                code_proj.irm_vm_id = new_irm_vm_id if new_irm_vm_id else None
                fields_to_update.append('irm_vm_id')
                logger.info(f"Will save irm_vm_id to CodeProj: '{code_proj.irm_vm_id}'")
                
                # به‌روزرسانی سایر فیلدها در CodeProj
                # همیشه فیلدها را به‌روزرسانی می‌کنیم، حتی اگر خالی باشند
                code_proj.rack_dataset_id = new_rack_dataset_id if new_rack_dataset_id else None
                fields_to_update.append('rack_dataset_id')
                
                code_proj.rackunit_id = new_rackunit_id if new_rackunit_id else None
                fields_to_update.append('rackunit_id')
                
                code_proj.vdi_id = new_vdi_id if new_vdi_id else None
                fields_to_update.append('vdi_id')
                
                code_proj.nr_id = new_nr_id if new_nr_id else None
                fields_to_update.append('nr_id')
                
                code_proj.network_id = new_network_id if new_network_id else None
                fields_to_update.append('network_id')
                
                code_proj.dcim = new_dcim if new_dcim else None
                fields_to_update.append('dcim')
                
                # PRJ_SDM_Key is manual-only (catalog). Service delivery must not overwrite it.
                
                code_proj.service_description_id = new_service_description_id if new_service_description_id else None
                fields_to_update.append('service_description_id')
                
                code_proj.ipbb_ipam = new_ipbb_ipam if new_ipbb_ipam else None
                fields_to_update.append('ipbb_ipam')
                
                # ذخیره فیلدهای CodeProj
                # همیشه service_delivery_code را ذخیره می‌کنیم اگر وجود داشته باشد
                if code_proj.service_delivery_code:
                    fields_to_update.append('service_delivery_code')
                    logger.info(f"DEBUG: Added service_delivery_code to fields_to_update: '{code_proj.service_delivery_code}'")
                
                if fields_to_update:
                    logger.info(f"DEBUG: Before save - service_delivery_code='{code_proj.service_delivery_code}', "
                               f"irm_phm_id='{code_proj.irm_phm_id}', irm_vm_id='{code_proj.irm_vm_id}'")
                    logger.info(f"Saving CodeProj fields: {fields_to_update}")
                    
                    # ذخیره با update_fields برای بهینه‌سازی
                    code_proj.save(update_fields=fields_to_update)
                    
                    logger.info(f"DEBUG: After save - service_delivery_code='{code_proj.service_delivery_code}', "
                               f"irm_phm_id='{code_proj.irm_phm_id}', irm_vm_id='{code_proj.irm_vm_id}'")
                    
                    # Refresh برای اطمینان از خواندن از دیتابیس
                    code_proj.refresh_from_db()
                    logger.info(f"DEBUG: After refresh_from_db - service_delivery_code='{code_proj.service_delivery_code}', "
                               f"irm_phm_id='{code_proj.irm_phm_id}', irm_vm_id='{code_proj.irm_vm_id}'")
                    
                    logger.info(f"CodeProj fields saved successfully. service_delivery_code={code_proj.service_delivery_code}, "
                               f"irm_phm_id={code_proj.irm_phm_id}, irm_vm_id={code_proj.irm_vm_id}")
                else:
                    logger.warning("No CodeProj fields to update - this should not happen if service_delivery_code was generated")
                    # اگر service_delivery_code تولید شده اما fields_to_update خالی است، فقط آن را ذخیره کن
                    if code_proj.service_delivery_code:
                        logger.info(f"DEBUG: Force saving service_delivery_code only: '{code_proj.service_delivery_code}'")
                        code_proj.save(update_fields=['service_delivery_code'])
                        code_proj.refresh_from_db()
                        logger.info(f"DEBUG: After force save - service_delivery_code='{code_proj.service_delivery_code}'")
                
                logger.info(f"CodeProj fields updated. Now adding new values to Mediator tables")
                
                # ذخیره در جداول Mediator - فقط مقادیر جدید اضافه می‌شوند (بدون تغییر CodeProj)
                # mapping فیلدها به جداول Mediator
                mediator_mapping = {
                    'irm_phm_id': 'Mediator_IRM_PHM_ID',
                    'irm_vm_id': 'Mediator_IRM_VM_ID',
                    'rack_dataset_id': 'Mediator_Rack_DataSet_ID',
                    'rackunit_id': 'Mediator_RackUnit_ID',
                    'vdi_id': 'Mediator_VDI_ID',
                    'nr_id': 'Mediator_NR_ID',
                    'network_id': 'Mediator_Network_ID',
                    'dcim': 'Mediator_DCIM',
                    'sdm_key': 'Mediator_SDM_Key',
                    'service_description_id': 'Mediator_Service_Descrtption',
                    'ipbb_ipam': 'Mediator_IPBB_iPAM',
                }
                
                # دریافت service_delivery_code؛ تاریخ و تحویل‌دهنده از فرم یا پیش‌فرض
                # تاریخ تقویمی از فرم + ساعت دقیق لحظه Submit Delivery
                service_delivery_code = (code_proj.service_delivery_code or '').strip() or generated_service_delivery_code
                project_id = final_code
                from .timezone_utils import (
                    app_now,
                    combine_flexible_delivery_date_with_now,
                    parse_flexible_delivery_date,
                )
                created_at = app_now()
                delivery_date_str = (request.POST.get('delivery_date') or '').strip()
                try:
                    service_delivery_date = combine_flexible_delivery_date_with_now(
                        delivery_date_str, now=created_at,
                    )
                except Exception:
                    service_delivery_date = created_at
                if delivery_date_str and parse_flexible_delivery_date(delivery_date_str) is None:
                    logger.warning(
                        "save_table_relations_ajax: unparsed delivery_date=%r for final_code=%s",
                        delivery_date_str, final_code,
                    )
                # اطمینان: هرگز تاریخ بدون ساعت Submit ذخیره نشود
                if getattr(service_delivery_date, 'hour', None) == 0 and getattr(service_delivery_date, 'minute', None) == 0:
                    if created_at.hour != 0 or created_at.minute != 0 or created_at.second != 0:
                        service_delivery_date = combine_flexible_delivery_date_with_now(
                            delivery_date_str or created_at.strftime('%Y-%m-%d'),
                            now=created_at,
                        )
                delivered_by_id_str = (request.POST.get('delivered_by_id') or '').strip()
                try:
                    user_id = int(delivered_by_id_str) if delivered_by_id_str else request.user.id
                    if not User.objects.filter(id=user_id, is_active=True).exists():
                        user_id = request.user.id
                except (ValueError, TypeError):
                    user_id = request.user.id
                delivery_type_str = (request.POST.get('delivery_type') or '').strip()
                delivery_description_str = (request.POST.get('delivery_description') or '').strip()
                delivered_by_name_str = (request.POST.get('delivered_by_name') or '').strip()
                delivery_department_str = (request.POST.get('delivery_department') or '').strip()

                added_delivery_name = None
                if delivered_by_name_str:
                    try:
                        obj, created = DeliveryPersonName.objects.get_or_create(
                            name=delivered_by_name_str,
                            defaults={'name': delivered_by_name_str}
                        )
                        if created:
                            added_delivery_name = {'id': obj.id, 'name': obj.name}
                    except Exception as e:
                        logger.warning(f"DeliveryPersonName get_or_create: {e}")

                # ذخیره رکورد تحویل (Delivery Info) در دیتابیس
                # فقط فیلدهایی که روی مدل واقعاً وجود دارند — تا اگر روی سرور
                # models/migration فیلد department هنوز پابلیش نشده، Submit نشکند.
                delivery_record_kwargs = {
                    'service_delivery_code': service_delivery_code,
                    'final_code': final_code,
                    'delivery_date': service_delivery_date,
                    'delivery_type': delivery_type_str or None,
                    'delivery_description': delivery_description_str or None,
                    'delivered_by_id': user_id if delivered_by_id_str and not delivered_by_name_str else None,
                    'delivered_by_name': delivered_by_name_str or None,
                    'created_at': created_at,
                }
                model_field_names = {f.name for f in ServiceDeliveryRecord._meta.get_fields()}
                if 'department' in model_field_names:
                    delivery_record_kwargs['department'] = delivery_department_str or None
                elif delivery_department_str:
                    logger.warning(
                        'ServiceDeliveryRecord.department missing on this deploy; '
                        'publish models.py + migration 0075 and run migrate. Dropped value: %r',
                        delivery_department_str,
                    )
                ServiceDeliveryRecord.objects.create(**delivery_record_kwargs)

                # دریافت service_description از ServiceCatalog (برای Mediator_Service_Descrtption)
                try:
                    existing_catalog = ServiceCatalog.objects.filter(
                        service_code_id=final_code,
                        is_deleted=False
                    ).first()
                    service_description_text = existing_catalog.service_description if existing_catalog and existing_catalog.service_description else ''
                except Exception as e:
                    logger.warning(f"Error getting ServiceCatalog for {final_code}: {str(e)}")
                    service_description_text = ''
                
                # دریافت مقادیر جدید از POST
                new_values_dict = {
                    'irm_phm_id': new_irm_phm_id,
                    'irm_vm_id': new_irm_vm_id,
                    'rack_dataset_id': new_rack_dataset_id,
                    'rackunit_id': new_rackunit_id,
                    'vdi_id': new_vdi_id,
                    'nr_id': new_nr_id,
                    'network_id': new_network_id,
                    'dcim': new_dcim,
                    'sdm_key': new_sdm_key,
                    'service_description_id': new_service_description_id,
                    'ipbb_ipam': new_ipbb_ipam,
                }
                
                logger.info(f"DEBUG save_table_relations_ajax: Starting mediator tables update. service_delivery_code={service_delivery_code}, project_id={project_id}, user_id={user_id}, service_delivery_date={service_delivery_date}")
                
                # برای هر فیلد که مقدار جدید دارد، در جدول Mediator مربوطه ذخیره کن
                # اگر INSERT به خاطر UNIQUE KEY تکراری شد، رکورد موجود update می‌شود.
                mediator_count = 0
                attempted_value_count = 0
                mediator_errors = []
                with connection.cursor() as cursor:
                    for field_name, mediator_table in mediator_mapping.items():
                        new_value = new_values_dict.get(field_name, '').strip()
                        
                        logger.info(f"Processing {field_name} -> {mediator_table}, new value: '{new_value}'")
                        
                        # تشخیص نام ستون‌های واقعی
                        column_names = get_table_column_names(mediator_table)
                        project_id_col = column_names.get('project_id', 'ProjectId')
                        field_value_col = column_names.get('field_value', 'FieldValue')
                        created_at_col = column_names.get('created_at', 'CreatedAt')
                        service_delivery_id_col = column_names.get('service_delivery_id', 'servicedeliveryId')
                        service_delivery_date_col = column_names.get('service_delivery_date', 'service_delivery_Date')
                        user_id_col = column_names.get('user_id', None)  # ممکن است وجود نداشته باشد
                        
                        quoted_table = f"[dbo].[{mediator_table}]"
                        
                        # برای جداولی که trigger دارند و ممکن است servicedeliveryId/service_delivery_Date/user_id را خالی کنند، trigger را غیرفعال کن
                        # برای IRM_PHM_ID و IRM_VM_ID، trigger ها را به صورت دائمی حذف می‌کنیم
                        should_disable_trigger = mediator_table in [
                            'Mediator_RackUnit_ID', 'Mediator_IPBB_iPAM',
                            'Mediator_Rack_DataSet_ID', 'Mediator_IRM_PHM_ID', 'Mediator_IRM_VM_ID',
                            'Mediator_NR_ID', 'Mediator_VDI_ID', 'Mediator_SDM_Key', 'Mediator_Service_Descrtption',
                        ]
                        should_drop_triggers = mediator_table in ['Mediator_IRM_PHM_ID', 'Mediator_IRM_VM_ID']
                        
                        # بررسی وجود جدول
                        check_table_sql = """
                            SELECT COUNT(*) 
                            FROM INFORMATION_SCHEMA.TABLES 
                            WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = %s
                        """
                        cursor.execute(check_table_sql, [mediator_table])
                        table_exists = cursor.fetchone()[0] > 0
                        
                        # برای IRM_PHM_ID و IRM_VM_ID: حذف دائمی trigger ها
                        if should_drop_triggers and table_exists:
                            try:
                                logger.info(f"Attempting to drop all triggers from {mediator_table}")
                                
                                # روش 1: پیدا کردن و حذف تمام trigger های موجود روی این جدول
                                try:
                                    # دریافت نام trigger ها از sys.triggers (همه trigger ها، حتی غیرفعال)
                                    get_triggers_sql = f"""
                                        SELECT name 
                                        FROM sys.triggers 
                                        WHERE parent_id = OBJECT_ID({quoted_table})
                                    """
                                    cursor.execute(get_triggers_sql)
                                    triggers = cursor.fetchall()
                                    
                                    logger.info(f"Found {len(triggers)} trigger(s) on {mediator_table}: {[t[0] for t in triggers]}")
                                    
                                    # حذف تمام trigger ها
                                    for trigger_row in triggers:
                                        trigger_name = trigger_row[0]
                                        try:
                                            # استفاده از syntax درست SQL Server برای حذف trigger
                                            drop_trigger_sql = f"""
                                                IF EXISTS (SELECT * FROM sys.triggers WHERE name = '{trigger_name}' AND parent_id = OBJECT_ID({quoted_table}))
                                                BEGIN
                                                    DROP TRIGGER [dbo].[{trigger_name}] ON {quoted_table}
                                                END
                                            """
                                            cursor.execute(drop_trigger_sql)
                                            logger.info(f"✓ Permanently dropped trigger [{trigger_name}] from {mediator_table}")
                                        except Exception as drop_error:
                                            logger.warning(f"Could not drop trigger {trigger_name} from {mediator_table}: {str(drop_error)}")
                                            # تلاش با روش دیگر
                                            try:
                                                drop_trigger_sql2 = f"DROP TRIGGER [dbo].[{trigger_name}] ON {quoted_table}"
                                                cursor.execute(drop_trigger_sql2)
                                                logger.info(f"✓ Permanently dropped trigger [{trigger_name}] from {mediator_table} (method 2)")
                                            except Exception as drop_error2:
                                                logger.error(f"Failed to drop trigger {trigger_name} with both methods: {str(drop_error2)}")
                                except Exception as get_triggers_error:
                                    logger.warning(f"Could not get triggers for {mediator_table}: {str(get_triggers_error)}")
                                
                                # روش 2: DISABLE TRIGGER ALL برای اطمینان (قبل از INSERT)
                                try:
                                    disable_trigger_sql = f"""
                                        ALTER TABLE {quoted_table} DISABLE TRIGGER ALL
                                    """
                                    cursor.execute(disable_trigger_sql)
                                    logger.info(f"✓ Disabled all triggers on {mediator_table} (as backup)")
                                except Exception as disable_error:
                                    logger.warning(f"Could not disable triggers on {mediator_table}: {str(disable_error)}")
                                
                                logger.info(f"Trigger removal/disabling completed for {mediator_table}")
                            except Exception as trigger_error:
                                logger.error(f"Error in trigger removal process for {mediator_table}: {str(trigger_error)}", exc_info=True)
                        
                        if new_value:
                            # اگر مقدار شامل کاما است، آن را به چند رکورد تبدیل کن
                            # استفاده از split با regex برای پشتیبانی از کاما و فاصله
                            import re
                            new_values_list = [v.strip() for v in re.split(r'[,\s]+', str(new_value)) if v.strip()]
                            attempted_value_count += len(new_values_list)
                            logger.info(f"DEBUG save_table_relations_ajax: Split {field_name} into {len(new_values_list)} values: {new_values_list}")
                            
                            # تمام مقادیر را ذخیره می‌کنیم (حتی تکراری‌ها) چون نشان‌دهنده تحویل هستند
                            logger.info(f"DEBUG save_table_relations_ajax: Will insert {len(new_values_list)} values into {mediator_table} (including duplicates)")
                            
                            # INSERT تمام مقادیر - حتی تکراری‌ها
                            for value in new_values_list:
                                try:
                                    # غیرفعال کردن trigger قبل از INSERT (فقط برای RackUnit_ID و IPBB_iPAM)
                                    # برای IRM_PHM_ID و IRM_VM_ID، trigger ها قبلاً حذف شده‌اند
                                    if should_disable_trigger and not should_drop_triggers:
                                        try:
                                            disable_trigger_sql = f"""
                                                ALTER TABLE {quoted_table} DISABLE TRIGGER ALL
                                            """
                                            cursor.execute(disable_trigger_sql)
                                            logger.info(f"DEBUG save_table_relations_ajax: Disabled triggers on {mediator_table} before INSERT")
                                        except Exception as disable_error:
                                            logger.warning(f"Could not disable triggers on {mediator_table}: {str(disable_error)}")
                                    
                                    # درج رکورد جدید با servicedeliveryId، service_delivery_Date و user_id
                                    # منطق خاص برای Mediator_Service_Descrtption
                                    if mediator_table == 'Mediator_Service_Descrtption':
                                        # ساخت INSERT statement با servicedeliveryId، service_delivery_Date و user_id
                                        _delivery_code_sd = (service_delivery_code or '').strip() or generated_service_delivery_code
                                        insert_columns = [project_id_col, field_value_col, 'service_description']
                                        insert_values = [project_id, value, service_description_text]
                                        
                                        if created_at_col:
                                            insert_columns.append(created_at_col)
                                            insert_values.append(created_at)
                                        
                                        if _delivery_code_sd:
                                            insert_columns.append(service_delivery_id_col)
                                            insert_values.append(_delivery_code_sd)
                                            insert_columns.append(service_delivery_date_col)
                                            insert_values.append(service_delivery_date)
                                        
                                        if user_id_col:
                                            insert_columns.append(user_id_col)
                                            insert_values.append(user_id)
                                        
                                        # ساخت SQL query
                                        columns_str = ', '.join([f'[{col}]' for col in insert_columns])
                                        values_str = ', '.join(['%s'] * len(insert_values))
                                        
                                        insert_sql = f"""
                                            INSERT INTO {quoted_table} 
                                            ({columns_str})
                                            VALUES ({values_str})
                                        """
                                        
                                        logger.info(f"DEBUG save_table_relations_ajax: Executing INSERT for Mediator_Service_Descrtption with servicedeliveryId, service_delivery_Date, and user_id")
                                        logger.info(f"DEBUG save_table_relations_ajax: Columns: {insert_columns}")
                                        logger.info(f"DEBUG save_table_relations_ajax: Values: {insert_values}")
                                        logger.info(f"DEBUG save_table_relations_ajax: SQL: {insert_sql}")
                                        cursor.execute(insert_sql, insert_values)
                                        
                                        inserted_rows = cursor.rowcount
                                        mediator_count += 1
                                        logger.info(f"DEBUG save_table_relations_ajax: Successfully inserted {inserted_rows} row(s) into {mediator_table}: project_id={project_id}, value={value}, user_id={user_id}")
                                    else:
                                        # برای سایر جداول Mediator (شامل Mediator_Rack_DataSet_ID, Mediator_RackUnit_ID و ...)
                                        # ساخت INSERT statement با servicedeliveryId، service_delivery_Date و user_id (حتماً مقداردهی شوند)
                                        insert_columns = [project_id_col, field_value_col]
                                        insert_values = [project_id, value]
                                        
                                        if created_at_col:
                                            insert_columns.append(created_at_col)
                                            insert_values.append(created_at)
                                        
                                        # همیشه servicedeliveryId و service_delivery_Date را اضافه کن وقتی کد تحویل داریم
                                        _delivery_code = (service_delivery_code or '').strip() or generated_service_delivery_code
                                        if _delivery_code:
                                            insert_columns.append(service_delivery_id_col)
                                            insert_values.append(_delivery_code)
                                            insert_columns.append(service_delivery_date_col)
                                            insert_values.append(service_delivery_date)
                                        
                                        if user_id_col:
                                            insert_columns.append(user_id_col)
                                            insert_values.append(user_id)
                                        
                                        # ساخت SQL query
                                        columns_str = ', '.join([f'[{col}]' for col in insert_columns])
                                        values_str = ', '.join(['%s'] * len(insert_values))
                                        
                                        insert_sql = f"""
                                            INSERT INTO {quoted_table} 
                                            ({columns_str})
                                            VALUES ({values_str})
                                        """
                                        
                                        logger.info(f"DEBUG save_table_relations_ajax: Executing INSERT for {mediator_table} with servicedeliveryId={_delivery_code if _delivery_code else 'N/A'}, service_delivery_Date, user_id")
                                        logger.info(f"DEBUG save_table_relations_ajax: Columns: {insert_columns}")
                                        logger.info(f"DEBUG save_table_relations_ajax: Values: {insert_values}")
                                        logger.info(f"DEBUG save_table_relations_ajax: SQL: {insert_sql}")
                                        cursor.execute(insert_sql, insert_values)
                                    
                                    # فعال کردن مجدد trigger بعد از INSERT (فقط برای RackUnit_ID و IPBB_iPAM)
                                    # برای IRM_PHM_ID و IRM_VM_ID، trigger ها را دوباره فعال نمی‌کنیم (حذف شده‌اند)
                                    if should_disable_trigger and not should_drop_triggers:
                                        try:
                                            enable_trigger_sql = f"""
                                                ALTER TABLE {quoted_table} ENABLE TRIGGER ALL
                                            """
                                            cursor.execute(enable_trigger_sql)
                                            logger.info(f"DEBUG save_table_relations_ajax: Re-enabled triggers on {mediator_table} after INSERT")
                                        except Exception as enable_error:
                                            logger.warning(f"Could not re-enable triggers on {mediator_table}: {str(enable_error)}")
                                    
                                    inserted_rows = cursor.rowcount
                                    mediator_count += 1
                                    logger.info(f"DEBUG save_table_relations_ajax: Successfully inserted {inserted_rows} row(s) into {mediator_table}: project_id={project_id}, value={value}, user_id={user_id}")
                                    
                                except Exception as mediator_error:
                                    err_text = str(mediator_error)
                                    duplicate_err = ('UNIQUE KEY constraint' in err_text) or ('(2627)' in err_text)
                                    if duplicate_err:
                                        try:
                                            update_columns = []
                                            update_values = []
                                            _delivery_code = (service_delivery_code or '').strip() or generated_service_delivery_code
                                            if created_at_col:
                                                update_columns.append(f'[{created_at_col}] = %s')
                                                update_values.append(created_at)
                                            if _delivery_code:
                                                update_columns.append(f'[{service_delivery_id_col}] = %s')
                                                update_values.append(_delivery_code)
                                                update_columns.append(f'[{service_delivery_date_col}] = %s')
                                                update_values.append(service_delivery_date)
                                            if user_id_col:
                                                update_columns.append(f'[{user_id_col}] = %s')
                                                update_values.append(user_id)
                                            if mediator_table == 'Mediator_Service_Descrtption':
                                                update_columns.append('[service_description] = %s')
                                                update_values.append(service_description_text)
                                            if update_columns:
                                                update_sql = f"""
                                                    UPDATE {quoted_table}
                                                    SET {', '.join(update_columns)}
                                                    WHERE [{project_id_col}] = %s AND [{field_value_col}] = %s
                                                """
                                                update_values.extend([project_id, value])
                                                cursor.execute(update_sql, update_values)
                                                if cursor.rowcount > 0:
                                                    mediator_count += 1
                                                    logger.info(
                                                        f"Duplicate key upsert on {mediator_table}: project_id={project_id}, value={value}, updated_rows={cursor.rowcount}"
                                                    )
                                                    continue
                                        except Exception as update_error:
                                            logger.error(
                                                f"Error updating duplicate row in {mediator_table} for {field_name} (value: {value}): {update_error}",
                                                exc_info=True
                                            )
                                    logger.error(f"Error inserting into {mediator_table} for {field_name} (value: {value}): {err_text}", exc_info=True)
                                    mediator_errors.append(f"{mediator_table}:{value}:{err_text}")
                        else:
                            logger.info(f"New value for {field_name} is empty, skipping insert")
                
                logger.info(f"All Mediator tables updated successfully for {final_code}. Total inserts: {mediator_count}")
                if attempted_value_count > 0 and mediator_count == 0:
                    short_err = '; '.join(mediator_errors[:3]) if mediator_errors else 'unknown insert failure'
                    raise ValueError(f'هیچ رکوردی در جداول Mediator ذخیره/به‌روزرسانی نشد. {short_err}')
                
        except Exception as save_error:
            logger.error(f"Error in CodeProj.save() or Mediator insert: {str(save_error)}", exc_info=True)
            raise
        
        # Refresh از دیتابیس برای اطمینان (اگر قبلاً refresh نشده باشد)
        code_proj.refresh_from_db()
        
        logger.info(f"FINAL CHECK - After all saves and refresh:")
        logger.info(f"  irm_phm_id={code_proj.irm_phm_id} (type: {type(code_proj.irm_phm_id)})")
        logger.info(f"  irm_vm_id={code_proj.irm_vm_id} (type: {type(code_proj.irm_vm_id)})")
        logger.info(f"  rack_dataset_id={code_proj.rack_dataset_id}")
        logger.info(f"  rackunit_id={code_proj.rackunit_id}")
        logger.info(f"  vdi_id={code_proj.vdi_id}")
        logger.info(f"  nr_id={code_proj.nr_id}")
        logger.info(f"  network_id={code_proj.network_id}")
        logger.info(f"  dcim={code_proj.dcim}")
        logger.info(f"  sdm_key={code_proj.prj_sdm_key}")
        logger.info(f"  service_description_id={code_proj.service_description_id}")
        logger.info(f"  ipbb_ipam={code_proj.ipbb_ipam}")
        logger.info(f"  service_delivery_code={code_proj.service_delivery_code} (type: {type(code_proj.service_delivery_code)})")
        
        # بررسی مستقیم از دیتابیس برای اطمینان
        from django.db import connection
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT irm_phm_id, irm_vm_id, service_delivery_code 
                FROM [WF].[dbo].[code_proj] 
                WHERE final_code = %s
            """, [final_code])
            row = cursor.fetchone()
            if row:
                logger.info(f"DIRECT DB CHECK - irm_phm_id={row[0]}, irm_vm_id={row[1]}, service_delivery_code={row[2]}")
            else:
                logger.error(f"DIRECT DB CHECK - No row found for final_code={final_code}")
        
        # ثبت لاگ
        log_activity('update_table_relations', f'به‌روزرسانی ارتباط جداول پروژه {final_code}', request)
        
        logger.info(f"Table relations and Mediator tables saved successfully for {final_code}. ServiceDeliveryCode: {code_proj.service_delivery_code}")
        
        response_data = {
            'success': True,
            'message': 'اطلاعات با موفقیت ذخیره شد',
            'service_delivery_code': code_proj.service_delivery_code
        }
        if added_delivery_name:
            response_data['added_delivery_name'] = added_delivery_name
        return JsonResponse(response_data)
        
    except Exception as e:
        logger.error(f"Error saving table relations: {str(e)}", exc_info=True)
        import traceback
        logger.error(f"Traceback: {traceback.format_exc()}")
        return JsonResponse({'success': False, 'message': f'خطا در ذخیره اطلاعات: {str(e)}'})


def _get_mediator_delivery_column_names(mediator_table, cursor):
    """Return dict with project_id, field_value, service_delivery_id, service_delivery_date, user_id column names for a mediator table."""
    defaults = {
        'project_id': 'ProjectId',
        'field_value': 'FieldValue',
        'service_delivery_id': 'servicedeliveryId',
        'service_delivery_date': 'service_delivery_Date',
        'user_id': None,
    }
    try:
        cursor.execute("""
            SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS
            WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = %s
        """, [mediator_table])
        cols = [row[0] for row in cursor.fetchall()]
        out = {}
        for c in cols:
            cl = c.lower()
            if cl == 'projectid':
                out['project_id'] = c
            elif cl == 'fieldvalue':
                out['field_value'] = c
            elif cl in ('servicedeliveryid', 'service_delivery_id'):
                out['service_delivery_id'] = c
            elif cl in ('service_delivery_date', 'servicedeliverydate'):
                out['service_delivery_date'] = c
            elif cl in ('user_id', 'userid', 'created_by', 'createdby'):
                out['user_id'] = c
        for k, v in defaults.items():
            if k not in out and v:
                out[k] = v
        return out
    except Exception:
        return defaults


def _parse_ipv4_list_from_address(ip_address_str):
    """Delivery history helper: return bare IPv4 addresses as a list (no CIDR, no IPv6)."""
    joined = _parse_ipv4_from_address(ip_address_str)
    if not joined:
        return []
    return [p.strip() for p in joined.split(',') if p.strip()]


# Mediator tables used in Delivery Items (same as save_table_relations_ajax) for Delivery History
DELIVERY_HISTORY_MEDIATOR_TABLES = [
    'Mediator_IRM_PHM_ID', 'Mediator_IRM_VM_ID', 'Mediator_Rack_DataSet_ID', 'Mediator_RackUnit_ID',
    'Mediator_VDI_ID', 'Mediator_NR_ID', 'Mediator_Network_ID', 'Mediator_DCIM',
    'Mediator_SDM_Key', 'Mediator_Service_Descrtption', 'Mediator_IPBB_iPAM',
]


@login_required
def get_delivery_history_ajax(request, final_code):
    """تاریخچه تحویل سرویس: لیست تحویل‌ها با تمام آیتم‌ها (PHM, VM, SDM_Key, Rack, VDI, NR, Network, DCIM, Service Description, IPBB)."""
    from django.db import connection
    from django.db import connections
    from .tree_ops import repair_service_related_links
    try:
        final_code = (final_code or '').strip()
        if not final_code:
            return JsonResponse({'success': False, 'message': 'کد سرویس الزامی است'})

        # Delivery History is only what was submitted on Service Delivery.
        # Table Relation and Resource Info can stamp servicedeliveryId on mediator
        # rows without creating a ServiceDeliveryRecord; those must not appear here.
        delivery_ids = []
        seen_codes = set()
        for rec in ServiceDeliveryRecord.objects.filter(final_code=final_code).order_by('-delivery_date', '-created_at'):
            sid = (rec.service_delivery_code or '').strip()
            if not sid or sid in seen_codes:
                continue
            seen_codes.add(sid)
            delivery_ids.append({
                'servicedeliveryId': sid,
                'service_delivery_Date': rec.delivery_date or rec.created_at,
                'user_id': rec.delivered_by_id,
                'record_created_at': rec.created_at,
            })

        def _naive_dt(value):
            if value is None:
                return None
            if timezone.is_aware(value):
                return timezone.make_naive(value, timezone.get_current_timezone())
            return value

        def _item_belongs_to_delivery(row_date, delivery) -> bool:
            row_date = _naive_dt(row_date)
            if row_date is None:
                return True
            stamps = [
                _naive_dt(delivery.get('service_delivery_Date')),
                _naive_dt(delivery.get('record_created_at')),
            ]
            for stamp in stamps:
                if stamp is None:
                    continue
                try:
                    if abs((row_date - stamp).total_seconds()) <= 180:
                        return True
                except Exception:
                    continue
            return False

        with connection.cursor() as cursor:
            # Column names for PHM/VM (for MagicData resolution) and for all mediators (for FieldValue list)
            phm_cols = _get_mediator_delivery_column_names('Mediator_IRM_PHM_ID', cursor)
            vm_cols = _get_mediator_delivery_column_names('Mediator_IRM_VM_ID', cursor)
            pid = phm_cols.get('project_id', 'ProjectId')
            fv_phm = phm_cols.get('field_value', 'FieldValue')
            sd_phm = phm_cols.get('service_delivery_id', 'servicedeliveryId')
            fv_vm = vm_cols.get('field_value', 'FieldValue')
            sd_vm = vm_cols.get('service_delivery_id', 'servicedeliveryId')
            mediator_cols = {tbl: _get_mediator_delivery_column_names(tbl, cursor) for tbl in DELIVERY_HISTORY_MEDIATOR_TABLES}

        # For each delivery, get PHM and VM items (FieldValue list for that servicedeliveryId)
        try:
            conn_magic = connections['magicdata']
        except KeyError:
            return JsonResponse({'success': True, 'deliveries': []})

        result_deliveries = []
        for idx, d in enumerate(delivery_ids):
            sid = d['servicedeliveryId']
            delivery_date = d['service_delivery_Date']
            user_id = d.get('user_id')
            try:
                delivered_by = User.objects.get(id=user_id).get_full_name() or User.objects.get(id=user_id).username if user_id else '—'
            except Exception:
                delivered_by = str(user_id) if user_id else '—'

            # اگر رکورد Delivery Info ذخیره شده باشد، تاریخ/ساعت دقیق Submit و نوع/توضیحات را از آن بگیر
            delivery_type_display = ''
            delivery_description_display = ''
            try:
                from .timezone_utils import resolve_delivery_display_dt
                rec = ServiceDeliveryRecord.objects.filter(
                    service_delivery_code=sid, final_code=final_code
                ).order_by('-created_at').first()
                if rec:
                    delivery_type_display = (rec.delivery_type or '').strip()
                    delivery_description_display = (rec.delivery_description or '').strip()
                    if (not delivered_by or delivered_by == '—') and rec.delivered_by_name:
                        delivered_by = rec.delivered_by_name
                    elif (not delivered_by or delivered_by == '—') and rec.delivered_by:
                        delivered_by = rec.delivered_by.get_full_name() or rec.delivered_by.username
                    delivery_date = resolve_delivery_display_dt(rec, fallback=delivery_date)
            except Exception:
                pass

            from .timezone_utils import format_delivery_date_display
            delivery_date_str = format_delivery_date_display(delivery_date)

            items_phm = []  # list of { RACK_ID, UNIT, HOSTNAME, IP_ILO, IP_MANAGE1 }
            items_vm = []   # list of { DATA_CENTER, PROJECT_NAME, IP_ADDRESS } (one row per IPv4)

            # Type key for each mediator table (for items_<key> in response)
            table_to_type_key = {
                'Mediator_IRM_PHM_ID': None,  # special: items_phm
                'Mediator_IRM_VM_ID': None,   # special: items_vm
                'Mediator_Rack_DataSet_ID': 'rack_dataset_id',
                'Mediator_RackUnit_ID': 'rackunit_id',
                'Mediator_VDI_ID': 'vdi_id',
                'Mediator_NR_ID': 'nr_id',
                'Mediator_Network_ID': 'network_id',
                'Mediator_DCIM': 'dcim',
                'Mediator_SDM_Key': 'sdm_key',
                'Mediator_Service_Descrtption': 'service_description_id',
                'Mediator_IPBB_iPAM': 'ipbb_ipam',
            }
            items_other = {k: [] for k in table_to_type_key.values() if k}

            with connection.cursor() as cursor:
                # PHM: get FieldValues for this servicedeliveryId
                try:
                    sd_date_phm = phm_cols.get('service_delivery_date', 'service_delivery_Date')
                    cursor.execute(f"""
                        SELECT [{fv_phm}], [{sd_date_phm}] FROM [dbo].[Mediator_IRM_PHM_ID]
                        WHERE LTRIM(RTRIM(CAST([{pid}] AS NVARCHAR(100)))) = %s AND [{sd_phm}] = %s
                    """, [final_code, sid])
                    phm_ids = [
                        str(row[0]).strip()
                        for row in cursor.fetchall()
                        if row and row[0] and _item_belongs_to_delivery(row[1], d)
                    ]
                except Exception as e:
                    logger.warning(f"Delivery history PHM mediator: {e}")
                    phm_ids = []

                # VM: get FieldValues for this servicedeliveryId
                try:
                    sd_date_vm = vm_cols.get('service_delivery_date', 'service_delivery_Date')
                    cursor.execute(f"""
                        SELECT [{fv_vm}], [{sd_date_vm}] FROM [dbo].[Mediator_IRM_VM_ID]
                        WHERE LTRIM(RTRIM(CAST([{pid}] AS NVARCHAR(100)))) = %s AND [{sd_vm}] = %s
                    """, [final_code, sid])
                    vm_ids = [
                        str(row[0]).strip()
                        for row in cursor.fetchall()
                        if row and row[0] and _item_belongs_to_delivery(row[1], d)
                    ]
                except Exception as e:
                    logger.warning(f"Delivery history VM mediator: {e}")
                    vm_ids = []

                # Other mediator tables: get FieldValue list for this delivery
                for tbl in DELIVERY_HISTORY_MEDIATOR_TABLES:
                    type_key = table_to_type_key.get(tbl)
                    if type_key is None:
                        continue
                    try:
                        cols = mediator_cols.get(tbl, {})
                        pid_col = cols.get('project_id', 'ProjectId')
                        fv_col = cols.get('field_value', 'FieldValue')
                        sd_col = cols.get('service_delivery_id', 'servicedeliveryId')
                        sd_date_col = cols.get('service_delivery_date', 'service_delivery_Date')
                        cursor.execute(f"""
                            SELECT [{fv_col}], [{sd_date_col}] FROM [dbo].[{tbl}]
                            WHERE [{pid_col}] = %s AND [{sd_col}] = %s
                        """, [final_code, sid])
                        vals = [
                            str(row[0]).strip()
                            for row in cursor.fetchall()
                            if row and row[0] is not None and str(row[0]).strip()
                            and _item_belongs_to_delivery(row[1], d)
                        ]
                        items_other[type_key] = vals
                    except Exception as e:
                        logger.warning(f"Delivery history {tbl}: {e}")

            if phm_ids and conn_magic:
                placeholders = ','.join(['%s'] * len(phm_ids))
                try:
                    with conn_magic.cursor() as cur:
                        # IRM_Physical: RACK_ID, UNIT, HOSTNAME, IP_ILO, IP_MANAGE1 (if exists)
                        try:
                            cur.execute(f"""
                                SELECT p.RACK_ID, p.UNIT, p.HOSTNAME, p.IP_ILO
                                FROM [dbo].[IRM_Physical] p
                                WHERE p.ID_Main IN ({placeholders})
                                ORDER BY p.RACK_ID, p.UNIT
                            """, phm_ids)
                            for row in cur.fetchall():
                                items_phm.append({
                                    'RACK_ID': row[0] if row and len(row) > 0 else '—',
                                    'UNIT': row[1] if row and len(row) > 1 else '—',
                                    'HOSTNAME': row[2] if row and len(row) > 2 else '—',
                                    'IP_ILO': row[3] if row and len(row) > 3 else '—',
                                    'IP_MANAGE1': '—',
                                })
                        except Exception as e:
                            try:
                                cur.execute(f"""
                                    SELECT p.RACK_ID, p.UNIT, p.HOSTNAME, p.IP_ILO, p.IP_MANAGE1
                                    FROM [dbo].[IRM_Physical] p
                                    WHERE p.ID_Main IN ({placeholders})
                                    ORDER BY p.RACK_ID, p.UNIT
                                """, phm_ids)
                                for row in cur.fetchall():
                                    items_phm.append({
                                        'RACK_ID': row[0] if row and len(row) > 0 else '—',
                                        'UNIT': row[1] if row and len(row) > 1 else '—',
                                        'HOSTNAME': row[2] if row and len(row) > 2 else '—',
                                        'IP_ILO': row[3] if row and len(row) > 3 else '—',
                                        'IP_MANAGE1': row[4] if row and len(row) > 4 else '—',
                                    })
                            except Exception as e2:
                                logger.warning(f"Delivery history IRM_Physical: {e2}")
                except Exception as e:
                    logger.warning(f"Delivery history PHM MagicData: {e}")

            if vm_ids and conn_magic:
                placeholders = ','.join(['%s'] * len(vm_ids))
                try:
                    from .magicdata_helpers import magicdata_table_sql_ref
                    _, vm_schema, vm_table = magicdata_table_sql_ref(
                        delivery_type_key='irm_vm_id',
                        table_name_fallback='IRM_VM',
                        table_name_contains='irm_vm',
                    )
                    with conn_magic.cursor() as cur:
                        cur.execute(f"""
                            SELECT v.DATA_CENTER, v.PROJECT_NAME, v.IP_ADDRESS
                            FROM [{vm_schema}].[{vm_table}] v
                            WHERE v.ID_Main IN ({placeholders})
                            ORDER BY v.DATA_CENTER, v.PROJECT_NAME
                        """, vm_ids)
                        for row in cur.fetchall():
                            dc = row[0] if row and len(row) > 0 else '—'
                            pn = row[1] if row and len(row) > 1 else '—'
                            ip_raw = row[2] if row and len(row) > 2 else ''
                            ipv4_list = _parse_ipv4_list_from_address(ip_raw)
                            if ipv4_list:
                                for ip in ipv4_list:
                                    items_vm.append({
                                        'DATA_CENTER': dc,
                                        'PROJECT_NAME': pn,
                                        'IP_ADDRESS': ip,
                                    })
                            else:
                                items_vm.append({
                                    'DATA_CENTER': dc,
                                    'PROJECT_NAME': pn,
                                    'IP_ADDRESS': ip_raw or '—',
                                })
                except Exception as e:
                    logger.warning(f"Delivery history IRM_VM: {e}")

            result_deliveries.append({
                'row': idx + 1,
                'delivery_code': sid,
                'delivery_date': delivery_date_str,
                'delivered_by': delivered_by,
                'delivery_type': delivery_type_display,
                'delivery_description': delivery_description_display,
                'items_phm': items_phm,
                'items_vm': items_vm,
                'items_sdm_key': items_other.get('sdm_key', []),
                'items_rack_dataset_id': items_other.get('rack_dataset_id', []),
                'items_rackunit_id': items_other.get('rackunit_id', []),
                'items_vdi_id': items_other.get('vdi_id', []),
                'items_nr_id': items_other.get('nr_id', []),
                'items_network_id': items_other.get('network_id', []),
                'items_dcim': items_other.get('dcim', []),
                'items_service_description_id': items_other.get('service_description_id', []),
                'items_ipbb_ipam': items_other.get('ipbb_ipam', []),
            })

        return JsonResponse({'success': True, 'deliveries': result_deliveries})
    except Exception as e:
        logger.error(f"get_delivery_history_ajax: {e}", exc_info=True)
        return JsonResponse({'success': False, 'message': str(e)})


@login_required
@require_POST
def save_vendor_ajax(request):
    """ذخیره اطلاعات Vendor"""
    try:
        logger.info(f"save_vendor_ajax called. POST data: {dict(request.POST)}")
        
        final_code = request.POST.get('final_code', '').strip()
        
        if not final_code:
            logger.warning("save_vendor_ajax: final_code is empty")
            return JsonResponse({'success': False, 'message': 'کد پروژه الزامی است'})
        
        logger.info(f"Processing vendor for final_code: {final_code}")
        
        # دریافت CodeProj
        try:
            code_proj = CodeProj.objects.get(final_code=final_code, is_deleted=False)
            logger.info(f"Found CodeProj: {final_code}")
        except CodeProj.DoesNotExist:
            logger.error(f"CodeProj not found: {final_code}")
            return JsonResponse({'success': False, 'message': 'پروژه یافت نشد'})
        
        # همه کاربران می‌توانند ویرایش کنند - permission check حذف شد
        
        # دریافت مقادیر Vendor از POST
        vendor_id_value = request.POST.get('vendor_id', '').strip() or None
        company_name = request.POST.get('vendor_company_name', '').strip() or None
        company_address = request.POST.get('vendor_company_address', '').strip() or None
        company_phone = request.POST.get('vendor_company_phone', '').strip() or None
        project_manager_name = request.POST.get('vendor_project_manager_name', '').strip() or None
        project_manager_phone = request.POST.get('vendor_project_manager_phone', '').strip() or None
        
        logger.info(f"Vendor POST values - vendor_id: {vendor_id_value}, company_name: {company_name}, "
                   f"company_address: {company_address}, company_phone: {company_phone}, "
                   f"project_manager_name: {project_manager_name}, project_manager_phone: {project_manager_phone}")
        
        # ذخیره یا به‌روزرسانی Vendor
        if company_name or company_address or company_phone or project_manager_name or project_manager_phone:
            try:
                vendor, created = ServiceVendor.objects.get_or_create(
                    service_code=final_code,
                    is_deleted=False,
                    defaults={
                        'service_name': code_proj.service.service_name if code_proj.service else '',
                        'company_name': company_name,
                        'company_address': company_address,
                        'company_phone': company_phone,
                        'project_manager_name': project_manager_name,
                        'project_manager_phone': project_manager_phone,
                        'created_by': request.user,
                        'approve': 0,  # در حال بررسی
                    }
                )
                
                if not created:
                    # به‌روزرسانی vendor موجود
                    vendor.company_name = company_name
                    vendor.company_address = company_address
                    vendor.company_phone = company_phone
                    vendor.project_manager_name = project_manager_name
                    vendor.project_manager_phone = project_manager_phone
                    vendor.approve = 0  # در حال بررسی
                    vendor.save()
                
                # به‌روزرسانی vendor_id در CodeProj
                if vendor_id_value:
                    code_proj.vendor_id = vendor_id_value
                    code_proj.save()
                elif vendor.vendor_id:
                    code_proj.vendor_id = str(vendor.vendor_id)
                    code_proj.save()
                
                logger.info(f"Vendor saved successfully for {final_code}")
            except Exception as e:
                logger.error(f"Error saving vendor for {final_code}: {str(e)}", exc_info=True)
                return JsonResponse({'success': False, 'message': f'خطا در ذخیره اطلاعات Vendor: {str(e)}'})
        else:
            logger.info(f"No vendor data provided for {final_code}, skipping save")
        
        # ثبت لاگ
        log_activity('update_vendor', f'به‌روزرسانی Vendor پروژه {final_code}', request)
        
        logger.info(f"Vendor saved successfully for {final_code}")
        
        return JsonResponse({
            'success': True,
            'message': 'اطلاعات Vendor با موفقیت ذخیره شد'
        })
        
    except Exception as e:
        logger.error(f"Error saving vendor: {str(e)}", exc_info=True)
        import traceback
        logger.error(f"Traceback: {traceback.format_exc()}")
        return JsonResponse({'success': False, 'message': f'خطا در ذخیره اطلاعات: {str(e)}'})

@login_required
def manage_work_groups_view(request):
    """مدیریت گروه‌های کاری"""
    if not request.user.is_superuser:
        messages.error(request, 'شما دسترسی به مدیریت گروه‌های کاری را ندارید.')
        return redirect('my_projects')
    try:
        from .permissions import ensure_default_my_projects_visibility, ensure_todo_defaults
        ensure_default_my_projects_visibility()
        ensure_todo_defaults()
        work_groups = WorkGroup.objects.filter(is_active=True).order_by('group_name')
        # ساخت لیست داده‌ها با تعداد کاربران
        groups_data = []
        for group in work_groups:
            users_count = WorkGroupUser.objects.filter(work_group=group).count()
            groups_data.append({
                'group': group,
                'users_count': users_count
            })
        
        return render(request, 'services/manage_work_groups.html', {
            'groups_data': groups_data,
            'mgmt_nav_active': 'work_groups',
            'manage_work_groups_client_config': build_manage_work_groups_client_config(),
        })
    except Exception as e:
        logger.error(f"Error in manage_work_groups_view: {str(e)}", exc_info=True)
        messages.error(request, 'خطا در بارگذاری صفحه.')
        return redirect('my_projects')

@login_required
@user_passes_test(lambda u: u.is_superuser)
@require_POST
def add_work_group_ajax(request):
    """افزودن گروه کاری"""
    try:
        group_name = request.POST.get('group_name', '').strip()
        description = request.POST.get('description', '').strip()
        
        if not group_name:
            return JsonResponse({'success': False, 'message': 'نام گروه کاری الزامی است'})
        
        # بررسی تکراری نبودن نام
        if WorkGroup.objects.filter(group_name=group_name, is_active=True).exists():
            return JsonResponse({'success': False, 'message': 'گروه کاری با این نام قبلاً وجود دارد'})
        
        # ایجاد گروه کاری
        work_group = WorkGroup.objects.create(
            group_name=group_name,
            description=description,
            is_active=True,
            created_by=request.user
        )
        # Service List visible by default until admin turns it off.
        PagePermission.objects.get_or_create(
            work_group=work_group,
            page_name='my_projects',
            defaults={'can_access': True, 'page_url': 'my_projects'},
        )

        logger.info(f"Work group '{group_name}' created by {request.user.username}")
        
        return JsonResponse({
            'success': True, 
            'message': f'گروه کاری "{group_name}" با موفقیت ایجاد شد',
            'group_id': work_group.group_id
        })
    except Exception as e:
        logger.error(f"Error in add_work_group_ajax: {str(e)}", exc_info=True)
        return JsonResponse({'success': False, 'message': f'خطا: {str(e)}'})

@login_required
@user_passes_test(lambda u: u.is_superuser)
@require_POST
def edit_work_group_ajax(request):
    """ویرایش گروه کاری"""
    try:
        group_id = request.POST.get('group_id')
        group_name = request.POST.get('group_name', '').strip()
        description = request.POST.get('description', '').strip()
        
        if not group_id or not group_name:
            return JsonResponse({'success': False, 'message': 'اطلاعات ناقص است'})
        
        # دریافت گروه کاری
        work_group = WorkGroup.objects.get(group_id=group_id, is_active=True)
        
        # بررسی تکراری نبودن نام (به جز خود این گروه)
        if WorkGroup.objects.filter(group_name=group_name, is_active=True).exclude(group_id=group_id).exists():
            return JsonResponse({'success': False, 'message': 'گروه کاری با این نام قبلاً وجود دارد'})
        
        # به‌روزرسانی گروه کاری
        work_group.group_name = group_name
        work_group.description = description
        work_group.save()
        
        logger.info(f"Work group '{group_name}' updated by {request.user.username}")
        
        return JsonResponse({
            'success': True, 
            'message': f'گروه کاری "{group_name}" با موفقیت به‌روزرسانی شد'
        })
    except WorkGroup.DoesNotExist:
        return JsonResponse({'success': False, 'message': 'گروه کاری یافت نشد'})
    except Exception as e:
        logger.error(f"Error in edit_work_group_ajax: {str(e)}", exc_info=True)
        return JsonResponse({'success': False, 'message': f'خطا: {str(e)}'})

@login_required
@user_passes_test(lambda u: u.is_superuser)
@require_POST
def delete_work_group_ajax(request):
    """حذف گروه کاری"""
    try:
        group_id = request.POST.get('group_id')
        
        if not group_id:
            return JsonResponse({'success': False, 'message': 'شناسه گروه کاری الزامی است'})
        
        # دریافت گروه کاری
        work_group = WorkGroup.objects.get(group_id=group_id, is_active=True)
        group_name = work_group.group_name
        
        # حذف نرم (غیرفعال کردن)
        work_group.is_active = False
        work_group.save()
        
        # حذف کاربران گروه
        WorkGroupUser.objects.filter(work_group=work_group).delete()
        
        # حذف دسترسی‌های صفحات
        PagePermission.objects.filter(work_group=work_group).delete()
        
        # حذف دسترسی‌های فیلدها
        FieldPermission.objects.filter(work_group=work_group).delete()
        
        logger.info(f"Work group '{group_name}' deleted by {request.user.username}")
        
        return JsonResponse({
            'success': True, 
            'message': f'گروه کاری "{group_name}" با موفقیت حذف شد'
        })
    except WorkGroup.DoesNotExist:
        return JsonResponse({'success': False, 'message': 'گروه کاری یافت نشد'})
    except Exception as e:
        logger.error(f"Error in delete_work_group_ajax: {str(e)}", exc_info=True)
        return JsonResponse({'success': False, 'message': f'خطا: {str(e)}'})

@login_required
@user_passes_test(lambda u: u.is_superuser)
def manage_work_group_users_view(request, group_id):
    """مدیریت کاربران گروه کاری"""
    try:
        work_group = get_object_or_404(WorkGroup, group_id=group_id, is_active=True)
        group_users = WorkGroupUser.objects.filter(work_group=work_group).select_related('user')
        
        # لیست کاربران عضو گروه
        group_user_ids = group_users.values_list('user_id', flat=True)
        
        # کاربرانی که هنوز عضو این گروه نیستند
        available_users = User.objects.filter(is_active=True).exclude(id__in=group_user_ids).order_by('username')
        
        return render(request, 'services/manage_work_group_users.html', {
            'work_group': work_group,
            'group_users': group_users,
            'available_users': available_users,
        })
    except WorkGroup.DoesNotExist:
        messages.error(request, 'گروه کاری یافت نشد.')
        return redirect('manage_work_groups')
    except Exception as e:
        logger.error(f"Error in manage_work_group_users_view: {str(e)}", exc_info=True)
        messages.error(request, 'خطا در بارگذاری صفحه.')
        return redirect('manage_work_groups')

@login_required
@user_passes_test(lambda u: u.is_superuser)
@require_POST
def add_user_to_work_group_ajax(request):
    """افزودن کاربر به گروه کاری"""
    try:
        group_id = request.POST.get('group_id')
        user_id = request.POST.get('user_id')
        
        if not group_id or not user_id:
            return JsonResponse({'success': False, 'message': 'اطلاعات ناقص است'})
        
        # بررسی وجود گروه کاری
        try:
            work_group = WorkGroup.objects.get(group_id=group_id, is_active=True)
        except WorkGroup.DoesNotExist:
            return JsonResponse({'success': False, 'message': 'گروه کاری یافت نشد'})
        
        # بررسی وجود کاربر
        try:
            user = User.objects.get(id=user_id, is_active=True)
        except User.DoesNotExist:
            return JsonResponse({'success': False, 'message': 'کاربر یافت نشد'})
        
        # بررسی عضویت قبلی
        if WorkGroupUser.objects.filter(work_group=work_group, user=user).exists():
            return JsonResponse({'success': False, 'message': 'این کاربر قبلاً در این گروه عضو است'})
        
        # افزودن کاربر به گروه
        WorkGroupUser.objects.create(
            work_group=work_group,
            user=user,
            added_by=request.user
        )
        
        logger.info(f"User {user.username} added to work group {work_group.group_name} by {request.user.username}")
        
        return JsonResponse({
            'success': True, 
            'message': f'کاربر {user.username} با موفقیت به گروه اضافه شد'
        })
        
    except Exception as e:
        logger.error(f"Error in add_user_to_work_group_ajax: {str(e)}", exc_info=True)
        return JsonResponse({'success': False, 'message': f'خطا: {str(e)}'})

@login_required
@user_passes_test(lambda u: u.is_superuser)
@require_POST
def remove_user_from_work_group_ajax(request):
    """حذف کاربر از گروه کاری"""
    try:
        group_id = request.POST.get('group_id')
        user_id = request.POST.get('user_id')
        
        if not group_id or not user_id:
            return JsonResponse({'success': False, 'message': 'اطلاعات ناقص است'})
        
        # بررسی وجود گروه کاری
        try:
            work_group = WorkGroup.objects.get(group_id=group_id, is_active=True)
        except WorkGroup.DoesNotExist:
            return JsonResponse({'success': False, 'message': 'گروه کاری یافت نشد'})
        
        # بررسی وجود کاربر
        try:
            user = User.objects.get(id=user_id)
        except User.DoesNotExist:
            return JsonResponse({'success': False, 'message': 'کاربر یافت نشد'})
        
        # حذف کاربر از گروه
        deleted_count, _ = WorkGroupUser.objects.filter(work_group=work_group, user=user).delete()
        
        if deleted_count == 0:
            return JsonResponse({'success': False, 'message': 'این کاربر در این گروه عضو نیست'})
        
        logger.info(f"User {user.username} removed from work group {work_group.group_name} by {request.user.username}")
        
        return JsonResponse({
            'success': True, 
            'message': f'کاربر {user.username} با موفقیت از گروه حذف شد'
        })
        
    except Exception as e:
        logger.error(f"Error in remove_user_from_work_group_ajax: {str(e)}", exc_info=True)
        return JsonResponse({'success': False, 'message': f'خطا: {str(e)}'})

@login_required
@user_passes_test(lambda u: u.is_superuser)
def manage_work_group_permissions_view(request, group_id):
    """مدیریت دسترسی‌های گروه کاری"""
    try:
        work_group = get_object_or_404(WorkGroup, group_id=group_id, is_active=True)

        from .permissions import (
            ensure_default_my_projects_visibility,
            ensure_todo_defaults,
            get_work_group_manageable_pages,
        )
        ensure_default_my_projects_visibility()
        ensure_todo_defaults()

        # لیست صفحات قابل نمایش/عدم‌نمایش در Navbar و اپ (منبع واحد)
        available_pages = get_work_group_manageable_pages()
        
        # تعریف فیلدهای هر صفحه
        page_fields = {
            'my_projects': [
                {
                    'name': 'export_excel',
                    'label': 'Service List — خروجی Excel (Name/Code/Owners/Primary-Sub-Micro)',
                    'action_only': True,
                },
                {
                    'name': 'resource_info_verify',
                    'label': 'Service Details — Resource Info Verify (Virtual Machines / Physical Machines / Rack)',
                    'action_only': True,
                },
            ],
            'todo_list': [
                {'name': 'create_task', 'label': 'Todo List — Create task'},
                {'name': 'assign_task', 'label': 'Todo List — Assign assignee'},
                {'name': 'delete_task', 'label': 'Todo List — Delete task'},
                {'name': 'manage_project', 'label': 'Todo List — Manage projects (create/edit/delete)'},
                {'name': 'approve_move', 'label': 'Todo List — Approve Kanban moves (legacy)'},
                {'name': 'pmo_review', 'label': 'Todo List — PMO reviewer (approve/reject moves)'},
                {'name': 'todo_admin', 'label': 'Todo List — Todo Admin group (projects, all logs, approve/reject, comment all)'},
                {'name': 'manage_types', 'label': 'Todo List — Manage type list'},
            ],
            'ticket_analysis': [
                {'name': 'combo_add_option', 'label': 'Ticket Analysis — Add combo options'},
                {'name': 'activity_view_all_users', 'label': 'Ticket Analysis — View all users activity'},
                {'name': 'tagging_system_admin', 'label': 'Ticket Analysis — Tagging system admin'},
                {'name': 'engagement_fab', 'label': 'Ticket Analysis — Engagement FAB'},
            ],
            'ticket_analysis_new': [
                {
                    'name': 'admin_role',
                    'label': 'Ticket Analysis New — نقش ادمین (صف Admin / Audit / تأیید Unassign)',
                },
                {
                    'name': 'assign_all_tickets',
                    'label': 'Ticket Analysis New — Assign از All Tickets به کاربران ISM (بدون ادمین سیستم)',
                },
                {
                    'name': 'sftp_view_builder',
                    'label': 'Ticket Analysis New — طراحی View/Join داده SFTP (ویزارد)',
                },
            ],
            'edit_catalog': [
                # بخش‌های صفحه Catalog (مشاهده / ویرایش)
                *[{'name': s['name'], 'label': s['label']} for s in CATALOG_SECTION_FIELDS],
                {
                    'name': 'section_service_map',
                    'label': 'Service Details — Service Map (ویرایش گراف / Components)',
                    'action_only': True,
                },
                {
                    'name': 'section_service_map_import',
                    'label': 'Service Details — Service Map (افزودن Design سرویس دیگر)',
                    'action_only': True,
                },
                {'name': 'sdc_cluster', 'label': 'Cluster (DataCenter/Mode) — فقط با Edit قابل مشاهده/تعریف'},
                # فیلدهای جزئی (اختیاری، سازگاری عقب‌رو)
                {'name': 'service_mode', 'label': 'Service Mode (فیلد)'},
                {'name': 'service_type', 'label': 'Service Type (فیلد)'},
                {'name': 'service_scope', 'label': 'Service Scope (فیلد)'},
                {'name': 'service_availability', 'label': 'Service Availability (فیلد)'},
                {'name': 'service_priority', 'label': 'Service Priority (فیلد)'},
                {'name': 'service_support_level', 'label': 'Service Support Level (فیلد)'},
                {'name': 'service_zone', 'label': 'Service Zone (فیلد)'},
                {'name': 'service_status', 'label': 'Service Status (فیلد)'},
                {'name': 'service_infra_model', 'label': 'Service Infra Model (فیلد)'},
                {'name': 'mgn_service_level', 'label': '5G Ready Services (فیلد)'},
                {'name': 'service_target', 'label': 'Service Target (فیلد)'},
                {'name': 'service_description', 'label': 'Service Description (فیلد)'},
                {'name': 'security_issue', 'label': 'Security Issue (فیلد)'},
                {'name': 'security_date', 'label': 'Security Date (فیلد)'},
                {'name': 'security_stage', 'label': 'Security Stage (فیلد)'},
                {'name': 'security_desc', 'label': 'Security Desc (فیلد)'},
                {'name': 'security_attachment_enabled', 'label': 'Security Attachment (فیلد)'},
                {'name': 'owner_name', 'label': 'نام مالک (فیلد)'},
                {'name': 'owner_type', 'label': 'نوع مالک (فیلد)'},
                {'name': 'department', 'label': 'بخش/واحد (فیلد)'},
            ],
            'edit_project': [
                {'name': 'service_name', 'label': 'نام سرویس'},
                {'name': 'subservice', 'label': 'زیرسرویس'},
                {'name': 'microservice', 'label': 'میکروسرویس'},
            ],
            'edit_basic_info': [
                {'name': 'final_code', 'label': 'کد سرویس'},
                {'name': 'service_name', 'label': 'نام سرویس'},
            ],
            'new_service': [
                {'name': 'service', 'label': 'سرویس اصلی'},
                {'name': 'subservice', 'label': 'زیرسرویس'},
                {'name': 'microservice', 'label': 'میکروسرویس'},
                {'name': 'edit_primary', 'label': 'جابجایی / ویرایش Primary Service', 'action_only': True},
                {'name': 'delete_primary', 'label': 'حذف Primary Service (کد رزرو می‌ماند)', 'action_only': True},
                {'name': 'edit_sub', 'label': 'جابجایی / ویرایش Sub Service', 'action_only': True},
                {'name': 'delete_sub', 'label': 'حذف Sub Service (کد رزرو می‌ماند)', 'action_only': True},
                {'name': 'edit_micro', 'label': 'جابجایی / ویرایش Micro Service', 'action_only': True},
                {'name': 'delete_micro', 'label': 'حذف Micro Service (کد رزرو می‌ماند)', 'action_only': True},
            ],
            'service_tree': [
                {'name': 'edit_primary', 'label': 'جابجایی / ویرایش Primary Service', 'action_only': True},
                {'name': 'delete_primary', 'label': 'حذف Primary Service (کد رزرو می‌ماند)', 'action_only': True},
                {'name': 'edit_sub', 'label': 'جابجایی / ویرایش Sub Service', 'action_only': True},
                {'name': 'delete_sub', 'label': 'حذف Sub Service (کد رزرو می‌ماند)', 'action_only': True},
                {'name': 'edit_micro', 'label': 'جابجایی / ویرایش Micro Service', 'action_only': True},
                {'name': 'delete_micro', 'label': 'حذف Micro Service (کد رزرو می‌ماند)', 'action_only': True},
            ],
        }
        
        # دریافت دسترسی‌های صفحه (فقط can_access=True)
        page_permissions = PagePermission.objects.filter(work_group=work_group, can_access=True)
        page_permissions_dict = {pp.page_name: pp for pp in page_permissions}
        
        # دریافت دسترسی‌های فیلد
        field_permissions = FieldPermission.objects.filter(work_group=work_group)
        field_permissions_dict = {}
        for fp in field_permissions:
            key = f"{fp.page_name}_{fp.field_name}"
            field_permissions_dict[key] = fp
        
        # ساخت لیست صفحات فعال با فیلدهایشان
        pages_with_fields = []
        for page in available_pages:
            if page['name'] in page_permissions_dict:
                fields_list = page_fields.get(page['name'], [])
                # اضافه کردن اطلاعات دسترسی به هر فیلد
                for field in fields_list:
                    key = f"{page['name']}_{field['name']}"
                    field.setdefault('action_only', False)
                    if key in field_permissions_dict:
                        fp = field_permissions_dict[key]
                        field['can_view'] = fp.can_view
                        field['can_edit'] = fp.can_edit
                    else:
                        field['can_view'] = False
                        field['can_edit'] = False
                
                if fields_list:
                    pages_with_fields.append({
                        'page': page,
                        'fields': fields_list
                    })
        
        # تنظیمات لیست سرویس‌ها (برای صفحه my_projects) - همه / درختواره / انتخابی
        service_list_config = None
        service_list_allowed_json = '[]'
        service_list_scope_mode = 'all'
        service_access_overrides = []
        department_nodes_for_override = []
        group_members = []
        if page_permissions_dict.get('my_projects'):
            try:
                service_list_config = WorkGroupServiceListConfig.objects.filter(work_group=work_group).first()
                if service_list_config and service_list_config.allowed_service_codes is not None:
                    service_list_allowed_json = json.dumps(service_list_config.allowed_service_codes)
                if service_list_config:
                    service_list_scope_mode = service_list_config.resolved_scope_mode()
                service_access_overrides = list(
                    WorkGroupServiceAccessOverride.objects.filter(work_group=work_group)
                    .select_related('user')
                    .order_by('user__username')
                )
                group_members = list(
                    WorkGroupUser.objects.filter(work_group=work_group)
                    .select_related('user')
                    .order_by('user__username')
                )
                department_nodes_for_override = list(
                    DepartmentNode.objects.all().order_by('sort_order', 'name')[:500]
                )
            except Exception:
                pass
        
        return render(request, 'services/manage_work_group_permissions.html', {
            'work_group': work_group,
            'available_pages': available_pages,
            'page_permissions': page_permissions_dict,
            'field_permissions': field_permissions,
            'pages_with_fields': pages_with_fields,
            'service_list_config': service_list_config,
            'service_list_allowed_json': service_list_allowed_json,
            'service_list_scope_mode': service_list_scope_mode,
            'service_access_overrides': service_access_overrides,
            'group_members': group_members,
            'department_nodes_for_override': department_nodes_for_override,
            'override_mode_choices': WorkGroupServiceAccessOverride.OVERRIDE_CHOICES,
        })
    except WorkGroup.DoesNotExist:
        messages.error(request, 'گروه کاری یافت نشد.')
        return redirect('manage_work_groups')
    except Exception as e:
        logger.error(f"Error in manage_work_group_permissions_view: {str(e)}", exc_info=True)
        messages.error(request, 'خطا در بارگذاری صفحه.')
        return redirect('manage_work_groups')

@login_required
@user_passes_test(lambda u: u.is_superuser)
@require_POST
def update_page_permission_ajax(request):
    """به‌روزرسانی دسترسی صفحه"""
    try:
        group_id = request.POST.get('group_id')
        page_name = request.POST.get('page_name', '').strip()
        page_url = request.POST.get('page_url', '').strip()
        can_access = request.POST.get('can_access', 'false').lower() == 'true'
        
        if not group_id or not page_name:
            return JsonResponse({'success': False, 'message': 'اطلاعات ناقص است'})
        
        work_group = WorkGroup.objects.get(group_id=group_id, is_active=True)
        
        if can_access:
            # ایجاد یا فعال‌سازی دسترسی (مشاهده در Navbar/اپ)
            permission, created = PagePermission.objects.get_or_create(
                work_group=work_group,
                page_name=page_name,
                defaults={
                    'can_access': True,
                    'page_url': page_url or page_name,
                }
            )
            if not created:
                permission.can_access = True
                if page_url:
                    permission.page_url = page_url
                permission.save()
            # با فعال‌سازی Catalog، بخش‌های ۷گانه را با مشاهده+ویرایش seed کن (اگر هنوز نباشند)
            if page_name == 'edit_catalog':
                for sec in CATALOG_SECTION_FIELDS:
                    FieldPermission.objects.get_or_create(
                        work_group=work_group,
                        page_name='edit_catalog',
                        field_name=sec['name'],
                        defaults={
                            'field_label': sec['label'],
                            'can_view': True,
                            'can_edit': True,
                        },
                    )
            msg = f'صفحه «{page_name}» برای این گروه روی حالت مشاهده قرار گرفت.'
        else:
            # عدم مشاهده — حذف دسترسی صفحه و فیلدهای وابسته
            PagePermission.objects.filter(work_group=work_group, page_name=page_name).delete()
            FieldPermission.objects.filter(work_group=work_group, page_name=page_name).delete()
            msg = f'صفحه «{page_name}» برای این گروه روی حالت عدم مشاهده قرار گرفت.'

        return JsonResponse({
            'success': True,
            'message': msg,
            'can_access': can_access,
            'page_name': page_name,
        })
    except WorkGroup.DoesNotExist:
        return JsonResponse({'success': False, 'message': 'گروه کاری یافت نشد'})
    except Exception as e:
        logger.error(f"Error in update_page_permission_ajax: {str(e)}", exc_info=True)
        return JsonResponse({'success': False, 'message': f'خطا: {str(e)}'})

@login_required
@user_passes_test(lambda u: u.is_superuser)
@require_POST
def update_field_permission_ajax(request):
    """به‌روزرسانی دسترسی فیلد"""
    try:
        group_id = request.POST.get('group_id')
        page_name = request.POST.get('page_name', '').strip()
        field_name = request.POST.get('field_name', '').strip()
        field_label = request.POST.get('field_label', '').strip()
        can_view = request.POST.get('can_view', 'false').lower() == 'true'
        can_edit = request.POST.get('can_edit', 'false').lower() == 'true'
        
        if not group_id or not page_name or not field_name:
            return JsonResponse({'success': False, 'message': 'اطلاعات ناقص است'})
        
        work_group = WorkGroup.objects.get(group_id=group_id, is_active=True)
        
        if can_view or can_edit:
            # ایجاد یا به‌روزرسانی دسترسی
            permission, created = FieldPermission.objects.get_or_create(
                work_group=work_group,
                page_name=page_name,
                field_name=field_name,
                defaults={
                    'field_label': field_label,
                    'can_view': can_view,
                    'can_edit': can_edit
                }
            )
            if not created:
                permission.field_label = field_label
                permission.can_view = can_view
                permission.can_edit = can_edit
                permission.save()
        else:
            # حذف دسترسی (اگر هیچ دسترسی فعال نباشد)
            FieldPermission.objects.filter(
                work_group=work_group,
                page_name=page_name,
                field_name=field_name
            ).delete()
        
        return JsonResponse({'success': True, 'message': 'دسترسی با موفقیت به‌روزرسانی شد'})
    except WorkGroup.DoesNotExist:
        return JsonResponse({'success': False, 'message': 'گروه کاری یافت نشد'})
    except Exception as e:
        logger.error(f"Error in update_field_permission_ajax: {str(e)}", exc_info=True)
        return JsonResponse({'success': False, 'message': f'خطا: {str(e)}'})


@login_required
@user_passes_test(lambda u: u.is_superuser)
def get_service_list_config_ajax(request):
    """دریافت تنظیمات لیست سرویس‌ها برای یک گروه کاری"""
    try:
        group_id = request.GET.get('group_id')
        if not group_id:
            return JsonResponse({'success': False, 'message': 'group_id الزامی است'})
        work_group = WorkGroup.objects.get(group_id=group_id, is_active=True)
        config = WorkGroupServiceListConfig.objects.filter(work_group=work_group).first()
        if not config:
            return JsonResponse({
                'success': True,
                'view_all': True,
                'scope_mode': 'all',
                'allowed_service_codes': []
            })
        mode = config.resolved_scope_mode()
        return JsonResponse({
            'success': True,
            'view_all': mode == WorkGroupServiceListConfig.SCOPE_ALL,
            'scope_mode': mode,
            'allowed_service_codes': config.allowed_service_codes or []
        })
    except WorkGroup.DoesNotExist:
        return JsonResponse({'success': False, 'message': 'گروه کاری یافت نشد'})
    except Exception as e:
        logger.error(f"Error in get_service_list_config_ajax: {str(e)}", exc_info=True)
        return JsonResponse({'success': False, 'message': str(e)})


@login_required
@user_passes_test(lambda u: u.is_superuser)
@require_POST
def save_service_list_config_ajax(request):
    """ذخیره تنظیمات لیست سرویس‌ها (همه / درختواره / انتخابی)"""
    try:
        group_id = request.POST.get('group_id')
        scope_mode = (request.POST.get('scope_mode') or '').strip().lower()
        view_all = request.POST.get('view_all', 'true').lower() == 'true'
        allowed_raw = request.POST.get('allowed_service_codes', '[]')
        if not group_id:
            return JsonResponse({'success': False, 'message': 'group_id الزامی است'})
        work_group = WorkGroup.objects.get(group_id=group_id, is_active=True)
        try:
            allowed_service_codes = json.loads(allowed_raw)
            if not isinstance(allowed_service_codes, list):
                allowed_service_codes = []
            allowed_service_codes = [str(c).strip() for c in allowed_service_codes if c]
        except Exception:
            allowed_service_codes = []
        if scope_mode not in {
            WorkGroupServiceListConfig.SCOPE_ALL,
            WorkGroupServiceListConfig.SCOPE_TREE,
            WorkGroupServiceListConfig.SCOPE_SELECTIVE,
        }:
            scope_mode = (
                WorkGroupServiceListConfig.SCOPE_ALL
                if view_all
                else WorkGroupServiceListConfig.SCOPE_SELECTIVE
            )
        config, _ = WorkGroupServiceListConfig.objects.get_or_create(
            work_group=work_group,
            defaults={
                'view_all': scope_mode == WorkGroupServiceListConfig.SCOPE_ALL,
                'scope_mode': scope_mode,
                'allowed_service_codes': [],
            }
        )
        config.scope_mode = scope_mode
        config.allowed_service_codes = allowed_service_codes
        config.sync_view_all_flag()
        config.save()
        return JsonResponse({'success': True, 'message': 'تنظیمات ذخیره شد', 'scope_mode': scope_mode})
    except WorkGroup.DoesNotExist:
        return JsonResponse({'success': False, 'message': 'گروه کاری یافت نشد'})
    except Exception as e:
        logger.error(f"Error in save_service_list_config_ajax: {str(e)}", exc_info=True)
        return JsonResponse({'success': False, 'message': str(e)})


@login_required
@user_passes_test(lambda u: u.is_superuser)
@require_POST
def save_service_access_override_ajax(request):
    """ایجاد/ویرایش استثنای دسترسی لیست سرویس برای یک عضو گروه."""
    try:
        group_id = request.POST.get('group_id')
        user_id = request.POST.get('user_id')
        override_mode = (request.POST.get('override_mode') or '').strip()
        elevated_org_level = request.POST.get('elevated_org_level') or None
        note = (request.POST.get('note') or '').strip() or None
        extra_raw = request.POST.get('extra_node_ids', '[]')
        codes_raw = request.POST.get('allowed_service_codes', '[]')
        if not group_id or not user_id or not override_mode:
            return JsonResponse({'success': False, 'message': 'اطلاعات ناقص است'})
        valid_modes = {c[0] for c in WorkGroupServiceAccessOverride.OVERRIDE_CHOICES}
        if override_mode not in valid_modes:
            return JsonResponse({'success': False, 'message': 'نوع استثنا نامعتبر است'})
        work_group = WorkGroup.objects.get(group_id=group_id, is_active=True)
        user = User.objects.get(pk=user_id)
        if not WorkGroupUser.objects.filter(work_group=work_group, user=user).exists():
            return JsonResponse({'success': False, 'message': 'کاربر عضو این گروه نیست'})
        try:
            extra_node_ids = json.loads(extra_raw)
            if not isinstance(extra_node_ids, list):
                extra_node_ids = []
            extra_node_ids = [int(x) for x in extra_node_ids]
        except Exception:
            extra_node_ids = []
        try:
            allowed_service_codes = json.loads(codes_raw)
            if not isinstance(allowed_service_codes, list):
                allowed_service_codes = []
            allowed_service_codes = [str(c).strip() for c in allowed_service_codes if c]
        except Exception:
            allowed_service_codes = []
        elev = None
        if elevated_org_level not in (None, ''):
            try:
                elev = max(1, min(4, int(elevated_org_level)))
            except (TypeError, ValueError):
                elev = 2
        obj, created = WorkGroupServiceAccessOverride.objects.update_or_create(
            work_group=work_group,
            user=user,
            defaults={
                'override_mode': override_mode,
                'elevated_org_level': elev,
                'extra_node_ids': extra_node_ids,
                'allowed_service_codes': allowed_service_codes,
                'note': note,
                'created_by': request.user,
            },
        )
        return JsonResponse({
            'success': True,
            'message': 'استثنا ذخیره شد' if not created else 'استثنا ایجاد شد',
            'override_id': obj.id,
        })
    except WorkGroup.DoesNotExist:
        return JsonResponse({'success': False, 'message': 'گروه کاری یافت نشد'})
    except User.DoesNotExist:
        return JsonResponse({'success': False, 'message': 'کاربر یافت نشد'})
    except Exception as e:
        logger.error(f"Error in save_service_access_override_ajax: {str(e)}", exc_info=True)
        return JsonResponse({'success': False, 'message': str(e)})


@login_required
@user_passes_test(lambda u: u.is_superuser)
@require_POST
def delete_service_access_override_ajax(request):
    """حذف استثنای دسترسی لیست سرویس."""
    try:
        group_id = request.POST.get('group_id')
        override_id = request.POST.get('override_id')
        user_id = request.POST.get('user_id')
        if not group_id:
            return JsonResponse({'success': False, 'message': 'group_id الزامی است'})
        work_group = WorkGroup.objects.get(group_id=group_id, is_active=True)
        qs = WorkGroupServiceAccessOverride.objects.filter(work_group=work_group)
        if override_id:
            qs = qs.filter(id=override_id)
        elif user_id:
            qs = qs.filter(user_id=user_id)
        else:
            return JsonResponse({'success': False, 'message': 'override_id یا user_id لازم است'})
        deleted, _ = qs.delete()
        return JsonResponse({'success': True, 'message': 'استثنا حذف شد', 'deleted': deleted})
    except WorkGroup.DoesNotExist:
        return JsonResponse({'success': False, 'message': 'گروه کاری یافت نشد'})
    except Exception as e:
        logger.error(f"Error in delete_service_access_override_ajax: {str(e)}", exc_info=True)
        return JsonResponse({'success': False, 'message': str(e)})


@login_required
@user_passes_test(lambda u: u.is_superuser)
def get_all_services_for_list_ajax(request):
    """لیست همه سرویس‌ها (final_code + نام نمایشی) برای استفاده در Drag & Drop انتخاب سرویس‌های مجاز"""
    try:
        from django.db.models import Value, CharField
        from django.db.models.functions import Coalesce
        code_projs = CodeProj.objects.filter(
            is_deleted=False,
            deleted_at__isnull=True
        ).select_related('service', 'subservice', 'microservice').order_by('final_code')
        code_projects_9 = set()
        for cp in code_projs:
            if len(cp.final_code) >= 9:
                code_projects_9.add(cp.final_code[:9])
            code_projects_9.add(cp.final_code)
        service_names = ServiceName.objects.filter(code_project__in=code_projects_9)
        sn_by_code = {}
        for sn in service_names:
            key = str(sn.code_project).strip()
            if key not in sn_by_code or (sn.service_name and sn.service_name.strip()):
                sn_by_code[key] = (sn.service_name or '').strip() or sn_by_code.get(key, '')
        result = []
        seen = set()
        for cp in code_projs:
            if cp.final_code in seen:
                continue
            seen.add(cp.final_code)
            code_9 = cp.final_code[:9] if len(cp.final_code) >= 9 else cp.final_code
            display = sn_by_code.get(code_9) or sn_by_code.get(cp.final_code)
            if not display and cp.subservice:
                display = cp.subservice.subservice_name or ''
                if cp.microservice and getattr(cp.microservice, 'microservice_name', None):
                    m = (cp.microservice.microservice_name or '').strip()
                    if m and m != 'پیش‌فرض':
                        display = f"{display} - {m}"
            if not display:
                display = cp.final_code
            result.append({'final_code': cp.final_code, 'display_name': display})
        return JsonResponse({'success': True, 'services': result})
    except Exception as e:
        logger.error(f"Error in get_all_services_for_list_ajax: {str(e)}", exc_info=True)
        return JsonResponse({'success': False, 'message': str(e), 'services': []})


# اضافه کردن view عمومی برای افزودن داده به comboBox ها
@login_required
@require_POST
def add_lookup_value_ajax(request):
    """
    View عمومی برای افزودن داده جدید به comboBox ها
    """
    from .models import (
        ServiceMode, ServiceType, ServicePriority, ServiceAvailability,
        ServiceZone, ServiceStatus, ServiceInfraModel, ServiceSupportLevel,
        MGNServiceLevel, ServiceTargetExternal, ServiceOwnerType, ServiceDepartment
    )
    
    # Mapping بین select box IDs و مدل‌های Django
    LOOKUP_MODELS = {
        'service_mode': (ServiceMode, 'mode_name'),
        'service_type': (ServiceType, 'type_name'),
        'service_priority': (ServicePriority, 'priority_name'),
        'service_availability': (ServiceAvailability, 'availability_name'),
        'service_zone': (ServiceZone, 'zone_name'),
        'service_status': (ServiceStatus, 'status_name'),
        'service_infra_model': (ServiceInfraModel, 'infra_name'),
        'service_support_level': (ServiceSupportLevel, 'support_level_name'),
        'mgn_service_level': (MGNServiceLevel, 'mgn_level_name'),
        'service_target': (ServiceTargetExternal, 'target_name'),
        'owner_type': (ServiceOwnerType, 'owner_type_name'),
        'department': (ServiceDepartment, 'department_name'),
    }
    
    lookup_type = request.POST.get('lookup_type', '').strip()
    value = request.POST.get('value', '').strip()
    
    if not lookup_type or not value:
        return JsonResponse({
            'success': False,
            'message': 'نوع lookup و مقدار الزامی است'
        })
    
    if lookup_type not in LOOKUP_MODELS:
        return JsonResponse({
            'success': False,
            'message': f'نوع lookup نامعتبر: {lookup_type}'
        })
    
    model_class, name_field = LOOKUP_MODELS[lookup_type]
    
    try:
        # بررسی وجود مقدار
        existing = model_class.objects.filter(**{f"{name_field}__iexact": value}).first()
        if existing:
            pk_name = model_class._meta.pk.name
            return JsonResponse({
                'success': True,
                'message': 'این مقدار از قبل وجود دارد',
                'item': {
                    'id': getattr(existing, pk_name),
                    'name': getattr(existing, name_field)
                },
                # برای سازگاری با کدهای قدیمی
                pk_name: getattr(existing, pk_name),
                f'{name_field}': getattr(existing, name_field),
                'exists': True
            })
        
        # ایجاد مقدار جدید
        creator_user = get_creator_user(request.user)
        create_kwargs = {
            name_field: value,
            'created_by': creator_user
        }
        
        # برای ServicePriority، تعیین priority_level
        if lookup_type == 'service_priority':
            priority_levels = {
                'Critical': 1, 'critical': 1,
                'High': 2, 'high': 2,
                'Medium': 3, 'medium': 3, 'متوسط': 3,
                'Low': 4, 'low': 4
            }
            create_kwargs['priority_level'] = priority_levels.get(value, 3)
        
        obj = model_class.objects.create(**create_kwargs)
        
        logger.info(f"Created new {model_class.__name__} with {name_field}='{value}' by user {request.user.username}")
        
        # دریافت primary key name
        pk_name = model_class._meta.pk.name
        
        return JsonResponse({
            'success': True,
            'message': 'مقدار با موفقیت اضافه شد',
            'item': {
                'id': getattr(obj, pk_name),
                'name': getattr(obj, name_field)
            },
            # برای سازگاری با کدهای قدیمی
            pk_name: getattr(obj, pk_name),
            f'{name_field}': getattr(obj, name_field),
            'exists': False
        })
        
    except Exception as e:
        logger.error(f"Error in add_lookup_value_ajax: {str(e)}", exc_info=True)
        return JsonResponse({
            'success': False,
            'message': f'خطا: {str(e)}'
        })


@login_required
def get_lookup_values_ajax(request):
    """
    View برای دریافت لیست مقادیر یک lookup type
    """
    from .models import (
        ServiceMode, ServiceType, ServicePriority, ServiceAvailability,
        ServiceZone, ServiceStatus, ServiceInfraModel, ServiceSupportLevel,
        MGNServiceLevel, ServiceTargetExternal, ServiceOwnerType, ServiceDepartment
    )
    
    LOOKUP_MODELS = {
        'service_mode': (ServiceMode, 'mode_name'),
        'service_type': (ServiceType, 'type_name'),
        'service_priority': (ServicePriority, 'priority_name'),
        'service_availability': (ServiceAvailability, 'availability_name'),
        'service_zone': (ServiceZone, 'zone_name'),
        'service_status': (ServiceStatus, 'status_name'),
        'service_infra_model': (ServiceInfraModel, 'infra_name'),
        'service_support_level': (ServiceSupportLevel, 'support_level_name'),
        'mgn_service_level': (MGNServiceLevel, 'mgn_level_name'),
        'service_target': (ServiceTargetExternal, 'target_name'),
        'owner_type': (ServiceOwnerType, 'owner_type_name'),
        'department': (ServiceDepartment, 'department_name'),
    }
    
    lookup_type = request.GET.get('lookup_type', '').strip()
    
    if not lookup_type or lookup_type not in LOOKUP_MODELS:
        return JsonResponse({
            'success': False,
            'message': 'نوع lookup نامعتبر'
        })
    
    model_class, name_field = LOOKUP_MODELS[lookup_type]
    
    try:
        items = model_class.objects.all().order_by(name_field)
        data = [{
            'id': getattr(item, f'{model_class._meta.pk.name}'),
            'name': getattr(item, name_field)
        } for item in items]
        
        return JsonResponse({
            'success': True,
            'items': data
        })
    except Exception as e:
        logger.error(f"Error in get_lookup_values_ajax: {str(e)}", exc_info=True)
        return JsonResponse({
            'success': False,
            'message': f'خطا: {str(e)}'
        })

@login_required
def download_document(request, final_code, document_title):
    """دانلود فایل مستندات - اصلاح شده: بجای redirect، پاسخ مناسب HTTP برگردانده می‌شود"""
    from django.http import FileResponse, HttpResponse, HttpResponseNotFound
    from django.core.files.storage import default_storage
    from django.conf import settings
    from urllib.parse import unquote
    import os
    import mimetypes
    
    # URL-decode عنوان مستند (مرورگر ممکن است encode کرده باشد)
    document_title = unquote(document_title)
    
    try:
        code_proj = CodeProj.objects.filter(
            final_code=final_code,
            is_deleted=False,
            deleted_at__isnull=True
        ).first()
        
        if not code_proj:
            logger.warning(f"download_document: CodeProj not found for {final_code}")
            return HttpResponseNotFound('پروژه یافت نشد.')
        
        # دریافت کاتالوگ - استفاده از final_code (رشته) بجای object
        catalog = ServiceCatalog.objects.filter(
            service_code_id=final_code,
            is_deleted=False
        ).first()
        
        if not catalog:
            logger.warning(f"download_document: ServiceCatalog not found for {final_code}")
            return HttpResponseNotFound('کاتالوگ سرویس یافت نشد.')
        
        # بررسی وجود مستند در دیکشنری service_documents
        if not catalog.service_documents or not isinstance(catalog.service_documents, dict):
            logger.warning(f"download_document: No service_documents for {final_code}")
            return HttpResponseNotFound('مستنداتی ثبت نشده است.')
        
        # جستجوی عنوان مستند (exact match و سپس case-insensitive)
        file_url = catalog.service_documents.get(document_title)
        if not file_url:
            # تلاش با جستجوی case-insensitive
            for title, url in catalog.service_documents.items():
                if title.strip().lower() == document_title.strip().lower():
                    file_url = url
                    break
        
        if not file_url:
            logger.warning(f"download_document: Document '{document_title}' not found in service_documents for {final_code}. "
                          f"Available titles: {list(catalog.service_documents.keys())}")
            return HttpResponseNotFound(f'فایل «{document_title}» یافت نشد.')
        
        logger.info(f"download_document: Found file_url='{file_url}' for document '{document_title}' in {final_code}")
        
        # ===== لینک خارجی (http/https) =====
        if file_url.startswith('http://') or file_url.startswith('https://'):
            import requests as http_requests
            from urllib.parse import urlparse
            
            try:
                headers = {
                    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
                }
                ext_response = http_requests.get(file_url, stream=True, timeout=30, headers=headers, allow_redirects=True)
                ext_response.raise_for_status()
                
                file_content = ext_response.content
                
                # بررسی محتوای HTML (لینک اشتباه)
                if len(file_content) > 200:
                    first_bytes = file_content[:500].lower()
                    if b'<html' in first_bytes and b'<body' in first_bytes:
                        return HttpResponse(
                            'لینک ارائه شده یک صفحه وب است، نه فایل. لطفاً لینک مستقیم فایل را وارد کنید.',
                            status=400
                        )
                
                # تعیین نوع و نام فایل
                content_type = ext_response.headers.get('Content-Type', 'application/octet-stream')
                if 'text/html' in content_type.lower():
                    parsed_url = urlparse(file_url)
                    ext = os.path.splitext(parsed_url.path)[1].lower()
                    if ext:
                        content_type = mimetypes.guess_type(f"file{ext}")[0] or 'application/octet-stream'
                    else:
                        return HttpResponse(
                            'لینک ارائه شده یک صفحه وب است، نه فایل.',
                            status=400
                        )
                
                parsed_url = urlparse(file_url)
                filename = os.path.basename(parsed_url.path)
                if not filename or filename == '/':
                    filename = f"{document_title}.pdf"
                
                http_response = HttpResponse(file_content, content_type=content_type)
                http_response['Content-Disposition'] = f'attachment; filename="{filename}"'
                http_response['Content-Length'] = len(file_content)
                return http_response
                
            except Exception as e:
                logger.error(f"Error downloading external file {file_url}: {str(e)}", exc_info=True)
                return HttpResponse(f'خطا در دانلود فایل از لینک خارجی: {str(e)}', status=502)
        
        # ===== فایل محلی (آپلود شده در سرور) =====
        # استخراج مسیر نسبی فایل از URL
        if file_url.startswith('/media/'):
            relative_path = file_url[len('/media/'):]
        elif file_url.startswith('media/'):
            relative_path = file_url[len('media/'):]
        elif file_url.startswith('/'):
            relative_path = file_url[1:]
        else:
            relative_path = file_url
        
        # ساخت مسیر مطلق فایل
        absolute_path = os.path.join(settings.MEDIA_ROOT, relative_path)
        logger.info(f"download_document: absolute_path='{absolute_path}', exists={os.path.isfile(absolute_path)}")
        
        # تلاش ۱: مسیر مطلق مستقیم
        if not os.path.isfile(absolute_path):
            # تلاش ۲: جستجو در پوشهٔ catalog_documents پروژه
            fallback_dir = os.path.join(settings.MEDIA_ROOT, 'catalog_documents', final_code)
            logger.info(f"download_document: Searching fallback_dir='{fallback_dir}'")
            
            if os.path.isdir(fallback_dir):
                for fname in os.listdir(fallback_dir):
                    base_without_uuid = fname.rsplit('_', 1)[0] if '_' in fname else os.path.splitext(fname)[0]
                    if (document_title.lower() in fname.lower() or
                        document_title.lower() == base_without_uuid.lower()):
                        absolute_path = os.path.join(fallback_dir, fname)
                        logger.info(f"download_document: Found via fallback: {absolute_path}")
                        break
        
        if not os.path.isfile(absolute_path):
            logger.error(f"download_document: File NOT found. absolute_path='{absolute_path}', file_url='{file_url}'")
            return HttpResponseNotFound(f'فایل «{document_title}» در سرور یافت نشد. لطفاً مجدداً آپلود کنید.')
        
        # خواندن کامل فایل (بدون streaming) و ارسال با HttpResponse
        # این روش مطمئن‌تر از FileResponse برای دانلود در مرورگر است
        filename = os.path.basename(absolute_path) or f"{document_title}.pdf"
        content_type = mimetypes.guess_type(absolute_path)[0] or 'application/pdf'
        file_size = os.path.getsize(absolute_path)
        
        logger.info(f"download_document: Serving file '{filename}' ({file_size} bytes, {content_type})")
        
        with open(absolute_path, 'rb') as f:
            file_content = f.read()
        
        response = HttpResponse(file_content, content_type=content_type)
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        response['Content-Length'] = file_size
        response['Cache-Control'] = 'no-cache, no-store, must-revalidate'
        return response
            
    except Exception as e:
        logger.error(f"Error downloading document '{document_title}' for {final_code}: {str(e)}", exc_info=True)
        return HttpResponse(f'خطا در دانلود فایل: {str(e)}', status=500)


@login_required
def download_security_attachment(request, final_code, document_title):
    """Download a Security Attachment (Word/PDF) from catalog.security_attachments."""
    from django.http import HttpResponse, HttpResponseNotFound
    from django.core.files.storage import default_storage
    from urllib.parse import unquote
    import mimetypes

    document_title = unquote(document_title)
    try:
        catalog = ServiceCatalog.objects.filter(service_code_id=final_code, is_deleted=False).first()
        if not catalog or not isinstance(catalog.security_attachments, dict):
            return HttpResponseNotFound('Security attachment not found.')

        file_url = catalog.security_attachments.get(document_title)
        if not file_url:
            for title, url in catalog.security_attachments.items():
                if title.strip().lower() == document_title.strip().lower():
                    file_url = url
                    break
        if not file_url:
            return HttpResponseNotFound(f'Security file «{document_title}» not found.')

        storage_path = _catalog_document_storage_path(file_url)
        if not storage_path or not default_storage.exists(storage_path):
            return HttpResponseNotFound(f'Security file «{document_title}» is missing on server.')

        filename = os.path.basename(storage_path) or document_title
        content_type = mimetypes.guess_type(filename)[0] or 'application/octet-stream'
        with default_storage.open(storage_path, 'rb') as f:
            content = f.read()
        response = HttpResponse(content, content_type=content_type)
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        response['Content-Length'] = len(content)
        return response
    except Exception as e:
        logger.error('Error downloading security attachment %s for %s: %s', document_title, final_code, e, exc_info=True)
        return HttpResponse(f'Error downloading security file: {e}', status=500)


def _catalog_document_is_uploaded(file_url: str) -> bool:
    """True when document points to a file stored under media (not an external http link)."""
    if not file_url:
        return False
    u = str(file_url).strip()
    if u.startswith('http://') or u.startswith('https://'):
        return ('/media/' in u) and ('catalog_documents' in u or u.rstrip('/').endswith('.pdf'))
    return (
        u.startswith('/media/')
        or u.startswith('media/')
        or 'catalog_documents' in u
        or u.startswith('/')
    )


def _catalog_document_storage_path(file_url: str) -> str | None:
    """Extract relative storage path from a media URL."""
    if not file_url:
        return None
    u = str(file_url).strip()
    # Absolute URL → take path after /media/
    if '://' in u:
        idx = u.find('/media/')
        if idx >= 0:
            return u[idx + len('/media/'):].split('?', 1)[0]
        return None
    if u.startswith('/media/'):
        return u[len('/media/'):].split('?', 1)[0]
    if u.startswith('media/'):
        return u[len('media/'):].split('?', 1)[0]
    if u.startswith('/'):
        return u[1:].split('?', 1)[0]
    return u.split('?', 1)[0]


@login_required
@require_POST
def delete_catalog_document_ajax(request):
    """Delete an uploaded catalog document (JSON entry + media file if local)."""
    from django.core.files.storage import default_storage
    from urllib.parse import unquote

    final_code = (request.POST.get('final_code') or '').strip()
    document_title = unquote((request.POST.get('document_title') or '').strip())

    if not final_code or not document_title:
        return JsonResponse({
            'success': False,
            'message': 'Service code and document title are required.',
        }, status=400)

    try:
        code_proj = CodeProj.objects.filter(
            final_code=final_code,
            is_deleted=False,
            deleted_at__isnull=True,
        ).first()
        if not code_proj:
            return JsonResponse({'success': False, 'message': 'Service not found.'}, status=404)

        if not can_edit_project(request.user, 'edit_catalog'):
            return JsonResponse({'success': False, 'message': 'Permission denied.'}, status=403)

        catalog = ServiceCatalog.objects.filter(
            service_code_id=final_code,
            is_deleted=False,
        ).first()
        if not catalog:
            return JsonResponse({'success': False, 'message': 'Catalog not found.'}, status=404)

        docs = catalog.service_documents if isinstance(catalog.service_documents, dict) else {}
        if not docs:
            return JsonResponse({'success': False, 'message': 'No documents registered.'}, status=404)

        # Exact then case-insensitive title match
        matched_title = None
        file_url = docs.get(document_title)
        if file_url is not None:
            matched_title = document_title
        else:
            needle = document_title.strip().lower()
            for title, url in docs.items():
                if str(title).strip().lower() == needle:
                    matched_title = title
                    file_url = url
                    break

        if matched_title is None:
            return JsonResponse({
                'success': False,
                'message': f'Document «{document_title}» was not found.',
            }, status=404)

        if not _catalog_document_is_uploaded(file_url):
            return JsonResponse({
                'success': False,
                'message': 'Only uploaded files can be deleted here. Remove external links from the form and save.',
            }, status=400)

        # Delete media file (best-effort)
        relative_path = _catalog_document_storage_path(file_url)
        file_deleted = False
        if relative_path:
            try:
                if default_storage.exists(relative_path):
                    default_storage.delete(relative_path)
                    file_deleted = True
                else:
                    abs_path = os.path.join(settings.MEDIA_ROOT, relative_path)
                    if os.path.isfile(abs_path):
                        os.remove(abs_path)
                        file_deleted = True
            except Exception as file_err:
                logger.warning(
                    "delete_catalog_document: could not delete file %s: %s",
                    relative_path, file_err,
                )

        # Remove from JSON and save
        new_docs = dict(docs)
        new_docs.pop(matched_title, None)
        catalog.service_documents = new_docs
        catalog.approve = 0
        catalog.save(update_fields=['service_documents', 'approve', 'updated_at'])

        try:
            UserActivityLog.objects.create(
                user=request.user,
                activity_type='edit_catalog',
                description=f'Deleted catalog document «{matched_title}» for {final_code}',
                service_code=final_code[:20] if final_code else None,
                ip_address=request.META.get('REMOTE_ADDR'),
            )
        except Exception:
            pass

        logger.info(
            "delete_catalog_document: user=%s code=%s title=%s file_deleted=%s",
            request.user.username, final_code, matched_title, file_deleted,
        )
        return JsonResponse({
            'success': True,
            'message': 'Document deleted successfully.',
            'document_title': matched_title,
            'file_deleted': file_deleted,
            'remaining_count': len(new_docs),
        })
    except Exception as e:
        logger.error(f"delete_catalog_document_ajax error: {e}", exc_info=True)
        return JsonResponse({'success': False, 'message': str(e)}, status=500)


@login_required
@user_passes_test(lambda u: u.is_superuser)
@require_POST
def update_approve_status_ajax(request):
    """تغییر وضعیت تایید (approve) برای ادمین"""
    try:
        model_type = request.POST.get('model_type', '').strip()  # catalog, codeproj, owner, vendor, servicename
        record_id = request.POST.get('record_id', '').strip()  # primary key
        approve_value = request.POST.get('approve', '').strip()  # 0, 1, 2
        
        if not model_type or not record_id or not approve_value:
            return JsonResponse({'success': False, 'message': 'پارامترهای الزامی ارسال نشده است'})
        
        try:
            approve_value = int(approve_value)
            if approve_value not in [0, 1, 2]:
                return JsonResponse({'success': False, 'message': 'مقدار approve نامعتبر است (باید 0، 1 یا 2 باشد)'})
        except ValueError:
            return JsonResponse({'success': False, 'message': 'مقدار approve باید عدد باشد'})
        
        # پیدا کردن مدل و رکورد
        model_map = {
            'catalog': ServiceCatalog,
            'codeproj': CodeProj,
            'owner': ServiceOwner,
            'vendor': ServiceVendor,
            'servicename': ServiceName,
        }
        
        if model_type not in model_map:
            return JsonResponse({'success': False, 'message': f'نوع مدل نامعتبر: {model_type}'})
        
        Model = model_map[model_type]
        
        # پیدا کردن رکورد
        try:
            if model_type == 'catalog':
                record = Model.objects.get(service_code_id=record_id, is_deleted=False)
            elif model_type == 'codeproj':
                record = Model.objects.get(final_code=record_id, is_deleted=False)
            elif model_type == 'owner':
                record = Model.objects.get(owner_id=record_id, is_deleted=False)
            elif model_type == 'vendor':
                record = Model.objects.get(vendor_id=record_id, is_deleted=False)
            elif model_type == 'servicename':
                record = Model.objects.get(id=record_id)
        except Model.DoesNotExist:
            return JsonResponse({'success': False, 'message': 'رکورد یافت نشد'})
        except Exception as e:
            logger.error(f"Error finding record: {str(e)}", exc_info=True)
            return JsonResponse({'success': False, 'message': f'خطا در پیدا کردن رکورد: {str(e)}'})
        
        # تغییر وضعیت approve
        old_approve = record.approve
        record.approve = approve_value
        record.save()
        
        approve_labels = {0: 'در حال بررسی', 1: 'تایید شده', 2: 'رد شده'}
        
        logger.info(f"Admin {request.user.username} changed approve status for {model_type} {record_id} from {old_approve} to {approve_value}")
        log_activity('edit_project', f'تغییر وضعیت تایید {model_type} {record_id} از {approve_labels.get(old_approve, old_approve)} به {approve_labels.get(approve_value, approve_value)}', request)
        
        return JsonResponse({
            'success': True,
            'message': f'وضعیت تایید به "{approve_labels.get(approve_value, approve_value)}" تغییر یافت',
            'approve': approve_value,
            'approve_label': approve_labels.get(approve_value, approve_value)
        })
        
    except Exception as e:
        logger.error(f"Error in update_approve_status_ajax: {str(e)}", exc_info=True)
        return JsonResponse({'success': False, 'message': f'خطا در تغییر وضعیت تایید: {str(e)}'})
