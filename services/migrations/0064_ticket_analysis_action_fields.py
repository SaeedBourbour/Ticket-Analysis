"""Seed Action ComboBox options (Accept / Reject) for Ticket Analysis context."""

from django.db import migrations

ACTION_OPTIONS = ['Accept', 'Reject']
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
        ('services', '0063_ticket_analysis_interaction_count'),
    ]

    operations = [
        migrations.RunPython(seed_action_options, noop_reverse),
    ]
