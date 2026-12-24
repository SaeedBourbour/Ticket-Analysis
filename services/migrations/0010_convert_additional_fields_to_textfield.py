# Generated migration to convert additional fields to TextField (nvarchar(MAX) in SQL Server)

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0009_make_microservice_optional'),
    ]

    operations = [
        migrations.AlterField(
            model_name='codeproj',
            name='irm_phm_id',
            field=models.TextField(blank=True, null=True, verbose_name='IRM_PHM_ID'),
        ),
        migrations.AlterField(
            model_name='codeproj',
            name='irm_vm_id',
            field=models.TextField(blank=True, null=True, verbose_name='IRM_VM_ID'),
        ),
        migrations.AlterField(
            model_name='codeproj',
            name='rack_dataset_id',
            field=models.TextField(blank=True, null=True, verbose_name='Rack_DataSet_ID'),
        ),
        migrations.AlterField(
            model_name='codeproj',
            name='rackunit_id',
            field=models.TextField(blank=True, null=True, verbose_name='RackUnit_ID'),
        ),
        migrations.AlterField(
            model_name='codeproj',
            name='vdi_id',
            field=models.TextField(blank=True, null=True, verbose_name='VDI_ID'),
        ),
        migrations.AlterField(
            model_name='codeproj',
            name='nr_id',
            field=models.TextField(blank=True, null=True, verbose_name='NR_ID'),
        ),
        migrations.AlterField(
            model_name='codeproj',
            name='network_id',
            field=models.TextField(blank=True, null=True, verbose_name='Network_ID'),
        ),
        migrations.AlterField(
            model_name='codeproj',
            name='dcim',
            field=models.TextField(blank=True, null=True, verbose_name='DCIM'),
        ),
        migrations.AlterField(
            model_name='codeproj',
            name='sdm_key',
            field=models.TextField(blank=True, null=True, verbose_name='SDM_Key'),
        ),
    ]

