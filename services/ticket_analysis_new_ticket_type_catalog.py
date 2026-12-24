"""
Canonical ticket-type + request-type catalog for TAN detail views / filters.

TicketType  = short code on ticket id (NR, DBR, …)
TicketTypeName / ServiceCatalog = business names from operations.
RequestType = normalized label shown in VW_tan_Ticket_* (FORMCONF raw → canonical).
"""
from __future__ import annotations

import re
from typing import Iterable

# code → (ServiceCatalog, TicketTypeName)
TICKET_TYPE_META: dict[str, tuple[str, str]] = {
    'AI': ('Infra AI Service', 'Infra AI Service'),
    'CDA': ('CDA Requests', 'CDA'),
    'DBR': ('Database Requests', 'Database Requests'),
    'DC': ('DC Requests', 'DC'),
    'DCIM': ('DCIM Requests', 'DCIM Requests'),
    'DR': ('DR Requests', 'DR'),
    'HDR': ('Help Desk', 'Help Desk'),
    'IGM': ('Infra General Request', 'Infra General Request'),
    'IPBB': ('IPBB Requests', 'IPBB'),
    'IRM': ('Resource Requests', 'Resource'),
    'NR': ('Network Request', 'Network Request'),
    'NSI': ('Equipment Installation', 'Equipment Installation'),
    'OPS': ('OpenShift Request', 'OpenShift Request'),
    'OCP': ('OpenShift Request', 'OpenShift Request'),
    'OS': ('OS Requests', 'OS'),
    'OSR': ('Operational Service Requests', 'Operational Service'),
    'PMP': ('PMP Requests', 'PMP'),
    'PMR': ('Physical Machine Requests', 'Physical Machine'),
    'PRJ': ('Project Requests', 'Project'),
    'PSB': ('PSB Requests', 'PSB'),
    'PSR': ('Platform Service Requests', 'Platform Service'),
    'RA': ('RA Requests', 'RA'),
    'SCM': ('SCM Requests', 'SCM'),
    'SEC': ('Security Requests', 'Security'),
    'STR': ('Storage Requests', 'Storage'),
    'VDI': ('VDI Requests', 'VDI Allocation'),
    'VIR': ('VIR Requests', 'VIR'),
    'VMR': ('VM Requests', 'VM Allocation'),
    'VRA': ('VRA Requests', 'VRA'),
    'WAN': ('WAN Requests', 'WAN'),
    'ZBX': ('Zabbix Requests', 'Zabbix'),
}

# Primary FORMCONF option column per type (logical CSV name).
WORKFLOW_OPTION_COLUMN: dict[str, str] = {
    'NR': 'CNRNETWORKTYPE_',
    'VMR': 'CVMREQUESTTYPE_',
    'PMR': 'CPMRREQUESTTYPE_',
    'VDI': 'CVDIREQUESTTYPE_',
    'OSR': 'COSRREQUESTTYPE_',
    'OPS': 'OPENSHIFTRREQUESTTYPE_',
    'OCP': 'OPENSHIFTRREQUESTTYPE_',  # ticket id MCI-OCP-* uses WFOPS datasource
    'PMP': 'CPMPREQUESTTYPE_',
    'DBR': 'CDBRREQUESTTYPE_',
    'DR': 'CDRREQUESTTYP_',
    'IGM': 'IGRREQUESTTYPEOPTION_',
    'ZBX': 'CZBXREQUESTTYPE_',
    'DCIM': 'CDCIMREQTYP_',
    'HDR': 'CHDRREQTYPE_',
    'NSI': 'CNSIDOMAIN_',
}

# Types with a fixed single request type (no option column / catalog is the type itself).
FIXED_REQUEST_TYPE: dict[str, str] = {
    'AI': 'LLM Service',
}

NR_DEFAULT_POLICY_COLUMN = 'CNRNETWORKPROCESS_'

