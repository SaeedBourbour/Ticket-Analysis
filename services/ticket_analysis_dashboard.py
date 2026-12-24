"""Aggregations and demo seed data for Ticket Analysis Dashboard."""
from collections import Counter, defaultdict
from datetime import timedelta

from django.utils import timezone

from .ticket_analysis_constants import (
    CLOSURE_FINAL_BLOCKING_CAUSE_OPTIONS,
    CLOSURE_RESOLUTION_CATEGORY_OPTIONS,
    CLOSURE_RESOLUTION_EFFECTIVENESS_OPTIONS,
    CLOSURE_RESOLUTION_OWNERSHIP_OPTIONS,
    CLOSURE_RESOLUTION_TYPE_OPTIONS,
    RCA_FIRST_AGING_TRIGGER_OPTIONS,
    RCA_REOCCURRENCE_OPTIONS,
    RCA_ROOT_CAUSE_CATEGORY_OPTIONS,
    RCA_TICKET_RISK_LEVEL_OPTIONS,
    ROOT_CAUSE_TYPE_CASCADE,
    iter_ticket_analysis_fields,
    normalize_field_values,
    parse_root_cause_entries,
    prepare_ticket_analysis_field_values,
)
from .ticket_analysis_constants import field_storage_key as _sk

# Demo seed prefix — records created by seed_ticket_analysis_demo
DEMO_CODE_PREFIX = 'DEMO-TA-'

DASHBOARD_SYSTEMS = ['Payment', 'Authentication', 'Reporting', 'Notification', 'Search']

# Heatmap: Root Cause Type tier-1 (Category) × Ticket Risk Level
HEATMAP_CATEGORY_ROWS = list(ROOT_CAUSE_TYPE_CASCADE.keys())
HEATMAP_RISK_COLUMNS = list(RCA_TICKET_RISK_LEVEL_OPTIONS)

CATEGORY_LABEL_FA = {
    'People': 'افراد',
    'Process': 'فرآیند',
    'Technology': 'فناوری',
    'Governance': 'حاکمیت',
}

RISK_LABEL_FA = {
    'Low': 'کم',
    'Medium': 'متوسط',
    'High': 'بالا',
    'Critical': 'بحرانی',
}

# Context → Organization: drill-down order (coarse → fine)
ORG_DRILL_LEVELS = [
    {'key': 'originator_general_office', 'label': 'Originator General Office', 'label_fa': 'دفتر کل درخواست‌دهنده'},
    {'key': 'originator_manager', 'label': 'Originator Manager', 'label_fa': 'مدیر درخواست‌دهنده'},
    {'key': 'provider_general_office', 'label': 'Provider GENERAL_OFFICE', 'label_fa': 'دفتر کل ارائه‌دهنده'},
    {'key': 'assigned_team', 'label': 'Assigned Team', 'label_fa': 'تیم مسئول'},
    {'key': 'current_processor', 'label': 'Current Processor', 'label_fa': 'پردازش‌کننده فعلی'},
    {'key': 'current_phase', 'label': 'Current Phase', 'label_fa': 'فاز فعلی'},
]
ORG_DRILL_KEYS = [lvl['key'] for lvl in ORG_DRILL_LEVELS]
ORG_EMPTY_LABEL = 'نامشخص'

def _chart_palette(
    primary, operational, rca, improvement, critical, warning, muted,
    series, resolution, reoccurrence, aging_bucket, risk_level, heat,
    heat_text_dark=None, heat_text_light='#ffffff',
):
    return {
        'primary': primary,
        'operational': operational,
        'rca': rca,
        'improvement': improvement,
        'critical': critical,
        'warning': warning,
        'muted': muted,
        'series': series,
        'resolution': resolution,
        'reoccurrence': reoccurrence,
        'aging_bucket': aging_bucket,
        'risk_level': risk_level,
        'heat': heat,
        'heat_text_dark': heat_text_dark or primary,
        'heat_text_light': heat_text_light,
    }


# Dashboard chart color themes (all charts + heatmap use selected theme)
DASHBOARD_CHART_THEMES = {
    'indigo': {
        'label_fa': 'ایندیگو',
        'swatch': ['#4f46e5', '#0d9488', '#b45309', '#6d28d9'],
        'palette': _chart_palette(
            '#4f46e5', '#0d9488', '#b45309', '#6d28d9', '#dc2626', '#d97706', '#94a3b8',
            ['#4f46e5', '#6366f1', '#0d9488', '#14b8a6', '#b45309', '#6d28d9', '#818cf8', '#a78bfa'],
            ['#4f46e5', '#0d9488', '#b45309', '#dc2626', '#6d28d9'],
            ['#4f46e5', '#0d9488', '#b45309', '#dc2626'],
            ['#0d9488', '#4f46e5', '#6366f1', '#dc2626'],
            ['#dc2626', '#d97706', '#4f46e5', '#0d9488', '#94a3b8'],
            ['#eef2ff', '#e0e7ff', '#c7d2fe', '#a5b4fc', '#818cf8', '#6366f1', '#4f46e5'],
        ),
    },
    'ocean': {
        'label_fa': 'اقیانوس',
        'swatch': ['#0284c7', '#06b6d4', '#0891b2', '#0369a1'],
        'palette': _chart_palette(
            '#0284c7', '#06b6d4', '#0891b2', '#0369a1', '#e11d48', '#f59e0b', '#64748b',
            ['#0284c7', '#0ea5e9', '#06b6d4', '#22d3ee', '#0891b2', '#0369a1', '#38bdf8', '#67e8f9'],
            ['#0284c7', '#06b6d4', '#0891b2', '#e11d48', '#0369a1'],
            ['#0284c7', '#06b6d4', '#0891b2', '#e11d48'],
            ['#06b6d4', '#0284c7', '#0ea5e9', '#e11d48'],
            ['#e11d48', '#f59e0b', '#0284c7', '#06b6d4', '#64748b'],
            ['#ecfeff', '#cffafe', '#a5f3fc', '#67e8f9', '#22d3ee', '#06b6d4', '#0284c7'],
        ),
    },
    'forest': {
        'label_fa': 'جنگل',
        'swatch': ['#15803d', '#16a34a', '#65a30d', '#047857'],
        'palette': _chart_palette(
            '#15803d', '#16a34a', '#65a30d', '#047857', '#b91c1c', '#ca8a04', '#64748b',
            ['#15803d', '#16a34a', '#22c55e', '#65a30d', '#84cc16', '#047857', '#10b981', '#4ade80'],
            ['#15803d', '#16a34a', '#65a30d', '#b91c1c', '#047857'],
            ['#15803d', '#16a34a', '#65a30d', '#b91c1c'],
            ['#16a34a', '#15803d', '#22c55e', '#b91c1c'],
            ['#b91c1c', '#ca8a04', '#15803d', '#16a34a', '#64748b'],
            ['#ecfdf5', '#d1fae5', '#a7f3d0', '#6ee7b7', '#34d399', '#16a34a', '#15803d'],
        ),
    },
    'sunset': {
        'label_fa': 'غروب',
        'swatch': ['#ea580c', '#f97316', '#db2777', '#c2410c'],
        'palette': _chart_palette(
            '#ea580c', '#f97316', '#db2777', '#c2410c', '#dc2626', '#eab308', '#78716c',
            ['#ea580c', '#f97316', '#fb923c', '#db2777', '#f43f5e', '#c2410c', '#fdba74', '#fda4af'],
            ['#ea580c', '#f97316', '#db2777', '#dc2626', '#c2410c'],
            ['#ea580c', '#f97316', '#db2777', '#dc2626'],
            ['#f97316', '#ea580c', '#fb923c', '#dc2626'],
            ['#dc2626', '#eab308', '#ea580c', '#f97316', '#78716c'],
            ['#fff7ed', '#ffedd5', '#fed7aa', '#fdba74', '#fb923c', '#f97316', '#ea580c'],
        ),
    },
    'slate': {
        'label_fa': 'اسلیت',
        'swatch': ['#334155', '#475569', '#64748b', '#0f172a'],
        'palette': _chart_palette(
            '#334155', '#475569', '#64748b', '#0f172a', '#b91c1c', '#d97706', '#94a3b8',
            ['#334155', '#475569', '#64748b', '#94a3b8', '#0f172a', '#1e293b', '#cbd5e1', '#e2e8f0'],
            ['#334155', '#475569', '#64748b', '#b91c1c', '#0f172a'],
            ['#334155', '#475569', '#64748b', '#b91c1c'],
            ['#475569', '#334155', '#64748b', '#b91c1c'],
            ['#b91c1c', '#d97706', '#334155', '#475569', '#94a3b8'],
            ['#f8fafc', '#f1f5f9', '#e2e8f0', '#cbd5e1', '#94a3b8', '#64748b', '#334155'],
        ),
    },
    'berry': {
        'label_fa': 'توت‌فرنگی',
        'swatch': ['#9333ea', '#a855f7', '#c026d3', '#7c3aed'],
        'palette': _chart_palette(
            '#9333ea', '#a855f7', '#c026d3', '#7c3aed', '#e11d48', '#f59e0b', '#94a3b8',
            ['#9333ea', '#a855f7', '#c026d3', '#d946ef', '#7c3aed', '#8b5cf6', '#e879f9', '#f0abfc'],
            ['#9333ea', '#a855f7', '#c026d3', '#e11d48', '#7c3aed'],
            ['#9333ea', '#a855f7', '#c026d3', '#e11d48'],
            ['#a855f7', '#9333ea', '#c026d3', '#e11d48'],
            ['#e11d48', '#f59e0b', '#9333ea', '#a855f7', '#94a3b8'],
            ['#faf5ff', '#f3e8ff', '#e9d5ff', '#d8b4fe', '#c084fc', '#a855f7', '#9333ea'],
        ),
    },
}

