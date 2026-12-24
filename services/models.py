# services/models.py
from django.db import models
from django.contrib.auth.models import User
from django.utils import timezone
from django.core.exceptions import ValidationError
from decimal import Decimal
import re

class UserLoginLog(models.Model):
    """لاگ ورود کاربران"""
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    login_time = models.DateTimeField(default=timezone.now)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    
    class Meta:
        db_table = 'user_login_logs'
        ordering = ['-login_time']
    
    def __str__(self):
        return f"{self.user.username} - {self.login_time}"

class Service(models.Model):
    """جدول سرویس‌های اصلی"""
    service_id = models.IntegerField(primary_key=True)
    service_name = models.CharField(max_length=255, unique=True)
    description = models.TextField(null=True, blank=True, verbose_name="توضیحات Primary Service")
    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(User, on_delete=models.CASCADE)
    is_deleted = models.BooleanField(default=False, verbose_name="حذف شده")
    deleted_at = models.DateTimeField(null=True, blank=True, verbose_name="تاریخ حذف")
    deleted_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='deleted_primary_services', verbose_name="حذف شده توسط"
    )
    
    class Meta:
        db_table = 'services'
        ordering = ['service_name']
    
    def __str__(self):
        return f"{self.service_name} ({self.service_id})"
    
    def save(self, *args, **kwargs):
        # اگر service_id تعیین نشده، آخرین ID را پیدا کن و +1 کن
        # Primary Service Code باید بین 100 تا 999 باشد و unique باشه
        if not self.service_id:
            last_service = Service.objects.order_by('-service_id').first()
            if not last_service:
                self.service_id = 100  # شروع از 100
            else:
                # پیدا کردن اولین عدد خالی بین 100 تا 999
                next_id = last_service.service_id + 1
                if next_id > 999:
                    # اگر به 999 رسیدیم، اولین عدد خالی را پیدا کن
                    existing_ids = set(Service.objects.values_list('service_id', flat=True))
                    for candidate_id in range(100, 1000):
                        if candidate_id not in existing_ids:
                            self.service_id = candidate_id
                            break
                    else:
                        raise ValidationError('تمام کدهای Primary Service (100-999) استفاده شده‌اند.')
                else:
                    self.service_id = next_id
        else:
            # اگر service_id تعیین شده، بررسی کن که بین 100 تا 999 باشد
            if self.service_id < 100 or self.service_id > 999:
                raise ValidationError('Primary Service Code باید بین 100 تا 999 باشد.')
            # بررسی unique بودن
            existing = Service.objects.filter(service_id=self.service_id).exclude(pk=self.pk if self.pk else None).first()
            if existing:
                raise ValidationError(f'Primary Service Code {self.service_id} قبلاً استفاده شده است.')
        super().save(*args, **kwargs)

class SubService(models.Model):
    """جدول زیرسرویس‌ها"""
    subservice_id = models.IntegerField(primary_key=True)
    subservice_name = models.CharField(max_length=255)
    description = models.TextField(null=True, blank=True, verbose_name="توضیحات Sub Service")
    service = models.ForeignKey(Service, on_delete=models.CASCADE, related_name='subservices')
    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(User, on_delete=models.CASCADE)
    is_deleted = models.BooleanField(default=False, verbose_name="حذف شده")
    deleted_at = models.DateTimeField(null=True, blank=True, verbose_name="تاریخ حذف")
    deleted_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='deleted_subservices', verbose_name="حذف شده توسط"
    )
    
    class Meta:
        db_table = 'subservices'
        unique_together = ['service', 'subservice_name']  # نام زیرسرویس در هر سرویس یونیک باشه
        ordering = ['service', 'subservice_name']
    
    def __str__(self):
        return f"{self.service.service_name} -> {self.subservice_name} ({self.subservice_id})"
    
    def save(self, *args, **kwargs):
        # SubService Code باید 4 رقمی باشد و از 1001 تا 9999
        # و باید unique باشد (globally unique)
        if not self.subservice_id:
            # پیدا کردن آخرین SubService برای تولید کد بعدی
            last_subservice = SubService.objects.order_by('-subservice_id').first()
            
            if last_subservice:
                # اگر SubService وجود دارد، +1 کن
                next_id = last_subservice.subservice_id + 1
                # بررسی محدودیت 1001-9999
                if next_id > 9999:
                    # اگر به 9999 رسیدیم، اولین عدد خالی را پیدا کن
                    existing_ids = set(SubService.objects.values_list('subservice_id', flat=True))
                    for candidate_id in range(1001, 10000):
                        if candidate_id not in existing_ids:
                            self.subservice_id = candidate_id
                            break
                    else:
                        raise ValidationError('تمام کدهای SubService (1001-9999) استفاده شده‌اند.')
                else:
                    # اگر next_id کمتر از 1001 است، از 1001 شروع کن
                    self.subservice_id = max(1001, next_id)
            else:
                # اگر اولین SubService است، از 1001 شروع کن
                self.subservice_id = 1001
        else:
            # اگر subservice_id تعیین شده، بررسی کن که بین 1001 تا 9999 باشد
            if self.subservice_id < 1001 or self.subservice_id > 9999:
                raise ValidationError('SubService Code باید بین 1001 تا 9999 باشد.')
            # بررسی unique بودن
            existing = SubService.objects.filter(subservice_id=self.subservice_id).exclude(pk=self.pk if self.pk else None).first()
            if existing:
                raise ValidationError(f'SubService Code {self.subservice_id} قبلاً استفاده شده است.')
        
        super().save(*args, **kwargs)

class MicroService(models.Model):
    """جدول ریزسرویس‌ها"""
    microservice_id = models.IntegerField(primary_key=True)
    microservice_name = models.CharField(max_length=255, null=True, blank=True)
    description = models.TextField(null=True, blank=True, verbose_name="توضیحات Micro Service")
    subservice = models.ForeignKey(SubService, on_delete=models.CASCADE, related_name='microservices')
    is_default = models.BooleanField(default=False)  # آیا این ریزسرویس پیش‌فرض است؟
    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(User, on_delete=models.CASCADE)
    is_deleted = models.BooleanField(default=False, verbose_name="حذف شده")
    deleted_at = models.DateTimeField(null=True, blank=True, verbose_name="تاریخ حذف")
    deleted_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='deleted_microservices', verbose_name="حذف شده توسط"
    )
    
    class Meta:
        db_table = 'microservices'
        ordering = ['microservice_id']
    
    def __str__(self):
        display_name = self.microservice_name or 'پیش‌فرض'
        return f"{self.subservice.subservice_name} -> {display_name} ({self.microservice_id})"
    
    def save(self, *args, **kwargs):
        skip_tree_rules = kwargs.pop('skip_tree_rules', False)
        if skip_tree_rules:
            super().save(*args, **kwargs)
            return

        # MicroService Code باید به ازای هر SubService Code مقادیر unique داشته باشد
        if not self.subservice or not self.subservice.subservice_id:
            raise ValidationError('SubService باید قبل از MicroService ذخیره شود.')
        
        if not self.microservice_name or (isinstance(self.microservice_name, str) and self.microservice_name.strip() == ''):
            self.microservice_name = 'پیش فرض'
            self.is_default = True
        else:
            if isinstance(self.microservice_name, str):
                self.microservice_name = self.microservice_name.strip()
            self.is_default = False
            
            existing_name = MicroService.objects.filter(
                subservice=self.subservice,
                microservice_name=self.microservice_name,
                is_deleted=False,
            ).exclude(pk=self.pk if self.pk else None).first()
            if existing_name:
                raise ValidationError(f'MicroService با نام "{self.microservice_name}" برای این SubService از قبل وجود دارد.')
        
        subservice_id = self.subservice.subservice_id
        
        if not self.microservice_id:
            if self.is_default:
                existing_default = MicroService.objects.filter(
                    subservice=self.subservice,
                    is_default=True,
                    is_deleted=False,
                ).exclude(pk=self.pk if self.pk else None).first()
                if existing_default:
                    raise ValidationError('برای این SubService قبلاً یک MicroService پیش‌فرض ایجاد شده است.')
                self.microservice_id = subservice_id * 100 + 0
            else:
                last_micro = MicroService.objects.filter(
                    subservice=self.subservice,
                    is_default=False
                ).order_by('-microservice_id').first()
                
                if last_micro:
                    last_id_str = str(last_micro.microservice_id)
                    subservice_id_str = str(subservice_id)
                    
                    if last_id_str.startswith(subservice_id_str):
                        sequence_str = last_id_str[len(subservice_id_str):]
                        try:
                            sequence = int(sequence_str) + 1
                            if sequence > 99:
                                existing_ids = set()
                                for micro in MicroService.objects.filter(subservice=self.subservice, is_default=False):
                                    micro_id_str = str(micro.microservice_id)
                                    if micro_id_str.startswith(subservice_id_str):
                                        seq = int(micro_id_str[len(subservice_id_str):])
                                        existing_ids.add(seq)
                                
                                for candidate_seq in range(1, 100):
                                    if candidate_seq not in existing_ids:
                                        sequence = candidate_seq
                                        break
                                else:
                                    raise ValidationError(f'تعداد MicroService برای SubService {subservice_id} به حداکثر رسیده است (99).')
                        except ValueError:
                            sequence = 1
                    else:
                        sequence = 1
                else:
                    sequence = 1
                
                self.microservice_id = subservice_id * 100 + sequence
        else:
            microservice_id_str = str(self.microservice_id)
            subservice_id_str = str(subservice_id)
            
            if microservice_id_str.startswith(subservice_id_str):
                sequence_str = microservice_id_str[len(subservice_id_str):]
                try:
                    sequence = int(sequence_str)
                    if sequence < 0 or sequence > 99:
                        raise ValidationError('MicroService Code باید بین 00 تا 99 باشد.')
                except ValueError:
                    raise ValidationError('فرمت MicroService ID نامعتبر است.')
            else:
                raise ValidationError(f'MicroService ID باید با SubService ID ({subservice_id}) شروع شود.')
            
            existing = MicroService.objects.filter(
                microservice_id=self.microservice_id
            ).exclude(pk=self.pk if self.pk else None).first()
            if existing:
                raise ValidationError(f'MicroService با ID {self.microservice_id} از قبل وجود دارد.')
            
            sequence = int(microservice_id_str[len(subservice_id_str):])
            if sequence == 0 and not self.is_default:
                raise ValidationError('کد 00 فقط برای MicroService پیش‌فرض قابل استفاده است.')
            if sequence != 0 and self.is_default:
                existing_default = MicroService.objects.filter(
                    subservice=self.subservice,
                    is_default=True,
                    is_deleted=False,
                ).exclude(pk=self.pk if self.pk else None).first()
                if existing_default:
                    raise ValidationError('برای این SubService قبلاً یک MicroService پیش‌فرض ایجاد شده است.')
        
        super().save(*args, **kwargs)


def micro_sequence_from_id(microservice_id, subservice_id):
    """Return Micro 2-digit sequence (0–99) from composite microservice_id, or None."""
    if microservice_id is None or subservice_id is None:
        return None
    mid = str(microservice_id)
    sid = str(subservice_id)
    if mid.startswith(sid) and len(mid) > len(sid):
        try:
            seq = int(mid[len(sid):])
            if 0 <= seq <= 99:
                return seq
        except ValueError:
            return None
    return None


def used_micro_sequences_for_sub(service, subservice):
    """MM values already taken under this Primary + Sub.

    Occupancy is the 9-digit PK itself, including soft-deleted rows. Retired codes
    must never be reused.
    """
    used = set()
    prefix = f"{str(service.service_id).zfill(3)}{str(subservice.subservice_id).zfill(4)}"
    for fc in CodeProj.objects.values_list('final_code', flat=True):
        code = (fc or '').strip()
        if len(code) >= 9 and code[:7] == prefix:
            try:
                used.add(int(code[7:9]))
            except ValueError:
                pass
    return used


def _unique_microservice_name(subservice, base_name):
    name = (base_name or '').strip() or 'Service'
    existing = set(
        MicroService.objects.filter(subservice=subservice).values_list('microservice_name', flat=True)
    )
    if name not in existing:
        return name
    n = 2
    while f"{name} ({n})" in existing:
        n += 1
    return f"{name} ({n})"


def get_or_create_microservice_for_sequence(subservice, sequence, service_name, created_by):
    ms_id = subservice.subservice_id * 100 + sequence
    existing = MicroService.objects.filter(microservice_id=ms_id).first()
    if existing:
        return existing
    if sequence == 0:
        default = MicroService.objects.filter(subservice=subservice, is_default=True).first()
        if default:
            return default
        ms = MicroService(
            subservice=subservice,
            microservice_name='',
            created_by=created_by,
            microservice_id=ms_id,
        )
        ms.save()
        return ms
    ms = MicroService(
        subservice=subservice,
        microservice_name=_unique_microservice_name(subservice, service_name),
        created_by=created_by,
        microservice_id=ms_id,
        is_default=False,
    )
    ms.save()
    return ms


def preview_final_code_for_new_service(service, subservice, preferred_micro=None):
    """9-digit final_code that would be allocated next (does not create rows).

    Extra ServiceNames under a Sub take the next free MM (00–99) without a MicroService row.
    preferred_micro is ignored so instances stay attached to the Sub.
    """
    used = used_micro_sequences_for_sub(service, subservice)
    seq = None
    for s in range(0, 100):
        if s not in used:
            seq = s
            break
    if seq is None:
        return None
    return f"{str(service.service_id).zfill(3)}{str(subservice.subservice_id).zfill(4)}{str(seq).zfill(2)}"


def allocate_next_microservice_for_new_code_proj(service, subservice, preferred_micro, service_name, created_by):
    """
    Allocate the next 9-digit code under this Sub.
    Does not create extra MicroService rows. The selected Micro is attached on CodeProj separately.
    """
    used = used_micro_sequences_for_sub(service, subservice)
    prefix = f"{str(service.service_id).zfill(3)}{str(subservice.subservice_id).zfill(4)}"
    for seq in range(0, 100):
        if seq in used:
            continue
        candidate = f"{prefix}{str(seq).zfill(2)}"
        if CodeProj.objects.filter(pk=candidate).exists():
            continue
        return None, seq
    raise ValidationError(
        'Maximum of 100 services (codes 00–99) already exist under this Sub Service.'
    )


class CodeProj(models.Model):
    """جدول اصلی پروژه‌ها با کد نهایی"""
    final_code = models.CharField(max_length=100, primary_key=True)  # کد نهایی (بدون محدودیت طول)
    service = models.ForeignKey(Service, on_delete=models.CASCADE)
    subservice = models.ForeignKey(SubService, on_delete=models.CASCADE)
    microservice = models.ForeignKey(MicroService, on_delete=models.CASCADE, null=True, blank=True)
    
    # فیلدهای اختیاری مرحله دوم (همه به صورت TextField برای nvarchar(MAX) در SQL Server)
    irm_phm_id = models.TextField(null=True, blank=True, verbose_name="Physical Machine ID")
    irm_vm_id = models.TextField(null=True, blank=True, verbose_name="Virtual Machine ID")
    rack_dataset_id = models.TextField(null=True, blank=True, verbose_name="Rack_DataSet_ID")
    rackunit_id = models.TextField(null=True, blank=True, verbose_name="RackUnit_ID")
    vdi_id = models.TextField(null=True, blank=True, verbose_name="VDI_ID")
    nr_id = models.TextField(null=True, blank=True, verbose_name="NR_ID")
    network_id = models.TextField(null=True, blank=True, verbose_name="Network_ID")
    dcim = models.TextField(null=True, blank=True, verbose_name="DCIM")
    prj_sdm_key = models.TextField(null=True, blank=True, verbose_name="PRJ_SDM_Key")
    service_description_id = models.TextField(null=True, blank=True, verbose_name="ServiceDescription_ID")
    ipbb_ipam = models.TextField(null=True, blank=True, verbose_name="IPBB_iPAM")
    
    # ServiceDeliveryCode - کد تحویل سرویس (از 100000 شروع می‌شود)
    service_delivery_code = models.CharField(max_length=50, null=True, blank=True, verbose_name="ServiceDeliveryCode")
    
    # Vendor ID - شناسه Vendor سرویس
    vendor_id = models.CharField(max_length=50, null=True, blank=True, verbose_name="Vendor ID")
    
    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(User, on_delete=models.CASCADE)
    is_deleted = models.BooleanField(default=False, verbose_name="حذف شده")
    deleted_at = models.DateTimeField(null=True, blank=True, verbose_name="تاریخ حذف")
    
    # فیلد تایید - 0: در حال بررسی، 1: تایید شده، 2: رد شده
    approve = models.IntegerField(default=0, choices=[(0, 'در حال بررسی'), (1, 'تایید شده'), (2, 'رد شده')], verbose_name="وضعیت تایید")
    
    class Meta:
        db_table = 'code_proj'
        ordering = ['-created_at']
    
    def __str__(self):
        return f"Code: {self.final_code} - {self.service.service_name}"
    
    def generate_final_code(self):
        """تولید کد نهایی با ساختار سلسله مراتبی صحیح - 9 رقم"""
        import logging
        logger = logging.getLogger(__name__)
        
        # Service code (3 digits) - استفاده مستقیم از service_id (100-999)
        service_code = str(self.service.service_id).zfill(3)
        logger.info(f"Service code: {service_code} (ID: {self.service.service_id})")
        
        # SubService code (4 digits) - استفاده مستقیم از subservice_id (1001-9999)
        subservice_code = str(self.subservice.subservice_id).zfill(4)
        logger.info(f"SubService code: {subservice_code} (ID: {self.subservice.subservice_id})")
        
        # MicroService code (2 digits) - استخراج sequence از microservice_id ترکیبی
        # microservice_id به صورت {subservice_id}{sequence} است (مثلاً 100100, 100101, 100201)
        # ما sequence (2 رقم آخر) را استخراج می‌کنیم
        if self.microservice:
            microservice_id_str = str(self.microservice.microservice_id)
            subservice_id_str = str(self.subservice.subservice_id)
            
            if microservice_id_str.startswith(subservice_id_str):
                # استخراج sequence (2 رقم آخر)
                sequence_str = microservice_id_str[len(subservice_id_str):]
                try:
                    sequence = int(sequence_str)
                    micro_code = str(sequence).zfill(2)
                except ValueError:
                    logger.warning(f"Could not extract sequence from microservice_id {microservice_id_str}, using 00")
                    micro_code = '00'
            else:
                logger.warning(f"MicroService ID {microservice_id_str} doesn't match SubService {subservice_id_str}, using 00")
                micro_code = '00'
            logger.info(f"MicroService code: {micro_code} (ID: {self.microservice.microservice_id}, Sequence: {sequence_str if 'sequence_str' in locals() else 'N/A'})")
        else:
            micro_code = '00'
            logger.info("No MicroService - using 00")
        
        # کد نهایی: 3 + 4 + 2 = 9 رقم
        final_code = f"{service_code}{subservice_code}{micro_code}"
        logger.info(f"Final generated code: {final_code} (9 digits)")
        
        return final_code
    
    def save(self, *args, **kwargs):
        # لاگ برای دیباگ
        import logging
        logger = logging.getLogger(__name__)
        logger.info(f"CodeProj.save() called - final_code: {self.final_code}, irm_phm_id: {self.irm_phm_id}, irm_vm_id: {self.irm_vm_id}")
        
        # اگر کد نهایی تعیین نشده، خودکار تولید کن
        if not self.final_code:
            self.final_code = self.generate_final_code()
        
        try:
            result = super().save(*args, **kwargs)
            logger.info(f"CodeProj.save() completed successfully - final_code: {self.final_code}")
            return result
        except Exception as e:
            logger.error(f"Error in CodeProj.save(): {str(e)}")
            import traceback
            traceback.print_exc()
            raise
    
    def get_service_details(self):
        """بازگشت جزئیات کامل سرویس"""
        # استخراج sequence از microservice_id ترکیبی
        if self.microservice:
            microservice_id_str = str(self.microservice.microservice_id)
            subservice_id_str = str(self.subservice.subservice_id)
            if microservice_id_str.startswith(subservice_id_str):
                sequence_str = microservice_id_str[len(subservice_id_str):]
                try:
                    sequence = int(sequence_str)
                    microservice_code = str(sequence).zfill(2)
                except ValueError:
                    microservice_code = '00'
            else:
                microservice_code = '00'
        else:
            microservice_code = '00'
        
        return {
            'service_name': self.service.service_name,
            'subservice_name': self.subservice.subservice_name,
            'microservice_name': self.microservice.microservice_name if self.microservice else 'پیش‌فرض',
            'final_code': self.final_code,
            'service_code': str(self.service.service_id).zfill(3),
            'subservice_code': str(self.subservice.subservice_id).zfill(4),
            'microservice_code': microservice_code,
        }


