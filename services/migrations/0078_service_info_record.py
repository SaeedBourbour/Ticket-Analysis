from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('services', '0077_tree_level_soft_delete'),
    ]

    operations = [
        migrations.CreateModel(
            name='ServiceInfoRecord',
            fields=[
                ('final_code', models.CharField(max_length=50, primary_key=True, serialize=False, verbose_name='Service code')),
                ('service_name', models.CharField(blank=True, default='', max_length=510, verbose_name='ServiceName')),
                ('aa', models.CharField(default='No', max_length=8, verbose_name='A-A')),
                ('as_flag', models.CharField(default='No', max_length=8, verbose_name='A-S')),
                ('dr', models.CharField(default='No', max_length=8, verbose_name='DR')),
                ('gdr', models.CharField(default='No', max_length=8, verbose_name='GDR')),
                ('severity', models.CharField(blank=True, default='', max_length=50, verbose_name='Sevirity')),
                ('dept', models.CharField(blank=True, default='', max_length=255, verbose_name='Dept')),
                ('owner', models.CharField(blank=True, default='', max_length=255, verbose_name='Owner')),
                ('contractor', models.CharField(blank=True, default='', max_length=255, verbose_name='Contractor')),
                ('mode', models.CharField(blank=True, default='', max_length=255, verbose_name='Mode')),
                ('updated_at', models.DateTimeField(auto_now=True)),
            ],
            options={
                'verbose_name': 'Service Info',
                'verbose_name_plural': 'Service Info',
                'db_table': 'service_info',
                'ordering': ['service_name', 'final_code'],
            },
        ),
    ]
