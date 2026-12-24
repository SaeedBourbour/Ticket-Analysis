# services/management/commands/create_user_roles.py
# -*- coding: utf-8 -*-
from django.core.management.base import BaseCommand
from django.contrib.auth.models import User
from services.models import UserRole


class Command(BaseCommand):
    help = 'Create UserRole for existing users that do not have UserRole'

    def handle(self, *args, **options):
        users = User.objects.all()
        created_count = 0
        updated_count = 0
        
        for user in users:
            try:
                # بررسی وجود UserRole
                if hasattr(user, 'user_role'):
                    user_role = user.user_role
                    # اگر UserRole وجود دارد، بررسی می‌کنیم که role_type درست باشد
                    if not user_role.role_type:
                        # اگر role_type خالی است، بر اساس is_staff تنظیم می‌کنیم
                        user_role.role_type = 'admin' if user.is_staff or user.is_superuser else 'normal'
                        user_role.save()
                        updated_count += 1
                        self.stdout.write(
                            self.style.SUCCESS(f'UserRole updated for user "{user.username}"')
                        )
                else:
                    # اگر UserRole وجود ندارد، ایجاد می‌کنیم
                    role_type = 'admin' if user.is_staff or user.is_superuser else 'normal'
                    UserRole.objects.create(
                        user=user,
                        role_type=role_type
                    )
                    created_count += 1
                    self.stdout.write(
                        self.style.SUCCESS(f'UserRole created for user "{user.username}" (type: {role_type})')
                    )
            except UserRole.DoesNotExist:
                # اگر UserRole وجود ندارد، ایجاد می‌کنیم
                role_type = 'admin' if user.is_staff or user.is_superuser else 'normal'
                UserRole.objects.create(
                    user=user,
                    role_type=role_type
                )
                created_count += 1
                self.stdout.write(
                    self.style.SUCCESS(f'UserRole created for user "{user.username}" (type: {role_type})')
                )
            except Exception as e:
                self.stdout.write(
                    self.style.ERROR(f'Error for user "{user.username}": {str(e)}')
                )
        
        self.stdout.write(
            self.style.SUCCESS(
                f'\nCompleted: {created_count} UserRoles created, {updated_count} UserRoles updated'
            )
        )

