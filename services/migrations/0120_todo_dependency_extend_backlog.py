from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0119_org_tree_service_access'),
    ]

    operations = [
        migrations.AddField(
            model_name='workgrouptodo',
            name='dependency_log_enabled',
            field=models.BooleanField(
                default=False,
                help_text='When assignees span work groups, countdown for later groups waits for prior groups.',
                verbose_name='Dependency Log',
            ),
        ),
        migrations.AddField(
            model_name='workgrouptodo',
            name='allow_extend',
            field=models.BooleanField(
                default=False,
                help_text='If enabled, duration can be extended by another full period after expiry.',
                verbose_name='Allow duration extend',
            ),
        ),
        migrations.AddField(
            model_name='workgrouptodo',
            name='extend_count',
            field=models.PositiveIntegerField(default=0, verbose_name='Times extended'),
        ),
        migrations.AddField(
            model_name='workgrouptodoassigneestate',
            name='sequence_order',
            field=models.PositiveSmallIntegerField(default=0, verbose_name='Dependency sequence'),
        ),
        migrations.AddField(
            model_name='workgrouptodoassigneestate',
            name='part_started_at',
            field=models.DateTimeField(
                blank=True,
                help_text='When this assignee/group became unlocked under Dependency Log',
                null=True,
                verbose_name='Part started at',
            ),
        ),
        migrations.AddIndex(
            model_name='workgrouptodoassigneestate',
            index=models.Index(fields=['todo', 'sequence_order'], name='todo_asg_seq_idx'),
        ),
    ]