DASHBOARD_CHART_THEME_ORDER = list(DASHBOARD_CHART_THEMES.keys())
DASHBOARD_DEFAULT_CHART_THEME = 'indigo'
DASHBOARD_CHART_PALETTE = DASHBOARD_CHART_THEMES[DASHBOARD_DEFAULT_CHART_THEME]['palette']


def dashboard_chart_themes_for_client():
    """Themes payload for dashboard JS (picker + Chart.js palettes)."""
    themes = {}
    theme_list = []
    for tid in DASHBOARD_CHART_THEME_ORDER:
        meta = DASHBOARD_CHART_THEMES[tid]
        themes[tid] = {
            'label_fa': meta['label_fa'],
            'swatch': meta['swatch'],
            'palette': meta['palette'],
        }
        theme_list.append({
            'id': tid,
            'label_fa': meta['label_fa'],
            'swatch': meta['swatch'],
        })
    return {
        'default': DASHBOARD_DEFAULT_CHART_THEME,
        'order': DASHBOARD_CHART_THEME_ORDER,
        'themes': themes,
        'list': theme_list,
    }

PREVENTIVE_FROM_RESOLUTION = {
    'Process Improvement': 'In Progress',
    'Technical Fix': 'Executed',
    'Capacity Expansion': 'Pending',
    'Policy Change': 'Pending',
    'Escalation': 'Not Started',
    'Requirement Clarification': 'In Progress',
    'Project Closure': 'Executed',
}

PREVENTIVE_FA = {
    'Pending': 'در انتظار',
    'In Progress': 'در حال انجام',
    'Executed': 'اجرا شده',
    'Not Started': 'شروع نشده',
}

DEMO_TICKET_TITLES = [
    'DB connection pool exhausted',
    'Payment gateway timeout',
    'Report API latency',
    'Deploy config drift',
    'Auth service 500 errors',
    'Firewall rule mismatch',
    'Memory leak in report service',
    'Bank API call timeout',
    'Form input validation missing',
    'Search index corruption',
    'Notification queue backlog',
    'SSL certificate expiry',
    'Disk space on app server',
    'Load balancer health check fail',
    'Cache invalidation bug',
]

# Demo Organization (Context) — realistic pools for matrix drill-down
DEMO_GENERAL_OFFICES = [
    'ICT Headquarters Tehran',
    'Network Operations Center',
    'Service Management Office',
    'Regional South Operations',
    'Enterprise Architecture Office',
    'Customer Care Operations',
]

DEMO_MAIN_DEPARTMENTS = [
    'Infrastructure & Platforms',
    'Applications & Digital Services',
    'Network Planning & IP',
    'Security & Compliance',
    'Customer Operations',
    'Service Assurance',
]

DEMO_DEPARTMENTS = [
    'IPBB Core',
    'IPBH Transport',
    'ISM Service Desk',
    'Datacenter Operations',
    'OSDB Middleware',
    'Network Planning',
    'Security Operations',
    'Billing Systems',
    'CRM Integration',
    'Cloud Platform',
]

DEMO_MANAGERS = [
    'Ali Rezaei', 'Sara Mohammadi', 'Hossein Karimi', 'Maryam Ahmadi',
    'Reza Hosseini', 'Fatemeh Nouri', 'Amir Gholami', 'Neda Sadeghi',
    'Manager — Core Network', 'Manager — App Delivery',
]

DEMO_PROCESSORS = [
    'processor.ism.tier2', 'processor.network.ipbb', 'processor.apps.billing',
    'processor.security.review', 'processor.datacenter.ops', 'processor.vendor.liaison',
    'processor.customer.care', 'processor.architecture.ea',
]

DEMO_CURRENT_PHASES = [
    'Initiation', 'Requirements', 'Design', 'Implementation',
    'Testing', 'Review', 'Deployment', 'Closure', 'Monitoring',
]

