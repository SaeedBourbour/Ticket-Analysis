"""Shared Magic Data delivery + sync constants."""

import re

# Internal key → actual Mediator table name (DB identifiers; not shown in UI)
DELIVERY_ITEM_TYPE_MEDIATOR_TABLES = {
    'irm_phm_id': 'Mediator_IRM_PHM_ID',
    'irm_vm_id': 'Mediator_IRM_VM_ID',
    'rack_dataset_id': 'Mediator_Rack_DataSet_ID',
    'rackunit_id': 'Mediator_RackUnit_ID',
    'vdi_id': 'Mediator_VDI_ID',
    'nr_id': 'Mediator_NR_ID',
    'network_id': 'Mediator_Network_ID',
    'dcim': 'Mediator_DCIM',
    'sdm_key': 'Mediator_SDM_Key',
    'service_description_id': 'Mediator_Service_Description',
    'ipbb_ipam': 'Mediator_IPBB_iPAM',
}

# (key, UI label) — labels must not expose internal IRM naming
DELIVERY_ITEM_TYPE_CHOICES = [
    ('irm_phm_id', 'Physical Machine ID'),
    ('irm_vm_id', 'Virtual Machine ID'),
    ('rack_dataset_id', 'Rack (DataSet) ID'),
    ('rackunit_id', 'Rack Unit ID'),
    ('vdi_id', 'VDI ID'),
    ('nr_id', 'NR ID'),
    ('network_id', 'Network ID'),
    ('dcim', 'DCIM'),
    ('sdm_key', 'SDM Key'),
    ('service_description_id', 'Service Description'),
    ('ipbb_ipam', 'IPBB iPAM'),
]

TABLE_NAME_TO_DELIVERY_TYPE = {
    'IRM_Physical': 'irm_phm_id',
    'IRM_PHM': 'irm_phm_id',
    'IRM_PHM_1': 'irm_phm_id',
    'IRMR_PHM_ASSET': 'irm_phm_id',
    'IRM_VM': 'irm_vm_id',
    'IRM_VM_ASSET': 'irm_vm_id',
    'IRM_VM_New': 'irm_vm_id',
    'IRM_virtual': 'irm_vm_id',
    'IRM_Virtual': 'irm_vm_id',
    'IRM_VIRTUAL': 'irm_vm_id',
    'ArezooDesc': 'service_description_id',
    'NR': 'nr_id',
    'VDI': 'vdi_id',
    'RackDetails': 'rack_dataset_id',
    'RackUnit': 'rackunit_id',
    'RackUnits': 'rackunit_id',
    'SDM_Ticket': 'sdm_key',
    'Network': 'network_id',
    'DCIM': 'dcim',
    'IPBB_iPAM': 'ipbb_ipam',
}

# Fallback when table name is not an exact map key (checked in order, first match wins).
TABLE_NAME_SUBSTRING_RULES = (
    ('irm_vm', 'irm_vm_id'),
    ('irmr_vm', 'irm_vm_id'),
    ('irm_virtual', 'irm_vm_id'),
    ('virtual', 'irm_vm_id'),
    ('irm_phm', 'irm_phm_id'),
    ('irmr_phm', 'irm_phm_id'),
    ('irm_physical', 'irm_phm_id'),
    ('phm_asset', 'irm_phm_id'),
    ('physical', 'irm_phm_id'),
    ('_phm', 'irm_phm_id'),
    ('phm', 'irm_phm_id'),
    ('_vm', 'irm_vm_id'),
    ('vdi', 'vdi_id'),
    ('rackunit', 'rackunit_id'),
    ('rackdetails', 'rack_dataset_id'),
    ('sdm_ticket', 'sdm_key'),
    ('network', 'network_id'),
    ('dcim', 'dcim'),
    ('ipbb', 'ipbb_ipam'),
    ('ipam', 'ipbb_ipam'),
    ('arezoodesc', 'service_description_id'),
)

