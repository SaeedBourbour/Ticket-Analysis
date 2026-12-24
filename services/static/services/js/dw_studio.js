(function () {
  'use strict';

  const cfgEl = document.getElementById('dw-client-config');
  const CFG = cfgEl ? JSON.parse(cfgEl.textContent) : { urls: {}, sqlTypes: [] };
  const URLS = CFG.urls || {};
  const SQL_TYPES = CFG.sqlTypes || ['NVARCHAR(255)', 'INT', 'BIGINT', 'DATE', 'DATETIME2', 'FLOAT', 'BIT'];

  const state = {
    packageId: null,
    profiles: [],
    sources: [],
    sourceCatalog: [],
    transforms: {}, // source_id -> transform
    dimensions: [],
    facts: [],
    load: { mode: 'merge', batch_size: 5000, create_if_missing: true },
    activeSourceId: null,
    columnsCache: {},
  };

  function csrf() {
    const m = document.cookie.match(/csrftoken=([^;]+)/);
    return m ? decodeURIComponent(m[1]) : '';
  }

  async function api(url, opts) {
    const o = opts || {};
    const headers = Object.assign({ 'X-CSRFToken': csrf() }, o.headers || {});
    if (o.json !== undefined) {
      headers['Content-Type'] = 'application/json';
      o.body = JSON.stringify(o.json);
      delete o.json;
    }
    const res = await fetch(url, Object.assign({}, o, { headers }));
    let data = null;
    try { data = await res.json(); } catch (e) { data = { success: false, message: 'Invalid JSON' }; }
    if (!res.ok && data && !data.message) data.message = 'HTTP ' + res.status;
    return data;
  }

  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function uid(prefix) {
    return (prefix || 'id') + '_' + Math.random().toString(36).slice(2, 9);
  }

  function definitionFromState() {
    const transforms = Object.keys(state.transforms).map(sid => {
      const t = state.transforms[sid] || {};
      return Object.assign({ source_id: sid }, t);
    });
    return {
      sources: state.sources.slice(),
      transforms: transforms,
      dimensions: state.dimensions.slice(),
      facts: state.facts.slice(),
      load: Object.assign({}, state.load, {
        create_if_missing: !!(document.getElementById('dwCreateIfMissing') || {}).checked,
      }),
    };
  }

  function applyDefinition(def) {
    def = def || {};
    state.sources = Array.isArray(def.sources) ? def.sources.slice() : [];
    state.transforms = {};
    (def.transforms || []).forEach(t => {
      if (t && t.source_id) {
        const copy = Object.assign({}, t);
        delete copy.source_id;
        state.transforms[t.source_id] = copy;
      }
    });
    state.dimensions = Array.isArray(def.dimensions) ? def.dimensions.slice() : [];
    state.facts = Array.isArray(def.facts) ? def.facts.slice() : [];
    state.load = Object.assign({ mode: 'merge', batch_size: 5000, create_if_missing: true }, def.load || {});
    refreshStats();
    renderSelectedSources();
    fillCleanseSourceSelect();
    renderDims();
    renderFacts();
  }

  function refreshStats() {
    document.getElementById('dwStatSources').textContent = String(state.sources.length);
    document.getElementById('dwStatDims').textContent = String(state.dimensions.length);
    document.getElementById('dwStatFacts').textContent = String(state.facts.length);
    const sel = document.getElementById('dwPackageConn');
    const opt = sel && sel.selectedOptions[0];
    document.getElementById('dwStatConn').textContent = opt ? opt.textContent : '—';
  }

  /* ---------- Profiles ---------- */
  async function loadProfiles() {
    const data = await api(URLS.profiles);
    if (!data.success) return;
    state.profiles = data.profiles || [];
    const sel = document.getElementById('dwProfileSelect');
    const pkgConn = document.getElementById('dwPackageConn');
    const cur = sel.value;
    const curPkg = pkgConn.value;
    sel.innerHTML = '<option value="">— New —</option>';
    pkgConn.innerHTML = '<option value="">— Select —</option>';
    state.profiles.forEach(p => {
      sel.innerHTML += `<option value="${p.id}">${esc(p.name)}</option>`;
      pkgConn.innerHTML += `<option value="${p.id}">${esc(p.name)} (${esc(p.host)}/${esc(p.database)})</option>`;
    });
    if (cur) sel.value = cur;
    if (curPkg) pkgConn.value = curPkg;
    refreshStats();
  }

  function fillProfileForm(p) {
    document.getElementById('dwProfName').value = p ? p.name : '';
    document.getElementById('dwProfHost').value = p ? p.host : '';
    document.getElementById('dwProfPort').value = p ? p.port : 1433;
    document.getElementById('dwProfDb').value = p ? p.database : '';
    document.getElementById('dwProfUser').value = p ? p.username : '';
    document.getElementById('dwProfPass').value = '';
    document.getElementById('dwProfPass').placeholder = p && p.password_set ? '•••••••• (blank = keep)' : 'required';
    document.getElementById('dwProfDefault').checked = !!(p && p.is_default);
    document.getElementById('dwProfileSelect').value = p ? String(p.id) : '';
  }

  document.getElementById('dwProfileSelect').addEventListener('change', () => {
    const id = document.getElementById('dwProfileSelect').value;
    const p = state.profiles.find(x => String(x.id) === id);
    fillProfileForm(p || null);
  });

  document.getElementById('dwSaveProfile').addEventListener('click', async () => {
    const msg = document.getElementById('dwConnMsg');
    msg.textContent = 'Saving…';
    const payload = {
      id: document.getElementById('dwProfileSelect').value || null,
      name: document.getElementById('dwProfName').value.trim(),
      host: document.getElementById('dwProfHost').value.trim(),
      port: document.getElementById('dwProfPort').value,
      database: document.getElementById('dwProfDb').value.trim(),
      username: document.getElementById('dwProfUser').value.trim(),
      password: document.getElementById('dwProfPass').value,
      is_default: document.getElementById('dwProfDefault').checked,
    };
    const data = await api(URLS.profileSave, { method: 'POST', json: payload });
    msg.textContent = data.message || (data.success ? 'Saved' : 'Failed');
    msg.className = 'small align-self-center ' + (data.success ? 'text-success' : 'text-danger');
    if (data.success) {
      await loadProfiles();
      document.getElementById('dwProfileSelect').value = String(data.profile.id);
      document.getElementById('dwPackageConn').value = String(data.profile.id);
      fillProfileForm(data.profile);
      refreshStats();
    }
  });

  document.getElementById('dwTestProfile').addEventListener('click', async () => {
    const msg = document.getElementById('dwConnMsg');
    const id = document.getElementById('dwProfileSelect').value;
    if (!id) { msg.textContent = 'Save the profile first.'; msg.className = 'small text-danger'; return; }
    msg.textContent = 'Testing…';
    const data = await api(URLS.profileTest, { method: 'POST', json: { id: +id } });
    msg.textContent = data.message || (data.success ? 'OK' : 'Failed');
    msg.className = 'small align-self-center ' + (data.success ? 'text-success' : 'text-danger');
    if (data.success) await loadDestSchemas(+id);
  });

  document.getElementById('dwDeleteProfile').addEventListener('click', async () => {
    const id = document.getElementById('dwProfileSelect').value;
    if (!id || !confirm('Delete this DW profile?')) return;
    await api(URLS.profileDelete, { method: 'POST', json: { id: +id } });
    fillProfileForm(null);
    await loadProfiles();
  });

  document.getElementById('dwPrefillSftp').addEventListener('click', async () => {
    const data = await api(URLS.prefillSftp);
    if (!data.success) return;
    document.getElementById('dwProfHost').value = data.host || '';
    document.getElementById('dwProfPort').value = data.port || 1433;
    document.getElementById('dwProfDb').value = data.database || '';
    document.getElementById('dwProfUser').value = data.username || '';
    document.getElementById('dwConnMsg').textContent = data.note || 'Prefilled';
  });

  async function loadDestSchemas(profileId) {
    const data = await api(URLS.destSchemas + '?profile_id=' + profileId);
    const sel = document.getElementById('dwDestSchema');
    sel.innerHTML = '';
    (data.schemas || ['dbo']).forEach(s => {
      sel.innerHTML += `<option value="${esc(s)}">${esc(s)}</option>`;
    });
    await loadDestTables(profileId, sel.value || 'dbo');
  }

  async function loadDestTables(profileId, schema) {
    const data = await api(URLS.destTables + '?profile_id=' + profileId + '&schema=' + encodeURIComponent(schema));
    const sel = document.getElementById('dwDestTables');
    sel.innerHTML = '';
    (data.tables || []).forEach(t => {
      sel.innerHTML += `<option value="${esc(t.table)}">${esc(t.schema)}.${esc(t.table)}</option>`;
    });
  }

  document.getElementById('dwDestSchema').addEventListener('change', () => {
    const id = document.getElementById('dwProfileSelect').value;
    if (id) loadDestTables(+id, document.getElementById('dwDestSchema').value);
  });

  /* ---------- Sources ---------- */
  async function loadSourceCatalog() {
    const data = await api(URLS.sourceTables);
    state.sourceCatalog = data.tables || [];
    renderSourceCatalog();
  }

  function renderSourceCatalog() {
    const term = (document.getElementById('dwSourceFilter').value || '').toLowerCase();
    const body = document.getElementById('dwSourceTableBody');
    const rows = state.sourceCatalog.filter(t => !term || (t.table || '').toLowerCase().includes(term));
    body.innerHTML = rows.map(t => `
      <tr>
        <td><input type="checkbox" class="dw-src-check" data-schema="${esc(t.schema)}" data-table="${esc(t.table)}"></td>
        <td class="dw-mono">${esc(t.full_name)}</td>
        <td>${t.row_count_hint != null ? esc(String(t.row_count_hint)) : '—'}</td>
      </tr>`).join('') || '<tr><td colspan="3" class="text-muted text-center">No tan_sftp_* tables</td></tr>';
  }

  document.getElementById('dwSourceFilter').addEventListener('input', renderSourceCatalog);
  document.getElementById('dwRefreshSources').addEventListener('click', loadSourceCatalog);

  document.getElementById('dwAddSources').addEventListener('click', () => {
    document.querySelectorAll('.dw-src-check:checked').forEach(cb => {
      const schema = cb.dataset.schema;
      const table = cb.dataset.table;
      if (state.sources.some(s => s.schema === schema && s.table === table)) return;
      state.sources.push({
        id: uid('s'),
        kind: 'sql_table',
        schema: schema,
        table: table,
        alias: table.replace(/^tan_sftp_/i, '').toLowerCase(),
      });
    });
    renderSelectedSources();
    fillCleanseSourceSelect();
    refreshStats();
  });

  function renderSelectedSources() {
    const box = document.getElementById('dwSelectedSources');
    box.innerHTML = state.sources.map(s => `
      <span class="dw-source-chip" data-sid="${esc(s.id)}">
        <a href="#" class="dw-src-open text-decoration-none">${esc(s.schema)}.${esc(s.table)}</a>
        <button type="button" class="btn-close btn-close-sm dw-src-remove" aria-label="Remove"></button>
      </span>`).join('') || '<span class="text-muted small">No sources added</span>';
    box.querySelectorAll('.dw-src-open').forEach(a => {
      a.addEventListener('click', e => {
        e.preventDefault();
        const sid = a.closest('[data-sid]').dataset.sid;
        showSourceColumns(sid);
      });
    });
    box.querySelectorAll('.dw-src-remove').forEach(btn => {
      btn.addEventListener('click', () => {
        const sid = btn.closest('[data-sid]').dataset.sid;
        state.sources = state.sources.filter(s => s.id !== sid);
        delete state.transforms[sid];
        renderSelectedSources();
        fillCleanseSourceSelect();
        refreshStats();
      });
    });
  }

  async function showSourceColumns(sid) {
    const src = state.sources.find(s => s.id === sid);
    if (!src) return;
    state.activeSourceId = sid;
    const key = src.schema + '.' + src.table;
    if (!state.columnsCache[key]) {
      const data = await api(URLS.sourceColumns + '?schema=' + encodeURIComponent(src.schema) + '&table=' + encodeURIComponent(src.table));
      state.columnsCache[key] = data.columns || [];
    }
    const cols = state.columnsCache[key];
    document.getElementById('dwSourceColsBody').innerHTML = cols.map(c => `
      <tr><td class="dw-mono">${esc(c.name)}</td><td>${esc(c.type_label)}</td><td>${c.nullable ? 'YES' : 'NO'}</td></tr>
    `).join('') || '<tr><td colspan="3">No columns</td></tr>';
  }

  /* ---------- Cleanse ---------- */
  function fillCleanseSourceSelect() {
    const sel = document.getElementById('dwCleanseSource');
    const cur = sel.value;
    sel.innerHTML = state.sources.map(s =>
      `<option value="${esc(s.id)}">${esc(s.schema)}.${esc(s.table)}</option>`
    ).join('') || '<option value="">—</option>';
    if (cur && state.sources.some(s => s.id === cur)) sel.value = cur;
    if (sel.value) loadCleanseGrid(sel.value);
  }

  document.getElementById('dwCleanseSource').addEventListener('change', () => {
    loadCleanseGrid(document.getElementById('dwCleanseSource').value);
  });

  async function loadCleanseGrid(sid) {
    const src = state.sources.find(s => s.id === sid);
    if (!src) return;
    const key = src.schema + '.' + src.table;
    if (!state.columnsCache[key]) {
      const data = await api(URLS.sourceColumns + '?schema=' + encodeURIComponent(src.schema) + '&table=' + encodeURIComponent(src.table));
      state.columnsCache[key] = data.columns || [];
    }
    const t = state.transforms[sid] || { drop_columns: [], rename: {}, casts: [], derived: [] };
    const drop = new Set(t.drop_columns || []);
    const rename = t.rename || {};
    const castMap = {};
    (t.casts || []).forEach(c => { if (c && c.column) castMap[c.column] = c.sql_type; });
    const typeOpts = SQL_TYPES.map(x => `<option value="${esc(x)}">${esc(x)}</option>`).join('');
    document.getElementById('dwCleanseCols').innerHTML = state.columnsCache[key].map(c => {
      const kept = !drop.has(c.name);
      const ren = rename[c.name] || '';
      const typ = castMap[c.name] || c.type_label || 'NVARCHAR(255)';
      return `<tr data-col="${esc(c.name)}">
        <td><input type="checkbox" class="dw-keep" ${kept ? 'checked' : ''}></td>
        <td class="dw-mono">${esc(c.name)}</td>
        <td><input class="form-control form-control-sm dw-rename" value="${esc(ren)}" placeholder="${esc(c.name)}"></td>
        <td><select class="form-select form-select-sm dw-cast">${typeOpts}</select></td>
      </tr>`;
    }).join('');
    document.querySelectorAll('#dwCleanseCols tr').forEach(tr => {
      const col = tr.dataset.col;
      const sel = tr.querySelector('.dw-cast');
      const want = castMap[col] || '';
      if (want && ![...sel.options].some(o => o.value === want)) {
        sel.innerHTML = `<option value="${esc(want)}">${esc(want)}</option>` + sel.innerHTML;
      }
      sel.value = want || (SQL_TYPES.includes('NVARCHAR(255)') ? 'NVARCHAR(255)' : SQL_TYPES[0]);
      // Prefer matching type label loosely
      if (!want && state.columnsCache[key]) {
        const meta = state.columnsCache[key].find(x => x.name === col);
        if (meta && meta.type_label) {
          const match = SQL_TYPES.find(t => t.toUpperCase() === String(meta.type_label).toUpperCase());
          if (match) sel.value = match;
        }
      }
    });
    renderDerived(sid);
  }

  function renderDerived(sid) {
    const t = state.transforms[sid] || {};
    const list = document.getElementById('dwDerivedList');
    const derived = t.derived || [];
    list.innerHTML = derived.map((d, i) => `
      <div class="row g-1 mb-1 dw-derived-row" data-idx="${i}">
        <div class="col-md-2"><input class="form-control form-control-sm dw-der-name" value="${esc(d.name || '')}" placeholder="name"></div>
        <div class="col-md-5"><input class="form-control form-control-sm dw-der-expr" value="${esc(d.expr || '')}" placeholder="CAST([COL] AS DATE)"></div>
        <div class="col-md-3"><select class="form-select form-select-sm dw-der-type">${SQL_TYPES.map(x => `<option value="${esc(x)}" ${d.sql_type===x?'selected':''}>${esc(x)}</option>`).join('')}</select></div>
        <div class="col-md-2"><button type="button" class="btn btn-outline-danger btn-sm dw-der-del">Remove</button></div>
      </div>`).join('');
    list.querySelectorAll('.dw-der-del').forEach(btn => {
      btn.addEventListener('click', () => {
        const idx = +btn.closest('.dw-derived-row').dataset.idx;
        const cur = collectTransformFromUi(sid);
        cur.derived.splice(idx, 1);
        state.transforms[sid] = cur;
        renderDerived(sid);
      });
    });
  }

  document.getElementById('dwAddDerived').addEventListener('click', () => {
    const sid = document.getElementById('dwCleanseSource').value;
    if (!sid) return;
    const cur = collectTransformFromUi(sid);
    cur.derived = cur.derived || [];
    cur.derived.push({ name: '', expr: '', sql_type: 'NVARCHAR(255)' });
    state.transforms[sid] = cur;
    renderDerived(sid);
  });

  function collectTransformFromUi(sid) {
    const drop = [];
    const rename = {};
    const casts = [];
    document.querySelectorAll('#dwCleanseCols tr').forEach(tr => {
      const col = tr.dataset.col;
      const keep = tr.querySelector('.dw-keep').checked;
      if (!keep) drop.push(col);
      const ren = (tr.querySelector('.dw-rename').value || '').trim();
      if (ren && ren !== col) rename[col] = ren;
      casts.push({ column: col, sql_type: tr.querySelector('.dw-cast').value });
    });
    const derived = [];
    document.querySelectorAll('#dwDerivedList .dw-derived-row').forEach(row => {
      derived.push({
        name: row.querySelector('.dw-der-name').value.trim(),
        expr: row.querySelector('.dw-der-expr').value.trim(),
        sql_type: row.querySelector('.dw-der-type').value,
      });
    });
    return { drop_columns: drop, rename: rename, casts: casts, derived: derived.filter(d => d.name && d.expr) };
  }

  document.getElementById('dwApplyTransform').addEventListener('click', () => {
    const sid = document.getElementById('dwCleanseSource').value;
    if (!sid) return;
    state.transforms[sid] = collectTransformFromUi(sid);
    document.getElementById('dwPackageStatus').textContent = 'Transform applied (remember Save package)';
  });

  document.getElementById('dwPreviewTransform').addEventListener('click', async () => {
    const sid = document.getElementById('dwCleanseSource').value;
    const src = state.sources.find(s => s.id === sid);
    if (!src) return;
    const transform = collectTransformFromUi(sid);
    const data = await api(URLS.preview, {
      method: 'POST',
      json: { schema: src.schema, table: src.table, transform: transform, top: 50 },
    });
    document.getElementById('dwPreviewSql').textContent = data.sql || data.message || '';
    const tbl = document.getElementById('dwPreviewTable');
    if (!data.success) {
      tbl.innerHTML = `<tr><td class="text-danger">${esc(data.message)}</td></tr>`;
      return;
    }
    const cols = (data.columns || []).map(c => c.name);
    const head = '<thead><tr>' + cols.map(c => `<th>${esc(c)}</th>`).join('') + '</tr></thead>';
    const body = '<tbody>' + (data.rows || []).map(r =>
      '<tr>' + cols.map(c => `<td>${esc(r[c] == null ? '' : r[c])}</td>`).join('') + '</tr>'
    ).join('') + '</tbody>';
    tbl.innerHTML = head + body;
  });

  /* ---------- Dimensions ---------- */
  function renderDims() {
    const box = document.getElementById('dwDimsList');
    if (!state.dimensions.length) {
      box.innerHTML = '<p class="text-muted small mb-0">Add a Dimension: choose source, dest table name, business keys, attributes.</p>';
      return;
    }
    box.innerHTML = state.dimensions.map((d, i) => dimEditorHtml(d, i)).join('');
    box.querySelectorAll('.dw-dim-remove').forEach(btn => {
      btn.addEventListener('click', () => {
        state.dimensions.splice(+btn.dataset.idx, 1);
        renderDims();
        refreshStats();
      });
    });
    box.querySelectorAll('.dw-dim-box').forEach(el => {
      el.querySelectorAll('input, select').forEach(inp => {
        inp.addEventListener('change', () => syncDimFromDom(+el.dataset.idx, el));
        inp.addEventListener('input', () => syncDimFromDom(+el.dataset.idx, el));
      });
    });
  }

  function dimEditorHtml(d, i) {
    const srcOpts = state.sources.map(s =>
      `<option value="${esc(s.id)}" ${d.from_source === s.id ? 'selected' : ''}>${esc(s.schema)}.${esc(s.table)}</option>`
    ).join('');
    return `<div class="dw-dim-box" data-idx="${i}">
      <div class="d-flex justify-content-between mb-2">
        <strong>Dimension #${i + 1}</strong>
        <button type="button" class="btn btn-sm btn-outline-danger dw-dim-remove" data-idx="${i}">Remove</button>
      </div>
      <div class="row g-2">
        <div class="col-md-2"><label class="small mb-0">Id</label><input class="form-control form-control-sm dim-id" value="${esc(d.id || '')}"></div>
        <div class="col-md-3"><label class="small mb-0">From source</label><select class="form-select form-select-sm dim-from">${srcOpts}</select></div>
        <div class="col-md-2"><label class="small mb-0">Dest schema</label><input class="form-control form-control-sm dim-schema" value="${esc(d.dest_schema || 'dbo')}"></div>
        <div class="col-md-3"><label class="small mb-0">Dest table</label><input class="form-control form-control-sm dim-table" value="${esc(d.dest_table || '')}" placeholder="DimUser"></div>
        <div class="col-md-2"><label class="small mb-0">SCD</label><input class="form-control form-control-sm" value="type1" disabled></div>
        <div class="col-md-6"><label class="small mb-0">Business keys (comma)</label><input class="form-control form-control-sm dim-keys" value="${esc((d.business_keys || []).join(', '))}"></div>
        <div class="col-md-6"><label class="small mb-0">Attributes (comma)</label><input class="form-control form-control-sm dim-attrs" value="${esc((d.attributes || []).join(', '))}"></div>
      </div>
    </div>`;
  }

  function syncDimFromDom(i, el) {
    const split = s => (s || '').split(',').map(x => x.trim()).filter(Boolean);
    state.dimensions[i] = {
      id: el.querySelector('.dim-id').value.trim() || uid('dim'),
      from_source: el.querySelector('.dim-from').value,
      dest_schema: el.querySelector('.dim-schema').value.trim() || 'dbo',
      dest_table: el.querySelector('.dim-table').value.trim(),
      business_keys: split(el.querySelector('.dim-keys').value),
      attributes: split(el.querySelector('.dim-attrs').value),
      scd: 'type1',
    };
  }

  document.getElementById('dwAddDim').addEventListener('click', () => {
    state.dimensions.push({
      id: uid('dim'),
      from_source: state.sources[0] ? state.sources[0].id : '',
      dest_schema: 'dbo',
      dest_table: '',
      business_keys: [],
      attributes: [],
      scd: 'type1',
    });
    renderDims();
    refreshStats();
  });

  /* ---------- Facts ---------- */
  function renderFacts() {
    const box = document.getElementById('dwFactsList');
    if (!state.facts.length) {
      box.innerHTML = '<p class="text-muted small mb-0">Add a Fact: grain keys, measures, links to Dimension SKs.</p>';
      return;
    }
    box.innerHTML = state.facts.map((f, i) => factEditorHtml(f, i)).join('');
    box.querySelectorAll('.dw-fact-remove').forEach(btn => {
      btn.addEventListener('click', () => {
        state.facts.splice(+btn.dataset.idx, 1);
        renderFacts();
        refreshStats();
      });
    });
    box.querySelectorAll('.dw-fact-box').forEach(el => {
      el.querySelectorAll('input, select').forEach(inp => {
        inp.addEventListener('change', () => syncFactFromDom(+el.dataset.idx, el));
        inp.addEventListener('input', () => syncFactFromDom(+el.dataset.idx, el));
      });
    });
  }

  function factEditorHtml(f, i) {
    const srcOpts = state.sources.map(s =>
      `<option value="${esc(s.id)}" ${f.from_source === s.id ? 'selected' : ''}>${esc(s.schema)}.${esc(s.table)}</option>`
    ).join('');
    const measures = (f.measures || []).map(m =>
      `${m.column || ''}${m.as && m.as !== m.column ? ':' + m.as : ''}`
    ).join(', ');
    const links = (f.dim_links || []).map(l =>
      `${l.dim_id || ''}|${(l.source_keys || []).join('+')}|${l.sk_column || 'DimSK'}`
    ).join('; ');
    return `<div class="dw-fact-box" data-idx="${i}">
      <div class="d-flex justify-content-between mb-2">
        <strong>Fact #${i + 1}</strong>
        <button type="button" class="btn btn-sm btn-outline-danger dw-fact-remove" data-idx="${i}">Remove</button>
      </div>
      <div class="row g-2">
        <div class="col-md-2"><label class="small mb-0">Id</label><input class="form-control form-control-sm fact-id" value="${esc(f.id || '')}"></div>
        <div class="col-md-3"><label class="small mb-0">From source</label><select class="form-select form-select-sm fact-from">${srcOpts}</select></div>
        <div class="col-md-2"><label class="small mb-0">Dest schema</label><input class="form-control form-control-sm fact-schema" value="${esc(f.dest_schema || 'dbo')}"></div>
        <div class="col-md-3"><label class="small mb-0">Dest table</label><input class="form-control form-control-sm fact-table" value="${esc(f.dest_table || '')}" placeholder="FactTicket"></div>
        <div class="col-md-6"><label class="small mb-0">Grain keys (comma)</label><input class="form-control form-control-sm fact-grain" value="${esc((f.grain || []).join(', '))}"></div>
        <div class="col-md-6"><label class="small mb-0">Measures (COL or COL:Alias, comma)</label><input class="form-control form-control-sm fact-measures" value="${esc(measures)}"></div>
        <div class="col-md-12"><label class="small mb-0">Dim links (dimId|srcKey|SkCol ; …)</label>
          <input class="form-control form-control-sm fact-links" value="${esc(links)}" placeholder="dim_user|OWNER_ID|UserSK"></div>
      </div>
    </div>`;
  }

  function syncFactFromDom(i, el) {
    const split = s => (s || '').split(',').map(x => x.trim()).filter(Boolean);
    const measures = split(el.querySelector('.fact-measures').value).map(part => {
      const [column, asName] = part.split(':').map(x => x.trim());
      return { column: column, as: asName || column, agg: 'NONE', sql_type: 'FLOAT' };
    });
    const dim_links = (el.querySelector('.fact-links').value || '').split(';').map(x => x.trim()).filter(Boolean).map(part => {
      const [dim_id, keys, sk] = part.split('|').map(x => (x || '').trim());
      return {
        dim_id: dim_id,
        source_keys: (keys || '').split('+').map(k => k.trim()).filter(Boolean),
        sk_column: sk || 'DimSK',
      };
    });
    state.facts[i] = {
      id: el.querySelector('.fact-id').value.trim() || uid('fact'),
      from_source: el.querySelector('.fact-from').value,
      dest_schema: el.querySelector('.fact-schema').value.trim() || 'dbo',
      dest_table: el.querySelector('.fact-table').value.trim(),
      grain: split(el.querySelector('.fact-grain').value),
      measures: measures,
      dim_links: dim_links,
    };
  }

  document.getElementById('dwAddFact').addEventListener('click', () => {
    state.facts.push({
      id: uid('fact'),
      from_source: state.sources[0] ? state.sources[0].id : '',
      dest_schema: 'dbo',
      dest_table: '',
      grain: [],
      measures: [],
      dim_links: [],
    });
    renderFacts();
    refreshStats();
  });

  /* ---------- Package save / load ---------- */
  async function savePackage() {
    // sync open editors
    document.querySelectorAll('.dw-dim-box').forEach(el => syncDimFromDom(+el.dataset.idx, el));
    document.querySelectorAll('.dw-fact-box').forEach(el => syncFactFromDom(+el.dataset.idx, el));
    const sid = document.getElementById('dwCleanseSource').value;
    if (sid) state.transforms[sid] = collectTransformFromUi(sid);

    const payload = {
      id: state.packageId,
      name: document.getElementById('dwPackageName').value.trim(),
      description: document.getElementById('dwPackageDesc').value.trim(),
      connection_id: document.getElementById('dwPackageConn').value || null,
      definition: definitionFromState(),
      status: 'draft',
    };
    const data = await api(URLS.packageSave, { method: 'POST', json: payload });
    const st = document.getElementById('dwPackageStatus');
    st.textContent = data.success ? 'Saved' : (data.message || 'Failed');
    st.className = 'small ms-2 ' + (data.success ? 'text-success' : 'text-danger');
    if (data.success) {
      state.packageId = data.package.id;
      document.getElementById('dwPkgBadge').textContent = data.package.status;
      await refreshPackageSelect(data.package.id);
    }
  }

  document.getElementById('dwSavePackage').addEventListener('click', savePackage);
  document.getElementById('dwPackageConn').addEventListener('change', refreshStats);

  async function refreshPackageSelect(selectId) {
    const data = await api(URLS.packages);
    const sel = document.getElementById('dwPackageSelect');
    sel.innerHTML = '<option value="">— New package —</option>';
    (data.packages || []).forEach(p => {
      sel.innerHTML += `<option value="${p.id}">${esc(p.name)}</option>`;
    });
    if (selectId) sel.value = String(selectId);
  }

  document.getElementById('dwPackageSelect').addEventListener('change', async () => {
    const id = document.getElementById('dwPackageSelect').value;
    if (!id) {
      state.packageId = null;
      document.getElementById('dwPackageName').value = '';
      document.getElementById('dwPackageDesc').value = '';
      applyDefinition({});
      return;
    }
    const data = await api(URLS.packageGet + '?id=' + id);
    if (!data.success) return;
    const p = data.package;
    state.packageId = p.id;
    document.getElementById('dwPackageName').value = p.name || '';
    document.getElementById('dwPackageDesc').value = p.description || '';
    document.getElementById('dwPackageConn').value = p.connection_id ? String(p.connection_id) : '';
    document.getElementById('dwPkgBadge').textContent = p.status || 'draft';
    applyDefinition(p.definition || {});
  });

  /* ---------- Run ---------- */
  function setLog(text) {
    document.getElementById('dwRunLog').textContent = text || '';
  }

  document.getElementById('dwCreateTablesOnly').addEventListener('click', async () => {
    await savePackage();
    if (!state.packageId) { setLog('Save package first'); return; }
    setLog('Creating tables…');
    const data = await api(URLS.createTables, { method: 'POST', json: { package_id: state.packageId } });
    setLog(JSON.stringify(data, null, 2));
  });

  document.getElementById('dwRunPackage').addEventListener('click', async () => {
    await savePackage();
    if (!state.packageId) { setLog('Save package first'); return; }
    setLog('Running package — this may take a while…');
    const data = await api(URLS.run, {
      method: 'POST',
      json: {
        package_id: state.packageId,
        create_tables: document.getElementById('dwCreateIfMissing').checked,
      },
    });
    const run = data.run || {};
    setLog((run.log_text || '') + '\n\nStatus: ' + (run.status || '') + '\n' + (run.error_summary || ''));
    await loadRuns();
  });

  async function loadRuns() {
    const q = state.packageId ? ('?package_id=' + state.packageId) : '';
    const data = await api(URLS.runs + q);
    const body = document.getElementById('dwRunsBody');
    body.innerHTML = (data.runs || []).map(r => `
      <tr>
        <td>${r.id}</td>
        <td><span class="dw-pill ${r.status === 'success' ? 'dw-pill-ok' : r.status === 'failed' ? 'dw-pill-bad' : 'dw-pill-muted'}">${esc(r.status)}</span></td>
        <td class="small">${esc(r.started_at)}</td>
        <td class="small">${esc(r.finished_at)}</td>
        <td class="small text-danger">${esc((r.error_summary || '').slice(0, 120))}</td>
      </tr>`).join('') || '<tr><td colspan="5" class="text-muted">No runs</td></tr>';
  }

  document.getElementById('dwRefreshRuns').addEventListener('click', loadRuns);

  /* ---------- Schema profile / drop nulls ---------- */
  let lastProfile = null;

  function renderDropCandidates(list) {
    const body = document.getElementById('dwProfileDropsBody');
    if (!list || !list.length) {
      body.innerHTML = '<tr><td colspan="7" class="text-muted text-center">No columns above threshold</td></tr>';
      return;
    }
    body.innerHTML = list.map((c, i) => {
      const notes = [];
      if (c.approximate) notes.push('approx');
      if (c.is_key_like) notes.push('key-like');
      if (c.in_relationship) notes.push('in-rel');
      return `<tr>
        <td><input type="checkbox" class="dw-drop-check" data-idx="${i}" checked></td>
        <td class="dw-mono small">${esc(c.full_name)}</td>
        <td class="dw-mono">${esc(c.column)}</td>
        <td><strong class="text-danger">${esc(String(c.null_pct))}%</strong></td>
        <td class="small">${esc(String(c.scanned_rows))}${c.approximate ? ' / ' + esc(String(c.table_rows)) : ''}</td>
        <td class="small">${esc(c.type_label || '')}</td>
        <td class="small text-muted">${esc(notes.join(', '))}</td>
      </tr>`;
    }).join('');
  }

  function renderRelationships(list) {
    const body = document.getElementById('dwProfileRelsBody');
    if (!list || !list.length) {
      body.innerHTML = '<tr><td colspan="5" class="text-muted text-center">No shared-column relationships found</td></tr>';
      return;
    }
    body.innerHTML = list.map(r => `
      <tr>
        <td class="dw-mono"><strong>${esc(r.column)}</strong></td>
        <td class="dw-mono small">${esc(r.left_table)}</td>
        <td class="dw-mono small">${esc(r.right_table)}</td>
        <td>${esc(String(r.confidence))}</td>
        <td class="small">${esc(r.kind)}${r.key_like ? ' · key' : ''}</td>
      </tr>`).join('');
  }

  function selectedDropColumns() {
    if (!lastProfile) return [];
    const all = lastProfile.drop_candidates || [];
    const out = [];
    document.querySelectorAll('.dw-drop-check:checked').forEach(cb => {
      const c = all[+cb.dataset.idx];
      if (c) out.push({ schema: c.schema, table: c.table, column: c.column });
    });
    return out;
  }

  document.getElementById('dwShowDrops').addEventListener('click', () => {
    document.getElementById('dwShowDrops').classList.add('active');
    document.getElementById('dwShowRels').classList.remove('active');
    document.getElementById('dwProfileDropsWrap').classList.remove('d-none');
    document.getElementById('dwProfileRelsWrap').classList.add('d-none');
  });
  document.getElementById('dwShowRels').addEventListener('click', () => {
    document.getElementById('dwShowRels').classList.add('active');
    document.getElementById('dwShowDrops').classList.remove('active');
    document.getElementById('dwProfileRelsWrap').classList.remove('d-none');
    document.getElementById('dwProfileDropsWrap').classList.add('d-none');
  });
  document.getElementById('dwDropSelectAll').addEventListener('change', () => {
    const on = document.getElementById('dwDropSelectAll').checked;
    document.querySelectorAll('.dw-drop-check').forEach(cb => { cb.checked = on; });
  });

  document.getElementById('dwRunProfile').addEventListener('click', async () => {
    const msg = document.getElementById('dwProfileMsg');
    msg.textContent = 'Scanning tables… (may take a few minutes)';
    msg.className = 'small align-self-center text-muted';
    const data = await api(URLS.schemaProfile, {
      method: 'POST',
      json: {
        null_threshold: +document.getElementById('dwNullThreshold').value || 50,
        force_full: document.getElementById('dwForceFullScan').checked,
      },
    });
    if (!data.success) {
      msg.textContent = data.message || 'Failed';
      msg.className = 'small align-self-center text-danger';
      return;
    }
    lastProfile = data;
    document.getElementById('dwProfTables').textContent = String(data.table_count || 0);
    document.getElementById('dwProfDrops').textContent = String(data.drop_candidate_count || 0);
    document.getElementById('dwProfRels').textContent = String(data.relationship_count || 0);
    renderDropCandidates(data.drop_candidates || []);
    renderRelationships(data.relationships || []);
    msg.textContent = 'Done';
    msg.className = 'small align-self-center text-success';
  });

  async function runDrop(dryRun) {
    const msg = document.getElementById('dwProfileMsg');
    const log = document.getElementById('dwDropLog');
    const cols = selectedDropColumns();
    if (!cols.length) {
      // If no analysis yet / none selected, let server recompute from threshold
      if (!lastProfile) {
        msg.textContent = 'Run Analyze first (or select columns)';
        msg.className = 'small text-danger';
        return;
      }
      msg.textContent = 'No columns selected';
      msg.className = 'small text-danger';
      return;
    }
    if (!dryRun && !confirm('DROP ' + cols.length + ' column(s) from WF source tables? This cannot be undone easily.')) {
      return;
    }
    msg.textContent = dryRun ? 'Dry-run…' : 'Dropping columns…';
    const data = await api(URLS.schemaDropNulls, {
      method: 'POST',
      json: {
        dry_run: !!dryRun,
        columns: cols,
        null_threshold: +document.getElementById('dwNullThreshold').value || 50,
      },
    });
    log.classList.remove('d-none');
    log.textContent = JSON.stringify(data, null, 2);
    msg.textContent = dryRun
      ? ('Dry-run: ' + (data.requested || 0) + ' column(s)')
      : ('Dropped ' + (data.dropped || 0) + ' · failed ' + (data.failed || 0));
    msg.className = 'small align-self-center ' + ((data.failed || 0) ? 'text-danger' : 'text-success');
    if (!dryRun && (data.dropped || 0) > 0) {
      // Refresh analysis
      document.getElementById('dwRunProfile').click();
    }
  }

  document.getElementById('dwDryDropNulls').addEventListener('click', () => runDrop(true));
  document.getElementById('dwDropNulls').addEventListener('click', () => runDrop(false));

  document.getElementById('dwDeployDsLabels').addEventListener('click', async () => {
    const msg = document.getElementById('dwDsLabelMsg');
    const log = document.getElementById('dwDsLabelLog');
    const body = document.getElementById('dwDsLabelMapBody');
    msg.textContent = 'Deploying dim + labeled views (may take several minutes)…';
    msg.className = 'small align-self-center text-muted';
    const data = await api(URLS.datasourceLabels, { method: 'POST', json: {} });
    log.classList.remove('d-none');
    log.textContent = JSON.stringify({
      success: data.success,
      dim: data.dim,
      tables_total: data.tables_total,
      views_created: data.views_created,
      skipped: data.skipped,
      failed: data.failed,
    }, null, 2);
    const map = data.field_mapping || [];
    body.innerHTML = map.length
      ? map.map(r => `
        <tr>
          <td class="dw-mono small">${esc(r.table)}</td>
          <td class="dw-mono">${esc(r.column)}</td>
          <td class="dw-mono">${esc(r.DATASOURCEID || '—')}</td>
          <td>${esc(String(r.hit_ratio == null ? '' : r.hit_ratio))}</td>
          <td class="dw-mono small">${esc(r.label_column || '')}</td>
        </tr>`).join('')
      : '<tr><td colspan="5" class="text-muted text-center">No mappings</td></tr>';
    msg.textContent = data.success
      ? (`OK — views ${data.views_created || 0}, fields ${map.length}`)
      : (data.message || 'Failed');
    msg.className = 'small align-self-center ' + (data.success ? 'text-success' : 'text-danger');
  });

  /* ---------- init ---------- */
  (async function init() {
    await loadProfiles();
    await loadSourceCatalog();
    await refreshPackageSelect();
    refreshStats();
  })();
})();
