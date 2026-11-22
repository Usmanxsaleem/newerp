import {
  $, $$, actBtns, api, confirmBox, deliver, esc, fdate, formHTML, get, guard, invalidate, lookups, modal, money, opts, post, put, qty, readForm,
  setHeader, state, table, tabs, toast,
} from '../core.js';

const TYPES = [
  ['auto', 'Sales report (your monthly sales sheet / PDF) — auto-detect'],
  ['products', 'Stock items (with opening quantity & rate)'],
  ['customers', 'Customers (with opening balance)'],
  ['suppliers', 'Suppliers (with opening balance)'],
  ['purchases', 'Purchases (bills)'],
  ['sales', 'Sales (simple template)'],
  ['receipts', 'Receipts from customers'],
  ['payments', 'Payments to suppliers'],
  ['expenses', 'Expenses'],
  ['legacy', 'Old ERP database (erp.db from version 3)'],
];

// ================================================================ DATA IMPORT
export async function renderImport(el) {
  setHeader('Data Import', 'Bring in your past 3 years of Excel data. Every import is previewed first, a backup is taken, and any import can be undone with one click.');
  el.innerHTML = `
    <div class="grid g2">
      <div class="panel"><div class="panel-title">1. Choose what you are importing</div>
        <label class="f">Type of data<select class="i" data-type>${TYPES.map(([v, l]) => `<option value="${v}">${esc(l)}</option>`).join('')}</select></label>
        <div class="drop" data-drop style="margin-top:12px"><div style="font-size:28px">📄</div><b>Drop the Excel / CSV / PDF file here</b><div class="muted small" style="margin:6px 0">or</div>
          <label class="btn primary">Choose file…<input type="file" data-file accept=".xlsx,.xls,.xlsm,.csv,.pdf,.db" hidden></label></div>
        <div class="muted small" style="margin-top:8px">Excel (.xlsx, .xls), CSV, text PDF sales reports, or the old ERP database file.</div>
      </div>
      <div class="panel"><div class="panel-title">Recommended order for past years</div>
        <ol style="margin:0;padding-left:18px;line-height:1.9">
          <li>Stock items — with opening quantity & valuation rate <button class="btn sm" data-tpl="products">Template</button></li>
          <li>Customers & suppliers — with opening balance on the start date <button class="btn sm" data-tpl="customers">Customers</button> <button class="btn sm" data-tpl="suppliers">Suppliers</button></li>
          <li>Purchases (they add stock) <button class="btn sm" data-tpl="purchases">Template</button></li>
          <li>Sales — your monthly sales report works directly, or <button class="btn sm" data-tpl="sales">Template</button></li>
          <li>Receipts & payments not already in the files above <button class="btn sm" data-tpl="receipts">Receipts</button> <button class="btn sm" data-tpl="payments">Payments</button></li>
          <li>Expenses <button class="btn sm" data-tpl="expenses">Template</button></li>
        </ol>
        <div class="muted small" style="margin-top:8px">Import one month or one year at a time and check the customer balances against your records before the next file.</div>
      </div>
    </div>
    <div data-preview></div>
    <div class="panel"><div class="panel-title">Import history</div><div data-hist></div></div>`;
  $$('[data-tpl]', el).forEach(b => b.onclick = async () => deliver(await guard(() => post(`/api/import/templates/${b.dataset.tpl}/file`))));
  const fileIn = $('[data-file]', el), drop = $('[data-drop]', el);
  const go = async f => {
    if (!f) return;
    const fd = new FormData();
    fd.append('file', f);
    fd.append('import_type', $('[data-type]', el).value);
    $('[data-preview]', el).innerHTML = '<div class="panel loading">Reading the file…</div>';
    try {
      const p = await api('/api/import/preview', { method: 'POST', body: fd });
      showPreview(el, p, hist);
    } catch (e) { $('[data-preview]', el).innerHTML = `<div class="errbox">${esc(e.message)}</div>`; }
    fileIn.value = '';
  };
  fileIn.onchange = () => go(fileIn.files[0]);
  drop.ondragover = e => { e.preventDefault(); drop.classList.add('over'); };
  drop.ondragleave = () => drop.classList.remove('over');
  drop.ondrop = e => { e.preventDefault(); drop.classList.remove('over'); go(e.dataTransfer.files[0]); };
  const hist = async () => {
    const rows = await get('/api/import/batches');
    const t = table($('[data-hist]', el), { rows, search: false, empty: 'Nothing imported yet.',
      columns: [{ key: 'committed_at', label: 'Imported on' }, { key: 'filename', label: 'File' }, { key: 'import_type', label: 'Type' },
        { key: 'status', label: 'Status', render: r => r.status === 'imported' ? '<span class="badge green">imported</span>' : `<span class="badge">undone ${esc(r.undone_at || '')}</span>` },
        { key: 'summary', label: 'Result', cls: 'wrap', render: r => esc(Object.entries(r.summary || {}).filter(([k, v]) => !['warnings', 'backup', 'note'].includes(k) && v !== 0 && typeof v !== 'object').map(([k, v]) => `${k.replace(/_/g, ' ')}: ${typeof v === 'number' ? qty(v) : v}`).join(' · ')) }],
      actions: r => r.status === 'imported' ? actBtns(['undo', '↶ Undo']) : '' });
    t.onAct(async (a, r) => {
      if (!await confirmBox(`Undo the import of "${r.filename}"?\n\nEverything this import created will be removed (a backup is taken first). Customers/items that are now used elsewhere are kept.`, { ok: 'Undo import', danger: true })) return;
      const res = await guard(() => post(`/api/import/batches/${r.id}/undo`), 'Import undone');
      invalidate();
      hist();
    });
  };
  await hist();
}

