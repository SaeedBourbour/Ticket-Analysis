from django.db import migrations


def seed_assign_all_tickets_field(apps, schema_editor):
    """Grant All Tickets assign (without system admin) to dispatcher / ISM admin groups."""
    WorkGroup = apps.get_model('services', 'WorkGroup')
    PagePermission = apps.get_model('services', 'PagePermission')
    FieldPermission = apps.get_model('services', 'FieldPermission')

    for group_name in ('Ticket Analysis_User', 'ISM_Admin'):
        group = WorkGroup.objects.filter(group_name=group_name).first()
        if not group:
            continue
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
            field_name='assign_all_tickets',
            defaults={
                'field_label': 'Assign All Tickets to ISM users',
                'can_view': True,
                'can_edit': True,
            },
        )


def unseed_assign_all_tickets_field(apps, schema_editor):
    FieldPermission = apps.get_model('services', 'FieldPermission')
    FieldPermission.objects.filter(
        page_name='ticket_analysis_new',
        field_name='assign_all_tickets',
    ).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('services', '0099_widen_tan_source_file_status'),
    ]

    operations = [
        migrations.RunPython(seed_assign_all_tickets_field, unseed_assign_all_tickets_field),
    ]
