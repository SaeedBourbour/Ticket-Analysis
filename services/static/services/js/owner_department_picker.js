/**
 * Service Owner: Owner Name ComboBox from manage-departments people.
 * Shows path like MCI/Tel/CTIO/ICS and autofills related fields.
 */
(function (window, $) {
    'use strict';
    if (!$ || !$.fn) return;

    function matchOwnerTypeId(roleLabel, roleValue) {
        var $sel = $('#owner_type');
        if (!$sel.length) return '';
        var targets = [
            (roleLabel || '').trim().toLowerCase(),
            (roleValue || '').trim().toLowerCase(),
            roleValue === 'senior_manager' ? 'مدیر ارشد' : '',
            roleValue === 'manager' ? 'مدیر' : '',
            roleValue === 'expert' ? 'کارشناس' : '',
        ].filter(Boolean);
        var found = '';
        $sel.find('option').each(function () {
            var t = ($(this).text() || '').trim().toLowerCase();
            var v = String($(this).val() || '');
            if (!v) return;
            for (var i = 0; i < targets.length; i++) {
                if (t === targets[i] || t.indexOf(targets[i]) !== -1) {
                    found = v;
                    return false;
                }
            }
        });
        return found;
    }

    function ensureHiddenOwnerName() {
        var $hidden = $('#owner_name');
        if ($hidden.length && $hidden.is('input[type="hidden"]')) return $hidden;
        if ($hidden.length && $hidden.is('input')) {
            $hidden.attr({ type: 'hidden', id: 'owner_name', name: 'owner_name' });
            return $hidden;
        }
        var $h = $('<input>', { type: 'hidden', id: 'owner_name', name: 'owner_name', value: '' });
        $('#ownerFormContainer').prepend($h);
        return $h;
    }

    function applyPerson(data) {
        if (!data) return;
        var name = (data.owner_name || '').trim();
        ensureHiddenOwnerName().val(name);
        $('#owner_email').val(data.email || '');
        $('#owner_cell_phone').val(data.cell_phone || '');
        $('#owner_location_address').val(data.location_address || '');
        if (data.department_node_id) {
            var $dept = $('#owner_department');
            if ($dept.find('option[value="' + data.department_node_id + '"]').length === 0) {
                var label = data.path
                    ? ((name || data.text || '') + ' — ' + data.path)
                    : (name || String(data.department_node_id));
                $dept.append($('<option>', { value: data.department_node_id, text: label }));
            }
            $dept.val(String(data.department_node_id)).trigger('change');
        }
        var typeId = matchOwnerTypeId(data.role_label, data.role);
        if (typeId) {
            $('#owner_type').val(typeId).trigger('change');
        }
    }

    function initOwnerNameCombo(peopleUrl) {
        if (!peopleUrl) return;
        var $old = $('#owner_name');
        if (!$old.length) return;

        var $pick = $('#owner_name_pick');
        if (!$pick.length) {
            $pick = $('<select>', {
                id: 'owner_name_pick',
                class: 'form-select',
                'aria-label': 'Owner Name',
            });
            $pick.append($('<option>', { value: '', text: '-- Select from org chart --' }));
            if ($old.is('input')) {
                $old.before($pick);
                $old.attr({ type: 'hidden', id: 'owner_name', name: 'owner_name' });
            } else {
                $old.replaceWith($pick);
                ensureHiddenOwnerName();
            }
        } else {
            ensureHiddenOwnerName();
        }

        if ($.fn.select2) {
            if ($pick.hasClass('select2-hidden-accessible')) {
                try { $pick.select2('destroy'); } catch (e) {}
            }
            $pick.select2({
                theme: 'bootstrap-5',
                width: '100%',
                placeholder: 'Search person — path e.g. MCI/Tel/CTIO/ICS',
                allowClear: true,
                ajax: {
                    url: peopleUrl,
                    dataType: 'json',
                    delay: 200,
                    data: function (params) { return { q: params.term || '' }; },
                    processResults: function (data) {
                        var rows = (data && data.results) || [];
                        return {
                            results: rows.map(function (r) {
                                return {
                                    id: String(r.id),
                                    text: r.text,
                                    raw: r,
                                };
                            }),
                        };
                    },
                    cache: true,
                },
                minimumInputLength: 0,
            });

            $pick.on('select2:select', function (e) {
                var raw = e.params && e.params.data && e.params.data.raw;
                if (raw) applyPerson(raw);
            });
            $pick.on('select2:clear', function () {
                ensureHiddenOwnerName().val('');
            });
        } else {
            $.getJSON(peopleUrl, { q: '' }, function (resp) {
                ((resp && resp.results) || []).forEach(function (r) {
                    $pick.append(
                        $('<option>', {
                            value: String(r.id),
                            text: r.text,
                            'data-json': JSON.stringify(r),
                        })
                    );
                });
            });
            $pick.on('change', function () {
                var raw = $pick.find('option:selected').attr('data-json');
                if (!raw) {
                    ensureHiddenOwnerName().val('');
                    return;
                }
                try { applyPerson(JSON.parse(raw)); } catch (err) {}
            });
        }
    }

    window.initOwnerDepartmentPicker = initOwnerNameCombo;
    window.applyOwnerDepartmentPerson = applyPerson;
})(window, window.jQuery);