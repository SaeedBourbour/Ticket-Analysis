from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0078_service_info_record'),
    ]

    operations = [
        migrations.AddField(
            model_name='serviceinforecord',
            name='servers_ph',
            field=models.CharField(blank=True, default='', max_length=50, verbose_name='Servers PH'),
        ),
        migrations.AddField(
            model_name='serviceinforecord',
            name='servers_vm',
            field=models.CharField(blank=True, default='', max_length=50, verbose_name='Servers VM'),
        ),
        migrations.AddField(
            model_name='serviceinforecord',
            name='cloud',
            field=models.CharField(blank=True, default='', max_length=255, verbose_name='Cloud'),
        ),
    ]
