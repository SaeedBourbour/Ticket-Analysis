"""
Management command برای پاک کردن تمام کاربران به جز superuser
این دستور برای آماده‌سازی پروژه برای انتقال به سرور عملیاتی استفاده می‌شود
"""
from django.core.management.base import BaseCommand
from django.contrib.auth.models import User
from services.models import UserActivityLog, UserLoginLog
from django.db import transaction


class Command(BaseCommand):
    help = 'Remove all users except superuser (GrayMan) and their related logs'

    def add_arguments(self, parser):
        parser.add_argument(
            '--yes',
            action='store_true',
            help='Run automatically without confirmation',
        )
        parser.add_argument(
            '--username',
            type=str,
            default='GrayMan',
            help='Username of the superuser to keep (default: GrayMan)',
        )

    def handle(self, *args, **options):
        auto_yes = options['yes']
        superuser_username = options['username']

        self.stdout.write(self.style.WARNING('=' * 70))
        self.stdout.write(self.style.WARNING('WARNING: This operation will delete all users except superuser'))
        self.stdout.write(self.style.WARNING('=' * 70))
        self.stdout.write('')

        # بررسی وجود superuser
        try:
            superuser = User.objects.get(username=superuser_username)
            if not superuser.is_superuser:
                self.stdout.write(self.style.ERROR(f'ERROR: User "{superuser_username}" is not a superuser!'))
                return
        except User.DoesNotExist:
            self.stdout.write(self.style.ERROR(f'ERROR: User "{superuser_username}" not found!'))
            return

        # شمارش کاربران
        all_users = User.objects.all()
        users_to_delete = User.objects.exclude(username=superuser_username)
        users_count = users_to_delete.count()
        
        # شمارش لاگ‌ها
        activity_logs_count = UserActivityLog.objects.exclude(user=superuser).count()
        login_logs_count = UserLoginLog.objects.exclude(user=superuser).count()

        self.stdout.write('Statistics:')
        self.stdout.write(f'   - Total users: {all_users.count()}')
        self.stdout.write(f'   - Users to delete: {users_count}')
        self.stdout.write(f'   - Protected user: {superuser_username} (ID: {superuser.id})')
        self.stdout.write(f'   - Activity logs to delete: {activity_logs_count}')
        self.stdout.write(f'   - Login logs to delete: {login_logs_count}')
        self.stdout.write('')

        if users_count == 0:
            self.stdout.write(self.style.SUCCESS('No users to delete.'))
            return

        # تأیید از کاربر
        if not auto_yes:
            confirm = input('Are you sure you want to proceed? (yes/no): ')
            if confirm.lower() != 'yes':
                self.stdout.write(self.style.WARNING('Operation cancelled.'))
                return

        # انجام عملیات حذف
        try:
            with transaction.atomic():
                # حذف لاگ‌های Activity
                if activity_logs_count > 0:
                    deleted_activity = UserActivityLog.objects.exclude(user=superuser).delete()
                    self.stdout.write(self.style.SUCCESS(f'{deleted_activity[0]} Activity logs deleted.'))

                # حذف لاگ‌های Login
                if login_logs_count > 0:
                    deleted_login = UserLoginLog.objects.exclude(user=superuser).delete()
                    self.stdout.write(self.style.SUCCESS(f'{deleted_login[0]} Login logs deleted.'))

                # حذف کاربران
                deleted_users = users_to_delete.delete()
                self.stdout.write(self.style.SUCCESS(f'{deleted_users[0]} users deleted.'))

                self.stdout.write('')
                self.stdout.write(self.style.SUCCESS('=' * 70))
                self.stdout.write(self.style.SUCCESS('Operation completed successfully!'))
                self.stdout.write(self.style.SUCCESS('=' * 70))
                self.stdout.write(f'User "{superuser_username}" was protected and remains.')
                self.stdout.write('')

        except Exception as e:
            self.stdout.write(self.style.ERROR(f'Error deleting users: {str(e)}'))
            import traceback
            self.stdout.write(self.style.ERROR(traceback.format_exc()))
            raise

