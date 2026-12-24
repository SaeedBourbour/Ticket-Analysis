from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0112_todo_countdown_assignee_worklog'),
    ]

    operations = [
        migrations.AddField(
            model_name='departmentnode',
            name='person_full_name',
            field=models.CharField(
                blank=True, max_length=255, null=True, verbose_name='نام و نام خانوادگی'
            ),
        ),
        migrations.AddField(
            model_name='departmentnode',
            name='person_username',
            field=models.CharField(blank=True, max_length=150, null=True, verbose_name='Username'),
        ),
        migrations.AddField(
            model_name='departmentnode',
            name='person_mobile',
            field=models.CharField(blank=True, max_length=20, null=True, verbose_name='شماره همراه'),
        ),
        migrations.AddField(
            model_name='departmentnode',
            name='building',
            field=models.CharField(blank=True, max_length=255, null=True, verbose_name='ساختمان'),
        ),
        migrations.AddField(
            model_name='departmentnode',
            name='role',
            field=models.CharField(
                blank=True,
                choices=[
                    ('senior_manager', 'مدیر ارشد'),
                    ('manager', 'مدیر'),
                    ('expert', 'کارشناس'),
                ],
                help_text='مدیر ارشد / مدیر / کارشناس',
                max_length=32,
                null=True,
                verbose_name='سمت',
            ),
        ),
        migrations.AlterField(
            model_name='departmentnode',
            name='name',
            field=models.CharField(max_length=255, verbose_name='نام اداره / واحد'),
        ),
    ]
