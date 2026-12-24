from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0069_tag_minor_score_work_groups'),
    ]

    operations = [
        migrations.AddField(
            model_name='tagmajoroption',
            name='selection_mode',
            field=models.CharField(
                choices=[('single', 'Single select'), ('multiple', 'Multiple select')],
                default='single',
                help_text='Single: one tag row per ticket. Multiple: same major can be tagged again.',
                max_length=16,
                verbose_name='Selection mode',
            ),
        ),
        migrations.AddField(
            model_name='tagminoroption',
            name='selection_mode',
            field=models.CharField(
                choices=[('single', 'Single select'), ('multiple', 'Multiple select')],
                default='single',
                help_text='Single: each minor value once per major on a ticket. Multiple: repeatable.',
                max_length=16,
                verbose_name='Selection mode',
            ),
        ),
        migrations.RemoveConstraint(
            model_name='tagticket',
            name='tag_ticket_unique_major_per_ticket',
        ),
    ]
