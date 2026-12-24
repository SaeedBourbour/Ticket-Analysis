from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0114_servicecatalog_security_fields'),
    ]

    operations = [
        migrations.RenameField(
            model_name='codeproj',
            old_name='sdm_key',
            new_name='prj_sdm_key',
        ),
    ]