DEMO_RCA_PATTERNS = [
    'پیکربندی اشتباه در استقرار',
    'نشت حافظه در سرویس گزارش',
    'timeout در فراخوانی API بانک',
    'عدم اعتبارسنجی ورودی فرم',
    'محدودیت ظرفیت پایگاه داده',
    'وابستگی به تأمین‌کننده خارجی',
    'تأخیر در زنجیره تأیید',
    'خطای پیکربندی فایروال',
]


def _age_to_bucket(age):
    if age <= 7:
        return '0-7'
    if age <= 15:
        return '8-15'
    if age <= 30:
        return '16-30'
    return '>30'


def _fv(record, key, default=''):
    vals = prepare_ticket_analysis_field_values(
        record.field_values or {},
        code_project=getattr(record, 'code_project', None),
    )
    v = vals.get(key, default)
    return (str(v).strip() if v is not None else default) or default


def _parse_int(val, default=0):
    try:
        return int(float(str(val).strip()))
    except (TypeError, ValueError):
        return default


def _resolve_tier1(rec):
    entries = parse_root_cause_entries(rec.field_values or {})
    tier1 = _fv(rec, _sk('rca_layer', 'rca', 'root_cause_type_tier1'))
    if entries:
        tier1 = (
            entries[-1].get('category')
            or entries[-1].get('root_cause_type_tier1')
            or tier1
        ).strip()
    return tier1


def _resolve_tier2(rec):
    entries = parse_root_cause_entries(rec.field_values or {})
    tier2 = _fv(rec, _sk('rca_layer', 'rca', 'root_cause_type_tier2'))
    if entries:
        tier2 = (
            entries[-1].get('specific_cause')
            or entries[-1].get('root_cause_type_tier2')
            or tier2
        ).strip()
    return tier2


def _chart_labels_from_data(base_labels, counter):
    """Known option labels first, then any extra values present in saved data."""
    labels = list(base_labels)
    seen = set(labels)
    for key in sorted(counter.keys(), key=lambda x: str(x).lower()):
        if key and key not in seen:
            labels.append(key)
            seen.add(key)
    return labels


def _aging_bucket_order(counter):
    order = ['0-7', '8-15', '16-30', '>30']
    seen = set(order)
    for bucket in sorted(counter.keys(), key=str):
        if bucket and bucket not in seen:
            order.append(bucket)
            seen.add(bucket)
    return order


def _ordered_heatmap_categories(heatmap_counts):
    categories = list(HEATMAP_CATEGORY_ROWS)
    seen = set(categories)
    for cat in sorted(heatmap_counts.keys(), key=lambda x: (x == '', str(x).lower())):
        if cat and cat not in seen:
            categories.append(cat)
            seen.add(cat)
    return categories


def _ordered_heatmap_risks(heatmap_counts):
    risks = list(HEATMAP_RISK_COLUMNS)
    seen = set(risks)
    for cat in heatmap_counts:
        for risk in heatmap_counts[cat]:
            if risk and risk not in seen:
                risks.append(risk)
                seen.add(risk)
    return risks


def iter_dashboard_records(queryset=None):
    from .models import TicketAnalysis

    if queryset is not None:
        return queryset.order_by('-updated_at')
    return TicketAnalysis.objects.only(
        'id', 'ticket_id', 'code_project', 'field_values', 'updated_at',
    ).order_by('-updated_at')


def _context_value(rec, field_key):
    from .ticket_analysis_constants import context_field_value
    val = context_field_value(rec.field_values or {}, field_key, default='')
    return (val or '').strip()


def _record_snapshot(rec):
    """Lightweight dict for client/server drill-down."""
    tier1 = _resolve_tier1(rec)
    tier2 = _resolve_tier2(rec)
    entries = parse_root_cause_entries(rec.field_values or {})
    categories = list({e.get('category') for e in entries if e.get('category')})
    return {
        'id': rec.id,
        'ticket_id': _fv(rec, _sk('operational_layer', 'context', 'ticket_id')) or f'INC-{rec.id}',
        'title': _fv(rec, _sk('operational_layer', 'context', 'ticket_title')) or '—',
        'system': _context_value(rec, 'infra_domain_category') or _fv(rec, _sk('operational_layer', 'context', 'domain_category')),
        'category': tier1,
        'tier1': tier1,
        'tier2': tier2,
        'root_cause_categories': categories,
        'root_cause_category': _fv(rec, _sk('rca_layer', 'rca', 'root_cause_category')),
        'reoccurrence': _fv(rec, _sk('rca_layer', 'rca', 'reoccurrence')),
        'risk': _fv(rec, _sk('rca_layer', 'rca', 'ticket_risk_level')),
        'age': _parse_int(_fv(rec, _sk('operational_layer', 'context', 'age'))),
        'ola': _fv(rec, _sk('operational_layer', 'governance', 'ola_breach')),
        'effectiveness': _fv(rec, _sk('improvement_layer', 'closure', 'resolution_effectiveness')),
        'resolution_category': _fv(rec, _sk('improvement_layer', 'closure', 'resolution_category')),
        'resolution_type': _fv(rec, _sk('improvement_layer', 'closure', 'resolution_type')),
        'blocking_cause': _fv(rec, _sk('improvement_layer', 'closure', 'final_blocking_cause')),
        'originator_general_office': _context_value(rec, 'originator_general_office'),
        'originator_manager': _context_value(rec, 'originator_manager'),
        'provider_general_office': _context_value(rec, 'provider_general_office'),
        'assigned_team': _context_value(rec, 'assigned_team'),
        'current_processor': _context_value(rec, 'current_processor'),
        'current_phase': _context_value(rec, 'current_phase'),
        # Legacy mirrors for older dashboard clients
        'general_office': _context_value(rec, 'originator_general_office'),
        'main_department': _context_value(rec, 'provider_general_office'),
        'department': _context_value(rec, 'assigned_team'),
        'manager': _context_value(rec, 'originator_manager'),
    }


def parse_org_filters(org_filters=None, **kwargs):
    """Build org filter dict from mapping or org_<key> keyword args."""
    out = {}
    source = dict(org_filters or {})
    source.update(kwargs)
    for lvl in ORG_DRILL_LEVELS:
        key = lvl['key']
        val = (source.get(key) or source.get(f'org_{key}') or '').strip()
        if val:
            out[key] = val
    return out


def _next_org_drill_level(org_filters):
    """Return (field_key, label_fa) for the next aggregation level, or (None, None) at leaf."""
    for lvl in ORG_DRILL_LEVELS:
        if not org_filters.get(lvl['key']):
            return lvl['key'], lvl['label_fa']
    return None, None


def _filter_records_for_drill(records, category='', risk='', org_filters=None):
    org_filters = org_filters or {}
    out = []
    for rec in records:
        snap = _record_snapshot(rec)
        if category:
            cats = set(snap.get('root_cause_categories') or [])
            if category not in cats and snap['tier1'] != category:
                continue
        if risk and snap['risk'] != risk:
            continue
        skip = False
        for lvl in ORG_DRILL_LEVELS:
            key = lvl['key']
            expected = org_filters.get(key)
            if expected and (snap.get(key) or ORG_EMPTY_LABEL) != expected:
                skip = True
                break
        if skip:
            continue
        out.append((rec, snap))
    return out


