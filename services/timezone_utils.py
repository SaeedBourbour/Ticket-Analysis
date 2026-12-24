"""Application datetime helpers — compatible with USE_TZ True and False."""
import re
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from django.conf import settings
from django.utils import timezone as django_timezone

_DEFAULT_TZ = "Asia/Tehran"

# Captured before apps.py replaces django.utils.timezone.now
_UNPATCHED_DJANGO_NOW = django_timezone.now

try:
    import jdatetime
except ImportError:  # pragma: no cover
    jdatetime = None


def get_app_tz():
    return ZoneInfo(getattr(settings, "TIME_ZONE", None) or _DEFAULT_TZ)


def app_now():
    """
    Return current time for ORM / sessions / defaults.
    - USE_TZ=True  → timezone-aware (Django UTC), no RuntimeWarning
    - USE_TZ=False → naive local Asia/Tehran (SQL Server convention in this project)
    """
    if getattr(settings, "USE_TZ", False):
        return _UNPATCHED_DJANGO_NOW()
    return datetime.now(get_app_tz()).replace(tzinfo=None)


def app_today():
    return app_now().date()


def parse_app_date(date_str, fmt="%Y-%m-%d"):
    if not date_str:
        return None
    d = datetime.strptime(str(date_str).strip(), fmt).date()
    return day_start(d)


def combine_app_date_with_now(date_str, now=None, date_fmt="%Y-%m-%d"):
    """
    Build a datetime from a calendar date (form input) + current clock time.
    Used when the UI only has a date picker but the stored event time must be
    the moment the user submitted (e.g. Submit Delivery).
    """
    now = coerce_to_app_local(now if now is not None else app_now())
    if not date_str:
        return now
    day = parse_flexible_delivery_date(date_str)
    if day is None:
        try:
            day = datetime.strptime(str(date_str).strip(), date_fmt).date()
        except (TypeError, ValueError):
            return now
    clock = now.time().replace(microsecond=0) if isinstance(now, datetime) else time(0, 0, 0)
    return coerce_to_app_local(datetime.combine(day, clock))


def normalize_date_digits(value):
    """Normalize Persian/Arabic digits and strip bidi marks from date strings."""
    s = str(value or '').strip()
    if not s:
        return ''
    eastern = str.maketrans(
        '۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩',
        '01234567890123456789',
    )
    return s.translate(eastern).replace('\u200c', '').replace('\u200f', '')


def _is_jalali_year(year):
    return 1300 <= year <= 1500


def _is_gregorian_year(year):
    return 1900 <= year <= 2100


def parse_flexible_delivery_date(date_str):
    """
    Parse Service Delivery date from UI (Shamsi day/month/year or Gregorian).
    Returns a Gregorian ``date`` or None.
    """
    raw = normalize_date_digits(date_str)
    if not raw:
        return None

    match = re.match(r'^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})', raw)
    if match:
        year, month, day = (int(match.group(1)), int(match.group(2)), int(match.group(3)))
        if _is_jalali_year(year) and jdatetime is not None:
            try:
                return jdatetime.date(year, month, day).togregorian()
            except (TypeError, ValueError):
                return None
        if _is_gregorian_year(year):
            try:
                return date(year, month, day)
            except ValueError:
                return None

    match = re.match(r'^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})', raw)
    if match:
        a, b, year = int(match.group(1)), int(match.group(2)), int(match.group(3))
        if a > 12:
            day, month = a, b
        elif b > 12:
            day, month = b, a
        else:
            day, month = a, b
        if _is_jalali_year(year) and jdatetime is not None:
            try:
                return jdatetime.date(year, month, day).togregorian()
            except (TypeError, ValueError):
                return None
        if _is_gregorian_year(year):
            try:
                return date(year, month, day)
            except ValueError:
                return None

    for fmt in ('%Y-%m-%d', '%Y/%m/%d', '%d/%m/%Y', '%d-%m-%Y'):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    return None


def format_jalali_date_dmy(dt=None):
    """Jalali date as DD/MM/YYYY for Service Delivery forms."""
    if dt is None:
        dt = app_today()
    if isinstance(dt, datetime):
        dt = dt.date()
    if jdatetime is not None:
        try:
            j = jdatetime.date.fromgregorian(date=dt)
            return f'{j.day:02d}/{j.month:02d}/{j.year}'
        except (TypeError, ValueError):
            pass
    return dt.strftime('%d/%m/%Y')


def format_delivery_date_display(dt, with_time=True):
    """
    User-facing Delivery Date: Shamsi day/month/year (DD/MM/YYYY).
    Includes clock when the stored value has a meaningful time component.
    """
    if dt is None:
        return '—'
    loc = coerce_to_app_local(dt)
    if loc is None:
        return '—'
    show_time = (
        with_time
        and isinstance(loc, datetime)
        and not is_midnight_datetime(loc)
    )
    if jdatetime is not None:
        try:
            if isinstance(loc, datetime):
                j = jdatetime.datetime.fromgregorian(datetime=loc)
                if show_time:
                    return j.strftime('%d/%m/%Y %H:%M')
                return f'{j.day:02d}/{j.month:02d}/{j.year}'
            j = jdatetime.date.fromgregorian(date=loc)
            return f'{j.day:02d}/{j.month:02d}/{j.year}'
        except (TypeError, ValueError):
            pass
    if show_time and isinstance(loc, datetime):
        return loc.strftime('%d/%m/%Y %H:%M')
    d = loc.date() if isinstance(loc, datetime) else loc
    return d.strftime('%d/%m/%Y')


