from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('services', '0109_todo_comments_daily_approval'),
    ]

    operations = [
        migrations.AddField(
            model_name='workgrouptodoproject',
            name='priority',
            field=models.CharField(
                choices=[('high', 'High'), ('medium', 'Medium'), ('low', 'Low')],
                default='medium',
                max_length=16,
                verbose_name='Priority',
            ),
        ),
        migrations.AddField(
            model_name='workgrouptodoproject',
            name='priority_order',
            field=models.PositiveSmallIntegerField(default=2, verbose_name='Priority order'),
        ),
        migrations.AlterModelOptions(
            name='workgrouptodoproject',
            options={
                'ordering': ['priority_order', 'name'],
                'verbose_name': 'Todo project',
                'verbose_name_plural': 'Todo projects',
            },
        ),
        migrations.AddIndex(
            model_name='workgrouptodoproject',
            index=models.Index(fields=['work_group', 'priority_order'], name='wg_todo_proj_prio_ord'),
        ),
        migrations.CreateModel(
            name='WorkGroupTodoVisitLog',
            fields=[
                ('id', models.AutoField(primary_key=True, serialize=False)),
                ('visited_at', models.DateTimeField(
                    db_index=True, default=django.utils.timezone.now, verbose_name='Visited at'
                )),
                ('source', models.CharField(
                    choices=[('detail', 'Task detail'), ('board', 'Board'), ('list', 'List')],
                    default='detail',
                    max_length=16,
                )),
                ('todo', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='visit_logs',
                    to='services.workgrouptodo',
                )),
                ('user', models.ForeignKey(
                    blank=True,
                    null=True,
                    on_delete=django.db.models.deletion.SET_NULL,
                    related_name='todo_visit_logs',
                    to=settings.AUTH_USER_MODEL,
                )),
            ],
            options={
                'db_table': 'work_group_todo_visit_logs',
                'ordering': ['-visited_at'],
            },
        ),
        migrations.AddIndex(
            model_name='workgrouptodovisitlog',
            index=models.Index(fields=['todo', 'visited_at'], name='wg_todo_visit_todo'),
        ),
        migrations.AddIndex(
            model_name='workgrouptodovisitlog',
            index=models.Index(fields=['user', 'visited_at'], name='wg_todo_visit_user'),
        ),
        migrations.AddIndex(
            model_name='workgrouptodovisitlog',
            index=models.Index(fields=['visited_at'], name='wg_todo_visit_at'),
        ),
    ]