class ServiceDeliveryRecord(models.Model):
    """رکورد هر بار تحویل سرویس: ذخیره Delivery Info (تاریخ، نوع، توضیحات، تحویل‌دهنده) به‌همراه کد تحویل.
    آیتم‌های تحویل (Delivery Items) در جداول Mediator ذخیره می‌شوند."""
    service_delivery_code = models.CharField(max_length=50, db_index=True, verbose_name="Service Delivery Code")
    final_code = models.CharField(max_length=100, db_index=True, verbose_name="Final Code (ProjectId)")
    delivery_date = models.DateTimeField(null=True, blank=True, verbose_name="Delivery Date")
    delivery_type = models.CharField(max_length=50, null=True, blank=True, verbose_name="Delivery Type")  # permanent, temporary, communication
    delivery_description = models.TextField(null=True, blank=True, verbose_name="Delivery Description")
    department = models.CharField(max_length=255, null=True, blank=True, verbose_name="Department")
    delivered_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="delivery_records", verbose_name="Delivered By (User)")
    delivered_by_name = models.CharField(max_length=255, null=True, blank=True, verbose_name="Delivered By (Custom Name)")
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = 'service_delivery_record'
        ordering = ['-created_at']
        verbose_name = 'رکورد تحویل سرویس'
        verbose_name_plural = 'رکوردهای تحویل سرویس'

    def __str__(self):
        return f"{self.service_delivery_code} | {self.final_code}"


class DeliveryPersonName(models.Model):
    """نام‌های دلخواه تحویل‌دهنده که کاربران در صفحه تحویل سرویس وارد می‌کنند؛ در لیست Delivered By نمایش داده می‌شوند."""
    name = models.CharField(max_length=255, unique=True, verbose_name="نام و نام خانوادگی")
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = 'delivery_person_name'
        ordering = ['name']
        verbose_name = 'نام تحویل‌دهنده'
        verbose_name_plural = 'نام‌های تحویل‌دهنده'

    def __str__(self):
        return self.name


class ServiceMode(models.Model):
    """مدل حالت سرویس (قبلاً ServiceType بود)"""
    mode_id = models.AutoField(primary_key=True)
    mode_name = models.CharField(max_length=255, unique=True, verbose_name="حالت سرویس", default='نامشخص')
    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(User, on_delete=models.CASCADE)
    
    class Meta:
        db_table = 'service_modes'
        ordering = ['mode_name']
        verbose_name = 'حالت سرویس'
        verbose_name_plural = 'حالت‌های سرویس'
    
    def __str__(self):
        return self.mode_name


class ServiceType(models.Model):
    """مدل نوع سرویس (جدید)"""
    type_id = models.AutoField(primary_key=True)
    type_name = models.CharField(max_length=255, unique=True, verbose_name="نوع سرویس", default='New Service')
    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(User, on_delete=models.CASCADE)
    
    class Meta:
        db_table = 'service_types'
        ordering = ['type_name']
        verbose_name = 'نوع سرویس'
        verbose_name_plural = 'انواع سرویس'
    
    def __str__(self):
        return self.type_name


class ServicePriority(models.Model):
    priority_id = models.AutoField(primary_key=True)
    priority_name = models.CharField(max_length=100, unique=True, verbose_name="اولویت سرویس", default='متوسط')
    priority_level = models.IntegerField(default=3, verbose_name="سطح اولویت")
    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(User, on_delete=models.CASCADE)
    
    class Meta:
        db_table = 'service_priorities'
        ordering = ['priority_level', 'priority_name']
        verbose_name = 'اولویت سرویس'
        verbose_name_plural = 'اولویت‌های سرویس'
    
    def __str__(self):
        return self.priority_name

    @classmethod
    def get_default_low(cls, user):
        obj = cls.objects.filter(priority_name__iexact='Low').first()
        if obj:
            return obj
        return cls.objects.create(priority_name='Low', priority_level=4, created_by=user)


class ServiceAvailability(models.Model):
    availability_id = models.AutoField(primary_key=True)
    availability_name = models.CharField(max_length=100, unique=True, verbose_name="وضعیت دسترسی", default='نامشخص')
    availability_percentage = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True, verbose_name="درصد آپ تایم")
    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(User, on_delete=models.CASCADE)
    
    class Meta:
        db_table = 'service_availabilities'
        ordering = ['-availability_percentage', 'availability_name']
        verbose_name = 'وضعیت دسترسی'
        verbose_name_plural = 'وضعیت‌های دسترسی'
    
    def __str__(self):
        if self.availability_percentage:
            return f"{self.availability_name} ({self.availability_percentage}%)"
        return self.availability_name


class ServiceZone(models.Model):
    zone_id = models.AutoField(primary_key=True)
    zone_name = models.CharField(max_length=255, unique=True, verbose_name="منطقه سرویس", default='نامشخص')
    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(User, on_delete=models.CASCADE)
    
    class Meta:
        db_table = 'service_zones'
        ordering = ['zone_name']
        verbose_name = 'منطقه سرویس'
        verbose_name_plural = 'مناطق سرویس'
    
    def __str__(self):
        return self.zone_name


class ServiceStatus(models.Model):
    status_id = models.AutoField(primary_key=True)
    status_name = models.CharField(max_length=100, unique=True, verbose_name="وضعیت سرویس", default='نامشخص')
    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(User, on_delete=models.CASCADE)
    
    class Meta:
        db_table = 'service_statuses'
        ordering = ['status_name']
        verbose_name = 'وضعیت سرویس'
        verbose_name_plural = 'وضعیت‌های سرویس'
    
    def __str__(self):
        return self.status_name


class ServiceInfraModel(models.Model):
    """مدل زیرساخت سرویس"""
    infra_id = models.AutoField(primary_key=True)
    infra_name = models.CharField(max_length=255, unique=True, verbose_name="نام مدل زیرساخت")
    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(User, on_delete=models.CASCADE)
    
    class Meta:
        db_table = 'service_infra_models'
        verbose_name = 'مدل زیرساخت سرویس'
        verbose_name_plural = 'مدل‌های زیرساخت سرویس'
        ordering = ['infra_name']
    
    def __str__(self):
        return self.infra_name


class ServiceSupportLevel(models.Model):
    """سطح پشتیبانی سرویس"""
    support_level_id = models.AutoField(primary_key=True)
    support_level_name = models.CharField(max_length=255, unique=True, verbose_name="نام سطح پشتیبانی")
    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(User, on_delete=models.CASCADE)
    
    class Meta:
        db_table = 'service_support_levels'
        verbose_name = 'سطح پشتیبانی سرویس'
        verbose_name_plural = 'سطح‌های پشتیبانی سرویس'
        ordering = ['support_level_name']
    
    def __str__(self):
        return self.support_level_name


class MGNServiceLevel(models.Model):
    """سطح سرویس 5G Ready Services (قبلاً MGN)"""
    mgn_level_id = models.AutoField(primary_key=True)
    mgn_level_name = models.CharField(max_length=255, unique=True, verbose_name="نام سطح 5G Ready Services")
    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(User, on_delete=models.CASCADE)
    
    class Meta:
        db_table = 'mgn_service_levels'
        verbose_name = 'سطح سرویس 5G Ready Services'
        verbose_name_plural = 'سطح‌های سرویس 5G Ready Services'
        ordering = ['mgn_level_name']
    
    def __str__(self):
        return self.mgn_level_name


class ServiceTargetExternal(models.Model):
    """هدف سرویس (خارجی)"""
    target_id = models.AutoField(primary_key=True)
    target_name = models.CharField(max_length=255, unique=True, verbose_name="نام هدف سرویس")
    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(User, on_delete=models.CASCADE)
    
    class Meta:
        db_table = 'service_target_external'
        verbose_name = 'هدف سرویس (خارجی)'
        verbose_name_plural = 'اهداف سرویس (خارجی)'
        ordering = ['target_name']
    
    def __str__(self):
        return self.target_name


class ServiceCatalog(models.Model):
    service_code_id = models.CharField(max_length=50, primary_key=True, verbose_name="کد سرویس")
    
    # فیلدهای اجباری - ارتباط با جداول کمکی
    service_mode = models.ForeignKey(ServiceMode, on_delete=models.CASCADE, null=True, blank=True, verbose_name="حالت سرویس")
    service_type = models.ForeignKey(ServiceType, on_delete=models.CASCADE, null=True, blank=True, verbose_name="نوع سرویس")
    service_priority = models.ForeignKey(ServicePriority, on_delete=models.CASCADE, null=True, blank=True, verbose_name="اولویت سرویس")
    service_zone = models.ForeignKey(ServiceZone, on_delete=models.CASCADE, null=True, blank=True, verbose_name="منطقه سرویس")
    service_status = models.ForeignKey(ServiceStatus, on_delete=models.CASCADE, null=True, blank=True, verbose_name="وضعیت سرویس")
    
    # شرح سرویس - فیلد اختیاری
    service_description = models.TextField(null=True, blank=True, verbose_name="شرح سرویس")
    
    # فیلدهای جدید - استفاده از CharField برای جلوگیری از حذف داده‌های کاتالوگ هنگام حذف جداول lookup
    service_scope = models.CharField(max_length=20, null=True, blank=True, verbose_name="Service Scope",
                                     choices=[('Internal', 'Internal'), ('External', 'External')])
    service_availability = models.CharField(max_length=50, null=True, blank=True, verbose_name="وضعیت دسترسی", 
                                           choices=[('Standalone', 'Standalone'), ('Active/Active', 'Active/Active'), 
                                                   ('Active/Passive', 'Active/Passive'), ('SPOF', 'SPOF'), 
                                                   ('HA in Site', 'HA in Site')])
    service_infra_model = models.CharField(max_length=50, null=True, blank=True, verbose_name="مدل زیرساخت سرویس",
                                           choices=[('IaaS', 'IaaS'), ('PaaS', 'PaaS'), ('SaaS', 'SaaS'), ('Colocation', 'Colocation')])
    service_support_level = models.CharField(max_length=50, null=True, blank=True, verbose_name="سطح پشتیبانی سرویس",
                                             choices=[('Platinum', 'Platinum'), ('Gold', 'Gold'), ('Silver', 'Silver'), 
                                                     ('Bronze', 'Bronze'), ('Basic', 'Basic')])
    mgn_service_level = models.CharField(max_length=50, null=True, blank=True, verbose_name="سطح سرویس 5G Ready Services",
                                         choices=[('Legacy', 'Legacy'), ('uRLLC', 'uRLLC'), ('eMBB', 'eMBB'), ('mMTC', 'mMTC')])
    service_target = models.CharField(max_length=50, null=True, blank=True, verbose_name="هدف سرویس",
                                     choices=[('None', 'None'), ('B2C', 'B2C'), ('B2B', 'B2B'), ('B2G', 'B2G'), ('B2B2C', 'B2B2C')])
    throughput_size = models.DecimalField(max_digits=20, decimal_places=6, null=True, blank=True, verbose_name="اندازه Throughput")
    throughput_unit = models.CharField(max_length=10, choices=[('Mbps', 'Mbps'), ('Gbps', 'Gbps'), ('Tbps', 'Tbps')], default='Mbps', verbose_name="واحد Throughput")
    
    # فیلدهای اختیاری
    service_owner = models.CharField(max_length=255, blank=True, null=True, verbose_name="مالک سرویس")
    technical_contact = models.EmailField(blank=True, null=True, verbose_name="ایمیل پشتیبانی فنی")
    business_contact = models.EmailField(blank=True, null=True, verbose_name="ایمیل پشتیبانی تجاری")
    
    # فیلد مستندات
    service_documents = models.JSONField(default=dict, blank=True, verbose_name="مستندات سرویس")

    # Security section (catalog)
    SECURITY_ISSUE_CHOICES = [
        ('Permanent', 'Permanent'),
        ('Temporary', 'Temporary'),
        ('None', 'None'),
    ]
    SECURITY_STAGE_CHOICES = [
        ('0', '0'),
        ('1', '1'),
        ('2', '2'),
        ('3', '3'),
    ]
    security_issue = models.CharField(
        max_length=20, null=True, blank=True,
        choices=SECURITY_ISSUE_CHOICES, verbose_name="Security Issue",
    )
    security_date = models.DateField(null=True, blank=True, verbose_name="Security Date")
    security_stage = models.CharField(
        max_length=1, null=True, blank=True,
        choices=SECURITY_STAGE_CHOICES, verbose_name="Security Stage",
    )
    security_desc = models.TextField(null=True, blank=True, verbose_name="Security Desc")
    security_attachment_enabled = models.BooleanField(default=False, verbose_name="Security Attachment")
    security_attachments = models.JSONField(default=dict, blank=True, verbose_name="Security Attachments")
    
    # متادیتا
    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(User, on_delete=models.CASCADE)
    updated_at = models.DateTimeField(auto_now=True)
    is_deleted = models.BooleanField(default=False, verbose_name="حذف شده")
    deleted_at = models.DateTimeField(null=True, blank=True, verbose_name="تاریخ حذف")
    
    # فیلد تایید - 0: در حال بررسی، 1: تایید شده، 2: رد شده
    approve = models.IntegerField(default=0, choices=[(0, 'در حال بررسی'), (1, 'تایید شده'), (2, 'رد شده')], verbose_name="وضعیت تایید")
    
    class Meta:
        db_table = 'service_catalog'
        verbose_name = 'کاتالوگ سرویس'
        verbose_name_plural = 'کاتالوگ سرویس‌ها'
    
    def __str__(self):
        return f"Catalog: {self.service_code_id}"
    
    @property
    def code_proj(self):
        """دریافت CodeProj مرتبط"""
        try:
            return CodeProj.objects.get(final_code=self.service_code_id)
        except CodeProj.DoesNotExist:
            return None
    
    @property
    def throughput_display(self):
        """نمایش Throughput با واحد"""
        if self.throughput_size:
            throughput_decimal = Decimal(str(self.throughput_size))
            if throughput_decimal == throughput_decimal.to_integral_value():
                throughput_str = str(int(throughput_decimal))
            else:
                throughput_str = str(throughput_decimal.normalize())
            unit = self.get_throughput_unit_display() if self.throughput_unit else ''
            return f"{throughput_str} {unit}".strip()
        return None


class ServiceInfoRecord(models.Model):
    """Snapshot of Service Info dashboard fields, keyed by 9-digit service code."""
    final_code = models.CharField(max_length=50, primary_key=True, verbose_name="Service code")
    service_name = models.CharField(max_length=510, blank=True, default='', verbose_name="ServiceName")
    aa = models.CharField(max_length=8, default='No', verbose_name="A-A")
    as_flag = models.CharField(max_length=8, default='No', verbose_name="A-S")
    dr = models.CharField(max_length=8, default='No', verbose_name="DR")
    gdr = models.CharField(max_length=8, default='No', verbose_name="GDR")
    severity = models.CharField(max_length=50, blank=True, default='', verbose_name="Sevirity")
    dept = models.CharField(max_length=255, blank=True, default='', verbose_name="Dept")
    owner = models.CharField(max_length=255, blank=True, default='', verbose_name="Owner")
    contractor = models.CharField(max_length=255, blank=True, default='', verbose_name="Contractor")
    mode = models.CharField(max_length=255, blank=True, default='', verbose_name="Mode")
    servers_ph = models.CharField(max_length=50, blank=True, default='', verbose_name="Servers PH")
    servers_vm = models.CharField(max_length=50, blank=True, default='', verbose_name="Servers VM")
    cloud = models.CharField(max_length=255, blank=True, default='', verbose_name="Cloud")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'service_info'
        verbose_name = 'Service Info'
        verbose_name_plural = 'Service Info'
        ordering = ['service_name', 'final_code']

    def __str__(self):
        return f"{self.service_name or self.final_code}"


class ServiceOwnerType(models.Model):
    owner_type_id = models.AutoField(primary_key=True)
    owner_type_name = models.CharField(max_length=255, unique=True, verbose_name="نوع مالک")
    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(User, on_delete=models.CASCADE)
    
    class Meta:
        db_table = 'service_owner_types'
        verbose_name = 'نوع مالک سرویس'
        verbose_name_plural = 'انواع مالک سرویس'
    
    def __str__(self):
        return self.owner_type_name


class ServiceDepartment(models.Model):
    department_id = models.AutoField(primary_key=True)
    department_name = models.CharField(max_length=255, unique=True, verbose_name="نام بخش")
    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(User, on_delete=models.CASCADE)
    
    class Meta:
        db_table = 'service_departments'
        verbose_name = 'بخش سازمانی'
        verbose_name_plural = 'بخش‌های سازمانی'
    
    def __str__(self):
        return self.department_name


