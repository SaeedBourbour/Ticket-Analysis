# Generated manually for Service Delivery Department field

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0074_context_field_restructure'),
    ]

    operations = [
        migrations.AddField(
            model_name='servicedeliveryrecord',
            name='department',
            field=models.CharField(blank=True, max_length=255, null=True, verbose_name='Department'),
        ),
    ]
