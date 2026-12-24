# Generated manually for Tagging System enhancements

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0068_tag_ticket_score_comment'),
    ]

    operations = [
        migrations.AddField(
            model_name='tagminoroption',
            name='default_score',
            field=models.FloatField(blank=True, null=True, verbose_name='Default score'),
        ),
        migrations.AddField(
            model_name='tagminoroption',
            name='work_groups',
            field=models.ManyToManyField(
                blank=True,
                help_text='If empty, all users with Ticket Analysis access can use this minor tag.',
                related_name='tag_minor_options',
                to='services.workgroup',
                verbose_name='Allowed work groups',
            ),
        ),
    ]
