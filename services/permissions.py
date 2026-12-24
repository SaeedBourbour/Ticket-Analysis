# services/permissions.py
import logging
from functools import wraps
from django.db.models import Q
from django.shortcuts import redirect
from django.contrib import messages
from django.http import JsonResponse
from .models import (
    WorkGroupUser,
    PagePermission,
    FieldPermission,
    WorkGroupServiceListConfig,
    WorkGroupServiceAccessOverride,
    DepartmentNode,
    ServiceOwner,
)

logger = logging.getLogger(__name__)

# سطح سازمانی روی درختواره (۱ بالاترین … ۴ کارشناس)
ORG_LEVEL_BY_ROLE = {
    DepartmentNode.ROLE_CEO: 1,
    DepartmentNode.ROLE_DEPUTY: 2,
    DepartmentNode.ROLE_SENIOR: 3,
    DepartmentNode.ROLE_MANAGER: 4,
    DepartmentNode.ROLE_SENIOR_EXPERT: 4,
    DepartmentNode.ROLE_EXPERT: 4,
}

# بخش‌های صفحه Catalog — FieldPermission روی edit_catalog
CATALOG_SECTION_FIELDS = [
    {'name': 'section_relations', 'label': 'Catalog — Table Relations', 'data_section': 'relations'},
    {'name': 'section_catalog', 'label': 'Catalog — Service Information', 'data_section': 'catalog'},
    {'name': 'section_security', 'label': 'Catalog — Security', 'data_section': 'security'},
    {'name': 'section_documents', 'label': 'Catalog — Documents', 'data_section': 'documents'},
    {'name': 'section_dc_mode', 'label': 'Catalog — Service DataCenter&Mode Info', 'data_section': 'dc-mode'},
    {'name': 'section_owner', 'label': 'Catalog — Service Owner', 'data_section': 'owners'},
    {'name': 'section_vendor', 'label': 'Catalog — Service Vendor', 'data_section': 'vendor'},
    {'name': 'section_tickets', 'label': 'Catalog — Tickets', 'data_section': 'tickets'},
]

# Service Details — Service Map edit (گراف + جدول Components)
# FieldPermission روی edit_catalog؛ پیش‌فرض: فقط مشاهده (can_edit=False)
SERVICE_MAP_PAGE_NAME = 'edit_catalog'
SERVICE_MAP_FIELD_NAME = 'section_service_map'
SERVICE_MAP_IMPORT_FIELD_NAME = 'section_service_map_import'
CATALOG_SECTION_FIELD_NAMES = frozenset(s['name'] for s in CATALOG_SECTION_FIELDS)
CATALOG_SECTION_BY_DATA = {s['data_section']: s['name'] for s in CATALOG_SECTION_FIELDS}

TICKET_ANALYSIS_PAGE_NAME = 'ticket_analysis'
TICKET_ANALYSIS_NEW_PAGE_NAME = 'ticket_analysis_new'

# Pages retired from the product (hard-deny in check_page_permission). Empty = none retired.
RETIRED_PAGE_NAMES = frozenset()

# Canonical catalog for work-group «page visibility» toggles (Navbar + app pages).
# `in_navbar=True` pages appear in the main top navigation for non-staff users.
WORK_GROUP_MANAGEABLE_PAGES = [
    {'name': 'my_projects', 'label': 'Service List (لیست سرویس‌ها)', 'url': 'my_projects', 'in_navbar': True},
    {'name': 'new_service', 'label': 'New Service (ثبت سرویس جدید)', 'url': 'new_service', 'in_navbar': True},
    {'name': 'ticket_analysis', 'label': 'Ticket Analysis', 'url': 'ticket_analysis', 'in_navbar': True},
    {'name': 'ticket_analysis_new', 'label': 'Ticket Analysis New', 'url': 'ticket_analysis_new', 'in_navbar': True},
    {'name': 'todo_list', 'label': 'ICS_PMO', 'url': 'todo_list', 'in_navbar': True},
    {'name': 'executive_dashboard', 'label': 'Dashboard (Executive / CTIO / ISM)', 'url': 'executive_dashboard_hub', 'in_navbar': True},
    {'name': 'service_tree', 'label': 'Service Tree (درختواره سرویس‌ها)', 'url': 'service_tree', 'in_navbar': True},
    {'name': 'user_logs', 'label': 'User Logs', 'url': 'user_logs', 'in_navbar': True},
    {
        'name': 'manage_departments',
        'label': 'Manage Departments — مدیریت/ورود داده گراف سازمانی',
        'url': 'manage_departments',
        'in_navbar': True,
    },
    {'name': 'edit_catalog', 'label': 'ویرایش اطلاعات سرویس', 'url': 'edit_catalog', 'in_navbar': False},
    {'name': 'edit_project', 'label': 'ویرایش پروژه', 'url': 'edit_project', 'in_navbar': False},
    {'name': 'edit_basic_info', 'label': 'ویرایش سرویس کد', 'url': 'edit_basic_info', 'in_navbar': False},
    {'name': 'service_delivery', 'label': 'تحویل سرویس', 'url': 'service_delivery', 'in_navbar': False},
    {'name': 'dashboard', 'label': 'داشبورد پروژه', 'url': 'dashboard', 'in_navbar': False},
    {'name': 'search', 'label': 'جستجو', 'url': 'search', 'in_navbar': False},
    {'name': 'bulk_import', 'label': 'ورود انبوه', 'url': 'bulk_import', 'in_navbar': False},
    {'name': 'user_activity_dashboard', 'label': 'User Activity Dashboard (legacy)', 'url': 'user_activity_dashboard', 'in_navbar': False},
    {'name': 'ticket_analysis_activity', 'label': 'Ticket Analysis Activity', 'url': 'ticket_analysis_activity', 'in_navbar': False},
    {'name': 'service_delivery_activity', 'label': 'Service Delivery Activity', 'url': 'service_delivery_activity', 'in_navbar': False},
    {'name': 'log_work_activity', 'label': 'Log Work Activity', 'url': 'log_work_activity', 'in_navbar': False},
]


