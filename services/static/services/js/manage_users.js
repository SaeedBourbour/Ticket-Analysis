/**
 * User management page — reads config from #manage-users-config (json_script).
 */
(function () {
    'use strict';

    function readConfig() {
        var el = document.getElementById('manage-users-config');
        if (!el || !el.textContent) {
            console.error('manage-users-config element missing');
            return null;
        }
        try {
            return JSON.parse(el.textContent);
        } catch (e) {
            console.error('Invalid manage-users-config JSON', e);
            return null;
        }
    }

    function getUserUrl(cfg, userId) {
        return (cfg.urls.getUserTemplate || '').replace('{id}', String(userId));
    }

    function csrfToken() {
        var input = document.querySelector('[name=csrfmiddlewaretoken]');
        return input ? input.value : '';
    }

    $(document).ready(function () {
        var cfg = readConfig();
        if (!cfg || !cfg.urls) {
            return;
        }

        var EDIT_USER_URL = cfg.urls.editUser;
        var DELETE_USER_URL = cfg.urls.deleteUser;
        var ASSIGN_MANAGERS_URL = cfg.urls.assignManagers;
        var ADD_USER_URL = cfg.urls.addUser;

        var treePeople = cfg.treePeople || [];
        var treeNodes = cfg.treeNodes || [];

        function splitFullName(full) {
            var parts = String(full || '').trim().split(/\s+/).filter(Boolean);
            if (!parts.length) {
                return { first: '', last: '' };
            }
            if (parts.length === 1) {
                return { first: parts[0], last: '' };
            }
            return { first: parts[0], last: parts.slice(1).join(' ') };
        }

        function suggestUsername(person) {
            if (person && person.person_username) {
                return person.person_username;
            }
            var full = (person && person.person_full_name) || '';
            var slug = full
                .toLowerCase()
                .replace(/[^a-z0-9\u0600-\u06ff]+/gi, '.')
                .replace(/^\.+|\.+$/g, '');
            return slug || '';
        }

        function renderPeopleOptions(q) {
            var needle = String(q || '').trim().toLowerCase();
            var $sel = $('#tree_people_select').empty();
            var matched = treePeople.filter(function (p) {
                if (!needle) {
                    return true;
                }
                var blob = [
                    p.label || '',
                    p.person_full_name || '',
                    p.person_username || '',
                    p.path || '',
                    p.role || '',
                ]
                    .join(' ')
                    .toLowerCase();
                return blob.indexOf(needle) !== -1;
            }).slice(0, 80);
            if (!matched.length) {
                $sel.append($('<option>').val('').text('موردی یافت نشد'));
                return;
            }
            matched.forEach(function (p) {
                var text = p.label || p.person_full_name || ('Node #' + p.node_id);
                if (p.has_login) {
                    text += ' [حساب دارد]';
                }
                $sel.append(
                    $('<option>')
                        .val(String(p.node_id))
                        .text(text)
                        .data('person', p)
                );
            });
        }

        function renderNodeOptions(q) {
            var needle = String(q || '').trim().toLowerCase();
            var $sel = $('#tree_nodes_select').empty();
            var matched = treeNodes.filter(function (n) {
                if (!needle) {
                    return true;
                }
                var blob = [n.path || '', n.name || '', n.code || '', n.display || ''].join(' ').toLowerCase();
                return blob.indexOf(needle) !== -1;
            }).slice(0, 80);
            if (!matched.length) {
                $sel.append($('<option>').val('').text('موردی یافت نشد'));
                return;
            }
            matched.forEach(function (n) {
                $sel.append(
                    $('<option>')
                        .val(String(n.id))
                        .text(n.path || n.display || n.name)
                        .data('role', n.role || '')
                );
            });
        }

        function syncPlacementModeUi() {
            var mode = $('input[name="placement_mode"]:checked').val() || 'from_tree';
            $('#add-mode-from-tree').toggle(mode === 'from_tree');
            $('#add-mode-new-on-tree').toggle(mode === 'new_on_tree');
            if (mode === 'from_tree') {
                $('#add_create_new_node').val('');
                renderPeopleOptions($('#tree_people_search').val());
            } else {
                syncCreateNodeUi();
                renderNodeOptions($('#tree_nodes_search').val());
            }
        }

        function syncCreateNodeUi() {
            var create = $('#add_create_node_chk').is(':checked');
            $('#add_create_new_node').val(create ? '1' : '');
            $('#add-create-node-wrap').toggle(create);
            $('#add-attach-existing-wrap').toggle(!create);
            if (!create) {
                $('#add_department_node_id').val($('#tree_nodes_select').val() || '');
            } else {
                $('#add_department_node_id').val('');
            }
        }

        $('input[name="placement_mode"]').on('change', syncPlacementModeUi);
        $('#add_create_node_chk').on('change', syncCreateNodeUi);
        $('#tree_people_search').on('input', function () {
            renderPeopleOptions($(this).val());
        });
        $('#tree_nodes_search').on('input', function () {
            renderNodeOptions($(this).val());
        });
        $('#tree_people_select').on('change', function () {
            var opt = $(this).find('option:selected');
            var person = opt.data('person');
            var nodeId = $(this).val();
            $('#add_department_node_id').val(nodeId || '');
            if (!person) {
                $('#tree_person_picked').hide();
                return;
            }
            if (person.has_login) {
                $('#tree_person_picked')
                    .show()
                    .removeClass('text-primary')
                    .addClass('text-danger')
                    .text('این شخص قبلاً حساب کاربری دارد. در صورت ادامه، نام کاربری دیگری بدهید یا از ویرایش استفاده کنید.');
            } else {
                $('#tree_person_picked')
                    .show()
                    .removeClass('text-danger')
                    .addClass('text-primary')
                    .text('انتخاب شد: ' + (person.label || ''));
            }
            var uname = suggestUsername(person);
            if (uname && !person.has_login) {
                $('#add_username').val(uname);
            }
            var names = splitFullName(person.person_full_name || '');
            if (names.first) {
                $('#add_first_name').val(names.first);
            }
            if (names.last) {
                $('#add_last_name').val(names.last);
            }
            if (person.role) {
                $('#add_org_role').val(person.role);
            }
        });
        $('#tree_nodes_select').on('change', function () {
            $('#add_department_node_id').val($(this).val() || '');
            var role = $(this).find('option:selected').data('role') || '';
            if (role) {
                $('#add_org_role').val(role);
            }
        });

        $('#addUserBtn').on('click', function (e) {
            e.preventDefault();
            var form = document.getElementById('addUserForm');
            if (form) {
                form.reset();
            }
            $('#mode_from_tree').prop('checked', true);
            $('#add_create_node_chk').prop('checked', false);
            $('#add_department_node_id').val('');
            $('#add_create_new_node').val('');
            $('#tree_person_picked').hide();
            syncPlacementModeUi();
            var modalElement = document.getElementById('addUserModal');
            if (!modalElement) {
                alert('خطا: فرم افزودن کاربر یافت نشد');
                return;
            }
            if (typeof bootstrap !== 'undefined' && bootstrap.Modal) {
                bootstrap.Modal.getOrCreateInstance(modalElement).show();
            } else if ($.fn.modal) {
                $(modalElement).modal('show');
            }
        });

        $('#addUserModal').on('hidden.bs.modal', function () {
            var form = document.getElementById('addUserForm');
            if (form) {
                form.reset();
            }
            $('.modal-backdrop').remove();
            $('body').removeClass('modal-open');
        });

        $('#edit_department_node_id').on('change', function () {
            var role = $(this).find('option:selected').data('role') || '';
            if (role) {
                $('#edit_org_role').val(role);
            }
        });

        $('#saveUserBtn').click(function () {
            var mode = $('input[name="placement_mode"]:checked').val() || 'from_tree';
            var createNode = $('#add_create_node_chk').is(':checked');
            $('#add_create_new_node').val(createNode && mode === 'new_on_tree' ? '1' : '');

            if (mode === 'from_tree') {
                if (!$('#add_department_node_id').val()) {
                    alert('یک نفر را از نتایج جستجوی درختواره انتخاب کنید.');
                    return;
                }
            } else if (createNode) {
                if (!$('#add_new_unit_name').val().trim()) {
                    alert('نام واحد/جایگاه جدید برای افزودن به درختواره الزامی است.');
                    return;
                }
            } else if (!$('#add_department_node_id').val()) {
                alert('گره مقصد در درختواره را انتخاب کنید.');
                return;
            }
            if (!$('#add_username').val().trim() || !$('input[name="password"]').val()) {
                alert('نام کاربری و رمز عبور الزامی است.');
                return;
            }

            var formData = $('#addUserForm').serialize();
            var $btn = $(this);
            $btn.prop('disabled', true).html('<i class="fas fa-spinner fa-spin me-1"></i>در حال ایجاد...');
            $.ajax({
                url: ADD_USER_URL,
                method: 'POST',
                data: formData,
                success: function (data) {
                    if (data.success) {
                        var modal = bootstrap.Modal.getInstance(document.getElementById('addUserModal'));
                        if (modal) {
                            modal.hide();
                        }
                        $('.mgmt-page').prepend(
                            '<div class="alert alert-success alert-dismissible fade show" role="alert">' +
                            '<i class="fas fa-check-circle me-2"></i>' + data.message +
                            '<button type="button" class="btn-close" data-bs-dismiss="alert"></button></div>'
                        );
                        setTimeout(function () {
                            location.reload();
                        }, 1200);
                    } else {
                        alert('خطا: ' + data.message);
                        $btn.prop('disabled', false).html('ایجاد کاربر');
                    }
                },
                error: function (xhr) {
                    var errorMessage = 'خطا در ارتباط با سرور';
                    if (xhr.responseJSON && xhr.responseJSON.message) {
                        errorMessage = xhr.responseJSON.message;
                    }
                    alert('خطا: ' + errorMessage);
                    $btn.prop('disabled', false).html('ایجاد کاربر');
                },
            });
        });

        $(document).on('click', '.edit-user-btn', function (e) {
            e.preventDefault();
            var userId = $(this).data('user-id');
            if (!userId) {
                return;
            }
            $.ajax({
                url: getUserUrl(cfg, userId),
                method: 'GET',
                dataType: 'json',
                success: function (data) {
                    if (!data.success) {
                        alert('خطا: ' + data.message);
                        return;
                    }
                    $('#edit_user_id').val(data.user.id);
                    $('#edit_username').val(data.user.username);
                    $('#edit_first_name').val(data.user.first_name);
                    $('#edit_last_name').val(data.user.last_name);
                    $('#edit_email').val(data.user.email);
                    $('#edit_is_staff').prop('checked', data.user.is_staff);
                    $('#edit_user_role_type').val(data.user.role_type || 'normal');
                    $('#edit_password').val('');
                    $('#edit_department_node_id').val(data.user.department_node_id || '');
                    $('#edit_org_role').val(data.user.org_role || '');
                    var wgSet = {};
                    (data.user.work_group_ids || []).forEach(function (id) {
                        wgSet[String(id)] = true;
                    });
                    $('.edit-wg-check').each(function () {
                        $(this).prop('checked', !!wgSet[String($(this).val())]);
                    });
                    var editModalElement = document.getElementById('editUserModal');
                    if (editModalElement && bootstrap.Modal) {
                        bootstrap.Modal.getOrCreateInstance(editModalElement).show();
                    }
                },
                error: function (xhr, status, error) {
                    alert('خطا در ارتباط با سرور: ' + error);
                },
            });
        });

        $('#updateUserBtn').click(function () {
            if (!$('#edit_department_node_id').val()) {
                alert('انتخاب جایگاه در درختواره سازمانی الزامی است.');
                return;
            }
            var formData = $('#editUserForm').serialize();
            var $btn = $(this);
            $btn.prop('disabled', true).text('در حال ویرایش...');
            $.post(EDIT_USER_URL, formData)
                .done(function (data) {
                    if (data.success) {
                        var editModal = bootstrap.Modal.getInstance(document.getElementById('editUserModal'));
                        if (editModal) {
                            editModal.hide();
                        }
                        $('.col-12').prepend(
                            '<div class="alert alert-success alert-dismissible fade show" role="alert">' +
                            '<i class="fas fa-check-circle me-2"></i>' + data.message +
                            '<button type="button" class="btn-close" data-bs-dismiss="alert"></button></div>'
                        );
                        setTimeout(function () {
                            location.reload();
                        }, 2000);
                    } else {
                        alert('خطا: ' + data.message);
                    }
                })
                .fail(function (xhr, status, error) {
                    alert('خطا در ارتباط با سرور: ' + error);
                })
                .always(function () {
                    $btn.prop('disabled', false).text('ویرایش کاربر');
                });
        });

        $(document).on('click', '.delete-user-btn', function (e) {
            e.preventDefault();
            $('#deleteUserId').val($(this).data('user-id'));
            $('#deleteUsername').text($(this).data('username'));
            var deleteModalElement = document.getElementById('deleteUserModal');
            if (deleteModalElement && bootstrap.Modal) {
                bootstrap.Modal.getOrCreateInstance(deleteModalElement).show();
            }
        });

        $('#confirmDeleteBtn').click(function () {
            var userId = $('#deleteUserId').val();
            var $btn = $(this);
            $btn.prop('disabled', true).text('در حال حذف...');
            $.post(DELETE_USER_URL, {
                user_id: userId,
                csrfmiddlewaretoken: csrfToken(),
            })
                .done(function (data) {
                    if (data.success) {
                        var deleteModal = bootstrap.Modal.getInstance(document.getElementById('deleteUserModal'));
                        if (deleteModal) {
                            deleteModal.hide();
                        }
                        $('.col-12').prepend(
                            '<div class="alert alert-success alert-dismissible fade show" role="alert">' +
                            '<i class="fas fa-check-circle me-2"></i>' + data.message +
                            '<button type="button" class="btn-close" data-bs-dismiss="alert"></button></div>'
                        );
                        setTimeout(function () {
                            location.reload();
                        }, 2000);
                    } else {
                        alert('خطا: ' + data.message);
                    }
                })
                .fail(function () {
                    alert('خطا در ارتباط با سرور');
                })
                .always(function () {
                    $btn.prop('disabled', false).text('حذف کاربر');
                });
        });

        function updateMainManagerOptions() {
            var checkedManagers = $('.manager-checkbox:checked');
            var mainManagerSelect = $('#main_manager_id');
            if (checkedManagers.length === 0) {
                mainManagerSelect.empty().append('<option value="">ابتدا مدیر انتخاب کنید</option>');
                return;
            }
            if (checkedManagers.length === 1) {
                var managerId = checkedManagers.val();
                var managerName = checkedManagers.next('label').text().trim();
                mainManagerSelect.empty().append(
                    '<option value="' + managerId + '" selected>' + managerName + '</option>'
                );
                return;
            }
            var currentValue = mainManagerSelect.val();
            mainManagerSelect.empty().append('<option value="">انتخاب کنید...</option>');
            checkedManagers.each(function () {
                var id = $(this).val();
                var name = $(this).next('label').text().trim();
                mainManagerSelect.append(
                    '<option value="' + id + '" ' + (currentValue === id ? 'selected' : '') + '>' + name + '</option>'
                );
            });
        }

        $(document).on('change', '.manager-checkbox', updateMainManagerOptions);

        $(document).on('click', '.assign-manager-btn', function (e) {
            e.preventDefault();
            var userId = $(this).data('user-id');
            var username = $(this).data('username');
            $('#assign_manager_user_id').val(userId);
            $('#assign_manager_username').text(username);
            $.ajax({
                url: getUserUrl(cfg, userId),
                method: 'GET',
                dataType: 'json',
                success: function (data) {
                    if (!data.success) {
                        alert('خطا: ' + data.message);
                        return;
                    }
                    $('.manager-checkbox').prop('checked', false);
                    $('#main_manager_id').empty().append('<option value="">انتخاب کنید...</option>');
                    if (data.user.managers && data.user.managers.length) {
                        data.user.managers.forEach(function (manager) {
                            $('#manager_' + manager.id).prop('checked', true);
                            $('#main_manager_id').append(
                                '<option value="' + manager.id + '" ' +
                                (manager.is_main_manager ? 'selected' : '') + '>' +
                                manager.full_name +
                                (manager.is_main_manager ? ' (مدیر اصلی فعلی)' : '') +
                                '</option>'
                            );
                        });
                    }
                    updateMainManagerOptions();
                    var assignModalElement = document.getElementById('assignManagerModal');
                    if (assignModalElement && bootstrap.Modal) {
                        bootstrap.Modal.getOrCreateInstance(assignModalElement).show();
                    }
                },
                error: function () {
                    alert('خطا در بارگذاری اطلاعات کاربر');
                },
            });
        });

        $('#saveManagersBtn').click(function () {
            var checkedManagers = $('.manager-checkbox:checked');
            if (!checkedManagers.length) {
                alert('لطفاً حداقل یک مدیر انتخاب کنید.');
                return;
            }
            var managerIds = [];
            checkedManagers.each(function () {
                managerIds.push($(this).val());
            });
            var mainManagerId = $('#main_manager_id').val();
            if (!mainManagerId) {
                alert('لطفاً مدیر اصلی را انتخاب کنید.');
                return;
            }
            var formData = new FormData();
            formData.append('user_id', $('#assign_manager_user_id').val());
            formData.append('main_manager_id', mainManagerId);
            formData.append('csrfmiddlewaretoken', csrfToken());
            managerIds.forEach(function (id) {
                formData.append('manager_ids[]', id);
            });
            var $btn = $(this);
            $btn.prop('disabled', true).text('در حال ذخیره...');
            $.ajax({
                url: ASSIGN_MANAGERS_URL,
                method: 'POST',
                data: formData,
                processData: false,
                contentType: false,
                success: function (data) {
                    if (data.success) {
                        var assignModal = bootstrap.Modal.getInstance(document.getElementById('assignManagerModal'));
                        if (assignModal) {
                            assignModal.hide();
                        }
                        $('.col-12').prepend(
                            '<div class="alert alert-success alert-dismissible fade show" role="alert">' +
                            '<i class="fas fa-check-circle me-2"></i>' + data.message +
                            '<button type="button" class="btn-close" data-bs-dismiss="alert"></button></div>'
                        );
                        setTimeout(function () {
                            location.reload();
                        }, 2000);
                    } else {
                        alert('خطا: ' + data.message);
                        $btn.prop('disabled', false).text('ذخیره مدیران');
                    }
                },
                error: function (xhr) {
                    var errorMessage = 'خطا در ارتباط با سرور';
                    if (xhr.responseJSON && xhr.responseJSON.message) {
                        errorMessage = xhr.responseJSON.message;
                    }
                    alert('خطا: ' + errorMessage);
                    $btn.prop('disabled', false).text('ذخیره مدیران');
                },
            });
        });
    });
})();
