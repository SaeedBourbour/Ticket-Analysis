from django import template
from django.contrib.auth.models import User
from django.utils.html import format_html

from ..models import ServiceName
from ..permissions import check_page_permission, check_field_permission

register = template.Library()

@register.filter
def get_item(dictionary, key):
    """فیلتر برای دسترسی به dictionary با کلید"""
    if dictionary is None:
        return None
    # اگر dictionary یک dict است
    if isinstance(dictionary, dict):
        return dictionary.get(key)
    # اگر dictionary یک object است که می‌تواند attribute داشته باشد
    if hasattr(dictionary, 'get'):
        return dictionary.get(key)
    # اگر dictionary یک object است، سعی کن attribute را بگیر
    if hasattr(dictionary, str(key)):
        return getattr(dictionary, str(key), None)
    # در غیر این صورت None برگرد
    return None

@register.filter
def get_service_name(code_proj):
    """دریافت service_name برای یک CodeProj (پشتیبانی از dict و object)"""
    if not code_proj:
        return ""
    
    # بررسی اینکه آیا dictionary است یا object
    is_dict = isinstance(code_proj, dict)

    # Prefer values already prepared by the view (avoids N+1 queries on list pages)
    if not is_dict:
        cached = getattr(code_proj, 'display_service_name', None)
        if cached:
            return cached
        sn_objs = getattr(code_proj, 'service_name_objects', None) or []
        if sn_objs:
            name = (getattr(sn_objs[0], 'service_name', None) or '').strip()
            if name:
                return name
    elif isinstance(code_proj, dict) and code_proj.get('display_service_name'):
        return code_proj.get('display_service_name')
    
    try:
        # دریافت final_code
        final_code = None
        if is_dict:
            final_code = code_proj.get('final_code')
        else:
            final_code = getattr(code_proj, 'final_code', None) if hasattr(code_proj, 'final_code') else None
        
        # اگر final_code وجود دارد، تلاش برای دریافت از جدول ServiceName
        if final_code:
            service_name_obj = ServiceName.objects.filter(code_project=final_code).first()
            if service_name_obj and service_name_obj.service_name:
                return service_name_obj.service_name
    except Exception:
        pass
    
    # اگر ServiceName وجود ندارد، از subservice و microservice استفاده کن
    try:
        subservice = None
        microservice = None
        
        if is_dict:
            subservice = code_proj.get('subservice')
            microservice = code_proj.get('microservice')
        else:
            subservice = getattr(code_proj, 'subservice', None) if hasattr(code_proj, 'subservice') else None
            microservice = getattr(code_proj, 'microservice', None) if hasattr(code_proj, 'microservice') else None
        
        if subservice:
            subservice_name = None
            if hasattr(subservice, 'subservice_name'):
                subservice_name = subservice.subservice_name
            elif isinstance(subservice, dict):
                subservice_name = subservice.get('subservice_name')
            else:
                subservice_name = str(subservice)
            
            microservice_name = None
            if microservice:
                if hasattr(microservice, 'microservice_name'):
                    microservice_name = microservice.microservice_name
                elif isinstance(microservice, dict):
                    microservice_name = microservice.get('microservice_name')
                else:
                    microservice_name = str(microservice)
            
            # منطق تولید service_name
            if not microservice_name:
                return subservice_name
            elif microservice_name == subservice_name:
                return subservice_name
            else:
                return f"{subservice_name} {microservice_name}"
    except Exception:
        pass
    
    return ""


def _get_service_name_obj(code_proj):
    """Helper: resolve ServiceName row for a CodeProj / dict."""
    if not code_proj:
        return None
    is_dict = isinstance(code_proj, dict)
    final_code = code_proj.get('final_code') if is_dict else getattr(code_proj, 'final_code', None)
    if not final_code:
        return None
    sn = ServiceName.objects.filter(code_project=final_code).first()
    if sn:
        return sn
    code9 = final_code[:9] if len(str(final_code)) >= 9 else final_code
    if code9 != final_code:
        return ServiceName.objects.filter(code_project=code9).first()
    return None


@register.filter
def get_sdm_service_name(code_proj):
    """SDM ServiceName برای نمایش در لیست سرویس‌ها."""
    # Prefer preloaded attribute from my_projects_view
    if code_proj is not None and not isinstance(code_proj, dict):
        pre = getattr(code_proj, 'sdm_service_name', None)
        if pre is not None and str(pre).strip() != '':
            return str(pre).strip()
        # Empty string explicitly set means no value
        if pre == '':
            return ''
    try:
        sn = _get_service_name_obj(code_proj)
        if sn and sn.sdm_service_name:
            return sn.sdm_service_name.strip()
    except Exception:
        pass
    return ""


