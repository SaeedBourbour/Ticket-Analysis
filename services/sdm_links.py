"""SDM (iService) ticket deep-link helpers.

Important: mCatalog is often hosted on ics-reports.mci.ir. Never emit relative
/sdm/... URLs — a reverse proxy may also rewrite Location: https://sdm.mci.ir/...
into /sdm/... which 404s on ics-reports. Always use absolute https://sdm.mci.ir URLs.
"""
from __future__ import annotations

import json
import logging
import re
import ssl
from typing import Optional
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from django.conf import settings

logger = logging.getLogger(__name__)

# Hard-locked origin — do not allow empty/relative overrides that break on ics-reports
_DEFAULT_SDM_ORIGIN = 'https://sdm.mci.ir'


def _sdm_origin() -> str:
    # User-facing links must ALWAYS be sdm.mci.ir (mCatalog runs on ics-reports).
    # Ignore settings overrides that could produce relative or wrong-host URLs.
    return _DEFAULT_SDM_ORIGIN


def _abs(path: str) -> str:
    """Join origin + path; path must start with /sdm/..."""
    p = path if path.startswith('/') else '/' + path
    return _sdm_origin() + p


SDM_QUICK_SEARCH_PROJECT_ID = '1000'


def _quick_search_url() -> str:
    return _abs('/sdm/workflow/query/quick_search_result.jsp')


def _process_view_url() -> str:
    return _abs('/sdm/workflow/process_view.jsp')


def _workflow_form_url() -> str:
    return _abs('/sdm/formconfig/WorkflowFormAll.jsp')


# Legacy aliases (evaluated lazily via properties would be better; keep callables for safety)
def get_sdm_ticket_portal_base_url() -> str:
    return _quick_search_url() + '?'


# Back-compat module attributes used by views/templates (recomputed each access via functions below)
SDM_QUICK_SEARCH_RESULT_URL = _DEFAULT_SDM_ORIGIN + '/sdm/workflow/query/quick_search_result.jsp'
SDM_TICKET_PORTAL_BASE_URL = SDM_QUICK_SEARCH_RESULT_URL + '?'
SDM_PROCESS_VIEW_URL = _DEFAULT_SDM_ORIGIN + '/sdm/workflow/process_view.jsp'
SDM_WORKFLOW_FORM_URL = _DEFAULT_SDM_ORIGIN + '/sdm/formconfig/WorkflowFormAll.jsp'

_PROCESS_ID_RE = re.compile(r'processId=([^&"\'<>\\s]+)', re.IGNORECASE)
# SDM uses both workitemIndex and workItemIndex in different requests
_WORKITEM_RE = re.compile(r'workItemIndex=([^&"\'<>\\s]+)', re.IGNORECASE)


def _normalize_ticket_id(ticket_id: str) -> str:
    from .ticket_analysis_lookup import normalize_ticket_id

    return normalize_ticket_id(ticket_id or '')


def get_stored_sdm_process_refs(ticket_id: str) -> Optional[dict]:
    """Read sdm_process_id / workitem from TicketAnalysis.field_values if present."""
    tid = _normalize_ticket_id(ticket_id)
    if not tid:
        return None
    try:
        from .ticket_analysis_lookup import find_ticket_analysis_record

        rec = find_ticket_analysis_record(tid)
        if not rec:
            return None
        fv = rec.field_values or {}
        pid = (
            (fv.get('operational_layer.context.sdm_process_id') or '')
            or (fv.get('sdm_process_id') or '')
        ).strip()
        if not pid:
            return None
        wi = (
            (fv.get('operational_layer.context.sdm_workitem_index') or '')
            or (fv.get('sdm_workitem_index') or '')
        ).strip()
        return {'process_id': pid, 'workitem_index': wi}
    except Exception:
        logger.exception('get_stored_sdm_process_refs failed for %s', tid)
        return None


