# bulk_import_views.py - View برای bulk import داده‌های اکسل و CSV
from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib import messages
from django.http import JsonResponse
from django.db import transaction, IntegrityError
from django.utils import timezone
from .models import Service, SubService, MicroService, CodeProj, ServiceCatalog, ServiceType
from .views import get_creator_user
import io
import logging
import csv

logger = logging.getLogger(__name__)

# رمز عبور Bulk Import
BULK_IMPORT_PASSWORD = '!QAZxsw2#EDCvfr4@123@zxCv'

# Import openpyxl با try-except
try:
    import openpyxl
    OPENPYXL_AVAILABLE = True
except ImportError:
    OPENPYXL_AVAILABLE = False

def is_admin(user):
    """بررسی اینکه کاربر ادمین است"""
    return user.is_authenticated and (user.is_superuser or user.is_staff)

def verify_bulk_import_password(request):
    """بررسی رمز عبور Bulk Import"""
    if request.method != 'POST':
        return JsonResponse({'success': False, 'message': 'درخواست نامعتبر است'})
    
    password = request.POST.get('password', '')
    
    if password == BULK_IMPORT_PASSWORD:
        # ذخیره در session
        request.session['bulk_import_authenticated'] = True
        return JsonResponse({'success': True, 'message': 'رمز عبور صحیح است'})
    else:
        return JsonResponse({'success': False, 'message': 'رمز عبور اشتباه است'})

@login_required
@user_passes_test(is_admin, login_url='/services/login/')
def bulk_import_view(request):
    """صفحه آپلود فایل اکسل برای bulk import - فقط برای ادمین‌ها با رمز عبور"""
    # بررسی اینکه آیا کاربر رمز عبور را وارد کرده است
    if not request.session.get('bulk_import_authenticated', False):
        # اگر رمز عبور وارد نشده، به صفحه اصلی هدایت می‌کنیم
        messages.error(request, 'لطفاً ابتدا رمز عبور Bulk Import را وارد کنید')
        return redirect('service_form')
    
    return render(request, 'services/bulk_import.html')

