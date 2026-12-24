from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('services', '0121_pickup_workflow_status'),
    ]

    operations = [
        migrations.CreateModel(
            name='ServiceRequestTicket',
            fields=[
                ('ticket_pk', models.AutoField(primary_key=True, serialize=False)),
                ('service_code', models.CharField(db_index=True, max_length=50, verbose_name='کد سرویس')),
                ('ticket_id', models.CharField(max_length=128, verbose_name='Ticket ID')),
                ('ticket_description', models.TextField(blank=True, default='', verbose_name='Ticket Description')),
                ('ticket_type', models.CharField(db_index=True, max_length=64, verbose_name='Ticket Type')),
                ('created_at', models.DateTimeField(default=django.utils.timezone.now)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('is_deleted', models.BooleanField(default=False, verbose_name='حذف شده')),
                ('deleted_at', models.DateTimeField(blank=True, null=True, verbose_name='تاریخ حذف')),
                ('created_by', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='service_request_tickets_created',
                    to=settings.AUTH_USER_MODEL,
                )),
            ],
            options={
                'verbose_name': 'Service Request Ticket',
                'verbose_name_plural': 'Service Request Tickets',
                'db_table': 'service_request_ticket',
                'ordering': ['ticket_type', '-created_at'],
            },
        ),
        migrations.AddIndex(
            model_name='servicerequestticket',
            index=models.Index(fields=['service_code', 'is_deleted'], name='service_req_service_7a1b2c_idx'),
        ),
        migrations.AddIndex(
            model_name='servicerequestticket',
            index=models.Index(fields=['service_code', 'ticket_type'], name='service_req_service_8d3e4f_idx'),
        ),
    ]