def get_work_group_manageable_pages():
    """Copy of page catalog for work-group permission UI."""
    return [dict(p) for p in WORK_GROUP_MANAGEABLE_PAGES]


def _ensure_default_page_visibility(page_name, page_url=None):
    """Grant page visibility once per active work group if no PagePermission row exists."""
    from .models import WorkGroup, PagePermission

    page_url = page_url or page_name
    group_ids = list(
        WorkGroup.objects.filter(is_active=True).values_list('group_id', flat=True)
    )
    if not group_ids:
        return 0
    existing = set(
        PagePermission.objects.filter(
            work_group_id__in=group_ids,
            page_name=page_name,
        ).values_list('work_group_id', flat=True)
    )
    missing = [gid for gid in group_ids if gid not in existing]
    created = 0
    for gid in missing:
        PagePermission.objects.get_or_create(
            work_group_id=gid,
            page_name=page_name,
            defaults={'can_access': True, 'page_url': page_url},
        )
        created += 1
    return created


def ensure_default_my_projects_visibility():
    """
    Service List used to be hard-allowed for every authenticated user.
    Grant my_projects visibility once per active work group so existing users
    keep Service List until an admin explicitly sets «عدم مشاهده».
    """
    return _ensure_default_page_visibility('my_projects', 'my_projects')


def ensure_default_todo_list_visibility():
    """
    Seed Todo List navbar access for active work groups that have no row yet.
    Admins can still hide it later from Work Group page toggles.
    """
    return _ensure_default_page_visibility('todo_list', 'todo_list')


def ensure_default_todo_field_permissions():
    """
    Seed basic Todo field permissions (create/assign/delete/manage_project)
    for active work groups that have none yet — so Todo UI is usable after deploy.
    """
    from .models import WorkGroup, FieldPermission

    # Usable board defaults for members. Project CRUD + PMO / todo_admin
    # stay explicit — grant «todo_admin» (or manage_project) on the Admin work group.
    fields = (
        ('create_task', True, True),
        ('assign_task', True, True),
        ('delete_task', True, True),
        ('manage_types', True, True),
    )
    group_ids = list(
        WorkGroup.objects.filter(is_active=True).values_list('group_id', flat=True)
    )
    if not group_ids:
        return 0
    created = 0
    for gid in group_ids:
        for field_name, can_view, can_edit in fields:
            _, was_created = FieldPermission.objects.get_or_create(
                work_group_id=gid,
                page_name='todo_list',
                field_name=field_name,
                defaults={'can_view': can_view, 'can_edit': can_edit},
            )
            if was_created:
                created += 1
    return created


def ensure_todo_admin_group_permissions():
    """
    For work groups named like TodoList_Admin, ensure todo_admin (+ project/PMO)
    field permissions exist so members get full Todo oversight.
    """
    import re
    from .models import WorkGroup, FieldPermission

    def _is_todo_admin_name(name: str) -> bool:
        n = re.sub(r'[\s\-]+', '_', (name or '').strip().lower())
        return ('todolist' in n or 'todo_list' in n) and 'admin' in n

    admin_fields = (
        ('todo_admin', True, True),
        ('manage_project', True, True),
        ('pmo_review', True, True),
        ('create_task', True, True),
        ('assign_task', True, True),
        ('delete_task', True, True),
        ('manage_types', True, True),
    )
    created = 0
    for wg in WorkGroup.objects.filter(is_active=True).only('group_id', 'group_name'):
        if not _is_todo_admin_name(wg.group_name):
            continue
        for field_name, can_view, can_edit in admin_fields:
            obj, was_created = FieldPermission.objects.get_or_create(
                work_group_id=wg.group_id,
                page_name='todo_list',
                field_name=field_name,
                defaults={'can_view': can_view, 'can_edit': can_edit},
            )
            if was_created:
                created += 1
            elif not (obj.can_view and obj.can_edit):
                obj.can_view = True
                obj.can_edit = True
                obj.save(update_fields=['can_view', 'can_edit'])
    return created