def _crumb_payload(category, risk, org_filters, label):
    """Breadcrumb item with full drill state for client navigation."""
    payload = {
        'label': label,
        'category': category or '',
        'risk': risk or '',
    }
    for key in ORG_DRILL_KEYS:
        payload[f'org_{key}'] = org_filters.get(key, '')
    return payload


def _build_drill_breadcrumb(category, risk, org_filters):
    crumbs = [_crumb_payload('', '', {}, 'همه')]
    if category:
        crumbs.append(_crumb_payload(
            category, '', {},
            CATEGORY_LABEL_FA.get(category, category),
        ))
    if category and risk:
        cat_fa = CATEGORY_LABEL_FA.get(category, category)
        risk_fa = RISK_LABEL_FA.get(risk, risk)
        crumbs.append(_crumb_payload(category, risk, {}, f'{cat_fa} × {risk_fa}'))
    partial = {}
    for lvl in ORG_DRILL_LEVELS:
        val = org_filters.get(lvl['key'])
        if not val:
            break
        partial[lvl['key']] = val
        crumbs.append(_crumb_payload(
            category, risk, dict(partial),
            f'{lvl["label_fa"]}: {val}',
        ))
    return crumbs


def _heat_intensity(value, max_val):
    return round(value / max_val, 3) if max_val else 0