class DepartmentNode(models.Model):
    """ساختار سلسله‌مراتبی دپارتمان‌ها (درختواره داینامیک با عمق دلخواه).

    هر گره = یک اداره/واحد + مشخصات مسئول آن سطح.
    یک مدیر ارشد می‌تواند چند مدیر زیرمجموعه داشته باشد؛
    هر مدیر می‌تواند چند کارشناس داشته باشد — عمق و شاخه‌ها آزادند.
    """
    ROLE_CEO = 'ceo'
    ROLE_DEPUTY = 'deputy'
    ROLE_SENIOR = 'senior_manager'
    ROLE_MANAGER = 'manager'
    ROLE_SENIOR_EXPERT = 'senior_expert'
    ROLE_EXPERT = 'expert'
    ROLE_CHOICES = [
        (ROLE_CEO, 'مدیریت عامل'),
        (ROLE_DEPUTY, 'معاونت'),
        (ROLE_SENIOR, 'مدیریت ارشد'),
        (ROLE_MANAGER, 'مدیریت'),
        (ROLE_SENIOR_EXPERT, 'کارشناس ارشد'),
        (ROLE_EXPERT, 'کارشناس'),
    ]

    id = models.AutoField(primary_key=True)
    code = models.CharField(
        max_length=50,
        null=True,
        blank=True,
        verbose_name="شماره / کد",
        help_text="شماره یا کد یکتا برای نمایش در انتخاب‌ها (مثلاً 1، 1-1، 201)"
    )
    name = models.CharField(max_length=255, verbose_name="نام اداره / واحد (فارسی)")
    name_en = models.CharField(
        max_length=255,
        null=True,
        blank=True,
        verbose_name="نام اداره / واحد (انگلیسی)",
    )
    parent = models.ForeignKey(
        'self',
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='children',
        verbose_name="والد"
    )
    manager = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='managed_department_nodes',
        verbose_name="مسئول / مدیر (کاربر)"
    )
    manager_name = models.CharField(
        max_length=255,
        null=True,
        blank=True,
        verbose_name="نام مسئول / مدیر (متنی)"
    )
    # مشخصات مسئول این سطح (درختواره سازمانی)
    person_full_name = models.CharField(
        max_length=255,
        null=True,
        blank=True,
        verbose_name="نام و نام خانوادگی",
    )
    person_username = models.CharField(
        max_length=150,
        null=True,
        blank=True,
        verbose_name="Username",
    )
    person_mobile = models.CharField(
        max_length=20,
        null=True,
        blank=True,
        verbose_name="شماره همراه",
    )
    building = models.CharField(
        max_length=255,
        null=True,
        blank=True,
        verbose_name="ساختمان",
    )
    role = models.CharField(
        max_length=32,
        choices=ROLE_CHOICES,
        null=True,
        blank=True,
        verbose_name="سمت",
        help_text="مدیریت عامل / معاونت / مدیریت ارشد / مدیریت / کارشناس ارشد / کارشناس",
    )
    sort_order = models.PositiveIntegerField(default=0, verbose_name="ترتیب نمایش")
    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(User, on_delete=models.CASCADE)
    
    class Meta:
        db_table = 'department_nodes'
        verbose_name = 'گره دپارتمان'
        verbose_name_plural = 'دپارتمان‌ها (سلسله‌مراتبی)'
        ordering = ['sort_order', 'name']
    
    def __str__(self):
        return self.name

    @property
    def role_label(self):
        return dict(self.ROLE_CHOICES).get(self.role or '', '') or ''

    @property
    def person_display(self):
        full = (self.person_full_name or self.manager_name or '').strip()
        if full:
            return full
        if self.manager_id:
            return (self.manager.get_full_name() or self.manager.username or '').strip()
        return ''

    def depth_level(self):
        """سطح درخت (۰ = ریشه)، مطابق lvlهای تخته سفید."""
        depth = 0
        current = self.parent
        seen = set()
        while current is not None and current.id not in seen:
            seen.add(current.id)
            depth += 1
            current = current.parent
        return depth


class ServiceOwner(models.Model):
    owner_id = models.AutoField(primary_key=True)
    service_code = models.CharField(max_length=50, verbose_name="کد سرویس")
    service_name = models.CharField(max_length=255, verbose_name="نام سرویس")
    
    # فیلدهای اصلی
    owner_name = models.CharField(max_length=255, null=True, blank=True, verbose_name="نام مالک")
    owner_type = models.ForeignKey(ServiceOwnerType, on_delete=models.CASCADE, null=True, blank=True, verbose_name="نوع مالک")
    email = models.EmailField(null=True, blank=True, verbose_name="ایمیل")
    cell_phone = models.CharField(max_length=20, null=True, blank=True, verbose_name="تلفن همراه")
    location_address = models.CharField(max_length=500, null=True, blank=True, verbose_name="آدرس و موقعیت")
    department = models.ForeignKey(ServiceDepartment, on_delete=models.CASCADE, null=True, blank=True, verbose_name="بخش")
    department_node = models.ForeignKey(
        'DepartmentNode',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='service_owners',
        verbose_name="دپارتمان (سلسله‌مراتبی)"
    )
    description = models.TextField(null=True, blank=True, verbose_name="توضیحات")
    
    # متادیتا
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)
    created_by = models.ForeignKey(User, on_delete=models.CASCADE)
    is_deleted = models.BooleanField(default=False, verbose_name="حذف شده")
    deleted_at = models.DateTimeField(null=True, blank=True, verbose_name="تاریخ حذف")
    
    # فیلد تایید - 0: در حال بررسی، 1: تایید شده، 2: رد شده
    approve = models.IntegerField(default=0, choices=[(0, 'در حال بررسی'), (1, 'تایید شده'), (2, 'رد شده')], verbose_name="وضعیت تایید")
    
    class Meta:
        db_table = 'service_owner'
        verbose_name = 'مالک سرویس'
        verbose_name_plural = 'مالکان سرویس'
        constraints = [
            models.UniqueConstraint(
                fields=['service_code', 'email'],
                condition=models.Q(email__isnull=False),
                name='unique_service_email'
            )
        ]
    
    def __str__(self):
        return f"{self.service_code} - {self.owner_name}"
    
    @property
    def code_proj(self):
        """دریافت CodeProj مرتبط"""
        try:
            return CodeProj.objects.get(final_code=self.service_code)
        except CodeProj.DoesNotExist:
            return None
    
    def clean(self):
        """اعتبارسنجی تلفن همراه"""
        if self.cell_phone:
            phone = re.sub(r'[^\d+]', '', self.cell_phone)
            if phone and not re.match(r'^(\+98|0)?9\d{9}$', phone):
                raise ValidationError({'cell_phone': 'فرمت تلفن همراه صحیح نیست. مثال: 09123061701'})


class ServiceVendor(models.Model):
    """Vendor سرویس"""
    vendor_id = models.AutoField(primary_key=True)
    service_code = models.CharField(max_length=50, verbose_name="کد سرویس")
    service_name = models.CharField(max_length=255, verbose_name="نام سرویس")
    
    # اطلاعات شرکت
    company_name = models.CharField(max_length=255, null=True, blank=True, verbose_name="نام شرکت")
    company_address = models.TextField(null=True, blank=True, verbose_name="آدرس شرکت")
    company_phone = models.CharField(max_length=20, null=True, blank=True, verbose_name="شماره تماس شرکت")
    
    # اطلاعات مدیر پروژه
    project_manager_name = models.CharField(max_length=255, null=True, blank=True, verbose_name="نام و نام خانوادگی مدیر پروژه")
    project_manager_phone = models.CharField(max_length=20, null=True, blank=True, verbose_name="شماره تماس مدیر پروژه")
    
    # متادیتا
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)
    created_by = models.ForeignKey(User, on_delete=models.CASCADE)
    is_deleted = models.BooleanField(default=False, verbose_name="حذف شده")
    deleted_at = models.DateTimeField(null=True, blank=True, verbose_name="تاریخ حذف")
    
    # فیلد تایید - 0: در حال بررسی، 1: تایید شده، 2: رد شده
    approve = models.IntegerField(default=0, choices=[(0, 'در حال بررسی'), (1, 'تایید شده'), (2, 'رد شده')], verbose_name="وضعیت تایید")
    
    class Meta:
        db_table = 'service_vendor'
        verbose_name = 'Vendor سرویس'
        verbose_name_plural = 'Vendor های سرویس'
    
    def __str__(self):
        return f"{self.service_code} - {self.company_name or 'بدون نام'}"
    
    @property
    def code_proj(self):
        """دریافت CodeProj مرتبط"""
        try:
            return CodeProj.objects.get(final_code=self.service_code)
        except CodeProj.DoesNotExist:
            return None
    
    def clean(self):
        """اعتبارسنجی شماره تماس"""
        if self.company_phone:
            phone = re.sub(r'[^\d+]', '', self.company_phone)
            if phone and len(phone) < 10:
                raise ValidationError({'company_phone': 'فرمت شماره تماس صحیح نیست'})
        
        if self.project_manager_phone:
            phone = re.sub(r'[^\d+]', '', self.project_manager_phone)
            if phone and not re.match(r'^(\+98|0)?9\d{9}$', phone):
                raise ValidationError({'project_manager_phone': 'فرمت تلفن همراه صحیح نیست. مثال: 09123061701'})


class ServiceRequestTicket(models.Model):
    """
    Tickets entered for a service from Catalog / Edit Catalog.
    Shown on Service Details → Service Request & Ticket as a parent/child hierarchy.
    """
    TICKET_TYPE_SUGGESTIONS = (
        'NR', 'CR', 'IR', 'SR', 'INC', 'CHG', 'REQ', 'PROBLEM',
    )
    STATUS_RUNNING = 'Running'
    STATUS_COMPLETED = 'Completed'
    STATUS_CHOICES = (
        (STATUS_RUNNING, 'Running'),
        (STATUS_COMPLETED, 'Completed'),
    )

    ticket_pk = models.AutoField(primary_key=True)
    service_code = models.CharField(max_length=50, db_index=True, verbose_name='کد سرویس')
    ticket_id = models.CharField(max_length=128, verbose_name='Ticket ID')
    ticket_description = models.TextField(blank=True, default='', verbose_name='Ticket Description')
    ticket_type = models.CharField(max_length=64, db_index=True, verbose_name='Ticket Type')
    parent = models.ForeignKey(
        'self',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='children',
        verbose_name='Parent',
    )
    ticket_status = models.CharField(
        max_length=32,
        choices=STATUS_CHOICES,
        default=STATUS_RUNNING,
        db_index=True,
        verbose_name='Status',
    )

    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)
    created_by = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name='service_request_tickets_created',
    )
    is_deleted = models.BooleanField(default=False, verbose_name='حذف شده')
    deleted_at = models.DateTimeField(null=True, blank=True, verbose_name='تاریخ حذف')

    class Meta:
        db_table = 'service_request_ticket'
        verbose_name = 'Service Request Ticket'
        verbose_name_plural = 'Service Request Tickets'
        ordering = ['ticket_type', '-created_at']
        indexes = [
            models.Index(fields=['service_code', 'is_deleted']),
            models.Index(fields=['service_code', 'ticket_type']),
            models.Index(fields=['service_code', 'ticket_status']),
            models.Index(fields=['service_code', 'parent']),
        ]

    def __str__(self):
        return f'{self.service_code} [{self.ticket_type}] {self.ticket_id}'


class ServiceDesignArtifact(models.Model):
    """
    OCR / design-extract cache for Catalog design documents (HLD, LLD, Topology, …).
    One row per (service_code, source_doc_type); source_doc_type='_aggregate' is the UI merge.
    """
    STATUS_PENDING = 'pending'
    STATUS_RUNNING = 'running'
    STATUS_READY = 'ready'
    STATUS_FAILED = 'failed'
    STATUS_EMPTY = 'empty'
    STATUS_CHOICES = (
        (STATUS_PENDING, 'Pending'),
        (STATUS_RUNNING, 'Running'),
        (STATUS_READY, 'Ready'),
        (STATUS_FAILED, 'Failed'),
        (STATUS_EMPTY, 'Empty'),
    )

    artifact_id = models.AutoField(primary_key=True)
    service_code = models.CharField(max_length=50, db_index=True)
    source_doc_type = models.CharField(max_length=64, db_index=True, help_text='HLD/LLD/… or _aggregate')
    source_file_url = models.CharField(max_length=1024, blank=True, default='')
    source_file_hash = models.CharField(max_length=64, blank=True, default='')
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_PENDING)
    ocr_engines = models.JSONField(default=list, blank=True)
    raw_text = models.TextField(blank=True, default='')
    design_json = models.JSONField(default=dict, blank=True)
    preview_images = models.JSONField(default=list, blank=True)
    page_details = models.JSONField(default=list, blank=True)
    error_message = models.TextField(blank=True, default='')
    extracted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'service_design_artifact'
        verbose_name = 'Service Design Artifact'
        verbose_name_plural = 'Service Design Artifacts'
        unique_together = (('service_code', 'source_doc_type'),)
        indexes = [
            models.Index(fields=['service_code', 'status']),
        ]

    def __str__(self):
        return f'{self.service_code}:{self.source_doc_type} [{self.status}]'


class Department(models.Model):
    department_id = models.AutoField(primary_key=True)
    department_name = models.CharField(max_length=255, unique=True, verbose_name='نام دپارتمان')
    description = models.TextField(blank=True, null=True, verbose_name='توضیحات')
    created_by = models.ForeignKey(User, on_delete=models.CASCADE, verbose_name='ایجاد شده توسط')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='تاریخ ایجاد')
    updated_at = models.DateTimeField(auto_now=True, verbose_name='تاریخ بروزرسانی')
    
    class Meta:
        db_table = 'departments'
        verbose_name = 'دپارتمان'
        verbose_name_plural = 'دپارتمان‌ها'
        ordering = ['department_name']
    
    def __str__(self):
        return self.department_name


class UserActivityLog(models.Model):
    """لاگ فعالیت‌های کاربران"""
    ACTIVITY_TYPES = [
        ('view_dashboard', 'مشاهده داشبورد'),
        ('view_project', 'مشاهده پروژه'),
        ('edit_project', 'ویرایش پروژه'),
        ('delete_project', 'حذف پروژه'),
        ('create_project', 'ایجاد پروژه'),
        ('edit_catalog', 'ویرایش کاتالوگ'),
        ('delete_catalog', 'حذف کاتالوگ'),
        ('edit_owner', 'ویرایش مالک'),
        ('delete_owner', 'حذف مالک'),
        ('create_owner', 'ایجاد مالک'),
        ('edit_user', 'ویرایش کاربر'),
        ('delete_user', 'حذف کاربر'),
        ('login', 'ورود به سیستم'),
        ('logout', 'خروج از سیستم'),
    ]
    
    activity_id = models.AutoField(primary_key=True)
    user = models.ForeignKey(User, on_delete=models.CASCADE, verbose_name='کاربر')
    activity_type = models.CharField(max_length=50, choices=ACTIVITY_TYPES, verbose_name='نوع فعالیت')
    description = models.CharField(max_length=500, verbose_name='توضیحات')
    service_code = models.CharField(max_length=20, blank=True, null=True, verbose_name='کد سرویس')
    ip_address = models.GenericIPAddressField(blank=True, null=True, verbose_name='آدرس IP')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='تاریخ و زمان')
    
    class Meta:
        db_table = 'user_activity_logs'
        verbose_name = 'لاگ فعالیت'
        verbose_name_plural = 'لاگ فعالیت‌ها'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['user', '-created_at']),
            models.Index(fields=['activity_type', '-created_at']),
        ]
    
    def __str__(self):
        username = self.user.username if self.user else 'کاربر حذف شده'
        return f"{username} - {self.get_activity_type_display()} - {self.description}"


class UserRole(models.Model):
    """نوع کاربر: عادی یا ادمین"""
    ROLE_CHOICES = [
        ('normal', 'کاربر عادی'),
        ('admin', 'کاربر ادمین'),
    ]
    
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='user_role', verbose_name='کاربر')
    role_type = models.CharField(max_length=10, choices=ROLE_CHOICES, default='normal', verbose_name='نوع کاربر')
    created_at = models.DateTimeField(default=timezone.now, verbose_name='تاریخ ایجاد')
    updated_at = models.DateTimeField(auto_now=True, verbose_name='تاریخ بروزرسانی')
    
    class Meta:
        db_table = 'user_roles'
        verbose_name = 'نوع کاربر'
        verbose_name_plural = 'انواع کاربر'
    
    def __str__(self):
        return f"{self.user.username} - {self.get_role_type_display()}"
    
    @property
    def is_normal_user(self):
        """بررسی اینکه کاربر عادی است یا نه"""
        return self.role_type == 'normal'
    
    @property
    def is_admin_user(self):
        """بررسی اینکه کاربر ادمین است یا نه"""
        return self.role_type == 'admin'


class UserManager(models.Model):
    """رابطه بین کاربر عادی و مدیرانش"""
    normal_user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='assigned_managers', verbose_name='کاربر عادی')
    manager = models.ForeignKey(User, on_delete=models.CASCADE, related_name='managed_users', verbose_name='مدیر')
    is_main_manager = models.BooleanField(default=False, verbose_name='مدیر اصلی')
    created_at = models.DateTimeField(default=timezone.now, verbose_name='تاریخ ایجاد')
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='created_user_managers', verbose_name='ایجاد شده توسط')
    
    class Meta:
        db_table = 'user_managers'
        verbose_name = 'مدیر کاربر'
        verbose_name_plural = 'مدیران کاربران'
        unique_together = [('normal_user', 'manager')]
        indexes = [
            models.Index(fields=['normal_user', 'manager']),
        ]
    
    def __str__(self):
        return f"{self.normal_user.username} ← {self.manager.username} ({'مدیر اصلی' if self.is_main_manager else 'مدیر'})"


class ServiceDescriptionMediator(models.Model):
    """جدول Mediator برای ارتباط ServiceDescription_ID و ServiceDescription"""
    id = models.AutoField(primary_key=True)
    project_id = models.CharField(max_length=20, verbose_name="ProjectID", db_column='ProjectID', null=True, blank=True)
    service_description_id = models.TextField(verbose_name="ServiceDescription_ID")
    service_description = models.TextField(verbose_name="ServiceDescription")
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        db_table = 'Mediator_Service_Descrtption'
        verbose_name = 'Mediator شرح سرویس'
        verbose_name_plural = 'Mediator شرح سرویس‌ها'
    
    def __str__(self):
        return f"Mediator: {self.service_description_id} - Project: {self.project_id}"


