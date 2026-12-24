// services/static/services/js/service_form.js

$(document).ready(function() {
    
    // متغیرهای سراسری
    let currentServiceId = null;
    let currentSubServiceId = null;
    
    // رویداد تغییر سرویس اصلی
    $('#service_select').change(function() {
        const serviceId = $(this).val();
        const serviceName = $(this).find('option:selected').text();
        
        currentServiceId = serviceId;
        
        if (serviceId) {
            loadSubServices(serviceId);
            $('#add_subservice_btn').prop('disabled', false);
            $('#selected_service_id').val(serviceId);
            $('#selected_service_name').val(serviceName);
        } else {
            resetSubServices();
            resetMicroServices();
        }
    });
    
    // رویداد تغییر زیرسرویس
    $('#subservice_select').change(function() {
        const subServiceId = $(this).val();
        const subServiceName = $(this).find('option:selected').text();
        
        currentSubServiceId = subServiceId;
        
        if (subServiceId) {
            loadMicroServices(subServiceId);
            $('#add_microservice_btn').prop('disabled', false);
            $('#selected_subservice_id').val(subServiceId);
            $('#selected_subservice_name').val(subServiceName);
        } else {
            resetMicroServices();
        }
    });
    
    // بارگذاری زیرسرویس‌ها
    function loadSubServices(serviceId) {
        $.get('/services/ajax/get-subservices/', {service_id: serviceId})
            .done(function(data) {
                const $select = $('#subservice_select');
                $select.empty();
                $select.append('<option value="">انتخاب کنید...</option>');
                
                data.subservices.forEach(function(subservice) {
                    $select.append(`<option value="${subservice.subservice_id}">${subservice.subservice_name}</option>`);
                });
                
                $select.prop('disabled', false);
            })
            .fail(function() {
                showAlert('خطا در بارگذاری زیرسرویس‌ها', 'danger');
            });
    }
    
    // بارگذاری ریزسرویس‌ها
    function loadMicroServices(subServiceId) {
        $.get('/services/ajax/get-microservices/', {subservice_id: subServiceId})
            .done(function(data) {
                const $select = $('#microservice_select');
                $select.empty();
                $select.append('<option value="">بدون ریزسرویس (پیش‌فرض)</option>');
                
                data.microservices.forEach(function(microservice) {
                    const displayName = microservice.microservice_name || 'پیش‌فرض';
                    $select.append(`<option value="${microservice.microservice_id}">${displayName}</option>`);
                });
                
                $select.prop('disabled', false);
            })
            .fail(function() {
                showAlert('خطا در بارگذاری ریزسرویس‌ها', 'danger');
            });
    }
    
    // ریست زیرسرویس‌ها
    function resetSubServices() {
        $('#subservice_select').empty()
            .append('<option value="">ابتدا سرویس را انتخاب کنید...</option>')
            .prop('disabled', true);
        $('#add_subservice_btn').prop('disabled', true);
    }
    
    // ریست ریزسرویس‌ها
    function resetMicroServices() {
        $('#microservice_select').empty()
            .append('<option value="">بدون ریزسرویس (پیش‌فرض)</option>')
            .prop('disabled', true);
        $('#add_microservice_btn').prop('disabled', true);
    }
    
    // نمایش پیام
    function showAlert(message, type = 'info') {
        const alertHtml = `
            <div class="alert alert-${type} alert-dismissible fade show" role="alert">
                ${message}
                <button type="button" class="btn-close" data-bs-dismiss="alert"></button>
            </div>
        `;
        $('main .container').prepend(alertHtml);
        
        // حذف خودکار پیام بعد از 5 ثانیه
        setTimeout(function() {
            $('.alert').fadeOut();
        }, 5000);
    }
    
    // افزودن سرویس جدید
    $('#add_service_btn').click(function() {
        $('#new_service_name').val('');
        $('#addServiceModal').modal('show');
    });
    
    $('#saveServiceBtn').click(function() {
        const serviceName = $('#new_service_name').val().trim();
        
        if (!serviceName) {
            showAlert('نام سرویس الزامی است', 'warning');
            return;
        }
        
        $.post('/services/ajax/add-service/', {
            service_name: serviceName,
            csrfmiddlewaretoken: $('[name=csrfmiddlewaretoken]').val()
        })
        .done(function(data) {
            if (data.success) {
                const newOption = `<option value="${data.service.service_id}" selected>${data.service.service_name}</option>`;
                $('#service_select').append(newOption);
                $('#service_select').val(data.service.service_id).trigger('change');
                
                $('#addServiceModal').modal('hide');
                showAlert(`سرویس "${data.service.service_name}" با موفقیت اضافه شد`, 'success');
            } else {
                showAlert(data.message, 'danger');
            }
        })
        .fail(function() {
            showAlert('خطا در افزودن سرویس', 'danger');
        });
    });
    
    // افزودن زیرسرویس جدید
    $('#add_subservice_btn').click(function() {
        if (!currentServiceId) {
            showAlert('ابتدا سرویس را انتخاب کنید', 'warning');
            return;
        }
        
        $('#new_subservice_name').val('');
        $('#addSubServiceModal').modal('show');
    });
    
    $('#saveSubServiceBtn').click(function() {
        const subServiceName = $('#new_subservice_name').val().trim();
        
        if (!subServiceName) {
            showAlert('نام زیرسرویس الزامی است', 'warning');
            return;
        }
        
        $.post('/services/ajax/add-subservice/', {
            service_id: currentServiceId,
            subservice_name: subServiceName,
            csrfmiddlewaretoken: $('[name=csrfmiddlewaretoken]').val()
        })
        .done(function(data) {
            if (data.success) {
                const newOption = `<option value="${data.subservice.subservice_id}" selected>${data.subservice.subservice_name}</option>`;
                $('#subservice_select').append(newOption);
                $('#subservice_select').val(data.subservice.subservice_id).trigger('change');
                
                $('#addSubServiceModal').modal('hide');
                showAlert(`زیرسرویس "${data.subservice.subservice_name}" با موفقیت اضافه شد`, 'success');
            } else {
                showAlert(data.message, 'danger');
            }
        })
        .fail(function() {
            showAlert('خطا در افزودن زیرسرویس', 'danger');
        });
    });
    
    // افزودن ریزسرویس جدید
    $('#add_microservice_btn').click(function() {
        if (!currentSubServiceId) {
            showAlert('ابتدا زیرسرویس را انتخاب کنید', 'warning');
            return;
        }
        
        $('#new_microservice_name').val('');
        $('#addMicroServiceModal').modal('show');
    });
    
    $('#saveMicroServiceBtn').click(function() {
        const microServiceName = $('#new_microservice_name').val().trim();
        
        $.post('/services/ajax/add-microservice/', {
            subservice_id: currentSubServiceId,
            microservice_name: microServiceName,
            csrfmiddlewaretoken: $('[name=csrfmiddlewaretoken]').val()
        })
        .done(function(data) {
            if (data.success) {
                const displayName = data.microservice.microservice_name || 'پیش‌فرض';
                const newOption = `<option value="${data.microservice.microservice_id}" selected>${displayName}</option>`;
                $('#microservice_select').append(newOption);
                $('#microservice_select').val(data.microservice.microservice_id);
                
                $('#addMicroServiceModal').modal('hide');
                showAlert(`ریزسرویس "${displayName}" با موفقیت اضافه شد`, 'success');
            } else {
                showAlert(data.message, 'danger');
            }
        })
        .fail(function() {
            showAlert('خطا در افزودن ریزسرویس', 'danger');
        });
    });
    
    // اعتبارسنجی فرم قبل از ارسال
    $('#serviceForm').submit(function(e) {
        const serviceId = $('#service_select').val();
        const subServiceId = $('#subservice_select').val();
        
        if (!serviceId || !subServiceId) {
            e.preventDefault();
            showAlert('لطفاً سرویس و زیرسرویس را انتخاب کنید', 'warning');
            return false;
        }
        
        // نمایش لودینگ
        $(this).find('button[type="submit"]').prop('disabled', true)
            .html('<i class="fas fa-spinner fa-spin me-2"></i>در حال پردازش...');
    });
});



