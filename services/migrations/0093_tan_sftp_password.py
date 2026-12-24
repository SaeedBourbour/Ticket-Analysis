from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0092_tan_sftp_import'),
    ]

    operations = [
        migrations.AddField(
            model_name='ticketanalysisnewconfig',
            name='sftp_password',
            field=models.CharField(
                blank=True,
                default='',
                max_length=255,
                help_text='Optional when TAN_SFTP_PASSWORD is set in the environment.',
            ),
        ),
        migrations.AlterField(
            model_name='ticketanalysisnewconfig',
            name='sftp_host_key_fingerprint',
            field=models.CharField(
                blank=True,
                default='',
                help_text='Optional SHA256:... or MD5 fingerprint; when empty, host key is auto-accepted.',
                max_length=255,
            ),
        ),
    ]