function showPreview(el, p, hist) {
  const box = $('[data-preview]', el);
  const isSales = p.import_type === 'sales', isPur = p.import_type === 'purchases';
  const corrections = {};
  box.innerHTML = `<div class="panel"><div class="panel-title">2. Check before importing — ${esc(p.filename)}<span class="spacer"></span><span class="badge blue">${esc(p.format || p.import_type)}</span></div>
    ${p.already_imported ? `<div class="errbox">This exact file was already imported on ${esc(p.already_imported.committed_at)}. Importing again will be blocked to prevent duplicates.</div>` : ''}
    ${p.duplicates?.length ? `<div class="warnbox">Already in the software: ${p.duplicates.slice(0, 15).map(esc).join(', ')}${p.duplicates.length > 15 ? '…' : ''}. ${['customers', 'suppliers', 'products'].includes(p.import_type) ? 'These will be skipped.' : 'Untick them below if they are duplicates.'}</div>` : ''}
    ${p.warnings?.length ? `<div class="warnbox"><b>${p.warnings.length} thing(s) to check:</b><ul style="margin:6px 0 0;padding-left:18px">${p.warnings.map(w => `<li>${esc(w)}</li>`).join('')}</ul></div>` : '<div class="okbox">No problems found in the file.</div>'}
    <div class="row" style="margin-bottom:10px"><b>${p.records.length}</b> ${p.import_type === 'legacy' ? 'tables' : 'records'}${p.line_count ? ` · ${p.line_count} lines` : ''}${p.report_total ? ` · report total <b>Rs ${money(p.report_total)}</b>` : ''}</div>
    ${isSales || isPur || ['receipts', 'payments', 'expenses'].includes(p.import_type) ? `<div class="row" style="margin-bottom:10px"><label class="f" style="width:260px">Money received / paid goes to<select class="i" data-acc></select></label>
      ${isSales ? '<label class="check" style="align-self:end"><input type="checkbox" data-prev checked> Use "PREV BALANCE" as the customer\'s opening balance (only for customers with no earlier entries)</label>' : ''}</div>` : ''}
    <div data-rows></div>
    <div class="row end" style="margin-top:12px"><button class="btn" data-cancel>Cancel</button><button class="btn primary" data-commit>✓ Import now</button></div></div>`;
  lookups().then(L => { const s = $('[data-acc]', box); if (s) s.innerHTML = opts(L.money_accounts).map(o => `<option value="${o.value}">${esc(o.label)}</option>`).join(''); });
  const rowsBox = $('[data-rows]', box);
  if (isSales) {
    rowsBox.innerHTML = `<div class="tbl-wrap"><table class="t"><thead><tr><th>Import</th><th>#</th><th>Customer</th><th>Date</th><th>Items</th><th class="num">Prev. balance</th><th class="num">Invoice</th><th class="num">Report total</th><th>Status in file</th><th class="num">Received</th></tr></thead><tbody>
      ${p.records.map((r, i) => `<tr><td><input type="checkbox" data-skip="${i}" ${p.duplicates?.includes(r.invoice_no) ? '' : 'checked'}></td><td>${esc(r.invoice_no)}</td><td>${esc(r.customer)}</td>
        <td><input class="i" type="date" data-date="${i}" value="${r.date || ''}" style="width:140px;${r.date ? '' : 'border-color:var(--red);background:var(--red-soft)'}"></td>
        <td class="wrap small">${r.items.map(it => `${esc(it.product)} ${qty(it.rate_per === 'kg' ? it.kg : it.pieces)}${it.rate_per === 'kg' ? 'kg' : ''} × ${qty(it.rate)}`).join('<br>')}${r.charges.map(c => `<br>${esc(c.description)}: ${money(c.amount)}`).join('')}</td>
        <td class="num">${r.previous_balance ? money(r.previous_balance) : ''}</td><td class="num">${money(r.total)}</td><td class="num">${money(r.report_total)}</td>
        <td><span class="badge ${r.status_label === 'RECEIVED' ? 'green' : r.status_label === 'UNKNOWN' ? 'red' : 'amber'}">${esc(r.status_label)}</span></td>
        <td><input class="i num" data-rec="${i}" value="${r.received}" style="width:120px"></td></tr>`).join('')}</tbody></table></div>`;
  } else if (p.import_type === 'legacy') {
    table(rowsBox, { rows: p.records, search: false, columns: [{ key: 'table', label: 'Old table' }, { key: 'count', label: 'Rows', type: 'qty' }] });
    rowsBox.insertAdjacentHTML('afterbegin', '<div class="hint">Old data can only be brought into an empty database. A backup is taken first — restore it to undo.</div>');
  } else {
    const r0 = p.records[0] || {};
    const keys = Object.keys(r0).filter(k => !['row', 'items', 'charges', 'status', 'source_invoice_no'].includes(k));
    const cols = keys.map(k => ({ key: k, label: k.replace(/_/g, ' '), type: typeof r0[k] === 'number' ? 'qty' : 'text' }));
    if (r0.items) cols.splice(3, 0, { key: 'items', label: 'items', cls: 'wrap', render: r => r.items.map(it => `${esc(it.product)} ${qty(it.qty || it.pieces)} × ${qty(it.rate)}`).join('<br>') });
    table(rowsBox, { rows: p.records, columns: cols, pageSize: 200 });
  }
  $$('[data-date]', box).forEach(inp => inp.onchange = () => { corrections[inp.dataset.date] = { ...(corrections[inp.dataset.date] || {}), date: inp.value }; inp.style.cssText = 'width:140px'; });
  $$('[data-rec]', box).forEach(inp => inp.onchange = () => { corrections[inp.dataset.rec] = { ...(corrections[inp.dataset.rec] || {}), received: inp.value }; });
  $$('[data-skip]', box).forEach(inp => inp.onchange = () => { corrections[inp.dataset.skip] = { ...(corrections[inp.dataset.skip] || {}), skip: !inp.checked }; });
  $$('[data-skip]', box).filter(i => !i.checked).forEach(i => { corrections[i.dataset.skip] = { skip: true }; });
  $('[data-cancel]', box).onclick = () => box.innerHTML = '';
  $('[data-commit]', box).onclick = async () => {
    const btn = $('[data-commit]', box); btn.disabled = true; btn.textContent = 'Importing…';
    try {
      const acc = $('[data-acc]', box);
      const r = await post('/api/import/commit', { token: p.token, corrections, use_previous_balance: $('[data-prev]', box)?.checked ?? true, receipts_account_id: acc ? +acc.value : null });
      invalidate();
      const s = r.summary;
      box.innerHTML = `<div class="panel"><div class="panel-title">3. Import complete ✓</div><div class="okbox">${Object.entries(s).filter(([k, v]) => !['warnings', 'opening_changes'].includes(k) && typeof v !== 'object').map(([k, v]) => `${esc(k.replace(/_/g, ' '))}: <b>${typeof v === 'number' ? qty(v) : esc(v)}</b>`).join('<br>')}</div>
        <div class="row"><a class="btn" href="#/customers">Check customer balances</a><a class="btn" href="#/sales">Open sales</a><a class="btn" href="#/dashboard">Dashboard</a></div></div>`;
      toast('Import complete');
      hist();
    } catch (e) { toast(e.message, true); btn.disabled = false; btn.textContent = '✓ Import now'; }
  };
  box.scrollIntoView({ behavior: 'smooth' });
}

