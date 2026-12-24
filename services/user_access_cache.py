"""Request-scoped batched permission lookups (avoids repeated WorkGroupUser queries)."""
from __future__ import annotations

from .models import FieldPermission, PagePermission, WorkGroupUser

_ACCESS_ATTR = '_wf_access_cache'


def _empty_access():
    return {
        'all_pages': False,
        'page_names': set(),
        'group_ids': [],
        'field_perms': {},
    }


def load_user_access(user):
    """Load page + field permissions for user once per request."""
    if not user or not getattr(user, 'is_authenticated', False):
        return _empty_access()

    cached = getattr(user, _ACCESS_ATTR, None)
    if cached is not None:
        return cached

    if getattr(user, 'is_superuser', False) or getattr(user, 'is_staff', False):
        cached = {
            'all_pages': True,
            'page_names': set(),
            'group_ids': [],
            'field_perms': {},
        }
        setattr(user, _ACCESS_ATTR, cached)
        return cached

    group_ids = list(
        WorkGroupUser.objects.filter(
            user=user,
            work_group__is_active=True,
        ).values_list('work_group_id', flat=True)
    )

    page_names = set()
    field_perms = {}
    if group_ids:
        page_names = set(
            PagePermission.objects.filter(
                work_group_id__in=group_ids,
                can_access=True,
            ).values_list('page_name', flat=True)
        )
        for row in FieldPermission.objects.filter(
            work_group_id__in=group_ids,
        ).values('page_name', 'field_name', 'can_view', 'can_edit'):
            key = (row['page_name'], row['field_name'])
            existing = field_perms.get(key)
            if existing:
                existing['can_view'] = existing['can_view'] or row['can_view']
                existing['can_edit'] = existing['can_edit'] or row['can_edit']
            else:
                field_perms[key] = {
                    'can_view': row['can_view'],
                    'can_edit': row['can_edit'],
                }

    cached = {
        'all_pages': False,
        'page_names': page_names,
        'group_ids': group_ids,
        'field_perms': field_perms,
    }
    setattr(user, _ACCESS_ATTR, cached)
    return cached


def user_can_access_page(user, page_name) -> bool:
    page_name = (page_name or '').strip()
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    access = load_user_access(user)
    if access['all_pages']:
        return True
    return page_name in access['page_names']


def user_has_field_permission(user, page_name, field_name, *, need_edit=False) -> bool:
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    access = load_user_access(user)
    if access['all_pages']:
        return True
    row = access['field_perms'].get(((page_name or '').strip(), (field_name or '').strip()))
    if not row:
        return False
    if need_edit:
        return bool(row['can_edit'])
    return bool(row['can_view'] or row['can_edit'])
