from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0113_department_node_org_person_fields'),
    ]

    operations = [
        migrations.AddField(
            model_name='servicecatalog',
            name='security_issue',
            field=models.CharField(
                blank=True,
                choices=[
                    ('Permanent', 'Permanent'),
                    ('Temporary', 'Temporary'),
                    ('None', 'None'),
                ],
                max_length=20,
                null=True,
                verbose_name='Security Issue',
            ),
        ),
        migrations.AddField(
            model_name='servicecatalog',
            name='security_date',
            field=models.DateField(blank=True, null=True, verbose_name='Security Date'),
        ),
        migrations.AddField(
            model_name='servicecatalog',
            name='security_stage',
            field=models.CharField(
                blank=True,
                choices=[('0', '0'), ('1', '1'), ('2', '2'), ('3', '3')],
                max_length=1,
                null=True,
                verbose_name='Security Stage',
            ),
        ),
        migrations.AddField(
            model_name='servicecatalog',
            name='security_desc',
            field=models.TextField(blank=True, null=True, verbose_name='Security Desc'),
        ),
        migrations.AddField(
            model_name='servicecatalog',
            name='security_attachment_enabled',
            field=models.BooleanField(default=False, verbose_name='Security Attachment'),
        ),
        migrations.AddField(
            model_name='servicecatalog',
            name='security_attachments',
            field=models.JSONField(blank=True, default=dict, verbose_name='Security Attachments'),
        ),
    ]
