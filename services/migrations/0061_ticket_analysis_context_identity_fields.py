"""Seed Ticket Type Category ComboBox options (field values live in ticket_analysis.field_values JSON)."""

from django.db import migrations

TICKET_TYPE_CATEGORY_OPTIONS = [
    'Network Request',
    'Keyhan Request',
    'VM Request',
    'Internal Requests',
    'Backup-Restore',
    'PaaS Request',
    'RemoteAdministration',
    'General Request',
    'Release Resource',
    'Database',
]

CATEGORY = 'operational_layer.context'
FIELD_KEY = 'ticket_type_category'


def seed_ticket_type_category_options(apps, schema_editor):
    TicketAnalysisOption = apps.get_model('services', 'TicketAnalysisOption')
    for idx, value in enumerate(TICKET_TYPE_CATEGORY_OPTIONS):
        TicketAnalysisOption.objects.get_or_create(
            category=CATEGORY,
            field_key=FIELD_KEY,
            value=value,
            defaults={'sort_order': idx, 'is_active': True},
        )


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0060_ticket_analysis_revision'),
    ]

    operations = [
        migrations.RunPython(seed_ticket_type_category_options, noop_reverse),
    ]
