import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('services', '0108_todo_types_subtasks_duration'),
    ]

    operations = [
        migrations.CreateModel(
            name='WorkGroupTodoComment',
            fields=[
                ('id', models.AutoField(primary_key=True, serialize=False)),
                ('body', models.TextField(verbose_name='Comment')),
                ('is_move_note', models.BooleanField(default=False, verbose_name='Move note')),
                ('created_at', models.DateTimeField(default=django.utils.timezone.now, verbose_name='Created at')),
                ('author', models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                    related_name='todo_comments', to=settings.AUTH_USER_MODEL,
                )),
                ('todo', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='comments', to='services.workgrouptodo',
                )),
            ],
            options={
                'db_table': 'work_group_todo_comments',
                'ordering': ['created_at'],
            },
        ),
        migrations.AddIndex(
            model_name='workgrouptodocomment',
            index=models.Index(fields=['todo', 'created_at'], name='work_group__todo_cmt_idx'),
        ),
        migrations.CreateModel(
            name='WorkGroupTodoApprovalLog',
            fields=[
                ('id', models.AutoField(primary_key=True, serialize=False)),
                ('action', models.CharField(choices=[('approve', 'Approve'), ('reject', 'Reject')], max_length=16)),
                ('from_status', models.CharField(blank=True, default='', max_length=16)),
                ('to_status', models.CharField(blank=True, default='', max_length=16)),
                ('comment', models.TextField(blank=True, default='', verbose_name='Review comment')),
                ('created_at', models.DateTimeField(default=django.utils.timezone.now)),
                ('actor', models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                    related_name='todo_approval_actions', to=settings.AUTH_USER_MODEL,
                )),
                ('requested_by', models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                    related_name='todo_approval_requests', to=settings.AUTH_USER_MODEL,
                )),
                ('todo', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='approval_logs', to='services.workgrouptodo',
                )),
            ],
            options={
                'db_table': 'work_group_todo_approval_logs',
                'ordering': ['-created_at'],
            },
        ),
        migrations.AddIndex(
            model_name='workgrouptodoapprovallog',
            index=models.Index(fields=['todo', 'created_at'], name='work_group__todo_apr_idx'),
        ),
        migrations.AddIndex(
            model_name='workgrouptodoapprovallog',
            index=models.Index(fields=['action', 'created_at'], name='work_group__act_apr_idx'),
        ),
        migrations.CreateModel(
            name='WorkGroupTodoDailyLog',
            fields=[
                ('id', models.AutoField(primary_key=True, serialize=False)),
                ('work_date', models.DateField(default=django.utils.timezone.localdate, verbose_name='Work date')),
                ('title', models.CharField(max_length=255, verbose_name='Activity title')),
                ('duration_value', models.DecimalField(decimal_places=2, max_digits=10, verbose_name='Duration value')),
                ('duration_unit', models.CharField(
                    choices=[('minute', 'Minutes'), ('hour', 'Hours'), ('day', 'Days')],
                    default='hour', max_length=16,
                )),
                ('minutes_total', models.PositiveIntegerField(default=0, verbose_name='Total minutes')),
                ('note', models.TextField(blank=True, default='', verbose_name='Note')),
                ('created_at', models.DateTimeField(default=django.utils.timezone.now)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('todo', models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                    related_name='daily_logs', to='services.workgrouptodo',
                )),
                ('user', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='todo_daily_logs', to=settings.AUTH_USER_MODEL,
                )),
                ('work_group', models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                    related_name='todo_daily_logs', to='services.workgroup',
                )),
            ],
            options={
                'db_table': 'work_group_todo_daily_logs',
                'ordering': ['-work_date', '-created_at'],
            },
        ),
        migrations.AddIndex(
            model_name='workgrouptododailylog',
            index=models.Index(fields=['user', 'work_date'], name='work_group__user_day_idx'),
        ),
        migrations.AddIndex(
            model_name='workgrouptododailylog',
            index=models.Index(fields=['work_date'], name='work_group__work_date_idx'),
        ),
    ]
