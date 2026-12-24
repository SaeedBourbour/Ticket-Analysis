# Generated migration for Tagging System tables and default options.

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


DEFAULT_TAG_MAJOR_MINOR = {
    'Ticket Type': ['VMR', 'PMR', 'NR', 'OCP', 'OSR'],
    'Request Type': ['VM Request', 'PM Request', 'Keyhan Request', 'Release Resource'],
    'Domain Category': ['Search', 'Payment', 'Security', 'Network', 'Datacenter'],
}


def seed_tag_options(apps, schema_editor):
    TagMajorOption = apps.get_model('services', 'TagMajorOption')
    TagMinorOption = apps.get_model('services', 'TagMinorOption')
    for major_idx, (major_name, minors) in enumerate(DEFAULT_TAG_MAJOR_MINOR.items()):
        major, _ = TagMajorOption.objects.get_or_create(
            name=major_name,
            defaults={'sort_order': major_idx, 'is_active': True},
        )
        for minor_idx, minor_name in enumerate(minors):
            TagMinorOption.objects.get_or_create(
                major=major,
                name=minor_name,
                defaults={'sort_order': minor_idx, 'is_active': True},
            )


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('services', '0066_ticket_analysis_action_options_expand'),
    ]

    operations = [
        migrations.CreateModel(
            name='TagMajorOption',
            fields=[
                ('id', models.AutoField(primary_key=True, serialize=False)),
                ('name', models.CharField(max_length=128, unique=True, verbose_name='Major tag')),
                ('sort_order', models.PositiveIntegerField(default=0)),
                ('is_active', models.BooleanField(default=True)),
                ('created_at', models.DateTimeField(default=django.utils.timezone.now)),
                ('created_by', models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                    related_name='tag_major_options_created', to=settings.AUTH_USER_MODEL,
                )),
            ],
            options={
                'verbose_name': 'Tag major option',
                'verbose_name_plural': 'Tag major options',
                'db_table': 'tag_major_options',
                'ordering': ['sort_order', 'name'],
            },
        ),
        migrations.CreateModel(
            name='TagMinorOption',
            fields=[
                ('id', models.AutoField(primary_key=True, serialize=False)),
                ('name', models.CharField(max_length=128, verbose_name='Minor tag')),
                ('sort_order', models.PositiveIntegerField(default=0)),
                ('is_active', models.BooleanField(default=True)),
                ('created_at', models.DateTimeField(default=django.utils.timezone.now)),
                ('created_by', models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                    related_name='tag_minor_options_created', to=settings.AUTH_USER_MODEL,
                )),
                ('major', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='minor_options', to='services.tagmajoroption',
                    verbose_name='Major tag',
                )),
            ],
            options={
                'verbose_name': 'Tag minor option',
                'verbose_name_plural': 'Tag minor options',
                'db_table': 'tag_minor_options',
                'ordering': ['sort_order', 'name'],
            },
        ),
        migrations.CreateModel(
            name='TagTicket',
            fields=[
                ('tag_id', models.AutoField(primary_key=True, serialize=False, verbose_name='Tag ID')),
                ('tag_identify', models.CharField(db_index=True, max_length=32, unique=True, verbose_name='Tag Identify')),
                ('ticket_id', models.CharField(db_index=True, max_length=128, verbose_name='Ticket ID')),
                ('major_tag', models.CharField(max_length=128, verbose_name='Major tag')),
                ('minor_tag', models.CharField(max_length=128, verbose_name='Minor tag')),
                ('created_at', models.DateTimeField(default=django.utils.timezone.now)),
                ('analysis', models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.CASCADE,
                    related_name='tag_tickets', to='services.ticketanalysis',
                    verbose_name='Analysis record',
                )),
                ('created_by', models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                    related_name='tag_tickets_created', to=settings.AUTH_USER_MODEL,
                )),
                ('major_option', models.ForeignKey(
                    on_delete=django.db.models.deletion.PROTECT,
                    related_name='tag_tickets', to='services.tagmajoroption',
                    verbose_name='Major option',
                )),
                ('minor_option', models.ForeignKey(
                    on_delete=django.db.models.deletion.PROTECT,
                    related_name='tag_tickets', to='services.tagminoroption',
                    verbose_name='Minor option',
                )),
            ],
            options={
                'verbose_name': 'Tag ticket',
                'verbose_name_plural': 'Tag tickets',
                'db_table': 'tag_tickets',
                'ordering': ['-tag_id'],
            },
        ),
        migrations.AddConstraint(
            model_name='tagminoroption',
            constraint=models.UniqueConstraint(fields=('major', 'name'), name='tag_minor_unique_per_major'),
        ),
        migrations.AddIndex(
            model_name='tagticket',
            index=models.Index(fields=['ticket_id'], name='tag_tickets_ticket_id_idx'),
        ),
        migrations.AddIndex(
            model_name='tagticket',
            index=models.Index(fields=['analysis', '-tag_id'], name='tag_tickets_analysis_idx'),
        ),
        migrations.RunPython(seed_tag_options, noop_reverse),
    ]