# Canonical request labels (user / ops list). Order = preferred filter order.
REQUEST_TYPE_OPTIONS_BY_TICKET_TYPE: dict[str, list[str]] = {
    'AI': [
        'LLM Service',
    ],
    'DBR': [
        'Kill Session',
        'Shrink Datafile',
        'Create DB User',
        'Grant Privilege',
        'Table Space',
        'DB General Request',
        'Create DB Link',
    ],
    'DCIM': [
        'DCIM-Equipment Installation',
        'DCIM-Equipment Dismantle',
        'DCIM-Change Parameter',
        'DCIM-Add Or Delete Setting',
    ],
    'HDR': [
        'Cabling',
        'DC Node Activation',
        'VOIP',
        'Lock System',
        'Cable Request',
        'Connecting To Domain Issue',
        'User Network Issues',
        'LAN Active',
    ],
    'IGM': [
        'Windows',
        'Dongle Activation - Deactivation',
        'OS server security',
        'Keyhan MAC Binding',
        'Linux General Request',
        'Linux_Open Shift',
        'Network General Request',
        'Help Desk',
    ],
    'NR': [
        'Add Or Release Zoning',
        'Default Policy',
        'Outbound Access',
        'Create Or Remove Network Access From Tarigh',
        'Create Or Remove Internet Publish',
        'Create Or Remove Local Publish',
        'Create Or Remove Network Access From Server To Server',
        'IVR Interactive Voice Response',
    ],
    'NSI': [
        'Equipment Installation',
    ],
    'OPS': [
        'OCP Openshift Issues',
        'OSP Create Openshift User',
        'OCP Openshift Ingress And Egress IP',
        'OCP OpenShift And Kuber Resource',
        'OCP Openshift Backup Restore',
    ],
    'OCP': [
        'OCP Openshift Issues',
        'OSP Create Openshift User',
        'OCP Openshift Ingress And Egress IP',
        'OCP OpenShift And Kuber Resource',
        'OCP Openshift Backup Restore',
    ],
    'VMR': [
        'VM Allocation',
        'VM Modification',
        'VM OS Upgrade',
        'VM Release',
    ],
    'PMR': [
        'Device Transfer',
        'Increase Physical Storage',
        'Network Equipment Power off and Reinstallation',
        'Physical Server',
        'Physical Server Modification',
        'Power off and Release Server_ Dismantle',
        'Rack Reservation_Colocation',
    ],
    'OSR': [
        'Add to Repository',
        'Audit Access for Security Team',
        'FreeIPA User and Grant Root Access',
        'PAM Access',
        'PAM Issues',
        'Static Root Password',
    ],
    'PSR': [
        'Rack Reservation_Colocation',
        'Physical Server',
        'Physical Server Modification',
        'Power Off And Release Server_Dismantle',
        'Installing Network Equipment Or Portplan Modification',
        'Network Equipment Power Off And Reinstallation',
        'Device Transfer',
        'Increase Physical Storage',
    ],
    'VDI': [
        'Internal VDI Request',
        'VDI Account Reset Pass',
        'VDI Tools Issue',
        'Create VDI Account',
        'Access From VDI Source',
        'Enable VDI Account',
        'VDI Connection Problem',
        'Temporary VM',
    ],
    'PMP': [
        'Add Server to PMP',
        'PMP Issues',
        'Access Users to Servers in PMP',
        'Add DB to ArcSight',
        'PAM Issues',
    ],
    'DR': [
        'Dongle Activation - Deactivation',
        'Keyhan Binding',
        'APN Activation',
        'Dongle Dual Access',
        'Edit Dongle Configuration',
    ],
    'ZBX': [
        'Add or Remove Item or Trigger',
        'Contact List Notification',
        'Create User and Access Management',
        'Add Service Log Monitoring',
    ],
}

# Raw FORMCONF / legacy labels → canonical (matched after normalize).
# First match wins within a ticket type.
_REQUEST_TYPE_ALIASES: dict[str, list[tuple[str, tuple[str, ...]]]] = {
    'AI': [
        ('LLM Service', ('llm service', 'llm', 'infra ai')),
    ],
    'DBR': [
        ('Kill Session', ('kill session',)),
        ('Shrink Datafile', ('shrink datafile', 'shrink')),
        ('Create DB User', ('create db user',)),
        ('Grant Privilege', ('grant privilege',)),
        ('Table Space', ('table space', 'tablespace')),
        ('DB General Request', ('db general request', 'general request')),
        ('Create DB Link', ('create db link',)),
    ],
    'DCIM': [
        ('DCIM-Equipment Installation', ('equipment installation', 'installation - dismantle', 'installation')),
        ('DCIM-Equipment Dismantle', ('equipment dismantle', 'dismantle')),
        ('DCIM-Change Parameter', ('change parameter', 'change paremeter', 'dcim-change')),
        ('DCIM-Add Or Delete Setting', ('add or delete setting', 'add or delete', 'dcim-add')),
    ],
    'HDR': [
        ('Cabling', ('cabling',)),
        ('DC Node Activation', ('dc node activation',)),
        ('VOIP', ('voip',)),
        ('Lock System', ('lock system',)),
        ('Cable Request', ('cable request',)),
        ('Connecting To Domain Issue', ('connecting to domain', 'domain issue')),
        ('User Network Issues', ('user network', 'user software', 'network issues')),
        ('LAN Active', ('lan active',)),
    ],
    'NR': [
        (
            'Create Or Remove Network Access From Server To Server',
            ('server to server', 'server-to-server', 'network access from server'),
        ),
        (
            'Create Or Remove Network Access From Tarigh',
            ('tarigh', 'dongle-tarigh', 'dongle tarigh', 'network access from dongle'),
        ),
        ('Create Or Remove Local Publish', ('local publish',)),
        ('Create Or Remove Internet Publish', ('internet publish',)),
        ('Add Or Release Zoning', ('zoning', 'release zoning', 'add or release zoning')),
        ('Default Policy', ('default policy',)),
        ('Outbound Access', ('outbound access', 'outbound')),
        (
            'IVR Interactive Voice Response',
            ('ivr interactive', 'interactive voice', 'ivr'),
        ),
    ],
    'NSI': [
        (
            'Equipment Installation',
            (
                'equipment installation',
                'core or ipbb',
                'device installation',
                'other domain',
                'colocation',
                'core',
                'ipbb',
            ),
        ),
    ],
    'OPS': [
        ('OCP Openshift Issues', ('open shift issues', 'openshift issues', 'ocp openshift issues')),
        ('OSP Create Openshift User', ('create openshift user', 'osp create', 'create open shift user')),
        (
            'OCP Openshift Ingress And Egress IP',
            ('ingress and egress', 'ingress', 'egress'),
        ),
        (
            'OCP OpenShift And Kuber Resource',
            ('openshift resource', 'kuber resource', 'openshift and kuber', 'openshiftr resource'),
        ),
        ('OCP Openshift Backup Restore', ('backup restore', 'backup', 'restore')),
    ],
    'OCP': [
        ('OCP Openshift Issues', ('open shift issues', 'openshift issues', 'ocp openshift issues')),
        ('OSP Create Openshift User', ('create openshift user', 'osp create', 'create open shift user')),
        (
            'OCP Openshift Ingress And Egress IP',
            ('ingress and egress', 'ingress', 'egress'),
        ),
        (
            'OCP OpenShift And Kuber Resource',
            ('openshift resource', 'kuber resource', 'openshift and kuber', 'openshiftr resource'),
        ),
        ('OCP Openshift Backup Restore', ('backup restore', 'backup', 'restore')),
    ],
    'VMR': [
        ('VM Allocation', ('vm allocation', 'allocation')),
        ('VM Release', ('vm release', 'release vm', 'vm relase')),
        ('VM Modification', ('vm modification', 'modification', 'vm modi')),
        ('VM OS Upgrade', ('os upgrade', 'vm os upgrade', 'operating system upgrade')),
    ],
}

