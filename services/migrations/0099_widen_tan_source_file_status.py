from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0098_tan_all_tickets_refresh'),
    ]

    operations = [
        migrations.AlterField(
            model_name='ticketanalysisnewsourcefile',
            name='status',
            field=models.CharField(default='pending', max_length=32),
        ),
    ]
