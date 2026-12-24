"""Read path for TAN joins: relational SQL tables or legacy raw_row JSON."""
from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from django.db.models import Q

from .models import TicketAnalysisNewRawRow
from .ticket_analysis_new_relational import iter_payloads, use_relational_storage


def iter_source_payloads(
    batch_id: str,
    source_name: str,
    *,
    process_ids: set[str] | None = None,
) -> Iterable[dict[str, Any]]:
    source_key = source_name.removesuffix('.csv') if source_name.endswith('.csv') else source_name
    if use_relational_storage():
        yield from iter_payloads(source_key, process_ids=process_ids)
        return
    qs = TicketAnalysisNewRawRow.objects.filter(batch_id=batch_id, source_name=source_key)
    if process_ids is not None:
        if not process_ids:
            return
        chunk = 350
        pid_list = [p for p in process_ids if p]
        scoped_q = Q()
        for offset in range(0, len(pid_list), chunk):
            for pid in pid_list[offset : offset + chunk]:
                scoped_q |= Q(payload__PROCESSID=pid) | Q(payload__PROCESSID__iexact=pid)
        qs = qs.filter(scoped_q)
    for row in qs.iterator(chunk_size=2000):
        if isinstance(row.payload, dict):
            yield row.payload