def build_overall_insights(
    total, aging_over_30, ola_pct, fix_pct,
    root_cause_categories, reoccurrence, resolution_effectiveness,
):
    """Executive interpretation + recommended actions (Persian)."""
    findings = []
    recommendations = []

    if total == 0:
        return {
            'title_fa': 'تفسیر کلی داشبورد',
            'summary_fa': 'هنوز رکورد تحلیلی ثبت نشده است. پس از تکمیل فرم Ticket Analysis، داشبورد به‌روز می‌شود.',
            'findings': [],
            'recommendations': ['حداقل چند تیکت را در لایه‌های Operational، RCA و Closure تکمیل و ذخیره کنید.'],
        }

    pct_aging = round(100 * aging_over_30 / total, 1)
    top_causes = root_cause_categories.most_common(3)
    chronic = reoccurrence.get('Chronic', 0) + reoccurrence.get('Frequent', 0)
    workaround = resolution_effectiveness.get('Workaround', 0) + resolution_effectiveness.get('Temporary Fix', 0)

    summary_parts = [
        f'در مجموع {total} تیکت تحلیل‌شده داریم.',
    ]
    if pct_aging >= 25:
        summary_parts.append(
            f'{pct_aging}٪ تیکت‌ها بیش از ۳۰ روز Aging دارند — نیاز به اولویت‌بندی فوری.',
        )
    if ola_pct >= 50:
        summary_parts.append(f'{ola_pct}٪ نقض OLA گزارش شده که نشان‌دهنده فشار بر SLA است.')
    if fix_pct < 60:
        summary_parts.append(
            f'فقط {fix_pct}٪ راه‌حل‌ها Permanent Fix هستند؛ ریسک بازگشت مشکل بالاست.',
        )
    elif fix_pct >= 75:
        summary_parts.append(f'{fix_pct}٪ راه‌حل‌ها پایدار (Permanent Fix) ارزیابی شده‌اند.')

    if top_causes:
        names = '، '.join(c[0] for c in top_causes)
        findings.append(f'پرتکرارترین دسته علل ریشه‌ای: {names}.')
    if chronic >= max(3, total // 10):
        findings.append(
            f'{chronic} تیکت با الگوی تکرار Frequent/Chronic — احتمال Root Cause حل‌نشده.',
        )
    if workaround >= max(2, total // 8):
        findings.append(
            f'{workaround} مورد با Workaround یا Temporary Fix — راه‌حل ماندگار نیاز است.',
        )
    if pct_aging < 15 and ola_pct < 40:
        findings.append('وضعیت Aging و OLA نسبتاً کنترل‌شده است.')

    if pct_aging >= 25:
        recommendations.append(
            'کارگروه Aging هفتگی برای تیکت‌های بالای ۳۰ روز با مالک مشخص (ISM / تیم فنی).',
        )
    if ola_pct >= 45:
        recommendations.append('بازنگری OLA و مسیر Escalation برای سرویس‌های پرتکرار نقض‌شده.')
    if fix_pct < 60:
        recommendations.append(
            'تعریف اقدام اصلاحی (CAPA) برای تیکت‌هایی که فقط Workaround دریافت کرده‌اند.',
        )
    if chronic >= 3:
        recommendations.append(
            'اجرای RCA عمیق‌تر روی الگوهای Chronic و ثبت اقدام پیشگیرانه در Closure.',
        )
    if not recommendations:
        recommendations.append('ادامه مانیتورینگ روند KPI و تثبیت رویه‌های فعلی.')

    return {
        'title_fa': 'تفسیر کلی و راهکار برای مدیر / کاربر نهایی',
        'summary_fa': ' '.join(summary_parts),
        'findings': findings,
        'recommendations': recommendations,
    }


def build_drilldown_insight(category, risk, org_filters, matches, group_counts, next_org_label_fa):
    """Interpretation for heatmap cell + Organization drill path."""
    n = len(matches)
    org_filters = org_filters or {}
    cat_fa = CATEGORY_LABEL_FA.get(category, category)
    risk_fa = RISK_LABEL_FA.get(risk, risk)
    org_path = [
        f'{lvl["label_fa"]}: {org_filters[lvl["key"]]}'
        for lvl in ORG_DRILL_LEVELS
        if org_filters.get(lvl['key'])
    ]
    if org_path:
        title = f'تحلیل: {cat_fa} × {risk_fa} — {" › ".join(org_path)}'
    elif category and risk:
        title = f'تحلیل: {cat_fa} × {risk_fa}'
    else:
        title = 'تحلیل ماتریس'

    if n == 0:
        return {
            'title_fa': title,
            'summary_fa': 'برای این ترکیب داده‌ای ثبت نشده است.',
            'findings': [],
            'recommendations': [
                'ثبت یا تکمیل فیلدهای RCA (دسته و ریسک) و بخش Organization در Context.',
            ],
        }

    ola_yes = sum(1 for _, s in matches if s['ola'].lower() == 'yes')
    chronic = sum(1 for _, s in matches if s['reoccurrence'] in ('Chronic', 'Frequent'))
    non_perm = sum(
        1 for _, s in matches
        if s['effectiveness'] in ('Workaround', 'Temporary Fix', '')
    )
    top_groups = group_counts.most_common(3) if group_counts else []

    summary = f'{n} تیکت با دسته {cat_fa} و سطح ریسک {risk_fa}'
    if org_path:
        summary += f' در مسیر سازمانی «{" › ".join(org_path)}»'
    summary += ' شناسایی شد.'
    if next_org_label_fa:
        summary += f' سطح بعدی drill-down: {next_org_label_fa}.'

    findings = []
    if top_groups and next_org_label_fa:
        findings.append(
            'پرتکرارترین مقادیر در سطح بعدی: '
            + '، '.join(f'{c[0]} ({c[1]})' for c in top_groups) + '.',
        )
    if chronic:
        findings.append(f'{chronic} مورد تکرار بالا (Frequent/Chronic) — الگوی سیستماتیک محتمل.')
    if ola_yes:
        findings.append(f'{ola_yes} مورد نقض OLA — تأثیر مستقیم بر تعهد سطح خدمت.')
    if non_perm:
        findings.append(f'{non_perm} مورد بدون Permanent Fix — ریسک بازگشت مشکل.')
    if risk in ('Critical', 'High'):
        findings.append(f'تمرکز ریسک در سطح {risk_fa} — اولویت‌بندی اقدام اصلاحی توصیه می‌شود.')

    recommendations = []
    if category == 'Process':
        recommendations.extend([
            'بازنگری گردش‌کار و مسیر تأیید (Approval Path) برای تیکت‌های این دسته.',
            'تعریف یا به‌روزرسانی OLA بین تیم‌های مشارکت‌کننده.',
        ])
    elif category == 'Technology':
        recommendations.extend([
            'بررسی ظرفیت، پایش منابع و برنامه مقیاس‌پذیری برای علل فناوری.',
            'اولویت‌دهی رفع Technical Debt مرتبط با علل ریز غالب.',
        ])
    elif category == 'People':
        recommendations.extend([
            'آموزش و مستندسازی رویه عملیات برای کاهش خطای انسانی.',
            'تعریف چک‌لیست ارزیابی اولیه (Assessment) برای کاهش Wrong Assessment.',
        ])
    elif category == 'Governance':
        recommendations.extend([
            'هم‌راستایی با سیاست حاکمیت / امنیت و به‌روزرسانی Service Catalog.',
            'شفاف‌سازی مالکیت (Ownership) بین تیم‌ها.',
        ])
    if org_path:
        recommendations.insert(
            0,
            f'هماهنگی با مالکین سازمانی در مسیر {" › ".join(org_path)} برای رفع علت در دسته {cat_fa}.',
        )
    if chronic:
        recommendations.append('ثبت اقدام پیشگیرانه در Closure و پیگیری در بازبینی بعدی.')
    if risk in ('Critical', 'High') and not any('اولویت' in r for r in recommendations):
        recommendations.insert(0, f'تخصیص مالک فوری برای تیکت‌های {risk_fa} در دسته {cat_fa}.')

    return {
        'title_fa': title,
        'summary_fa': summary,
        'findings': findings[:5],
        'recommendations': recommendations[:5],
    }


def build_heatmap_drilldown(records, category='', risk='', org_filters=None):
    """
    Drill-down: matrix cell (Category × Risk) then Organization hierarchy in Context.
    general_office → main_department → department → manager → current_processor → current_phase → tickets
    """
    org_filters = parse_org_filters(org_filters)
    matches = _filter_records_for_drill(records, category, risk, org_filters)
    breadcrumb = _build_drill_breadcrumb(category, risk, org_filters)

    next_key, next_label_fa = _next_org_drill_level(org_filters)
    is_leaf = bool(category and risk and not next_key)

    group_counts = Counter()
    sub_matrix = []
    if category and risk and next_key and not is_leaf:
        for _, snap in matches:
            val = (snap.get(next_key) or '').strip() or ORG_EMPTY_LABEL
            group_counts[val] += 1
        max_c = max(group_counts.values()) if group_counts else 1
        for label, cnt in group_counts.most_common(20):
            sub_matrix.append({
                'label': label,
                'value': cnt,
                'intensity': _heat_intensity(cnt, max_c),
                'org_key': next_key,
                'org_value': label,
            })

    level = 0
    if category and risk:
        level = len(org_filters) + 1
        if is_leaf:
            level = len(ORG_DRILL_LEVELS) + 1

    tickets = []
    if is_leaf:
        for rec, snap in sorted(matches, key=lambda x: -x[1]['age'])[:15]:
            tickets.append({
                'ticket_id': snap['ticket_id'],
                'title': snap['title'],
                'general_office': snap['general_office'] or '—',
                'main_department': snap['main_department'] or '—',
                'department': snap['department'] or '—',
                'manager': snap['manager'] or '—',
                'current_processor': snap['current_processor'] or '—',
                'current_phase': snap['current_phase'] or '—',
                'tier2': snap['tier2'] or '—',
                'reoccurrence': snap['reoccurrence'] or '—',
                'risk': snap['risk'] or '—',
                'effectiveness': snap['effectiveness'] or '—',
            })

    detail_chart = {
        'labels': [r['label'] for r in sub_matrix[:12]],
        'values': [r['value'] for r in sub_matrix[:12]],
    } if sub_matrix else {'labels': [], 'values': []}

    insight = build_drilldown_insight(
        category, risk, org_filters, matches, group_counts, next_label_fa,
    )

    org_state = {f'org_{k}': org_filters.get(k, '') for k in ORG_DRILL_KEYS}

    return {
        'level': level,
        'category': category,
        'risk': risk,
        'org_filters': org_filters,
        **org_state,
        'is_leaf': is_leaf,
        'drill_level_key': next_key or '',
        'drill_level_label_fa': next_label_fa or '',
        'match_count': len(matches),
        'breadcrumb': breadcrumb,
        'sub_matrix': sub_matrix,
        'tickets': tickets,
        'detail_chart': detail_chart,
        'insight': insight,
        'org_drill_levels': ORG_DRILL_LEVELS,
    }


def build_dashboard_record_row(rec):
    """Lightweight row for client-side dashboard cross-filtering."""
    age = _parse_int(_fv(rec, _sk('operational_layer', 'context', 'age')))
    bucket = _fv(rec, _sk('operational_layer', 'context', 'aging_bucket')) or _age_to_bucket(age)
    rc_cat = _fv(rec, _sk('rca_layer', 'rca', 'root_cause_category'))
    tier2 = _fv(rec, _sk('rca_layer', 'rca', 'root_cause_type_tier2'))
    reoc = _fv(rec, _sk('rca_layer', 'rca', 'reoccurrence'))
    risk = _fv(rec, _sk('rca_layer', 'rca', 'ticket_risk_level'))
    effectiveness = _fv(rec, _sk('improvement_layer', 'closure', 'resolution_effectiveness'))
    res_cat = _fv(rec, _sk('improvement_layer', 'closure', 'resolution_category'))
    owner = _fv(rec, _sk('operational_layer', 'aging_analysis', 'aging_owner')) or 'نامشخص'
    tier1 = _resolve_tier1(rec)
    return {
        'aging_bucket': bucket,
        'resolution_effectiveness': effectiveness or 'نامشخص',
        'reoccurrence': reoc or 'نامشخص',
        'root_cause_category': rc_cat or 'نامشخص',
        'aging_owner': owner,
        'risk': risk or 'نامشخص',
        'rca_category': tier1,
        'ticket_id': _fv(rec, _sk('operational_layer', 'context', 'ticket_id')) or f'INC-{rec.id}',
        'title': _fv(rec, _sk('operational_layer', 'context', 'ticket_title')) or '—',
        'age': age,
        'ola': _fv(rec, _sk('operational_layer', 'governance', 'ola_breach')) or 'No',
        'pattern': tier2 or rc_cat or 'نامشخص',
        'resolution_category': res_cat or '',
    }


_DEFAULT_HEATMAP_RISK_COLUMNS = ['Critical', 'High', 'Medium', 'Low', 'نامشخص']


def empty_dashboard_context():
    """Lightweight placeholder for initial page load; full data via AJAX."""
    insight = build_overall_insights(0, 0, 0, 0, Counter(), Counter(), Counter())
    return {
        'deferred': True,
        'total_tickets': 0,
        'aging_over_30': 0,
        'ola_breach_count': 0,
        'ola_breach_pct': 0,
        'permanent_fix_pct': 0,
        'aging_bucket_chart': {'labels': [], 'values': []},
        'resolution_chart': {'labels': [], 'values': []},
        'reoccurrence_chart': {'labels': [], 'values': []},
        'root_cause_chart': {'labels': [], 'values': []},
        'aging_owner_chart': {'labels': [], 'values': []},
        'heatmap_rows': [],
        'heatmap_columns': _DEFAULT_HEATMAP_RISK_COLUMNS,
        'heatmap_risk_columns': [
            {'key': k, 'label': k, 'label_fa': RISK_LABEL_FA.get(k, k)}
            for k in _DEFAULT_HEATMAP_RISK_COLUMNS
        ],
        'high_risk_rows': [],
        'recurrence_rows': [],
        'chart_palette': DASHBOARD_CHART_PALETTE,
        'chart_themes': dashboard_chart_themes_for_client(),
        'overall_insight': insight,
        'systems': DASHBOARD_SYSTEMS,
        'category_labels_fa': CATEGORY_LABEL_FA,
        'org_drill_levels': ORG_DRILL_LEVELS,
        'records': [],
        'chart_filter_dims': {
            'aging_bucket': ['0-7', '8-15', '16-30', '>30'],
            'resolution_effectiveness': list(CLOSURE_RESOLUTION_EFFECTIVENESS_OPTIONS),
            'reoccurrence': list(RCA_REOCCURRENCE_OPTIONS),
            'ticket_risk_level': _DEFAULT_HEATMAP_RISK_COLUMNS,
        },
        'preventive_fa': PREVENTIVE_FA,
        'preventive_from_resolution': PREVENTIVE_FROM_RESOLUTION,
        'heatmap_category_rows': [],
    }


def build_dashboard_context(queryset=None):
    """Build template/JSON context for dashboard charts and tables."""
    records = list(iter_dashboard_records(queryset))
    total = len(records)

    aging_buckets = Counter()
    resolution_effectiveness = Counter()
    reoccurrence = Counter()
    root_cause_categories = Counter()
    aging_owners = Counter()
    ola_yes = 0
    aging_over_30 = 0
    permanent_fix = 0
    with_effectiveness = 0

    heatmap = defaultdict(lambda: Counter())
    pattern_stats = defaultdict(lambda: {'count': 0, 'last_updated': None, 'resolution_category': ''})

    high_risk_rows = []

    for rec in records:
        age = _parse_int(_fv(rec, _sk('operational_layer', 'context', 'age')))
        bucket = _fv(rec, _sk('operational_layer', 'context', 'aging_bucket')) or _age_to_bucket(age)
        aging_buckets[bucket] += 1
        if age > 30 or bucket == '>30':
            aging_over_30 += 1

        if _fv(rec, _sk('operational_layer', 'governance', 'ola_breach')).lower() == 'yes':
            ola_yes += 1

        owner = _fv(rec, _sk('operational_layer', 'aging_analysis', 'aging_owner'))
        if owner:
            aging_owners[owner] += 1

        rc_cat = _fv(rec, _sk('rca_layer', 'rca', 'root_cause_category'))
        if rc_cat:
            root_cause_categories[rc_cat] += 1

        reoc = _fv(rec, _sk('rca_layer', 'rca', 'reoccurrence'))
        if reoc:
            reoccurrence[reoc] += 1

        risk = _fv(rec, _sk('rca_layer', 'rca', 'ticket_risk_level'))
        effectiveness = _fv(rec, _sk('improvement_layer', 'closure', 'resolution_effectiveness'))
        if effectiveness:
            resolution_effectiveness[effectiveness] += 1
            with_effectiveness += 1
            if effectiveness == 'Permanent Fix':
                permanent_fix += 1

        res_cat = _fv(rec, _sk('improvement_layer', 'closure', 'resolution_category'))

        tier1 = _resolve_tier1(rec)
        tier2 = _resolve_tier2(rec)
        if tier1 and risk:
            heatmap[tier1][risk] += 1

        pattern = tier2 or _fv(rec, _sk('rca_layer', 'rca', 'dominant_aging_cause')) or rc_cat
        if pattern and reoc in ('Frequent', 'Chronic', 'Occasional'):
            ps = pattern_stats[pattern]
            ps['count'] += 1
            if reoc == 'Chronic':
                ps['weight'] = ps.get('weight', 0) + 2
            elif reoc == 'Frequent':
                ps['weight'] = ps.get('weight', 0) + 1
            if ps['last_updated'] is None or rec.updated_at > ps['last_updated']:
                ps['last_updated'] = rec.updated_at
                ps['resolution_category'] = res_cat

        if risk in ('Critical', 'High'):
            high_risk_rows.append({
                'ticket_id': _fv(rec, _sk('operational_layer', 'context', 'ticket_id')) or f'INC-{rec.id}',
                'title': _fv(rec, _sk('operational_layer', 'context', 'ticket_title')) or '—',
                'age': age,
                'bucket': bucket,
                'root_cause': rc_cat or '—',
                'reoccurrence': reoc or '—',
                'risk': risk,
                'ola': _fv(rec, _sk('operational_layer', 'governance', 'ola_breach')) or 'No',
            })

    high_risk_rows.sort(key=lambda r: (-r['age'], r['risk'] != 'Critical'))
    high_risk_rows = high_risk_rows[:12]

    ola_pct = round(100 * ola_yes / total, 1) if total else 0
    fix_pct = round(100 * permanent_fix / with_effectiveness, 1) if with_effectiveness else 0

    bucket_order = _aging_bucket_order(aging_buckets)
    aging_bucket_chart = {
        'labels': bucket_order,
        'values': [aging_buckets.get(b, 0) for b in bucket_order],
    }

    eff_labels = _chart_labels_from_data(CLOSURE_RESOLUTION_EFFECTIVENESS_OPTIONS, resolution_effectiveness)
    resolution_chart = {
        'labels': eff_labels,
        'values': [resolution_effectiveness.get(l, 0) for l in eff_labels],
    }

    reoc_labels = _chart_labels_from_data(RCA_REOCCURRENCE_OPTIONS, reoccurrence)
    reoccurrence_chart = {
        'labels': reoc_labels,
        'values': [reoccurrence.get(l, 0) for l in reoc_labels],
    }

    top_causes = root_cause_categories.most_common(10)
    root_cause_chart = {
        'labels': [c[0] for c in top_causes],
        'values': [c[1] for c in top_causes],
    }

    owner_chart = {
        'labels': [o[0] for o in aging_owners.most_common(8)],
        'values': [o[1] for o in aging_owners.most_common(8)],
    }

    heatmap_categories = _ordered_heatmap_categories(heatmap)
    heatmap_risk_cols = _ordered_heatmap_risks(heatmap)

    heatmap_max = 1
    for cat in heatmap_categories:
        for risk_col in heatmap_risk_cols:
            heatmap_max = max(heatmap_max, heatmap[cat][risk_col])

    heatmap_rows = []
    for cat in heatmap_categories:
        row = {
            'category': cat,
            'label_fa': CATEGORY_LABEL_FA.get(cat, cat),
            'cells': [],
            'total': 0,
        }
        for risk_col in heatmap_risk_cols:
            v = heatmap[cat][risk_col]
            row['cells'].append({
                'column': risk_col,
                'column_fa': RISK_LABEL_FA.get(risk_col, risk_col),
                'value': v,
                'intensity': round(v / heatmap_max, 3) if heatmap_max else 0,
            })
            row['total'] += v
        heatmap_rows.append(row)

    now = timezone.now()
    recurrence_rows = []
    for pattern, ps in sorted(
        pattern_stats.items(),
        key=lambda x: (-x[1].get('weight', x[1]['count']), -x[1]['count']),
    )[:8]:
        last = ps.get('last_updated')
        if last:
            delta = now - last
            if delta.days >= 7:
                last_text = f'{delta.days // 7} weeks ago'
            elif delta.days >= 1:
                last_text = f'{delta.days} days ago'
            else:
                last_text = 'Today'
        else:
            last_text = '—'
        prev = PREVENTIVE_FROM_RESOLUTION.get(ps.get('resolution_category', ''), 'Pending')
        recurrence_rows.append({
            'pattern': pattern,
            'frequency': ps['count'],
            'last_occurrence': last_text,
            'preventive': prev,
            'preventive_key': prev.lower().replace(' ', '-'),
            'preventive_fa': PREVENTIVE_FA.get(prev, prev),
        })

    overall_insight = build_overall_insights(
        total, aging_over_30, ola_pct, fix_pct,
        root_cause_categories, reoccurrence, resolution_effectiveness,
    )

    return {
        'total_tickets': total,
        'aging_over_30': aging_over_30,
        'ola_breach_count': ola_yes,
        'ola_breach_pct': ola_pct,
        'permanent_fix_pct': fix_pct,
        'aging_bucket_chart': aging_bucket_chart,
        'resolution_chart': resolution_chart,
        'reoccurrence_chart': reoccurrence_chart,
        'root_cause_chart': root_cause_chart,
        'aging_owner_chart': owner_chart,
        'heatmap_rows': heatmap_rows,
        'heatmap_columns': heatmap_risk_cols,
        'heatmap_risk_columns': [
            {'key': k, 'label': k, 'label_fa': RISK_LABEL_FA.get(k, k)}
            for k in heatmap_risk_cols
        ],
        'high_risk_rows': high_risk_rows,
        'recurrence_rows': recurrence_rows,
        'chart_palette': DASHBOARD_CHART_PALETTE,
        'chart_themes': dashboard_chart_themes_for_client(),
        'overall_insight': overall_insight,
        'systems': DASHBOARD_SYSTEMS,
        'category_labels_fa': CATEGORY_LABEL_FA,
        'org_drill_levels': ORG_DRILL_LEVELS,
        'records': [build_dashboard_record_row(rec) for rec in records],
        'chart_filter_dims': {
            'aging_bucket': bucket_order,
            'resolution_effectiveness': eff_labels,
            'reoccurrence': reoc_labels,
            'ticket_risk_level': ['Critical', 'High', 'Medium', 'Low', 'نامشخص'],
        },
        'preventive_fa': PREVENTIVE_FA,
        'preventive_from_resolution': PREVENTIVE_FROM_RESOLUTION,
        'heatmap_category_rows': heatmap_categories,
        'deferred': False,
    }


def build_drilldown_api_response(category='', risk='', org_filters=None, **org_kwargs):
    """JSON payload for AJAX drill-down."""
    records = list(iter_dashboard_records())
    org_filters = parse_org_filters(org_filters, **org_kwargs)
    drill = build_heatmap_drilldown(records, category, risk, org_filters)
    drill['success'] = True
    drill['chart_palette'] = DASHBOARD_CHART_PALETTE  # legacy; client uses local theme
    return drill


def _rand_duration_hm(rng, max_hours=48):
    return f'{rng.randint(0, max_hours)}:{rng.randint(0, 59):02d}'


def _demo_choice(rng, options, weights=None):
    if not options:
        return ''
    if weights and len(weights) == len(options):
        return rng.choices(options, weights=weights)[0]
    return rng.choice(options)


def _build_demo_org(index, rng):
    """Organization block — all Context org fields always populated."""
    office = rng.choice(DEMO_GENERAL_OFFICES)
    main_dept = rng.choice(DEMO_MAIN_DEPARTMENTS)
    dept = rng.choice(DEMO_DEPARTMENTS)
    return {
        'office': office,
        'main_dept': main_dept,
        'dept': dept,
        'manager': rng.choice(DEMO_MANAGERS),
        'processor': rng.choice(DEMO_PROCESSORS),
        'phase': rng.choice(DEMO_CURRENT_PHASES),
    }


def _build_demo_context(index, rng):
    """Coherent shared values for one demo ticket (all layers)."""
    age = rng.choices(
        [rng.randint(1, 7), rng.randint(8, 15), rng.randint(16, 30), rng.randint(31, 55)],
        weights=[25, 20, 25, 30],
    )[0]
    today = timezone.now().date()
    create_date = (today - timedelta(days=age)).isoformat()
    first_aging = (today - timedelta(days=max(0, age - rng.randint(0, min(5, age))))).isoformat()
    tier1 = rng.choice(list(ROOT_CAUSE_TYPE_CASCADE.keys()))
    tier2 = rng.choice(ROOT_CAUSE_TYPE_CASCADE[tier1])
    rc_cat = rng.choice(RCA_ROOT_CAUSE_CATEGORY_OPTIONS)
    owner = _demo_choice(rng, list(CLOSURE_RESOLUTION_OWNERSHIP_OPTIONS))
    title = rng.choice(DEMO_RCA_PATTERNS) if index % 4 == 0 else rng.choice(DEMO_TICKET_TITLES)
    org = _build_demo_org(index, rng)

    return {
        'index': index,
        'age': age,
        'step_age': str(rng.randint(0, age)),
        'bucket': _age_to_bucket(age),
        'create_date': create_date,
        'first_aging_date': first_aging,
        'system': rng.choice(DASHBOARD_SYSTEMS),
        'tier1': tier1,
        'tier2': tier2,
        'rc_cat': rc_cat,
        'risk': _demo_choice(rng, RCA_TICKET_RISK_LEVEL_OPTIONS, [15, 30, 35, 20]),
        'reoc': _demo_choice(rng, RCA_REOCCURRENCE_OPTIONS, [25, 30, 25, 20]),
        'effectiveness': _demo_choice(
            rng, CLOSURE_RESOLUTION_EFFECTIVENESS_OPTIONS, [35, 25, 20, 10, 10],
        ),
        'res_cat': rng.choice(CLOSURE_RESOLUTION_CATEGORY_OPTIONS),
        'owner': owner,
        'ola': _demo_choice(rng, ['Yes', 'No'], [40, 60]),
        'title': title,
        'office': org['office'],
        'main_dept': org['main_dept'],
        'dept': org['dept'],
        'manager': org['manager'],
        'processor': org['processor'],
        'phase': org['phase'],
        'project': f'Project-{rng.choice(["Alpha", "Beta", "Gamma", "Delta"])}-{index % 50}',
        'aging_detail': rng.choice([
            'Pending vendor documentation',
            'Awaiting customer sign-off on design',
            'Cross-team capacity conflict',
            'OLA review in progress',
            'Security assessment queue',
        ]),
    }


def _demo_value_for_field(layer_key, subtab_key, fld, ctx, rng):
    """Return a non-empty demo value for every form field type."""
    key = fld['key']
    itype = fld.get('input_type', 'text')
    opts = fld.get('default_options') or []

    if key == 'code_project':
        return f'{DEMO_CODE_PREFIX}{ctx["index"]:04d}'
    if key == 'ticket_id':
        return f'INC-{100400 + ctx["index"]}'
    if key == 'ticket_title':
        return ctx['title']
    if key in ('infra_domain_category', 'domain_category'):
        return ctx['system']
    if key == 'project_name':
        return ctx['project']
    if key == 'create_date':
        return ctx['create_date']
    if key == 'first_aging_detection_date':
        return ctx['first_aging_date']
    if key == 'age':
        return str(ctx['age'])
    if key == 'step_age_group_day':
        return ctx['step_age']
    if key == 'aging_bucket':
        return ctx['bucket']
    if key in ('originator_general_office', 'general_office'):
        return ctx['office']
    if key in ('provider_general_office', 'main_department'):
        return ctx['main_dept']
    if key in ('assigned_team', 'department'):
        return ctx['dept']
    if key in ('originator_manager', 'manager'):
        return ctx['manager']
    if key == 'current_processor':
        return ctx['processor']
    if key == 'current_phase':
        return ctx['phase']
    if key == 'aging_reason_detail':
        return ctx['aging_detail']
    if key == 'root_cause_type_tier1':
        return ctx['tier1']
    if key == 'root_cause_type_tier2':
        return ctx['tier2']
    if key == 'root_cause_category':
        return ctx['rc_cat']
    if key == 'dominant_aging_cause':
        return ctx['rc_cat']
    if key == 'reoccurrence':
        return ctx['reoc']
    if key == 'ticket_risk_level':
        return ctx['risk']
    if key == 'resolution_effectiveness':
        return ctx['effectiveness']
    if key == 'resolution_category':
        return ctx['res_cat']
    if key == 'resolution_ownership':
        return ctx['owner']
    if key == 'aging_owner':
        return ctx['owner']
    if key == 'ola_breach':
        return ctx['ola']

    if itype == 'select':
        if key == 'first_aging_trigger':
            return _demo_choice(rng, RCA_FIRST_AGING_TRIGGER_OPTIONS)
        if key == 'final_blocking_cause':
            return _demo_choice(rng, CLOSURE_FINAL_BLOCKING_CAUSE_OPTIONS)
        if key == 'resolution_type':
            return _demo_choice(rng, CLOSURE_RESOLUTION_TYPE_OPTIONS)
        return _demo_choice(rng, opts) if opts else f'Demo-{key}-{ctx["index"]}'

    if itype == 'number':
        if key in ('jump_count', 'park_count', 'technical_inquiry_count'):
            return str(rng.randint(0, 15))
        return str(rng.randint(1, 120))

    if itype in ('date', 'date_readonly'):
        return ctx['create_date']

    if itype == 'duration_hm':
        return _rand_duration_hm(rng)

    return f'Demo {key} #{ctx["index"]}'


def build_demo_field_values(index, rng):
    """Populate every Ticket Analysis field across Operational, RCA, and Improvement layers."""
    ctx = _build_demo_context(index, rng)
    field_values = {}
    for layer_key, subtab_key, fld in iter_ticket_analysis_fields():
        storage_key = _sk(layer_key, subtab_key, fld['key'])
        if storage_key in field_values:
            continue
        value = _demo_value_for_field(layer_key, subtab_key, fld, ctx, rng)
        if value is not None and str(value).strip() != '':
            field_values[storage_key] = str(value).strip()
    return field_values


def seed_demo_records(count=200, clear_demo=False, user=None):
    """Insert demo TicketAnalysis rows. Returns number created."""
    import random

    from .models import TicketAnalysis

    if clear_demo:
        TicketAnalysis.objects.filter(code_project__startswith=DEMO_CODE_PREFIX).delete()

    existing = TicketAnalysis.objects.filter(code_project__startswith=DEMO_CODE_PREFIX).count()
    to_create = max(0, count - existing)
    if to_create == 0:
        return 0

    rng = random.Random(42)
    start = existing + 1
    now = timezone.now()
    created_n = 0
    for i in range(start, start + to_create):
        fv = build_demo_field_values(i, rng)
        code = fv[_sk('operational_layer', 'context', 'code_project')]
        ticket_id = fv[_sk('operational_layer', 'context', 'ticket_id')]
        days_ago = rng.randint(0, 45)
        updated = now - timedelta(days=days_ago, hours=rng.randint(0, 23))
        rec = TicketAnalysis(
            code_project=code,
            ticket_id=ticket_id,
            field_values=fv,
            created_by=user,
            updated_by=user,
        )
        rec.save()
        TicketAnalysis.objects.filter(pk=rec.pk).update(updated_at=updated, created_at=updated)
        created_n += 1
    return created_n
