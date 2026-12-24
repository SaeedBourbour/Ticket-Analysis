""" Backward-compatible shim — {% load ticket_analysis_extras %} on older deploys."""
from django import template
from django.utils.html import format_html

from services.sdm_links import build_sdm_ticket_url, ensure_sdm_absolute_url

register = template.Library()


@register.simple_tag
def ticket_id_sdm_link(ticket_id, css_class='ta-ticket-id-link'):
    """Render Ticket ID as external SDM link (new tab) — host ALWAYS sdm.mci.ir."""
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