// ================================================================ SETTINGS & BACKUP
export async function renderSettings(el, params) {
  setHeader('Settings & Backup', 'Company details, backups, activity log and system information.');
  let tab = params.tab || 'backup';
  el.innerHTML = '<div class="tabs" data-tabs></div><div data-body></div>';
  const draw = async () => {
    const body = $('[data-body]', el);
    if (tab === 'company') {
      const s = await get('/api/settings');
      body.innerHTML = `<div class="panel" style="max-width:760px"><div class="panel-title">Company details (printed on invoices & reports)</div><form>${formHTML([
        { name: 'company_name', label: 'Company name', col: 12 }, { name: 'company_address', label: 'Address', col: 12 }, { name: 'company_phone', label: 'Phone', col: 6 }, { name: 'company_ntn', label: 'NTN / STRN', col: 6 },
        { name: 'invoice_prefix', label: 'Invoice number prefix', col: 4, help: 'e.g. INV- gives INV-0001' }, { name: 'default_gst_rate', label: 'Default GST %', col: 4 }, { name: 'currency', label: 'Currency', col: 4 },
        { name: 'income_tax_rate', label: 'Income tax deducted by customers %', col: 6, help: 'Filled in automatically on a customer receipt when you tick "Income tax deducted". Default 5.5' },
        { name: 'invoice_footer', label: 'Invoice footer text', col: 12 }], s)}</form><div class="row end" style="margin-top:12px"><button class="btn primary" data-save>Save</button></div></div>`;
      $('[data-save]', body).onclick = async () => { await guard(() => put('/api/settings', readForm($('form', body))), 'Saved'); invalidate(); $('#brandName').textContent = $('[name=company_name]', body).value || 'NewERP'; };
    } else if (tab === 'backup') {
      const b = await get('/api/backups');
      body.innerHTML = `<div class="grid g2"><div class="panel"><div class="panel-title">Your data is safe</div>
          <ul style="margin:0;padding-left:18px;line-height:1.8"><li>Every entry is saved to disk the moment you click Save — closing the window or a power cut does not lose saved entries.</li>
          <li>An automatic backup is made when the software starts (at most every 12 hours) and when it closes.</li><li>A backup is also made before every import, undo and restore.</li>
          <li>Copy the backup folder to a USB drive or Google Drive once a week for extra safety.</li></ul>
          <div class="row" style="margin-top:12px"><button class="btn primary" data-now>💾 Back up now</button>${state.desktop ? '<button class="btn" data-open>📂 Open backup folder</button>' : ''}</div>
          <div class="muted small" style="margin-top:10px">Database: ${esc(b.database)}<br>Backups: ${esc(b.folder)}</div></div>
        <div class="panel"><div class="panel-title">Restore</div><div class="warnbox">Restoring replaces ALL current data with the backup. The current data is backed up first, so you can go back.</div>
          <label class="btn">Restore from a backup file…<input type="file" data-restore accept=".db" hidden></label></div></div>
        <div class="panel"><div class="panel-title">Backups on this computer</div><div data-t></div></div>`;
      table($('[data-t]', body), { rows: b.files, search: false, empty: 'No backups yet.', columns: [{ key: 'name', label: 'File' }, { key: 'modified', label: 'Created' }, { key: 'size', label: 'Size', render: r => `${(r.size / 1048576).toFixed(2)} MB` }],
        actions: () => `${state.desktop ? '' : actBtns(['dl', '⬇ Download'])}${actBtns(['restore', '↺ Restore'])}` }).onAct(async (a, r) => {
        if (a === 'dl') location.href = `/api/backups/${encodeURIComponent(r.name)}`;
        if (a === 'restore') {
          if (!await confirmBox(`Restore "${r.name}"?\n\nAll current data will be replaced by this backup. (The current data is backed up first.)`, { ok: 'Restore', danger: true })) return;
          const x = await guard(() => post('/api/backups/restore', { name: r.name }));
          toast(`Restored. Previous data saved as ${x.safety_backup}`);
          invalidate(); draw();
        }
      });
      $('[data-now]', body).onclick = async () => { const x = await guard(() => post('/api/backups')); toast(`Backup created: ${x.filename}`); draw(); };
      const op = $('[data-open]', body); if (op) op.onclick = () => post('/api/open-folder/backups');
      $('[data-restore]', body).onchange = async e => {
        const f = e.target.files[0]; if (!f) return;
        if (!await confirmBox(`Restore from "${f.name}"? All current data will be replaced (current data is backed up first).`, { ok: 'Restore', danger: true })) return;
        const fd = new FormData(); fd.append('file', f);
        try { const r = await fetch('/api/backups/restore-file', { method: 'POST', body: fd }); const d = await r.json(); if (!r.ok) throw new Error(d.detail); toast('Restored'); invalidate(); draw(); } catch (err) { toast(err.message, true); }
      };
    } else if (tab === 'log') {
      body.innerHTML = '<div class="panel"><div class="hint">Every add, edit and delete is recorded here with the date and time — including the old values of edited or deleted entries.</div><div data-t></div></div>';
      const rows = await get('/api/audit-log?limit=1000');
      table($('[data-t]', body), { rows, exportTitle: 'Activity log', columns: [{ key: 'ts', label: 'When' }, { key: 'action', label: 'Action', render: r => `<span class="badge ${r.action === 'delete' ? 'red' : r.action === 'create' ? 'green' : 'blue'}">${esc(r.action)}</span>` }, { key: 'entity', label: 'What' }, { key: 'summary', label: 'Details', cls: 'wrap' }],
        onRow: async r => { const d = await get(`/api/audit-log/${r.id}`); let pretty = d.data_json; try { pretty = JSON.stringify(JSON.parse(d.data_json), null, 2); } catch { } modal({ title: `${d.action} ${d.entity} — ${d.ts}`, size: 'lg', body: `<pre style="white-space:pre-wrap;font-size:12px">${esc(pretty || 'No details')}</pre>` }); } });
    } else {
      const i = await get('/api/system/info');
      body.innerHTML = `<div class="panel" style="max-width:760px"><div class="panel-title">System information</div><dl class="kv">
        <dt>Version</dt><dd>${esc(i.version)}</dd><dt>Database file</dt><dd>${esc(i.database)}</dd><dt>Size</dt><dd>${(i.size / 1048576).toFixed(2)} MB</dd>
        <dt>Database health</dt><dd>${i.integrity === 'ok' ? '<span class="badge green">OK</span>' : `<span class="badge red">${esc(i.integrity)}</span>`}</dd>
        <dt>Backups folder</dt><dd>${esc(i.backups_folder)}</dd><dt>Excel/PDF exports folder</dt><dd>${esc(i.exports_folder)}</dd>
        ${Object.entries(i.counts).map(([k, v]) => `<dt>${esc(k.replace(/_/g, ' '))}</dt><dd>${qty(v)}</dd>`).join('')}</dl>
        ${state.desktop ? '<div class="row" style="margin-top:12px"><button class="btn" data-ex>📂 Open exports folder</button><button class="btn" data-dt>📂 Open data folder</button></div>' : ''}</div>`;
      const ex = $('[data-ex]', body); if (ex) { ex.onclick = () => post('/api/open-folder/exports'); $('[data-dt]', body).onclick = () => post('/api/open-folder/data'); }
    }
  };
  tabs($('[data-tabs]', el), [['backup', '💾 Backup & restore'], ['company', '🏢 Company'], ['log', '🕘 Activity log'], ['system', 'ℹ System']], tab, t => { tab = t; draw(); });
  await draw();
}
