# Generated manually to remove service_scope field

from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0033_servicecatalog_service_scope_and_more'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='servicecatalog',
            name='service_scope',
        ),
    ]

