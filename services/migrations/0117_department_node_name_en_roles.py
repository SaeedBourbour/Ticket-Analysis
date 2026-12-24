from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0116_todo_viewers_worktime'),
    ]

    operations = [
        migrations.AddField(
            model_name='departmentnode',
            name='name_en',
            field=models.CharField(
                blank=True,
                max_length=255,
                null=True,
                verbose_name='نام اداره / واحد (انگلیسی)',
            ),
        ),
        migrations.AlterField(
            model_name='departmentnode',
            name='name',
            field=models.CharField(max_length=255, verbose_name='نام اداره / واحد (فارسی)'),
        ),
        migrations.AlterField(
            model_name='departmentnode',
            name='role',
            field=models.CharField(
                blank=True,
                choices=[
                    ('ceo', 'مدیریت عامل'),
                    ('deputy', 'معاونت'),
                    ('senior_manager', 'مدیریت ارشد'),
                    ('manager', 'مدیریت'),
                    ('senior_expert', 'کارشناس ارشد'),
                    ('expert', 'کارشناس'),
                ],
                help_text='مدیریت عامل / معاونت / مدیریت ارشد / مدیریت / کارشناس ارشد / کارشناس',
                max_length=32,
                null=True,
                verbose_name='سمت',
            ),
        ),
    ]