class ServiceName(models.Model):
    """جدول ServiceName - ترکیب Sub Service Name و Micro Service Name"""
    id = models.AutoField(primary_key=True)
    code_project = models.CharField(max_length=9, verbose_name="کد پروژه", db_column='codeProject')
    primary_service_name = models.CharField(max_length=255, verbose_name="Primary Service Name")
    sub_service_name = models.CharField(max_length=255, verbose_name="Sub Service Name")
    micro_service_name = models.CharField(max_length=255, null=True, blank=True, verbose_name="Micro Service Name")
    service_name = models.CharField(max_length=510, verbose_name="ServiceName")
    # نام‌های جایگزین برای جستجوی بهتر در SDM / IRM
    sdm_service_name = models.CharField(
        max_length=510, null=True, blank=True, verbose_name="SDM ServiceName"
    )
    irm_service_name = models.CharField(
        max_length=510, null=True, blank=True, verbose_name="Resource ServiceName"
    )
    created_at = models.DateTimeField(default=timezone.now, verbose_name="تاریخ ایجاد")
    created_by = models.ForeignKey(User, on_delete=models.CASCADE, verbose_name="ایجاد شده توسط")
    
    # فیلد تایید - 0: در حال بررسی، 1: تایید شده، 2: رد شده
    approve = models.IntegerField(default=0, choices=[(0, 'در حال بررسی'), (1, 'تایید شده'), (2, 'رد شده')], verbose_name="وضعیت تایید")
    
    class Meta:
        db_table = 'ServiceName'
        verbose_name = 'ServiceName'
        verbose_name_plural = 'ServiceNames'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['code_project']),
        ]
    
    def __str__(self):
        return f"{self.service_name} (Code: {self.code_project})"
    
    def generate_service_name(self):
        """
        تولید service_name بر اساس منطق:
        - اگر micro_service_name خالی باشد، از sub_service_name استفاده می‌شود
        - اگر micro_service_name و sub_service_name برابر باشند، فقط sub_service_name استفاده می‌شود
        - در غیر این صورت، ترکیب sub_service_name + micro_service_name
        """
        if not self.micro_service_name:
            return self.sub_service_name
        
        if self.micro_service_name == self.sub_service_name:
            return self.sub_service_name
        else:
            return f"{self.sub_service_name} {self.micro_service_name}"
    
    def save(self, *args, **kwargs):
        if not self.service_name:
            self.service_name = self.generate_service_name()
        super().save(*args, **kwargs)


class TriggerConfig(models.Model):
    """مدل برای ذخیره تنظیمات Triggerها به صورت Dynamic"""
    TRIGGER_TYPE_CHOICES = [
        ('UPDATE', 'فقط UPDATE'),
        ('INSERT_UPDATE', 'INSERT و UPDATE'),
    ]
    
    field_name = models.CharField(max_length=100, unique=True, verbose_name="نام فیلد")
    mediator_table = models.CharField(max_length=100, verbose_name="جدول Mediator")
    trigger_name = models.CharField(max_length=100, unique=True, verbose_name="نام Trigger")
    destination_database = models.CharField(max_length=100, default='MagicData', verbose_name="دیتابیس مقصد")
    destination_table = models.CharField(max_length=100, verbose_name="جدول مقصد")
    field_value_column = models.CharField(max_length=100, default='FieldValue', verbose_name="ستون FieldValue در Mediator")
    destination_field_column = models.CharField(max_length=100, null=True, blank=True, verbose_name="ستون مقایسه در جدول مقصد")
    project_id_column = models.CharField(max_length=100, default='ProjectId', verbose_name="ستون ProjectId")
    trigger_sql_query = models.TextField(null=True, blank=True, verbose_name="کوئری SQL برای ایجاد Trigger")
    trigger_type = models.CharField(max_length=20, choices=TRIGGER_TYPE_CHOICES, default='INSERT_UPDATE', verbose_name="نوع Trigger")
    is_active = models.BooleanField(default=True, verbose_name="فعال")
    created_at = models.DateTimeField(default=timezone.now, verbose_name="تاریخ ایجاد")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="تاریخ به‌روزرسانی")
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, verbose_name="ایجاد شده توسط")
    
    class Meta:
        db_table = 'TriggerConfig'
        verbose_name = 'تنظیمات Trigger'
        verbose_name_plural = 'تنظیمات Triggerها'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['field_name']),
            models.Index(fields=['trigger_name']),
            models.Index(fields=['is_active']),
        ]
    
    def __str__(self):
        return f"{self.field_name} -> {self.destination_database}.{self.destination_table} ({self.get_trigger_type_display()})"


class WorkGroup(models.Model):
    """گروه کاری"""
    group_id = models.AutoField(primary_key=True)
    group_name = models.CharField(max_length=255, unique=True, verbose_name="نام گروه کاری")
    description = models.TextField(null=True, blank=True, verbose_name="توضیحات")
    created_at = models.DateTimeField(default=timezone.now, verbose_name="تاریخ ایجاد")
    created_by = models.ForeignKey(User, on_delete=models.CASCADE, verbose_name="ایجاد شده توسط")
    is_active = models.BooleanField(default=True, verbose_name="فعال")
    
    class Meta:
        db_table = 'work_groups'
        verbose_name = 'گروه کاری'
        verbose_name_plural = 'گروه‌های کاری'
        ordering = ['group_name']
    
    def __str__(self):
        return self.group_name
    
    def get_users_count(self):
        """تعداد کاربران گروه"""
        return self.workgroupuser_set.count()


class WorkGroupUser(models.Model):
    """رابطه بین گروه کاری و کاربران"""
    id = models.AutoField(primary_key=True)
    work_group = models.ForeignKey(WorkGroup, on_delete=models.CASCADE, verbose_name="گروه کاری")
    user = models.ForeignKey(User, on_delete=models.CASCADE, verbose_name="کاربر")
    added_at = models.DateTimeField(default=timezone.now, verbose_name="تاریخ افزودن")
    added_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='added_workgroup_users', verbose_name="افزوده شده توسط")
    
    class Meta:
        db_table = 'work_group_users'
        verbose_name = 'کاربر گروه کاری'
        verbose_name_plural = 'کاربران گروه‌های کاری'
        unique_together = [('work_group', 'user')]
        indexes = [
            models.Index(fields=['work_group', 'user']),
        ]
    
    def __str__(self):
        return f"{self.work_group.group_name} - {self.user.username}"


class PagePermission(models.Model):
    """دسترسی گروه کاری به صفحات"""
    id = models.AutoField(primary_key=True)
    work_group = models.ForeignKey(WorkGroup, on_delete=models.CASCADE, verbose_name="گروه کاری")
    page_name = models.CharField(max_length=255, verbose_name="نام صفحه")
    page_url = models.CharField(max_length=500, verbose_name="URL صفحه")
    can_access = models.BooleanField(default=False, verbose_name="دسترسی دارد")
    created_at = models.DateTimeField(default=timezone.now, verbose_name="تاریخ ایجاد")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="تاریخ بروزرسانی")
    
    class Meta:
        db_table = 'page_permissions'
        verbose_name = 'دسترسی صفحه'
        verbose_name_plural = 'دسترسی‌های صفحات'
        unique_together = [('work_group', 'page_name')]
        indexes = [
            models.Index(fields=['work_group', 'page_name']),
            models.Index(fields=['work_group', 'can_access']),
        ]
    
    def __str__(self):
        status = "دارد" if self.can_access else "ندارد"
        return f"{self.work_group.group_name} - {self.page_name} ({status})"


class FieldPermission(models.Model):
    """دسترسی گروه کاری به فیلدهای هر صفحه"""
    id = models.AutoField(primary_key=True)
    work_group = models.ForeignKey(WorkGroup, on_delete=models.CASCADE, verbose_name="گروه کاری")
    page_name = models.CharField(max_length=255, verbose_name="نام صفحه")
    field_name = models.CharField(max_length=255, verbose_name="نام فیلد")
    field_label = models.CharField(max_length=255, null=True, blank=True, verbose_name="برچسب فیلد")
    can_view = models.BooleanField(default=False, verbose_name="می‌تواند ببیند")
    can_edit = models.BooleanField(default=False, verbose_name="می‌تواند ویرایش کند")
    created_at = models.DateTimeField(default=timezone.now, verbose_name="تاریخ ایجاد")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="تاریخ بروزرسانی")
    
    class Meta:
        db_table = 'field_permissions'
        verbose_name = 'دسترسی فیلد'
        verbose_name_plural = 'دسترسی‌های فیلدها'
        unique_together = [('work_group', 'page_name', 'field_name')]
        indexes = [
            models.Index(fields=['work_group', 'page_name']),
            models.Index(fields=['work_group', 'page_name', 'field_name']),
        ]
    
    def __str__(self):
        view_status = "مشاهده" if self.can_view else "عدم مشاهده"
        edit_status = "ویرایش" if self.can_edit else "عدم ویرایش"
        return f"{self.work_group.group_name} - {self.page_name}.{self.field_name} ({view_status}, {edit_status})"


class WorkGroupTodoProject(models.Model):
    """Todo List projects (tasks are assigned under a project)."""
    COLOR_CHOICES = [
        ('#7c3aed', 'Violet'),
        ('#ec4899', 'Pink'),
        ('#3b82f6', 'Blue'),
        ('#10b981', 'Green'),
        ('#f59e0b', 'Amber'),
        ('#ef4444', 'Red'),
        ('#6366f1', 'Indigo'),
        ('#14b8a6', 'Teal'),
    ]
    PRIORITY_HIGH = 'high'
    PRIORITY_MEDIUM = 'medium'
    PRIORITY_LOW = 'low'
    PRIORITY_CHOICES = [
        (PRIORITY_HIGH, 'High'),
        (PRIORITY_MEDIUM, 'Medium'),
        (PRIORITY_LOW, 'Low'),
    ]
    # Sort key: lower = higher priority in lists
    PRIORITY_RANK = {
        PRIORITY_HIGH: 1,
        PRIORITY_MEDIUM: 2,
        PRIORITY_LOW: 3,
    }

    id = models.AutoField(primary_key=True)
    work_group = models.ForeignKey(
        WorkGroup, on_delete=models.CASCADE, related_name='todo_projects', verbose_name='Work group'
    )
    name = models.CharField(max_length=200, verbose_name='Project name')
    description = models.TextField(blank=True, default='', verbose_name='Description')
    color = models.CharField(max_length=16, default='#7c3aed', verbose_name='Color')
    priority = models.CharField(
        max_length=16, choices=PRIORITY_CHOICES, default=PRIORITY_MEDIUM, verbose_name='Priority'
    )
    priority_order = models.PositiveSmallIntegerField(default=2, verbose_name='Priority order')
    is_active = models.BooleanField(default=True, verbose_name='Active')
    created_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='created_todo_projects', verbose_name='Created by',
    )
    created_at = models.DateTimeField(default=timezone.now, verbose_name='Created at')
    updated_at = models.DateTimeField(auto_now=True, verbose_name='Updated at')

    class Meta:
        db_table = 'work_group_todo_projects'
        verbose_name = 'Todo project'
        verbose_name_plural = 'Todo projects'
        ordering = ['priority_order', 'name']
        indexes = [
            models.Index(fields=['work_group', 'is_active']),
            models.Index(fields=['work_group', 'priority_order']),
        ]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        self.priority_order = self.PRIORITY_RANK.get(self.priority, 2)
        super().save(*args, **kwargs)


class WorkGroupTodoType(models.Model):
    """Admin-managed Type combo options for Todo tasks."""
    id = models.AutoField(primary_key=True)
    name = models.CharField(max_length=100, unique=True, verbose_name='Type name')
    code = models.SlugField(max_length=64, unique=True, verbose_name='Type code')
    is_active = models.BooleanField(default=True, verbose_name='Active')
    sort_order = models.PositiveSmallIntegerField(default=100, verbose_name='Sort order')
    created_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='created_todo_types', verbose_name='Created by',
    )
    created_at = models.DateTimeField(default=timezone.now, verbose_name='Created at')

    class Meta:
        db_table = 'work_group_todo_types'
        ordering = ['sort_order', 'name']
        verbose_name = 'Todo type'
        verbose_name_plural = 'Todo types'

    def __str__(self):
        return self.name


class WorkGroupTodo(models.Model):
    """Work-group / project Todo tasks with timer + pending Kanban approval."""
    STATUS_BACKLOG = 'backlog'
    STATUS_PROGRESS = 'progress'
    STATUS_PAUSE = 'pause'
    STATUS_REVIEW = 'review'
    STATUS_DONE = 'done'
    STATUS_CHOICES = [
        (STATUS_BACKLOG, 'Backlog'),
        (STATUS_PROGRESS, 'In Progress'),
        (STATUS_PAUSE, 'Pause'),
        (STATUS_REVIEW, 'Need Review'),
        (STATUS_DONE, 'Completed'),
    ]
    PRIORITY_HIGH = 'high'
    PRIORITY_MEDIUM = 'medium'
    PRIORITY_LOW = 'low'
    PRIORITY_CHOICES = [
        (PRIORITY_HIGH, 'High'),
        (PRIORITY_MEDIUM, 'Medium'),
        (PRIORITY_LOW, 'Low'),
    ]
    # Legacy defaults (dynamic types live in WorkGroupTodoType)
    TYPE_REQUEST = 'request'
    TYPE_SCHEDULE = 'schedule'
    TYPE_INTERNAL = 'internal'
    TYPE_CHOICES = [
        (TYPE_REQUEST, 'Request'),
        (TYPE_SCHEDULE, 'Schedule'),
        (TYPE_INTERNAL, 'Internal'),
    ]

    id = models.AutoField(primary_key=True)
    work_group = models.ForeignKey(
        WorkGroup, on_delete=models.CASCADE, related_name='todos', verbose_name='Work group'
    )
    project = models.ForeignKey(
        WorkGroupTodoProject,
        on_delete=models.CASCADE,
        related_name='tasks',
        null=True,
        blank=True,
        verbose_name='Project',
    )
    title = models.CharField(max_length=255, verbose_name='Task title')
    description = models.TextField(blank=True, default='', verbose_name='Description')
    category = models.CharField(max_length=128, blank=True, default='', verbose_name='Category')
    task_type = models.CharField(
        max_length=64, default=TYPE_REQUEST, verbose_name='Type'
    )
    priority = models.CharField(
        max_length=16, choices=PRIORITY_CHOICES, default=PRIORITY_MEDIUM, verbose_name='Priority'
    )
    status = models.CharField(
        max_length=16, choices=STATUS_CHOICES, default=STATUS_BACKLOG, verbose_name='Status'
    )
    assigned_to = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='assigned_todos',
        verbose_name='Primary assignee',
    )
    assignees = models.ManyToManyField(
        User,
        blank=True,
        related_name='todo_assignments',
        verbose_name='Assignees',
    )
    viewers = models.ManyToManyField(
        User,
        blank=True,
        related_name='todo_view_access',
        verbose_name='Viewers',
        help_text='Read-only observers (no work-time visibility).',
    )
    created_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_todos',
        verbose_name='Created by',
    )
    duration_days = models.PositiveIntegerField(null=True, blank=True, verbose_name='Duration (days)')
    deadline = models.DateField(null=True, blank=True, verbose_name='Deadline date')
    deadline_at = models.DateTimeField(null=True, blank=True, verbose_name='Deadline datetime')
    assigned_at = models.DateTimeField(null=True, blank=True, verbose_name='Assigned at')
    scheduled_start = models.DateTimeField(null=True, blank=True, verbose_name='Scheduled start')
    scheduled_end = models.DateTimeField(null=True, blank=True, verbose_name='Scheduled end')
    # Shared multi-group tasks: later groups wait until prior groups finish (Dependency Log)
    dependency_log_enabled = models.BooleanField(
        default=False,
        verbose_name='Dependency Log',
        help_text='When assignees span work groups, countdown for later groups waits for prior groups.',
    )
    # Repeatable tasks: PMO/head may extend the duration window again
    allow_extend = models.BooleanField(
        default=False,
        verbose_name='Allow duration extend',
        help_text='If enabled, duration can be extended by another full period after expiry.',
    )
    extend_count = models.PositiveIntegerField(default=0, verbose_name='Times extended')
    needs_subtasks = models.BooleanField(default=False, verbose_name='Needs subtasks')
    subtasks_done = models.PositiveSmallIntegerField(default=0, verbose_name='Subtasks done')
    subtasks_total = models.PositiveSmallIntegerField(default=0, verbose_name='Subtasks total')
    # Confirmed board status is `status`. User drag sets pending_* until creator approves.
    pending_status = models.CharField(max_length=16, blank=True, default='', verbose_name='Pending status')
    pending_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='pending_todo_moves', verbose_name='Move requested by',
    )
    pending_at = models.DateTimeField(null=True, blank=True, verbose_name='Move requested at')
    # Time tracking (seconds). Running segment starts at timer_started_at; pause on pending move.
    accumulated_seconds = models.PositiveIntegerField(default=0, verbose_name='Accumulated seconds')
    timer_started_at = models.DateTimeField(null=True, blank=True, verbose_name='Timer started at')
    timer_paused_at = models.DateTimeField(null=True, blank=True, verbose_name='Timer paused at')
    is_time_final = models.BooleanField(default=False, verbose_name='Time finalized')
    finalized_at = models.DateTimeField(null=True, blank=True, verbose_name='Finalized at')
    # Duration burndown clock: runs in Backlog + In Progress; freezes on Need Review / Completed.
    countdown_paused_at = models.DateTimeField(null=True, blank=True, verbose_name='Countdown paused at')
    countdown_paused_total_seconds = models.PositiveIntegerField(
        default=0, verbose_name='Countdown paused total seconds',
    )
    created_at = models.DateTimeField(default=timezone.now, verbose_name='Created at')
    updated_at = models.DateTimeField(auto_now=True, verbose_name='Updated at')

    class Meta:
        db_table = 'work_group_todos'
        verbose_name = 'Todo task'
        verbose_name_plural = 'Todo tasks'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['work_group', 'status']),
            models.Index(fields=['project', 'status']),
            models.Index(fields=['assigned_to', 'status']),
            models.Index(fields=['deadline']),
            models.Index(fields=['deadline_at']),
            models.Index(fields=['pending_status']),
        ]

    def __str__(self):
        return f'#{self.id} {self.title}'

    @property
    def display_status(self):
        return self.pending_status or self.status

    def get_task_type_display(self):
        return self.task_type.replace('_', ' ').title() if self.task_type else ''

    def live_elapsed_seconds(self, now=None):
        """Confirmed seconds + open segment — working hours only (Sat–Wed 08–17)."""
        from .todo_worktime import elapsed_for_work_timer

        now = now or timezone.now()
        total = int(self.accumulated_seconds or 0)
        if self.is_time_final or not self.timer_started_at:
            return total
        end = self.timer_paused_at or now
        start = self.timer_started_at
        if timezone.is_aware(start) and timezone.is_naive(end):
            end = timezone.make_aware(end, timezone.get_current_timezone())
        if timezone.is_naive(start) and timezone.is_aware(end):
            start = timezone.make_aware(start, timezone.get_current_timezone())
        return total + max(0, elapsed_for_work_timer(start, end))

    def seconds_since_assigned(self, now=None):
        """Elapsed since assign — working hours only (pauses nights / Thu–Fri)."""
        from .todo_worktime import working_seconds_between

        now = now or timezone.now()
        start = self.assigned_at or self.created_at
        if not start:
            return 0
        if self.is_time_final and self.finalized_at:
            end = self.finalized_at
        else:
            end = now
        return max(0, working_seconds_between(start, end))

    def seconds_to_deadline(self, now=None):
        """Positive = remaining; negative = overdue. None if no deadline.

        Uses Duration working-hours burndown when ``duration_days`` is set;
        otherwise wall-clock against ``deadline_at``.
        """
        burndown = self.countdown_remaining_seconds(now)
        if burndown is not None and self.duration_days:
            return burndown
        if not self.deadline_at:
            return None
        now = now or timezone.now()
        if self.countdown_paused_at and self.status in (
            self.STATUS_BACKLOG, self.STATUS_REVIEW, self.STATUS_DONE, self.STATUS_PAUSE,
        ):
            now = self.countdown_paused_at
        elif self.status == self.STATUS_BACKLOG:
            # Backlog never burns wall-clock deadline either
            return None
        return int((self.deadline_at - now).total_seconds())

    def countdown_anchor(self):
        """When the duration burndown started (schedule / assign / create)."""
        return self.scheduled_start or self.assigned_at or self.created_at

    def duration_budget_seconds(self) -> int | None:
        """Budget in working seconds (duration_days × 9h Sat–Wed)."""
        from .todo_worktime import duration_budget_seconds

        return duration_budget_seconds(self.duration_days)

    def countdown_remaining_seconds(self, now=None) -> int | None:
        """Duration burndown with working-hours clock.

        - Before overdue: only Sat–Wed 08:00–17:00 counts; nights/Thu–Fri pause.
        - After overdue (budget exhausted in a work window): wall-clock 24/7 burns.
        Frozen on Need Review / Completed / Pause via ``countdown_paused_at``.
        """
        from .todo_worktime import countdown_consumed_seconds

        budget = self.duration_budget_seconds()
        if budget is None:
            if not self.deadline_at:
                return None
            now = now or timezone.now()
            if self.countdown_paused_at and self.status in (
                self.STATUS_BACKLOG, self.STATUS_REVIEW, self.STATUS_DONE, self.STATUS_PAUSE,
            ):
                now = self.countdown_paused_at
            elif self.status == self.STATUS_BACKLOG:
                return None
            return int((self.deadline_at - now).total_seconds())
        # Backlog: never consume duration (treat as fully frozen / zero burn)
        if self.status == self.STATUS_BACKLOG and not self.countdown_paused_at:
            return budget
        start = self.countdown_anchor()
        if not start:
            return budget
        now = now or timezone.now()
        paused_total = int(self.countdown_paused_total_seconds or 0)
        if self.countdown_paused_at:
            end = self.countdown_paused_at
        elif self.status in (self.STATUS_BACKLOG, self.STATUS_REVIEW, self.STATUS_DONE, self.STATUS_PAUSE):
            end = self.finalized_at or self.timer_paused_at or now
        else:
            end = now
        if timezone.is_aware(start) and timezone.is_naive(end):
            end = timezone.make_aware(end, timezone.get_current_timezone())
        if timezone.is_naive(start) and timezone.is_aware(end):
            start = timezone.make_aware(start, timezone.get_current_timezone())
        consumed, _overdue_at = countdown_consumed_seconds(
            start, end, budget=budget, paused_working_seconds=paused_total,
        )
        return budget - consumed


