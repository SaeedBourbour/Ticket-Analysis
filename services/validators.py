# services/validators.py
from django.core.exceptions import ValidationError
from django.utils.translation import gettext as _
import re

class ComplexPasswordValidator:
    """
    اعتبارسنجی پسورد قوی:
    - حداقل 8 کاراکتر
    - شامل حروف و عدد
    - حداقل یک کاراکتر علامت‌دار
    """
    
    def validate(self, password, user=None):
        errors = []
        
        # بررسی حداقل طول
        if len(password) < 8:
            errors.append(
                ValidationError(
                    _('رمز عبور باید حداقل 8 کاراکتر باشد.'),
                    code='password_too_short',
                )
            )
        
        # بررسی وجود حروف
        if not re.search(r'[a-zA-Z]', password):
            errors.append(
                ValidationError(
                    _('رمز عبور باید شامل حداقل یک حرف انگلیسی باشد.'),
                    code='password_no_letters',
                )
            )
        
        # بررسی وجود عدد
        if not re.search(r'[0-9]', password):
            errors.append(
                ValidationError(
                    _('رمز عبور باید شامل حداقل یک عدد باشد.'),
                    code='password_no_digits',
                )
            )
        
        # بررسی وجود کاراکتر علامت‌دار
        if not re.search(r'[!@#$%^&*()_+\-=\[\]{};\':"\\|,.<>\/?]', password):
            errors.append(
                ValidationError(
                    _('رمز عبور باید شامل حداقل یک کاراکتر علامت‌دار باشد (مثل: !@#$%^&*).'),
                    code='password_no_special',
                )
            )
        
        if errors:
            raise ValidationError(errors)
    
    def get_help_text(self):
        return _(
            'رمز عبور شما باید:'
            '\n- حداقل 8 کاراکتر باشد'
            '\n- شامل حروف انگلیسی باشد'
            '\n- شامل عدد باشد'
            '\n- شامل حداقل یک کاراکتر علامت‌دار باشد (مثل: !@#$%^&*)'
        )