_NORM_RE = re.compile(r'[^a-z0-9]+')


def normalize_match_text(value: str) -> str:
    text = (value or '').casefold().strip()
    return _NORM_RE.sub(' ', text).strip()


def ticket_type_names(code: str) -> tuple[str, str]:
    key = (code or '').strip().upper()
    return TICKET_TYPE_META.get(key, (f'{key} Requests' if key else '', key))


def canonicalize_request_type(ticket_type: str, raw_label: str | None) -> str:
    """Map FORMCONF / free-text label → canonical RequestType for the ticket type."""
    ttype = (ticket_type or '').strip().upper()
    text = (raw_label or '').strip()
    if not text or text.casefold() in {'none', 'null', 'myself'}:
        fixed = FIXED_REQUEST_TYPE.get(ttype)
        return fixed or ''

    allowed = REQUEST_TYPE_OPTIONS_BY_TICKET_TYPE.get(ttype) or []
    allowed_norm = {normalize_match_text(c): c for c in allowed}
    norm = normalize_match_text(text)
    if norm in allowed_norm:
        return allowed_norm[norm]

    for canonical, aliases in _REQUEST_TYPE_ALIASES.get(ttype, []):
        if normalize_match_text(canonical) == norm:
            return canonical
        for alias in aliases:
            an = normalize_match_text(alias)
            if an and (an in norm or norm in an):
                return canonical

    for canonical in allowed:
        cn = normalize_match_text(canonical)
        if cn and (cn in norm or norm in cn):
            return canonical

    return text


def request_type_alias_rows() -> list[tuple[str, str, str]]:
    """
    Rows for SQL dim: (TicketType, AliasNorm, CanonicalLabel).
    Includes exact canonical norms + alias norms.
    """
    rows: list[tuple[str, str, str]] = []
    seen: set[tuple[str, str]] = set()

    def add(ttype: str, alias: str, canonical: str) -> None:
        an = normalize_match_text(alias)
        if not an:
            return
        key = (ttype, an)
        if key in seen:
            return
        seen.add(key)
        rows.append((ttype, an, canonical))

    for ttype, labels in REQUEST_TYPE_OPTIONS_BY_TICKET_TYPE.items():
        for label in labels:
            add(ttype, label, label)
    for ttype, pairs in _REQUEST_TYPE_ALIASES.items():
        for canonical, aliases in pairs:
            add(ttype, canonical, canonical)
            for alias in aliases:
                add(ttype, alias, canonical)
    return rows


def merge_request_type_options(base: dict[str, list[str]] | None = None) -> dict[str, list[str]]:
    """Merge catalog options into an existing options dict (UI filters)."""
    merged = {k: list(v) for k, v in (base or {}).items()}
    for code, labels in REQUEST_TYPE_OPTIONS_BY_TICKET_TYPE.items():
        current = merged.get(code) or []
        seen = {item.casefold() for item in current}
        for label in labels:
            if label.casefold() not in seen:
                current.append(label)
                seen.add(label.casefold())
        merged[code] = current
    return merged


def iter_ticket_type_meta() -> Iterable[tuple[str, str, str]]:
    for code, (catalog, name) in sorted(TICKET_TYPE_META.items()):
        yield code, catalog, name
