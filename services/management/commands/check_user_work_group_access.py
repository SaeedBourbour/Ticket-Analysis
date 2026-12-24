"""Diagnose Work Group page access for a user (prod troubleshooting)."""
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError

from services.models import PagePermission, WorkGroupUser
from services.permissions import check_page_permission

NAV_PAGES = [
    ('new_service', 'منو: سرویس جدید'),
    ('ticket_analysis_new', 'منو: Ticket Analysis New'),
    ('my_projects', 'منو: لیست سرویس‌ها'),
    ('service_tree', 'منو: درختواره سرویس‌ها'),
    ('manage_departments', 'منو ادمین: مدیریت دپارتمان‌ها'),
    ('user_logs', 'Admin menu: User Logs'),
]

OTHER_PAGES = [
    ('service_delivery', 'تحویل سرویس (لینک در منو نیست)'),
    ('edit_catalog', 'ویرایش اطلاعات سرویس'),
    ('edit_project', 'ویرایش پروژه'),
    ('edit_basic_info', 'ویرایش سرویس کد'),
    ('dashboard', 'داشبورد'),
    ('search', 'جستجو'),
    ('bulk_import', 'ورود انبوه'),
]


class Command(BaseCommand):
    help = (
        'Show Work Group membership and page access for a user. '
        'Use on production when group permissions seem ignored.'
    )

    def _safe_write(self, msg='', style=None):
        enc = getattr(self.stdout, 'encoding', None) or 'utf-8'
        text = str(msg).encode(enc, errors='backslashreplace').decode(enc, errors='backslashreplace')
        if style:
            self.stdout.write(style(text))
        else:
            self.stdout.write(text)

    def add_arguments(self, parser):
        parser.add_argument('username', help='Django username to inspect')
        parser.add_argument(
            '--all-pages',
            action='store_true',
            help='Also list pages not shown in the main navbar.',
        )

    def handle(self, *args, **options):
        username = options['username'].strip()
        try:
            user = User.objects.get(username=username)
        except User.DoesNotExist as exc:
            raise CommandError(f'User not found: {username}') from exc

        self._safe_write(f'User: {user.username} (id={user.id})')
        self._safe_write(
            f'  active={user.is_active} staff={user.is_staff} superuser={user.is_superuser}',
        )

        django_groups = list(user.groups.values_list('name', flat=True))
        if django_groups:
            self._safe_write(
                '  Django auth groups (NOT used by this app): ' + ', '.join(django_groups),
                self.style.WARNING,
            )
        else:
            self._safe_write('  Django auth groups: (none)')

        memberships = WorkGroupUser.objects.filter(user=user).select_related('work_group')
        if not memberships.exists():
            self._safe_write(
                '  Work Group membership: NONE — add user via '
                'Admin > Work Groups > [group] > Users',
                self.style.ERROR,
            )
        else:
            self._safe_write('  Work Group membership:')
            for m in memberships:
                wg = m.work_group
                flag = 'active' if wg.is_active else 'INACTIVE'
                style = self.style.SUCCESS if wg.is_active else self.style.ERROR
                self._safe_write(f'    - {wg.group_name} (id={wg.group_id}, {flag})', style)
                perms = PagePermission.objects.filter(work_group=wg).order_by('page_name')
                if not perms.exists():
                    self._safe_write('        page permissions: (none)')
                    continue
                for p in perms:
                    if p.can_access:
                        self._safe_write(f'        + {p.page_name}')
                    else:
                        self._safe_write(
                            f'        ! {p.page_name} (can_access=False — treated as DENY)',
                            self.style.WARNING,
                        )

        pages = list(NAV_PAGES)
        if options['all_pages']:
            pages += OTHER_PAGES

        self._safe_write('')
        self._safe_write('Effective page access (check_page_permission):')
        for page_name, label in pages:
            ok = check_page_permission(user, page_name)
            line = f'  {"OK" if ok else "NO"}  {page_name} — {label}'
            self._safe_write(line, self.style.SUCCESS if ok else self.style.ERROR)

        if user.is_staff or user.is_superuser:
            self._safe_write(
                '\nNote: staff/superuser always pass page checks (full access). '
                'Test with a normal user account.',
                self.style.WARNING,
            )
