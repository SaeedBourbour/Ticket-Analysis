# services/log_formatters.py
# Custom formatters برای لاگ‌های سیستم
import logging
from django.utils import timezone

class DetailedFormatter(logging.Formatter):
    """
    فرمتر کامل برای لاگ‌ها با پشتیبانی از فیلدهای اضافی
    """
    def format(self, record):
        # دریافت اطلاعات اضافی از record
        user = getattr(record, 'user', 'N/A')
        ip = getattr(record, 'ip', 'N/A')
        url = getattr(record, 'url', 'N/A')
        method = getattr(record, 'method', 'N/A')
        
        # ساخت پیام با اطلاعات کامل
        message = super().format(record)
        
        # اضافه کردن اطلاعات اضافی به پیام
        extra_info = f" | User: {user} | IP: {ip} | Method: {method} | URL: {url}"
        
        # اگر session_id وجود دارد
        if hasattr(record, 'session_id'):
            extra_info += f" | Session: {record.session_id}"
        
        # اگر service_code وجود دارد
        if hasattr(record, 'service_code'):
            extra_info += f" | Service Code: {record.service_code}"
        
        return message + extra_info

class ErrorDetailFormatter(logging.Formatter):
    """
    فرمتر برای خطاها با جزئیات کامل
    """
    def format(self, record):
        # دریافت اطلاعات اضافی از record
        user = getattr(record, 'user', 'N/A')
        ip = getattr(record, 'ip', 'N/A')
        url = getattr(record, 'url', 'N/A')
        method = getattr(record, 'method', 'N/A')
        
        # ساخت پیام پایه
        message = super().format(record)
        
        # اضافه کردن اطلاعات اضافی
        extra_info = f"\n{'='*80}\n"
        extra_info += f"ERROR DETAILS:\n"
        extra_info += f"  User: {user}\n"
        extra_info += f"  IP: {ip}\n"
        extra_info += f"  Method: {method}\n"
        extra_info += f"  URL: {url}\n"
        
        if hasattr(record, 'session_id'):
            extra_info += f"  Session ID: {record.session_id}\n"
        
        if hasattr(record, 'service_code'):
            extra_info += f"  Service Code: {record.service_code}\n"
        
        if hasattr(record, 'user_agent'):
            extra_info += f"  User-Agent: {record.user_agent}\n"
        
        # اضافه کردن traceback اگر وجود دارد
        if record.exc_info:
            import traceback
            extra_info += f"\n  Traceback:\n"
            extra_info += "  " + "  ".join(traceback.format_exception(*record.exc_info))
        
        extra_info += f"{'='*80}\n"
        
        return message + extra_info

