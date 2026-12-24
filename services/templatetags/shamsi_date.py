# services/templatetags/shamsi_date.py
"""Jalali (Shamsi) date display filters for user-facing timestamps."""
from django import template
from django.utils import timezone

from services.timezone_utils import coerce_to_app_local, format_jalali_datetime

register = template.Library()


def _coerce_datetime(value):
    if value is None:
        return None
    if timezone.is_aware(value):
        return coerce_to_app_local(value)
    return value


@register.filter(name='shamsi_date')
def shamsi_date(value, arg=None):
    """Display date/datetime in Jalali. Usage: {{ dt|shamsi_date:"%Y/%m/%d %H:%M" }}"""
    dt = _coerce_datetime(value)
    if dt is None:
        return '—'
    fmt = arg or '%Y/%m/%d %H:%M'
    return format_jalali_datetime(dt, fmt=fmt)


@register.filter(name='shamsi_year')
def shamsi_year(value):
    """Jalali year for the given date (falls back to current Jalali year)."""
    dt = _coerce_datetime(value)
    if dt is None:
        from services.timezone_utils import app_now, format_jalali_datetime
        return format_jalali_datetime(app_now(), fmt='%Y')
    return format_jalali_datetime(dt, fmt='%Y')