class WorkGroupTodoSubtask(models.Model):
    """Nested subtask under a parent Todo (same form shape)."""
    STATUS_BACKLOG = 'backlog'
    STATUS_PROGRESS = 'progress'
    STATUS_REVIEW = 'review'
    STATUS_DONE = 'done'
    STATUS_CHOICES = WorkGroupTodo.STATUS_CHOICES
    PRIORITY_CHOICES = WorkGroupTodo.PRIORITY_CHOICES

    id = models.AutoField(primary_key=True)
    parent = models.ForeignKey(
        WorkGroupTodo, on_delete=models.CASCADE, related_name='subtask_items', verbose_name='Parent task'
    )
    title = models.CharField(max_length=255, verbose_name='Subtask title')
    description = models.TextField(blank=True, default='', verbose_name='Description')
    category = models.CharField(max_length=128, blank=True, default='', verbose_name='Category')
    task_type = models.CharField(max_length=64, blank=True, default='', verbose_name='Type')
    priority = models.CharField(
        max_length=16, choices=PRIORITY_CHOICES, default=WorkGroupTodo.PRIORITY_MEDIUM, verbose_name='Priority'
    )
    status = models.CharField(
        max_length=16, choices=STATUS_CHOICES, default=STATUS_BACKLOG, verbose_name='Status'
    )
    duration_days = models.PositiveIntegerField(null=True, blank=True, verbose_name='Duration (days)')
    deadline_at = models.DateTimeField(null=True, blank=True, verbose_name='Deadline datetime')
    assigned_at = models.DateTimeField(null=True, blank=True, verbose_name='Assigned at')
    assignees = models.ManyToManyField(
        User, blank=True, related_name='todo_subtask_assignments', verbose_name='Assignees'
    )
    sort_order = models.PositiveSmallIntegerField(default=0, verbose_name='Sort order')
    created_at = models.DateTimeField(default=timezone.now, verbose_name='Created at')
    updated_at = models.DateTimeField(auto_now=True, verbose_name='Updated at')

    class Meta:
        db_table = 'work_group_todo_subtasks'
        ordering = ['sort_order', 'id']
        verbose_name = 'Todo subtask'
        verbose_name_plural = 'Todo subtasks'

    def __str__(self):
        return f'Sub#{self.id} {self.title}'



class WorkGroupTodoAssigneeState(models.Model):
    """Per-assignee / unit progress on a shared task (Jira-like split ownership)."""
    STATUS_ACTIVE = 'active'
    STATUS_DONE = 'done'
    STATUS_CHOICES = [
        (STATUS_ACTIVE, 'In Progress'),
        (STATUS_DONE, 'Completed'),
    ]

    id = models.AutoField(primary_key=True)
    todo = models.ForeignKey(
        WorkGroupTodo, on_delete=models.CASCADE, related_name='assignee_states',
    )
    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name='todo_assignee_states',
    )
    work_group = models.ForeignKey(
        WorkGroup, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='todo_assignee_states', verbose_name='Unit / work group',
    )
    status = models.CharField(
        max_length=16, choices=STATUS_CHOICES, default=STATUS_ACTIVE, db_index=True,
    )
    logged_minutes = models.PositiveIntegerField(default=0, verbose_name='Logged minutes')
    completed_at = models.DateTimeField(null=True, blank=True)
    countdown_paused_at = models.DateTimeField(null=True, blank=True)
    # Dependency Log ordering across work groups (0 = first group that may start)
    sequence_order = models.PositiveSmallIntegerField(default=0, verbose_name='Dependency sequence')
    part_started_at = models.DateTimeField(
        null=True, blank=True,
        verbose_name='Part started at',
        help_text='When this assignee/group became unlocked under Dependency Log',
    )
    note = models.TextField(blank=True, default='')
    updated_at = models.DateTimeField(auto_now=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = 'work_group_todo_assignee_states'
        verbose_name = 'Todo assignee state'
        verbose_name_plural = 'Todo assignee states'
        unique_together = [('todo', 'user')]
        indexes = [
            models.Index(fields=['todo', 'status']),
            models.Index(fields=['user', 'status']),
            models.Index(fields=['todo', 'sequence_order']),
        ]

    def __str__(self):
        return f'Todo#{self.todo_id} user#{self.user_id} ({self.status})'


class WorkGroupTodoWorkLog(models.Model):
    """Manual work log on a task/subtask (time spent + optional complete-my-part)."""
    id = models.AutoField(primary_key=True)
    todo = models.ForeignKey(
        WorkGroupTodo, on_delete=models.CASCADE, related_name='work_logs',
    )
    subtask = models.ForeignKey(
        'WorkGroupTodoSubtask', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='work_logs',
    )
    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name='todo_work_logs',
    )
    work_group = models.ForeignKey(
        WorkGroup, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='todo_work_logs',
    )
    minutes = models.PositiveIntegerField(default=0, verbose_name='Minutes spent')
    note = models.TextField(blank=True, default='')
    marks_complete = models.BooleanField(
        default=False, verbose_name='Completed my part',
    )
    auto_seconds = models.PositiveIntegerField(
        default=0, verbose_name='Auto-captured seconds until log',
    )
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = 'work_group_todo_work_logs'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['todo', 'created_at']),
            models.Index(fields=['user', 'created_at']),
        ]

    def __str__(self):
        return f'WorkLog#{self.id} Todo#{self.todo_id} {self.minutes}m'


class WorkGroupTodoTimeLog(models.Model):
    """Approved time segments per status transition."""
    id = models.AutoField(primary_key=True)
    todo = models.ForeignKey(WorkGroupTodo, on_delete=models.CASCADE, related_name='time_logs')
    from_status = models.CharField(max_length=16, blank=True, default='')
    to_status = models.CharField(max_length=16)
    seconds = models.PositiveIntegerField(default=0)
    started_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(default=timezone.now)
    requested_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name='todo_time_requests'
    )
    approved_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name='todo_time_approvals'
    )
    note = models.CharField(max_length=255, blank=True, default='')

    class Meta:
        db_table = 'work_group_todo_time_logs'
        ordering = ['-ended_at']
        indexes = [
            models.Index(fields=['todo', 'ended_at']),
        ]

    def __str__(self):
        return f'Todo#{self.todo_id} {self.from_status}->{self.to_status} ({self.seconds}s)'


class WorkGroupTodoComment(models.Model):
    """Task update comments (required before member Kanban moves)."""
    id = models.AutoField(primary_key=True)
    todo = models.ForeignKey(WorkGroupTodo, on_delete=models.CASCADE, related_name='comments')
    author = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name='todo_comments'
    )
    body = models.TextField(verbose_name='Comment')
    is_move_note = models.BooleanField(default=False, verbose_name='Move note')
    created_at = models.DateTimeField(default=timezone.now, verbose_name='Created at')

    class Meta:
        db_table = 'work_group_todo_comments'
        ordering = ['created_at']
        indexes = [models.Index(fields=['todo', 'created_at'])]

    def __str__(self):
        return f'Comment#{self.id} on Todo#{self.todo_id}'


class WorkGroupTodoApprovalLog(models.Model):
    """PMO / Todo-admin approve & reject audit trail."""
    ACTION_APPROVE = 'approve'
    ACTION_REJECT = 'reject'
    ACTION_CHOICES = [
        (ACTION_APPROVE, 'Approve'),
        (ACTION_REJECT, 'Reject'),
    ]

    id = models.AutoField(primary_key=True)
    todo = models.ForeignKey(WorkGroupTodo, on_delete=models.CASCADE, related_name='approval_logs')
    action = models.CharField(max_length=16, choices=ACTION_CHOICES)
    from_status = models.CharField(max_length=16, blank=True, default='')
    to_status = models.CharField(max_length=16, blank=True, default='')
    comment = models.TextField(blank=True, default='', verbose_name='Review comment')
    actor = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name='todo_approval_actions'
    )
    requested_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name='todo_approval_requests'
    )
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = 'work_group_todo_approval_logs'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['todo', 'created_at']),
            models.Index(fields=['action', 'created_at']),
        ]

    def __str__(self):
        return f'{self.action} Todo#{self.todo_id}'


class WorkGroupTodoVisitLog(models.Model):
    """Log opens/reads and task activity (edit/create/move) for Todo audit trail."""
    SOURCE_DETAIL = 'detail'
    SOURCE_BOARD = 'board'
    SOURCE_LIST = 'list'
    SOURCE_CREATE = 'create'
    SOURCE_EDIT = 'edit'
    SOURCE_MOVE = 'move'
    SOURCE_CHOICES = [
        (SOURCE_DETAIL, 'Opened / read'),
        (SOURCE_BOARD, 'Board view'),
        (SOURCE_LIST, 'List view'),
        (SOURCE_CREATE, 'Created'),
        (SOURCE_EDIT, 'Modified'),
        (SOURCE_MOVE, 'Status moved'),
    ]

    id = models.AutoField(primary_key=True)
    todo = models.ForeignKey(WorkGroupTodo, on_delete=models.CASCADE, related_name='visit_logs')
    user = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name='todo_visit_logs'
    )
    visited_at = models.DateTimeField(default=timezone.now, db_index=True, verbose_name='Visited at')
    source = models.CharField(max_length=16, choices=SOURCE_CHOICES, default=SOURCE_DETAIL)

    class Meta:
        db_table = 'work_group_todo_visit_logs'
        ordering = ['-visited_at']
        indexes = [
            models.Index(fields=['todo', 'visited_at']),
            models.Index(fields=['user', 'visited_at']),
            models.Index(fields=['visited_at']),
        ]

    def __str__(self):
        return f'Visit Todo#{self.todo_id} by {self.user_id} @ {self.visited_at}'


def _todo_daily_log_default_date():
    """Calendar date default that works with naive or aware datetimes."""
    now = timezone.now()
    if timezone.is_naive(now):
        return now.date()
    return timezone.localtime(now).date()


class WorkGroupTodoDailyLog(models.Model):
    """Jira-like daily work log (with or without an assigned task)."""
    UNIT_MINUTE = 'minute'
    UNIT_HOUR = 'hour'
    UNIT_DAY = 'day'
    UNIT_CHOICES = [
        (UNIT_MINUTE, 'Minutes'),
        (UNIT_HOUR, 'Hours'),
        (UNIT_DAY, 'Days'),
    ]

    id = models.AutoField(primary_key=True)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='todo_daily_logs')
    work_group = models.ForeignKey(
        WorkGroup, on_delete=models.SET_NULL, null=True, blank=True, related_name='todo_daily_logs'
    )
    todo = models.ForeignKey(
        WorkGroupTodo, on_delete=models.SET_NULL, null=True, blank=True, related_name='daily_logs'
    )
    work_date = models.DateField(default=_todo_daily_log_default_date, verbose_name='Work date')
    title = models.CharField(max_length=255, verbose_name='Activity title')
    duration_value = models.DecimalField(max_digits=10, decimal_places=2, verbose_name='Duration value')
    duration_unit = models.CharField(max_length=16, choices=UNIT_CHOICES, default=UNIT_HOUR)
    minutes_total = models.PositiveIntegerField(default=0, verbose_name='Total minutes')
    note = models.TextField(blank=True, default='', verbose_name='Note')
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'work_group_todo_daily_logs'
        ordering = ['-work_date', '-created_at']
        indexes = [
            models.Index(fields=['user', 'work_date']),
            models.Index(fields=['work_date']),
        ]

    def __str__(self):
        return f'{self.user_id}: {self.title} ({self.duration_value} {self.duration_unit})'

    def recompute_minutes(self):
        val = float(self.duration_value or 0)
        if self.duration_unit == self.UNIT_DAY:
            mins = int(round(val * 8 * 60))  # 8h workday
        elif self.duration_unit == self.UNIT_HOUR:
            mins = int(round(val * 60))
        else:
            mins = int(round(val))
        self.minutes_total = max(0, mins)


class TodoOrgOffice(models.Model):
    """اداره — top level of Todo List org tree (اداره → بخش → کارشناس/سرپرست)."""
    id = models.AutoField(primary_key=True)
    name = models.CharField(max_length=255, verbose_name='اداره')
    sort_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    unit_managers = models.ManyToManyField(
        User,
        blank=True,
        related_name='todo_org_managed_offices',
        verbose_name='مدیریت واحد',
    )
    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name='created_todo_org_offices'
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'todo_org_offices'
        ordering = ['sort_order', 'name']
        verbose_name = 'اداره Todo'
        verbose_name_plural = 'ادارات Todo'

    def __str__(self):
        return self.name


class TodoOrgSection(models.Model):
    """بخش زیر یک اداره — سرپرست بخش + کارشناسان."""
    id = models.AutoField(primary_key=True)
    office = models.ForeignKey(
        TodoOrgOffice, on_delete=models.CASCADE, related_name='sections', verbose_name='اداره'
    )
    name = models.CharField(max_length=255, verbose_name='بخش')
    supervisor = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='todo_org_supervised_sections',
        verbose_name='سرپرست بخش',
    )
    sort_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name='created_todo_org_sections'
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'todo_org_sections'
        ordering = ['sort_order', 'name']
        verbose_name = 'بخش Todo'
        verbose_name_plural = 'بخش‌های Todo'
        unique_together = [('office', 'name')]

    def __str__(self):
        return f'{self.office.name} / {self.name}'


class TodoOrgMember(models.Model):
    """عضویت کارشناس (یا سرپرست) در یک بخش."""
    ROLE_EXPERT = 'expert'
    ROLE_SUPERVISOR = 'supervisor'
    ROLE_CHOICES = [
        (ROLE_EXPERT, 'کارشناس'),
        (ROLE_SUPERVISOR, 'سرپرست'),
    ]

    id = models.AutoField(primary_key=True)
    section = models.ForeignKey(
        TodoOrgSection, on_delete=models.CASCADE, related_name='members', verbose_name='بخش'
    )
    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name='todo_org_memberships', verbose_name='کاربر'
    )
    role = models.CharField(max_length=16, choices=ROLE_CHOICES, default=ROLE_EXPERT)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name='created_todo_org_members'
    )

    class Meta:
        db_table = 'todo_org_members'
        ordering = ['section_id', 'role', 'user_id']
        verbose_name = 'عضو بخش Todo'
        verbose_name_plural = 'اعضای بخش Todo'
        unique_together = [('section', 'user')]
        indexes = [
            models.Index(fields=['user', 'is_active']),
            models.Index(fields=['section', 'role']),
        ]

    def __str__(self):
        return f'{self.user_id} @ {self.section_id} ({self.role})'


class WorkGroupServiceListConfig(models.Model):

    """تنظیمات دسترسی لیست سرویس‌ها برای گروه کاری.

    modes:
      - all: مشاهده همه سرویس‌ها
      - tree: بر اساس سطح درختواره سازمانی کاربر (سطح ۲/۳/۴)
      - selective: فقط کدهای صریح در allowed_service_codes
    """
    SCOPE_ALL = 'all'
    SCOPE_TREE = 'tree'
    SCOPE_SELECTIVE = 'selective'
    SCOPE_CHOICES = [
        (SCOPE_ALL, 'مشاهده همه'),
        (SCOPE_TREE, 'بر اساس درختواره سازمانی'),
        (SCOPE_SELECTIVE, 'انتخابی (کد سرویس)'),
    ]

    id = models.AutoField(primary_key=True)
    work_group = models.OneToOneField(
        WorkGroup, on_delete=models.CASCADE, verbose_name="گروه کاری", related_name='service_list_config'
    )
    view_all = models.BooleanField(default=True, verbose_name="مشاهده همه سرویس‌ها")
    scope_mode = models.CharField(
        max_length=16,
        choices=SCOPE_CHOICES,
        default=SCOPE_TREE,
        verbose_name="حالت دامنه لیست سرویس",
        help_text="all / tree / selective — هم‌راستا با view_all برای سازگاری عقب‌رو",
    )
    allowed_service_codes = models.JSONField(
        default=list,
        blank=True,
        verbose_name="کدهای سرویس‌های مجاز",
        help_text="لیست final_code سرویس‌هایی که در حالت انتخابی قابل مشاهده هستند"
    )
    created_at = models.DateTimeField(default=timezone.now, verbose_name="تاریخ ایجاد")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="تاریخ بروزرسانی")

    class Meta:
        db_table = 'work_group_service_list_config'
        verbose_name = 'تنظیمات لیست سرویس گروه'
        verbose_name_plural = 'تنظیمات لیست سرویس گروه‌ها'

    def resolved_scope_mode(self):
        mode = (self.scope_mode or '').strip()
        if mode in {self.SCOPE_ALL, self.SCOPE_TREE, self.SCOPE_SELECTIVE}:
            return mode
        return self.SCOPE_ALL if self.view_all else self.SCOPE_SELECTIVE

    def sync_view_all_flag(self):
        """Keep legacy view_all boolean aligned with scope_mode."""
        self.view_all = self.resolved_scope_mode() == self.SCOPE_ALL

    def __str__(self):
        mode = self.resolved_scope_mode()
        if mode == self.SCOPE_ALL:
            label = "مشاهده همه"
        elif mode == self.SCOPE_TREE:
            label = "درختواره سازمانی"
        else:
            label = f"انتخابی ({len(self.allowed_service_codes or [])} سرویس)"
        return f"{self.work_group.group_name} - {label}"


