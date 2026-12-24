from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('services', '0104_workgroup_todo'),
    ]

    operations = [
        migrations.CreateModel(
            name='WorkGroupTodoProject',
            fields=[
                ('id', models.AutoField(primary_key=True, serialize=False)),
                ('name', models.CharField(max_length=200, verbose_name='نام پروژه')),
                ('description', models.TextField(blank=True, default='', verbose_name='توضیحات')),
                ('color', models.CharField(default='#7c3aed', max_length=16, verbose_name='رنگ')),
                ('is_active', models.BooleanField(default=True, verbose_name='فعال')),
                ('created_at', models.DateTimeField(default=django.utils.timezone.now, verbose_name='تاریخ ایجاد')),
                ('updated_at', models.DateTimeField(auto_now=True, verbose_name='تاریخ بروزرسانی')),
                ('created_by', models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                    related_name='created_todo_projects', to=settings.AUTH_USER_MODEL, verbose_name='ایجادکننده',
                )),
                ('work_group', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE, related_name='todo_projects',
                    to='services.workgroup', verbose_name='گروه کاری',
                )),
            ],
            options={
                'verbose_name': 'پروژه Todo',
                'verbose_name_plural': 'پروژه‌های Todo',
                'db_table': 'work_group_todo_projects',
                'ordering': ['name'],
            },
        ),
        migrations.AddIndex(
            model_name='workgrouptodoproject',
            index=models.Index(fields=['work_group', 'is_active'], name='work_group__work_gr_proj_idx'),
        ),
        migrations.AddField(
            model_name='workgrouptodo',
            name='project',
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.CASCADE,
                related_name='tasks', to='services.workgrouptodoproject', verbose_name='پروژه',
            ),
        ),
        migrations.AddIndex(
            model_name='workgrouptodo',
            index=models.Index(fields=['project', 'status'], name='work_group__project_stat_idx'),
        ),
    ]