def ensure_todo_defaults():
    """Page + field seeds for Todo List after ops deploy."""
    pages = ensure_default_todo_list_visibility()
    fields = ensure_default_todo_field_permissions()
    admin_fields = ensure_todo_admin_group_permissions()
    return pages, fields + admin_fields


def check_page_permission(user, page_name):
    """
    بررسی دسترسی کاربر به یک صفحه
    
    Args:
        user: کاربر
        page_name: نام صفحه
    
    Returns:
        bool: True اگر کاربر دسترسی دارد، False در غیر این صورت
    """
    try:
        page_name = (page_name or '').strip()
        if not user or not user.is_authenticated:
            return False
        if page_name in RETIRED_PAGE_NAMES:
            return False
        from .user_access_cache import user_can_access_page
        if user_can_access_page(user, page_name):
            return True
        # ISM Admin work-group members can open Ticket Analysis New even without an explicit page row
        if page_name == TICKET_ANALYSIS_NEW_PAGE_NAME:
            from .ticket_analysis_new_pickup import user_in_ism_admin_work_group
            return user_in_ism_admin_work_group(user)
        return False
    except Exception as e:
        logger.warning(f"check_page_permission error for user={getattr(user, 'pk', None)}, page_name={page_name}: {e}")
        return False


EDIT_CATALOG_PAGE = 'edit_catalog'
SDC_CLUSTER_FIELD = 'sdc_cluster'


def can_view_sdc_cluster(user):
    """View Cluster values on Service DataCenter/Mode for anyone with catalog access."""
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if can_manage_sdc_cluster(user):
        return True
    return check_page_permission(user, EDIT_CATALOG_PAGE)


def can_manage_sdc_cluster(user):
    """
    Edit Cluster on Service DataCenter/Mode (edit_catalog / catalog).
    Default deny. Only explicit FieldPermission.can_edit on edit_catalog.sdc_cluster
    (or superuser). Staff alone is NOT enough — grant via work-group permissions.
    """
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if getattr(user, 'is_superuser', False):
        return True
    if not check_page_permission(user, EDIT_CATALOG_PAGE):
        return False
    user_groups = WorkGroupUser.objects.filter(
        user=user,
        work_group__is_active=True,
    ).select_related('work_group')
    for group_user in user_groups:
        field_permission = FieldPermission.objects.filter(
            work_group=group_user.work_group,
            page_name=EDIT_CATALOG_PAGE,
            field_name=SDC_CLUSTER_FIELD,
            can_edit=True,
        ).first()
        if field_permission:
            return True
    return False


# ترتیب اولویت برای یافتن اولین صفحه‌ای که کاربر به آن دسترسی دارد (بعد از لاگین یا وقتی به داشبورد دسترسی ندارد)
FIRST_ALLOWED_PAGE_ORDER = [
    'my_projects',
    'new_service',
    'ticket_analysis_new',
    'ticket_analysis',
    'executive_dashboard',
    'user_activity_dashboard',
    'ticket_analysis_activity',
    'service_delivery_activity',
    'log_work_activity',
    'user_logs',
    'todo_list',
    'service_tree',
    'service_delivery',
    'edit_catalog',
    'edit_project',
    'edit_basic_info',
    'dashboard',
    'search',
    'bulk_import',
    'manage_departments',
]

TICKET_ANALYSIS_NEW_FIELD_ADMIN = 'admin_role'
TICKET_ANALYSIS_NEW_FIELD_ASSIGN = 'assign_all_tickets'
TICKET_ANALYSIS_NEW_FIELD_SFTP_VIEW_BUILDER = 'sftp_view_builder'
TICKET_ANALYSIS_FIELD_COMBO_ADD = 'combo_add_option'
TICKET_ANALYSIS_FIELD_ACTIVITY_VIEW_USERS = 'activity_view_all_users'
TICKET_ANALYSIS_FIELD_TAGGING_ADMIN = 'tagging_system_admin'
TICKET_ANALYSIS_FIELD_ENGAGEMENT_FAB = 'engagement_fab'


def can_use_ticket_analysis_engagement_fab(user):
    """
    Show the Ticket Analysis engagement FAB only to superusers or users whose
    active work group has explicitly been granted the feature.

    Unlike other admin-style permissions, staff status alone is not enough.
    Configuration remains restricted to superusers by the work-group views.
    """
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if getattr(user, 'is_superuser', False):
        return True
    if not check_page_permission(user, TICKET_ANALYSIS_PAGE_NAME):
        return False
    from .user_access_cache import user_has_field_permission
    return user_has_field_permission(
        user, TICKET_ANALYSIS_PAGE_NAME, TICKET_ANALYSIS_FIELD_ENGAGEMENT_FAB,
    )


