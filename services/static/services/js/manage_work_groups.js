(function () {
    'use strict';

    function readConfig() {
        var el = document.getElementById('manage-work-groups-config');
        if (!el) return null;
        try {
            return JSON.parse(el.textContent);
        } catch (e) {
            return null;
        }
    }

    function csrfToken() {
        var input = document.querySelector('[name=csrfmiddlewaretoken]');
        return input ? input.value : '';
    }

    $(document).ready(function () {
        var cfg = readConfig();
        if (!cfg || !cfg.urls) return;

        function postUrl(url, data) {
            return $.ajax({
                url: url,
                method: 'POST',
                data: data,
                beforeSend: function (xhr) {
                    var t = csrfToken();
                    if (t) xhr.setRequestHeader('X-CSRFToken', t);
                },
            });
        }

        $('#saveGroupBtn').on('click', function () {
            var formData = $('#addGroupForm').serialize();
            postUrl(cfg.urls.add, formData)
                .done(function (response) {
                    if (response.success) location.reload();
                    else alert('خطا: ' + response.message);
                })
                .fail(function (xhr) {
                    alert(xhr.status === 403 ? 'دسترسی غیرمجاز — صفحه را رفرش کنید.' : 'خطا در ارتباط با سرور');
                });
        });

        $(document).on('click', '.edit-group-btn', function () {
            $('#edit_group_id').val($(this).data('group-id'));
            $('#edit_group_name').val($(this).data('group-name'));
            $('#edit_group_description').val($(this).data('group-description'));
            var el = document.getElementById('editGroupModal');
            if (el && bootstrap.Modal) bootstrap.Modal.getOrCreateInstance(el).show();
        });

        $('#updateGroupBtn').on('click', function () {
            postUrl(cfg.urls.edit, $('#editGroupForm').serialize())
                .done(function (response) {
                    if (response.success) location.reload();
                    else alert('خطا: ' + response.message);
                })
                .fail(function () { alert('خطا در ارتباط با سرور'); });
        });

        $(document).on('click', '.delete-group-btn', function () {
            var groupId = $(this).data('group-id');
            var groupName = $(this).data('group-name');
            if (!confirm('حذف گروه «' + groupName + '»؟ کاربران و دسترسی‌های گروه هم حذف می‌شوند.')) return;
            postUrl(cfg.urls.delete, {
                group_id: groupId,
                csrfmiddlewaretoken: csrfToken(),
            })
                .done(function (response) {
                    if (response.success) location.reload();
                    else alert('خطا: ' + response.message);
                })
                .fail(function () { alert('خطا در ارتباط با سرور'); });
        });
    });
})();
