from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('services', '0111_todo_org_hierarchy'),
    ]

    operations = [
        migrations.AlterField(
            model_name='workgrouptodo',
            name='status',
            field=models.CharField(
                choices=[
                    ('backlog', 'Backlog'),
                    ('progress', 'In Progress'),
                    ('pause', 'Pause'),
                    ('review', 'Need Review'),
                    ('done', 'Completed'),
                ],
                default='backlog',
                max_length=16,
                verbose_name='Status',
            ),
        ),
        migrations.AlterField(
            model_name='workgrouptodosubtask',
            name='status',
            field=models.CharField(
                choices=[
                    ('backlog', 'Backlog'),
                    ('progress', 'In Progress'),
                    ('pause', 'Pause'),
                    ('review', 'Need Review'),
                    ('done', 'Completed'),
                ],
                default='backlog',
                max_length=16,
                verbose_name='Status',
            ),
        ),
        migrations.AddField(
            model_name='workgrouptodo',
            name='countdown_paused_at',
            field=models.DateTimeField(blank=True, null=True, verbose_name='Countdown paused at'),
        ),
        migrations.AddField(
            model_name='workgrouptodo',
            name='countdown_paused_total_seconds',
            field=models.PositiveIntegerField(default=0, verbose_name='Countdown paused total seconds'),
        ),
        migrations.CreateModel(
            name='WorkGroupTodoAssigneeState',
            fields=[
                ('id', models.AutoField(primary_key=True, serialize=False)),
                ('status', models.CharField(
                    choices=[('active', 'In Progress'), ('done', 'Completed')],
                    db_index=True,
                    default='active',
                    max_length=16,
                )),
                ('logged_minutes', models.PositiveIntegerField(default=0, verbose_name='Logged minutes')),
                ('completed_at', models.DateTimeField(blank=True, null=True)),
                ('countdown_paused_at', models.DateTimeField(blank=True, null=True)),
                ('note', models.TextField(blank=True, default='')),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('created_at', models.DateTimeField(default=django.utils.timezone.now)),
                ('todo', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='assignee_states',
                    to='services.workgrouptodo',
                )),
                ('user', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='todo_assignee_states',
                    to=settings.AUTH_USER_MODEL,
                )),
                ('work_group', models.ForeignKey(
                    blank=True,
                    null=True,
                    on_delete=django.db.models.deletion.SET_NULL,
                    related_name='todo_assignee_states',
                    to='services.workgroup',
                    verbose_name='Unit / work group',
                )),
            ],
            options={
                'verbose_name': 'Todo assignee state',
                'verbose_name_plural': 'Todo assignee states',
                'db_table': 'work_group_todo_assignee_states',
                'unique_together': {('todo', 'user')},
            },
        ),
        migrations.CreateModel(
            name='WorkGroupTodoWorkLog',
            fields=[
                ('id', models.AutoField(primary_key=True, serialize=False)),
                ('minutes', models.PositiveIntegerField(default=0, verbose_name='Minutes spent')),
                ('note', models.TextField(blank=True, default='')),
                ('marks_complete', models.BooleanField(default=False, verbose_name='Completed my part')),
                ('auto_seconds', models.PositiveIntegerField(default=0, verbose_name='Auto-captured seconds until log')),
                ('created_at', models.DateTimeField(default=django.utils.timezone.now)),
                ('todo', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='work_logs',
                    to='services.workgrouptodo',
                )),
                ('subtask', models.ForeignKey(
                    blank=True,
                    null=True,
                    on_delete=django.db.models.deletion.SET_NULL,
                    related_name='work_logs',
                    to='services.workgrouptodosubtask',
                )),
                ('user', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='todo_work_logs',
                    to=settings.AUTH_USER_MODEL,
                )),
                ('work_group', models.ForeignKey(
                    blank=True,
                    null=True,
                    on_delete=django.db.models.deletion.SET_NULL,
                    related_name='todo_work_logs',
                    to='services.workgroup',
                )),
            ],
            options={
                'db_table': 'work_group_todo_work_logs',
                'ordering': ['-created_at'],
            },
        ),
        migrations.AddIndex(
            model_name='workgrouptodoassigneestate',
            index=models.Index(fields=['todo', 'status'], name='work_group__todo_id_7a1c01_idx'),
        ),
        migrations.AddIndex(
            model_name='workgrouptodoassigneestate',
            index=models.Index(fields=['user', 'status'], name='work_group__user_id_3b9e22_idx'),
        ),
        migrations.AddIndex(
            model_name='workgrouptodoworklog',
            index=models.Index(fields=['todo', 'created_at'], name='work_group__todo_id_9f2a11_idx'),
        ),
        migrations.AddIndex(
            model_name='workgrouptodoworklog',
            index=models.Index(fields=['user', 'created_at'], name='work_group__user_id_8c4d33_idx'),
        ),
    ]
