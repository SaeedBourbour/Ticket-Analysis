"""
Management command برای وارد کردن سلسله مراتب سرویس‌ها از داده‌های جدول
این command داده‌های Primary Service, Sub Service, Micro Service را وارد می‌کند
و ServiceName را بر اساس قوانین زیر ایجاد می‌کند:
- اگر Micro Service Name خالی باشد: در MicroService همان Sub Service Name ذخیره می‌شود
  و در ServiceName فقط Sub Service Name می‌آید
- اگر Micro Service Name خالی نباشد: همان روال قبلی (Sub Service Name + Micro Service Name)
"""
from django.core.management.base import BaseCommand
from django.db import transaction
from django.contrib.auth.models import User
from services.models import Service, SubService, MicroService, ServiceName
from django.utils import timezone


class Command(BaseCommand):
    help = 'Import service hierarchy data (Primary Service, Sub Service, Micro Service)'

    def add_arguments(self, parser):
        parser.add_argument(
            '--user',
            type=str,
            default='admin',
            help='Username for created_by field (default: admin)',
        )
        parser.add_argument(
            '--yes',
            action='store_true',
            help='Run automatically without confirmation',
        )

    def handle(self, *args, **options):
        username = options['user']
        auto_yes = options['yes']

        # دریافت کاربر
        try:
            user = User.objects.get(username=username)
        except User.DoesNotExist:
            # اگر کاربر یافت نشد، از اولین superuser استفاده کن
            user = User.objects.filter(is_superuser=True).first()
            if not user:
                self.stdout.write(self.style.ERROR(f'❌ کاربر "{username}" یافت نشد و هیچ superuser وجود ندارد!'))
                self.stdout.write('لطفاً یک کاربر معتبر وارد کنید یا ابتدا یک superuser ایجاد کنید.')
                return
            else:
                self.stdout.write(self.style.WARNING(f'⚠️  کاربر "{username}" یافت نشد. از superuser "{user.username}" استفاده می‌شود.'))

        # داده‌های جدول
        # فرمت: (Primary Service Name, Sub Service Name, Micro Service Name (Optional))
        service_data = [
            # Probe Systems
            ('Probe Systems', 'ParsPlus', ''),
            ('Probe Systems', 'SQM', ''),
            ('Probe Systems', 'Faraz', ''),
            ('Probe Systems', 'Pars', ''),
            ('Probe Systems', 'Kankash', ''),
            ('Probe Systems', 'Faraz Plus', ''),
            ('Probe Systems', 'SQM', 'Tableau'),
            ('Probe Systems', 'Probless', 'Tableau'),
            ('Probe Systems', 'Probless borderline', 'Tableau'),
            ('Probe Systems', 'IMS Probe', 'Tableau'),
            ('Probe Systems', 'SVC Probe', 'Tableau'),
            ('Probe Systems', 'SPC Probe', 'Tableau'),
            ('Probe Systems', 'vEPC Probe', 'Tableau'),
            
            # OSS & NMS
            ('OSS & NMS', '1 ENM', ''),
            ('OSS & NMS', '2 ENM', ''),
            ('OSS & NMS', '3 ENM', ''),
            ('OSS & NMS', 'Netact', ''),
            ('OSS & NMS', 'I2000', ''),
            ('OSS & NMS', 'U2000', ''),
            ('OSS & NMS', 'MAE', ''),
            ('OSS & NMS', 'NCE', ''),
            ('OSS & NMS', 'eSight', 'ICS Storage'),
            ('OSS & NMS', 'eSight', 'OSS'),
            ('OSS & NMS', 'KARA', 'OSS'),
            ('OSS & NMS', 'Rubika', ''),
            ('OSS & NMS', 'Shad', ''),
            ('OSS & NMS', 'Virtual Class', ''),
            
            # Monitoring
            ('Monitoring', 'Zabbix', 'Behsa'),
            ('Monitoring', 'Zabbix', 'IPBB'),
            ('Monitoring', 'Zabbix', 'NOP'),
            ('Monitoring', 'Zabbix', 'ICS'),
            ('Monitoring', 'SolarWinds', ''),
            ('Monitoring', 'PRTG', ''),
            ('Monitoring', 'Appmanager', ''),
            
            # Ticketing Systems
            ('Ticketing Systems', 'SDM', ''),
            ('Ticketing Systems', 'Simfa', ''),
            ('Ticketing Systems', 'iProcess', ''),
            ('Ticketing Systems', 'Jira', 'Service Desk'),
            ('Ticketing Systems', 'Jira', 'Service Desk'),  # Duplicate in table
            
            # Infrastructure
            ('Infrastructure', 'Openstack', ''),
            ('Infrastructure', 'Vcenter', ''),
            ('Infrastructure', 'OpenShift', ''),
            ('Infrastructure', 'Harvester', ''),
            ('Infrastructure', 'Antivirus', 'Kaspersky'),
            ('Infrastructure', 'Antivirus', 'Padvish'),
            ('Infrastructure', 'Antivirus', 'Symantec'),
            ('Infrastructure', 'Mail Server', 'Microsoft Exchange'),
            ('Infrastructure', 'DHCP', 'Microsoft Exchange'),
            ('Infrastructure', 'DNS', 'Microsoft Exchange'),
            ('Infrastructure', 'XDR', 'KATA'),
            ('Infrastructure', 'EDR', 'KATA'),
            ('Infrastructure', 'Log Management', 'ELK'),
            ('Infrastructure', 'Log Management', 'Splunk'),
            ('Infrastructure', 'Log Management', 'Parham'),
            ('Infrastructure', 'Log Management', 'Ravin'),
            ('Infrastructure', 'VPN Server', 'Keyhan'),
            ('Infrastructure', 'VPN Server', 'Forti Client'),
            ('Infrastructure', 'VPN Server', 'Tarigh'),
            ('Infrastructure', 'PAM Server', 'Arcon'),
            ('Infrastructure', 'PAM Server', 'Wallix'),
            ('Infrastructure', 'PAM Server', 'Raymon'),
            ('Infrastructure', 'PAM Server', 'ParsPAM'),
            ('Infrastructure', 'OTP', 'FreeIP'),
            ('Infrastructure', 'NTP', 'FreeIP'),
            ('Infrastructure', 'VI', 'FreeIP'),
            ('Infrastructure', 'Backup', 'Veam'),
            ('Infrastructure', 'Storage', 'Veam'),
            ('Infrastructure', 'SCCM', 'Veam'),
            ('Infrastructure', 'VDI', 'Veam'),
            ('Infrastructure', 'VDI', 'Internet'),
            ('Infrastructure', 'DCIM', 'Internet'),
            ('Infrastructure', 'DDoS', 'Internet'),
            ('Infrastructure', 'DLP', 'Internet'),
            ('Infrastructure', 'Network Switch', 'Internet'),
            ('Infrastructure', 'FireWall', 'Internet'),
            ('Infrastructure', 'IPAM', 'Internet'),
            ('Infrastructure', 'WSUS', 'Internet'),
            ('Infrastructure', 'REPO', 'Satelite'),
            ('Infrastructure', 'REPO', 'Nexus'),
            
            # Internal Portal
            ('Internal Portal', 'iDoc', ''),
            ('Internal Portal', 'MCI Portal', ''),
            
            # Core CS
            ('Core CS', 'CS', ''),
            ('Core CS', 'IMS', ''),
            ('Core CS', 'SVC', ''),
            
            # Core PS
            ('Core PS', 'SPC', ''),
            ('Core PS', 'EPC', ''),
            ('Core PS', 'vEPC', ''),
            ('Core PS', 'PS', ''),
            
            # Core VAS
            ('Core VAS', 'PeykASA', ''),
            ('Core VAS', 'CVAS', ''),
            
            # IPCC
            ('IPCC', 'TelC', ''),
            ('IPCC', 'TelC Reporting', 'Yakand'),
            ('IPCC', 'TelC Ticketing', 'Yakand'),
            ('IPCC', 'Huawei', 'Yakand'),
        ]

        self.stdout.write(self.style.WARNING('=' * 70))
        self.stdout.write(self.style.WARNING('⚠️  وارد کردن سلسله مراتب سرویس‌ها'))
        self.stdout.write(self.style.WARNING('=' * 70))
        self.stdout.write('')
        self.stdout.write(f'📊 تعداد رکوردها: {len(service_data)}')
        self.stdout.write(f'👤 کاربر ایجادکننده: {user.username}')
        self.stdout.write('')

        # تایید از کاربر
        if not auto_yes:
            confirm = input('آیا مطمئن هستید که می‌خواهید ادامه دهید؟ (yes/no): ')
            if confirm.lower() not in ['yes', 'y']:
                self.stdout.write(self.style.SUCCESS('عملیات لغو شد.'))
                return

        self.stdout.write('')
        self.stdout.write('🔄 شروع وارد کردن داده‌ها...')
        self.stdout.write('')

        created_services = {}
        created_subservices = {}
        created_microservices = {}
        created_servicenames = []
        skipped_count = 0

        for idx, (primary_name, sub_name, micro_name) in enumerate(service_data, 1):
            try:
                with transaction.atomic():
                    # 1. ایجاد یا دریافت Service (Primary Service)
                    if primary_name not in created_services:
                        service, created = Service.objects.get_or_create(
                            service_name=primary_name,
                            defaults={'created_by': user}
                        )
                        created_services[primary_name] = service
                        if created:
                            self.stdout.write(f'[{idx}/{len(service_data)}] ✓ Service ایجاد شد: {primary_name}')
                    else:
                        service = created_services[primary_name]

                    # 2. ایجاد یا دریافت SubService
                    subservice_key = (primary_name, sub_name)
                    if subservice_key not in created_subservices:
                        subservice, created = SubService.objects.get_or_create(
                            service=service,
                            subservice_name=sub_name,
                            defaults={'created_by': user}
                        )
                        created_subservices[subservice_key] = subservice
                        if created:
                            self.stdout.write(f'   ✓ SubService ایجاد شد: {sub_name}')
                    else:
                        subservice = created_subservices[subservice_key]

                    # 3. پردازش Micro Service Name
                    # اگر Micro Service Name خالی باشد، آن را با Sub Service Name پر می‌کنیم
                    if not micro_name or micro_name.strip() == '':
                        final_micro_name = sub_name  # همان Sub Service Name
                    else:
                        final_micro_name = micro_name.strip()

                    # 4. ایجاد یا دریافت MicroService
                    microservice_key = (subservice.subservice_id, final_micro_name)
                    if microservice_key not in created_microservices:
                        # بررسی وجود MicroService با همین نام برای این SubService
                        existing_micro = MicroService.objects.filter(
                            subservice=subservice,
                            microservice_name=final_micro_name
                        ).first()
                        
                        if existing_micro:
                            microservice = existing_micro
                        else:
                            # پیدا کردن آخرین microservice_id در کل جدول (نه فقط برای این subservice)
                            # چون microservice_id یک primary key است و باید در کل جدول unique باشد
                            last_micro = MicroService.objects.all().order_by('-microservice_id').first()
                            
                            if last_micro:
                                new_microservice_id = last_micro.microservice_id + 1
                            else:
                                new_microservice_id = 1
                            
                            # بررسی اینکه آیا این ID از قبل وجود دارد (برای اطمینان)
                            while MicroService.objects.filter(microservice_id=new_microservice_id).exists():
                                new_microservice_id += 1
                            
                            microservice = MicroService.objects.create(
                                subservice=subservice,
                                microservice_name=final_micro_name,
                                microservice_id=new_microservice_id,  # تنظیم دستی ID
                                is_default=False,
                                created_by=user
                            )
                            self.stdout.write(f'   ✓ MicroService ایجاد شد: {final_micro_name} (ID: {new_microservice_id})')
                        
                        created_microservices[microservice_key] = microservice
                    else:
                        microservice = created_microservices[microservice_key]

                    # 5. ایجاد ServiceName
                    # اگر Micro Service Name اصلی خالی بود:
                    #   - micro_service_name در ServiceName = None (برای منطق)
                    #   - service_name = فقط Sub Service Name
                    # در غیر این صورت:
                    #   - micro_service_name = Micro Service Name اصلی
                    #   - service_name = Sub Service Name + Micro Service Name
                    if not micro_name or micro_name.strip() == '':
                        servicename_micro_name = None  # None برای منطق ServiceName
                        service_name_value = sub_name  # فقط Sub Service Name
                    else:
                        servicename_micro_name = micro_name.strip()  # Micro Service Name اصلی
                        service_name_value = f"{sub_name} {micro_name.strip()}"  # ترکیب

                    # ایجاد CodeProject موقت برای ServiceName (8 رقم)
                    # از service_id, subservice_id, microservice_id استفاده می‌کنیم
                    temp_code = f"{service.service_id:03d}{subservice.subservice_id:05d}"[:8]
                    
                    # بررسی وجود ServiceName با همین code_project و مشخصات
                    existing_servicename = ServiceName.objects.filter(
                        code_project=temp_code,
                        sub_service_name=sub_name,
                        micro_service_name=servicename_micro_name
                    ).first()

                    if not existing_servicename:
                        servicename = ServiceName.objects.create(
                            code_project=temp_code,
                            primary_service_name=primary_name,
                            sub_service_name=sub_name,
                            micro_service_name=servicename_micro_name,  # None اگر micro_name خالی بود
                            service_name=service_name_value,  # به صورت صریح تنظیم شده
                            created_by=user
                        )
                        created_servicenames.append(servicename)
                        self.stdout.write(f'   ✓ ServiceName ایجاد شد: {service_name_value} (Code: {temp_code})')
                    else:
                        skipped_count += 1
                        self.stdout.write(f'   - ServiceName از قبل وجود دارد: {service_name_value}')

            except Exception as e:
                self.stdout.write(self.style.ERROR(f'   ✗ خطا در رکورد {idx}: {str(e)}'))
                continue

        self.stdout.write('')
        self.stdout.write(self.style.SUCCESS('=' * 70))
        self.stdout.write(self.style.SUCCESS('✅ وارد کردن داده‌ها با موفقیت انجام شد!'))
        self.stdout.write(self.style.SUCCESS('=' * 70))
        self.stdout.write('')
        self.stdout.write(f'📊 خلاصه:')
        self.stdout.write(f'   - تعداد Service ایجاد شده: {len(created_services)}')
        self.stdout.write(f'   - تعداد SubService ایجاد شده: {len(created_subservices)}')
        self.stdout.write(f'   - تعداد MicroService ایجاد شده: {len(created_microservices)}')
        self.stdout.write(f'   - تعداد ServiceName ایجاد شده: {len(created_servicenames)}')
        self.stdout.write(f'   - تعداد رکوردهای رد شده: {skipped_count}')
        self.stdout.write('')
        self.stdout.write('💡 نکته:')
        self.stdout.write('   - برای رکوردهایی که Micro Service Name خالی بود،')
        self.stdout.write('     همان Sub Service Name در MicroService ذخیره شد')
        self.stdout.write('   - در ServiceName، اگر Micro Service Name خالی بود،')
        self.stdout.write('     فقط Sub Service Name ذخیره شد')

