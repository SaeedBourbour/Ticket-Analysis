"""
Management command to initialize default values for catalog ComboBoxes
"""
from django.core.management.base import BaseCommand
from django.contrib.auth.models import User
from services.models import (
    ServiceAvailability, ServiceInfraModel, ServiceSupportLevel,
    MGNServiceLevel, ServiceTargetExternal
)

class Command(BaseCommand):
    help = 'Initialize default values for catalog ComboBoxes'

    def handle(self, *args, **options):
        # Get or create a system user for created_by
        system_user, _ = User.objects.get_or_create(
            username='system',
            defaults={
                'email': 'system@example.com',
                'first_name': 'System',
                'last_name': 'User',
                'is_staff': False,
                'is_superuser': False,
            }
        )
        
        # Service Availability defaults
        availability_defaults = [
            'Standalone',
            'Active/Active',
            'Active/Passive',
            'SPOF',
            'HA in Site',
        ]
        
        self.stdout.write('Adding Service Availability defaults...')
        for name in availability_defaults:
            obj, created = ServiceAvailability.objects.get_or_create(
                availability_name=name,
                defaults={'created_by': system_user}
            )
            if created:
                self.stdout.write(self.style.SUCCESS(f'  [OK] Created: {name}'))
            else:
                self.stdout.write(self.style.WARNING(f'  [-] Already exists: {name}'))
        
        # Service Infra Model defaults
        infra_defaults = [
            'IaaS',
            'PaaS',
            'SaaS',
            'Colocation',
        ]
        
        self.stdout.write('Adding Service Infra Model defaults...')
        for name in infra_defaults:
            obj, created = ServiceInfraModel.objects.get_or_create(
                infra_name=name,
                defaults={'created_by': system_user}
            )
            if created:
                self.stdout.write(self.style.SUCCESS(f'  [OK] Created: {name}'))
            else:
                self.stdout.write(self.style.WARNING(f'  [-] Already exists: {name}'))
        
        # Service Support Level defaults
        support_level_defaults = [
            'Platinum',
            'Gold',
            'Silver',
            'Bronze',
            'Basic',
        ]
        
        self.stdout.write('Adding Service Support Level defaults...')
        for name in support_level_defaults:
            obj, created = ServiceSupportLevel.objects.get_or_create(
                support_level_name=name,
                defaults={'created_by': system_user}
            )
            if created:
                self.stdout.write(self.style.SUCCESS(f'  [OK] Created: {name}'))
            else:
                self.stdout.write(self.style.WARNING(f'  [-] Already exists: {name}'))
        
        # NGN Service Level defaults
        ngn_defaults = [
            'uRLLC',
            'eMBB',
            'mMTC',
        ]
        
        self.stdout.write('Adding NGN Service Level defaults...')
        for name in ngn_defaults:
            obj, created = MGNServiceLevel.objects.get_or_create(
                mgn_level_name=name,
                defaults={'created_by': system_user}
            )
            if created:
                self.stdout.write(self.style.SUCCESS(f'  [OK] Created: {name}'))
            else:
                self.stdout.write(self.style.WARNING(f'  [-] Already exists: {name}'))
        
        # Service Target (External) defaults
        target_defaults = [
            'B2C',
            'B2B',
            'B2G',
            'B2B2C',
        ]
        
        self.stdout.write('Adding Service Target (External) defaults...')
        for name in target_defaults:
            obj, created = ServiceTargetExternal.objects.get_or_create(
                target_name=name,
                defaults={'created_by': system_user}
            )
            if created:
                self.stdout.write(self.style.SUCCESS(f'  [OK] Created: {name}'))
            else:
                self.stdout.write(self.style.WARNING(f'  [-] Already exists: {name}'))
        
        self.stdout.write(self.style.SUCCESS('\n[OK] All default values initialized successfully!'))

