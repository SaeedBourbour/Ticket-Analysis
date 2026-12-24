"""
Discover and handle WF datasource CSV exports (TBL_WF*_DATASOURCE.csv).

New ticket types (ZBX, PMP, …) appear on SFTP without code changes when they follow
the same naming pattern as existing SDM exports.
"""
from __future__ import annotations

import os
import re
from typing import Iterable

from .ticket_analysis_new_relational import canonical_source_csv

WF_DATASOURCE_CSV_RE = re.compile(r'^TBL_WF([A-Z0-9]+)_DATASOURCE\.csv$', re.IGNORECASE)

# Insert discovered datasource files after this anchor in import order.
_DATASOURCE_ORDER_ANCHOR = 'TBL_WFOPS_DATASOURCE.csv'

# Explicit stems required for VW_TAN_PBI_WORKFLOW_STEPS_ALL (ops inventory).
REQUIRED_WF_DATASOURCE_STEMS: tuple[str, ...] = (
    'TBL_WFAI_DATASOURCE',
    'TBL_WFCDA_DATASOURCE',
    'TBL_WFDBR_DATASOURCE',
    'TBL_WFDC_DATASOURCE',
    'TBL_WFDCIM_DATASOURCE',
    'TBL_WFDR_DATASOURCE',
    'TBL_WFHDR_DATASOURCE',
    'TBL_WFIGM_DATASOURCE',
    'TBL_WFIPBB_DATASOURCE',
    'TBL_WFIRM_DATASOURCE',
    'TBL_WFNR_DATASOURCE',
    'TBL_WFNSI_DATASOURCE',
    'TBL_WFOPS_DATASOURCE',
    'TBL_WFOS_DATASOURCE',
    'TBL_WFOSR_DATASOURCE',
    'TBL_WFPMP_DATASOURCE',
    'TBL_WFPMR_DATASOURCE',
    'TBL_WFPRJ_DATASOURCE',
    'TBL_WFPSB_DATASOURCE',
    'TBL_WFPSR_DATASOURCE',
    'TBL_WFRA_DATASOURCE',
    'TBL_WFSCM_DATASOURCE',
    'TBL_WFSEC_DATASOURCE',
    'TBL_WFSTR_DATASOURCE',
    'TBL_WFVDI_DATASOURCE',
    'TBL_WFVIR_DATASOURCE',
    'TBL_WFVMR_DATASOURCE',
    'TBL_WFVRA_DATASOURCE',
    'TBL_WFWAN_DATASOURCE',
    'TBL_WFZBX_DATASOURCE',
)


def is_wf_datasource_csv(filename: str) -> bool:
    name = canonical_source_csv((filename or '').strip())
    return bool(WF_DATASOURCE_CSV_RE.match(name))


def ticket_type_from_datasource_csv(filename: str) -> str:
    name = canonical_source_csv((filename or '').strip())
    match = WF_DATASOURCE_CSV_RE.match(name)
    if not match:
        return ''
    code = (match.group(1) or '').upper()
    return 'OPS' if code == 'OCP' else code


def stem_from_storage_object(table_name: str) -> str | None:
    """Map dbo.tan_sftp_TBL_WFZBX_DATASOURCE or TBL_WFZBX_DATASOURCE → stem."""
    raw = (table_name or '').strip()
    if not raw:
        return None
    if raw.casefold().startswith('tan_sftp_'):
        raw = raw[len('tan_sftp_'):]
    upper = raw.upper()
    if upper.startswith('TBL_WF') and upper.endswith('_DATASOURCE'):
        return raw
    return None


