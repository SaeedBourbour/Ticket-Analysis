from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


def seed_types(apps, schema_editor):
    TodoType = apps.get_model('services', 'WorkGroupTodoType')
    defaults = [
        ('request', 'Request', 10),
        ('schedule', 'Schedule', 20),
        ('internal', 'Internal', 30),
    ]
    for code, name, order in defaults:
        TodoType.objects.get_or_create(
            code=code,
            defaults={'name': name, 'sort_order': order, 'is_active': True},
        )


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('services', '0107_todo_multi_assignees'),
    ]

    operations = [
        migrations.CreateModel(
            name='WorkGroupTodoType',
            fields=[
                ('id', models.AutoField(primary_key=True, serialize=False)),
                ('name', models.CharField(max_length=100, unique=True, verbose_name='Type name')),
                ('code', models.SlugField(max_length=64, unique=True, verbose_name='Type code')),
                ('is_active', models.BooleanField(default=True, verbose_name='Active')),
                ('sort_order', models.PositiveSmallIntegerField(default=100, verbose_name='Sort order')),
                ('created_at', models.DateTimeField(default=django.utils.timezone.now, verbose_name='Created at')),
                ('created_by', models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                    related_name='created_todo_types', to=settings.AUTH_USER_MODEL,
                    verbose_name='Created by',
                )),
            ],
            options={
                'verbose_name': 'Todo type',
                'verbose_name_plural': 'Todo types',
                'db_table': 'work_group_todo_types',
                'ordering': ['sort_order', 'name'],
            },
        ),
        migrations.AddField(
            model_name='workgrouptodo',
            name='duration_days',
            field=models.PositiveIntegerField(blank=True, null=True, verbose_name='Duration (days)'),
        ),
        migrations.AddField(
            model_name='workgrouptodo',
            name='deadline_at',
            field=models.DateTimeField(blank=True, null=True, verbose_name='Deadline datetime'),
        ),
        migrations.AddField(
            model_name='workgrouptodo',
            name='assigned_at',
            field=models.DateTimeField(blank=True, null=True, verbose_name='Assigned at'),
        ),
        migrations.AddField(
            model_name='workgrouptodo',
            name='needs_subtasks',
            field=models.BooleanField(default=False, verbose_name='Needs subtasks'),
        ),
        migrations.AlterField(
            model_name='workgrouptodo',
            name='task_type',
            field=models.CharField(default='request', max_length=64, verbose_name='Type'),
        ),
        migrations.AddIndex(
            model_name='workgrouptodo',
            index=models.Index(fields=['deadline_at'], name='work_group__deadline_at_idx'),
        ),
        migrations.CreateModel(
            name='WorkGroupTodoSubtask',
            fields=[
                ('id', models.AutoField(primary_key=True, serialize=False)),
                ('title', models.CharField(max_length=255, verbose_name='Subtask title')),
                ('description', models.TextField(blank=True, default='', verbose_name='Description')),
                ('category', models.CharField(blank=True, default='', max_length=128, verbose_name='Category')),
                ('task_type', models.CharField(blank=True, default='', max_length=64, verbose_name='Type')),
                ('priority', models.CharField(
                    choices=[('high', 'High'), ('medium', 'Medium'), ('low', 'Low')],
                    default='medium', max_length=16, verbose_name='Priority',
                )),
                ('status', models.CharField(
                    choices=[
                        ('backlog', 'Backlog'), ('progress', 'On Progress'),
                        ('review', 'Need Review'), ('done', 'Completed'),
                    ],
                    default='backlog', max_length=16, verbose_name='Status',
                )),
                ('duration_days', models.PositiveIntegerField(blank=True, null=True, verbose_name='Duration (days)')),
                ('deadline_at', models.DateTimeField(blank=True, null=True, verbose_name='Deadline datetime')),
                ('assigned_at', models.DateTimeField(blank=True, null=True, verbose_name='Assigned at')),
                ('sort_order', models.PositiveSmallIntegerField(default=0, verbose_name='Sort order')),
                ('created_at', models.DateTimeField(default=django.utils.timezone.now, verbose_name='Created at')),
                ('updated_at', models.DateTimeField(auto_now=True, verbose_name='Updated at')),
                ('assignees', models.ManyToManyField(
                    blank=True, related_name='todo_subtask_assignments',
                    to=settings.AUTH_USER_MODEL, verbose_name='Assignees',
                )),
                ('parent', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='subtask_items', to='services.workgrouptodo',
                    verbose_name='Parent task',
                )),
            ],
            options={
                'verbose_name': 'Todo subtask',
                'verbose_name_plural': 'Todo subtasks',
                'db_table': 'work_group_todo_subtasks',
                'ordering': ['sort_order', 'id'],
            },
        ),
        migrations.RunPython(seed_types, migrations.RunPython.noop),
    ]
