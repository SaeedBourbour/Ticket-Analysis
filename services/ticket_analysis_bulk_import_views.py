"""Admin views for Ticket Analysis Excel bulk import."""
import logging

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_POST

from .permissions import check_page_permission, TICKET_ANALYSIS_PAGE_NAME
from .ticket_analysis_bulk_import import (
    BULK_IMPORT_COLUMNS,
    build_excel_template_bytes,
    parse_excel_bytes,
    parse_tsv_text,
    run_ticket_analysis_bulk_import,
)
from .ticket_analysis_process_catalog import build_process_paths_excel_bytes
from .ticket_analysis_views import is_ticket_analysis_page_admin

logger = logging.getLogger(__name__)


def _require_ta_bulk_import_admin(view_func):
    """Decorator: authenticated + ticket analysis page + TA admin permissions."""

    @login_required
    def _wrapped(request, *args, **kwargs):
        if not check_page_permission(request.user, TICKET_ANALYSIS_PAGE_NAME):
            if not (request.user.is_superuser or request.user.is_staff):
                messages.error(request, 'شما به صفحه Ticket Analysis دسترسی ندارید.')
                return redirect('service_form')
        if not is_ticket_analysis_page_admin(request.user):
            messages.error(request, 'فقط ادمین‌های Ticket Analysis به Bulk Import دسترسی دارند.')
            return redirect('ticket_analysis')
        return view_func(request, *args, **kwargs)

    return _wrapped


@_require_ta_bulk_import_admin
@require_GET
def ticket_analysis_bulk_import_view(request):
    can_attribute_as_other_user = bool(getattr(request.user, 'is_superuser', False))
    attribution_users = []
    if can_attribute_as_other_user:
        User = get_user_model()
        attribution_users = [
            user for user in User.objects.filter(is_active=True).order_by(
                'first_name', 'last_name', 'username',
            )
            if check_page_permission(user, TICKET_ANALYSIS_PAGE_NAME)
        ]
    return render(request, 'services/ticket_analysis_bulk_import.html', {
        'bulk_import_columns': BULK_IMPORT_COLUMNS,
        'column_count': len(BULK_IMPORT_COLUMNS),
        'can_attribute_as_other_user': can_attribute_as_other_user,
        'attribution_users': attribution_users,
        'default_attribution_username': request.user.get_username(),
    })


@_require_ta_bulk_import_admin
@require_GET
def ticket_analysis_bulk_import_template(request):
    try:
        content = build_excel_template_bytes()
    except Exception as exc:
        logger.exception('Failed to build TA bulk import template')
        messages.error(request, f'خطا در ساخت قالب Excel: {exc}')
        return redirect('ticket_analysis_bulk_import')
    response = HttpResponse(
        content,
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )
    response['Content-Disposition'] = 'attachment; filename="ticket_analysis_bulk_import_template.xlsx"'
    return response


@_require_ta_bulk_import_admin
@require_GET
def ticket_analysis_process_paths_template(request):
    """Download companion Excel: ordered process paths + history sample + column map."""
    try:
        content = build_process_paths_excel_bytes(include_sample_history=True)
    except Exception as exc:
        logger.exception('Failed to build TA process paths workbook')
        messages.error(request, f'خطا در ساخت فایل Process Paths: {exc}')
        return redirect('ticket_analysis_bulk_import')
    response = HttpResponse(
        content,
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )
    response['Content-Disposition'] = (
        'attachment; filename="ticket_analysis_process_paths.xlsx"'
    )
    return response


@_require_ta_bulk_import_admin
@require_POST
def ticket_analysis_bulk_import_process(request):
    # فقط Superuser می‌تواند به نام کاربر دیگری ثبت کند؛ بقیه همیشه به نام خودشان.
    if getattr(request.user, 'is_superuser', False):
        attribution_username = (request.POST.get('attribution_username') or '').strip()
        if not attribution_username:
            return JsonResponse({
                'success': False,
                'message': 'انتخاب کاربری که اطلاعات باید به نام او ثبت شود الزامی است.',
            }, status=400)
        User = get_user_model()
        try:
            attribution_user = User.objects.get(
                username__iexact=attribution_username,
                is_active=True,
            )
        except User.DoesNotExist:
            return JsonResponse({
                'success': False,
                'message': 'کاربر انتخاب‌شده وجود ندارد یا غیرفعال است.',
            }, status=400)
        if not check_page_permission(attribution_user, TICKET_ANALYSIS_PAGE_NAME):
            return JsonResponse({
                'success': False,
                'message': 'کاربر انتخاب‌شده دسترسی Ticket Analysis ندارد.',
            }, status=400)
    else:
        attribution_user = request.user

    if 'import_file' not in request.FILES:
        return JsonResponse({'success': False, 'message': 'فایلی انتخاب نشده است.'})

    uploaded = request.FILES['import_file']
    name = (uploaded.name or '').lower()
    try:
        raw = uploaded.read()
        if name.endswith('.xlsx') or name.endswith('.xls'):
            rows = parse_excel_bytes(raw)
        elif name.endswith('.csv') or name.endswith('.tsv') or name.endswith('.txt'):
            text = raw.decode('utf-8-sig')
            delimiter = '\t' if name.endswith('.tsv') else ','
            if delimiter == ',' and '\t' in text.splitlines()[0]:
                delimiter = '\t'
            if delimiter == '\t':
                rows = parse_tsv_text(text)
            else:
                import csv
                import io
                reader = csv.reader(io.StringIO(text))
                all_rows = list(reader)
                if not all_rows:
                    rows = []
                else:
                    from .ticket_analysis_bulk_import import _parse_table_rows
                    rows = _parse_table_rows(all_rows[0], all_rows[1:])
        else:
            return JsonResponse({
                'success': False,
                'message': 'فرمت پشتیبانی‌نشده. از .xlsx، .csv یا .tsv استفاده کنید.',
            })
    except Exception as exc:
        logger.exception('TA bulk import parse failed')
        return JsonResponse({'success': False, 'message': f'خطا در خواندن فایل: {exc}'})

    if not rows:
        return JsonResponse({
            'success': False,
            'message': 'هیچ ردیف معتبری با Ticket ID یافت نشد.',
        })

    try:
        result = run_ticket_analysis_bulk_import(rows, user=attribution_user)
    except Exception as exc:
        logger.exception('TA bulk import failed')
        return JsonResponse({'success': False, 'message': f'خطا در import: {exc}'})

    logger.info(
        'Ticket Analysis bulk import executed by %s and attributed to %s',
        request.user.get_username(),
        attribution_user.get_username(),
    )
    return JsonResponse({
        'success': result.get('success', False),
        'message': result.get('message', ''),
        'attributed_to': attribution_user.get_username(),
        'created': result.get('created', 0),
        'updated': result.get('updated', 0),
        'rows_processed': result.get('rows_processed', 0),
        'unique_tickets': result.get('unique_tickets', 0),
        'actions_appended': result.get('actions_appended', 0),
        'root_causes_appended': result.get('root_causes_appended', 0),
        'fields_filled_count': result.get('fields_filled_count', 0),
        'options_created': result.get('options_created', 0),
        'errors': result.get('errors', [])[:20],
        'details': result.get('details', [])[:20],
    })
