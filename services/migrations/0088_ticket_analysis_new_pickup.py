from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('services', '0087_ticket_analysis_new_config'),
    ]

    operations = [
        migrations.CreateModel(
            name='TicketAnalysisNewPickup',
            fields=[
                ('id', models.AutoField(primary_key=True, serialize=False)),
                ('ticket_id', models.CharField(db_index=True, max_length=128)),
                ('status', models.CharField(choices=[('active', 'Active'), ('released', 'Released')], default='active', max_length=16)),
                ('picked_at', models.DateTimeField(default=django.utils.timezone.now)),
                ('title_snapshot', models.CharField(blank=True, default='', max_length=500)),
                ('assigned_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='ta_new_pickups_created', to=settings.AUTH_USER_MODEL)),
                ('assigned_user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='ta_new_pickups_assigned', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'Ticket Analysis New pickup',
                'verbose_name_plural': 'Ticket Analysis New pickups',
                'db_table': 'ticket_analysis_new_pickup',
            },
        ),
        migrations.AddIndex(
            model_name='ticketanalysisnewpickup',
            index=models.Index(fields=['assigned_user', 'status'], name='ticket_anal_assigne_0a8f2d_idx'),
        ),
        migrations.AddIndex(
            model_name='ticketanalysisnewpickup',
            index=models.Index(fields=['ticket_id', 'status'], name='ticket_anal_ticket__f4b0c1_idx'),
        ),
    ]