def discover_wf_datasource_csvs(names: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in names:
        canonical = canonical_source_csv(str(item or '').strip())
        if not is_wf_datasource_csv(canonical) or canonical in seen:
            continue
        seen.add(canonical)
        out.append(canonical)
    return sorted(out, key=str.casefold)


def _infer_field_groups(headers: list[str]) -> dict[str, tuple[str, ...]]:
    normalized = [h for h in headers if h]
    upper_map = {h: h.upper() for h in normalized}

    def pick(*predicates) -> tuple[str, ...]:
        chosen: list[str] = []
        for header in normalized:
            u = upper_map[header]
            if any(pred(u) for pred in predicates):
                chosen.append(header)
        return tuple(chosen[:8])

    title = pick(lambda u: u.endswith('TITLE_') or u.endswith('_TITLE'))
    if not title:
        title = pick(lambda u: 'TITLE' in u and 'SUBTITLE' not in u)
    project = pick(
        lambda u: 'PROJECT' in u and ('NAME' in u or 'LIST' in u or 'CUSTOM' in u or u.endswith('PROJECT')),
    )
    request = pick(lambda u: 'REQUEST' in u and ('TYPE' in u or u.endswith('REQUEST_')))
    return {'title': title, 'project': project, 'request': request}


def get_type_source_spec(source_name: str, headers: list[str] | None = None) -> dict | None:
    """Known TYPE_SOURCES entry, or generic spec for TBL_WF*_DATASOURCE.csv."""
    from .ticket_analysis_new_import import TYPE_SOURCES

    canonical = canonical_source_csv(source_name)
    if canonical in TYPE_SOURCES:
        return dict(TYPE_SOURCES[canonical])
    if not is_wf_datasource_csv(canonical):
        return None
    code = ticket_type_from_datasource_csv(canonical)
    inferred = _infer_field_groups(headers or [])
    return {
        'type': code,
        'title': inferred['title'],
        'project': inferred['project'],
        'request': inferred['request'],
    }


def effective_source_order(bundle_filenames: Iterable[str]) -> tuple[str, ...]:
    from .ticket_analysis_new_import import SOURCE_ORDER

    bundle_set = {
        canonical_source_csv(n)
        for n in bundle_filenames
        if not is_encoding_variant_csv(str(n or ''))
    }
    extras = sorted(
        (
            name for name in bundle_set
            if name.lower().endswith('.csv') and name not in SOURCE_ORDER
        ),
        key=str.casefold,
    )
    if not extras:
        return SOURCE_ORDER

    ordered: list[str] = []
    extras_pending = list(extras)
    for name in SOURCE_ORDER:
        ordered.append(name)
        if name == _DATASOURCE_ORDER_ANCHOR and extras_pending:
            ordered.extend(extras_pending)
            extras_pending = []
    if extras_pending:
        anchor = 'NF_SYS_PROCESS_RECORD.csv'
        if anchor in ordered:
            idx = ordered.index(anchor)
            ordered[idx:idx] = extras_pending
        else:
            ordered.extend(extras_pending)
    return tuple(ordered)


def is_encoding_variant_csv(filename: str) -> bool:
    """True for SFTP encoding duplicates like NF_SYS_PROCESS_RECORD_utf8.csv.

    These sit beside the real CSVs on the server and must not be downloaded or
    validated — they are not part of Ticket Analysis New source contract.
    """
    name = str(filename or '').strip()
    if not name.lower().endswith('.csv'):
        return False
    stem = name[:-4]
    while stem.lower().endswith('.csv'):
        stem = stem[:-4]
    lowered = stem.lower()
    return any(
        lowered.endswith(suffix)
        for suffix in ('_utf8', '_utf-8', '_utf16', '_utf-16')
    )


def sftp_files_to_download(remote_names: Iterable[str]) -> list[str]:
    """Required core CSVs plus every CSV present on SFTP.

    SDM adds datasource/lookup exports over time. Downloading only the historic
    allow-list silently loses those tables, so the bundle is intentionally
    open-ended while the core contract remains mandatory.

    Encoding-suffix copies (*_utf8.csv, *_utf-8.csv, …) are ignored.
    """
    from .ticket_analysis_new_sftp import EXPECTED_CSV_FILES

    names = {
        str(name).strip()
        for name in remote_names
        if str(name).strip().lower().endswith('.csv')
        and not is_encoding_variant_csv(str(name).strip())
    }
    missing_core = [name for name in EXPECTED_CSV_FILES if name not in names]
    if missing_core:
        raise FileNotFoundError('Required SFTP files are missing: ' + ', '.join(missing_core))
    core = list(EXPECTED_CSV_FILES)
    extras = sorted((name for name in names if name not in core), key=str.casefold)
    return core + extras


def datasource_specs_from_type_sources() -> tuple[tuple[str, str, tuple[str, ...]], ...]:
    from .ticket_analysis_new_import import TYPE_SOURCES

    rows: list[tuple[str, str, tuple[str, ...]]] = []
    for csv_name, meta in TYPE_SOURCES.items():
        stem = csv_name[:-4]
        rows.append((stem, meta['type'], tuple(meta.get('title') or ())))
    return tuple(rows)


def datasource_specs_for_deploy(*, existing_tables: set[str] | None = None) -> tuple[tuple[str, str, tuple[str, ...]], ...]:
    """
    Union of configured TYPE_SOURCES, REQUIRED_WF_DATASOURCE_STEMS, and any
    TBL_WF*_DATASOURCE table already on WF.
    """
    by_stem: dict[str, tuple[str, str, tuple[str, ...]]] = {}
    for stem, ticket_type, title_cols in datasource_specs_from_type_sources():
        by_stem[stem.upper()] = (stem, ticket_type, title_cols)

    # Always register the ops-required inventory (skipped later if table absent).
    for stem in REQUIRED_WF_DATASOURCE_STEMS:
        key = stem.upper()
        if key in by_stem:
            continue
        code = ticket_type_from_datasource_csv(f'{stem}.csv')
        if code:
            by_stem[key] = (stem, code, ())

    if existing_tables:
        from .ticket_analysis_new_relational import effective_title_columns, existing_storage_table

        for table in existing_tables:
            stem = stem_from_storage_object(table)
            if not stem:
                continue
            key = stem.upper()
            resolved = existing_storage_table(f'{stem}.csv') or table
            if key in by_stem:
                stem0, ticket_type, title_cols = by_stem[key]
                by_stem[key] = (
                    stem0,
                    ticket_type,
                    effective_title_columns(resolved, title_cols),
                )
                continue
            code = ticket_type_from_datasource_csv(f'{stem}.csv')
            if code:
                by_stem[key] = (stem, code, effective_title_columns(resolved, ()))

        # Keep only stems that physically exist on this DB.
        present_keys = set()
        for table in existing_tables:
            stem = stem_from_storage_object(table)
            if stem:
                present_keys.add(stem.upper())
                # Also accept tan_sftp_ / bare name variants via resolved storage.
                resolved = existing_storage_table(f'{stem}.csv')
                if resolved:
                    present_keys.add(stem.upper())
        by_stem = {k: v for k, v in by_stem.items() if k in present_keys}

    return tuple(sorted(by_stem.values(), key=lambda item: item[0].casefold()))


def effective_sdm_ticket_types() -> tuple[str, ...]:
    """SDM defaults + configured TYPE_SOURCES + optional TAN_EXTRA_TICKET_TYPES env."""
    from .ticket_analysis_sdm_import import SDM_TICKET_TYPES
    from .ticket_analysis_new_import import TYPE_SOURCES

    types: set[str] = set(SDM_TICKET_TYPES)
    for meta in TYPE_SOURCES.values():
        types.add(str(meta.get('type') or '').upper())
    extra = os.environ.get('TAN_EXTRA_TICKET_TYPES', '')
    for part in extra.split(','):
        code = part.strip().upper()
        if code:
            types.add(code)
    return tuple(sorted(t for t in types if t))


def ticket_type_from_source_table(source_table: str = '', *, ticket_id: str = '', fallback: str = '') -> str:
    stem = stem_from_storage_object(source_table) or (source_table or '').strip()
    if stem:
        code = ticket_type_from_datasource_csv(f'{stem}.csv')
        if code:
            return code
    from .ticket_analysis_lookup import normalize_ticket_id

    parts = normalize_ticket_id(ticket_id).split('-')
    if len(parts) > 2:
        code = parts[1].upper()
        return 'OPS' if code == 'OCP' else code
    return (fallback or '').strip().upper()


def is_inline_relational_datasource(filename: str) -> bool:
    return is_wf_datasource_csv(filename)
