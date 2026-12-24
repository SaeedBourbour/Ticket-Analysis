import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def copy_assigned_to_assignees(apps, schema_editor):
    WorkGroupTodo = apps.get_model('services', 'WorkGroupTodo')
    through = WorkGroupTodo.assignees.through
    for todo in WorkGroupTodo.objects.exclude(assigned_to_id=None).iterator():
        through.objects.get_or_create(
            workgrouptodo_id=todo.id,
            user_id=todo.assigned_to_id,
        )


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('services', '0106_todo_timer_approval'),
    ]

    operations = [
        migrations.AddField(
            model_name='workgrouptodo',
            name='assignees',
            field=models.ManyToManyField(
                blank=True,
                related_name='todo_assignments',
                to=settings.AUTH_USER_MODEL,
                verbose_name='Assignees',
            ),
        ),
        migrations.AlterField(
            model_name='workgrouptodo',
            name='assigned_to',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='assigned_todos',
                to=settings.AUTH_USER_MODEL,
                verbose_name='Primary assignee',
            ),
        ),
        migrations.RunPython(copy_assigned_to_assignees, migrations.RunPython.noop),
    ]
