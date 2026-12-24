# services/middleware.py
from django.http import HttpResponseForbidden, JsonResponse, HttpResponse, HttpResponseNotFound
from django.core.cache import cache
from django.utils import timezone
from django.conf import settings
from datetime import timedelta
import re
import logging

logger = logging.getLogger(__name__)

class AjaxTrailingSlashMiddleware:
    """Restore trailing slashes on /ajax/ before CommonMiddleware APPEND_SLASH.

    IIS/ARR often answers the slash URL with 308 to the no-slash URL. Django then
    301s back to the slash URL, which the browser follows until
    ERR_TOO_MANY_REDIRECTS. Normalizing here makes the no-slash request resolve
    without a redirect.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path_info = request.path_info or ''
        if '/ajax/' in path_info and path_info != '/' and not path_info.endswith('/'):
            fixed = path_info + '/'
            request.path_info = fixed
            request.META['PATH_INFO'] = fixed
        return self.get_response(request)


class InvalidPathMiddleware:
    """
    رد سریع مسیرهای نامعتبر و مشکوک برای کاهش بار سرور
    """
    
    def __init__(self, get_response):
        self.get_response = get_response
        # مسیرهای نامعتبر و مشکوک که باید سریع رد شوند
        # توجه: /app/services/ مجاز است (برای سرور عملیاتی)
        self.invalid_paths = [
            '/api/', '/wp-admin/', '/wp-login/', '/phpmyadmin/',
            '/admin.php', '/administrator/', '/.env', '/.git/', '/config/',
            '/backup/', '/test/', '/debug/', '/console/', '/shell/'
        ]
        # مسیرهای مشکوک که نیاز به محدودیت سخت‌تر دارند
        # /app/ را حذف کردیم چون در سرور عملیاتی استفاده می‌شود
        self.suspicious_paths = ['/api/']
    
    def __call__(self, request):
        path = request.path.lower()
        
        # بررسی مسیرهای نامعتبر
        for invalid_path in self.invalid_paths:
            if path.startswith(invalid_path):
                ip_address = self.get_client_ip(request)
                user_agent = request.META.get('HTTP_USER_AGENT', 'Unknown')
                
                # لاگ درخواست مشکوک
                logger.warning(
                    f"Invalid path request: {request.path} from IP: {ip_address}, "
                    f"User-Agent: {user_agent}"
                )
                
                # برای مسیرهای مشکوک، بررسی rate limit سخت‌تر
                if any(suspicious in path for suspicious in self.suspicious_paths):
                    cache_key = f'invalid_path_rate_limit:{ip_address}'
                    request_count = cache.get(cache_key, 0)
                    
                    if request_count >= 5:  # بیش از 5 درخواست به مسیر نامعتبر
                        logger.warning(
                            f"Too many invalid path requests from IP: {ip_address} "
                            f"for path: {request.path}"
                        )
                        return HttpResponseNotFound('Not Found')
                    
                    cache.set(cache_key, request_count + 1, 300)  # 5 دقیقه
                
                return HttpResponseNotFound('Not Found')
        
        return self.get_response(request)
    
    def get_client_ip(self, request):
        x_forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR')
        if x_forwarded_for:
            ip = x_forwarded_for.split(',')[0].strip()
        else:
            ip = request.META.get('REMOTE_ADDR', '0.0.0.0')
        return ip


class RateLimitMiddleware:
    """
    Rate limiting برای جلوگیری از scraping و حملات brute force
    """
    
    def __init__(self, get_response):
        self.get_response = get_response
        # محدودیت‌ها: (تعداد درخواست, زمان به ثانیه)
        self.rate_limits = {
            '/services/login/': (20, 300),  # 20 درخواست در 5 دقیقه (افزایش برای سرور عملیاتی)
            '/login/': (20, 300),  # 20 درخواست در 5 دقیقه
            '/services/ajax/': (30, 60),   # 30 درخواست در 1 دقیقه
            'default': (100, 60),          # 100 درخواست در 1 دقیقه
        }
    
    def __call__(self, request):
        # Skip برای static files
        if request.path.startswith('/static/') or request.path.startswith('/media/'):
            return self.get_response(request)

        # Session keep-alive must not consume rate limit budget
        if request.path.rstrip('/').endswith('/ajax/session-refresh'):
            return self.get_response(request)

        # VIP / LB health probes must never be rate-limited
        _path_norm = request.path.rstrip('/').lower()
        if _path_norm.endswith(('/healthz', '/health', '/readyz')) or _path_norm in (
            '/healthz', '/health', '/readyz',
        ):
            return self.get_response(request)
        
        # بررسی rate limit
        ip_address = self.get_client_ip(request)
        path = request.path
        
        # پیدا کردن محدودیت مناسب
        rate_limit = self.rate_limits.get('default')
        for pattern, limit in self.rate_limits.items():
            if pattern != 'default' and path.startswith(pattern):
                rate_limit = limit
                break
        
        max_requests, window = rate_limit
        
        # ساخت کلید cache
        cache_key = f'rate_limit:{ip_address}:{path}'
        
        # بررسی تعداد درخواست‌ها
        request_count = cache.get(cache_key, 0)
        
        if request_count >= max_requests:
            # لاگ هشدار rate limit
            logger.warning(
                f"Rate limit exceeded: {request.path} from IP: {ip_address}, "
                f"Count: {request_count}, Limit: {max_requests}"
            )
            # برای درخواست‌های GET (مثل نمایش صفحه لاگین)، فقط هشدار بده اما مسدود نکن
            if request.method == 'GET' and ('login' in path.lower()):
                logger.info(f"Rate limit warning for GET request to login page from IP: {ip_address}")
            else:
                return JsonResponse({
                    'error': 'تعداد درخواست‌های شما بیش از حد مجاز است. لطفاً کمی صبر کنید.',
                    'retry_after': window
                }, status=429)
        
        # افزایش شمارنده (فقط برای POST requests)
        if request.method == 'POST':
            cache.set(cache_key, request_count + 1, window)
        
        response = self.get_response(request)
        return response
    
    def get_client_ip(self, request):
        x_forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR')
        if x_forwarded_for:
            ip = x_forwarded_for.split(',')[0].strip()
        else:
            ip = request.META.get('REMOTE_ADDR', '0.0.0.0')
        return ip


class SecurityHeadersMiddleware:
    """
    افزودن Security Headers برای محافظت در برابر حملات
    """
    
    def __init__(self, get_response):
        self.get_response = get_response
    
    def __call__(self, request):
        response = self.get_response(request)
        
        # Security Headers
        response['X-Content-Type-Options'] = 'nosniff'
        response['X-Frame-Options'] = 'DENY'
        response['X-XSS-Protection'] = '1; mode=block'
        response['Referrer-Policy'] = 'strict-origin-when-cross-origin'
        response['Permissions-Policy'] = 'geolocation=(), microphone=(), camera=()'
        
        # Content Security Policy — فقط منابع محلی (سرور عملیاتی بدون اینترنت)
        csp = (
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline' 'unsafe-eval'; "
            "style-src 'self' 'unsafe-inline'; "
            "font-src 'self' data:; "
            "img-src 'self' data:; "
            "connect-src 'self'; "
            "frame-ancestors 'none';"
        )
        response['Content-Security-Policy'] = csp

        # Windows may serve /static/*.js as text/plain — fix so browsers execute scripts.
        if request.path.startswith('/static/'):
            ct = (response.get('Content-Type') or '').split(';', 1)[0].strip().lower()
            path = request.path.lower()
            if ct in ('text/plain', 'application/octet-stream', ''):
                if path.endswith('.js') or path.endswith('.mjs'):
                    response['Content-Type'] = 'application/javascript'
                elif path.endswith('.css'):
                    response['Content-Type'] = 'text/css'
                elif path.endswith('.json'):
                    response['Content-Type'] = 'application/json'
                elif path.endswith('.svg'):
                    response['Content-Type'] = 'image/svg+xml'
                elif path.endswith('.woff2'):
                    response['Content-Type'] = 'font/woff2'
                elif path.endswith('.woff'):
                    response['Content-Type'] = 'font/woff'
        
        return response


class UserAgentValidationMiddleware:
    """
    بررسی User-Agent برای جلوگیری از scraping
    """
    
    def __init__(self, get_response):
        self.get_response = get_response
        # User-Agent های مشکوک
        self.blocked_agents = [
            'curl', 'wget', 'python-requests', 'scrapy', 'bot', 'crawler',
            'spider', 'scraper', 'headless', 'phantom', 'selenium'
        ]
    
    def __call__(self, request):
        # Skip برای static files
        if request.path.startswith('/static/') or request.path.startswith('/media/'):
            return self.get_response(request)
        
        # Skip برای صفحه لاگین - اجازه دسترسی به صفحه لاگین
        path = request.path.lower()
        if 'login' in path:
            return self.get_response(request)
        
        user_agent = request.META.get('HTTP_USER_AGENT', '').lower()
        
        # بررسی User-Agent مشکوک (فقط برای درخواست‌های غیر لاگین)
        if any(blocked in user_agent for blocked in self.blocked_agents):
            # اگر User-Agent نداره یا مشکوکه
            if not user_agent or any(blocked in user_agent for blocked in self.blocked_agents):
                logger.warning(f"Blocked suspicious User-Agent: {user_agent} from IP: {request.META.get('REMOTE_ADDR', 'Unknown')}")
                return JsonResponse({
                    'error': 'دسترسی غیرمجاز'
                }, status=403)
        
        return self.get_response(request)


class IPBlockingMiddleware:
    """
    مسدود کردن IP های مشکوک
    """
    
    def __init__(self, get_response):
        self.get_response = get_response
        # لیست IP های مسدود شده (می‌تونه از دیتابیس یا فایل بخونه)
        self.blocked_ips = set()  # می‌تونه از دیتابیس یا cache بخونه
    
    def __call__(self, request):
        ip_address = self.get_client_ip(request)
        path = request.path.lower()
        
        # Skip برای static files و صفحه لاگین (اجازه دسترسی به صفحه لاگین)
        if request.path.startswith('/static/') or request.path.startswith('/media/'):
            return self.get_response(request)
        
        # بررسی IP مسدود شده از cache
        blocked_cache_key = f'blocked_ip:{ip_address}'
        if cache.get(blocked_cache_key, False):
            # فقط برای درخواست‌های غیر لاگین مسدود کن
            if 'login' not in path:
                logger.warning(f"Blocked IP attempt: {ip_address} for path: {request.path}")
                return JsonResponse({
                    'error': 'دسترسی شما مسدود شده است'
                }, status=403)
        
        # بررسی IP مسدود شده از set
        if ip_address in self.blocked_ips:
            # فقط برای درخواست‌های غیر لاگین مسدود کن
            if 'login' not in path:
                logger.warning(f"Blocked IP attempt: {ip_address} for path: {request.path}")
                return JsonResponse({
                    'error': 'دسترسی شما مسدود شده است'
                }, status=403)
        
        # بررسی تعداد درخواست‌های ناموفق از یک IP (فقط برای درخواست‌های غیر لاگین)
        if 'login' not in path:
            failed_attempts_key = f'failed_attempts:{ip_address}'
            failed_attempts = cache.get(failed_attempts_key, 0)
            
            if failed_attempts >= 20:  # بعد از 20 تلاش ناموفق (افزایش برای سرور عملیاتی)
                self.blocked_ips.add(ip_address)
                cache.set(blocked_cache_key, True, 3600)  # مسدود برای 1 ساعت
                logger.warning(f"IP blocked due to too many failed attempts: {ip_address}")
                return JsonResponse({
                    'error': 'دسترسی شما به دلیل تلاش‌های ناموفق متعدد مسدود شده است'
                }, status=403)
        
        response = self.get_response(request)
        
        # اگر درخواست ناموفق بود (مثلاً 401 یا 403) و مربوط به لاگین نبود
        if response.status_code in [401, 403] and 'login' not in path:
            failed_attempts_key = f'failed_attempts:{ip_address}'
            failed_attempts = cache.get(failed_attempts_key, 0)
            cache.set(failed_attempts_key, failed_attempts + 1, 3600)
        
        return response
    
    def get_client_ip(self, request):
        x_forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR')
        if x_forwarded_for:
            ip = x_forwarded_for.split(',')[0]
        else:
            ip = request.META.get('REMOTE_ADDR')
        return ip

