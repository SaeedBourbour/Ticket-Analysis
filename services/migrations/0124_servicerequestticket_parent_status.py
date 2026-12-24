from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0123_service_design_artifact'),
    ]

    operations = [
        migrations.AddField(
            model_name='servicerequestticket',
            name='parent',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='children',
                to='services.servicerequestticket',
                verbose_name='Parent',
            ),
        ),
        migrations.AddField(
            model_name='servicerequestticket',
            name='ticket_status',
            field=models.CharField(
                choices=[('Running', 'Running'), ('Completed', 'Completed')],
                db_index=True,
                default='Running',
                max_length=32,
                verbose_name='Status',
            ),
        ),
        migrations.AddIndex(
            model_name='servicerequestticket',
            index=models.Index(fields=['service_code', 'ticket_status'], name='service_req_service_status_idx'),
        ),
        migrations.AddIndex(
            model_name='servicerequestticket',
            index=models.Index(fields=['service_code', 'parent'], name='service_req_service_parent_idx'),
        ),
    ]
