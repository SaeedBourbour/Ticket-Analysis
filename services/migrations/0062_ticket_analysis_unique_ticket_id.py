# Generated manually — enforce unique non-empty ticket_id
from django.db import migrations, models
from django.db.models import Q


def dedupe_ticket_ids(apps, schema_editor):
    """Keep newest row per ticket_id (case-insensitive); delete older duplicates."""
    TicketAnalysis = apps.get_model('services', 'TicketAnalysis')
    groups = {}
    for rec in TicketAnalysis.objects.exclude(ticket_id='').order_by('-updated_at'):
        key = (rec.ticket_id or '').strip().lower()
        if not key:
            continue
        if key not in groups:
            groups[key] = rec.pk
        else:
            TicketAnalysis.objects.filter(pk=rec.pk).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0061_ticket_analysis_context_identity_fields'),
    ]

    operations = [
        migrations.RunPython(dedupe_ticket_ids, migrations.RunPython.noop),
        migrations.AddIndex(
            model_name='ticketanalysis',
            index=models.Index(fields=['ticket_id'], name='ticket_anal_ticket__idx'),
        ),
        migrations.AddConstraint(
            model_name='ticketanalysis',
            constraint=models.UniqueConstraint(
                condition=Q(ticket_id__gt=''),
                fields=('ticket_id',),
                name='ticket_analysis_unique_nonempty_ticket_id',
            ),
        ),
    ]
