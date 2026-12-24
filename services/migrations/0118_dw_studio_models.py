from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('services', '0117_department_node_name_en_roles'),
    ]

    operations = [
        migrations.CreateModel(
            name='DwConnectionProfile',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=128, unique=True)),
                ('host', models.CharField(max_length=255)),
                ('port', models.PositiveIntegerField(default=1433)),
                ('database', models.CharField(max_length=255)),
                ('username', models.CharField(max_length=255)),
                ('password', models.CharField(blank=True, default='', help_text='Leave blank on save to keep the current password.', max_length=255)),
                ('options_json', models.JSONField(blank=True, default=dict)),
                ('is_default', models.BooleanField(db_index=True, default=False)),
                ('last_test_ok', models.BooleanField(blank=True, null=True)),
                ('last_test_message', models.CharField(blank=True, default='', max_length=1000)),
                ('last_tested_at', models.DateTimeField(blank=True, null=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('updated_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='dw_connection_profiles_updated', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'DW connection profile',
                'verbose_name_plural': 'DW connection profiles',
                'db_table': 'dw_connection_profile',
                'ordering': ['-is_default', 'name'],
            },
        ),
        migrations.CreateModel(
            name='DwEtlPackage',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=128, unique=True)),
                ('description', models.TextField(blank=True, default='')),
                ('definition_json', models.JSONField(blank=True, default=dict)),
                ('status', models.CharField(choices=[('draft', 'Draft'), ('ready', 'Ready')], default='draft', max_length=16)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('connection', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='packages', to='services.dwconnectionprofile')),
                ('updated_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='dw_etl_packages_updated', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'DW ETL package',
                'verbose_name_plural': 'DW ETL packages',
                'db_table': 'dw_etl_package',
                'ordering': ['name'],
            },
        ),
        migrations.CreateModel(
            name='DwEtlRun',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('status', models.CharField(choices=[('pending', 'Pending'), ('running', 'Running'), ('success', 'Success'), ('failed', 'Failed')], default='pending', max_length=16)),
                ('started_at', models.DateTimeField(blank=True, null=True)),
                ('finished_at', models.DateTimeField(blank=True, null=True)),
                ('log_text', models.TextField(blank=True, default='')),
                ('stats_json', models.JSONField(blank=True, default=dict)),
                ('error_summary', models.TextField(blank=True, default='')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('package', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='runs', to='services.dwetlpackage')),
                ('triggered_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='dw_etl_runs', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'DW ETL run',
                'verbose_name_plural': 'DW ETL runs',
                'db_table': 'dw_etl_run',
                'ordering': ['-created_at'],
            },
        ),
    ]