def can_manage_ticket_analysis_combo_options(user):
    """
    Admin-style permission: add new values to Ticket Analysis ComboBox lists (+).
    Default deny unless explicitly granted via FieldPermission.can_edit.
    """
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if getattr(user, 'is_superuser', False) or getattr(user, 'is_staff', False):
        return True
    if not check_page_permission(user, TICKET_ANALYSIS_PAGE_NAME):
        return False
    from .user_access_cache import user_has_field_permission
    return user_has_field_permission(
        user, TICKET_ANALYSIS_PAGE_NAME, TICKET_ANALYSIS_FIELD_COMBO_ADD, need_edit=True,
    )


def can_manage_ticket_analysis_tagging_system(user):
    """
    Admin-style permission for Tagging System: manage tag options and edit tag rows.
    Default deny unless explicitly granted via FieldPermission.can_edit.
    """
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if getattr(user, 'is_superuser', False) or getattr(user, 'is_staff', False):
        return True
    if is_ticket_analysis_new_admin(user):
        return True
    if not check_page_permission(user, TICKET_ANALYSIS_NEW_PAGE_NAME):
        return False
    from .user_access_cache import user_has_field_permission
    return user_has_field_permission(
        user, TICKET_ANALYSIS_PAGE_NAME, TICKET_ANALYSIS_FIELD_TAGGING_ADMIN, need_edit=True,
    )


def is_ticket_analysis_new_admin(user):
    """Admin role for Ticket Analysis New — ISM_Admin work group or admin_role field."""
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if getattr(user, 'is_superuser', False) or getattr(user, 'is_staff', False):
        return True
    from .ticket_analysis_new_pickup import user_in_ism_admin_work_group
    if user_in_ism_admin_work_group(user):
        return True
    if not check_page_permission(user, TICKET_ANALYSIS_NEW_PAGE_NAME):
        return False
    from .user_access_cache import user_has_field_permission
    return user_has_field_permission(
        user,
        TICKET_ANALYSIS_NEW_PAGE_NAME,
        TICKET_ANALYSIS_NEW_FIELD_ADMIN,
        need_edit=True,
    )


def can_assign_all_tickets(user):
    """
    Assign All Tickets queue items to ISM users.

    Does not require Django staff/superuser or TAN admin_role. Grant via
    FieldPermission.can_edit on ticket_analysis_new.assign_all_tickets
    (e.g. Ticket Analysis_User work group). TAN admins always can assign.
    """
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if is_ticket_analysis_new_admin(user):
        return True
    if not check_page_permission(user, TICKET_ANALYSIS_NEW_PAGE_NAME):
        return False
    from .user_access_cache import user_has_field_permission
    return user_has_field_permission(
        user,
        TICKET_ANALYSIS_NEW_PAGE_NAME,
        TICKET_ANALYSIS_NEW_FIELD_ASSIGN,
        need_edit=True,
    )


def can_manage_tan_sftp_data_views(user):
    """
    SFTP data-view / join wizard — staff/superuser by default; others need explicit
    FieldPermission.can_edit on ticket_analysis_new.sftp_view_builder.
    """
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if getattr(user, 'is_superuser', False) or getattr(user, 'is_staff', False):
        return True
    if not check_page_permission(user, TICKET_ANALYSIS_NEW_PAGE_NAME):
        return False
    from .user_access_cache import user_has_field_permission
    return user_has_field_permission(
        user,
        TICKET_ANALYSIS_NEW_PAGE_NAME,
        TICKET_ANALYSIS_NEW_FIELD_SFTP_VIEW_BUILDER,
        need_edit=True,
    )


def can_view_ticket_analysis_activity_users(user):
    """
    View My Activity user list and inspect any user's ticket engagement (admin-style).
    Granted via FieldPermission.can_edit on ticket_analysis.activity_view_all_users.
    """
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if getattr(user, 'is_superuser', False) or getattr(user, 'is_staff', False):
        return True
    if not check_page_permission(user, TICKET_ANALYSIS_PAGE_NAME):
        return False
    from .user_access_cache import user_has_field_permission
    return user_has_field_permission(
        user, TICKET_ANALYSIS_PAGE_NAME, TICKET_ANALYSIS_FIELD_ACTIVITY_VIEW_USERS, need_edit=True,
    )


def get_first_allowed_page_name(user):
    """
    اولین صفحه‌ای که کاربر به آن دسترسی دارد را برمی‌گرداند.
    برای ریدایرکت بعد از لاگین یا وقتی کاربر به داشبورد دسترسی ندارد.
    اگر کاربر به هیچ صفحه‌ای دسترسی نداشته باشد None برمی‌گرداند (جلوگیری از ریدایرکت بی‌پایان).
    """
    if not user or not user.is_authenticated:
        return 'my_projects'
    if user.is_superuser or user.is_staff:
        return 'my_projects'
    # One batched permission load, then intersect with preferred order.
    try:
        from .user_access_cache import load_user_access
        access = load_user_access(user)
        if access.get('all_pages'):
            return 'my_projects'
        allowed = access.get('page_names') or set()
        for page_name in FIRST_ALLOWED_PAGE_ORDER:
            if page_name in allowed:
                return page_name
        return None
    except Exception:
        for page_name in FIRST_ALLOWED_PAGE_ORDER:
            if check_page_permission(user, page_name):
                return page_name
        return None


