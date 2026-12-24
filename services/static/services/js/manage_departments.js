(function () {
    'use strict';

    function readConfig() {
        var el = document.getElementById('manage-departments-config');
        if (!el) return null;
        try { return JSON.parse(el.textContent); } catch (e) { return null; }
    }

    function csrf() {
        var input = document.querySelector('[name=csrfmiddlewaretoken]');
        return input ? input.value : '';
    }

    function onReady(fn) {
        if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', fn);
        else fn();
    }

    function roleColor(role) {
        if (role === 'ceo') return { background: '#7c3aed', border: '#5b21b6', highlight: { background: '#a78bfa', border: '#4c1d95' } };
        if (role === 'deputy') return { background: '#db2777', border: '#9d174d', highlight: { background: '#f472b6', border: '#831843' } };
        if (role === 'senior_manager') return { background: '#f97316', border: '#c2410c', highlight: { background: '#fb923c', border: '#9a3412' } };
        if (role === 'manager') return { background: '#3b82f6', border: '#1d4ed8', highlight: { background: '#60a5fa', border: '#1e40af' } };
        if (role === 'senior_expert') return { background: '#0d9488', border: '#0f766e', highlight: { background: '#2dd4bf', border: '#115e59' } };
        if (role === 'expert') return { background: '#10b981', border: '#047857', highlight: { background: '#34d399', border: '#065f46' } };
        return { background: '#64748b', border: '#334155', highlight: { background: '#94a3b8', border: '#1e293b' } };
    }

    function clusterPalette(index) {
        var palettes = [
            { bg: '#e0f2fe', border: '#0284c7', font: '#0c4a6e' },
            { bg: '#ffedd5', border: '#ea580c', font: '#7c2d12' },
            { bg: '#ede9fe', border: '#7c3aed', font: '#4c1d95' },
            { bg: '#dcfce7', border: '#16a34a', font: '#14532d' },
        ];
        return palettes[index % palettes.length];
    }

    function isExpert(node) {
        return !!(node && node.role === 'expert');
    }

    function countTree(nodes, acc) {
        acc = acc || { total: 0, ceo: 0, deputy: 0, senior: 0, manager: 0, seniorExpert: 0, expert: 0 };
        (nodes || []).forEach(function (n) {
            acc.total += 1;
            if (n.role === 'ceo') acc.ceo += 1;
            else if (n.role === 'deputy') acc.deputy += 1;
            else if (n.role === 'senior_manager') acc.senior += 1;
            else if (n.role === 'manager') acc.manager += 1;
            else if (n.role === 'senior_expert') acc.seniorExpert += 1;
            else if (n.role === 'expert') acc.expert += 1;
            if (n.children && n.children.length) countTree(n.children, acc);
        });
        return acc;
    }

    function collectDescendantIds(node, set) {
        set = set || {};
        (node && node.children || []).forEach(function (ch) {
            set[ch.id] = true;
            collectDescendantIds(ch, set);
        });
        return set;
    }

    function unitOptionLabel(n) {
        var parts = [];
        if (n.code) parts.push('[' + n.code + ']');
        parts.push(n.name || ('#' + n.id));
        if (n.name_en) parts.push('/ ' + n.name_en);
        if (n.role_label) parts.push('(' + n.role_label + ')');
        return parts.join(' ');
    }

    function suggestedChildRole(parentRole) {
        if (parentRole === 'ceo') return 'deputy';
        if (parentRole === 'deputy') return 'senior_manager';
        if (parentRole === 'senior_manager') return 'manager';
        if (parentRole === 'manager') return 'senior_expert';
        if (parentRole === 'senior_expert') return 'expert';
        return 'expert';
    }

    function collectAll(nodes, list) {
        list = list || [];
        (nodes || []).forEach(function (n) {
            list.push(n);
            if (n.children && n.children.length) collectAll(n.children, list);
        });
        return list;
    }

    function findById(nodes, id) {
        for (var i = 0; i < (nodes || []).length; i++) {
            if (nodes[i].id === id) return nodes[i];
            var f = findById(nodes[i].children || [], id);
            if (f) return f;
        }
        return null;
    }

    function pathToNode(roots, targetId) {
        var path = [];
        function walk(nodes, trail) {
            for (var i = 0; i < (nodes || []).length; i++) {
                var n = nodes[i];
                var t = trail.concat([n]);
                if (n.id === targetId) {
                    path = t;
                    return true;
                }
                if (walk(n.children || [], t)) return true;
            }
            return false;
        }
        walk(roots, []);
        return path;
    }

    function nodeTitle(n) {
        var lines = [n.name || ''];
        if (n.name_en) lines.push(n.name_en);
        if (n.role_label) lines.push(n.role_label);
        var person = n.person_full_name || n.manager_display;
        if (person) lines.push(person);
        if (n.person_username) lines.push('@' + n.person_username);
        if (n.person_mobile) lines.push(n.person_mobile);
        if (n.building) lines.push(n.building);
        return lines.filter(Boolean).join('\n');
    }

    function nodeLabel(n, expertLeaf) {
        if (expertLeaf || isExpert(n)) {
            var who = (n.person_full_name || n.manager_display || n.name || '').trim();
            return who;
        }
        var head = [];
        if (n.code) head.push('[' + n.code + ']');
        head.push(n.name || '');
        var lines = [head.join(' ')];
        if (n.name_en) lines.push(n.name_en);
        if (n.role_label) lines.push('(' + n.role_label + ')');
        return lines.join('\n');
    }

    onReady(function () {
        var cfg = readConfig();
        var treeLoading = document.getElementById('treeLoading');
        var treeWrap = document.getElementById('treeWrap');
        var treeEmpty = document.getElementById('treeEmpty');
        var graphEl = document.getElementById('orgGraphContainer');
        var deptStats = document.getElementById('deptStats');
        var crumbEl = document.getElementById('deptBreadcrumb');
        var hintEl = document.getElementById('deptGraphHint');

        function showLoaded() {
            if (treeLoading) treeLoading.style.display = 'none';
            if (treeWrap) treeWrap.style.display = 'block';
        }
        function showError(msg) {
            showLoaded();
            if (graphEl) {
                graphEl.innerHTML = '<div class="alert alert-danger m-3">' + String(msg || 'خطا') + '</div>';
            }
        }

        if (!cfg || !cfg.urls || !cfg.urls.tree) {
            showError('پیکربندی صفحه یافت نشد. Ctrl+F5 بزنید.');
            return;
        }
        if (typeof vis === 'undefined' || !vis.Network || !vis.DataSet) {
            showError('کتابخانه گراف (vis-network) لود نشد.');
            return;
        }

        var treeData = [];
        var focusId = null; // null = root-level drill overview
        var viewMode = 'drill'; // 'drill' | 'full'
        var network = null;
        var nodesDS = null;
        var edgesDS = null;
        var unitTitleNameEl = document.getElementById('deptUnitTitleName');

        var modalEl = document.getElementById('departmentModal');
        var modalTitle = document.getElementById('departmentModalTitle');
        var deptId = document.getElementById('deptId');
        var deptParentId = document.getElementById('deptParentId');
        var deptCode = document.getElementById('deptCode');
        var deptName = document.getElementById('deptName');
        var deptNameEn = document.getElementById('deptNameEn');
        var deptParentWrap = document.getElementById('deptParentWrap');
        var deptParentSelect = document.getElementById('deptParentSelect');
        var deptPersonFullName = document.getElementById('deptPersonFullName');
        var deptPersonUsername = document.getElementById('deptPersonUsername');
        var deptPersonMobile = document.getElementById('deptPersonMobile');
        var deptBuilding = document.getElementById('deptBuilding');
        var deptRole = document.getElementById('deptRole');
        var deptModalAddChild = document.getElementById('deptModalAddChild');
        var deptModalDelete = document.getElementById('deptModalDelete');
        var deptModalDeleteHeader = document.getElementById('deptModalDeleteHeader');
        var deptDeletePanel = document.getElementById('deptDeletePanel');

        var DEFAULT_ROLES = [
            { value: 'ceo', label: 'مدیریت عامل' },
            { value: 'deputy', label: 'معاونت' },
            { value: 'senior_manager', label: 'مدیریت ارشد' },
            { value: 'manager', label: 'مدیریت' },
            { value: 'senior_expert', label: 'کارشناس ارشد' },
            { value: 'expert', label: 'کارشناس' },
        ];

        function fillRoleSelect() {
            if (!deptRole) return;
            var roles = (cfg && cfg.roles && cfg.roles.length) ? cfg.roles : DEFAULT_ROLES;
            // Keep server-rendered options if already complete; otherwise rebuild.
            var existing = deptRole.querySelectorAll('option[value]:not([value=""])');
            if (existing.length >= DEFAULT_ROLES.length) return;
            var html = '<option value="">— انتخاب سمت —</option>';
            roles.forEach(function (r) {
                html += '<option value="' + r.value + '">' + r.label + '</option>';
            });
            deptRole.innerHTML = html;
        }
        fillRoleSelect();

        function clearForm() {
            if (deptId) deptId.value = '';
            if (deptParentId) deptParentId.value = '';
            if (deptCode) deptCode.value = '';
            if (deptName) deptName.value = '';
            if (deptNameEn) deptNameEn.value = '';
            if (deptPersonFullName) deptPersonFullName.value = '';
            if (deptPersonUsername) deptPersonUsername.value = '';
            if (deptPersonMobile) deptPersonMobile.value = '';
            if (deptBuilding) deptBuilding.value = '';
            if (deptRole) deptRole.value = '';
            if (deptModalAddChild) {
                deptModalAddChild.style.display = 'none';
                deptModalAddChild.onclick = null;
            }
            setDeleteControlsVisible(false);
            if (deptModalDelete) {
                deptModalDelete.onclick = null;
                deptModalDelete.disabled = false;
            }
            if (deptModalDeleteHeader) {
                deptModalDeleteHeader.onclick = null;
                deptModalDeleteHeader.disabled = false;
            }
        }

        function setDeleteControlsVisible(show) {
            if (deptDeletePanel) {
                if (show) {
                    deptDeletePanel.hidden = false;
                    deptDeletePanel.removeAttribute('hidden');
                    deptDeletePanel.style.setProperty('display', 'flex', 'important');
                    deptDeletePanel.classList.add('is-visible');
                } else {
                    deptDeletePanel.hidden = true;
                    deptDeletePanel.setAttribute('hidden', 'hidden');
                    deptDeletePanel.style.setProperty('display', 'none', 'important');
                    deptDeletePanel.classList.remove('is-visible');
                }
            }
            if (deptModalDeleteHeader) {
                if (show) {
                    deptModalDeleteHeader.style.setProperty('display', 'inline-flex', 'important');
                    deptModalDeleteHeader.removeAttribute('hidden');
                } else {
                    deptModalDeleteHeader.style.setProperty('display', 'none', 'important');
                }
            }
        }

        function showEditAction(btn, show) {
            if (!btn) return;
            btn.style.display = show ? 'inline-flex' : 'none';
            if (show) btn.removeAttribute('hidden');
        }

        function bindDeleteHandlers(node) {
            var handler = function () { deleteNode(node); };
            if (deptModalDelete) deptModalDelete.onclick = handler;
            if (deptModalDeleteHeader) deptModalDeleteHeader.onclick = handler;
        }

        function fillFormFromNode(node) {
            if (deptCode) deptCode.value = (node && node.code) || '';
            if (deptName) deptName.value = (node && node.name) || '';
            if (deptNameEn) deptNameEn.value = (node && node.name_en) || '';
            if (deptPersonFullName) deptPersonFullName.value = (node && (node.person_full_name || node.manager_display)) || '';
            if (deptPersonUsername) deptPersonUsername.value = (node && node.person_username) || '';
            if (deptPersonMobile) deptPersonMobile.value = (node && node.person_mobile) || '';
            if (deptBuilding) deptBuilding.value = (node && node.building) || '';
            if (deptRole) deptRole.value = (node && node.role) || '';
        }

        function destroyParentSelect2() {
            if (!deptParentSelect || typeof jQuery === 'undefined' || !jQuery.fn || !jQuery.fn.select2) return;
            var $el = jQuery(deptParentSelect);
            if ($el.hasClass('select2-hidden-accessible')) {
                try { $el.select2('destroy'); } catch (e) { /* ignore */ }
            }
        }

        function initParentSelect2() {
            if (!deptParentSelect || typeof jQuery === 'undefined' || !jQuery.fn || !jQuery.fn.select2) return;
            var $el = jQuery(deptParentSelect);
            destroyParentSelect2();
            $el.select2({
                theme: 'bootstrap-5',
                width: '100%',
                dir: 'rtl',
                placeholder: 'جستجوی واحد بالاسری…',
                allowClear: true,
                dropdownParent: jQuery(modalEl || document.body),
                language: {
                    noResults: function () { return 'موردی یافت نشد'; },
                    searching: function () { return 'در حال جستجو…'; },
                },
            });
        }

        function fillParentSelect(excludeId) {
            if (!deptParentSelect) return;
            var blocked = {};
            if (excludeId != null) {
                blocked[excludeId] = true;
                var exNode = findById(treeData, excludeId);
                if (exNode) collectDescendantIds(exNode, blocked);
            }
            var all = collectAll(treeData);
            var opts = '<option value="">— بدون بالاسری (ریشه / کلاستر جدید) —</option>';
            all.forEach(function (n) {
                if (blocked[n.id]) return;
                var pathFa = pathToNode(treeData, n.id).map(function (p) { return p.name; }).join(' › ');
                var pathEn = pathToNode(treeData, n.id).map(function (p) {
                    return (p.name_en || p.name || '');
                }).join(' / ');
                var label = (pathFa || unitOptionLabel(n)) +
                    (n.role_label ? ' — ' + n.role_label : '');
                // Include English path in option text so Select2 search matches both FA/EN
                var searchHint = pathEn && pathEn !== pathFa ? (' | ' + pathEn) : '';
                opts += '<option value="' + n.id + '" data-search="' +
                    String(pathFa + ' ' + pathEn + ' ' + (n.role_label || '')).replace(/"/g, '&quot;') + '">' +
                    label + searchHint +
                    '</option>';
            });
            destroyParentSelect2();
            deptParentSelect.innerHTML = opts;
        }

        function showParentPicker(selectedParentId, excludeId) {
            if (deptParentWrap) deptParentWrap.style.display = 'block';
            fillParentSelect(excludeId);
            if (deptParentSelect) {
                deptParentSelect.value = selectedParentId ? String(selectedParentId) : '';
            }
            initParentSelect2();
            if (deptParentSelect && typeof jQuery !== 'undefined' && jQuery.fn.select2) {
                jQuery(deptParentSelect).val(selectedParentId ? String(selectedParentId) : '').trigger('change');
            }
        }

        function showModal() {
            if (modalEl && window.bootstrap && bootstrap.Modal) {
                bootstrap.Modal.getOrCreateInstance(modalEl).show();
            }
        }

        function updateStats() {
            if (!deptStats) return;
            var c = countTree(treeData);
            deptStats.innerHTML =
                '<span class="dept-stat">کل <strong>' + c.total + '</strong></span>' +
                '<span class="dept-stat">عامل <strong>' + c.ceo + '</strong></span>' +
                '<span class="dept-stat">معاونت <strong>' + c.deputy + '</strong></span>' +
                '<span class="dept-stat">ارشد <strong>' + c.senior + '</strong></span>' +
                '<span class="dept-stat">مدیریت <strong>' + c.manager + '</strong></span>' +
                '<span class="dept-stat">کارش.ارشد <strong>' + c.seniorExpert + '</strong></span>' +
                '<span class="dept-stat">کارشناس <strong>' + c.expert + '</strong></span>';
        }

        function currentUnitTitle() {
            if (viewMode === 'full') {
                if (focusId == null) return 'نمای کلی کامل — همه واحدها';
                var fn = findById(treeData, focusId);
                return fn ? ('نمای کلی کامل — شاخه «' + (fn.name || ('#' + fn.id)) + '»') : 'نمای کلی کامل';
            }
            if (focusId == null) return 'سطح ریشه';
            var n = findById(treeData, focusId);
            return n ? (n.name || ('#' + n.id)) : '—';
        }

        function updateUnitTitle() {
            if (unitTitleNameEl) unitTitleNameEl.textContent = currentUnitTitle();
        }

        function updateBreadcrumb() {
            if (!crumbEl) return;
            var html = '';
            if (viewMode === 'full') {
                html = '<button type="button" class="dept-crumb' + (focusId == null ? ' is-active' : '') + '" data-focus="full-root">نمای کلی کامل</button>';
                if (focusId != null) {
                    var pathFull = pathToNode(treeData, focusId);
                    pathFull.forEach(function (n, idx) {
                        html += '<span class="dept-crumb-sep">/</span>';
                        var active = idx === pathFull.length - 1;
                        html += '<button type="button" class="dept-crumb' + (active ? ' is-active' : '') + '" data-focus-id="' + n.id + '">' +
                            (n.name || ('#' + n.id)) + '</button>';
                    });
                }
            } else {
                html = '<button type="button" class="dept-crumb' + (focusId == null ? ' is-active' : '') + '" data-focus="overview">سطح ریشه</button>';
                if (focusId != null) {
                    var path = pathToNode(treeData, focusId);
                    path.forEach(function (n, idx) {
                        html += '<span class="dept-crumb-sep">/</span>';
                        var active = idx === path.length - 1;
                        html += '<button type="button" class="dept-crumb' + (active ? ' is-active' : '') + '" data-focus-id="' + n.id + '">' +
                            (n.name || ('#' + n.id)) + '</button>';
                    });
                }
            }
            crumbEl.innerHTML = html;
            crumbEl.querySelectorAll('[data-focus="overview"]').forEach(function (b) {
                b.addEventListener('click', function () { setViewMode('drill', null); });
            });
            crumbEl.querySelectorAll('[data-focus="full-root"]').forEach(function (b) {
                b.addEventListener('click', function () { setViewMode('full', null); });
            });
            crumbEl.querySelectorAll('[data-focus-id]').forEach(function (b) {
                b.addEventListener('click', function () {
                    setFocus(parseInt(b.getAttribute('data-focus-id'), 10));
                });
            });
            updateUnitTitle();
        }

        function destroyNetwork() {
            if (network) {
                try { network.destroy(); } catch (e) {}
                network = null;
            }
            nodesDS = null;
            edgesDS = null;
            if (graphEl) graphEl.innerHTML = '';
        }

        function makeVisNode(n, opts) {
            opts = opts || {};
            var expertLeaf = !!opts.expertLeaf;
            var isFocus = !!opts.isFocus;
            var label = nodeLabel(n, expertLeaf);
            var size = isFocus ? 42 : (expertLeaf || isExpert(n) ? 22 : 34);
            return {
                id: n.id,
                label: label,
                title: nodeTitle(n),
                group: opts.group || ('root_' + (opts.rootId || n.id)),
                cid: opts.cid || null,
                level: typeof opts.level === 'number' ? opts.level : (n.level || 0),
                shape: (expertLeaf || isExpert(n)) ? 'box' : (isFocus ? 'ellipse' : 'dot'),
                size: size,
                color: roleColor(n.role),
                font: {
                    color: '#000000',
                    strokeWidth: 3,
                    strokeColor: '#ffffff',
                    face: 'Tahoma',
                    size: (expertLeaf || isExpert(n)) ? 14 : (isFocus ? 16 : 15),
                    multi: true,
                    bold: true,
                },
                borderWidth: isFocus ? 3 : 2,
                shadow: true,
                _org: {
                    id: n.id,
                    role: n.role,
                    isExpert: isExpert(n),
                    canDrill: !isExpert(n) && !!(n.children && n.children.length),
                },
            };
        }

        /**
         * Overview: ONLY root-level nodes (no children yet).
         * User must pick a root to see that level's direct children.
         */
        function buildOverviewGraph() {
            var nodes = [];
            (treeData || []).forEach(function (root, idx) {
                var childCount = (root.children || []).length;
                var pal = clusterPalette(idx);
                var n = makeVisNode(root, {
                    group: 'overview',
                    rootId: root.id,
                    level: 0,
                    isFocus: true,
                    expertLeaf: isExpert(root),
                });
                n.shape = 'box';
                n.size = 48;
                n.margin = 18;
                n.color = {
                    background: pal.bg,
                    border: pal.border,
                    highlight: { background: '#fff', border: pal.border },
                };
                n.font = {
                    color: '#000000',
                    strokeWidth: 3,
                    strokeColor: '#ffffff',
                    face: 'Tahoma',
                    size: 18,
                    multi: true,
                    bold: true,
                };
                n.label = (root.name || ('#' + root.id)) +
                    (childCount ? ('\n' + childCount + ' زیرمجموعه مستقیم') : '\nبدون زیرمجموعه');
                nodes.push(n);
            });
            return { nodes: nodes, edges: [], clusterRoots: [] };
        }

        /**
         * Focus / drill-down: selected parent + ONLY its direct children.
         * Never renders grandchildren — next level opens only after selecting a child.
         * Experts = name-only leaves (no further drill).
         */
        function buildFocusGraph(focusNode) {
            var nodes = [];
            var edges = [];
            var kids = focusNode.children || [];
            nodes.push(makeVisNode(focusNode, {
                isFocus: true,
                level: 0,
                group: 'focus',
                expertLeaf: isExpert(focusNode),
            }));
            kids.forEach(function (ch) {
                var leaf = isExpert(ch);
                var childCount = (ch.children || []).length;
                var vn = makeVisNode(ch, {
                    level: 1,
                    expertLeaf: leaf,
                    group: 'focus',
                });
                // hint that non-expert nodes still have a deeper level
                if (!leaf && childCount > 0) {
                    vn.label = (vn.label || ch.name || '') + '\n▼ ' + childCount + ' سطح بعدی';
                }
                nodes.push(vn);
                edges.push({ from: focusNode.id, to: ch.id });
            });
            return { nodes: nodes, edges: edges, clusterRoots: [] };
        }

        /**
         * Full overview: entire subtree (all levels) under optional focus root(s).
         * Every node label includes its unit title; experts stay name-only leaves.
         */
        function buildFullGraph(rootNode) {
            var nodes = [];
            var edges = [];
            var seen = {};

            function walk(n, depth, parentId) {
                if (!n || seen[n.id]) return;
                seen[n.id] = true;
                var leaf = isExpert(n);
                var vn = makeVisNode(n, {
                    level: depth,
                    group: 'full',
                    expertLeaf: leaf,
                    isFocus: parentId == null,
                });
                if (!leaf) {
                    var unitName = n.name || ('#' + n.id);
                    if (vn.label.indexOf(unitName) === -1) {
                        vn.label = unitName + (n.role_label ? ('\n(' + n.role_label + ')') : '');
                    }
                }
                nodes.push(vn);
                if (parentId != null) {
                    edges.push({ from: parentId, to: n.id });
                }
                (n.children || []).forEach(function (ch) {
                    walk(ch, depth + 1, n.id);
                });
            }

            if (rootNode) {
                walk(rootNode, 0, null);
            } else {
                (treeData || []).forEach(function (root) {
                    walk(root, 0, null);
                });
            }
            return { nodes: nodes, edges: edges, clusterRoots: [] };
        }

        function renderGraph() {
            if (!graphEl) return;
            destroyNetwork();

            if (!treeData.length) {
                if (treeEmpty) treeEmpty.style.display = 'block';
                if (hintEl) hintEl.style.display = 'none';
                updateUnitTitle();
                return;
            }
            if (treeEmpty) treeEmpty.style.display = 'none';
            if (hintEl) hintEl.style.display = 'block';

            var built;
            if (viewMode === 'full') {
                var fullRoot = focusId != null ? findById(treeData, focusId) : null;
                if (focusId != null && !fullRoot) focusId = null;
                built = buildFullGraph(fullRoot);
                if (hintEl) {
                    hintEl.textContent = fullRoot
                        ? ('نمای کلی کامل شاخه «' + (fullRoot.name || '') + '»: همه زیرمجموعه‌ها. عنوان واحد فعلی در نوار بالا نمایش داده می‌شود.')
                        : 'نمای کلی کامل: همه واحدها و زیرمجموعه‌ها. روی یک واحد کلیک کنید تا دریل‌داون همان سطح باز شود.';
                }
            } else if (focusId == null) {
                built = buildOverviewGraph();
                if (hintEl) {
                    hintEl.textContent = 'سطح ریشه: فقط واحدهای بالادستی. با انتخاب هر واحد، فقط زیرمجموعه‌های مستقیم همان سطح نمایش داده می‌شود.';
                }
            } else {
                var focusNode = findById(treeData, focusId);
                if (!focusNode) {
                    focusId = null;
                    built = buildOverviewGraph();
                    if (hintEl) {
                        hintEl.textContent = 'سطح ریشه: فقط واحدهای بالادستی. با انتخاب هر واحد، فقط زیرمجموعه‌های مستقیم همان سطح نمایش داده می‌شود.';
                    }
                } else if (isExpert(focusNode)) {
                    // experts have no deeper level — show parent level instead
                    if (focusNode.parent_id) {
                        focusId = focusNode.parent_id;
                        focusNode = findById(treeData, focusId);
                    }
                    built = focusNode ? buildFocusGraph(focusNode) : buildOverviewGraph();
                    if (hintEl && focusNode) {
                        hintEl.textContent = 'واحد «' + (focusNode.name || '') + '»: فقط زیرمجموعه‌های مستقیم همین سطح.';
                    }
                } else {
                    built = buildFocusGraph(focusNode);
                    var childCount = (focusNode.children || []).length;
                    var expertOnly = childCount > 0 && (focusNode.children || []).every(isExpert);
                    if (hintEl) {
                        hintEl.textContent = expertOnly
                            ? ('واحد «' + (focusNode.name || '') + '»: فقط نام کارشناسان (' + childCount + ' نفر) — سطح پایین‌تری نیست.')
                            : ('واحد «' + (focusNode.name || '') + '»: فقط ' + childCount +
                                ' زیرمجموعه مستقیم. با کلیک روی هر سطح بعدی، فقط فرزندان همان سطح باز می‌شود.');
                    }
                }
            }

            nodesDS = new vis.DataSet(built.nodes);
            edgesDS = new vis.DataSet(built.edges.map(function (e, i) {
                return {
                    id: 'e' + i + '_' + e.from + '_' + e.to,
                    from: e.from,
                    to: e.to,
                    arrows: { to: { enabled: true, scaleFactor: 0.65 } },
                    color: { color: e.color && e.color.color ? e.color.color : '#94a3b8' },
                    dashes: !!e.dashes,
                    smooth: { type: 'cubicBezier', roundness: 0.4 },
                    width: 2,
                };
            }));

            var options = {
                nodes: { borderWidth: 2, shadow: true },
                edges: { smooth: { type: 'cubicBezier', roundness: 0.4 } },
                groups: {},
                layout: {
                    hierarchical: {
                        enabled: true,
                        direction: 'UD',
                        sortMethod: 'directed',
                        levelSeparation: 130,
                        nodeSpacing: 160,
                        treeSpacing: 220,
                        blockShifting: true,
                        edgeMinimization: true,
                        parentCentralization: true,
                    },
                },
                physics: {
                    enabled: true,
                    hierarchicalRepulsion: { nodeDistance: 170, avoidOverlap: 1 },
                    solver: 'hierarchicalRepulsion',
                    stabilization: { iterations: 220, fit: true },
                },
                interaction: {
                    hover: true,
                    tooltipDelay: 120,
                    dragNodes: true,
                    dragView: true,
                    zoomView: true,
                    navigationButtons: true,
                    keyboard: false,
                },
            };

            network = new vis.Network(graphEl, { nodes: nodesDS, edges: edgesDS }, options);

            network.once('stabilizationIterationsDone', function () {
                try {
                    network.fit({ animation: { duration: 350 }, minZoom: 0.25, maxZoom: 1.8 });
                } catch (e) {}
            });

            network.on('click', function (params) {
                if (!params.nodes || !params.nodes.length) return;
                var nid = params.nodes[0];
                var n = findById(treeData, nid);
                if (!n) return;
                if (isExpert(n)) {
                    openEdit(n);
                    return;
                }
                if (viewMode === 'full') {
                    // from full overview → enter drill at this unit (direct children only)
                    if (n.children && n.children.length) {
                        setViewMode('drill', n.id);
                    } else {
                        openEdit(n);
                    }
                    return;
                }
                // already viewing this level — don't re-render; open edit instead
                if (focusId != null && n.id === focusId) {
                    openEdit(n);
                    return;
                }
                if (n.children && n.children.length) {
                    setFocus(n.id);
                } else {
                    openEdit(n);
                }
            });

            network.on('doubleClick', function (params) {
                if (!params.nodes || !params.nodes.length) return;
                var nid = params.nodes[0];
                var n = findById(treeData, nid);
                if (n) openEdit(n);
            });

            updateBreadcrumb();
            updateStats();
        }

        function setViewMode(mode, id) {
            viewMode = mode === 'full' ? 'full' : 'drill';
            focusId = (id == null || id === 'overview') ? null : id;
            renderGraph();
        }

        function setFocus(id) {
            focusId = (id == null || id === 'overview') ? null : id;
            if (viewMode !== 'full') viewMode = 'drill';
            renderGraph();
        }

        function hideModal() {
            if (modalEl && window.bootstrap && bootstrap.Modal) {
                var inst = bootstrap.Modal.getInstance(modalEl);
                if (inst) inst.hide();
            }
        }

        function setDeleteBusy(busy) {
            if (deptModalDelete) deptModalDelete.disabled = !!busy;
            if (deptModalDeleteHeader) deptModalDeleteHeader.disabled = !!busy;
        }

        function deleteNode(node) {
            if (!node) return;
            var deleteUrl = (cfg.urls && cfg.urls.delete) || '';
            if (!deleteUrl) {
                alert('آدرس حذف واحد در پیکربندی صفحه موجود نیست. فایل‌های OPS را به‌روز کنید.');
                return;
            }
            var childCount = (node.children || []).length;
            var msg = 'واحد «' + (node.name || '') + '» حذف شود؟';
            if (childCount) {
                msg += '\nتوجه: ' + childCount + ' زیرمجموعه نیز حذف می‌شوند.';
            }
            if (!window.confirm(msg)) return;
            setDeleteBusy(true);
            var fd = new FormData();
            fd.append('csrfmiddlewaretoken', csrf());
            fd.append('id', String(node.id));
            fetch(deleteUrl, {
                method: 'POST',
                body: fd,
                credentials: 'same-origin',
                headers: { 'X-Requested-With': 'XMLHttpRequest' },
            })
                .then(function (r) { return r.json(); })
                .then(function (data) {
                    setDeleteBusy(false);
                    if (data.success) {
                        hideModal();
                        if (focusId === node.id) {
                            focusId = node.parent_id || null;
                        }
                        loadTree();
                    } else {
                        alert(data.message || 'خطا در حذف');
                    }
                })
                .catch(function () {
                    setDeleteBusy(false);
                    alert('خطا در ارتباط با سرور');
                });
        }

        function openEdit(node) {
            clearForm();
            if (!node) return;
            if (deptId) deptId.value = String(node.id);
            showParentPicker(node.parent_id, node.id);
            fillFormFromNode(node);
            if (modalTitle) modalTitle.textContent = 'ویرایش واحد';
            setDeleteControlsVisible(true);
            bindDeleteHandlers(node);
            showEditAction(deptModalAddChild, !isExpert(node));
            if (deptModalAddChild && !isExpert(node)) {
                deptModalAddChild.onclick = function () {
                    hideModal();
                    openAddChild(node);
                };
            }
            showModal();
            // Re-assert after Bootstrap shows modal (covers late CSS/layout).
            if (modalEl) {
                var onceShow = function () {
                    setDeleteControlsVisible(true);
                    bindDeleteHandlers(node);
                    modalEl.removeEventListener('shown.bs.modal', onceShow);
                };
                modalEl.addEventListener('shown.bs.modal', onceShow);
            }
        }

        function openAddChild(parent) {
            clearForm();
            if (deptParentId) deptParentId.value = parent ? String(parent.id) : '';
            showParentPicker(parent ? parent.id : null, null);
            if (modalTitle) {
                modalTitle.textContent = parent
                    ? ('افزودن زیرمجموعه به «' + parent.name + '»')
                    : 'افزودن واحد';
            }
            if (deptRole && parent) {
                deptRole.value = suggestedChildRole(parent.role);
            }
            showModal();
        }

        function loadTree() {
            if (treeLoading) treeLoading.style.display = 'block';
            if (treeWrap) treeWrap.style.display = 'none';
            return fetch(cfg.urls.tree, {
                headers: { 'X-Requested-With': 'XMLHttpRequest', 'Accept': 'application/json' },
                credentials: 'same-origin',
            })
                .then(function (r) {
                    var ct = (r.headers.get('content-type') || '');
                    if (!r.ok) throw new Error('HTTP ' + r.status);
                    if (ct.indexOf('application/json') === -1) {
                        throw new Error('نشست منقضی شده — دوباره وارد شوید.');
                    }
                    return r.json();
                })
                .then(function (data) {
                    showLoaded();
                    if (!data || !data.success) {
                        showError((data && data.message) || 'بارگذاری ناموفق');
                        return;
                    }
                    treeData = data.tree || [];
                    if (!treeData.length) {
                        if (treeEmpty) treeEmpty.style.display = 'block';
                        if (graphEl) graphEl.innerHTML = '';
                        updateStats();
                        updateUnitTitle();
                        return;
                    }
                    renderGraph();
                })
                .catch(function (err) {
                    showError(err && err.message ? err.message : 'خطا در بارگذاری گراف');
                });
        }

        // toolbar
        var btnOverview = document.getElementById('btnGraphOverview');
        var btnFull = document.getElementById('btnGraphFull');
        var btnFit = document.getElementById('btnGraphFit');
        var btnAddRoot = document.getElementById('btnAddRoot');
        var deptModalSave = document.getElementById('deptModalSave');
        var searchInput = document.getElementById('deptUserSearch');
        var searchClear = document.getElementById('deptUserSearchClear');
        var searchResults = document.getElementById('deptUserSearchResults');

        function hideSearchResults() {
            if (!searchResults) return;
            searchResults.hidden = true;
            searchResults.innerHTML = '';
        }

        function syncSearchClearVisibility() {
            if (!searchClear || !searchInput) return;
            searchClear.hidden = !(searchInput.value || '').trim();
        }

        function pathSlashForNode(nodeId) {
            var path = pathToNode(treeData, nodeId);
            return path.map(function (n) { return n.name || ''; }).filter(Boolean).join('/');
        }

        function initialsOf(name) {
            var parts = String(name || '').trim().split(/\s+/).filter(Boolean);
            if (!parts.length) return '?';
            if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
            return (parts[0].charAt(0) + parts[parts.length - 1].charAt(0)).toUpperCase();
        }

        function roleAvatarClass(role) {
            if (role === 'ceo') return 'dept-search-item__avatar--ceo';
            if (role === 'deputy') return 'dept-search-item__avatar--deputy';
            if (role === 'senior_manager') return 'dept-search-item__avatar--senior';
            if (role === 'manager') return 'dept-search-item__avatar--manager';
            if (role === 'senior_expert') return 'dept-search-item__avatar--senior-expert';
            if (role === 'expert') return 'dept-search-item__avatar--expert';
            return '';
        }

        function renderUserSearch(q) {
            if (!searchResults) return;
            q = (q || '').trim().toLowerCase();
            syncSearchClearVisibility();
            if (!q) {
                hideSearchResults();
                return;
            }
            var all = collectAll(treeData);
            var matches = [];
            all.forEach(function (n) {
                var person = (n.person_full_name || n.manager_display || '').trim();
                var uname = (n.person_username || '').trim();
                var mobile = (n.person_mobile || '').trim();
                var unit = (n.name || '').trim();
                var unitEn = (n.name_en || '').trim();
                var path = pathSlashForNode(n.id);
                var blob = [person, uname, mobile, unit, unitEn, path, n.role_label || ''].join(' ').toLowerCase();
                if (blob.indexOf(q) === -1) return;
                matches.push(n);
            });
            if (!matches.length) {
                searchResults.innerHTML = '<div class="dept-search-results__empty">نتیجه‌ای برای «' +
                    (searchInput ? searchInput.value : q) + '» پیدا نشد</div>';
                searchResults.hidden = false;
                return;
            }
            searchResults.innerHTML = matches.slice(0, 40).map(function () {
                return '<button type="button" class="dept-search-item" role="option">' +
                    '<span class="dept-search-item__avatar"></span>' +
                    '<span class="dept-search-item__body">' +
                    '<span class="dept-search-item__name"></span>' +
                    '<span class="dept-search-item__meta"></span>' +
                    '</span>' +
                    '<span class="dept-search-item__badge"></span>' +
                    '</button>';
            }).join('');
            Array.prototype.forEach.call(searchResults.querySelectorAll('.dept-search-item'), function (btn, idx) {
                var n = matches[idx];
                if (!n) return;
                var person = (n.person_full_name || n.manager_display || n.name || '').trim();
                var meta = [
                    pathSlashForNode(n.id),
                    n.person_username ? '@' + n.person_username : '',
                    n.person_mobile || ''
                ].filter(Boolean).join(' · ');
                var avatar = btn.querySelector('.dept-search-item__avatar');
                avatar.textContent = initialsOf(person);
                avatar.className = 'dept-search-item__avatar ' + roleAvatarClass(n.role);
                btn.querySelector('.dept-search-item__name').textContent = person;
                btn.querySelector('.dept-search-item__meta').textContent = meta;
                btn.querySelector('.dept-search-item__badge').textContent = n.role_label || n.name || 'واحد';
                btn.addEventListener('click', function () {
                    hideSearchResults();
                    if (searchInput) searchInput.value = person;
                    syncSearchClearVisibility();
                    var targetId = n.id;
                    if (isExpert(n) && n.parent_id) targetId = n.parent_id;
                    setViewMode('drill', targetId);
                    setTimeout(function () {
                        if (network) {
                            try {
                                network.selectNodes([n.id]);
                                network.focus(n.id, { scale: 1.15, animation: { duration: 350 } });
                            } catch (e) {}
                        }
                    }, 80);
                });
            });
            searchResults.hidden = false;
        }

        if (searchInput) {
            var searchTimer = null;
            searchInput.addEventListener('input', function () {
                clearTimeout(searchTimer);
                searchTimer = setTimeout(function () { renderUserSearch(searchInput.value); }, 160);
            });
            searchInput.addEventListener('keydown', function (e) {
                if (e.key === 'Escape') {
                    hideSearchResults();
                    searchInput.blur();
                }
                if (e.key === 'Enter') {
                    e.preventDefault();
                    var first = searchResults && searchResults.querySelector('.dept-search-item');
                    if (first) first.click();
                }
            });
            syncSearchClearVisibility();
        }
        if (searchClear) {
            searchClear.addEventListener('click', function () {
                if (searchInput) searchInput.value = '';
                hideSearchResults();
                syncSearchClearVisibility();
                if (searchInput) searchInput.focus();
            });
        }
        document.addEventListener('click', function (e) {
            var wrap = document.querySelector('.dept-search-wrap');
            if (wrap && !wrap.contains(e.target)) hideSearchResults();
        });

        if (btnOverview) btnOverview.addEventListener('click', function () { setViewMode('drill', null); });
        if (btnFull) btnFull.addEventListener('click', function () { setViewMode('full', null); });
        if (btnFit) btnFit.addEventListener('click', function () {
            if (network) {
                try { network.fit({ animation: { duration: 300 } }); } catch (e) {}
            }
        });

        if (btnAddRoot) {
            btnAddRoot.addEventListener('click', function () {
                clearForm();
                showParentPicker(null, null);
                if (deptRole) deptRole.value = 'ceo';
                if (modalTitle) modalTitle.textContent = 'افزودن واحد ریشه (کلاستر جدید)';
                showModal();
            });
        }

        if (deptModalSave) {
            deptModalSave.addEventListener('click', function () {
                var name = (deptName && deptName.value || '').trim();
                if (!name) { alert('نام اداره / واحد (فارسی) الزامی است.'); return; }
                var id = deptId ? deptId.value : '';
                var url = id ? cfg.urls.edit : cfg.urls.add;
                var parentVal = (deptParentSelect && deptParentSelect.value) || '';
                if (!id && deptParentId && deptParentId.value && !parentVal) {
                    parentVal = deptParentId.value;
                }
                var fd = new FormData();
                fd.append('csrfmiddlewaretoken', csrf());
                fd.append('name', name);
                fd.append('name_en', (deptNameEn && deptNameEn.value || '').trim());
                var codeVal = (deptCode && deptCode.value || '').trim();
                if (codeVal) fd.append('code', codeVal);
                if (id) fd.append('id', id);
                fd.append('parent_id', parentVal);
                fd.append('person_full_name', (deptPersonFullName && deptPersonFullName.value || '').trim());
                fd.append('manager_name', (deptPersonFullName && deptPersonFullName.value || '').trim());
                fd.append('person_username', (deptPersonUsername && deptPersonUsername.value || '').trim());
                fd.append('person_mobile', (deptPersonMobile && deptPersonMobile.value || '').trim());
                fd.append('building', (deptBuilding && deptBuilding.value || '').trim());
                fd.append('role', (deptRole && deptRole.value) || '');

                fetch(url, {
                    method: 'POST',
                    body: fd,
                    credentials: 'same-origin',
                    headers: { 'X-Requested-With': 'XMLHttpRequest' },
                })
                    .then(function (r) { return r.json(); })
                    .then(function (data) {
                        if (data.success) {
                            hideModal();
                            var drillParent = data.parent_id || (parentVal ? parseInt(parentVal, 10) : null);
                            var savedId = data.id || (id ? parseInt(id, 10) : null);
                            loadTree().then(function () {
                                if (drillParent) {
                                    setViewMode('drill', drillParent);
                                } else if (savedId) {
                                    setViewMode('drill', null);
                                }
                            });
                        } else {
                            alert(data.message || 'خطا');
                        }
                    })
                    .catch(function () { alert('خطا در ارتباط با سرور'); });
            });
        }

        loadTree();
    });
})();
