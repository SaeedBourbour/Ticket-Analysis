# Tag tickets — score, comment, one minor per major per ticket.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0067_tagging_system'),
    ]

    operations = [
        migrations.AddField(
            model_name='tagticket',
            name='score',
            field=models.FloatField(blank=True, null=True, verbose_name='Score'),
        ),
        migrations.AddField(
            model_name='tagticket',
            name='comment',
            field=models.TextField(blank=True, default='', verbose_name='Comment'),
        ),
        migrations.AddConstraint(
            model_name='tagticket',
            constraint=models.UniqueConstraint(
                fields=('ticket_id', 'major_option'),
                name='tag_ticket_unique_major_per_ticket',
            ),
        ),
    ]