def check_field_permission(user, page_name, field_name, permission_type='view'):
    """
    بررسی دسترسی کاربر به یک فیلد
    
    Args:
        user: کاربر
        page_name: نام صفحه
        field_name: نام فیلد
        permission_type: نوع دسترسی ('view' یا 'edit')
    
    Returns:
        bool: True اگر کاربر دسترسی دارد، False در غیر این صورت
    """
    # اگر کاربر superuser یا staff است، دسترسی کامل دارد
    if user.is_superuser or user.is_staff:
        return True
    
    # ابتدا باید دسترسی به صفحه را داشته باشد
    if not check_page_permission(user, page_name):
        return False
    
    # بررسی دسترسی فیلد
    user_groups = WorkGroupUser.objects.filter(user=user).select_related('work_group')
    
    for group_user in user_groups:
        field_permission = FieldPermission.objects.filter(
            work_group=group_user.work_group,
            page_name=page_name,
            field_name=field_name
        ).first()
        
        if field_permission:
            if permission_type == 'view':
                return field_permission.can_view
            elif permission_type == 'edit':
                return field_permission.can_edit
    
    # اگر دسترسی فیلد تعریف نشده باشد، دسترسی به صفحه کافی است
    return True


TREE_ACTION_FIELDS = (
    'edit_primary', 'delete_primary',
    'edit_sub', 'delete_sub',
    'edit_micro', 'delete_micro',
)

MY_PROJECTS_PAGE = 'my_projects'
MY_PROJECTS_FIELD_EXPORT_EXCEL = 'export_excel'
MY_PROJECTS_FIELD_RESOURCE_VERIFY = 'resource_info_verify'


def can_export_service_list_excel(user) -> bool:
    """
    Service List Excel export — default deny.
    Granted only when manage-work-groups enables my_projects.export_excel (can_edit).
    Superuser/staff always allowed.
    """
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if getattr(user, 'is_superuser', False) or getattr(user, 'is_staff', False):
        return True
    if not check_page_permission(user, MY_PROJECTS_PAGE):
        return False
    user_groups = WorkGroupUser.objects.filter(
        user=user,
        work_group__is_active=True,
    ).select_related('work_group')
    for group_user in user_groups:
        fp = FieldPermission.objects.filter(
            work_group=group_user.work_group,
            page_name=MY_PROJECTS_PAGE,
            field_name=MY_PROJECTS_FIELD_EXPORT_EXCEL,
            can_edit=True,
        ).first()
        if fp:
            return True
    return False


def can_verify_service_resources(user) -> bool:
    """
    Verify displayed Resource Info rows (Virtual Machines / Physical Machines / Rack).
    Default deny. Granted only when manage-work-groups enables
    my_projects.resource_info_verify (can_edit).
    Superuser/staff always allowed.
    """
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if getattr(user, 'is_superuser', False) or getattr(user, 'is_staff', False):
        return True
    if not check_page_permission(user, MY_PROJECTS_PAGE):
        return False
    user_groups = WorkGroupUser.objects.filter(
        user=user,
        work_group__is_active=True,
    ).select_related('work_group')
    for group_user in user_groups:
        if FieldPermission.objects.filter(
            work_group=group_user.work_group,
            page_name=MY_PROJECTS_PAGE,
            field_name=MY_PROJECTS_FIELD_RESOURCE_VERIFY,
            can_edit=True,
        ).exists():
            return True
    return False


def can_tree_action(user, field_name):
    """Edit/Delete on Primary, Sub, Micro. Superuser/staff always allowed.
    Other users need can_edit on this field for new_service or service_tree.
    Missing field permission = denied.
    """
    if not user or not user.is_authenticated:
        return False
    if getattr(user, 'is_superuser', False) or getattr(user, 'is_staff', False):
        return True
    if field_name not in TREE_ACTION_FIELDS:
        return False
    user_groups = WorkGroupUser.objects.filter(
        user=user,
        work_group__is_active=True,
    ).select_related('work_group')
    for group_user in user_groups:
        for page_name in ('new_service', 'service_tree'):
            if not PagePermission.objects.filter(
                work_group=group_user.work_group,
                page_name=page_name,
                can_access=True,
            ).exists():
                continue
            fp = FieldPermission.objects.filter(
                work_group=group_user.work_group,
                page_name=page_name,
                field_name=field_name,
                can_edit=True,
            ).first()
            if fp:
                return True
    return False