class WorkGroupServiceAccessOverride(models.Model):
    """استثنای دسترسی لیست سرویس برای یک عضو گروه (سطح ۳↑ یا سطح ۲ خاص)."""
    OVERRIDE_VIEW_ALL = 'view_all'
    OVERRIDE_ELEVATE_LEVEL = 'elevate_level'
    OVERRIDE_SPECIAL = 'special'
    OVERRIDE_EXTRA_SUBTREE = 'extra_subtree'
    OVERRIDE_CHOICES = [
        (OVERRIDE_VIEW_ALL, 'مشاهده همه سرویس‌ها'),
        (OVERRIDE_ELEVATE_LEVEL, 'ارتقای سطح درختواره (مثلاً سطح ۳ مثل سطح ۲)'),
        (OVERRIDE_SPECIAL, 'حالت خاص — فقط کدهای مشخص'),
        (OVERRIDE_EXTRA_SUBTREE, 'افزودن زیرشاخه‌های گره(های) دیگر'),
    ]

    id = models.AutoField(primary_key=True)
    work_group = models.ForeignKey(
        WorkGroup,
        on_delete=models.CASCADE,
        related_name='service_access_overrides',
        verbose_name="گروه کاری",
    )
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='service_access_overrides',
        verbose_name="کاربر",
    )
    override_mode = models.CharField(
        max_length=32,
        choices=OVERRIDE_CHOICES,
        verbose_name="نوع استثنا",
    )
    elevated_org_level = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        verbose_name="سطح هدف ارتقا",
        help_text="۱=بالاترین … ۴=کارشناس؛ فقط برای elevate_level",
    )
    extra_node_ids = models.JSONField(
        default=list,
        blank=True,
        verbose_name="شناسه گره‌های اضافه",
        help_text="برای extra_subtree — سرویس‌های این گره‌ها و زیرمجموعه‌شان اضافه می‌شود",
    )
    allowed_service_codes = models.JSONField(
        default=list,
        blank=True,
        verbose_name="کدهای سرویس حالت خاص",
    )
    note = models.CharField(max_length=255, null=True, blank=True, verbose_name="یادداشت")
    created_at = models.DateTimeField(default=timezone.now, verbose_name="تاریخ ایجاد")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="تاریخ بروزرسانی")
    created_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_service_access_overrides',
        verbose_name="ایجادکننده",
    )

    class Meta:
        db_table = 'work_group_service_access_overrides'
        verbose_name = 'استثنای دسترسی لیست سرویس'
        verbose_name_plural = 'استثناهای دسترسی لیست سرویس'
        unique_together = [('work_group', 'user')]
        indexes = [
            models.Index(fields=['work_group', 'user']),
        ]

    def __str__(self):
        return f"{self.work_group.group_name} / {self.user.username} → {self.override_mode}"


class MagicDataDatabaseSource(models.Model):
    """منبع دیتابیس SQL Server (غیر از settings) برای جداول MagicData"""
    id = models.AutoField(primary_key=True)
    alias = models.CharField(max_length=64, unique=True, verbose_name="شناسه اتصال (انگلیسی)")
    display_name = models.CharField(max_length=255, verbose_name="عنوان نمایشی")
    db_name = models.CharField(max_length=128, verbose_name="نام دیتابیس")
    host = models.CharField(max_length=255, verbose_name="هاست")
    port = models.CharField(max_length=16, blank=True, default='', verbose_name="پورت")
    db_user = models.CharField(max_length=128, verbose_name="کاربر")
    db_password = models.CharField(max_length=255, verbose_name="رمز عبور")
    is_active = models.BooleanField(default=True, verbose_name="فعال")
    created_at = models.DateTimeField(default=timezone.now, verbose_name="تاریخ ایجاد")
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="ایجاد شده توسط")

    SYNC_SCHEDULE_MANUAL = 'manual'
    SYNC_SCHEDULE_HOURLY = 'hourly'
    SYNC_SCHEDULE_DAILY = 'daily'
    SYNC_SCHEDULE_CUSTOM = 'custom'
    SYNC_SCHEDULE_CHOICES = [
        (SYNC_SCHEDULE_MANUAL, 'Manual only'),
        (SYNC_SCHEDULE_HOURLY, 'Every hour'),
        (SYNC_SCHEDULE_DAILY, 'Daily'),
        (SYNC_SCHEDULE_CUSTOM, 'Custom interval'),
    ]
    sync_enabled = models.BooleanField(default=False, verbose_name="Auto-sync enabled")
    sync_schedule_mode = models.CharField(
        max_length=16,
        choices=SYNC_SCHEDULE_CHOICES,
        default=SYNC_SCHEDULE_MANUAL,
        verbose_name="Sync schedule",
    )
    sync_interval_minutes = models.PositiveIntegerField(
        default=60,
        verbose_name="Custom interval (minutes)",
        help_text="Used when schedule is Custom (minimum 5).",
    )
    sync_target_db_alias = models.CharField(
        max_length=64,
        default='magicdata',
        verbose_name="Destination DB alias",
        help_text="Local database alias where new rows are copied (default: magicdata).",
    )
    sync_key_column = models.CharField(
        max_length=128,
        blank=True,
        default='',
        verbose_name="Key column override",
        help_text="Optional. Auto-detects ID_Main / PK if empty.",
    )
    last_sync_at = models.DateTimeField(null=True, blank=True, verbose_name="Last sync")
    last_sync_status = models.CharField(max_length=32, blank=True, default='', verbose_name="Last sync status")
    last_sync_message = models.TextField(blank=True, default='', verbose_name="Last sync message")
    last_sync_rows_inserted = models.PositiveIntegerField(default=0, verbose_name="Rows inserted (last run)")

    class Meta:
        db_table = 'magicdata_database_sources'
        verbose_name = 'منبع دیتابیس MagicData'
        verbose_name_plural = 'منابع دیتابیس MagicData'
        ordering = ['display_name']

    def __str__(self):
        return f"{self.display_name} ({self.alias})"

    def get_connection_dict(self):
        from django.conf import settings
        default_opts = settings.DATABASES.get('default', {}).get('OPTIONS', {})
        return {
            'ENGINE': 'mssql',
            'NAME': self.db_name,
            'USER': self.db_user,
            'PASSWORD': self.db_password,
            'HOST': self.host,
            'PORT': self.port or '',
            'OPTIONS': {
                'driver': default_opts.get('driver', 'ODBC Driver 17 for SQL Server'),
                'unicode_results': True,
                'AUTOCOMMIT': True,
            },
        }


class MagicDataTable(models.Model):
    """جدول از یک دیتابیس خارجی که کاربر وارد نرم‌افزار کرده (برای گزارش‌گیری و تحویل سرویس)"""
    id = models.AutoField(primary_key=True)
    db_alias = models.CharField(max_length=64, default='magicdata', verbose_name="شناسه دیتابیس")
    schema_name = models.CharField(max_length=128, default='dbo', verbose_name="Schema")
    table_name = models.CharField(max_length=128, verbose_name="نام جدول")
    display_name = models.CharField(max_length=255, null=True, blank=True, verbose_name="عنوان نمایشی")
    source_db_alias = models.CharField(
        max_length=64,
        blank=True,
        default='',
        verbose_name="منبع sync",
        help_text="External DB alias to pull data from. Empty = same as db_alias.",
    )
    delivery_type_key = models.CharField(
        max_length=64,
        blank=True,
        default='',
        verbose_name="Delivery item type",
        help_text="Maps table rows to a Mediator type for service delivery (e.g. irm_vm_id).",
    )
    source_key_column = models.CharField(
        max_length=128,
        blank=True,
        default='',
        verbose_name="Source key column",
        help_text="Natural key in source table for incremental sync. Auto-detected if empty.",
    )
    created_at = models.DateTimeField(default=timezone.now, verbose_name="تاریخ ایجاد")
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, verbose_name="ایجاد شده توسط")

    class Meta:
        db_table = 'magicdata_tables'
        verbose_name = 'جدول MagicData'
        verbose_name_plural = 'جداول MagicData'
        ordering = ['db_alias', 'table_name']
        unique_together = [('db_alias', 'table_name')]

    def __str__(self):
        return self.display_name or self.table_name


class MagicDataTableField(models.Model):
    """فیلدهای انتخاب‌شده از یک جدول MagicData"""
    id = models.AutoField(primary_key=True)
    table = models.ForeignKey(MagicDataTable, on_delete=models.CASCADE, related_name='fields', verbose_name="جدول")
    field_name = models.CharField(max_length=128, verbose_name="نام فیلد")
    display_name = models.CharField(max_length=255, null=True, blank=True, verbose_name="عنوان نمایشی")
    sort_order = models.PositiveIntegerField(default=0, verbose_name="ترتیب نمایش")
    created_at = models.DateTimeField(default=timezone.now, verbose_name="تاریخ ایجاد")

    class Meta:
        db_table = 'magicdata_table_fields'
        verbose_name = 'فیلد جدول MagicData'
        verbose_name_plural = 'فیلدهای جداول MagicData'
        unique_together = [('table', 'field_name')]
        ordering = ['table', 'sort_order', 'field_name']

    def __str__(self):
        return f"{self.table.table_name}.{self.field_name}"


class DestinationDbSyncConfig(models.Model):
    """Sync CodeProject and delivery fields to a destination SQL Server database."""

    SCHEDULE_MANUAL = 'manual'
    SCHEDULE_HOURLY = 'hourly'
    SCHEDULE_DAILY = 'daily'
    SCHEDULE_CHOICES = [
        (SCHEDULE_MANUAL, 'Manual only'),
        (SCHEDULE_HOURLY, 'Every hour'),
        (SCHEDULE_DAILY, 'Daily'),
    ]

    name = models.CharField(max_length=128, verbose_name='Configuration title')
    dest_db_name = models.CharField(max_length=128, verbose_name='Destination database name')
    dest_db_host = models.CharField(max_length=255, blank=True, default='', verbose_name='Host (blank = default)')
    dest_db_port = models.CharField(max_length=16, blank=True, default='', verbose_name='Port')
    dest_db_user = models.CharField(max_length=128, blank=True, default='', verbose_name='User (blank = default)')
    dest_db_password = models.CharField(max_length=255, blank=True, default='', verbose_name='Password (blank = default)')
    table_mappings_json = models.TextField(
        blank=True,
        default='',
        verbose_name='Table mappings (JSON)',
        help_text='List of mediator_table / dest_table / schema_name / key_column',
    )
    schedule_mode = models.CharField(
        max_length=16,
        choices=SCHEDULE_CHOICES,
        default=SCHEDULE_MANUAL,
        verbose_name='Automatic schedule',
    )
    is_enabled = models.BooleanField(default=True, verbose_name='Enabled')
    last_run_at = models.DateTimeField(null=True, blank=True, verbose_name='Last run')
    last_run_status = models.CharField(max_length=32, blank=True, default='', verbose_name='Last run status')
    last_run_message = models.TextField(blank=True, default='', verbose_name='Last run message')
    last_run_rows_updated = models.PositiveIntegerField(default=0, verbose_name='Rows updated')
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'destination_db_sync_config'
        verbose_name = 'Destination DB sync configuration'
        verbose_name_plural = 'Destination DB sync configurations'
        ordering = ['-updated_at']

    def __str__(self):
        return f"{self.name} → {self.dest_db_name}"

    def get_table_mappings(self):
        from .destination_sync_views import parse_table_mappings
        return parse_table_mappings(self.table_mappings_json)


class TicketAnalysisOption(models.Model):
    """ComboBox options for Ticket Analysis fields (user-extensible)."""
    id = models.AutoField(primary_key=True)
    category = models.CharField(max_length=64, verbose_name='Category')
    field_key = models.CharField(max_length=128, verbose_name='Field key')
    value = models.CharField(max_length=512, verbose_name='Option value')
    sort_order = models.PositiveIntegerField(default=0, verbose_name='Sort order')
    is_active = models.BooleanField(default=True, verbose_name='Active')
    created_at = models.DateTimeField(default=timezone.now, verbose_name='Created at')
    created_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, verbose_name='Created by'
    )

    class Meta:
        db_table = 'ticket_analysis_options'
        verbose_name = 'Ticket Analysis option'
        verbose_name_plural = 'Ticket Analysis options'
        ordering = ['category', 'field_key', 'sort_order', 'value']
        unique_together = [('category', 'field_key', 'value')]
        indexes = [
            models.Index(fields=['category', 'field_key']),
        ]

    def __str__(self):
        return f'{self.category}.{self.field_key}: {self.value}'


class TicketAnalysis(models.Model):
    """Ticket Analysis record per CodeProject (+ Ticket ID)."""
    id = models.AutoField(primary_key=True)
    code_project = models.CharField(max_length=50, db_index=True, verbose_name='CodeProject')
    ticket_id = models.CharField(max_length=128, blank=True, default='', verbose_name='Ticket ID')
    field_values = models.JSONField(default=dict, blank=True, verbose_name='Field values')
    created_at = models.DateTimeField(default=timezone.now, verbose_name='Created at')
    updated_at = models.DateTimeField(auto_now=True, verbose_name='Updated at')
    created_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name='ticket_analyses_created',
        verbose_name='Created by',
    )
    updated_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name='ticket_analyses_updated',
        verbose_name='Updated by',
    )

    class Meta:
        db_table = 'ticket_analysis'
        verbose_name = 'Ticket Analysis'
        verbose_name_plural = 'Ticket Analyses'
        ordering = ['-updated_at']
        indexes = [
            models.Index(fields=['code_project', 'ticket_id']),
            models.Index(fields=['ticket_id']),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['ticket_id'],
                condition=models.Q(ticket_id__gt=''),
                name='ticket_analysis_unique_nonempty_ticket_id',
            ),
        ]

    def __str__(self):
        tid = self.ticket_id or '(no id)'
        return f'{self.code_project} / {tid}'


class TicketAnalysisRevision(models.Model):
    """Snapshot created on each Save analysis (partial/multi-user workflow)."""
    id = models.AutoField(primary_key=True)
    analysis = models.ForeignKey(
        TicketAnalysis,
        on_delete=models.CASCADE,
        related_name='revisions',
        verbose_name='Analysis record',
    )
    revision_number = models.PositiveIntegerField(verbose_name='Revision #')
    field_values = models.JSONField(default=dict, blank=True, verbose_name='Field values snapshot')
    active_layer = models.CharField(max_length=64, blank=True, default='', verbose_name='Active layer')
    saved_at = models.DateTimeField(default=timezone.now, verbose_name='Saved at')
    saved_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='ticket_analysis_revisions',
        verbose_name='Saved by',
    )

    class Meta:
        db_table = 'ticket_analysis_revision'
        verbose_name = 'Ticket Analysis revision'
        verbose_name_plural = 'Ticket Analysis revisions'
        ordering = ['-revision_number']
        constraints = [
            models.UniqueConstraint(
                fields=['analysis', 'revision_number'],
                name='ticket_analysis_rev_unique',
            ),
        ]
        indexes = [
            models.Index(fields=['analysis', '-saved_at']),
        ]

    def __str__(self):
        return f'Analysis #{self.analysis_id} rev {self.revision_number}'


class TicketAnalysisInteractionCount(models.Model):
    """Per-user phone / email / meeting / escalation engagement counters on a ticket analysis."""
    INTERACTION_PHONE = 'phone'
    INTERACTION_EMAIL = 'email'
    INTERACTION_MEETING = 'meeting'
    INTERACTION_ESCALATION = 'escalation'
    INTERACTION_CHOICES = (
        (INTERACTION_PHONE, 'Phone call'),
        (INTERACTION_EMAIL, 'Email'),
        (INTERACTION_MEETING, 'Meeting'),
        (INTERACTION_ESCALATION, 'Scalation'),
    )

    id = models.AutoField(primary_key=True)
    analysis = models.ForeignKey(
        TicketAnalysis,
        on_delete=models.CASCADE,
        related_name='interaction_counts',
        verbose_name='Analysis record',
    )
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='ticket_analysis_interaction_counts',
        verbose_name='User',
    )
    interaction_type = models.CharField(
        max_length=16,
        choices=INTERACTION_CHOICES,
        verbose_name='Interaction type',
    )
    count = models.PositiveIntegerField(default=0, verbose_name='Count')
    last_clicked_at = models.DateTimeField(null=True, blank=True, verbose_name='Last clicked at')

    class Meta:
        db_table = 'ticket_analysis_interaction_count'
        verbose_name = 'Ticket Analysis interaction count'
        verbose_name_plural = 'Ticket Analysis interaction counts'
        constraints = [
            models.UniqueConstraint(
                fields=['analysis', 'user', 'interaction_type'],
                name='ticket_analysis_interaction_unique',
            ),
        ]
        indexes = [
            models.Index(fields=['user', 'analysis']),
        ]

    def __str__(self):
        return f'Analysis #{self.analysis_id} / {self.user_id} / {self.interaction_type}: {self.count}'


def ticket_analysis_interaction_upload_path(instance, filename):
    """Store engagement attachments under media/ticket_analysis/interactions/."""
    import os
    import uuid
    base = os.path.basename((filename or 'file').replace('\\', '/'))
    safe = ''.join(c if c.isalnum() or c in '.-_' else '_' for c in base)[:180] or 'file'
    return f'ticket_analysis/interactions/{instance.analysis_id}/{uuid.uuid4().hex}_{safe}'


class TicketAnalysisInteractionLog(models.Model):
    """Per engagement log entry with description and optional attachment."""
    id = models.AutoField(primary_key=True)
    analysis = models.ForeignKey(
        TicketAnalysis,
        on_delete=models.CASCADE,
        related_name='interaction_logs',
        verbose_name='Analysis record',
    )
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='ticket_analysis_interaction_logs',
        verbose_name='User',
    )
    interaction_type = models.CharField(
        max_length=16,
        choices=TicketAnalysisInteractionCount.INTERACTION_CHOICES,
        verbose_name='Interaction type',
    )
    description = models.TextField(verbose_name='Description')
    escalate_to = models.CharField(
        max_length=256,
        blank=True,
        default='',
        verbose_name='Escalate to',
        help_text='Person escalated to (escalation logs only).',
    )
    attachment = models.FileField(
        upload_to=ticket_analysis_interaction_upload_path,
        blank=True,
        null=True,
        verbose_name='Attachment',
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='Logged at')

    class Meta:
        db_table = 'ticket_analysis_interaction_log'
        verbose_name = 'Ticket Analysis interaction log'
        verbose_name_plural = 'Ticket Analysis interaction logs'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['analysis', 'user', '-created_at']),
            models.Index(fields=['user', '-created_at']),
        ]

    def __str__(self):
        return f'Analysis #{self.analysis_id} / {self.interaction_type} @ {self.created_at:%Y-%m-%d %H:%M}'