// در انتهای قسمت JavaScript در service_form.html اضافه کن:

    // متغیرهای سراسری
    let currentServiceId = null;
    let currentSubServiceId = null;
    
    // به‌روزرسانی متغیرهای سراسری هنگام تغییر
    $('#service_select').change(function() {
        const serviceId = $(this).val();
        const serviceName = $(this).find('option:selected').text();
        
        currentServiceId = serviceId;
        
        // به‌روزرسانی فیلدهای مخفی Modal
        $('#selected_service_id').val(serviceId);
        $('#selected_service_name').val(serviceName !== 'انتخاب کنید...' ? serviceName : '');
        
        // باقی کد قبلی...
        if (serviceId) {
            loadSubServices(serviceId);
            $('#add_subservice_btn').prop('disabled', false);
        } else {
            resetSubServices();
            resetMicroServices();
        }
    });
    
    $('#subservice_select').change(function() {
        const subServiceId = $(this).val();
        const subServiceName = $(this).find('option:selected').text();
        
        currentSubServiceId = subServiceId;
        
        // به‌روزرسانی فیلدهای مخفی Modal
        $('#selected_subservice_id').val(subServiceId);
        $('#selected_subservice_name').val(subServiceName !== 'انتخاب کنید...' ? subServiceName : '');
        
        // باقی کد قبلی...
        if (subServiceId) {
            loadMicroServices(subServiceId);
            $('#add_microservice_btn').prop('disabled', false);
        } else {
            resetMicroServices();
        }
    });

    // افزودن سرویس جدید
    $('#add_service_btn').click(function() {
        $('#new_service_name').val('');
        $('#addServiceModal').modal('show');
    });
    
    // جایگزین کردن بخش saveServiceBtn:
$('#saveServiceBtn').click(function() {
    const serviceName = $('#new_service_name').val().trim();
    console.log('Trying to save service:', serviceName);
    
    if (!serviceName) {
        showAlert('نام سرویس الزامی است', 'warning');
        return;
    }
    
    // غیرفعال کردن دکمه تا پردازش تمام شود
    $(this).prop('disabled', true).text('در حال ذخیره...');
    
    $.ajax({
        url: '/services/ajax/add-service/',
        method: 'POST',
        data: {
            service_name: serviceName,
            csrfmiddlewaretoken: $('[name=csrfmiddlewaretoken]').val()
        },
        success: function(data) {
            console.log('AJAX Success:', data);
            
            if (data.success) {
                // اضافه کردن به ComboBox
                const newOption = `<option value="${data.service.service_id}" selected>${data.service.service_name}</option>`;
                $('#service_select').append(newOption);
                $('#service_select').val(data.service.service_id).trigger('change');
                
                // بستن Modal
                $('#addServiceModal').modal('hide');
                
                // نمایش پیام موفقیت
                showAlert(`سرویس "${data.service.service_name}" با کد ${data.service.service_id} با موفقیت اضافه شد`, 'success');
            } else {
                // نمایش پیام خطا از سرور
                showAlert(data.message || 'خطا در افزودن سرویس', 'danger');
            }
        },
        error: function(xhr, status, error) {
            console.error('AJAX Error:', xhr.responseText);
            showAlert('خطا در ارتباط با سرور', 'danger');
        },
        complete: function() {
            // فعال کردن مجدد دکمه
            $('#saveServiceBtn').prop('disabled', false).text('ذخیره');
        }
    });
});

// اضافه کردن بخش مفقود برای ریزسرویس:
// باز کردن Modal افزودن ریزسرویس
$('#add_microservice_btn').click(function() {
    if (!currentSubServiceId) {
        showAlert('ابتدا زیرسرویس را انتخاب کنید', 'warning');
        return;
    }
    
    $('#new_microservice_name').val('');
    $('#addMicroServiceModal').modal('show');
});

// ذخیره ریزسرویس جدید
$('#saveMicroServiceBtn').click(function() {
    const microServiceName = $('#new_microservice_name').val().trim();
    
    $(this).prop('disabled', true).text('در حال ذخیره...');
    
    $.ajax({
        url: '/services/ajax/add-microservice/',
        method: 'POST',
        data: {
            subservice_id: currentSubServiceId,
            microservice_name: microServiceName,
            csrfmiddlewaretoken: $('[name=csrfmiddlewaretoken]').val()
        },
        success: function(data) {
            if (data.success) {
                // اضافه کردن به ComboBox
                const displayName = data.microservice.microservice_name || 'پیش‌فرض';
                const newOption = `<option value="${data.microservice.microservice_id}" selected>${displayName}</option>`;
                $('#microservice_select').append(newOption);
                $('#microservice_select').val(data.microservice.microservice_id);
                
                $('#addMicroServiceModal').modal('hide');
                showAlert(`ریزسرویس "${displayName}" با کد ${data.microservice.microservice_id} با موفقیت اضافه شد`, 'success');
            } else {
                showAlert(data.message || 'خطا در افزودن ریزسرویس', 'danger');
            }
        },
        error: function(xhr, status, error) {
            console.error('AJAX Error:', xhr.responseText);
            showAlert('خطا در افزودن ریزسرویس', 'danger');
        },
        complete: function() {
            $('#saveMicroServiceBtn').prop('disabled', false).text('ذخیره');
        }
    });
});