def require_page_permission(page_name):
    """
    Decorator برای بررسی دسترسی به صفحه
    
    Usage:
        @require_page_permission('edit_catalog')
        def my_view(request):
            ...
    """
    def decorator(view_func):
        @wraps(view_func)
        def wrapper(request, *args, **kwargs):
            if not request.user.is_authenticated:
                messages.error(request, 'برای دسترسی به این صفحه باید وارد شوید')
                return redirect('login')
            
            if not check_page_permission(request.user, page_name):
                messages.error(request, 'شما دسترسی به این صفحه را ندارید')
                return redirect('my_projects')
            
            return view_func(request, *args, **kwargs)
        return wrapper
    return decorator


def require_any_page_permission(*page_names):
    """Decorator — user needs access to at least one listed page."""
    pages = [p for p in page_names if p]

    def decorator(view_func):
        @wraps(view_func)
        def wrapper(request, *args, **kwargs):
            if not request.user.is_authenticated:
                messages.error(request, 'برای دسترسی به این صفحه باید وارد شوید')
                return redirect('login')
            if not any(check_page_permission(request.user, page) for page in pages):
                messages.error(request, 'شما دسترسی به این صفحه را ندارید')
                return redirect('my_projects')
            return view_func(request, *args, **kwargs)
        return wrapper
    return decorator


def get_user_accessible_fields(user, page_name):
    """
    دریافت لیست فیلدهای قابل دسترسی کاربر در یک صفحه
    
    Returns:
        dict: دیکشنری با کلید field_name و مقدار dict شامل can_view و can_edit
    """
    accessible_fields = {}
    
    # اگر کاربر superuser یا staff است، همه فیلدها قابل دسترسی هستند
    if user.is_superuser or user.is_staff:
        return {}  # خالی یعنی همه فیلدها قابل دسترسی
    
    # بررسی دسترسی از طریق گروه‌های کاری
    user_groups = WorkGroupUser.objects.filter(user=user).select_related('work_group')
    
    for group_user in user_groups:
        field_permissions = FieldPermission.objects.filter(
            work_group=group_user.work_group,
            page_name=page_name
        )
        
        for field_perm in field_permissions:
            if field_perm.field_name not in accessible_fields:
                accessible_fields[field_perm.field_name] = {
                    'can_view': False,
                    'can_edit': False
                }
            
            # اگر در هر گروه دسترسی داشته باشد، فعال می‌شود
            if field_perm.can_view:
                accessible_fields[field_perm.field_name]['can_view'] = True
            if field_perm.can_edit:
                accessible_fields[field_perm.field_name]['can_edit'] = True
    
    return accessible_fields


def can_edit_project(user, page_name='edit_project'):
    """
    بررسی دسترسی کاربر به ویرایش پروژه

    Args:
        user: کاربر
        page_name: نام صفحه ویرایش (edit_project, edit_basic_info, edit_catalog, edit_owner)

    Returns:
        bool: True اگر کاربر دسترسی ویرایش دارد، False در غیر این صورت
    """
    # اگر کاربر superuser یا staff است، دسترسی کامل دارد
    if user.is_superuser or user.is_staff:
        return True

    # بررسی دسترسی از طریق گروه‌های کاری
    return check_page_permission(user, page_name)


def department_node_org_level(node):
    """سطح سازمانی گره: ۱ (بالاترین) … ۴. اولویت با role، وگرنه depth+1."""
    if not node:
        return 4
    role = (getattr(node, 'role', None) or '').strip()
    if role in ORG_LEVEL_BY_ROLE:
        return ORG_LEVEL_BY_ROLE[role]
    try:
        depth = node.depth_level()
    except Exception:
        depth = 3
    return min(4, max(1, int(depth) + 1))


def get_user_department_nodes(user):
    """گره‌های درختواره که این کاربر مسئول/شخص آن‌هاست."""
    if not user or not getattr(user, 'is_authenticated', False):
        return []
    username = (getattr(user, 'username', None) or '').strip()
    q = Q(manager=user)
    if username:
        q |= Q(person_username__iexact=username)
    return list(DepartmentNode.objects.filter(q).distinct())


def _collect_descendant_ids(root_ids):
    """شناسه ریشه + همه نوادگان (BFS)."""
    if not root_ids:
        return set()
    result = set(int(i) for i in root_ids)
    frontier = list(result)
    while frontier:
        children = list(
            DepartmentNode.objects.filter(parent_id__in=frontier).values_list('id', flat=True)
        )
        frontier = [cid for cid in children if cid not in result]
        result.update(frontier)
    return result


def _scope_node_ids_for_level(node, effective_level):
    """
    گره‌هایی که سرویس‌هایشان برای این سطح قابل مشاهده است.
    سطح ۴: فقط خود گره
    سطح ۳ و بالاتر: خود + کل زیرمجموعه
    اگر سطح ارتقا یافته باشد، از جد هم‌سطح/بالاتر به‌عنوان ریشه دامنه استفاده می‌شود.
    """
    if not node:
        return set()
    effective_level = max(1, min(4, int(effective_level or 4)))
    scope_root = node
    if effective_level < department_node_org_level(node):
        current = node.parent
        while current is not None:
            lvl = department_node_org_level(current)
            if lvl <= effective_level:
                scope_root = current
                if lvl == effective_level:
                    break
            current = current.parent
    if effective_level >= 4:
        return {scope_root.id}
    return _collect_descendant_ids([scope_root.id])