def jalali_dmy_parts(dt=None):
    """Split Jalali DD/MM/YYYY into parts for form fields."""
    dmy = format_jalali_date_dmy(dt)
    if not dmy or dmy.count('/') != 2:
        return {'day': '', 'month': '', 'year': ''}
    day, month, year = dmy.split('/')
    return {'day': day, 'month': month, 'year': year}


def combine_flexible_delivery_date_with_now(date_str, now=None):
    """Like combine_app_date_with_now but accepts Shamsi day/month/year strings."""
    return combine_app_date_with_now(date_str, now=now)


_PERSIAN_DIGIT_TRANS = str.maketrans(
    "۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩",
    "01234567890123456789",
)


def to_english_digits(text):
    """Normalize Eastern/Arabic-Indic digits to ASCII 0-9 for UI display."""
    if text is None:
        return text
    return str(text).translate(_PERSIAN_DIGIT_TRANS)


def format_jalali_datetime(dt, fmt="%Y/%m/%d %H:%M"):
    """
    Format date/datetime for user-facing UI in Jalali (Shamsi) calendar.
    Timezone: Asia/Tehran via coerce_to_app_local.
    Always returns ASCII (English) digits.
    """
    if dt is None:
        return "—"
    if isinstance(dt, date) and not isinstance(dt, datetime):
        loc = dt
        if jdatetime is not None:
            try:
                return to_english_digits(
                    jdatetime.date.fromgregorian(date=loc).strftime(
                        fmt.replace("%H:%M:%S", "").replace("%H:%M", "").strip() or "%Y/%m/%d"
                    )
                )
            except Exception:
                pass
        return loc.strftime("%Y-%m-%d")
    loc = coerce_to_app_local(dt)
    if loc is None:
        return "—"
    if not isinstance(loc, datetime):
        return to_english_digits(str(loc))
    if jdatetime is not None:
        try:
            return to_english_digits(
                jdatetime.datetime.fromgregorian(datetime=loc).strftime(fmt)
            )
        except Exception:
            pass
    return loc.strftime(fmt.replace("/", "-"))


def format_jalali_date(dt, fmt="%Y/%m/%d"):
    """Jalali date only (no time)."""
    return format_jalali_datetime(dt, fmt=fmt)


def is_midnight_datetime(dt):
    """True when value is date-only or a datetime at 00:00:00 (legacy date-picker saves)."""
    if dt is None:
        return True
    if isinstance(dt, date) and not isinstance(dt, datetime):
        return True
    loc = coerce_to_app_local(dt)
    if not isinstance(loc, datetime):
        return True
    return loc.hour == 0 and loc.minute == 0 and loc.second == 0 and loc.microsecond == 0


def resolve_delivery_display_dt(rec=None, fallback=None):
    """
    Datetime for Delivery History / Activity UI.

    Legacy rows stored only the calendar day (00:00) in delivery_date while the real
    Submit click time is in created_at. Prefer delivery_date when it has a real clock;
    otherwise merge business date (delivery_date) with submit time (created_at).
    """
    fallback_loc = coerce_to_app_local(fallback) if fallback is not None else None
    if rec is None:
        return fallback_loc

    dd = coerce_to_app_local(getattr(rec, "delivery_date", None))
    ca = coerce_to_app_local(getattr(rec, "created_at", None))

    if dd is not None and not is_midnight_datetime(dd):
        return dd

    if dd is not None and ca is not None and isinstance(ca, datetime):
        day = dd.date() if isinstance(dd, datetime) else dd
        clock = ca.time().replace(microsecond=0)
        return coerce_to_app_local(datetime.combine(day, clock))

    if ca is not None:
        return ca
    if dd is not None:
        return dd
    return fallback_loc


def day_start(d):
    """Inclusive start of calendar day in app timezone (aware when USE_TZ=True)."""
    return coerce_to_app_local(datetime.combine(d, datetime.min.time()))


def day_end(d):
    """Inclusive end of calendar day in app timezone (aware when USE_TZ=True)."""
    return coerce_to_app_local(
        datetime.combine(d, datetime.max.time()).replace(microsecond=0)
    )


def coerce_to_app_local(dt):
    if dt is None:
        return None
    if not isinstance(dt, datetime):
        return dt
    if getattr(settings, "USE_TZ", False):
        if dt.tzinfo is None:
            return django_timezone.make_aware(dt, get_app_tz())
        return dt.astimezone(get_app_tz())
    if dt.tzinfo is not None:
        return dt.astimezone(get_app_tz()).replace(tzinfo=None)
    return dt


def elapsed_since(past, now=None):
    if past is None:
        return None
    end = coerce_to_app_local(now if now is not None else app_now())
    start = coerce_to_app_local(past)
    if end is None or start is None:
        return None
    if end.tzinfo is not None and start.tzinfo is None:
        start = django_timezone.make_aware(start, end.tzinfo)
    elif end.tzinfo is None and start.tzinfo is not None:
        end = django_timezone.make_aware(end, start.tzinfo)
    return end - start
