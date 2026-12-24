"""Diagnose / grant Ticket Analysis engagement FAB for specific users."""
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError

from services.models import FieldPermission, PagePermission, WorkGroup, WorkGroupUser
from services.permissions import (
    TICKET_ANALYSIS_FIELD_ENGAGEMENT_FAB,
    TICKET_ANALYSIS_PAGE_NAME,
    can_use_ticket_analysis_engagement_fab,
    check_page_permission,
)


class Command(BaseCommand):
    help = (
        'Diagnose engagement FAB visibility, and optionally grant it to users '
        'via their work groups (e.g. Arezoo, s.masoumi).'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--users',
            nargs='+',
            default=['Arezoo', 's.masoumi'],
            help='Usernames to diagnose/grant (default: Arezoo s.masoumi)',
        )
        parser.add_argument(
            '--grant',
            action='store_true',
            help='Grant engagement_fab (can_view) on Ticket Analysis for each user work group that already has ticket_analysis page access',
        )
        parser.add_argument(
            '--group',
            default='',
            help='Optional exact work group name to grant on (instead of all TA groups of the users)',
        )

    def handle(self, *args, **options):
        usernames = options['users']
        grant = options['grant']
        group_name = (options.get('group') or '').strip()

        for username in usernames:
            try:
                user = User.objects.get(username=username)
            except User.DoesNotExist as exc:
                raise CommandError(f'User not found: {username}') from exc

            self.stdout.write('')
            self.stdout.write(f'=== {username} ===')
            self.stdout.write(f'  is_superuser={user.is_superuser} is_staff={user.is_staff} is_active={user.is_active}')
            self.stdout.write(f'  check_page_permission(ticket_analysis)={check_page_permission(user, TICKET_ANALYSIS_PAGE_NAME)}')
            self.stdout.write(f'  can_use_ticket_analysis_engagement_fab={can_use_ticket_analysis_engagement_fab(user)}')

            memberships = WorkGroupUser.objects.filter(user=user).select_related('work_group')
            if not memberships.exists():
                self.stdout.write(self.style.WARNING('  No work group memberships.'))
                continue

            for wu in memberships:
                g = wu.work_group
                ta = PagePermission.objects.filter(
                    work_group=g, page_name=TICKET_ANALYSIS_PAGE_NAME, can_access=True
                ).exists()
                fab = FieldPermission.objects.filter(
                    work_group=g,
                    page_name=TICKET_ANALYSIS_PAGE_NAME,
                    field_name=TICKET_ANALYSIS_FIELD_ENGAGEMENT_FAB,
                ).first()
                self.stdout.write(
                    f'  group={g.group_name!r} active={g.is_active} '
                    f'TA_page={ta} fab_can_view={fab.can_view if fab else None}'
                )

        if not grant:
            self.stdout.write('')
            self.stdout.write('Diagnosis only. Re-run with --grant to create/enable engagement_fab.')
            return

        if group_name:
            groups = list(WorkGroup.objects.filter(group_name=group_name, is_active=True))
            if not groups:
                raise CommandError(f'Work group not found/active: {group_name}')
        else:
            groups = []
            for username in usernames:
                user = User.objects.get(username=username)
                for wu in WorkGroupUser.objects.filter(user=user, work_group__is_active=True).select_related('work_group'):
                    g = wu.work_group
                    has_ta = PagePermission.objects.filter(
                        work_group=g, page_name=TICKET_ANALYSIS_PAGE_NAME, can_access=True
                    ).exists()
                    if has_ta and g not in groups:
                        groups.append(g)

        if not groups:
            raise CommandError('No eligible work groups with ticket_analysis page access found.')

        for g in groups:
            PagePermission.objects.update_or_create(
                work_group=g,
                page_name=TICKET_ANALYSIS_PAGE_NAME,
                defaults={'page_url': 'ticket_analysis', 'can_access': True},
            )
            fp, created = FieldPermission.objects.update_or_create(
                work_group=g,
                page_name=TICKET_ANALYSIS_PAGE_NAME,
                field_name=TICKET_ANALYSIS_FIELD_ENGAGEMENT_FAB,
                defaults={
                    'field_label': 'نمایش دکمه شناور ثبت لاگ (تماس، ایمیل، جلسه و ارجاع)',
                    'can_view': True,
                    'can_edit': False,
                },
            )
            if not created and not fp.can_view:
                fp.can_view = True
                fp.save(update_fields=['can_view', 'updated_at'])
            self.stdout.write(self.style.SUCCESS(
                f'Granted engagement_fab on group={g.group_name!r} (created={created})'
            ))

        self.stdout.write('')
        self.stdout.write('After grant:')
        for username in usernames:
            user = User.objects.get(username=username)
            ok = can_use_ticket_analysis_engagement_fab(user)
            style = self.style.SUCCESS if ok else self.style.ERROR
            self.stdout.write(style(f'  {username}: can_use_fab={ok}'))
