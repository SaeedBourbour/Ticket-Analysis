from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


def seed_ism_admin_work_group(apps, schema_editor):
    WorkGroup = apps.get_model('services', 'WorkGroup')
    PagePermission = apps.get_model('services', 'PagePermission')
    FieldPermission = apps.get_model('services', 'FieldPermission')
    User = apps.get_model(settings.AUTH_USER_MODEL)
    admin_user = User.objects.filter(is_superuser=True).order_by('id').first()
    if not admin_user:
        admin_user = User.objects.order_by('id').first()
    if not admin_user:
        return

    group, _ = WorkGroup.objects.get_or_create(
        group_name='ISM_Admin',
        defaults={
            'description': 'Ticket Analysis New — admin queue and approvals',
            'created_by_id': admin_user.pk,
            'is_active': True,
        },
    )
    if not group.is_active:
        group.is_active = True
        group.save(update_fields=['is_active'])

    PagePermission.objects.update_or_create(
        work_group=group,
        page_name='ticket_analysis_new',
        defaults={
            'page_url': '/services/ticket-analysis-new/',
            'can_access': True,
        },
    )
    FieldPermission.objects.update_or_create(
        work_group=group,
        page_name='ticket_analysis_new',
        field_name='admin_role',
        defaults={
            'field_label': 'Admin role',
            'can_view': True,
            'can_edit': True,
        },
    )


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('services', '0090_ticketanalysisnewpickup_released_at'),
    ]

    operations = [
        migrations.AddField(
            model_name='ticketanalysisnewsdmsnapshot',
            name='project_name',
            field=models.CharField(blank=True, default='', max_length=256),
        ),
        migrations.CreateModel(
            name='TicketAnalysisNewUnassignRequest',
            fields=[
                ('id', models.AutoField(primary_key=True, serialize=False)),
                ('ticket_id', models.CharField(db_index=True, max_length=128)),
                ('status', models.CharField(
                    choices=[
                        ('pending', 'Pending'),
                        ('approved', 'Approved'),
                        ('rejected', 'Rejected'),
                    ],
                    db_index=True,
                    default='pending',
                    max_length=16,
                )),
                ('requested_at', models.DateTimeField(default=django.utils.timezone.now)),
                ('reviewed_at', models.DateTimeField(blank=True, null=True)),
                ('note', models.CharField(blank=True, default='', max_length=500)),
                ('pickup', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='unassign_requests',
                    to='services.ticketanalysisnewpickup',
                )),
                ('requested_by', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='ta_new_unassign_requests',
                    to=settings.AUTH_USER_MODEL,
                )),
                ('reviewed_by', models.ForeignKey(
                    blank=True,
                    null=True,
                    on_delete=django.db.models.deletion.SET_NULL,
                    related_name='ta_new_unassign_reviews',
                    to=settings.AUTH_USER_MODEL,
                )),
            ],
            options={
                'verbose_name': 'Ticket Analysis New unassign request',
                'verbose_name_plural': 'Ticket Analysis New unassign requests',
                'db_table': 'ticket_analysis_new_unassign_request',
            },
        ),
        migrations.AddIndex(
            model_name='ticketanalysisnewunassignrequest',
            index=models.Index(fields=['status', 'requested_at'], name='ticket_anal_status__unassign_idx'),
        ),
        migrations.AddIndex(
            model_name='ticketanalysisnewunassignrequest',
            index=models.Index(fields=['ticket_id', 'status'], name='ticket_anal_ticket__unassign_idx'),
        ),
        migrations.RunPython(seed_ism_admin_work_group, migrations.RunPython.noop),
    ]
