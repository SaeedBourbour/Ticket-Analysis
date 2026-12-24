from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('services', '0105_todo_project'),
    ]

    operations = [
        migrations.AddField(
            model_name='workgrouptodo',
            name='scheduled_start',
            field=models.DateTimeField(blank=True, null=True, verbose_name='Scheduled start'),
        ),
        migrations.AddField(
            model_name='workgrouptodo',
            name='scheduled_end',
            field=models.DateTimeField(blank=True, null=True, verbose_name='Scheduled end'),
        ),
        migrations.AddField(
            model_name='workgrouptodo',
            name='pending_status',
            field=models.CharField(blank=True, default='', max_length=16, verbose_name='Pending status'),
        ),
        migrations.AddField(
            model_name='workgrouptodo',
            name='pending_by',
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                related_name='pending_todo_moves', to=settings.AUTH_USER_MODEL,
                verbose_name='Move requested by',
            ),
        ),
        migrations.AddField(
            model_name='workgrouptodo',
            name='pending_at',
            field=models.DateTimeField(blank=True, null=True, verbose_name='Move requested at'),
        ),
        migrations.AddField(
            model_name='workgrouptodo',
            name='accumulated_seconds',
            field=models.PositiveIntegerField(default=0, verbose_name='Accumulated seconds'),
        ),
        migrations.AddField(
            model_name='workgrouptodo',
            name='timer_started_at',
            field=models.DateTimeField(blank=True, null=True, verbose_name='Timer started at'),
        ),
        migrations.AddField(
            model_name='workgrouptodo',
            name='timer_paused_at',
            field=models.DateTimeField(blank=True, null=True, verbose_name='Timer paused at'),
        ),
        migrations.AddField(
            model_name='workgrouptodo',
            name='is_time_final',
            field=models.BooleanField(default=False, verbose_name='Time finalized'),
        ),
        migrations.AddField(
            model_name='workgrouptodo',
            name='finalized_at',
            field=models.DateTimeField(blank=True, null=True, verbose_name='Finalized at'),
        ),
        migrations.AddIndex(
            model_name='workgrouptodo',
            index=models.Index(fields=['pending_status'], name='work_group__pending_idx'),
        ),
        migrations.CreateModel(
            name='WorkGroupTodoTimeLog',
            fields=[
                ('id', models.AutoField(primary_key=True, serialize=False)),
                ('from_status', models.CharField(blank=True, default='', max_length=16)),
                ('to_status', models.CharField(max_length=16)),
                ('seconds', models.PositiveIntegerField(default=0)),
                ('started_at', models.DateTimeField(blank=True, null=True)),
                ('ended_at', models.DateTimeField(default=django.utils.timezone.now)),
                ('note', models.CharField(blank=True, default='', max_length=255)),
                ('approved_by', models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                    related_name='todo_time_approvals', to=settings.AUTH_USER_MODEL,
                )),
                ('requested_by', models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                    related_name='todo_time_requests', to=settings.AUTH_USER_MODEL,
                )),
                ('todo', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='time_logs', to='services.workgrouptodo',
                )),
            ],
            options={
                'db_table': 'work_group_todo_time_logs',
                'ordering': ['-ended_at'],
            },
        ),
        migrations.AddIndex(
            model_name='workgrouptodotimelog',
            index=models.Index(fields=['todo', 'ended_at'], name='work_group__todo_ended_idx'),
        ),
    ]