class TagMajorOption(models.Model):
    """Major tag category (e.g. Ticket Type) for Tagging System."""
    SELECTION_SINGLE = 'single'
    SELECTION_MULTIPLE = 'multiple'
    SELECTION_MODE_CHOICES = [
        (SELECTION_SINGLE, 'Single select'),
        (SELECTION_MULTIPLE, 'Multiple select'),
    ]

    id = models.AutoField(primary_key=True)
    name = models.CharField(max_length=128, unique=True, verbose_name='Major tag')
    selection_mode = models.CharField(
        max_length=16,
        choices=SELECTION_MODE_CHOICES,
        default=SELECTION_SINGLE,
        verbose_name='Selection mode',
        help_text='Single: one tag row per ticket. Multiple: same major can be tagged again.',
    )
    sort_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='tag_major_options_created',
    )

    class Meta:
        db_table = 'tag_major_options'
        verbose_name = 'Tag major option'
        verbose_name_plural = 'Tag major options'
        ordering = ['sort_order', 'name']

    def __str__(self):
        return self.name


class TagMinorOption(models.Model):
    """Minor tag value under a major category (e.g. VMR under Ticket Type)."""
    SELECTION_SINGLE = 'single'
    SELECTION_MULTIPLE = 'multiple'
    SELECTION_MODE_CHOICES = [
        (SELECTION_SINGLE, 'Single select'),
        (SELECTION_MULTIPLE, 'Multiple select'),
    ]

    id = models.AutoField(primary_key=True)
    major = models.ForeignKey(
        TagMajorOption,
        on_delete=models.CASCADE,
        related_name='minor_options',
        verbose_name='Major tag',
    )
    name = models.CharField(max_length=128, verbose_name='Minor tag')
    selection_mode = models.CharField(
        max_length=16,
        choices=SELECTION_MODE_CHOICES,
        default=SELECTION_SINGLE,
        verbose_name='Selection mode',
        help_text='Single: each minor value once per major on a ticket. Multiple: repeatable.',
    )
    default_score = models.FloatField(null=True, blank=True, verbose_name='Default score')
    work_groups = models.ManyToManyField(
        'WorkGroup',
        blank=True,
        related_name='tag_minor_options',
        verbose_name='Allowed work groups',
        help_text='If empty, all users with Ticket Analysis access can use this minor tag.',
    )
    sort_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='tag_minor_options_created',
    )

    class Meta:
        db_table = 'tag_minor_options'
        verbose_name = 'Tag minor option'
        verbose_name_plural = 'Tag minor options'
        ordering = ['sort_order', 'name']
        constraints = [
            models.UniqueConstraint(fields=['major', 'name'], name='tag_minor_unique_per_major'),
        ]

    def __str__(self):
        return f'{self.major.name} → {self.name}'


class TagTicket(models.Model):
    """Tag assignment row — PK Tag ID, linked to Ticket Analysis via ticket_id."""
    tag_id = models.AutoField(primary_key=True, verbose_name='Tag ID')
    tag_identify = models.CharField(max_length=32, unique=True, db_index=True, verbose_name='Tag Identify')
    ticket_id = models.CharField(max_length=128, db_index=True, verbose_name='Ticket ID')
    analysis = models.ForeignKey(
        TicketAnalysis,
        on_delete=models.CASCADE,
        related_name='tag_tickets',
        null=True,
        blank=True,
        verbose_name='Analysis record',
    )
    major_option = models.ForeignKey(
        TagMajorOption,
        on_delete=models.PROTECT,
        related_name='tag_tickets',
        verbose_name='Major option',
    )
    minor_option = models.ForeignKey(
        TagMinorOption,
        on_delete=models.PROTECT,
        related_name='tag_tickets',
        verbose_name='Minor option',
    )
    major_tag = models.CharField(max_length=128, verbose_name='Major tag')
    minor_tag = models.CharField(max_length=128, verbose_name='Minor tag')
    score = models.FloatField(null=True, blank=True, verbose_name='Score')
    comment = models.TextField(blank=True, default='', verbose_name='Comment')
    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='tag_tickets_created',
    )

    class Meta:
        db_table = 'tag_tickets'
        verbose_name = 'Tag ticket'
        verbose_name_plural = 'Tag tickets'
        ordering = ['-tag_id']
        indexes = [
            models.Index(fields=['ticket_id']),
            models.Index(fields=['analysis', '-tag_id']),
        ]

    def __str__(self):
        return f'{self.tag_identify} / {self.ticket_id} / {self.major_tag}:{self.minor_tag}'


class DataCenter(models.Model):
    """مرکز داده (lookup مشترک برای Service DataCenter&Mode Info)."""
    datacenter_id = models.AutoField(primary_key=True)
    name = models.CharField(max_length=255, unique=True, verbose_name='DataCenter Name')
    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(User, on_delete=models.CASCADE, related_name='datacenters_created')

    class Meta:
        db_table = 'data_centers'
        ordering = ['name']
        verbose_name = 'DataCenter'
        verbose_name_plural = 'DataCenters'

    def __str__(self):
        return self.name


class DataCenterServiceMode(models.Model):
    """
    حالت سرویس در مرکز داده (مثل DR / GDR).
    جدا از ServiceMode کاتالوگ نگه داشته می‌شود تا اختلاط نشود.
    """
    mode_id = models.AutoField(primary_key=True)
    mode_name = models.CharField(max_length=255, unique=True, verbose_name='ServiceMode')
    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(User, on_delete=models.CASCADE, related_name='dc_service_modes_created')

    class Meta:
        db_table = 'data_center_service_modes'
        ordering = ['mode_name']
        verbose_name = 'DataCenter ServiceMode'
        verbose_name_plural = 'DataCenter ServiceModes'

    def __str__(self):
        return self.mode_name


class ServiceDataCenterMode(models.Model):
    """
    ارتباط سرویس ↔ مرکز داده ↔ حالت.
    یک سرویس می‌تواند چند دیتاسنتر و در هر دیتاسنتر چند mode داشته باشد.
    حذف از فرم فقط soft-delete روی این رکورد است؛ DataCenter/Mode از DB پاک نمی‌شوند.
    """
    id = models.AutoField(primary_key=True)
    service_code = models.CharField(max_length=50, verbose_name='کد سرویس', db_index=True)
    service_name = models.CharField(max_length=255, blank=True, default='', verbose_name='نام سرویس')
    datacenter = models.ForeignKey(
        DataCenter,
        on_delete=models.PROTECT,
        related_name='service_assignments',
        verbose_name='DataCenter',
    )
    mode = models.ForeignKey(
        DataCenterServiceMode,
        on_delete=models.PROTECT,
        related_name='service_assignments',
        verbose_name='ServiceMode',
    )
    availability = models.ForeignKey(
        'ServiceAvailability',
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='service_dc_assignments',
        verbose_name='Service Availability',
    )
    cluster = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        verbose_name='Cluster',
        help_text='Per assignment (DataCenter+Mode+Availability). Same number groups nodes in Service Location graph.',
    )
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)
    created_by = models.ForeignKey(User, on_delete=models.CASCADE, related_name='service_dc_modes_created')
    is_deleted = models.BooleanField(default=False, verbose_name='حذف شده')
    deleted_at = models.DateTimeField(null=True, blank=True, verbose_name='تاریخ حذف')

    class Meta:
        db_table = 'service_data_center_modes'
        verbose_name = 'Service DataCenter Mode'
        verbose_name_plural = 'Service DataCenter Modes'
        ordering = ['datacenter__name', 'mode__mode_name', '-id']
        indexes = [
            models.Index(fields=['service_code', 'is_deleted']),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['service_code', 'datacenter', 'mode', 'availability'],
                condition=models.Q(is_deleted=False),
                name='uniq_active_service_dc_mode_avail',
            ),
        ]

    def __str__(self):
        return f'{self.service_code} / {self.datacenter} / {self.mode}'


class TicketAnalysisSdmImportConfig(models.Model):
    """Scheduled import from SDM_Moj RPT_* tables into Ticket Analysis."""

    SCHEDULE_MANUAL = 'manual'
    SCHEDULE_HOURLY = 'hourly'
    SCHEDULE_DAILY = 'daily'
    SCHEDULE_CUSTOM = 'custom'
    SCHEDULE_CHOICES = [
        (SCHEDULE_MANUAL, 'Manual only'),
        (SCHEDULE_HOURLY, 'Every hour'),
        (SCHEDULE_DAILY, 'Daily'),
        (SCHEDULE_CUSTOM, 'Custom interval'),
    ]

    id = models.AutoField(primary_key=True)
    name = models.CharField(max_length=255, default='SDM_Moj → Ticket Analysis')
    source_db_alias = models.CharField(max_length=64, default='sdm_moj')
    is_approved = models.BooleanField(default=False, verbose_name='Final import approved')
    approved_at = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='sdm_ta_imports_approved',
    )
    selection_confirmed = models.BooleanField(
        default=False,
        verbose_name='Ticket type selection confirmed',
    )
    selection_confirmed_at = models.DateTimeField(null=True, blank=True)
    preview_approved = models.BooleanField(
        default=False,
        verbose_name='Preview approved (step 1)',
    )
    preview_approved_at = models.DateTimeField(null=True, blank=True)
    preview_approved_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='sdm_ta_import_previews_approved',
    )
    sync_enabled = models.BooleanField(default=False, verbose_name='Scheduled import enabled')
    schedule_mode = models.CharField(
        max_length=16,
        choices=SCHEDULE_CHOICES,
        default=SCHEDULE_MANUAL,
    )
    sync_interval_minutes = models.PositiveIntegerField(default=60)
    selected_ticket_type = models.CharField(
        max_length=16,
        blank=True,
        default='',
        db_index=True,
        help_text='Single ticket type chosen for preview/import.',
    )
    enabled_ticket_types = models.JSONField(
        default=list,
        blank=True,
        help_text='At least one ticket type required before preview.',
    )
    enabled_statuses = models.JSONField(
        default=list,
        blank=True,
        help_text='Empty = Running, Completed, Aborted.',
    )
    include_basic_info = models.BooleanField(default=True)
    include_workflow = models.BooleanField(default=True)
    last_sync_at = models.DateTimeField(null=True, blank=True)
    last_sync_status = models.CharField(max_length=32, blank=True, default='')
    last_sync_message = models.TextField(blank=True, default='')
    last_sync_rows_fetched = models.PositiveIntegerField(default=0)
    last_sync_tickets_created = models.PositiveIntegerField(default=0)
    last_sync_tickets_updated = models.PositiveIntegerField(default=0)
    watermark_json = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)
    created_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='sdm_ta_import_configs_created',
    )

    class Meta:
        db_table = 'ticket_analysis_sdm_import_config'
        verbose_name = 'Ticket Analysis SDM Import'
        verbose_name_plural = 'Ticket Analysis SDM Imports'
        ordering = ['-updated_at']

    def __str__(self):
        return self.name


class TicketAnalysisNewPickup(models.Model):
    """Ticket assigned from All Tickets queue to an ISM work-group user."""

    STATUS_ACTIVE = 'active'
    STATUS_RELEASED = 'released'
    STATUS_WORKFLOW = 'workflow'
    STATUS_CHOICES = (
        (STATUS_ACTIVE, 'Active'),
        (STATUS_RELEASED, 'Released'),
        (STATUS_WORKFLOW, 'Workflow'),
    )
    id = models.AutoField(primary_key=True)
    ticket_id = models.CharField(max_length=128, db_index=True)
    assigned_user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='ta_new_pickups_assigned',
    )
    assigned_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='ta_new_pickups_created',
    )
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_ACTIVE)
    picked_at = models.DateTimeField(default=timezone.now)
    released_at = models.DateTimeField(null=True, blank=True)
    title_snapshot = models.CharField(max_length=500, blank=True, default='')

    class Meta:
        db_table = 'ticket_analysis_new_pickup'
        verbose_name = 'Ticket Analysis New pickup'
        verbose_name_plural = 'Ticket Analysis New pickups'
        indexes = [
            models.Index(fields=['assigned_user', 'status']),
            models.Index(fields=['ticket_id', 'status']),
        ]

    def __str__(self):
        return f'{self.ticket_id} → {self.assigned_user_id}'


class TicketAnalysisNewUnassignRequest(models.Model):
    """User-requested unassign awaiting ISM_Admin approval."""

    STATUS_PENDING = 'pending'
    STATUS_APPROVED = 'approved'
    STATUS_REJECTED = 'rejected'
    STATUS_CHOICES = (
        (STATUS_PENDING, 'Pending'),
        (STATUS_APPROVED, 'Approved'),
        (STATUS_REJECTED, 'Rejected'),
    )

    id = models.AutoField(primary_key=True)
    ticket_id = models.CharField(max_length=128, db_index=True)
    pickup = models.ForeignKey(
        TicketAnalysisNewPickup,
        on_delete=models.CASCADE,
        related_name='unassign_requests',
    )
    requested_by = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='ta_new_unassign_requests',
    )
    requested_at = models.DateTimeField(default=timezone.now)
    status = models.CharField(
        max_length=16,
        choices=STATUS_CHOICES,
        default=STATUS_PENDING,
        db_index=True,
    )
    reviewed_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='ta_new_unassign_reviews',
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    note = models.CharField(max_length=500, blank=True, default='')

    class Meta:
        db_table = 'ticket_analysis_new_unassign_request'
        verbose_name = 'Ticket Analysis New unassign request'
        verbose_name_plural = 'Ticket Analysis New unassign requests'
        indexes = [
            models.Index(fields=['status', 'requested_at']),
            models.Index(fields=['ticket_id', 'status']),
        ]

    def __str__(self):
        return f'{self.ticket_id} unassign ({self.status})'


class TicketAnalysisNewSdmSnapshot(models.Model):
    """Local materialized view of SDM ticket rows for Ticket Analysis New."""

    id = models.AutoField(primary_key=True)
    ticket_id = models.CharField(max_length=128, unique=True, db_index=True)
    process_id = models.CharField(max_length=256, blank=True, default='')
    title = models.CharField(max_length=500, blank=True, default='')
    assignee = models.CharField(max_length=500, blank=True, default='')
    manager = models.CharField(max_length=256, blank=True, default='')
    creator = models.CharField(max_length=256, blank=True, default='')
    project_name = models.CharField(max_length=256, blank=True, default='')
    ticket_type = models.CharField(max_length=32, blank=True, default='')
    status_bucket = models.CharField(max_length=32, blank=True, default='Running')
    source_table = models.CharField(max_length=128, blank=True, default='')
    last_modified = models.CharField(max_length=64, blank=True, default='', db_index=True)
    queue_eligible = models.BooleanField(default=False, db_index=True)
    sdm_fetched_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'ticket_analysis_new_sdm_snapshot'
        verbose_name = 'Ticket Analysis New SDM snapshot'
        verbose_name_plural = 'Ticket Analysis New SDM snapshots'
        indexes = [
            models.Index(fields=['queue_eligible', 'last_modified']),
            models.Index(fields=['source_table', 'last_modified']),
        ]

    def __str__(self):
        return self.ticket_id

    def to_row_dict(self) -> dict:
        return {
            'ticket_id': self.ticket_id,
            'process_id': self.process_id,
            'title': self.title,
            'assignee': self.assignee,
            'manager': self.manager or '—',
            'creator': self.creator or '—',
            'project_name': self.project_name or '—',
            'ticket_type': self.ticket_type,
            'status_bucket': self.status_bucket,
            'source_table': self.source_table,
            'last_modified': self.last_modified,
        }


class TicketAnalysisNewConfig(models.Model):
    """SFTP source and scheduler configuration for Ticket Analysis New."""

    id = models.AutoField(primary_key=True)
    # Kept for compatibility with installations upgrading from the old RPT_* source.
    source_db_alias = models.CharField(
        max_length=64,
        default='sftp',
        verbose_name='Legacy repository alias',
        help_text='Legacy only; Ticket Analysis New now reads imported SFTP batches.',
    )
    sftp_host = models.CharField(max_length=255, default='10.19.159.84')
    sftp_port = models.PositiveIntegerField(default=22222)
    sftp_username = models.CharField(max_length=255, default='ics-bi')
    sftp_password = models.CharField(
        max_length=255,
        blank=True,
        default='',
        help_text='Optional when TAN_SFTP_PASSWORD is set in the environment.',
    )
    sftp_remote_path = models.CharField(max_length=1000, default='/home/ics-bi/SDM_Data')
    sftp_host_key_fingerprint = models.CharField(
        max_length=255,
        blank=True,
        default='',
        help_text='Optional SHA256:... or MD5 fingerprint; when empty, host key is auto-accepted.',
    )
    # Local folder where SFTP CSVs are written (same filenames, overwrite each sync).
    local_dest_path = models.CharField(
        max_length=1000,
        blank=True,
        default='',
        help_text='Local destination for downloaded CSVs. Empty = <BASE_DIR>/services/SDM_Data.',
    )
    # Optional SQL destination for tan_sftp_* upserts (empty = Django DATABASES['default']).
    dest_db_host = models.CharField(max_length=255, blank=True, default='')
    dest_db_port = models.PositiveIntegerField(default=1433)
    dest_db_name = models.CharField(max_length=255, blank=True, default='WF')
    dest_db_user = models.CharField(max_length=255, blank=True, default='')
    dest_db_password = models.CharField(
        max_length=255,
        blank=True,
        default='',
        help_text='SQL login for destination; leave blank on save to keep current value.',
    )
    # Explicit CSV filename → dbo table name overrides (empty entry = auto tan_sftp_<STEM>).
    csv_table_map = models.JSONField(
        default=dict,
        blank=True,
        help_text='Map of CSV filename to SQL table, e.g. {"NF_SYS_PROCESS.csv": "tan_sftp_NF_SYS_PROCESS"}.',
    )
    sync_enabled = models.BooleanField(default=True)
    sync_interval_minutes = models.PositiveIntegerField(
        default=360,
        help_text=(
            'SFTP pull interval in minutes. Default 360 (6 hours), anchored at 05:30 local '
            '(slots 05:30 / 11:30 / 17:30 / 23:30).'
        ),
    )
    all_tickets_refresh_minutes = models.PositiveIntegerField(
        default=360,
        help_text=(
            'How often All Tickets live SQL + workflow roles refresh (default 6 hours).'
        ),
    )
    last_all_tickets_refresh_at = models.DateTimeField(null=True, blank=True)
    active_batch_id = models.CharField(max_length=36, blank=True, default='', db_index=True)
    last_sync_status = models.CharField(max_length=32, blank=True, default='never')
    last_sync_message = models.TextField(blank=True, default='')
    lease_token = models.CharField(max_length=36, blank=True, default='')
    lease_expires_at = models.DateTimeField(null=True, blank=True)
    watermark_json = models.JSONField(default=dict, blank=True)
    last_sync_at = models.DateTimeField(null=True, blank=True)
    last_full_sync_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='ta_new_configs_updated',
    )

    class Meta:
        db_table = 'ticket_analysis_new_config'
        verbose_name = 'Ticket Analysis New repository'
        verbose_name_plural = 'Ticket Analysis New repositories'

    def __str__(self):
        return f'TA New SFTP → {self.sftp_host}:{self.sftp_port}'