@register.filter
def friendly_resource_label(value):
    """Display-only: hide IRM branding from titles/labels."""
    from ..magicdata_constants import friendly_resource_label as _friendly
    return _friendly(value)


@register.filter
def get_irm_service_name(code_proj):
    """Resource ServiceName برای نمایش در لیست سرویس‌ها."""
    if code_proj is not None and not isinstance(code_proj, dict):
        pre = getattr(code_proj, 'irm_service_name', None)
        if pre is not None and str(pre).strip() != '':
            return str(pre).strip()
        if pre == '':
            return ''
    try:
        sn = _get_service_name_obj(code_proj)
        if sn and sn.irm_service_name:
            return sn.irm_service_name.strip()
    except Exception:
        pass
    return ""


@register.simple_tag
def generate_service_name_from_objects(subservice, microservice=None):
    """تولید service_name از subservice و microservice"""
    if not subservice:
        return ""
    
    try:
        subservice_name = subservice.subservice_name if hasattr(subservice, 'subservice_name') else str(subservice)
        
        if not microservice or not hasattr(microservice, 'microservice_name') or not microservice.microservice_name:
            return subservice_name
        
        microservice_name = microservice.microservice_name
        
        if microservice_name == subservice_name:
            return subservice_name
        else:
            return f"{subservice_name} {microservice_name}"
    except Exception:
        return ""

@register.filter
def get_display_name(user):
    """
    دریافت نام نمایشی کاربر
    اگر کاربر superuser باشد یا username آن 'ادمین سامانه' باشد، 'ادمین سامانه' را برمی‌گرداند
    در غیر این صورت، نام کامل یا username را برمی‌گرداند
    """
    if not user:
        return ""
    
    try:
        # بررسی اینکه آیا username کاربر 'ادمین سامانه' است
        if hasattr(user, 'username') and user.username == 'ادمین سامانه':
            return "ادمین سامانه"
        
        # اگر کاربر superuser است، 'ادمین سامانه' را برگردان
        if hasattr(user, 'is_superuser') and user.is_superuser:
            return "ادمین سامانه"
        
        # در غیر این صورت، نام کامل یا username را برگردان
        if hasattr(user, 'get_full_name'):
            full_name = user.get_full_name()
            if full_name and full_name.strip():
                return full_name
        
        # اگر نام کامل وجود ندارد، username را برگردان
        if hasattr(user, 'username'):
            return user.username
        
        return str(user)
    except Exception:
        return str(user) if user else ""

@register.simple_tag
def ticket_id_sdm_link(ticket_id, css_class='ta-ticket-id-link'):
    """Render Ticket ID as external SDM link (new tab) — host ALWAYS sdm.mci.ir."""
    from ..sdm_links import build_sdm_ticket_url, ensure_sdm_absolute_url

    tid = (ticket_id or '').strip()
    if not tid or tid == '—':
        return '—'
    url = ensure_sdm_absolute_url(build_sdm_ticket_url(tid))
    if not url or not url.startswith('https://sdm.mci.ir/'):
        return tid
    return format_html(
        '<a href="{}" class="{}" target="_blank" rel="noopener noreferrer" '
        'title="Open in SDM" dir="ltr" data-ticket-id="{}" data-sdm-host="sdm.mci.ir">{} '
        '<i class="fas fa-external-link-alt fa-xs opacity-75" aria-hidden="true"></i></a>',
        url,
        css_class,
        tid,
        tid,
    )


@register.filter
def can_access_page(user, page_name):
    """بررسی دسترسی کاربر به صفحه"""
    if not user or not user.is_authenticated:
        return False
    return check_page_permission(user, page_name)

@register.filter
def can_access_field(user, field_info):
    """بررسی دسترسی کاربر به فیلد
    
    Usage:
        {% if user|can_access_field:"edit_additional_fields.irm_phm_id.view" %}
    """
    if not user or not user.is_authenticated:
        return False
    
    try:
        # فرمت: "page_name.field_name.permission_type"
        parts = field_info.split('.')
        if len(parts) != 3:
            return False
        
        page_name, field_name, permission_type = parts
        return check_field_permission(user, page_name, field_name, permission_type)
    except Exception:
        return False

