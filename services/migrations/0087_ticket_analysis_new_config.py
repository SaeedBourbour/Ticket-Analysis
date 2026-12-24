from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('services', '0086_sdm_import_selected_ticket_type'),
    ]

    operations = [
        migrations.CreateModel(
            name='TicketAnalysisNewConfig',
            fields=[
                ('id', models.AutoField(primary_key=True, serialize=False)),
                ('source_db_alias', models.CharField(
                    default='sdm_moj',
                    help_text='MagicData / settings database alias used to read RPT_* ticket tables.',
                    max_length=64,
                    verbose_name='Ticket Analysis New repository alias',
                )),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('updated_by', models.ForeignKey(
                    blank=True,
                    null=True,
                    on_delete=django.db.models.deletion.SET_NULL,
                    related_name='ta_new_configs_updated',
                    to=settings.AUTH_USER_MODEL,
                )),
            ],
            options={
                'verbose_name': 'Ticket Analysis New repository',
                'verbose_name_plural': 'Ticket Analysis New repositories',
                'db_table': 'ticket_analysis_new_config',
            },
        ),
    ]
