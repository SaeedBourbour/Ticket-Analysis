/**
 * Tagging System workspace for Ticket Analysis New (Actions & Logs / Workflow).
 * Supports multiple tags per ticket; admin users also get Manage tags / edit.
 */
(function (global, $) {
    'use strict';

    if (!$) return;

    var cfg = global.TAN_TAGGING_CFG || {};
    var urls = cfg.urls || {};
    var tagOptionsData = { majors: [], cascade_map: {}, tag_comments: [], work_groups: [] };
    var tagAdminSelectedMajorId = null;
    var tagAdminEditingMajorId = null;
    var tagAdminEditingMinorId = null;
    var tagUsedSingleMajorIds = {};
    var tagUsedSingleMinorByMajor = {};
    var bound = false;
    var actionContext = '';

    function csrfToken() {
        return ($('input[name="csrfmiddlewaretoken"]').val() || '').trim();
    }

    function contextParams(extra) {
        var params = extra || {};
        if (actionContext) params.context = actionContext;
        return params;
    }

    function escapeHtml(text) {
        return String(text == null ? '' : text)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;');
    }

    function toast(msg, kind) {
        if (typeof global.tagToast === 'function') {
            global.tagToast(msg, kind || 'info');
        } else if (typeof global.toast === 'function' && global.toast !== toast) {
            global.toast(msg, kind || 'info');
        } else {
            var host = document.getElementById('tanTagPopupHost');
            if (host) {
                host.innerHTML = '<div class="tan-tag-popup tan-tag-popup--info" role="status"><span></span></div>';
                host.querySelector('span').textContent = String(msg || '');
                setTimeout(function () { host.innerHTML = ''; }, 500);
            } else {
                alert(msg);
            }
        }
    }

    function tagModeLabel(mode) {
        return (mode === 'multiple') ? 'Multiple' : 'Single';
    }

    function tagModeBadge(mode) {
        var cls = (mode === 'multiple') ? 'bg-info text-dark' : 'bg-secondary';
        return '<span class="badge ' + cls + '">' + tagModeLabel(mode || 'single') + '</span>';
    }

    function tagModeSelectHtml(value, className, dataId) {
        var v = value || 'single';
        return '<select class="form-select form-select-sm ' + className + '" data-id="' + dataId + '">' +
            '<option value="single"' + (v !== 'multiple' ? ' selected' : '') + '>Single</option>' +
            '<option value="multiple"' + (v === 'multiple' ? ' selected' : '') + '>Multiple</option>' +
            '</select>';
    }

    function getTagOptionsData() {
        return tagOptionsData;
    }

    function setTagOptionsData(data) {
        tagOptionsData = data || { majors: [], cascade_map: {}, tag_comments: [], work_groups: [] };
    }

    function getTagWorkGroups() {
        return (getTagOptionsData().work_groups || []);
    }

    function getTagUsedSingleMajorIds() {
        return tagUsedSingleMajorIds || {};
    }

    function getTagUsedSingleMinorByMajor() {
        return tagUsedSingleMinorByMajor || {};
    }

    function renderWorkGroupMultiSelect($el, selectedIds, disabled) {
        var groups = getTagWorkGroups();
        var selected = (selectedIds || []).map(String);
        $el.empty();
        groups.forEach(function (wg) {
            var $opt = $('<option></option>').val(String(wg.id)).text(wg.name);
            if (selected.indexOf(String(wg.id)) >= 0) $opt.prop('selected', true);
            $el.append($opt);
        });
        $el.prop('disabled', !!disabled || !groups.length);
        if (!groups.length) {
            $el.append('<option value="">No work groups</option>');
        }
    }

    function workGroupLabelsHtml(workGroups) {
        if (!workGroups || !workGroups.length) {
            return '<span class="text-muted">All users</span>';
        }
        return workGroups.map(function (wg) {
            return '<span class="badge bg-light text-dark border">' + escapeHtml(wg.name) + '</span>';
        }).join(' ');
    }

    function selectedWorkGroupIdsFromSelect($el) {
        return ($el.val() || []).map(String);
    }

    function formatTagScore(score) {
        if (score === null || score === undefined || score === '') return '—';
        var n = Number(score);
        if (isNaN(n)) return '—';
        return String(n);
    }

    function formatActivityDate(iso) {
        if (!iso) return '—';
        var d = new Date(iso);
        if (isNaN(d.getTime())) return iso;
        return d.toLocaleString();
    }

    function setTagUsedMajorIdsFromRows(rows) {
        tagUsedSingleMajorIds = {};
        tagUsedSingleMinorByMajor = {};
        var data = getTagOptionsData();
        (rows || []).forEach(function (row) {
            if (row.major_option_id == null) return;
            var major = (data.majors || []).find(function (m) {
                return String(m.id) === String(row.major_option_id);
            });
            if (!major) return;
            if ((major.selection_mode || 'single') === 'single') {
                tagUsedSingleMajorIds[String(row.major_option_id)] = row.minor_tag || true;
            }
            var minor = (major.minors || []).find(function (mn) {
                return String(mn.id) === String(row.minor_option_id);
            });
            if (minor && (minor.selection_mode || 'single') === 'single') {
                var majorKey = String(row.major_option_id);
                if (!tagUsedSingleMinorByMajor[majorKey]) tagUsedSingleMinorByMajor[majorKey] = {};
                tagUsedSingleMinorByMajor[majorKey][String(row.minor_option_id)] = true;
            }
        });
    }

    function rebuildTagMinorSelect(majorId, savedMinorId) {
        var $minor = $('#taTagMinor');
        var data = getTagOptionsData();
        var major = (data.majors || []).find(function (m) { return String(m.id) === String(majorId); });
        $minor.empty();
        if (!major) {
            $minor.prop('disabled', true).append('<option value="">Select major tag first…</option>');
            return;
        }
        var usedMinors = getTagUsedSingleMinorByMajor()[String(majorId)] || {};
        $minor.prop('disabled', false).append('<option value="">Select minor tag…</option>');
        (major.minors || []).forEach(function (m) {
            var isSingle = (m.selection_mode || 'single') === 'single';
            var used = isSingle && usedMinors[String(m.id)];
            var label = m.name + (used ? ' (already tagged)' : '');
            var $opt = $('<option></option>').val(String(m.id)).text(label);
            $opt.attr('data-selection-mode', m.selection_mode || 'single');
            if (used) $opt.prop('disabled', true);
            $minor.append($opt);
        });
        if (savedMinorId) $minor.val(String(savedMinorId));
    }

    function refreshTagMajorSelect() {
        var data = getTagOptionsData();
        var $major = $('#taTagMajor');
        var saved = $major.val();
        var usedSingle = getTagUsedSingleMajorIds();
        $major.empty().append('<option value="">Select major tag…</option>');
        (data.majors || []).forEach(function (m) {
            var isSingle = (m.selection_mode || 'single') === 'single';
            var usedLabel = isSingle && usedSingle[String(m.id)];
            var label = m.name + (usedLabel ? ' (already tagged)' : '');
            var $opt = $('<option></option>').val(String(m.id)).text(label);
            $opt.attr('data-selection-mode', m.selection_mode || 'single');
            if (usedLabel) $opt.prop('disabled', true);
            $major.append($opt);
        });
        if (saved && !usedSingle[String(saved)]) {
            $major.val(saved);
        } else if (saved && usedSingle[String(saved)]) {
            $major.val('');
        }
        rebuildTagMinorSelect($major.val());
    }

    function renderTagTable(rows) {
        var $body = $('#taTagTableBody');
        setTagUsedMajorIdsFromRows(rows);
        refreshTagMajorSelect();
        $('#taTagTableCount').text(String((rows || []).length));
        var emptyColspan = cfg.isAdmin ? 10 : 9;
        if (!rows || !rows.length) {
            $body.html(
                '<tr class="ta-tag-empty-row"><td colspan="' + emptyColspan + '" class="text-center text-muted py-4">' +
                '<i class="fas fa-tags d-block mb-2 opacity-50"></i>No tags for this ticket yet.</td></tr>'
            );
            $body.data('tagRows', []);
            return;
        }
        var html = [];
        rows.forEach(function (row) {
            var comment = row.comment || '';
            var actionCell = '';
            if (cfg.isAdmin) {
                actionCell =
                    '<td class="text-end">' +
                    '<button type="button" class="btn btn-outline-primary btn-sm ta-tag-row-edit" ' +
                    'data-tag-id="' + escapeHtml(String(row.tag_id)) + '" title="Edit">' +
                    '<i class="fas fa-edit"></i></button></td>';
            }
            html.push(
                '<tr>' +
                '<td><span class="ta-tag-id-badge">' + escapeHtml(String(row.tag_id)) + '</span></td>' +
                '<td><span class="ta-tag-identify-badge">' + escapeHtml(row.tag_identify) + '</span></td>' +
                '<td dir="ltr">' + escapeHtml(row.ticket_id || '—') + '</td>' +
                '<td><span class="ta-tag-major-pill">' + escapeHtml(row.major_tag) + '</span></td>' +
                '<td><span class="ta-tag-minor-pill">' + escapeHtml(row.minor_tag) + '</span></td>' +
                '<td class="text-end ta-tag-score-cell">' + escapeHtml(formatTagScore(row.score)) + '</td>' +
                '<td class="ta-tag-comment-cell" title="' + escapeHtml(comment) + '">' +
                escapeHtml(comment || '—') + '</td>' +
                '<td class="d-none d-md-table-cell small text-muted">' + escapeHtml(formatActivityDate(row.created_at)) + '</td>' +
                '<td class="d-none d-lg-table-cell small">' + escapeHtml(row.created_by || '—') + '</td>' +
                actionCell +
                '</tr>'
            );
        });
        $body.html(html.join(''));
        $body.data('tagRows', rows);
    }

    function loadTagTable() {
        var ticketId = ($('#taTagTicketId').val() || '').trim();
        if (!ticketId) {
            setTagUsedMajorIdsFromRows([]);
            refreshTagMajorSelect();
            renderTagTable([]);
            return $.Deferred().resolve().promise();
        }
        return $.get(urls.tagList, contextParams({ ticket_id: ticketId })).done(function (res) {
            if (res && res.success) renderTagTable(res.tags || []);
        });
    }

    function loadTagOptions() {
        return $.get(urls.tagOptions).done(function (res) {
            if (res && res.success) {
                setTagOptionsData(res);
                refreshTagMajorSelect();
            }
        });
    }

    function renderTagAdminLists() {
        var data = getTagOptionsData();
        var $majorList = $('#taTagMajorAdminList');
        $majorList.empty();
        var tableLayout = $majorList.is('tbody');
        (data.majors || []).forEach(function (m, index) {
            var active = String(tagAdminSelectedMajorId) === String(m.id) ? ' is-active' : '';
            var editing = tagAdminEditingMajorId && String(tagAdminEditingMajorId) === String(m.id);
            var nameCell = editing
                ? '<input type="text" class="form-control form-control-sm ta-tag-major-edit-input" value="' +
                  escapeHtml(m.name) + '" data-id="' + m.id + '">'
                : '<span>' + escapeHtml(m.name) + '</span>';
            var modeCell = editing
                ? tagModeSelectHtml(m.selection_mode, 'ta-tag-major-edit-mode', m.id)
                : tagModeBadge(m.selection_mode);
            var editBtn = editing
                ? '<button type="button" class="btn btn-outline-success btn-sm ta-tag-major-save" data-id="' + m.id + '" title="Save"><i class="fas fa-check"></i></button>'
                : '<button type="button" class="btn btn-outline-secondary btn-sm ta-tag-major-edit" data-id="' + m.id + '" title="Edit"><i class="fas fa-edit"></i></button>';
            if (tableLayout) {
                $majorList.append('<tr class="' + active + '" data-major-id="' + m.id + '">' +
                    '<td>' + (index + 1) + '</td><td><button type="button" class="btn btn-link ta-tag-major-pick"' +
                    (editing ? ' hidden' : '') + '>' + escapeHtml(m.name) + '</button>' + (editing ? nameCell : '') +
                    '</td><td>' + (editing ? modeCell : tagModeSelectHtml(m.selection_mode, 'ta-tag-major-quick-mode', m.id)) +
                    '</td><td><span class="btn-group btn-group-sm">' + editBtn +
                    '<button type="button" class="btn btn-outline-danger btn-sm ta-tag-major-del" data-id="' + m.id +
                    '" title="Delete"><i class="fas fa-trash-alt"></i></button></span></td></tr>');
                return;
            }
            $majorList.append(
                '<li class="list-group-item' + active + '" data-major-id="' + m.id + '">' +
                '<div class="d-flex flex-column flex-grow-1 gap-1">' + nameCell + modeCell + '</div>' +
                '<span class="btn-group btn-group-sm">' + editBtn +
                '<button type="button" class="btn btn-outline-danger btn-sm ta-tag-major-del" data-id="' + m.id + '" title="Delete"><i class="fas fa-trash-alt"></i></button>' +
                '</span></li>'
            );
        });
        var $minorList = $('#taTagMinorAdminList');
        $minorList.empty();
        var major = (data.majors || []).find(function (m) {
            return String(m.id) === String(tagAdminSelectedMajorId);
        });
        if (!major) {
            $('#taTagMinorAdminFor').text('');
            $('#taTagMinorNewName, #taTagMinorNewScore, #taTagMinorNewMode, #taTagMinorAddBtn').prop('disabled', true);
            renderWorkGroupMultiSelect($('#taTagMinorNewWorkGroups'), [], true);
            $minorList.append('<tr><td colspan="' + (tableLayout ? 6 : 5) + '" class="text-muted small ta-tag-minor-empty">Select a major tag to manage minors.</td></tr>');
            return;
        }
        $('#taTagMinorAdminFor').text('for “' + escapeHtml(major.name) + '”');
        $('#taTagMinorNewName, #taTagMinorNewScore, #taTagMinorNewMode, #taTagMinorAddBtn').prop('disabled', false);
        renderWorkGroupMultiSelect($('#taTagMinorNewWorkGroups'), [], false);
        (major.minors || []).forEach(function (m, index) {
            var editing = tagAdminEditingMinorId && String(tagAdminEditingMinorId) === String(m.id);
            var nameCell = editing
                ? '<input type="text" class="form-control form-control-sm ta-tag-minor-edit-name" value="' +
                  escapeHtml(m.name) + '" data-id="' + m.id + '">'
                : escapeHtml(m.name);
            var scoreCell = editing
                ? '<input type="number" class="form-control form-control-sm ta-tag-minor-edit-score" step="any" value="' +
                  escapeHtml(m.default_score != null ? String(m.default_score) : '') + '" data-id="' + m.id + '" dir="ltr">'
                : escapeHtml(formatTagScore(m.default_score));
            var modeCell = editing
                ? tagModeSelectHtml(m.selection_mode, 'ta-tag-minor-edit-mode', m.id)
                : tagModeBadge(m.selection_mode);
            var wgCell;
            if (editing) {
                wgCell = '<select class="form-select form-select-sm ta-tag-wg-select ta-tag-minor-edit-wg" multiple size="2" data-id="' + m.id + '"></select>';
            } else {
                wgCell = '<div class="ta-tag-wg-labels">' + workGroupLabelsHtml(m.work_groups) + '</div>';
            }
            var editBtn = editing
                ? '<button type="button" class="btn btn-outline-success btn-sm ta-tag-minor-save" data-id="' + m.id + '" title="Save"><i class="fas fa-check"></i></button>'
                : '<button type="button" class="btn btn-outline-secondary btn-sm ta-tag-minor-edit" data-id="' + m.id + '" title="Edit"><i class="fas fa-edit"></i></button>';
            $minorList.append(
                '<tr data-minor-id="' + m.id + '">' +
                (tableLayout ? '<td>' + (index + 1) + '</td>' : '') +
                '<td>' + nameCell + '</td>' +
                '<td class="text-end">' + scoreCell + '</td>' +
                '<td>' + modeCell + '</td>' +
                '<td>' + wgCell + '</td>' +
                '<td class="text-end text-nowrap">' + editBtn +
                ' <button type="button" class="btn btn-outline-danger btn-sm ta-tag-minor-del" data-id="' + m.id + '" title="Delete"><i class="fas fa-trash-alt"></i></button>' +
                '</td></tr>'
            );
            if (editing) {
                renderWorkGroupMultiSelect(
                    $minorList.find('.ta-tag-minor-edit-wg[data-id="' + m.id + '"]'),
                    m.work_group_ids || [],
                    false
                );
            }
        });
    }

    function openTagEditModal(tagId) {
        var rows = $('#taTagTableBody').data('tagRows') || [];
        var row = rows.find(function (r) { return String(r.tag_id) === String(tagId); });
        if (!row) return;
        var data = getTagOptionsData();
        var major = (data.majors || []).find(function (m) {
            return String(m.id) === String(row.major_option_id);
        });
        $('#taTagEditId').val(row.tag_id);
        $('#taTagEditMajorOptionId').val(row.major_option_id);
        $('#taTagEditIdentify').val(row.tag_identify || '');
        $('#taTagEditMajor').val(row.major_tag || '');
        var $minor = $('#taTagEditMinor').empty();
        (major && major.minors ? major.minors : []).forEach(function (m) {
            $minor.append($('<option></option>').val(String(m.id)).text(m.name));
        });
        $minor.val(String(row.minor_option_id || ''));
        $('#taTagEditComment').val(row.comment || '');
        if (typeof bootstrap !== 'undefined') {
            bootstrap.Modal.getOrCreateInstance(document.getElementById('taTagEditModal')).show();
        }
    }

    function submitTagTicket() {
        var ticketId = ($('#taTagTicketId').val() || '').trim();
        var majorId = ($('#taTagMajor').val() || '').trim();
        var minorId = ($('#taTagMinor').val() || '').trim();
        if (!ticketId) {
            toast('Ticket ID is required.', 'error');
            return;
        }
        if (!majorId || !minorId) {
            toast('Select both Major Tag and Minor Tag.', 'error');
            return;
        }
        var data = getTagOptionsData();
        var majorOpt = (data.majors || []).find(function (m) { return String(m.id) === String(majorId); });
        if (majorOpt && (majorOpt.selection_mode || 'single') === 'single' && getTagUsedSingleMajorIds()[String(majorId)]) {
            toast('This major tag is single-select and already used for this ticket.', 'error');
            return;
        }
        var usedMinors = getTagUsedSingleMinorByMajor()[String(majorId)] || {};
        var minorOpt = majorOpt && (majorOpt.minors || []).find(function (m) { return String(m.id) === String(minorId); });
        if (minorOpt && (minorOpt.selection_mode || 'single') === 'single' && usedMinors[String(minorId)]) {
            toast('This minor tag is single-select and already used for this major on this ticket.', 'error');
            return;
        }
        var $btn = $('#taBtnSubmitTag').prop('disabled', true);
        var payload = {
            csrfmiddlewaretoken: csrfToken(),
            ticket_id: ticketId,
            major_option_id: majorId,
            minor_option_id: minorId,
            comment: ($('#taTagComment').val() || '').trim()
        };
        if (actionContext) payload.context = actionContext;
        $.post(urls.tagCreate, payload).done(function (res) {
            if (!res || !res.success) {
                toast((res && res.message) || 'Submit failed.', 'error');
                return;
            }
            var tag = res.tag || {};
            $('#taTagDisplayId').val(tag.tag_id || '');
            $('#taTagDisplayIdentify').val(tag.tag_identify || '');
            $('#taTagSubmitHint').text('Saved — add another tag below if needed (' + (tag.tag_identify || '') + ')');
            $('#taTagMajor').val('');
            $('#taTagMinor').val('');
            $('#taTagComment').val('');
            rebuildTagMinorSelect('');
            toast(res.message || 'Tag saved.', 'success');
            loadTagTable();
            if (typeof global.onTanTagSaved === 'function') {
                try { global.onTanTagSaved(ticketId, tag); } catch (e) { /* ignore */ }
            }
            setTimeout(function () {
                $('#taTagDisplayId, #taTagDisplayIdentify').val('');
            }, 4000);
        }).fail(function (xhr) {
            toast((xhr.responseJSON && xhr.responseJSON.message) || 'Submit failed.', 'error');
        }).always(function () { $btn.prop('disabled', false); });
    }

    function bindEvents() {
        if (bound) return;
        bound = true;

        $('#taTagMajor').on('change.tanTagWs', function () {
            rebuildTagMinorSelect($(this).val());
        });
        $('#taTagTicketId').on('blur.tanTagWs', function () { loadTagTable(); });
        $('#taBtnSubmitTag').on('click.tanTagWs', submitTagTicket);

        if (!cfg.isAdmin) return;

        $('#taBtnManageTagOptions').on('click.tanTagWs', function () {
            tagAdminSelectedMajorId = null;
            tagAdminEditingMajorId = null;
            tagAdminEditingMinorId = null;
            renderTagAdminLists();
            if (typeof bootstrap !== 'undefined') {
                bootstrap.Modal.getOrCreateInstance(document.getElementById('taTagOptionsModal')).show();
            }
        });
        $('#taTagMajorAddBtn').on('click.tanTagWs', function () {
            var name = ($('#taTagMajorNewName').val() || '').trim();
            if (!name) return;
            $.post(urls.majorSave, {
                csrfmiddlewaretoken: csrfToken(),
                name: name,
                selection_mode: ($('#taTagMajorNewMode').val() || 'single')
            }).done(function (res) {
                if (res.success) {
                    setTagOptionsData(res.options);
                    refreshTagMajorSelect();
                    renderTagAdminLists();
                    $('#taTagMajorNewName').val('');
                    toast('Major tag added.', 'success');
                } else toast(res.message || 'Failed.', 'error');
            });
        });
        $('#taTagMajorAdminList').on('click.tanTagWs', '[data-major-id]', function (e) {
            if ($(e.target).closest('.ta-tag-major-del, .ta-tag-major-edit, .ta-tag-major-save, .ta-tag-major-edit-input, .ta-tag-major-edit-mode, .ta-tag-major-quick-mode').length) return;
            tagAdminSelectedMajorId = $(this).data('majorId');
            tagAdminEditingMinorId = null;
            renderTagAdminLists();
        });
        $('#taTagMajorAdminList').on('click.tanTagWs', '.ta-tag-major-edit', function (e) {
            e.stopPropagation();
            tagAdminEditingMajorId = $(this).data('id');
            renderTagAdminLists();
        });
        $('#taTagMajorAdminList').on('click.tanTagWs', '.ta-tag-major-save', function (e) {
            e.stopPropagation();
            var id = $(this).data('id');
            var $li = $(this).closest('[data-major-id]');
            $.post(urls.majorSave, {
                csrfmiddlewaretoken: csrfToken(),
                option_id: id,
                name: ($li.find('.ta-tag-major-edit-input').val() || '').trim(),
                selection_mode: $li.find('.ta-tag-major-edit-mode').val() || 'single'
            }).done(function (res) {
                if (res.success) {
                    tagAdminEditingMajorId = null;
                    setTagOptionsData(res.options);
                    refreshTagMajorSelect();
                    renderTagAdminLists();
                    toast('Major tag updated.', 'success');
                } else toast(res.message || 'Failed.', 'error');
            });
        });
        $('#taTagMajorAdminList').on('change.tanTagWs', '.ta-tag-major-quick-mode', function () {
            var $mode = $(this);
            var id = $mode.data('id');
            var major = (getTagOptionsData().majors || []).find(function (item) {
                return String(item.id) === String(id);
            });
            if (!major) return;
            $mode.prop('disabled', true);
            $.post(urls.majorSave, {
                csrfmiddlewaretoken: csrfToken(),
                option_id: id,
                name: major.name,
                selection_mode: $mode.val()
            }).done(function (res) {
                if (res.success) {
                    setTagOptionsData(res.options);
                    refreshTagMajorSelect();
                    renderTagAdminLists();
                } else toast(res.message || 'Failed.', 'error');
            }).fail(function () {
                toast('Could not update tag selection.', 'error');
            }).always(function () {
                $mode.val(major.selection_mode).prop('disabled', false);
            });
        });
        $('#taTagMajorAdminList').on('click.tanTagWs', '.ta-tag-major-del', function (e) {
            e.stopPropagation();
            var id = $(this).data('id');
            $.post(urls.majorDelete, {
                csrfmiddlewaretoken: csrfToken(),
                option_id: id
            }).done(function (res) {
                if (res.success) {
                    setTagOptionsData(res.options);
                    if (String(tagAdminSelectedMajorId) === String(id)) tagAdminSelectedMajorId = null;
                    refreshTagMajorSelect();
                    renderTagAdminLists();
                    toast('Major tag removed.', 'success');
                } else toast(res.message || 'Failed.', 'error');
            });
        });
        $('#taTagMinorAddBtn').on('click.tanTagWs', function () {
            var name = ($('#taTagMinorNewName').val() || '').trim();
            if (!name || !tagAdminSelectedMajorId) return;
            $.post(urls.minorSave, {
                csrfmiddlewaretoken: csrfToken(),
                major_id: tagAdminSelectedMajorId,
                name: name,
                default_score: ($('#taTagMinorNewScore').val() || '').trim(),
                selection_mode: ($('#taTagMinorNewMode').val() || 'single'),
                work_group_ids: selectedWorkGroupIdsFromSelect($('#taTagMinorNewWorkGroups')).join(',')
            }).done(function (res) {
                if (res.success) {
                    setTagOptionsData(res.options);
                    refreshTagMajorSelect();
                    renderTagAdminLists();
                    $('#taTagMinorNewName, #taTagMinorNewScore').val('');
                    $('#taTagMinorNewWorkGroups').val([]);
                    toast('Minor tag added.', 'success');
                } else toast(res.message || 'Failed.', 'error');
            });
        });
        $('#taTagMinorAdminList').on('click.tanTagWs', '.ta-tag-minor-edit', function () {
            tagAdminEditingMinorId = $(this).data('id');
            renderTagAdminLists();
        });
        $('#taTagMinorAdminList').on('click.tanTagWs', '.ta-tag-minor-save', function () {
            var id = $(this).data('id');
            var $row = $(this).closest('tr');
            $.post(urls.minorSave, {
                csrfmiddlewaretoken: csrfToken(),
                option_id: id,
                major_id: tagAdminSelectedMajorId,
                name: ($row.find('.ta-tag-minor-edit-name').val() || '').trim(),
                default_score: ($row.find('.ta-tag-minor-edit-score').val() || '').trim(),
                selection_mode: ($row.find('.ta-tag-minor-edit-mode').val() || 'single'),
                work_group_ids: selectedWorkGroupIdsFromSelect($row.find('.ta-tag-minor-edit-wg')).join(',')
            }).done(function (res) {
                if (res.success) {
                    tagAdminEditingMinorId = null;
                    setTagOptionsData(res.options);
                    refreshTagMajorSelect();
                    renderTagAdminLists();
                    toast('Minor tag updated.', 'success');
                } else toast(res.message || 'Failed.', 'error');
            });
        });
        $('#taTagMinorAdminList').on('click.tanTagWs', '.ta-tag-minor-del', function () {
            var id = $(this).data('id');
            $.post(urls.minorDelete, {
                csrfmiddlewaretoken: csrfToken(),
                option_id: id
            }).done(function (res) {
                if (res.success) {
                    setTagOptionsData(res.options);
                    refreshTagMajorSelect();
                    renderTagAdminLists();
                    toast('Minor tag removed.', 'success');
                } else toast(res.message || 'Failed.', 'error');
            });
        });
        $('#taTagTableBody').on('click.tanTagWs', '.ta-tag-row-edit', function () {
            openTagEditModal($(this).data('tagId'));
        });
        $('#taTagEditSaveBtn').on('click.tanTagWs', function () {
            var tagId = ($('#taTagEditId').val() || '').trim();
            if (!tagId) return;
            var $btn = $(this).prop('disabled', true);
            $.post(urls.tagUpdate, {
                csrfmiddlewaretoken: csrfToken(),
                tag_id: tagId,
                minor_option_id: ($('#taTagEditMinor').val() || '').trim(),
                comment: ($('#taTagEditComment').val() || '').trim()
            }).done(function (res) {
                if (!res.success) {
                    toast(res.message || 'Update failed.', 'error');
                    return;
                }
                if (typeof bootstrap !== 'undefined') {
                    bootstrap.Modal.getInstance(document.getElementById('taTagEditModal')).hide();
                }
                toast(res.message || 'Tag updated.', 'success');
                loadTagTable();
            }).fail(function (xhr) {
                toast((xhr.responseJSON && xhr.responseJSON.message) || 'Update failed.', 'error');
            }).always(function () { $btn.prop('disabled', false); });
        });
    }

    function mountWorkspace() {
        var $ws = $('#taTaggingWorkspace');
        var $mount = $('#tanTagWorkspaceMount');
        var $storage = $('#tanTagWorkspaceStorage');
        if ($ws.length && $mount.length && !$ws.parent().is($mount)) {
            $mount.append($ws);
        }
        if ($storage.length && !$storage.find('#taTaggingWorkspace').length && $mount.find('#taTaggingWorkspace').length) {
            /* workspace already mounted */
        }
    }

    function open(tickets, opts) {
        tickets = tickets || [];
        opts = opts || {};
        actionContext = (opts.context || '').trim().toLowerCase();
        if (!tickets.length) {
            toast('Select at least one ticket.', 'error');
            return;
        }
        mountWorkspace();
        bindEvents();
        var ticket = tickets[0];
        var ticketId = (ticket.ticket_id || '').trim();
        $('#tanTagWorkspaceScope').text(
            tickets.length > 1
                ? 'Ticket: ' + ticketId + ' (' + tickets.length + ' selected — first ticket shown)'
                : 'Ticket: ' + ticketId
        );
        $('#taTagTicketId').val(ticketId).prop('readonly', true);
        $('#taTagDisplayId, #taTagDisplayIdentify').val('');
        $('#taTagMajor').val('');
        $('#taTagMinor').val('');
        $('#taTagComment').val('');
        $('#taTagSubmitHint').text('Add multiple tags without closing this window.');
        $.when(loadTagOptions(), loadTagTable()).always(function () {
            if (typeof bootstrap !== 'undefined') {
                bootstrap.Modal.getOrCreateInstance(document.getElementById('tanTagWorkspaceModal')).show();
            }
        });
    }

    global.TanTaggingWorkspace = { open: open, bindEvents: bindEvents };
}(window, window.jQuery));
