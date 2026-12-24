(function () {
  'use strict';

  const cfgEl = document.getElementById('data-cleansing-config');
  if (!cfgEl) return;

  const config = JSON.parse(cfgEl.textContent);
  const urls = config.urls;

  function csrfToken() {
    const m = document.cookie.match(/csrftoken=([^;]+)/);
    return m ? decodeURIComponent(m[1]) : '';
  }

  async function apiGet(url, params) {
    const u = new URL(url, window.location.origin);
    if (params) Object.keys(params).forEach((k) => u.searchParams.set(k, params[k]));
    const res = await fetch(u.toString(), { credentials: 'same-origin' });
    return res.json();
  }

  async function apiPost(url, body) {
    const res = await fetch(url, {
      method: 'POST',
      credentials: 'same-origin',
      headers: {
        'Content-Type': 'application/json',
        'X-CSRFToken': csrfToken(),
      },
      body: JSON.stringify(body || {}),
    });
    return res.json();
  }

  async function apiPostForm(url, formData) {
    const res = await fetch(url, {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'X-CSRFToken': csrfToken() },
      body: formData,
    });
    return res.json();
  }

  function recordsToTable(records) {
    if (!records || !records.length) {
      return '<p class="text-muted small mb-0">(خالی)</p>';
    }
    const cols = Object.keys(records[0]);
    let html = '<table class="table table-sm table-bordered mb-0"><thead><tr>';
    cols.forEach((c) => { html += `<th>${escapeHtml(c)}</th>`; });
    html += '</tr></thead><tbody>';
    records.forEach((row) => {
      html += '<tr>';
      cols.forEach((c) => {
        const v = row[c];
        html += `<td>${escapeHtml(v == null ? '' : String(v))}</td>`;
      });
      html += '</tr>';
    });
    html += '</tbody></table>';
    return html;
  }

  function escapeHtml(s) {
    return String(s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  let files = [];
  let overview = null;
  let keepColumns = [];
  let nullStats = null;

  function fileLabel(f) {
    return `${f.folder} / ${f.name}  [${f.table}]`;
  }

  function fillFileSelects() {
    const opts = files.map((f) => `<option value="${escapeHtml(f.file_key)}">${escapeHtml(fileLabel(f))}</option>`).join('');
    ['dcBrowseFile', 'dcPrepFile', 'dcLoadFile'].forEach((id) => {
      const el = document.getElementById(id);
      if (el) el.innerHTML = opts;
    });
    const tbody = document.querySelector('#dcFileTableBody') || document.querySelector('#dcFileTable tbody');
    if (tbody) {
      tbody.innerHTML = files.map((f) => (
        `<tr>
          <td>${escapeHtml(f.folder)}</td>
          <td>${escapeHtml(f.name)}</td>
          <td class="dc-mono">${escapeHtml(f.table)}</td>
          <td>${f.size_mb}</td>
          <td><button type="button" class="btn btn-link btn-sm p-0 dc-open-prep" data-key="${escapeHtml(f.file_key)}">Preprocess</button></td>
        </tr>`
      )).join('');
    }
    const tl = document.getElementById('dcTableList');
    if (tl) {
      tl.textContent = files.map((f) => `${f.table} ← ${f.file_key}`).join(' | ') || '(no files)';
    }
    document.querySelectorAll('.dc-open-prep').forEach((btn) => {
      btn.addEventListener('click', () => {
        document.getElementById('dcPrepFile').value = btn.getAttribute('data-key');
        bootstrap.Tab.getOrCreateInstance(document.getElementById('preprocess-tab')).show();
        loadOverview(btn.getAttribute('data-key'));
      });
    });
  }

  function renderBrowseHint(data) {
    const tbody = document.querySelector('#dcFileTableBody') || document.querySelector('#dcFileTable tbody');
    if (!tbody) return;
    if (files.length) return;
    let html = '<tr><td colspan="5"><div class="tan-empty-state small text-muted">';
    if (data.hint) html += escapeHtml(data.hint);
    if (data.locations && data.locations.length) {
      html += '<ul class="mb-0 mt-2">';
      data.locations.forEach((loc) => {
        html += `<li><strong>${escapeHtml(loc.label)}</strong>: ${escapeHtml(loc.path)}`
          + ` — ${loc.exists ? loc.file_count + ' file(s)' : 'missing'}</li>`;
      });
      html += '</ul>';
    }
    html += '</div></td></tr>';
    tbody.innerHTML = html;
  }

  async function refreshFiles() {
    const data = await apiGet(urls.files);
    if (!data.ok) {
      alert(data.error || 'Failed to list files');
      return;
    }
    files = data.files || [];
    fillFileSelects();
    renderBrowseHint(data);
  }

  async function loadOverview(fileKey) {
    if (!fileKey) return;
    const data = await apiGet(urls.overview, { file_key: fileKey });
    if (!data.ok) {
      alert(data.error || 'Overview failed');
      return;
    }
    overview = data.overview;
    keepColumns = (overview.columns || []).slice();
    nullStats = null;
    document.getElementById('dcStatsStatus').textContent = '';
    document.getElementById('dcStatsTable').innerHTML = '';
    document.getElementById('dcPrepMeta').textContent =
      `${overview.name} — ${overview.rows.toLocaleString()} rows × ${overview.cols} cols | table ${overview.table}`;
    document.getElementById('dcTotalCols').textContent = overview.cols;
    document.getElementById('dcOutName').value = `${overview.name.replace(/\.[^.]+$/, '')}_cleaned.csv`;
    renderColumnChecks();
    updateKeepCount();
  }

  function updateKeepCount() {
    document.getElementById('dcKeepCount').textContent = keepColumns.length;
  }

  function filterColsList() {
    if (!overview) return [];
    const q = (document.getElementById('dcColSearch').value || '').trim().toLowerCase();
    let cols = overview.columns || [];
    if (q) {
      const tokens = q.split(/\s+/).filter(Boolean);
      cols = cols.filter((c) => tokens.some((t) => c.toLowerCase().includes(t)));
    }
    return cols.slice(0, 400);
  }

  function renderColumnChecks() {
    const wrap = document.getElementById('dcColumnChecks');
    if (!wrap || !overview) return;
    const keepSet = new Set(keepColumns);
    const cols = filterColsList();
    wrap.innerHTML = cols.map((c) => (
      `<label class="d-block small"><input type="checkbox" class="form-check-input me-1 dc-col-chk" value="${escapeHtml(c)}" ${keepSet.has(c) ? 'checked' : ''}> ${escapeHtml(c)}</label>`
    )).join('') || '<span class="text-muted small">No columns match filter</span>';
    wrap.querySelectorAll('.dc-col-chk').forEach((chk) => {
      chk.addEventListener('change', () => {
        const val = chk.value;
        if (chk.checked) {
          if (!keepColumns.includes(val)) keepColumns.push(val);
        } else {
          keepColumns = keepColumns.filter((x) => x !== val);
        }
        updateKeepCount();
      });
    });
  }

  document.getElementById('dcRefreshFiles')?.addEventListener('click', refreshFiles);

  document.getElementById('dcUploadBtn')?.addEventListener('click', async () => {
    const input = document.getElementById('dcUploadInput');
    const statusEl = document.getElementById('dcUploadStatus');
    if (!input || !input.files || !input.files.length) {
      alert('یک یا چند فایل CSV انتخاب کنید.');
      return;
    }
    if (!urls.upload) {
      alert('Upload URL not configured.');
      return;
    }
    const fd = new FormData();
    Array.from(input.files).forEach((f) => fd.append('files', f));
    fd.append('target', document.getElementById('dcUploadTarget')?.value || 'uploads');
    fd.append('load_to_db', document.getElementById('dcUploadLoadDb')?.checked ? '1' : '0');
    if (statusEl) statusEl.textContent = 'در حال آپلود…';
    const data = await apiPostForm(urls.upload, fd);
    if (!data.ok) {
      if (statusEl) statusEl.textContent = data.error || 'Upload failed';
      alert(data.error || 'Upload failed');
      return;
    }
    const lines = (data.saved || []).map((s) => {
      let t = `${s.file_key} (${s.size_mb} MB)`;
      if (s.load) {
        t += s.load.ok
          ? ` → SQL OK ${s.load.table_name || ''}`
          : ` → SQL: ${s.load.error || 'failed'}`;
      }
      return t;
    });
    if (data.errors && data.errors.length) lines.push('Errors: ' + data.errors.join('; '));
    if (statusEl) statusEl.textContent = lines.join(' | ') || 'Done';
    input.value = '';
    await refreshFiles();
  });
  document.getElementById('dcBrowsePreview')?.addEventListener('click', async () => {
    const key = document.getElementById('dcBrowseFile').value;
    const data = await apiGet(urls.preview, { file_key: key, limit: 50 });
    document.getElementById('dcBrowsePreviewWrap').innerHTML = data.ok
      ? recordsToTable(data.rows)
      : `<p class="text-danger">${escapeHtml(data.error)}</p>`;
  });

  document.getElementById('dcPrepFile')?.addEventListener('change', (e) => loadOverview(e.target.value));

  document.getElementById('dcColSearch')?.addEventListener('input', renderColumnChecks);

  document.getElementById('dcSelectAll')?.addEventListener('click', () => {
    if (overview) keepColumns = overview.columns.slice();
    renderColumnChecks();
    updateKeepCount();
  });
  document.getElementById('dcSelectNone')?.addEventListener('click', () => {
    keepColumns = [];
    renderColumnChecks();
    updateKeepCount();
  });

  document.getElementById('dcPatternDrop')?.addEventListener('click', async () => {
    const key = document.getElementById('dcPrepFile').value;
    const data = await apiPost(urls.pattern, {
      file_key: key,
      pattern: document.getElementById('dcPattern').value,
      mode: document.getElementById('dcPatternMode').value,
    });
    if (!data.ok) { alert(data.error); return; }
    const drop = new Set(data.columns);
    keepColumns = keepColumns.filter((c) => !drop.has(c));
    renderColumnChecks();
    updateKeepCount();
  });

  document.getElementById('dcPatternKeepExcept')?.addEventListener('click', async () => {
    const key = document.getElementById('dcPrepFile').value;
    const data = await apiPost(urls.pattern, {
      file_key: key,
      pattern: document.getElementById('dcPattern').value,
      mode: document.getElementById('dcPatternMode').value,
    });
    if (!data.ok) { alert(data.error); return; }
    const drop = new Set(data.columns);
    keepColumns = (overview.columns || []).filter((c) => !drop.has(c));
    renderColumnChecks();
    updateKeepCount();
  });

  document.getElementById('dcComputeStats')?.addEventListener('click', async () => {
    const key = document.getElementById('dcPrepFile').value;
    document.getElementById('dcStatsStatus').textContent = 'در حال محاسبه…';
    const data = await apiPost(urls.nullStats, { file_key: key });
    if (!data.ok) {
      document.getElementById('dcStatsStatus').textContent = data.error;
      return;
    }
    nullStats = data.stats;
    document.getElementById('dcStatsStatus').textContent = `ردیف کل: ${data.total_rows.toLocaleString()}`;
    document.getElementById('dcStatsTable').innerHTML = recordsToTable(data.stats.slice(0, 30));
  });

  document.getElementById('dcDropEmpty')?.addEventListener('click', () => {
    if (!nullStats || !nullStats.length) {
      alert('اول آمار خالی بودن را محاسبه کنید.');
      return;
    }
    const thr = parseFloat(document.getElementById('dcThreshold').value, 10) || 90;
    const drop = new Set(
      nullStats.filter((r) => r.null_or_blank_pct >= thr).map((r) => r.column_name)
    );
    keepColumns = keepColumns.filter((c) => !drop.has(c));
    renderColumnChecks();
    updateKeepCount();
  });

  document.getElementById('dcExport')?.addEventListener('click', async () => {
    const key = document.getElementById('dcPrepFile').value;
    if (!keepColumns.length) {
      alert('حداقل یک ستون انتخاب کنید.');
      return;
    }
    const data = await apiPost(urls.export, {
      file_key: key,
      keep_columns: keepColumns,
      output_name: document.getElementById('dcOutName').value,
    });
    const el = document.getElementById('dcExportResult');
    if (data.ok) {
      el.innerHTML = `<span class="text-success">ذخیره شد: ${escapeHtml(data.output_key)} (${data.size_mb} MB)</span>`;
      refreshFiles();
    } else {
      el.innerHTML = `<span class="text-danger">${escapeHtml(data.error)}</span>`;
    }
  });

  document.getElementById('dcPrepPreview')?.addEventListener('click', async () => {
    const key = document.getElementById('dcPrepFile').value;
    const data = await apiGet(urls.preview, {
      file_key: key,
      limit: 30,
      columns: keepColumns.join('\n'),
    });
    document.getElementById('dcPrepPreviewWrap').innerHTML = data.ok
      ? recordsToTable(data.rows)
      : `<p class="text-danger">${escapeHtml(data.error)}</p>`;
  });

  document.getElementById('dcRunSql')?.addEventListener('click', async () => {
    const sql = document.getElementById('dcSqlEditor').value;
    document.getElementById('dcQueryError').textContent = '';
    const data = await apiPost(urls.query, { sql });
    if (!data.ok) {
      document.getElementById('dcQueryError').textContent = data.error || 'Query failed';
      document.getElementById('dcQueryResult').innerHTML = '';
      return;
    }
    let note = `${data.count.toLocaleString()} rows`;
    if (data.truncated) note += ' (truncated)';
    document.getElementById('dcQueryError').textContent = note;
    document.getElementById('dcQueryResult').innerHTML = recordsToTable(data.rows);
  });

  refreshFiles().then(() => {
    const prep = document.getElementById('dcPrepFile');
    if (prep && prep.value) loadOverview(prep.value);
  });

  let lastSavedViewId = null;

  async function loadSqlViews() {
    if (!urls.sqlViewsList) return;
    const data = await apiGet(urls.sqlViewsList);
    const el = document.getElementById('dcViewList');
    if (!el || !data.ok) return;
    el.innerHTML = (data.views || []).map((v) => (
      `<div><button type="button" class="btn btn-link btn-sm p-0 dc-load-view" data-id="${v.id}">${escapeHtml(v.name)}</button>`
      + ` ${v.is_published ? '✓' : '—'} ${escapeHtml(v.db_object_name || '')}</div>`
    )).join('') || '(no views saved)';
  }

  document.getElementById('dcViewSave')?.addEventListener('click', async () => {
    const data = await apiPost(urls.sqlViewSave, {
      name: document.getElementById('dcViewName').value,
      db_object_name: document.getElementById('dcViewDbName').value,
      title: document.getElementById('dcViewTitle').value,
      sql_body: document.getElementById('dcViewSql').value,
    });
    document.getElementById('dcViewMsg').textContent = data.ok ? 'Saved.' : (data.error || 'Error');
    if (data.ok) lastSavedViewId = data.id;
    loadSqlViews();
  });

  document.getElementById('dcViewPreview')?.addEventListener('click', async () => {
    const data = await apiPost(urls.sqlViewPreview, { sql_body: document.getElementById('dcViewSql').value });
    document.getElementById('dcViewPreviewTable').innerHTML = data.ok
      ? recordsToTable(data.rows) : `<span class="text-danger">${escapeHtml(data.error)}</span>`;
  });

  document.getElementById('dcViewDeploy')?.addEventListener('click', async () => {
    if (!lastSavedViewId) {
      alert('First save the view definition.');
      return;
    }
    const data = await apiPost(urls.sqlViewDeploy, { id: lastSavedViewId });
    document.getElementById('dcViewMsg').textContent = data.ok
      ? `Deployed: ${data.db_object_name}` : (data.error || 'Error');
    loadSqlViews();
  });

  document.getElementById('sqlviews-tab')?.addEventListener('shown.bs.tab', loadSqlViews);

  function renderRelationalStatus(data) {
    const wrap = document.getElementById('dcRelationalStatus');
    const batchEl = document.getElementById('dcActiveBatch');
    if (batchEl) batchEl.textContent = data.active_batch_id || '(none — run SFTP sync)';
    if (!wrap) return;
    const tables = data.tables || [];
    if (!tables.length) {
      wrap.innerHTML = '<p class="text-muted small mb-0">No relational status (check WF connection).</p>';
      return;
    }
    let html = '<table class="table table-sm table-bordered mb-0"><thead><tr>'
      + '<th>Source CSV</th><th>WF table</th><th>Exists</th><th>Rows</th></tr></thead><tbody>';
    tables.forEach((t) => {
      html += `<tr><td class="dc-mono">${escapeHtml(t.source_file)}</td>`
        + `<td class="dc-mono">${escapeHtml(t.table_name)}</td>`
        + `<td>${t.exists_on_db ? '✓' : '—'}</td>`
        + `<td>${(t.row_count || 0).toLocaleString()}</td></tr>`;
    });
    html += '</tbody></table>';
    const prereq = data.prerequisites || {};
    if (prereq.missing_core && prereq.missing_core.length) {
      html += `<p class="text-warning small mt-2 mb-0">Missing core: ${escapeHtml(prereq.missing_core.join(', '))}</p>`;
    }
    wrap.innerHTML = html;
  }

  async function refreshDbStatus() {
    if (!urls.relationalStatus) return;
    const data = await apiGet(urls.relationalStatus);
    if (data.ok) renderRelationalStatus(data);
    else {
      const wrap = document.getElementById('dcRelationalStatus');
      if (wrap) wrap.innerHTML = `<span class="text-danger">${escapeHtml(data.error || 'Status failed')}</span>`;
    }
  }

  function formatLoadResults(result) {
    if (result.results) {
      return Object.keys(result.results).map((k) => {
        const r = result.results[k];
        const line = r.ok
          ? `${k}: OK rows=${r.rows_read || 0} table=${r.table_name || ''}`
          : `${k}: ${r.error || 'failed'}`;
        return escapeHtml(line);
      }).join('<br>');
    }
    if (result.error) return escapeHtml(result.error);
    if (result.ok) {
      return escapeHtml(`OK — ${result.source || ''} rows=${result.rows_read || 0} → ${result.table_name || ''}`);
    }
    return escapeHtml(JSON.stringify(result));
  }

  document.getElementById('dcRefreshDbStatus')?.addEventListener('click', refreshDbStatus);
  document.getElementById('dbpipeline-tab')?.addEventListener('shown.bs.tab', refreshDbStatus);

  document.getElementById('dcLoadOne')?.addEventListener('click', async () => {
    const key = document.getElementById('dcLoadFile')?.value;
    const el = document.getElementById('dcLoadResult');
    if (!key) { alert('فایل را انتخاب کنید.'); return; }
    el.innerHTML = 'در حال بارگذاری…';
    const data = await apiPost(urls.relationalLoad, { file_key: key });
    el.innerHTML = data.ok
      ? `<span class="text-success">${formatLoadResults(data)}</span>`
      : `<span class="text-danger">${formatLoadResults(data)}</span>`;
    if (data.ok) refreshDbStatus();
  });

  document.getElementById('dcLoadAll')?.addEventListener('click', async () => {
    const el = document.getElementById('dcLoadResult');
    if (!window.confirm('همه CSVهای شناخته‌شده در Processed/ و sftp_inbox/ در SQL بارگذاری شوند؟')) return;
    el.innerHTML = 'در حال بارگذاری…';
    const data = await apiPost(urls.relationalLoad, {
      include_processed: true,
      include_sftp_inbox: true,
    });
    el.innerHTML = data.ok
      ? `<span class="text-success">${data.files_ok}/${data.files_total} OK<br>${formatLoadResults(data)}</span>`
      : `<span class="text-danger">${formatLoadResults(data)}</span>`;
    refreshDbStatus();
  });

  document.getElementById('dcPublishPages')?.addEventListener('click', async () => {
    const el = document.getElementById('dcPublishResult');
    el.innerHTML = 'در حال Deploy و materialize…';
    const data = await apiPost(urls.publishTanPages, {
      skip_views: document.getElementById('dcSkipViews')?.checked || false,
    });
    if (!data.ok) {
      el.innerHTML = `<span class="text-danger">${escapeHtml(data.error || 'Failed')}</span>`;
      return;
    }
    let msg = 'انجام شد.';
    if (data.mat_counts) {
      msg += ' TAN_MAT: ' + Object.entries(data.mat_counts).map(([k, v]) => `${k}=${v}`).join(', ');
    }
    if (data.deployed && data.deployed._materialize_error) {
      msg += ' Materialize warning: ' + data.deployed._materialize_error;
    }
    el.innerHTML = `<span class="text-success">${escapeHtml(msg)}</span>`;
  });
})();
