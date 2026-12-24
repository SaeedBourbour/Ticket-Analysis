# Generated migration to add destination_field_column to TriggerConfig
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0023_triggerconfig'),
    ]

    operations = [
        migrations.AddField(
            model_name='triggerconfig',
            name='destination_field_column',
            field=models.CharField(blank=True, help_text='نام ستونی در جدول مقصد که باید با FieldValue مقایسه شود (مثلاً: ServiceDescription)', max_length=100, null=True, verbose_name='ستون مقایسه در جدول مقصد'),
        ),
    ]