SOURCE_KEY_CANDIDATES = ('ID_Main', 'Id', 'ID', 'id')
SYNC_TRACKING_COLUMN = '_SourceRowKey'
MAGICDATA_STANDARD_COLUMNS = (
    ('ID_Main', 'INT', False),
    ('CodeProject', 'NVARCHAR(50)', True),
    ('servicedeliveryId', 'NVARCHAR(50)', True),
    ('service_delivery_Date', 'DATETIME', True),
    (SYNC_TRACKING_COLUMN, 'NVARCHAR(450)', False),
)

# UI-only labels — never rename real DB objects; only what users see.
_IRM_UI_LABELS = {
    'IRM': 'Resources',
    'IRM_DATA': 'Resource Data',
    'IRM_VM': 'Virtual Machines',
    'IRM_VM_NEW': 'Virtual Machines',
    'IRM_VIRTUAL': 'Virtual Machines',
    'IRM_PHYSICAL': 'Physical Machines',
    'IRM_PHM': 'Physical Machines',
    'IRMR_PHM_ASSET': 'Physical Machines',
    'MEDIATOR_IRM_VM_ID': 'Virtual Machine ID',
    'MEDIATOR_IRM_PHM_ID': 'Physical Machine ID',
}


def friendly_resource_label(name: str) -> str:
    """Replace IRM-branded titles with neutral UI labels (display only)."""
    raw = (name or '').strip()
    if not raw:
        return raw
    key = raw.upper().replace(' ', '_').replace('-', '_')
    if key in _IRM_UI_LABELS:
        return _IRM_UI_LABELS[key]
    # e.g. "IRM (IRM_Data)" / "Something IRM_VM"
    out = raw
    for src, dst in (
        ('IRM_VM_New', 'Virtual Machines'),
        ('IRM_VM', 'Virtual Machines'),
        ('IRM_VIRTUAL', 'Virtual Machines'),
        ('IRM_Virtual', 'Virtual Machines'),
        ('IRM_virtual', 'Virtual Machines'),
        ('IRM_Physical', 'Physical Machines'),
        ('IRM_PHM', 'Physical Machines'),
        ('IRMR_PHM_ASSET', 'Physical Machines'),
        ('IRM_Data', 'Resource Data'),
        ('Mediator_IRM_VM_ID', 'Virtual Machine ID'),
        ('Mediator_IRM_PHM_ID', 'Physical Machine ID'),
    ):
        out = out.replace(src, dst)
    # Remaining standalone IRM token(s)
    out = re.sub(r'\bIRM\b', 'Resources', out)
    out = re.sub(r'\birm_', '', out, flags=re.I)
    return out


def resolve_delivery_type_key(table_name, explicit_key=''):
    key = (explicit_key or '').strip()
    if key:
        return key
    if not table_name:
        return ''
    if table_name in TABLE_NAME_TO_DELIVERY_TYPE:
        return TABLE_NAME_TO_DELIVERY_TYPE[table_name]
    norm = str(table_name).strip().lower()
    for name, type_key in TABLE_NAME_TO_DELIVERY_TYPE.items():
        if name.lower() == norm:
            return type_key
    for pattern, type_key in TABLE_NAME_SUBSTRING_RULES:
        if pattern in norm:
            return type_key
    return ''


def mediator_table_for_delivery_type(delivery_type_key: str) -> str:
    """Return Mediator DB table name for a delivery type key."""
    key = (delivery_type_key or '').strip()
    if not key:
        return ''
    # Legacy typo in real SQL Server table name
    if key == 'service_description_id':
        return 'Mediator_Service_Descrtption'
    return DELIVERY_ITEM_TYPE_MEDIATOR_TABLES.get(key, '')


def resolve_id_column(column_names):
    cols = {c: c for c in (column_names or [])}
    upper_map = {str(c).upper(): c for c in cols}
    for cand in ('ID_Main', 'ID', 'Id', 'id'):
        if cand in cols:
            return cand
        if cand.upper() in upper_map:
            return upper_map[cand.upper()]
    return 'ID_Main'