class TicketAnalysisNewImportRun(models.Model):
    STATUS_CHOICES = (
        ('running', 'Running'),
        ('success', 'Success'),
        ('failed', 'Failed'),
        ('dry_run', 'Dry run'),
        ('skipped', 'Skipped'),
    )

    id = models.BigAutoField(primary_key=True)
    batch_id = models.CharField(max_length=36, unique=True, db_index=True)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default='running')
    trigger = models.CharField(max_length=32, default='manual')
    full_sync = models.BooleanField(default=False)
    dry_run = models.BooleanField(default=False)
    started_at = models.DateTimeField(default=timezone.now)
    finished_at = models.DateTimeField(null=True, blank=True)
    files_discovered = models.PositiveIntegerField(default=0)
    files_imported = models.PositiveIntegerField(default=0)
    files_skipped = models.PositiveIntegerField(default=0)
    rows_read = models.BigIntegerField(default=0)
    rows_imported = models.BigIntegerField(default=0)
    rows_rejected = models.BigIntegerField(default=0)
    tickets_published = models.PositiveIntegerField(default=0)
    workflow_events_published = models.PositiveIntegerField(default=0)
    error_summary = models.TextField(blank=True, default='')
    stats_json = models.JSONField(default=dict, blank=True)
    created_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='ta_new_sftp_runs',
    )

    class Meta:
        db_table = 'ticket_analysis_new_import_run'
        ordering = ['-started_at']
        indexes = [models.Index(fields=['status', 'started_at'])]


class TicketAnalysisNewSourceFile(models.Model):
    id = models.BigAutoField(primary_key=True)
    run = models.ForeignKey(
        TicketAnalysisNewImportRun,
        on_delete=models.CASCADE,
        related_name='source_files',
    )
    filename = models.CharField(max_length=255)
    remote_size = models.BigIntegerField(default=0)
    remote_mtime = models.DateTimeField(null=True, blank=True)
    sha256 = models.CharField(max_length=64, blank=True, default='', db_index=True)
    status = models.CharField(max_length=32, default='pending')
    row_count = models.BigIntegerField(default=0)
    rejected_count = models.BigIntegerField(default=0)
    header_json = models.JSONField(default=list, blank=True)
    message = models.TextField(blank=True, default='')

    class Meta:
        db_table = 'ticket_analysis_new_source_file'
        constraints = [
            models.UniqueConstraint(fields=['run', 'filename'], name='tan_source_file_run_name_uq'),
        ]


class TicketAnalysisNewRawRow(models.Model):
    """Lossless current/previous CSV row storage using original column names."""

    id = models.BigAutoField(primary_key=True)
    batch_id = models.CharField(max_length=36, db_index=True)
    source_name = models.CharField(max_length=128, db_index=True)
    row_number = models.PositiveBigIntegerField()
    natural_key = models.CharField(max_length=512, blank=True, default='', db_index=True)
    row_hash = models.CharField(max_length=64, db_index=True)
    payload = models.JSONField(default=dict)

    class Meta:
        db_table = 'ticket_analysis_new_raw_row'
        constraints = [
            models.UniqueConstraint(
                fields=['batch_id', 'source_name', 'row_number'],
                name='tan_raw_batch_source_row_uq',
            ),
        ]
        indexes = [models.Index(fields=['batch_id', 'source_name', 'natural_key'])]


class TicketAnalysisNewImportedTicket(models.Model):
    id = models.BigAutoField(primary_key=True)
    batch_id = models.CharField(max_length=36, db_index=True)
    ticket_id = models.CharField(max_length=128, db_index=True)
    process_id = models.CharField(max_length=256, blank=True, default='', db_index=True)
    title = models.CharField(max_length=500, blank=True, default='')
    assignee = models.CharField(max_length=500, blank=True, default='')
    manager = models.CharField(max_length=256, blank=True, default='')
    creator = models.CharField(max_length=256, blank=True, default='')
    project_name = models.CharField(max_length=500, blank=True, default='')
    request_type = models.CharField(max_length=500, blank=True, default='')
    ticket_type = models.CharField(max_length=32, blank=True, default='', db_index=True)
    status_bucket = models.CharField(max_length=32, blank=True, default='Running', db_index=True)
    source_table = models.CharField(max_length=128, blank=True, default='')
    created_at_source = models.DateTimeField(null=True, blank=True)
    closed_at_source = models.DateTimeField(null=True, blank=True)
    last_modified_at = models.DateTimeField(null=True, blank=True, db_index=True)
    last_modified = models.CharField(max_length=64, blank=True, default='')
    queue_eligible = models.BooleanField(default=False, db_index=True)
    raw_data = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = 'ticket_analysis_new_imported_ticket'
        constraints = [
            models.UniqueConstraint(
                fields=['batch_id', 'ticket_id'],
                name='tan_imported_ticket_batch_id_uq',
            ),
        ]
        indexes = [
            models.Index(fields=['batch_id', 'queue_eligible', 'last_modified_at']),
            models.Index(fields=['batch_id', 'status_bucket', 'ticket_type']),
        ]

    def to_row_dict(self) -> dict:
        return {
            'ticket_id': self.ticket_id,
            'process_id': self.process_id,
            'title': self.title,
            'assignee': self.assignee,
            'manager': self.manager or '—',
            'creator': self.creator or '—',
            'project_name': self.project_name or '—',
            'request_type': self.request_type,
            'ticket_type': self.ticket_type,
            'status_bucket': self.status_bucket,
            'source_table': self.source_table,
            'last_modified': self.last_modified,
        }


class TicketAnalysisNewWorkflowEvent(models.Model):
    id = models.BigAutoField(primary_key=True)
    batch_id = models.CharField(max_length=36, db_index=True)
    source_record_id = models.CharField(max_length=256, blank=True, default='')
    process_id = models.CharField(max_length=256, db_index=True)
    ticket_id = models.CharField(max_length=128, blank=True, default='', db_index=True)
    operation_time = models.DateTimeField(null=True, blank=True, db_index=True)
    operator_id = models.CharField(max_length=128, blank=True, default='')
    operator_name = models.CharField(max_length=500, blank=True, default='')
    perform_method = models.CharField(max_length=500, blank=True, default='')
    workitem_id = models.CharField(max_length=256, blank=True, default='')
    workitem_name = models.CharField(max_length=500, blank=True, default='')
    next_step = models.CharField(max_length=500, blank=True, default='')
    assign_to_raw = models.CharField(max_length=1000, blank=True, default='')
    assign_to_display = models.CharField(max_length=1000, blank=True, default='')
    memo = models.TextField(blank=True, default='')
    business_status = models.CharField(max_length=500, blank=True, default='')
    step_id = models.CharField(max_length=256, blank=True, default='')
    raw_data = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = 'ticket_analysis_new_workflow_event'
        indexes = [
            models.Index(fields=['batch_id', 'ticket_id', 'operation_time']),
            models.Index(fields=['batch_id', 'process_id', 'operation_time']),
        ]


class TicketAnalysisNewDataView(models.Model):
    """Visual join/view definition over SFTP CSV raw rows for a TAN page."""

    PAGE_ALL_TICKETS = 'all_tickets'
    PAGE_ACTIONS_LOGS = 'actions_logs'
    PAGE_WORKFLOW = 'workflow_tickets'
    PAGE_CUSTOM_REPORT = 'custom_report'
    PAGE_CHOICES = (
        (PAGE_ALL_TICKETS, 'All Tickets'),
        (PAGE_ACTIONS_LOGS, 'Actions & Logs'),
        (PAGE_WORKFLOW, 'Workflow Tickets'),
        (PAGE_CUSTOM_REPORT, 'Custom report (Excel export)'),
    )

    OVERLAY_PAGE_KEYS = frozenset({
        PAGE_ALL_TICKETS,
        PAGE_ACTIONS_LOGS,
        PAGE_WORKFLOW,
    })

    id = models.BigAutoField(primary_key=True)
    page_key = models.CharField(max_length=64, choices=PAGE_CHOICES, db_index=True)
    name = models.CharField(max_length=255)
    is_published = models.BooleanField(default=False, db_index=True)
    definition = models.JSONField(default=dict, blank=True)
    notes = models.TextField(blank=True, default='')
    created_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='ta_new_data_views_created',
    )
    updated_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='ta_new_data_views_updated',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'ticket_analysis_new_data_view'
        ordering = ['page_key', '-is_published', '-updated_at']
        indexes = [models.Index(fields=['page_key', 'is_published'])]


class TicketAnalysisNewPipelineRun(models.Model):
    """Durable SFTP staging + handoff to DataCleansing (per import batch)."""

    STATUS_STAGING = 'staging'
    STATUS_STAGED = 'staged'
    STATUS_INGESTING = 'ingesting'
    STATUS_READY_FOR_CLEANSING = 'ready_for_cleansing'
    STATUS_FAILED = 'failed'
    STATUS_CHOICES = (
        (STATUS_STAGING, 'Staging'),
        (STATUS_STAGED, 'Staged'),
        (STATUS_INGESTING, 'Ingesting'),
        (STATUS_READY_FOR_CLEANSING, 'Ready for cleansing'),
        (STATUS_FAILED, 'Failed'),
    )

    import_run = models.OneToOneField(
        'TicketAnalysisNewImportRun',
        on_delete=models.CASCADE,
        related_name='pipeline_run',
    )
    batch_id = models.CharField(max_length=36, unique=True, db_index=True)
    staging_path = models.CharField(max_length=2000, blank=True, default='')
    manifest_json = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=32, choices=STATUS_CHOICES, default=STATUS_STAGING)
    cleansing_published_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'ticket_analysis_new_pipeline_run'
        ordering = ['-created_at']


class TicketAnalysisNewPipelineFile(models.Model):
    INGEST_STAGED_FILE = 'staged_file'
    INGEST_RELATIONAL = 'relational_inline'
    INGEST_CHUNKED_SQL = 'chunked_sql'

    pipeline_run = models.ForeignKey(
        TicketAnalysisNewPipelineRun,
        on_delete=models.CASCADE,
        related_name='files',
    )
    filename = models.CharField(max_length=255)
    staged_path = models.CharField(max_length=2000)
    byte_size = models.BigIntegerField(default=0)
    remote_sha256 = models.CharField(max_length=64, blank=True, default='')
    ingest_mode = models.CharField(max_length=32, default=INGEST_STAGED_FILE)
    ingest_status = models.CharField(max_length=32, default='pending', db_index=True)
    checkpoint_row = models.BigIntegerField(default=0)
    rows_ingested = models.BigIntegerField(default=0)
    cleansing_inbox_path = models.CharField(max_length=2000, blank=True, default='')
    error_summary = models.TextField(blank=True, default='')
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'ticket_analysis_new_pipeline_file'
        constraints = [
            models.UniqueConstraint(
                fields=['pipeline_run', 'filename'],
                name='tan_pipeline_file_run_name_uq',
            ),
        ]


class TicketAnalysisNewSourceTable(models.Model):
    """Metadata for per-CSV SQL tables (tan_sftp_*), DataCleansing-style storage."""

    source_key = models.CharField(max_length=128, unique=True, db_index=True)
    sql_table_name = models.CharField(max_length=128)
    header_json = models.JSONField(default=list, blank=True)
    row_count = models.BigIntegerField(default=0)
    last_import_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'ticket_analysis_new_source_table'
        verbose_name = 'Ticket Analysis New SFTP source table'
        verbose_name_plural = 'Ticket Analysis New SFTP source tables'


class TicketAnalysisNewTableHistory(models.Model):
    """Historical per-CSV / tan_sftp_* row counts after each SFTP import (~5h).

    CSV files on disk are replaced in place under services/SDM_Data; this table
    keeps how many rows each file/table had at every successful sync.
    """

    id = models.BigAutoField(primary_key=True)
    run = models.ForeignKey(
        TicketAnalysisNewImportRun,
        on_delete=models.CASCADE,
        related_name='table_history',
    )
    batch_id = models.CharField(max_length=36, db_index=True)
    filename = models.CharField(max_length=255, db_index=True)
    sql_table_name = models.CharField(max_length=128, blank=True, default='')
    csv_row_count = models.BigIntegerField(default=0)
    table_row_count = models.BigIntegerField(default=0)
    rows_upserted = models.BigIntegerField(default=0)
    rows_unchanged = models.BigIntegerField(default=0)
    status = models.CharField(max_length=32, blank=True, default='')
    captured_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        db_table = 'ticket_analysis_new_table_history'
        ordering = ['-captured_at', 'filename']
        indexes = [
            models.Index(fields=['captured_at', 'filename']),
            models.Index(fields=['batch_id', 'filename']),
        ]
        verbose_name = 'Ticket Analysis New table history'
        verbose_name_plural = 'Ticket Analysis New table histories'


class TicketAnalysisNewSqlView(models.Model):
    """Saved SQL Server view definitions (read models over tan_sftp_* tables)."""

    name = models.CharField(max_length=128, unique=True)
    title = models.CharField(max_length=255, blank=True, default='')
    sql_body = models.TextField(
        help_text='SELECT ... (optional CREATE VIEW wrapper applied on deploy)',
    )
    db_object_name = models.CharField(
        max_length=128,
        blank=True,
        default='',
        help_text='Deployed object name e.g. VW_TICKET_LIST',
    )
    is_published = models.BooleanField(default=False, db_index=True)
    notes = models.TextField(blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'ticket_analysis_new_sql_view'
        ordering = ['-is_published', 'name']


class TicketAnalysisNewBatchRetentionReport(models.Model):
    """Single retained audit row: counts per table for removed batches (ops cleanup)."""

    id = models.PositiveSmallIntegerField(primary_key=True, default=1)
    kept_batch_id = models.CharField(max_length=36, blank=True, default='')
    report_json = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'ticket_analysis_new_batch_retention_report'
        verbose_name = 'Ticket Analysis New batch retention report'
        verbose_name_plural = 'Ticket Analysis New batch retention reports'


class DwConnectionProfile(models.Model):
    """Dynamic SQL Server Data Warehouse connection for DW Studio."""

    name = models.CharField(max_length=128, unique=True)
    host = models.CharField(max_length=255)
    port = models.PositiveIntegerField(default=1433)
    database = models.CharField(max_length=255)
    username = models.CharField(max_length=255)
    password = models.CharField(
        max_length=255,
        blank=True,
        default='',
        help_text='Leave blank on save to keep the current password.',
    )
    options_json = models.JSONField(default=dict, blank=True)
    is_default = models.BooleanField(default=False, db_index=True)
    last_test_ok = models.BooleanField(null=True, blank=True)
    last_test_message = models.CharField(max_length=1000, blank=True, default='')
    last_tested_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='dw_connection_profiles_updated',
    )

    class Meta:
        db_table = 'dw_connection_profile'
        ordering = ['-is_default', 'name']
        verbose_name = 'DW connection profile'
        verbose_name_plural = 'DW connection profiles'

    def __str__(self):
        return f'{self.name} → {self.host}/{self.database}'


class DwEtlPackage(models.Model):
    """SSIS-like ETL package definition (Source → Cleanse → Dim/Fact → Dest)."""

    STATUS_DRAFT = 'draft'
    STATUS_READY = 'ready'
    STATUS_CHOICES = (
        (STATUS_DRAFT, 'Draft'),
        (STATUS_READY, 'Ready'),
    )

    name = models.CharField(max_length=128, unique=True)
    description = models.TextField(blank=True, default='')
    connection = models.ForeignKey(
        DwConnectionProfile,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='packages',
    )
    definition_json = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_DRAFT)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='dw_etl_packages_updated',
    )

    class Meta:
        db_table = 'dw_etl_package'
        ordering = ['name']
        verbose_name = 'DW ETL package'
        verbose_name_plural = 'DW ETL packages'

    def __str__(self):
        return self.name


class DwEtlRun(models.Model):
    """Execution history for a DW Studio package."""

    STATUS_PENDING = 'pending'
    STATUS_RUNNING = 'running'
    STATUS_SUCCESS = 'success'
    STATUS_FAILED = 'failed'
    STATUS_CHOICES = (
        (STATUS_PENDING, 'Pending'),
        (STATUS_RUNNING, 'Running'),
        (STATUS_SUCCESS, 'Success'),
        (STATUS_FAILED, 'Failed'),
    )

    package = models.ForeignKey(DwEtlPackage, on_delete=models.CASCADE, related_name='runs')
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_PENDING)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    log_text = models.TextField(blank=True, default='')
    stats_json = models.JSONField(default=dict, blank=True)
    error_summary = models.TextField(blank=True, default='')
    triggered_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='dw_etl_runs',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'dw_etl_run'
        ordering = ['-created_at']
        verbose_name = 'DW ETL run'
        verbose_name_plural = 'DW ETL runs'

    def __str__(self):
        return f'{self.package_id} {self.status} @{self.created_at}'


class ServiceResourceVerification(models.Model):
    """Verify stamp for one displayed Resource Info row (VM / PHM / Rack)."""

    SECTION_VM = 'vm'
    SECTION_PHM = 'phm'
    SECTION_RACK = 'rack'
    SECTION_CHOICES = (
        (SECTION_VM, 'Virtual Machines'),
        (SECTION_PHM, 'Physical Machines'),
        (SECTION_RACK, 'Rack'),
    )

    id = models.AutoField(primary_key=True)
    service_code = models.CharField(max_length=32, db_index=True, verbose_name='کد سرویس')
    section = models.CharField(max_length=8, choices=SECTION_CHOICES, verbose_name='بخش')
    row_key = models.CharField(max_length=64, verbose_name='کلید ردیف نمایش‌داده‌شده')
    snapshot = models.JSONField(default=dict, blank=True, verbose_name='مقادیر نمایش‌داده‌شده')
    verified_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='resource_verifications',
        verbose_name='تأییدکننده',
    )
    verified_at = models.DateTimeField(default=timezone.now, verbose_name='زمان تأیید')

    class Meta:
        db_table = 'service_resource_verifications'
        verbose_name = 'تأیید Resource Info'
        verbose_name_plural = 'تأییدهای Resource Info'
        unique_together = [('service_code', 'section', 'row_key')]
        indexes = [
            models.Index(fields=['service_code', 'section']),
        ]

    def __str__(self):
        return f'{self.service_code} {self.section} {self.row_key[:12]}'
