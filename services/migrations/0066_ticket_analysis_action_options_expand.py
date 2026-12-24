"""Expand Action field options in Ticket Analysis Context."""

from django.db import migrations

ACTION_OPTIONS = [
    'Accept',
    'Reject',
    'Technical Inquiry',
    'Park',
    'Reopen',
    'Finished',
    'Abort',
]
CATEGORY = 'operational_layer.context'
FIELD_KEY = 'action'


def seed_action_options(apps, schema_editor):
    TicketAnalysisOption = apps.get_model('services', 'TicketAnalysisOption')
    for idx, value in enumerate(ACTION_OPTIONS):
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
        ('services', '0065_ticket_analysis_interaction_log'),
    ]

    operations = [
        migrations.RunPython(seed_action_options, noop_reverse),
    ]