def store_sdm_process_refs(ticket_id: str, process_id: str, workitem_index: str = '') -> bool:
    """Persist processId (+ optional workItemIndex) on the TicketAnalysis record."""
    tid = _normalize_ticket_id(ticket_id)
    pid = (process_id or '').strip()
    if not tid or not pid:
        return False
    try:
        from .ticket_analysis_lookup import find_ticket_analysis_record

        rec = find_ticket_analysis_record(tid)
        if not rec:
            return False
        fv = dict(rec.field_values or {})
        fv['operational_layer.context.sdm_process_id'] = pid
        fv['sdm_process_id'] = pid
        wi = (workitem_index or '').strip()
        if wi:
            fv['operational_layer.context.sdm_workitem_index'] = wi
            fv['sdm_workitem_index'] = wi
        rec.field_values = fv
        rec.save(update_fields=['field_values'])
        return True
    except Exception:
        logger.exception('store_sdm_process_refs failed for %s', tid)
        return False


def build_sdm_quick_search_url(ticket_id: str, *, process_status: str = '') -> str:
    """Absolute Quick Search URL on sdm.mci.ir (never relative)."""
    tid = _normalize_ticket_id(ticket_id)
    if not tid:
        return ''
    project_id = str(getattr(settings, 'SDM_QUICK_SEARCH_PROJECT_ID', SDM_QUICK_SEARCH_PROJECT_ID) or '1000')
    payload = {
        'workflowTypeId': '',
        'workflow': '',
        'projectId': project_id,
        'title': '',
        'titleOp': 'Contain',
        'orderId': tid,
        'orderOp': 'Contain',
        'processStatus': process_status if process_status is not None else '',
        'pageNumber': '1',
        'rowCount': '25',
    }
    p_json = json.dumps(payload, ensure_ascii=False, separators=(',', ':'))
    return f'{_quick_search_url()}?p={quote(p_json, safe="")}'


def build_sdm_process_view_url(process_id: str, workitem_index: str = '') -> str:
    """Absolute process_view.jsp (Referer before WorkflowFormAll in SDM Network)."""
    pid = (process_id or '').strip()
    if not pid:
        return ''
    # Exact shape from SDM Network Referer:
    # process_view.jsp?processId=...&workItemIndex=...&type=main
    parts = [f'processId={quote(pid, safe=":-")}']
    wi = (workitem_index or '').strip()
    if wi:
        parts.append(f'workItemIndex={quote(wi, safe="")}')
    parts.append('type=main')
    return f'{_process_view_url()}?{"&".join(parts)}'


def build_sdm_workflow_form_url(process_id: str) -> str:
    """Absolute WorkflowFormAll.jsp — final ticket detail page (Network Request URL)."""
    pid = (process_id or '').strip()
    if not pid:
        return ''
    return f'{_workflow_form_url()}?processId={quote(pid, safe=":-")}&isAuto='


def build_sdm_index_url(process_id: str) -> str:
    """Absolute iService shell URL used by Ticket Analysis New SDM deep links."""
    pid = (process_id or '').strip()
    if not pid:
        return ''
    return f'{_abs("/sdm/_index.jsp")}?processId={quote(pid, safe=":-")}'


def build_sdm_ticket_shell_url(process_id: str, workitem_index: str = '') -> str:
    """
    Open ticket inside iService shell (process_view) so Workflow rows stay clickable.

    WorkflowFormAll alone shows the list but row expand/detail (images 2–3) needs
    the SPA/process_view context — same path SDM uses as Referer before the form.
    """
    return build_sdm_process_view_url(process_id, workitem_index)


def build_sdm_ticket_detail_url(ticket_id: str, *, allow_network_resolve: bool = False) -> str:
    """
    Best absolute URL to open the ticket on sdm.mci.ir.

    Prefer WorkflowFormAll (full ticket + tabs: Basic Info, Workflow Details, …).
    process_view alone often dumps a top-level browser into empty SPA home (sdm/#).
    """
    tid = _normalize_ticket_id(ticket_id)
    if not tid:
        return ''
    refs = get_stored_sdm_process_refs(tid)
    if refs and refs.get('process_id'):
        return build_sdm_workflow_form_url(refs['process_id'])
    if allow_network_resolve:
        return resolve_sdm_ticket_open_url(tid)
    return build_sdm_quick_search_url(tid)


def build_sdm_ticket_url(ticket_id: str) -> str:
    """Href for Ticket Analysis links — ALWAYS https://sdm.mci.ir/... (no network)."""
    return build_sdm_ticket_detail_url(ticket_id, allow_network_resolve=False)


