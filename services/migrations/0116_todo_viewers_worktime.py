from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('services', '0115_rename_sdm_key_to_prj_sdm_key'),
    ]

    operations = [
        migrations.AddField(
            model_name='workgrouptodo',
            name='viewers',
            field=models.ManyToManyField(
                blank=True,
                help_text='Read-only observers (no work-time visibility).',
                related_name='todo_view_access',
                to=settings.AUTH_USER_MODEL,
                verbose_name='Viewers',
            ),
        ),
    ]
