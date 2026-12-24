from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('services', '0103_tan_csv_table_map'),
    ]

    operations = [
        migrations.CreateModel(
            name='WorkGroupTodo',
            fields=[
                ('id', models.AutoField(primary_key=True, serialize=False)),
                ('title', models.CharField(max_length=255, verbose_name='عنوان تسک')),
                ('description', models.TextField(blank=True, default='', verbose_name='توضیحات')),
                ('category', models.CharField(blank=True, default='', max_length=128, verbose_name='دسته‌بندی')),
                ('task_type', models.CharField(
                    choices=[('request', 'Request'), ('schedule', 'Schedule'), ('internal', 'Internal')],
                    default='request', max_length=32, verbose_name='نوع',
                )),
                ('priority', models.CharField(
                    choices=[('high', 'High'), ('medium', 'Medium'), ('low', 'Low')],
                    default='medium', max_length=16, verbose_name='اولویت',
                )),
                ('status', models.CharField(
                    choices=[
                        ('backlog', 'Backlog'),
                        ('progress', 'On Progress'),
                        ('review', 'Need Review'),
                        ('done', 'Completed'),
                    ],
                    default='backlog', max_length=16, verbose_name='وضعیت',
                )),
                ('deadline', models.DateField(blank=True, null=True, verbose_name='مهلت')),
                ('subtasks_done', models.PositiveSmallIntegerField(default=0, verbose_name='زیرتسک انجام‌شده')),
                ('subtasks_total', models.PositiveSmallIntegerField(default=0, verbose_name='کل زیرتسک')),
                ('created_at', models.DateTimeField(default=django.utils.timezone.now, verbose_name='تاریخ ایجاد')),
                ('updated_at', models.DateTimeField(auto_now=True, verbose_name='تاریخ بروزرسانی')),
                ('assigned_to', models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                    related_name='assigned_todos', to=settings.AUTH_USER_MODEL, verbose_name='مسئول',
                )),
                ('created_by', models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                    related_name='created_todos', to=settings.AUTH_USER_MODEL, verbose_name='ایجادکننده',
                )),
                ('work_group', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE, related_name='todos',
                    to='services.workgroup', verbose_name='گروه کاری',
                )),
            ],
            options={
                'verbose_name': 'تسک Todo',
                'verbose_name_plural': 'تسک‌های Todo',
                'db_table': 'work_group_todos',
                'ordering': ['-created_at'],
            },
        ),
        migrations.AddIndex(
            model_name='workgrouptodo',
            index=models.Index(fields=['work_group', 'status'], name='work_group__work_gr_7f2a1c_idx'),
        ),
        migrations.AddIndex(
            model_name='workgrouptodo',
            index=models.Index(fields=['assigned_to', 'status'], name='work_group__assigne_9c4e2b_idx'),
        ),
        migrations.AddIndex(
            model_name='workgrouptodo',
            index=models.Index(fields=['deadline'], name='work_group__deadlin_1a8d3e_idx'),
        ),
    ]
