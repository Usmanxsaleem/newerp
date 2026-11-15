// Shared UI toolkit: API calls, formatting, tables, forms, modals, filters, exports.

export const $ = (s, root = document) => root.querySelector(s);
export const $$ = (s, root = document) => [...root.querySelectorAll(s)];
export const esc = v => String(v ?? '').replace(/[&<>"']/g, m => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[m]));

export const state = { desktop: false, lookups: null, health: null };

export async function api(url, opts = {}) {
  const o = { ...opts };
  if (o.body && !(o.body instanceof FormData) && typeof o.body !== 'string') {
    o.body = JSON.stringify(o.body);
    o.headers = { 'Content-Type': 'application/json', ...(o.headers || {}) };
  }
  let r;
  try { r = await fetch(url, o); } catch (e) { throw new Error('Cannot reach the ERP server. Is the NewERP window still open?'); }
  let d = null;
  const ct = r.headers.get('content-type') || '';
  if (ct.includes('application/json')) { try { d = await r.json(); } catch { d = null; } }
  if (!r.ok) {
    let msg = d && d.detail ? d.detail : `Request failed (${r.status})`;
    if (Array.isArray(msg)) msg = msg.map(x => x.msg).join(' ');
    throw new Error(msg);
  }
  return d;
}
export const get = u => api(u);
export const post = (u, b) => api(u, { method: 'POST', body: b ?? {} });
export const put = (u, b) => api(u, { method: 'PUT', body: b });
export const del = u => api(u, { method: 'DELETE' });

export async function lookups(force = false) {
  if (!state.lookups || force) state.lookups = await get('/api/lookups');
  return state.lookups;
}
export const invalidate = () => { state.lookups = null; };

// ---------------------------------------------------------------- formatting
const nf2 = new Intl.NumberFormat('en-PK', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const nfq = new Intl.NumberFormat('en-PK', { maximumFractionDigits: 3 });
export const n = v => Number(v || 0);
export const money = v => (v === null || v === undefined || v === '') ? '' : nf2.format(n(v));
export const qty = v => (v === null || v === undefined || v === '') ? '' : nfq.format(n(v));
export const pkr = v => 'Rs ' + money(v);
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
export function fdate(iso) {
  if (!iso || iso.length < 10) return iso || '';
  if (iso.startsWith('2000-01-01')) return '—';
  const [y, m, d] = iso.slice(0, 10).split('-');
  return `${d}-${MONTHS[+m - 1]}-${y}`;
}
export function fmonth(p) { if (!p) return ''; const [y, m] = p.split('-'); return `${MONTHS[+m - 1]} ${y}`; }
export const today = () => { const d = new Date(); return iso(d); };
export const iso = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
export const thisMonth = () => today().slice(0, 7);
export const balTxt = (v, dr = 'Dr', cr = 'Cr') => n(v) === 0 ? '0.00' : `${money(Math.abs(v))} ${n(v) > 0 ? dr : cr}`;
export const catLabel = c => ({ raw: 'Raw Material', preform: 'Preform', bottle: 'Bottle' }[c] || c);

// ---------------------------------------------------------------- toast
let toastTimer;
export function toast(msg, bad = false) {
  const t = $('#toast');
  t.textContent = msg;
  t.className = 'show' + (bad ? ' bad' : '');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.className = '', bad ? 6500 : 3200);
}
export async function guard(fn, okMsg) {
  try { const r = await fn(); if (okMsg) toast(okMsg); return r; } catch (e) { toast(e.message, true); throw e; }
}

// ---------------------------------------------------------------- modal
export function modal({ title, body = '', size = '', foot = null, onClose }) {
  const back = document.createElement('div');
  back.className = 'modal-back';
  back.innerHTML = `<div class="modal ${size}"><div class="modal-head"><h3>${esc(title)}</h3><button class="icon-btn" data-x title="Close (Esc)">✕</button></div>
    <div class="modal-body">${body}</div>${foot === false ? '' : `<div class="modal-foot">${foot ?? '<button class="btn" data-x>Close</button>'}</div>`}</div>`;
  document.body.appendChild(back);
  let dirty = false, closed = false;
  back.addEventListener('input', () => { dirty = true; });
  const close = () => { if (closed) return; closed = true; back.remove(); document.removeEventListener('keydown', onKey); onClose && onClose(); };
  // Closing by Esc / ✕ / Cancel asks first if something was typed, so a half-filled invoice is not lost by accident.
  const userClose = async () => {
    if (dirty && !await confirmBox('Close without saving? What you typed in this form will be lost.', { ok: 'Close without saving', danger: true, title: 'Unsaved changes' })) return;
    close();
  };
  const onKey = e => { if (e.key === 'Escape' && document.body.lastElementChild === back) { e.stopPropagation(); userClose(); } };
  document.addEventListener('keydown', onKey);
  $$('[data-x]', back).forEach(b => b.onclick = userClose);
  const first = back.querySelector('.modal-body input:not([type=hidden]):not([readonly]), .modal-body select');
  if (first) setTimeout(() => first.focus(), 30);
  return { el: back, body: $('.modal-body', back), foot: $('.modal-foot', back), close };
}

export function confirmBox(message, { ok = 'Yes, continue', danger = false, title = 'Please confirm' } = {}) {
  return new Promise(resolve => {
    const m = modal({ title, size: 'sm', body: `<div style="white-space:pre-line">${esc(message)}</div>`,
      foot: `<button class="btn" data-no>Cancel</button><button class="btn ${danger ? 'danger' : 'primary'}" data-yes>${esc(ok)}</button>`, onClose: () => resolve(false) });
    $('[data-no]', m.el).onclick = () => { m.close(); };
    $('[data-yes]', m.el).onclick = () => { resolve(true); m.close(); };
  });
}

export async function confirmDelete(what, url, after) {
  if (!await confirmBox(`Delete ${what}?\n\nAll balances, stock and reports will be recalculated automatically. A record of the deletion is kept in the Activity Log.`, { ok: 'Delete', danger: true })) return false;
  await guard(() => del(url), 'Deleted');
  invalidate();
  after && await after();
  return true;
}

// ---------------------------------------------------------------- forms
// field: {name,label,type,options,required,step,col,help,placeholder,readonly,value}
export function fieldHTML(f, v) {
  const val = v ?? f.value ?? '';
  const req = f.required ? ' <span class="req">*</span>' : '';
  const col = 'c' + (f.col || 6);
  const help = f.help ? `<small>${f.help}</small>` : '';
  const attrs = `name="${f.name}" ${f.required ? 'required' : ''} ${f.readonly ? 'readonly' : ''} ${f.placeholder ? `placeholder="${esc(f.placeholder)}"` : ''}`;
  let input;
  if (f.type === 'select') {
    input = `<select class="i" ${attrs}>${(f.options || []).map(o => `<option value="${esc(o.value)}" ${String(o.value) === String(val) ? 'selected' : ''}>${esc(o.label)}</option>`).join('')}</select>`;
  } else if (f.type === 'combo') {
    input = comboHTML(f.name, f.options || [], val, f.placeholder || 'Type to search…', f.required);
  } else if (f.type === 'textarea') {
    input = `<textarea class="i" ${attrs}>${esc(val)}</textarea>`;
  } else if (f.type === 'checkbox') {
    return `<label class="check ${col}"><input type="checkbox" name="${f.name}" ${val === true || val === 1 || val === '1' ? 'checked' : ''}> ${esc(f.label)}</label>`;
  } else if (f.type === 'html') {
    return `<div class="${col}">${f.html}</div>`;
  } else if (f.type === 'money' || f.type === 'number') {
    input = `<input class="i num" type="text" inputmode="decimal" data-num ${attrs} value="${esc(val === 0 && !f.showZero ? (f.blankZero ? '' : '0') : val)}">`;
  } else {
    input = `<input class="i" type="${f.type || 'text'}" ${attrs} value="${esc(val)}" ${f.type === 'month' ? 'pattern="\\d{4}-\\d{2}"' : ''}>`;
  }
  return `<label class="f ${col}">${esc(f.label)}${req}${input}${help}</label>`;
}

export function formHTML(fields, values = {}) {
  return `<div class="form-grid">${fields.map(f => fieldHTML(f, values[f.name])).join('')}</div>`;
}

export function readForm(root) {
  const out = {};
  $$('[name]', root).forEach(el => {
    if (el.closest('[data-lines]')) return;
    if (el.type === 'checkbox') out[el.name] = el.checked;
    else if (el.hasAttribute('data-num')) out[el.name] = parseNum(el.value);
    else out[el.name] = el.value.trim();
  });
  return out;
}

export function parseNum(v) {
  if (v === null || v === undefined) return 0;
  const s = String(v).replace(/,/g, '').trim();
  if (s === '') return 0;
  const x = Number(s);
  return Number.isFinite(x) ? x : NaN;
}

// Allow only digits, one dot, minus — reject letters as the client asked.
document.addEventListener('input', e => {
  const el = e.target;
  if (el.matches && el.matches('input[data-num]')) {
    const cleaned = el.value.replace(/[^0-9.,\-]/g, '');
    if (cleaned !== el.value) { el.value = cleaned; toast('Only numbers are allowed in this box', true); }
  }
});

export function formModal({ title, fields, values = {}, submit = 'Save', size = '', onSubmit, intro = '', extraFoot = '', onClose }) {
  const m = modal({ title, size, onClose, body: `${intro}<form>${formHTML(fields, values)}</form>`,
    foot: `${extraFoot}<span class="spacer"></span><button class="btn" data-x>Cancel</button><button class="btn primary" data-save>${esc(submit)}</button>` });
  initCombos(m.el);
  const form = $('form', m.el);
  const save = async () => {
    const data = readForm(form);
    for (const f of fields) {
      if (f.required && (data[f.name] === '' || data[f.name] === null || data[f.name] === undefined)) { toast(`${f.label} is required`, true); return; }
      if ((f.type === 'money' || f.type === 'number') && Number.isNaN(data[f.name])) { toast(`${f.label} must be a number`, true); return; }
    }
    const btn = $('[data-save]', m.el); btn.disabled = true;
    try { await onSubmit(data, m); m.close(); } catch (e) { toast(e.message, true); } finally { btn.disabled = false; }
  };
  $('[data-save]', m.el).onclick = save;
  form.onsubmit = e => { e.preventDefault(); save(); };
  form.addEventListener('keydown', e => { if (e.key === 'Enter' && e.target.tagName === 'INPUT' && !e.target.closest('.combo')) { e.preventDefault(); save(); } });
  return m;
}

// ---------------------------------------------------------------- searchable dropdown
export function comboHTML(name, options, value, placeholder = 'Search…', required = false, extra = '') {
  const sel = options.find(o => String(o.value) === String(value));
  return `<div class="combo" data-combo>
    <input type="hidden" name="${name}" value="${esc(sel ? sel.value : '')}" ${required ? 'required' : ''}>
    <input class="i" data-combo-input placeholder="${esc(placeholder)}" value="${esc(sel ? sel.label : '')}" autocomplete="off" ${extra}>
    <div class="combo-list"></div>
    <script type="application/json">${JSON.stringify(options).replace(/</g, '\\u003c')}</script></div>`;
}

export function initCombos(root, onAdd) {
  $$('[data-combo]', root).forEach(box => {
    if (box._init) return;
    box._init = true;
    const opts = JSON.parse($('script', box).textContent);
    const hidden = $('input[type=hidden]', box), input = $('[data-combo-input]', box), list = $('.combo-list', box);
    let hi = -1, shown = [];
    const render = () => {
      const qv = input.value.trim().toLowerCase();
      shown = opts.filter(o => !qv || (o.label + ' ' + (o.sub || '')).toLowerCase().includes(qv)).slice(0, 80);
      list.innerHTML = shown.map((o, i) => `<div class="combo-item ${i === hi ? 'hi' : ''}" data-i="${i}"><span>${esc(o.label)}</span><small>${esc(o.sub || '')}</small></div>`).join('')
        + (box.dataset.add && qv && !opts.some(o => o.label.toLowerCase() === qv) ? `<div class="combo-item combo-add" data-add>+ Add "${esc(input.value.trim())}"</div>` : '')
        + (!shown.length && !box.dataset.add ? '<div class="combo-item muted">No match</div>' : '');
    };
    const pick = o => {
      hidden.value = o.value; input.value = o.label; box.classList.remove('open');
      hidden.dispatchEvent(new Event('change', { bubbles: true }));
    };
    input.addEventListener('focus', () => { input.select(); hi = -1; render(); box.classList.add('open'); });
    input.addEventListener('input', () => { hi = 0; hidden.value = ''; render(); box.classList.add('open'); });
    input.addEventListener('keydown', e => {
      if (e.key === 'ArrowDown') { hi = Math.min(hi + 1, shown.length - 1); render(); e.preventDefault(); }
      else if (e.key === 'ArrowUp') { hi = Math.max(hi - 1, 0); render(); e.preventDefault(); }
      else if (e.key === 'Enter') { if (shown[hi] || shown.length === 1) { pick(shown[hi] || shown[0]); e.preventDefault(); e.stopPropagation(); } }
      else if (e.key === 'Escape') box.classList.remove('open');
    });
    input.addEventListener('blur', () => setTimeout(() => {
      box.classList.remove('open');
      const sel = opts.find(o => String(o.value) === String(hidden.value));
      if (!sel) {
        const exact = opts.find(o => o.label.toLowerCase() === input.value.trim().toLowerCase());
        if (exact) pick(exact); else if (!box._adding) input.value = '';
      } else input.value = sel.label;
    }, 160));
    list.addEventListener('mousedown', e => {
      e.preventDefault();
      const it = e.target.closest('[data-i]');
      if (it) pick(shown[+it.dataset.i]);
      else if (e.target.closest('[data-add]') && box._onAdd) {
        box._adding = true;
        box.classList.remove('open');
        box._onAdd(input.value.trim()).then(o => { box._adding = false; if (o) { opts.push(o); pick(o); } else input.value = ''; });
      }
    });
    box.setOptions = (newOpts) => { opts.length = 0; opts.push(...newOpts); };
    box.setValue = (v) => { const o = opts.find(x => String(x.value) === String(v)); hidden.value = o ? o.value : ''; input.value = o ? o.label : ''; };
    if (onAdd) { box.dataset.add = '1'; box._onAdd = onAdd; }
  });
}

// ---------------------------------------------------------------- date range filter
export function rangeOf(preset) {
  const d = new Date(); const t = iso(d);
  const y = d.getFullYear(), m = d.getMonth();
  switch (preset) {
    case 'today': return [t, t];
    case 'yesterday': { const x = new Date(d); x.setDate(x.getDate() - 1); return [iso(x), iso(x)]; }
    case '7d': { const x = new Date(d); x.setDate(x.getDate() - 6); return [iso(x), t]; }
    case 'month': return [iso(new Date(y, m, 1)), t];
    case 'lastmonth': return [iso(new Date(y, m - 1, 1)), iso(new Date(y, m, 0))];
    case 'year': return [`${y}-01-01`, t];
    case 'fy': { const fyStart = m >= 6 ? y : y - 1; return [`${fyStart}-07-01`, t]; }
    case 'lastyear': return [`${y - 1}-01-01`, `${y - 1}-12-31`];
    case 'all': return ['', ''];
    default: return ['', ''];
  }
}
const PRESETS = [['today', 'Today'], ['7d', 'Last 7 days'], ['month', 'This month'], ['lastmonth', 'Last month'], ['fy', 'This fiscal year (Jul–Jun)'], ['year', 'This calendar year'], ['lastyear', 'Last year'], ['all', 'All dates'], ['custom', 'Custom dates']];

export function rangeFilter(container, { preset = 'month', onChange, key }) {
  const saved = key && sessionStorage.getItem('range:' + key);
  let st = saved ? JSON.parse(saved) : { preset, start: rangeOf(preset)[0], end: rangeOf(preset)[1] };
  container.innerHTML = `<div class="row"><select class="i" style="width:auto" data-p>${PRESETS.map(([v, l]) => `<option value="${v}" ${v === st.preset ? 'selected' : ''}>${l}</option>`).join('')}</select>
    <input class="i" type="date" data-s style="width:auto" value="${st.start}"> <span class="muted">to</span> <input class="i" type="date" data-e style="width:auto" value="${st.end}"></div>`;
  const p = $('[data-p]', container), s = $('[data-s]', container), e = $('[data-e]', container);
  const fire = () => { if (key) sessionStorage.setItem('range:' + key, JSON.stringify(st)); onChange(st.start, st.end); };
  p.onchange = () => { st.preset = p.value; if (p.value !== 'custom') { [st.start, st.end] = rangeOf(p.value); s.value = st.start; e.value = st.end; } fire(); };
  s.onchange = () => { st = { preset: 'custom', start: s.value, end: e.value }; p.value = 'custom'; fire(); };
  e.onchange = s.onchange;
  return { get: () => [st.start, st.end], fire, label: () => st.start || st.end ? `${fdate(st.start) || 'Start'} to ${fdate(st.end) || 'today'}` : 'All dates' };
}

export const qs = obj => Object.entries(obj).filter(([, v]) => v !== '' && v !== null && v !== undefined).map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join('&');

// ---------------------------------------------------------------- data table
// columns: {key,label,type:'money'|'qty'|'date'|'text'|'balance', render(row)->html, total:bool, cls, exportValue(row)}
export function table(container, { columns, rows, actions, onRow, search = true, exportTitle, exportSubtitle, empty = 'No records yet.', pageSize = 300, sort, footer = true, toolsExtra = '' }) {
  const st = { q: '', sort: sort || null, dir: sort ? -1 : 1, limit: pageSize };
  const colKey = c => c.key;
  const raw = (r, c) => c.value ? c.value(r) : r[c.key];
  const cell = (r, c) => {
    if (c.render) return c.render(r);
    const v = raw(r, c);
    if (c.type === 'money') return money(v);
    if (c.type === 'qty') return qty(v);
    if (c.type === 'date') return fdate(v);
    if (c.type === 'balance') return balTxt(v, c.dr, c.cr);
    return esc(v);
  };
  const isNum = c => ['money', 'qty', 'balance'].includes(c.type);
  const filtered = () => {
    let out = rows;
    if (st.q) {
      const q = st.q.toLowerCase();
      out = out.filter(r => columns.some(c => String(raw(r, c) ?? '').toLowerCase().includes(q)));
    }
    if (st.sort) {
      const c = columns.find(x => colKey(x) === st.sort);
      out = [...out].sort((a, b) => {
        const x = raw(a, c), y = raw(b, c);
        if (isNum(c)) return (n(x) - n(y)) * st.dir;
        return String(x ?? '').localeCompare(String(y ?? ''), undefined, { numeric: true }) * st.dir;
      });
    }
    return out;
  };
  const draw = () => {
    const data = filtered();
    const shown = data.slice(0, st.limit);
    const totals = {};
    columns.forEach(c => { if (c.total) totals[c.key] = data.reduce((s, r) => s + n(raw(r, c)), 0); });
    const hasTotals = footer && Object.keys(totals).length > 0;
    const html = !rows.length ? `<div class="empty">${empty}</div>` : `
      <div class="tbl-wrap"><table class="t"><thead><tr>${columns.map(c => `<th class="${isNum(c) ? 'num' : ''}" data-sort="${c.key}">${esc(c.label ?? c.key)}${st.sort === c.key ? (st.dir > 0 ? ' ▲' : ' ▼') : ''}</th>`).join('')}${actions ? '<th></th>' : ''}</tr></thead>
      <tbody>${shown.map((r, i) => `<tr data-i="${i}" class="${onRow ? 'clickable' : ''}">${columns.map(c => `<td class="${isNum(c) ? 'num' : ''} ${c.cls || ''}">${cell(r, c)}</td>`).join('')}${actions ? `<td class="actions">${actions(r)}</td>` : ''}</tr>`).join('')}</tbody>
      ${hasTotals ? `<tfoot><tr>${columns.map((c, i) => `<td class="${isNum(c) ? 'num' : ''}">${c.total ? (c.type === 'qty' ? qty(totals[c.key]) : c.type === 'balance' ? balTxt(totals[c.key], c.dr, c.cr) : money(totals[c.key])) : (i === 0 ? `Total (${data.length})` : '')}</td>`).join('')}${actions ? '<td></td>' : ''}</tr></tfoot>` : ''}
      </table></div>${data.length > st.limit ? `<div class="center" style="padding:8px"><button class="btn sm" data-more>Show more (${data.length - st.limit} more rows)</button></div>` : ''}`;
    $('[data-body]', container).innerHTML = html;
    $('[data-count]', container).textContent = rows.length ? `${data.length} of ${rows.length}` : '';
    $$('th[data-sort]', container).forEach(th => th.onclick = () => { if (st.sort === th.dataset.sort) st.dir *= -1; else { st.sort = th.dataset.sort; st.dir = 1; } draw(); });
    const more = $('[data-more]', container); if (more) more.onclick = () => { st.limit += 500; draw(); };
    $$('tbody tr', container).forEach(tr => {
      const r = shown[+tr.dataset.i];
      tr._row = r;
      if (onRow) tr.onclick = e => { if (!e.target.closest('button,a,input,select')) onRow(r); };
    });
  };
  container.innerHTML = `<div class="table-tools">${search ? '<input class="i search" placeholder="🔍 Search this list…" data-q>' : ''}<span class="muted small" data-count></span><span class="spacer"></span>${toolsExtra}
    ${exportTitle ? '<button class="btn sm" data-xlsx title="Open in Excel">⬇ Excel</button><button class="btn sm" data-pdf title="Save as PDF">⬇ PDF</button>' : ''}</div><div data-body></div>`;
  if (search) $('[data-q]', container).oninput = e => { st.q = e.target.value; draw(); };
  // Printed / exported sheets always read from the 1st downwards (oldest first) when the list is dated,
  // even though the screen shows the newest entry on top. A column the user clicked to sort is respected.
  const chronoCol = columns[0] && (columns[0].type === 'date' || columns[0].chrono) ? columns[0] : null;
  const chronological = list => list.map((r, i) => [r, i]).sort(([a, i], [b, j]) => {
    const x = String(raw(a, chronoCol) ?? ''), y = String(raw(b, chronoCol) ?? '');
    if (x !== y) return x < y ? -1 : 1;
    if (typeof a.id === 'number' && typeof b.id === 'number' && a.id !== b.id) return a.id - b.id;
    return i - j;
  }).map(([r]) => r);
  const doExport = fmt => {
    const data = !st.sort && chronoCol ? chronological(filtered()) : filtered();
    const cols = columns.filter(c => !c.noExport);
    const totals = {};
    cols.forEach(c => { if (c.total) totals[c.key] = data.reduce((s, r) => s + n(raw(r, c)), 0); });
    exportFile(fmt, typeof exportTitle === 'function' ? exportTitle() : exportTitle, typeof exportSubtitle === 'function' ? exportSubtitle() : (exportSubtitle || ''),
      [{ columns: cols.map(c => ({ key: c.key, label: c.label ?? c.key, type: c.type === 'balance' ? 'money' : (c.type === 'date' ? 'text' : (c.type || 'text')) })),
        rows: data.map(r => Object.fromEntries(cols.map(c => [c.key, c.exportValue ? c.exportValue(r) : (c.type === 'date' ? fdate(raw(r, c)) : raw(r, c))]))),
        totals: Object.keys(totals).length ? totals : null }]);
  };
  if (exportTitle) { $('[data-xlsx]', container).onclick = () => doExport('xlsx'); $('[data-pdf]', container).onclick = () => doExport('pdf'); }
  draw();
  container.addEventListener('click', e => {
    const b = e.target.closest('[data-act]');
    if (!b) return;
    const tr = b.closest('tr');
    if (tr && tr._row && container._onAct) container._onAct(b.dataset.act, tr._row, b);
  });
  return { set: r => { rows = r; draw(); }, onAct: fn => { container._onAct = fn; }, rows: () => filtered() };
}

export const actBtns = (...list) => list.filter(Boolean).map(([act, label, cls = '']) => `<button class="icon-btn ${cls}" data-act="${act}" title="${esc(label)}">${{ edit: '✎', del: '🗑', view: '👁', print: '🖨', ledger: '📒', in: '⬆', out: '⬇' }[act] || esc(label)}</button>`).join('');

// ---------------------------------------------------------------- files
export async function exportFile(format, title, subtitle, sections) {
  const r = await guard(() => post('/api/export', { format, title, subtitle, sections }));
  deliver(r);
}
export function deliver(r) {
  if (r.opened) { toast(`Opened. File saved in: ${r.path}`); return; }
  const a = document.createElement('a');
  a.href = r.url + (r.url.endsWith('.pdf') ? '?inline=1' : '');
  if (r.url.endsWith('.pdf')) a.target = '_blank'; else a.download = r.filename;
  document.body.appendChild(a); a.click(); a.remove();
}

// ---------------------------------------------------------------- page chrome
export function setHeader(title, subtitle = '', actionsHTML = '') {
  $('#title').textContent = title;
  $('#subtitle').textContent = subtitle;
  $('#topActions').innerHTML = actionsHTML;
  document.title = `${title} — NewERP`;
}

export function tabs(container, list, active, onSwitch) {
  container.innerHTML = list.map(([k, l]) => `<button class="tab ${k === active ? 'active' : ''}" data-tab="${k}">${l}</button>`).join('');
  $$('[data-tab]', container).forEach(b => b.onclick = () => { $$('[data-tab]', container).forEach(x => x.classList.toggle('active', x === b)); onSwitch(b.dataset.tab); });
}

export function opts(list, { label = 'name', value = 'id', sub, blank, activeOnly = true, keep } = {}) {
  const out = list.filter(x => !activeOnly || x.active === undefined || x.active || String(x[value]) === String(keep))
    .map(x => ({ value: x[value], label: typeof label === 'function' ? label(x) : x[label], sub: sub ? (typeof sub === 'function' ? sub(x) : x[sub]) : '' }));
  return blank !== undefined ? [{ value: '', label: blank }, ...out] : out;
}

export const statusBadge = s => s ? `<span class="badge ${s === 'Paid' ? 'green' : s === 'Unpaid' ? 'red' : s === 'Return' ? 'blue' : 'amber'}">${esc(s)}</span>` : '';
