from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('services', '0110_todo_project_priority_visit_log'),
    ]

    operations = [
        migrations.CreateModel(
            name='TodoOrgOffice',
            fields=[
                ('id', models.AutoField(primary_key=True, serialize=False)),
                ('name', models.CharField(max_length=255, verbose_name='اداره')),
                ('sort_order', models.PositiveIntegerField(default=0)),
                ('is_active', models.BooleanField(default=True)),
                ('created_at', models.DateTimeField(default=django.utils.timezone.now)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                (
                    'created_by',
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name='created_todo_org_offices',
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    'unit_managers',
                    models.ManyToManyField(
                        blank=True,
                        related_name='todo_org_managed_offices',
                        to=settings.AUTH_USER_MODEL,
                        verbose_name='مدیریت واحد',
                    ),
                ),
            ],
            options={
                'verbose_name': 'اداره Todo',
                'verbose_name_plural': 'ادارات Todo',
                'db_table': 'todo_org_offices',
                'ordering': ['sort_order', 'name'],
            },
        ),
        migrations.CreateModel(
            name='TodoOrgSection',
            fields=[
                ('id', models.AutoField(primary_key=True, serialize=False)),
                ('name', models.CharField(max_length=255, verbose_name='بخش')),
                ('sort_order', models.PositiveIntegerField(default=0)),
                ('is_active', models.BooleanField(default=True)),
                ('created_at', models.DateTimeField(default=django.utils.timezone.now)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                (
                    'created_by',
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name='created_todo_org_sections',
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    'office',
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name='sections',
                        to='services.todoorgoffice',
                        verbose_name='اداره',
                    ),
                ),
                (
                    'supervisor',
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name='todo_org_supervised_sections',
                        to=settings.AUTH_USER_MODEL,
                        verbose_name='سرپرست بخش',
                    ),
                ),
            ],
            options={
                'verbose_name': 'بخش Todo',
                'verbose_name_plural': 'بخش‌های Todo',
                'db_table': 'todo_org_sections',
                'ordering': ['sort_order', 'name'],
                'unique_together': {('office', 'name')},
            },
        ),
        migrations.CreateModel(
            name='TodoOrgMember',
            fields=[
                ('id', models.AutoField(primary_key=True, serialize=False)),
                (
                    'role',
                    models.CharField(
                        choices=[('expert', 'کارشناس'), ('supervisor', 'سرپرست')],
                        default='expert',
                        max_length=16,
                    ),
                ),
                ('is_active', models.BooleanField(default=True)),
                ('created_at', models.DateTimeField(default=django.utils.timezone.now)),
                (
                    'created_by',
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name='created_todo_org_members',
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    'section',
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name='members',
                        to='services.todoorgsection',
                        verbose_name='بخش',
                    ),
                ),
                (
                    'user',
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name='todo_org_memberships',
                        to=settings.AUTH_USER_MODEL,
                        verbose_name='کاربر',
                    ),
                ),
            ],
            options={
                'verbose_name': 'عضو بخش Todo',
                'verbose_name_plural': 'اعضای بخش Todo',
                'db_table': 'todo_org_members',
                'ordering': ['section_id', 'role', 'user_id'],
                'unique_together': {('section', 'user')},
            },
        ),
        migrations.AddIndex(
            model_name='todoorgmember',
            index=models.Index(fields=['user', 'is_active'], name='todo_org_me_user_id_7c2a1b_idx'),
        ),
        migrations.AddIndex(
            model_name='todoorgmember',
            index=models.Index(fields=['section', 'role'], name='todo_org_me_section_9e4d2c_idx'),
        ),
    ]