def ensure_sdm_absolute_url(url: str) -> str:
    """Rewrite relative /sdm/... or wrong-host URLs onto https://sdm.mci.ir."""
    u = (url or '').strip()
    if not u:
        return ''
    if u.startswith('https://sdm.mci.ir/'):
        return u
    if u.startswith('http://sdm.mci.ir/'):
        return 'https://' + u[len('http://'):]
    if u.startswith('/sdm/'):
        return _DEFAULT_SDM_ORIGIN + u
    if u.startswith('sdm/'):
        return _DEFAULT_SDM_ORIGIN + '/' + u
    if '://' in u:
        try:
            from urllib.parse import urlsplit, urlunsplit

            parts = urlsplit(u)
            if parts.path.startswith('/sdm/'):
                return urlunsplit(('https', 'sdm.mci.ir', parts.path, parts.query, parts.fragment))
        except Exception:
            pass
    return u


def parse_sdm_process_refs(html: str) -> Optional[dict]:
    if not html:
        return None
    m = _PROCESS_ID_RE.search(html)
    if not m:
        return None
    process_id = m.group(1).strip()
    if not process_id:
        return None
    wi = ''
    mw = _WORKITEM_RE.search(html)
    if mw:
        wi = mw.group(1).strip()
    return {'process_id': process_id, 'workitem_index': wi}


def fetch_sdm_quick_search_html(ticket_id: str, timeout: float = 12.0) -> str:
    url = build_sdm_quick_search_url(ticket_id, process_status='running')
    if not url:
        return ''
    verify_ssl = getattr(settings, 'SDM_REQUEST_VERIFY_SSL', False)
    ctx = ssl.create_default_context() if verify_ssl else ssl._create_unverified_context()
    headers = {
        'User-Agent': 'Mozilla/5.0 (compatible; mCatalog-SDM-Open/1.0)',
        'Accept': 'text/html,application/xhtml+xml;q=0.9,*/*;q=0.8',
    }
    cookie = getattr(settings, 'SDM_RESOLVE_COOKIE', '') or ''
    if cookie:
        headers['Cookie'] = cookie
    req = Request(url, headers=headers, method='GET')
    try:
        with urlopen(req, timeout=timeout, context=ctx) as resp:
            raw = resp.read()
            charset = (resp.headers.get_content_charset() or 'utf-8').strip() or 'utf-8'
            return raw.decode(charset, errors='replace')
    except (HTTPError, URLError, TimeoutError, OSError) as exc:
        logger.info('SDM quick search fetch failed for %s: %s', ticket_id, exc)
        url2 = build_sdm_quick_search_url(ticket_id, process_status='')
        if url2 and url2 != url:
            try:
                req2 = Request(url2, headers=headers, method='GET')
                with urlopen(req2, timeout=timeout, context=ctx) as resp:
                    return resp.read().decode('utf-8', errors='replace')
            except (HTTPError, URLError, TimeoutError, OSError) as exc2:
                logger.info('SDM quick search retry failed for %s: %s', ticket_id, exc2)
        return ''


def resolve_sdm_ticket_open_url(ticket_id: str) -> str:
    """
    Best absolute URL for opening a ticket.

    Prefer WorkflowFormAll (ticket + tabs) when processId is known/resolved;
    else absolute Quick Search on sdm.mci.ir.
    """
    tid = _normalize_ticket_id(ticket_id)
    if not tid:
        return ''

    refs = get_stored_sdm_process_refs(tid)
    if refs and refs.get('process_id'):
        return build_sdm_workflow_form_url(refs['process_id'])

    enabled = getattr(settings, 'SDM_RESOLVE_ENABLED', True)
    if enabled:
        html = fetch_sdm_quick_search_html(tid)
        parsed = parse_sdm_process_refs(html) if html else None
        if parsed and parsed.get('process_id'):
            store_sdm_process_refs(tid, parsed['process_id'], parsed.get('workitem_index') or '')
            return build_sdm_workflow_form_url(parsed['process_id'])

    return build_sdm_quick_search_url(tid)
