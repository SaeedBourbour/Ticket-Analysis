"""Add Follow-up to Ticket Analysis Action options."""

from django.db import migrations

CATEGORY = 'operational_layer.context'
FIELD_KEY = 'action'
NEW_OPTION = 'Follow-up'
SORT_ORDER = 7


def seed_follow_up_action(apps, schema_editor):
    TicketAnalysisOption = apps.get_model('services', 'TicketAnalysisOption')
    TicketAnalysisOption.objects.get_or_create(
        category=CATEGORY,
        field_key=FIELD_KEY,
        value=NEW_OPTION,
        defaults={'sort_order': SORT_ORDER, 'is_active': True},
    )


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0070_tag_selection_mode'),
    ]

    operations = [
        migrations.RunPython(seed_follow_up_action, noop_reverse),
    ]