def service_codes_for_department_nodes(node_ids):
    """final_code / service_codeهای متصل به گره‌ها از طریق ServiceOwner."""
    if not node_ids:
        return set()
    codes = ServiceOwner.objects.filter(
        is_deleted=False,
        department_node_id__in=list(node_ids),
    ).exclude(service_code__isnull=True).exclude(service_code='').values_list(
        'service_code', flat=True
    )
    return {str(c).strip() for c in codes if c and str(c).strip()}


def _tree_service_codes_for_user(user, effective_level=None):
    """کد سرویس‌های قابل مشاهده بر اساس درختواره برای کاربر."""
    nodes = get_user_department_nodes(user)
    if not nodes:
        return set()
    node_ids = set()
    for node in nodes:
        level = effective_level if effective_level is not None else department_node_org_level(node)
        node_ids |= _scope_node_ids_for_level(node, level)
    return service_codes_for_department_nodes(node_ids)


def _apply_access_override(user, override, base_codes):
    """
    اعمال استثنای عضو گروه روی مجموعه کدها.
    Returns:
        None → مشاهده همه
        set → کدهای محدود
    """
    if not override:
        return base_codes
    mode = (override.override_mode or '').strip()
    if mode == WorkGroupServiceAccessOverride.OVERRIDE_VIEW_ALL:
        return None
    if mode == WorkGroupServiceAccessOverride.OVERRIDE_ELEVATE_LEVEL:
        elev = override.elevated_org_level or 2
        return _tree_service_codes_for_user(user, effective_level=int(elev))
    if mode == WorkGroupServiceAccessOverride.OVERRIDE_SPECIAL:
        return {str(c).strip() for c in (override.allowed_service_codes or []) if c and str(c).strip()}
    if mode == WorkGroupServiceAccessOverride.OVERRIDE_EXTRA_SUBTREE:
        extra_ids = []
        for raw in (override.extra_node_ids or []):
            try:
                extra_ids.append(int(raw))
            except (TypeError, ValueError):
                continue
        extra_codes = service_codes_for_department_nodes(_collect_descendant_ids(extra_ids))
        merged = set(base_codes or set())
        merged |= extra_codes
        return merged
    return base_codes


def get_user_service_list_filter(user):
    """
    برای صفحه لیست سرویس‌ها (my_projects): تعیین می‌کند کاربر همه سرویس‌ها را ببیند یا فقط لیست مشخص.

    Returns:
        None: نمایش همه سرویس‌ها (برای superuser/staff یا اگر هیچ گروهی محدودیت نداشته باشد)
        set of str: فقط این final_codeها قابل نمایش
    """
    if not user or not getattr(user, 'is_authenticated', False):
        return set()
    if user.is_superuser or user.is_staff:
        return None

    user_groups = WorkGroupUser.objects.filter(
        user=user, work_group__is_active=True
    ).select_related('work_group')
    has_my_projects = False
    view_all_any = False
    allowed_set = set()

    overrides_by_wg = {
        o.work_group_id: o
        for o in WorkGroupServiceAccessOverride.objects.filter(user=user)
    }

    for group_user in user_groups:
        wg = group_user.work_group
        if not PagePermission.objects.filter(
            work_group=wg, page_name='my_projects', can_access=True
        ).exists():
            continue
        has_my_projects = True
        try:
            config = WorkGroupServiceListConfig.objects.filter(work_group=wg).first()
        except Exception:
            config = None

        override = overrides_by_wg.get(wg.group_id)
        # استثنای «مشاهده همه» حتی بدون config
        if override and override.override_mode == WorkGroupServiceAccessOverride.OVERRIDE_VIEW_ALL:
            view_all_any = True
            break

        if not config:
            # بدون ردیف تنظیمات = رفتار قدیمی (همه) تا ادمین صریحاً tree/selective بگذارد
            mode = WorkGroupServiceListConfig.SCOPE_ALL
        else:
            mode = config.resolved_scope_mode()

        if mode == WorkGroupServiceListConfig.SCOPE_ALL:
            view_all_any = True
            break

        if mode == WorkGroupServiceListConfig.SCOPE_SELECTIVE:
            group_codes = {
                str(c).strip() for c in (config.allowed_service_codes or []) if c and str(c).strip()
            }
        else:
            # tree
            group_codes = _tree_service_codes_for_user(user)

        group_codes = _apply_access_override(user, override, group_codes)
        if group_codes is None:
            view_all_any = True
            break
        allowed_set |= set(group_codes)

    if not has_my_projects:
        # بدون grant صفحه — هیچ سرویسی از مسیر ACL لیست
        return set()
    if view_all_any:
        return None
    return allowed_set


