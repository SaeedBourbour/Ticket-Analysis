"""Copy a Service Map design from one service onto another."""
from __future__ import annotations

import copy
import uuid
from typing import Any

from .design_ocr import _load_design_payload
from .models import ServiceDesignArtifact
from .permissions import get_user_service_list_filter, user_can_view_service


def _graphs_of(service_code: str) -> list[dict[str, Any]]:
    payload = _load_design_payload(service_code)
    graphs = payload.get('graphs') or []
    if graphs:
        return [g for g in graphs if isinstance(g, dict) and g.get('id')]
    nodes = payload.get('nodes') or []
    if nodes:
        return [{
            'id': 'design-1',
            'title': 'Design 1',
            'index': 1,
            'nodes': nodes,
            'edges': payload.get('edges') or [],
            'layout': payload.get('layout') or 'spatial',
            'stats': payload.get('stats') or {},
        }]
    return []


def list_design_source_services(user, *, query: str = '', exclude_code: str = '', limit: int = 30) -> list[dict[str, Any]]:
    """Services the user can view that already have at least one Service Map design."""
    from .models import CodeProj

    q = (query or '').strip()
    exclude = (exclude_code or '').strip()
    allowed = get_user_service_list_filter(user)
    qs = CodeProj.objects.filter(is_deleted=False, deleted_at__isnull=True).select_related('service')
    if allowed is not None:
        qs = qs.filter(final_code__in=list(allowed))
    if exclude:
        qs = qs.exclude(final_code=exclude)
    if q:
        from django.db.models import Q
        qs = qs.filter(
            Q(final_code__icontains=q)
            | Q(service__service_name__icontains=q)
        )
    codes = list(qs.order_by('final_code').values_list('final_code', 'service__service_name')[:200])
    if not codes:
        return []
    ready_codes = set(
        ServiceDesignArtifact.objects.filter(
            service_code__in=[c[0] for c in codes],
            status=ServiceDesignArtifact.STATUS_READY,
        ).values_list('service_code', flat=True)
    )
    out = []
    for code, name in codes:
        if code not in ready_codes:
            continue
        graphs = _graphs_of(code)
        if not graphs:
            continue
        out.append({
            'final_code': code,
            'service_name': name or '',
            'graph_count': len(graphs),
        })
        if len(out) >= limit:
            break
    return out


def list_design_graphs_for_service(user, service_code: str) -> list[dict[str, Any]]:
    code = (service_code or '').strip()
    if not code or not user_can_view_service(user, code):
        return []
    rows = []
    for graph in _graphs_of(code):
        if graph.get('is_drilldown'):
            continue
        nodes = graph.get('nodes') or []
        rows.append({
            'id': str(graph.get('id')),
            'title': str(graph.get('title') or graph.get('id')),
            'node_count': len(nodes),
            'edge_count': len(graph.get('edges') or []),
        })
    return rows


def _descendant_ids(graphs: list[dict[str, Any]], root_id: str) -> set[str]:
    wanted = {root_id}
    changed = True
    while changed:
        changed = False
        for graph in graphs:
            gid = str(graph.get('id') or '')
            parent = str(graph.get('parent_graph_id') or '')
            if gid and parent in wanted and gid not in wanted:
                wanted.add(gid)
                changed = True
    return wanted


def import_design_graph(*, target_code: str, source_code: str, graph_id: str) -> dict[str, Any]:
    target = (target_code or '').strip()
    source = (source_code or '').strip()
    gid = (graph_id or '').strip()
    if not target or not source or not gid:
        raise ValueError('service code and design are required')
    if target == source:
        raise ValueError('choose a design from another service')

    source_graphs = _graphs_of(source)
    root = next((g for g in source_graphs if str(g.get('id')) == gid), None)
    if root is None:
        raise ValueError('design not found on the source service')

    wanted = _descendant_ids(source_graphs, gid)
    selected = [g for g in source_graphs if str(g.get('id')) in wanted]
    id_map = {str(g.get('id')): f"imp-{uuid.uuid4().hex[:10]}" for g in selected}

    agg = ServiceDesignArtifact.objects.filter(
        service_code=target, source_doc_type='_aggregate'
    ).first()
    design = {}
    if agg and isinstance(agg.design_json, dict):
        design = copy.deepcopy(agg.design_json)
    graphs = list(design.get('graphs') or [])
    if not graphs and (design.get('nodes') or []):
        graphs = [{
            'id': 'design-1',
            'title': 'Design 1',
            'index': 1,
            'nodes': design.get('nodes') or [],
            'edges': design.get('edges') or [],
            'layout': design.get('layout') or 'spatial',
            'stats': design.get('stats') or {},
        }]

    imported_root_id = id_map[gid]
    for graph in selected:
        cloned = copy.deepcopy(graph)
        old_id = str(cloned.get('id'))
        cloned['id'] = id_map[old_id]
        parent = str(cloned.get('parent_graph_id') or '')
        if parent and parent in id_map:
            cloned['parent_graph_id'] = id_map[parent]
        elif old_id != gid:
            cloned['parent_graph_id'] = imported_root_id
        title = str(cloned.get('title') or old_id)
        if old_id == gid:
            cloned['title'] = f'{title} (from {source})'[:160]
        cloned['copied_from_service'] = source
        cloned['copied_from_graph_id'] = old_id
        cloned['index'] = len(graphs) + 1
        graphs.append(cloned)

    active = next(g for g in graphs if g.get('id') == imported_root_id)
    design['graphs'] = graphs
    design['active_graph_id'] = imported_root_id
    design['nodes'] = active.get('nodes') or []
    design['edges'] = active.get('edges') or []
    design['layout'] = active.get('layout') or 'spatial'
    design['stats'] = {
        **(design.get('stats') or {}),
        'node_count': len(design['nodes']),
        'edge_count': len(design['edges']),
        'graph_count': len(graphs),
    }

    if not agg:
        agg = ServiceDesignArtifact(
            service_code=target,
            source_doc_type='_aggregate',
        )
    agg.design_json = design
    agg.status = ServiceDesignArtifact.STATUS_READY
    agg.error_message = ''
    agg.save()
    return {
        'graph_id': imported_root_id,
        'title': active.get('title'),
        'graph_count': len(graphs),
        'imported_graphs': len(selected),
    }