@login_required
@user_passes_test(is_admin, login_url='/services/login/')
def process_bulk_import(request):
    """پردازش فایل اکسل و bulk insert داده‌ها"""
    # بررسی اینکه آیا کاربر رمز عبور را وارد کرده است
    if not request.session.get('bulk_import_authenticated', False):
        return JsonResponse({'success': False, 'message': 'لطفاً ابتدا رمز عبور Bulk Import را وارد کنید'})
    
    # دریافت کاربر creator (اگر superuser باشد، کاربر 'ادمین سامانه' استفاده می‌شود)
    creator_user = get_creator_user(request.user)
    if not OPENPYXL_AVAILABLE:
        return JsonResponse({
            'success': False, 
            'message': 'کتابخانه openpyxl نصب نشده است. لطفاً با دستور pip install openpyxl نصب کنید.'
        })
    
    if request.method != 'POST':
        return JsonResponse({'success': False, 'message': 'درخواست نامعتبر است'})
    
    if 'excel_file' not in request.FILES:
        return JsonResponse({'success': False, 'message': 'فایل ارسال نشده است'})
    
    uploaded_file = request.FILES['excel_file']
    file_name = uploaded_file.name.lower()
    
    # بررسی فرمت فایل
    is_excel = file_name.endswith(('.xlsx', '.xls'))
    is_csv = file_name.endswith('.csv')
    
    if not (is_excel or is_csv):
        return JsonResponse({'success': False, 'message': 'فقط فایل‌های اکسل (.xlsx, .xls) و CSV (.csv) قابل قبول هستند'})
    
    if is_excel and not OPENPYXL_AVAILABLE:
        return JsonResponse({
            'success': False, 
            'message': 'کتابخانه openpyxl نصب نشده است. لطفاً با دستور pip install openpyxl نصب کنید.'
        })
    
    try:
        # خواندن فایل (Excel یا CSV)
        if is_excel:
            # خواندن فایل اکسل
            workbook = openpyxl.load_workbook(io.BytesIO(uploaded_file.read()))
            sheet = workbook.active
            
            # خواندن header
            headers = [cell.value for cell in sheet[1]]
            
            # پیدا کردن ستون‌ها
            primary_service_col = None
            sub_service_col = None
            micro_service_col = None
            service_name_col = None
            
            for idx, header in enumerate(headers, 1):
                header_str = str(header).strip().lower() if header else ''
                if 'primary service' in header_str or 'primaryservice' in header_str:
                    primary_service_col = idx
                elif 'sub service' in header_str or 'subservice' in header_str:
                    sub_service_col = idx
                elif 'micro service' in header_str or 'microservice' in header_str:
                    micro_service_col = idx
                elif 'servicename' in header_str or 'service name' in header_str:
                    service_name_col = idx
            
            if not primary_service_col or not sub_service_col:
                return JsonResponse({
                    'success': False, 
                    'message': 'ستون‌های Primary Service Name و Sub Service Name الزامی هستند'
                })
            
            # خواندن ردیف‌ها برای Excel
            rows_data = []
            try:
                for row_idx, row in enumerate(sheet.iter_rows(min_row=2, values_only=False), start=2):
                    # بررسی اینکه ردیف خالی نیست
                    if not any(cell.value for cell in row):
                        continue
                    
                    # خواندن مقادیر با مدیریت خطا
                    try:
                        primary_service = str(row[primary_service_col - 1].value).strip() if row[primary_service_col - 1].value else None
                    except (IndexError, AttributeError):
                        primary_service = None
                    
                    try:
                        sub_service = str(row[sub_service_col - 1].value).strip() if row[sub_service_col - 1].value else None
                    except (IndexError, AttributeError):
                        sub_service = None
                    
                    try:
                        micro_service = str(row[micro_service_col - 1].value).strip() if row[micro_service_col - 1].value else None if micro_service_col else None
                    except (IndexError, AttributeError):
                        micro_service = None
                    
                    try:
                        service_name = str(row[service_name_col - 1].value).strip() if row[service_name_col - 1].value else None if service_name_col else None
                    except (IndexError, AttributeError):
                        service_name = None
                    
                    rows_data.append({
                        'row_idx': row_idx,
                        'primary_service': primary_service,
                        'sub_service': sub_service,
                        'micro_service': micro_service,
                        'service_name': service_name
                    })
            except Exception as e:
                logger.error(f"Error reading Excel rows: {str(e)}")
                import traceback
                traceback.print_exc()
                return JsonResponse({'success': False, 'message': f'خطا در خواندن ردیف‌های Excel: {str(e)}'})
        else:
            # خواندن فایل CSV
            try:
                # Reset file pointer
                uploaded_file.seek(0)
                # Decode file content - try UTF-8 first, then UTF-8-sig (BOM), then other encodings
                file_content = uploaded_file.read()
                encodings = ['utf-8-sig', 'utf-8', 'windows-1256', 'cp1256', 'iso-8859-1']
                decoded_content = None
                
                for encoding in encodings:
                    try:
                        decoded_content = file_content.decode(encoding)
                        logger.info(f"CSV file decoded successfully with encoding: {encoding}")
                        break
                    except UnicodeDecodeError as e:
                        logger.debug(f"Failed to decode with {encoding}: {str(e)}")
                        continue
                
                if decoded_content is None:
                    logger.error("Could not decode CSV file with any encoding")
                    return JsonResponse({'success': False, 'message': 'خطا در خواندن فایل CSV: نتوانست encoding فایل را تشخیص داد. لطفاً فایل را با encoding UTF-8 ذخیره کنید.'})
                
                # Parse CSV - با مدیریت خطا
                try:
                    csv_reader = csv.DictReader(io.StringIO(decoded_content))
                except Exception as e:
                    logger.error(f"Error parsing CSV: {str(e)}")
                    import traceback
                    traceback.print_exc()
                    return JsonResponse({'success': False, 'message': f'خطا در parse کردن فایل CSV: {str(e)}'})
            except Exception as e:
                logger.error(f"Error reading CSV file: {str(e)}")
                import traceback
                traceback.print_exc()
                return JsonResponse({'success': False, 'message': f'خطا در خواندن فایل CSV: {str(e)}'})
            
            # پیدا کردن ستون‌ها از header
            headers = csv_reader.fieldnames
            if not headers:
                return JsonResponse({'success': False, 'message': 'فایل CSV header ندارد'})
            
            primary_service_col = None
            sub_service_col = None
            micro_service_col = None
            service_name_col = None
            
            for header in headers:
                header_str = str(header).strip().lower() if header else ''
                if 'primary service' in header_str or 'primaryservice' in header_str:
                    primary_service_col = header
                elif 'sub service' in header_str or 'subservice' in header_str:
                    sub_service_col = header
                elif 'micro service' in header_str or 'microservice' in header_str:
                    micro_service_col = header
                elif 'servicename' in header_str or 'service name' in header_str:
                    service_name_col = header
            
            if not primary_service_col or not sub_service_col:
                return JsonResponse({
                    'success': False, 
                    'message': 'ستون‌های Primary Service Name و Sub Service Name الزامی هستند'
                })
            
            # خواندن ردیف‌ها برای CSV
            rows_data = []
            
            # تابع helper برای خواندن مقدار از dictionary
            def safe_get(row_dict, key):
                """خواندن مقدار از dictionary با مدیریت None"""
                if key is None:
                    return None
                value = row_dict.get(key)
                if value is None or value == '':
                    return None
                try:
                    return str(value).strip() if value else None
                except Exception:
                    return None
            
            try:
                for row_idx, row in enumerate(csv_reader, start=2):
                    # بررسی اینکه ردیف خالی نیست
                    try:
                        if not any(str(v).strip() if v else '' for v in row.values()):
                            continue
                    except Exception:
                        continue
                    
                    rows_data.append({
                        'row_idx': row_idx,
                        'primary_service': safe_get(row, primary_service_col),
                        'sub_service': safe_get(row, sub_service_col),
                        'micro_service': safe_get(row, micro_service_col) if micro_service_col else None,
                        'service_name': safe_get(row, service_name_col) if service_name_col else None
                    })
            except Exception as e:
                logger.error(f"Error reading CSV rows: {str(e)}")
                return JsonResponse({'success': False, 'message': f'خطا در خواندن ردیف‌های CSV: {str(e)}'})
        
        # پردازش داده‌ها
        results = {
            'total_rows': 0,
            'success': 0,
            'skipped': 0,
            'errors': []
        }
        
        # Cache برای microservice ها در این bulk import (برای جلوگیری از ایجاد تکراری)
        microservice_cache = {}  # key: (subservice_id, microservice_name), value: microservice object
        
        # استفاده از savepoint برای commit جداگانه هر ردیف
        # پردازش ردیف‌ها
        for row_data in rows_data:
            results['total_rows'] += 1
            
            # استفاده از savepoint برای هر ردیف
            sid = transaction.savepoint()
            
            try:
                # خواندن مقادیر
                row_idx = row_data['row_idx']
                primary_service_name = row_data['primary_service']
                sub_service_name = row_data['sub_service']
                micro_service_name = row_data['micro_service']
                
                # بررسی مقادیر الزامی
                if not primary_service_name or primary_service_name.lower() in ['none', 'null', '']:
                    results['skipped'] += 1
                    results['errors'].append(f'ردیف {row_idx}: Primary Service خالی است')
                    transaction.savepoint_rollback(sid)
                    continue
                
                if not sub_service_name or sub_service_name.lower() in ['none', 'null', '']:
                    results['skipped'] += 1
                    results['errors'].append(f'ردیف {row_idx}: Sub Service خالی است')
                    transaction.savepoint_rollback(sid)
                    continue
                
                # ایجاد یا دریافت Service (Primary Service)
                service, created = Service.objects.get_or_create(
                    service_name=primary_service_name,
                    defaults={'created_by': creator_user}
                )
                
                # ایجاد یا دریافت SubService
                subservice, created = SubService.objects.get_or_create(
                    service=service,
                    subservice_name=sub_service_name,
                    defaults={'created_by': creator_user}
                )
                
                # ایجاد یا دریافت MicroService (اختیاری)
                microservice = None
                if micro_service_name and micro_service_name.lower() not in ['', 'none', 'null', 'بدون micro service', 'پیش‌فرض', 'default']:
                    # بررسی cache اول
                    cache_key = (subservice.subservice_id, micro_service_name.lower())
                    if cache_key in microservice_cache:
                        microservice = microservice_cache[cache_key]
                    else:
                        # بررسی اینکه آیا microservice از قبل در دیتابیس وجود دارد
                        microservice = MicroService.objects.filter(
                            subservice=subservice,
                            microservice_name__iexact=micro_service_name
                        ).first()
                        
                        if not microservice:
                            # پیدا کردن آخرین microservice برای این subservice (بدون توجه به is_default)
                            # بررسی cache برای پیدا کردن آخرین microservice_id که در این bulk import ایجاد شده
                            max_cached_id = 0
                            for (cached_subservice_id, cached_name), cached_micro in microservice_cache.items():
                                if cached_subservice_id == subservice.subservice_id:
                                    if cached_micro.microservice_id > max_cached_id:
                                        max_cached_id = cached_micro.microservice_id
                            
                            # پیدا کردن آخرین microservice در دیتابیس (بدون توجه به is_default)
                            last_micro = MicroService.objects.filter(
                                subservice=subservice
                            ).order_by('-microservice_id').first()
                            
                            # تعیین microservice_id (بزرگترین مقدار بین cache و دیتابیس)
                            if last_micro:
                                db_max_id = last_micro.microservice_id
                            else:
                                db_max_id = 0
                            
                            new_microservice_id = max(max_cached_id, db_max_id) + 1
                            
                            # بررسی اینکه آیا microservice با این ID از قبل وجود دارد
                            while MicroService.objects.filter(microservice_id=new_microservice_id).exists():
                                new_microservice_id += 1
                            
                            # ایجاد microservice جدید با ID مشخص
                            try:
                                microservice = MicroService.objects.create(
                                    subservice=subservice,
                                    microservice_name=micro_service_name,
                                    is_default=False,
                                    microservice_id=new_microservice_id,
                                    created_by=creator_user
                                )
                            except IntegrityError as e:
                                # اگر duplicate key است، دوباره جستجو کن
                                microservice = MicroService.objects.filter(
                                    subservice=subservice,
                                    microservice_name__iexact=micro_service_name
                                ).first()
                                if not microservice:
                                    # اگر هنوز پیدا نشد، دوباره سعی کن با ID جدید
                                    new_microservice_id = max(max_cached_id, db_max_id) + 1
                                    while MicroService.objects.filter(microservice_id=new_microservice_id).exists():
                                        new_microservice_id += 1
                                    try:
                                        microservice = MicroService.objects.create(
                                            subservice=subservice,
                                            microservice_name=micro_service_name,
                                            is_default=False,
                                            microservice_id=new_microservice_id,
                                            created_by=creator_user
                                        )
                                    except IntegrityError:
                                        # اگر باز هم خطا داد، از save() استفاده کن تا ID خودکار تولید شود
                                        microservice = MicroService(
                                            subservice=subservice,
                                            microservice_name=micro_service_name,
                                            is_default=False,
                                            created_by=creator_user
                                        )
                                        microservice.save()
                        
                        # ذخیره در cache
                        microservice_cache[cache_key] = microservice
                else:
                    # استفاده از microservice پیش‌فرض (اما با ID متوالی)
                    cache_key = (subservice.subservice_id, 'default')
                    if cache_key in microservice_cache:
                        microservice = microservice_cache[cache_key]
                    else:
                        # بررسی اینکه آیا microservice پیش‌فرض از قبل وجود دارد
                        microservice = MicroService.objects.filter(
                            subservice=subservice,
                            is_default=True
                        ).first()
                        
                        if not microservice:
                            # پیدا کردن آخرین microservice برای این subservice (بدون توجه به is_default)
                            max_cached_id = 0
                            for (cached_subservice_id, cached_name), cached_micro in microservice_cache.items():
                                if cached_subservice_id == subservice.subservice_id:
                                    if cached_micro.microservice_id > max_cached_id:
                                        max_cached_id = cached_micro.microservice_id
                            
                            last_micro = MicroService.objects.filter(
                                subservice=subservice
                            ).order_by('-microservice_id').first()
                            
                            if last_micro:
                                db_max_id = last_micro.microservice_id
                            else:
                                db_max_id = 0
                            
                            new_microservice_id = max(max_cached_id, db_max_id) + 1
                            
                            # بررسی اینکه آیا microservice با این ID از قبل وجود دارد
                            while MicroService.objects.filter(microservice_id=new_microservice_id).exists():
                                new_microservice_id += 1
                            
                            # ایجاد microservice پیش‌فرض با ID متوالی
                            try:
                                microservice = MicroService.objects.create(
                                    subservice=subservice,
                                    microservice_name=None,
                                    is_default=True,
                                    microservice_id=new_microservice_id,
                                    created_by=creator_user
                                )
                            except IntegrityError:
                                # اگر duplicate key است، دوباره جستجو کن
                                microservice = MicroService.objects.filter(
                                    subservice=subservice,
                                    is_default=True
                                ).first()
                                if not microservice:
                                    # اگر هنوز پیدا نشد، دوباره سعی کن با ID جدید
                                    new_microservice_id = max(max_cached_id, db_max_id) + 1
                                    while MicroService.objects.filter(microservice_id=new_microservice_id).exists():
                                        new_microservice_id += 1
                                    try:
                                        microservice = MicroService.objects.create(
                                            subservice=subservice,
                                            microservice_name=None,
                                            is_default=True,
                                            microservice_id=new_microservice_id,
                                            created_by=creator_user
                                        )
                                    except IntegrityError:
                                        # اگر باز هم خطا داد، از save() استفاده کن تا ID خودکار تولید شود
                                        microservice = MicroService(
                                            subservice=subservice,
                                            microservice_name=None,
                                            is_default=True,
                                            created_by=creator_user
                                        )
                                        microservice.save()
                        
                        # ذخیره در cache
                        microservice_cache[cache_key] = microservice
                
                # تولید کد نهایی و بررسی طول
                temp_code_proj = CodeProj(
                    service=service,
                    subservice=subservice,
                    microservice=microservice,
                    created_by=creator_user
                )
                final_code = temp_code_proj.generate_final_code()
                
                # بررسی اینکه آیا این کد از قبل وجود دارد
                if CodeProj.objects.filter(final_code=final_code).exists():
                    existing = CodeProj.objects.get(final_code=final_code)
                    results['skipped'] += 1
                    results['errors'].append(
                        f'ردیف {row_idx}: CodeProject با کد {final_code} از قبل وجود دارد '
                        f'(Service: {existing.service.service_name}, SubService: {existing.subservice.subservice_name})'
                    )
                    transaction.savepoint_rollback(sid)
                    continue
                
                # بررسی اینکه آیا این ترکیب از قبل وجود دارد (بررسی دیگر)
                existing_code = CodeProj.objects.filter(
                    service=service,
                    subservice=subservice,
                    microservice=microservice
                ).first()
                
                if existing_code:
                    results['skipped'] += 1
                    results['errors'].append(
                        f'ردیف {row_idx}: این ترکیب از قبل وجود دارد با کد {existing_code.final_code}'
                    )
                    transaction.savepoint_rollback(sid)
                    continue
                
                # ایجاد CodeProj جدید
                code_proj = CodeProj.objects.create(
                    service=service,
                    subservice=subservice,
                    microservice=microservice,
                    created_by=creator_user
                )
                
                # ایجاد ServiceCatalog با Service Type = "New Service" - الزامی برای تمام سرویس‌های Bulk Import
                try:
                    # پیدا کردن یا ایجاد ServiceType با نام "New Service"
                    service_type, created = ServiceType.objects.get_or_create(
                        type_name='New Service',
                        defaults={'created_by': creator_user}
                    )
                    if created:
                        logger.info(f"ServiceType 'New Service' created for bulk import")
                    else:
                        logger.info(f"ServiceType 'New Service' already exists")
                    
                    # ایجاد یا به‌روزرسانی ServiceCatalog برای این CodeProj
                    # بررسی اینکه آیا از قبل وجود دارد
                    existing_catalog = ServiceCatalog.objects.filter(service_code_id=code_proj.final_code).first()
                    
                    if not existing_catalog:
                        # ایجاد ServiceCatalog جدید با Service Type = "New Service"
                        catalog = ServiceCatalog.objects.create(
                            service_code_id=code_proj.final_code,
                            service_type=service_type,
                            created_by=creator_user
                        )
                        logger.info(f"ServiceCatalog created for {code_proj.final_code} with Service Type = 'New Service'")
                    else:
                        # اگر از قبل وجود دارد، فقط Service Type را به‌روزرسانی کن
                        existing_catalog.service_type = service_type
                        existing_catalog.is_deleted = False  # مطمئن شو که حذف نشده است
                        existing_catalog.deleted_at = None
                        existing_catalog.save()
                        logger.info(f"ServiceCatalog updated for {code_proj.final_code} with Service Type = 'New Service'")
                    
                    # بررسی نهایی: مطمئن شو که ServiceCatalog واقعاً با Service Type = "New Service" ذخیره شده است
                    try:
                        verified_catalog = ServiceCatalog.objects.get(service_code_id=code_proj.final_code)
                        if verified_catalog.service_type and verified_catalog.service_type.type_name == 'New Service':
                            logger.info(f"VERIFIED: ServiceCatalog for {code_proj.final_code} has Service Type = 'New Service'")
                        else:
                            logger.warning(f"WARNING: ServiceCatalog for {code_proj.final_code} does NOT have Service Type = 'New Service' (has: {verified_catalog.service_type.type_name if verified_catalog.service_type else 'None'})")
                            # تلاش دوباره برای تنظیم Service Type
                            verified_catalog.service_type = service_type
                            verified_catalog.save()
                            logger.info(f"Retry: ServiceCatalog for {code_proj.final_code} updated with Service Type = 'New Service'")
                    except ServiceCatalog.DoesNotExist:
                        logger.error(f"ERROR: ServiceCatalog for {code_proj.final_code} was NOT created despite no exception!")
                        # تلاش دوباره برای ایجاد
                        try:
                            ServiceCatalog.objects.create(
                                service_code_id=code_proj.final_code,
                                service_type=service_type,
                                created_by=creator_user
                            )
                            logger.info(f"Retry: ServiceCatalog created for {code_proj.final_code} with Service Type = 'New Service'")
                        except Exception as retry_error:
                            logger.error(f"ERROR: Retry failed to create ServiceCatalog for {code_proj.final_code}: {str(retry_error)}")
                except Exception as e:
                    # اگر خطا در ایجاد ServiceCatalog رخ داد، لاگ کن و دوباره تلاش کن
                    logger.error(f"Error creating ServiceCatalog for {code_proj.final_code}: {str(e)}")
                    import traceback
                    traceback.print_exc()
                    
                    # تلاش دوباره برای ایجاد ServiceCatalog
                    try:
                        service_type, _ = ServiceType.objects.get_or_create(
                            type_name='New Service',
                                defaults={'created_by': creator_user}
                        )
                        catalog, created = ServiceCatalog.objects.get_or_create(
                            service_code_id=code_proj.final_code,
                            defaults={
                                'service_type': service_type,
                                'created_by': creator_user
                            }
                        )
                        if not created:
                            # اگر از قبل وجود داشت، Service Type را به‌روزرسانی کن
                            catalog.service_type = service_type
                            catalog.is_deleted = False
                            catalog.deleted_at = None
                            catalog.save()
                        logger.info(f"Retry successful: ServiceCatalog for {code_proj.final_code} with Service Type = 'New Service'")
                    except Exception as retry_error:
                        logger.error(f"ERROR: Retry failed to create ServiceCatalog for {code_proj.final_code}: {str(retry_error)}")
                        # حتی در صورت خطا، ادامه می‌دهیم (اما لاگ می‌کنیم)
                
                # Commit این ردیف
                transaction.savepoint_commit(sid)
                results['success'] += 1
                
            except IntegrityError as e:
                error_detail = str(e)
                # بررسی نوع خطای IntegrityError
                if 'PRIMARY KEY' in error_detail or 'duplicate key' in error_detail.lower():
                    # خطای duplicate key
                    if 'microservices' in error_detail.lower():
                        # خطای duplicate در microservice
                        try:
                            service_name = primary_service_name if 'primary_service_name' in locals() else 'نامشخص'
                            subservice_name = sub_service_name if 'sub_service_name' in locals() else 'نامشخص'
                            microservice_name = micro_service_name if 'micro_service_name' in locals() else 'پیش‌فرض'
                            results['errors'].append(
                                f'ردیف {row_idx}: خطا در ایجاد MicroService - احتمالاً microservice_id تکراری است. '
                                f'Service: {service_name}, SubService: {subservice_name}, MicroService: {microservice_name}'
                            )
                        except:
                            results['errors'].append(
                                f'ردیف {row_idx}: خطا در ایجاد MicroService - duplicate key. جزئیات: {error_detail[:200]}'
                            )
                    elif 'code_proj' in error_detail.lower() or 'final_code' in error_detail.lower():
                        # خطای duplicate در CodeProj
                        try:
                            temp_code = temp_code_proj.generate_final_code() if 'temp_code_proj' in locals() else 'نامشخص'
                            results['errors'].append(
                                f'ردیف {row_idx}: کد {temp_code} از قبل وجود دارد. '
                                f'Service: {service.service_name if "service" in locals() else "نامشخص"}, '
                                f'SubService: {subservice.subservice_name if "subservice" in locals() else "نامشخص"}'
                            )
                        except:
                            results['errors'].append(
                                f'ردیف {row_idx}: کد از قبل وجود دارد. جزئیات: {error_detail[:200]}'
                            )
                    else:
                        results['errors'].append(
                            f'ردیف {row_idx}: خطای duplicate key. جزئیات: {error_detail[:200]}'
                        )
                elif 'truncated' in error_detail.lower() or '2628' in error_detail:
                    # خطای truncation
                    try:
                        temp_code = temp_code_proj.generate_final_code() if 'temp_code_proj' in locals() else 'نامشخص'
                        results['errors'].append(
                            f'ردیف {row_idx}: خطا در تولید کد ({temp_code}). '
                            f'Service ID: {service.service_id if "service" in locals() else "نامشخص"}, '
                            f'SubService ID: {subservice.subservice_id if "subservice" in locals() else "نامشخص"}, '
                            f'MicroService ID: {microservice.microservice_id if "microservice" in locals() and microservice else "None"}'
                        )
                    except:
                        results['errors'].append(
                            f'ردیف {row_idx}: خطا در ذخیره. جزئیات: {error_detail[:200]}'
                        )
                else:
                    results['errors'].append(
                        f'ردیف {row_idx}: خطای IntegrityError. جزئیات: {error_detail[:200]}'
                    )
                
                results['skipped'] += 1
                transaction.savepoint_rollback(sid)
                continue
            except Exception as e:
                import traceback
                error_detail = str(e)
                # اگر خطای truncation است، جزئیات بیشتری نشان بده
                if 'truncated' in error_detail.lower() or '2628' in error_detail:
                    # تلاش برای تولید کد برای نمایش خطا
                    try:
                        temp_code = temp_code_proj.generate_final_code() if 'temp_code_proj' in locals() else 'نامشخص'
                        results['errors'].append(
                            f'ردیف {row_idx}: خطا در ذخیره - کد تولید شده ({temp_code}). '
                            f'جزئیات: {error_detail[:200]}'
                        )
                    except:
                        results['errors'].append(
                            f'ردیف {row_idx}: خطا در ذخیره - {error_detail[:200]}'
                        )
                else:
                    results['errors'].append(f'ردیف {row_idx}: {error_detail[:200]}')
                
                results['skipped'] += 1
                transaction.savepoint_rollback(sid)
                continue
        
        # بازگشت نتیجه
        return JsonResponse({
            'success': True,
            'message': f'پردازش کامل شد: {results["success"]} رکورد با موفقیت ایجاد شد، {results["skipped"]} رکورد رد شد',
            'results': results
        })
        
    except Exception as e:
        import traceback
        traceback.print_exc()
        return JsonResponse({
            'success': False,
            'message': f'خطا در پردازش فایل: {str(e)}'
        })