def user_can_view_service(user, final_code):
    """آیا کاربر این سرویس را در Service List / Detail می‌بیند؟"""
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if user.is_superuser or user.is_staff:
        return True
    code = str(final_code or '').strip()
    if not code:
        return False
    allowed = get_user_service_list_filter(user)
    if allowed is None:
        return True
    if code in allowed:
        return True
    # تطبیق پیشوند ۹ رقمی رایج
    code9 = code[:9] if len(code) >= 9 else code
    return any(
        str(a) == code or str(a) == code9 or str(a)[:9] == code9
        for a in allowed
    )


def get_catalog_section_permissions(user):
    """
    دسترسی مشاهده/ویرایش بخش‌های Catalog.
    Returns dict: field_name → {'can_view': bool, 'can_edit': bool}
    """
    result = {
        s['name']: {'can_view': False, 'can_edit': False}
        for s in CATALOG_SECTION_FIELDS
    }
    if not user or not getattr(user, 'is_authenticated', False):
        return result
    if user.is_superuser or user.is_staff:
        return {k: {'can_view': True, 'can_edit': True} for k in result}

    if not check_page_permission(user, EDIT_CATALOG_PAGE):
        return result

    user_groups = WorkGroupUser.objects.filter(
        user=user, work_group__is_active=True
    ).select_related('work_group')
    any_section_row = False
    configured_sections = set()
    for group_user in user_groups:
        rows = FieldPermission.objects.filter(
            work_group=group_user.work_group,
            page_name=EDIT_CATALOG_PAGE,
            field_name__in=CATALOG_SECTION_FIELD_NAMES,
        )
        for fp in rows:
            any_section_row = True
            configured_sections.add(fp.field_name)
            if fp.field_name not in result:
                continue
            if fp.can_view:
                result[fp.field_name]['can_view'] = True
            if fp.can_edit:
                result[fp.field_name]['can_edit'] = True

    if not any_section_row:
        # سازگاری عقب‌رو: اگر هنوز ردیف بخش تعریف نشده، مشاهده همه بخش‌ها با صفحه catalog
        for key in result:
            result[key]['can_view'] = True
            result[key]['can_edit'] = True
    else:
        # بخش‌های جدید بدون FieldPermission → تا زمان تنظیم ادمین، قابل مشاهده/ویرایش
        for key in result:
            if key not in configured_sections:
                result[key]['can_view'] = True
                result[key]['can_edit'] = True
    return result


def can_view_catalog_section(user, section_field_or_data):
    perms = get_catalog_section_permissions(user)
    key = CATALOG_SECTION_BY_DATA.get(section_field_or_data, section_field_or_data)
    return bool(perms.get(key, {}).get('can_view'))


def can_edit_catalog_section(user, section_field_or_data):
    perms = get_catalog_section_permissions(user)
    key = CATALOG_SECTION_BY_DATA.get(section_field_or_data, section_field_or_data)
    return bool(perms.get(key, {}).get('can_edit'))


def _work_group_can_edit_field(user, field_name: str) -> bool:
    user_groups = WorkGroupUser.objects.filter(
        user=user, work_group__is_active=True
    ).select_related('work_group')
    for group_user in user_groups:
        if FieldPermission.objects.filter(
            work_group=group_user.work_group,
            page_name=SERVICE_MAP_PAGE_NAME,
            field_name=field_name,
            can_edit=True,
        ).exists():
            return True
    return False


def can_edit_service_map(user):
    """
    ویرایش Service Map (Rename / Redesign / DrillDown / Components table).
    فقط با FieldPermission.can_edit روی section_service_map در manage-work-groups.
    پیش‌فرض: False (مشاهده برای همهٔ دارندگان دسترسی سرویس).
    """
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if getattr(user, 'is_superuser', False) or getattr(user, 'is_staff', False):
        return True
    return _work_group_can_edit_field(user, SERVICE_MAP_FIELD_NAME)


def can_import_service_map_design(user):
    """
    افزودن Design یک سرویس دیگر به Service Map سرویس جاری.
    فقط با FieldPermission.can_edit روی section_service_map_import.
    پیش‌فرض: False.
    """
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if getattr(user, 'is_superuser', False) or getattr(user, 'is_staff', False):
        return True
    return _work_group_can_edit_field(user, SERVICE_MAP_IMPORT_FIELD_NAME)


def user_can_open_edit_catalog(user, final_code=None):
    """دسترسی ورود به Catalog برای سرویس: صفحه edit_catalog + قابل‌مشاهده بودن سرویس."""
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if getattr(user, 'is_superuser', False) or getattr(user, 'is_staff', False):
        return True
    if not check_page_permission(user, EDIT_CATALOG_PAGE):
        return False
    if final_code is not None and not user_can_view_service(user, final_code):
        return False
    perms = get_catalog_section_permissions(user)
    return any(p.get('can_view') for p in perms.values())
