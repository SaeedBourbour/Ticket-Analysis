"""Restructure Ticket Analysis Context field keys and seed new select options."""
import json

from django.db import migrations

CATEGORY = 'operational_layer.context'

FIELD_KEY_MAP = {
    'action': 'ism_action',
    'action_description': 'ism_action_description',
    'domain_category': 'infra_domain_category',
    'general_office': 'originator_general_office',
    'manager': 'originator_manager',
    'main_department': 'provider_general_office',
    'department': 'assigned_team',
}

STORAGE_PREFIX = 'operational_layer.context.'

TICKET_STATUS_OPTIONS = ['Running', 'Complete', 'Abort', 'Referenced']
TICKET_STAGE_OPTIONS = [
    'Accept', 'Reject', 'Technical Inquiry', 'Park', 'Reopen', 'Finish',
    'Abort', 'Jump', 'Out of Scope', 'Update',
]
ISM_ACTION_OPTIONS = [
    'Accept', 'Reject', 'Technical Inquiry', 'Park', 'Reopen', 'Update',
    'Finished', 'Abort', 'Follow-up',
]


def _migrate_entry_item(item):
    if not isinstance(item, dict):
        return item
    out = dict(item)
    if 'ism_action' not in out and out.get('action'):
        out['ism_action'] = out['action']
    if 'ism_action_description' not in out and (out.get('description') or out.get('action_description')):
        out['ism_action_description'] = out.get('description') or out.get('action_description')
    if 'ism_action_time' not in out and out.get('saved_at'):
        out['ism_action_time'] = out['saved_at']
    if 'ism_actioner' not in out and out.get('saved_by'):
        out['ism_actioner'] = out['saved_by']
    return out


def _migrate_field_values(fv):
    if not isinstance(fv, dict):
        return fv, False
    out = dict(fv)
    changed = False
    for old_key, new_key in FIELD_KEY_MAP.items():
        old_sk = STORAGE_PREFIX + old_key
        new_sk = STORAGE_PREFIX + new_key
        if old_sk in out:
            if new_sk not in out or not str(out.get(new_sk) or '').strip():
                out[new_sk] = out[old_sk]
            del out[old_sk]
            changed = True
    old_entries_key = STORAGE_PREFIX + 'action_entries'
    new_entries_key = STORAGE_PREFIX + 'ism_action_entries'
    raw_entries = out.pop(old_entries_key, None)
    if raw_entries is not None:
        changed = True
        try:
            parsed = json.loads(raw_entries) if isinstance(raw_entries, str) else raw_entries
        except (json.JSONDecodeError, TypeError):
            parsed = None
        if isinstance(parsed, list):
            migrated = [_migrate_entry_item(x) for x in parsed]
            out[new_entries_key] = json.dumps(migrated, ensure_ascii=False)
    if new_entries_key in out and isinstance(out[new_entries_key], list):
        out[new_entries_key] = json.dumps(
            [_migrate_entry_item(x) for x in out[new_entries_key]],
            ensure_ascii=False,
        )
        changed = True
    return out, changed


def migrate_context_field_values(apps, schema_editor):
    TicketAnalysis = apps.get_model('services', 'TicketAnalysis')
    TicketAnalysisRevision = apps.get_model('services', 'TicketAnalysisRevision')
    for model in (TicketAnalysis, TicketAnalysisRevision):
        for rec in model.objects.all().iterator():
            fv = rec.field_values or {}
            new_fv, changed = _migrate_field_values(fv)
            if changed:
                rec.field_values = new_fv
                rec.save(update_fields=['field_values'])


def seed_context_options(apps, schema_editor):
    TicketAnalysisOption = apps.get_model('services', 'TicketAnalysisOption')
    seeds = [
        ('ism_action', ISM_ACTION_OPTIONS),
        ('ticket_status', TICKET_STATUS_OPTIONS),
        ('ticket_stage', TICKET_STAGE_OPTIONS),
    ]
    for field_key, values in seeds:
        for idx, value in enumerate(values):
            TicketAnalysisOption.objects.get_or_create(
                category=CATEGORY,
                field_key=field_key,
                value=value,
                defaults={'sort_order': idx, 'is_active': True},
            )
    for old_key, new_key in FIELD_KEY_MAP.items():
        for opt in TicketAnalysisOption.objects.filter(category=CATEGORY, field_key=old_key):
            TicketAnalysisOption.objects.get_or_create(
                category=CATEGORY,
                field_key=new_key,
                value=opt.value,
                defaults={'sort_order': opt.sort_order, 'is_active': opt.is_active},
            )


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0073_action_update_option'),
    ]

    operations = [
        migrations.RunPython(migrate_context_field_values, noop_reverse),
        migrations.RunPython(seed_context_options, noop_reverse),
    ]
