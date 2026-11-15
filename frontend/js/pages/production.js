import {
  $, $$, actBtns, comboHTML, confirmBox, confirmDelete, esc, exportFile, fdate, get, guard, initCombos, invalidate, lookups, modal, money, n,
  opts, parseNum, post, put, qs, qty, rangeFilter, setHeader, table, tabs, thisMonth, toast, today,
} from '../core.js';

// ================================================================ PRODUCTION
export async function renderProduction(el, params) {
  setHeader('Production', 'Enter production daily. Materials used are taken out of stock and the manufactured items are added to stock automatically.');
  let tab = params.new === 'bottle' ? 'bottle' : params.tab || (params.new ? 'preform' : 'preform');
  el.innerHTML = '<div class="tabs" data-tabs></div><div data-body></div>';
  const draw = async () => {
    const body = $('[data-body]', el);
    if (tab === 'register') return register(body);
    body.innerHTML = `<div class="panel" data-form></div><div class="panel"><div class="panel-title">Recent ${tab} production<span class="spacer"></span><a class="small" href="#/daily-stock">Daily stock report →</a></div><div data-recent></div></div>`;
    const recent = async () => {
      const rows = await get(`/api/productions?${qs({ production_type: tab, start: new Date(Date.now() - 14 * 864e5).toISOString().slice(0, 10) })}`);
      const t = table($('[data-recent]', body), { rows, search: false, empty: 'No production in the last 14 days.', columns: cols(), actions: () => actBtns(['edit', 'Edit'], ['del', 'Delete', 'del']) });
      t.onAct((a, r) => act(a, r, async () => { await recent(); }));
    };
    await productionForm($('[data-form]', body), { type: tab, onSaved: recent });
    await recent();
  };
  tabs($('[data-tabs]', el), [['preform', '🔹 1. Preform production'], ['bottle', '🍶 2. Bottle production'], ['register', '📋 Production register']], tab, t => { tab = t; draw(); });
  await draw();
  if (params.open) editProduction(+params.open, draw);
}

const cols = () => [
  { key: 'date', label: 'Date', type: 'date' },
  { key: 'production_type', label: 'Type', render: r => r.production_type === 'preform' ? '<span class="badge blue">Preform</span>' : '<span class="badge green">Bottle</span>' },
  { key: 'product', label: 'Manufactured item' },
  { key: 'qty', label: 'Quantity made', type: 'qty', total: true },
  { key: 'inputs_text', label: 'Materials used (out of stock)', cls: 'wrap' },
  { key: 'waste_qty', label: 'Waste', type: 'qty' },
  { key: 'machine', label: 'Machine' }, { key: 'shift', label: 'Shift' },
];

async function act(a, r, after) {
  if (a === 'edit') editProduction(r.id, after);
  if (a === 'del') confirmDelete(`this production entry (${r.product} × ${qty(r.qty)}). Materials will go back into stock and the manufactured quantity will be removed`, `/api/productions/${r.id}`, after);
}

async function register(body) {
  body.innerHTML = '<div class="panel"><div class="row" style="margin-bottom:10px"><div data-range></div><select class="i" style="width:auto" data-type><option value="">Preform & bottle</option><option value="preform">Preform only</option><option value="bottle">Bottle only</option></select></div><div data-t></div></div><div class="grid g2" data-sum></div>';
  let range;
  const load = async () => {
    const [s, e] = range.get();
    const rows = await get(`/api/productions?${qs({ start: s, end: e, production_type: $('[data-type]', body).value })}`);
    const t = table($('[data-t]', body), { rows, exportTitle: 'Production register', exportSubtitle: range.label(), columns: cols(), actions: () => actBtns(['edit', 'Edit'], ['del', 'Delete', 'del']), onRow: r => editProduction(r.id, load) });
    t.onAct((a, r) => act(a, r, load));
    const sum = await get(`/api/reports/production-summary?${qs({ start: s, end: e })}`);
    $('[data-sum]', body).innerHTML = '<div class="panel"><div class="panel-title">Total manufactured</div><div data-a></div></div><div class="panel"><div class="panel-title">Total materials used</div><div data-b></div></div>';
    table($('[data-a]', body), { rows: sum.output, search: false, exportTitle: 'Production summary', columns: [{ key: 'product', label: 'Item' }, { key: 'type', label: 'Type' }, { key: 'entries', label: 'Entries', type: 'qty' }, { key: 'qty', label: 'Quantity', type: 'qty' }, { key: 'waste', label: 'Waste', type: 'qty' }] });
    table($('[data-b]', body), { rows: sum.materials_used, search: false, exportTitle: 'Materials used in production', columns: [{ key: 'product', label: 'Material' }, { key: 'category', label: 'Heading' }, { key: 'qty', label: 'Quantity', type: 'qty' }, { key: 'unit', label: 'Unit' }] });
  };
  range = rangeFilter($('[data-range]', body), { preset: 'month', key: 'prodreg', onChange: load });
  $('[data-type]', body).onchange = load;
  await load();
}

async function editProduction(id, after) {
  const p = await guard(() => get(`/api/productions/${id}`));
  const m = modal({ title: `Edit ${p.production_type} production — ${fdate(p.date)}`, size: 'lg', body: '<div data-f></div>', foot: false });
  await productionForm($('[data-f]', m.el), { type: p.production_type, row: p, onSaved: async () => { m.close(); after && await after(); }, onCancel: () => m.close() });
}

async function productionForm(box, { type, row = null, onSaved, onCancel }) {
  const L = await lookups();
  const stock = await get('/api/products');
  const st = id => { const x = stock.find(y => y.id === +id); return x ? `${qty(x.stock)} ${x.unit} in stock` : ''; };
  const outputs = opts(L.products.filter(p => p.category === type), { keep: row?.product_id });
  const rawOpts = opts(L.products.filter(p => p.category === 'raw'), { sub: p => st(p.id) });
  const preOpts = opts(L.products.filter(p => p.category === 'preform'), { sub: p => st(p.id) });
  const isPre = type === 'preform';
  const inputs = row ? row.inputs : [];
  const preIn = inputs.filter(i => i.category === 'preform');
  const rawIn = inputs.filter(i => i.category !== 'preform');
  const handle = !isPre ? rawIn.find(i => /handle/i.test(i.product)) : null;
  const cap = !isPre ? rawIn.find(i => /cap/i.test(i.product)) : null;
  const otherRaw = isPre ? rawIn : rawIn.filter(i => i !== handle && i !== cap);
  const fixedRow = (label, key, options, item, help) => `<tr data-fixed="${key}"><td class="bold" style="padding-top:10px">${label}</td><td>${comboHTML('product_id', options, item?.product_id || '', 'Choose item…')}</td>
    <td><input class="i num" data-num name="qty" value="${item?.qty || ''}" placeholder="0"></td><td class="muted small" data-st style="padding-top:10px"></td><td class="muted small" style="padding-top:10px">${help || ''}</td></tr>`;
  box.innerHTML = `
    ${row ? '' : `<div class="panel-title">${isPre ? '1. Preform production' : '2. Bottle production'}</div>`}
    <div class="hint">${isPre ? 'Product name → Resin / crush quantity used (taken out of stock) → Total preforms manufactured (added to stock).'
      : 'Product name → Preform quantity, handle quantity (if used), cap quantity (if used) taken out of stock → Total bottles manufactured (added to stock).'}</div>
    <div class="form-grid">
      <label class="f c2">Date<input class="i" type="date" name="date" value="${row ? row.date : today()}"></label>
      <label class="f c4">${isPre ? 'Preform made' : 'Bottle made'} <span class="req">*</span>${comboHTML('out_id', outputs, row?.product_id || '', `Choose ${type}…`)}</label>
      <label class="f c3">Machine${comboHTML('machine_id', [{ value: '', label: '— none —' }, ...opts(L.machines, { keep: row?.machine_id })], row?.machine_id || '', 'Optional')}</label>
      <label class="f c3">Shift<select class="i" name="shift">${['', 'Day', 'Night', 'Morning', 'Evening'].map(s => `<option ${row?.shift === s ? 'selected' : ''}>${s}</option>`).join('')}</select></label>
    </div>
    <div style="margin-top:12px;font-weight:700;font-size:13px">Material used — taken out of stock</div>
    <table class="lines"><thead><tr><th style="width:${isPre ? 0 : 110}px"></th><th style="width:38%">Item</th><th>Quantity used</th><th>Stock</th><th></th></tr></thead><tbody data-in>
      ${isPre ? '' : fixedRow('Preform *', 'preform', preOpts, preIn[0], 'Required') + fixedRow('Handle', 'handle', rawOpts, handle, 'If used') + fixedRow('Caps', 'cap', rawOpts, cap, 'If used')}
    </tbody></table>
    <button type="button" class="btn sm" data-add>+ ${isPre ? 'Add resin / crush / colour' : 'Add other material'}</button>
    <div class="form-grid" style="margin-top:14px;align-items:end">
      <label class="f c3" style="font-size:14px">= Total ${isPre ? 'preforms' : 'bottles'} manufactured <span class="req">*</span><input class="i num" data-num name="qty" style="font-size:18px;font-weight:700" value="${row?.qty || ''}" placeholder="0"></label>
      <label class="f c2">Waste / rejects<input class="i num" data-num name="waste_qty" value="${row?.waste_qty || ''}" placeholder="0"></label>
      <label class="f c5">Notes<input class="i" name="notes" value="${esc(row?.notes || '')}"></label>
      <div class="c2 row end">${onCancel ? '<button class="btn" data-cancel>Cancel</button>' : ''}<button class="btn primary" data-save>${row ? 'Save changes' : 'Save production'}</button></div>
    </div><div class="muted small" data-kg style="margin-top:6px"></div>`;
  const tbody = $('[data-in]', box);
  const addRaw = (i = {}) => {
    const tr = document.createElement('tr');
    tr.innerHTML = `<td>${isPre ? '' : '<span class="muted small">Other</span>'}</td><td>${comboHTML('product_id', isPre ? rawOpts : [...rawOpts, ...preOpts], i.product_id || '', isPre ? 'Resin / crush / colour…' : 'Material…')}</td>
      <td><input class="i num" data-num name="qty" value="${i.qty || ''}" placeholder="0"></td><td class="muted small" data-st style="padding-top:10px"></td><td><button type="button" class="icon-btn del">✕</button></td>`;
    tbody.appendChild(tr);
    initCombos(tr);
    wire(tr);
    $('.del', tr).onclick = () => { tr.remove(); kgInfo(); };
    return tr;
  };
  const wire = tr => {
    const upd = () => { $('[data-st]', tr).textContent = st($('[name=product_id]', tr).value); kgInfo(); };
    $('[name=product_id]', tr).addEventListener('change', upd);
    $('[name=qty]', tr).addEventListener('input', kgInfo);
    upd();
  };
  const kgInfo = () => {
    let kg = 0;
    $$('tr', tbody).forEach(tr => { const p = L.products.find(x => x.id === +$('[name=product_id]', tr).value); if (p && p.unit === 'kg') kg += parseNum($('[name=qty]', tr).value) || 0; });
    $('[data-kg]', box).textContent = isPre && kg ? `Raw material used: ${qty(kg)} kg` : '';
  };
  initCombos(box);
  $$('tr[data-fixed]', tbody).forEach(wire);
  otherRaw.forEach(addRaw);
  if (isPre && !otherRaw.length) addRaw();
  $('[data-add]', box).onclick = () => { const tr = addRaw(); $('[data-combo-input]', tr).focus(); };
  const totalIn = $$('input[name=qty]', box).pop();
  if (!isPre) {
    const preQty = $('tr[data-fixed=preform] [name=qty]', tbody);
    preQty.addEventListener('input', () => {
      if (!totalIn._touched) totalIn.value = preQty.value;
      ['handle', 'cap'].forEach(k => { const r = $(`tr[data-fixed=${k}]`, tbody); if ($('[name=product_id]', r).value && !$('[name=qty]', r)._touched) $('[name=qty]', r).value = preQty.value; });
    });
    ['handle', 'cap'].forEach(k => { const q = $(`tr[data-fixed=${k}] [name=qty]`, tbody); q.addEventListener('input', () => q._touched = true); });
    totalIn.addEventListener('input', () => totalIn._touched = true);
  }
  if (onCancel) $('[data-cancel]', box).onclick = onCancel;
  $('[data-save]', box).onclick = async () => {
    const ins = $$('tr', tbody).map(tr => ({ product_id: +$('[name=product_id]', tr).value || 0, qty: parseNum($('[name=qty]', tr).value) })).filter(i => i.product_id || i.qty);
    if (ins.some(i => !i.product_id)) return toast('Choose the item for every quantity entered', true);
    if (ins.some(i => !(i.qty > 0))) return toast('Enter the quantity used for every material chosen (or remove the line)', true);
    const body = {
      date: $('[name=date]', box).value, production_type: type, product_id: +$('[name=out_id]', box).value || 0, machine_id: +$('[name=machine_id]', box).value || null,
      shift: $('[name=shift]', box).value, qty: parseNum(totalIn.value), waste_qty: parseNum($('[name=waste_qty]', box).value) || 0, notes: $('[name=notes]', box).value, inputs: ins,
    };
    if (!body.product_id) return toast(`Choose the ${type} that was manufactured`, true);
    if (!(body.qty > 0)) return toast('Enter the total quantity manufactured', true);
    $('[data-save]', box).disabled = true;
    try {
      const r = row ? await put(`/api/productions/${row.id}`, body) : await post('/api/productions', body);
      toast(`Saved: ${qty(r.qty)} × ${r.product} added to stock; materials taken out of stock.`);
      invalidate();
      if (!row) await productionForm(box, { type, onSaved, onCancel });
      onSaved && await onSaved(r);
    } catch (e) { toast(e.message, true); $('[data-save]', box).disabled = false; }
  };
}

// ================================================================ RECIPE COSTING
// Two separate manual sheets. Each row: item | expense | production | = expense / production.
// The total of the last column is the cost per unit. Nothing is linked to other screens.
const COST_TABS = [['injection', 'Injection costing (Preforms)'], ['blowing', 'Blowing costing (Bottles)']];
const f4 = v => (Math.round(n(v) * 10000) / 10000).toLocaleString('en-PK', { minimumFractionDigits: 2, maximumFractionDigits: 4 });

export async function renderRecipes(el, params) {
  let tab = params.tab === 'blowing' ? 'blowing' : 'injection';
  const label = () => COST_TABS.find(t => t[0] === tab)[1];
  el.innerHTML = '<div class="tabs" data-tabs></div><div class="panel" data-list></div>';
  const load = async () => {
    setHeader('Recipe Costing', 'Enter each expense and its production by hand. Expense divided by production gives the value per unit, and the total is the cost.',
      `<button class="btn primary" data-new>+ New ${tab === 'injection' ? 'injection (preform)' : 'blowing (bottle)'} sheet</button>`);
    $('[data-new]').onclick = () => costSheetForm({ cost_type: tab }, load);
    const rows = await get(`/api/recipes?cost_type=${tab}`);
    const t = table($('[data-list]', el), {
      rows, exportTitle: label(), empty: `No ${tab === 'injection' ? 'injection (preform)' : 'blowing (bottle)'} costing sheets yet. Click "+ New" above to make one.`,
      columns: [
        { key: 'name', label: 'Sheet', render: r => `<b>${esc(r.name)}</b>` },
        { key: 'items', label: 'Items', type: 'qty', value: r => r.items.length },
        { key: 'total_expense', label: 'Total expense', type: 'money' },
        { key: 'total_per_unit', label: 'Cost per unit', type: 'money', render: r => `<b>${f4(r.total_per_unit)}</b>`, exportValue: r => r.total_per_unit },
        { key: 'updated_at', label: 'Last saved' },
      ],
      onRow: r => costSheetForm(r, load),
      actions: () => actBtns(['edit', 'Open'], ['copy', '⧉ Copy'], ['del', 'Delete', 'del']),
    });
    t.onAct((a, r) => {
      if (a === 'edit') costSheetForm(r, load);
      if (a === 'copy') costSheetForm({ ...r, id: null, name: `${r.name} (copy)` }, load);
      if (a === 'del') confirmDelete(`costing sheet "${r.name}"`, `/api/recipes/${r.id}`, load);
    });
  };
  tabs($('[data-tabs]', el), COST_TABS.map(([k, l]) => [k, (k === 'injection' ? '🔹 ' : '🍶 ') + l]), tab, t => { tab = t; load(); });
  await load();
}

async function costSheetForm(r, after) {
  const defaults = (await get('/api/recipes/defaults')).items;
  const editing = !!r.id;
  const typeLabel = COST_TABS.find(t => t[0] === r.cost_type)?.[1] || COST_TABS[0][1];
  const m = modal({
    title: editing ? `${typeLabel}: ${r.name}` : `New sheet: ${typeLabel}`, size: 'lg',
    body: `<div class="form-grid">
        <label class="f c8">Sheet name <span class="req">*</span><input class="i" name="name" value="${esc(r.name || '')}" placeholder="e.g. 28G preform, November 2026"></label>
        <label class="f c4">Sheet type<select class="i" name="cost_type">${COST_TABS.map(([k, l]) => `<option value="${k}" ${k === r.cost_type ? 'selected' : ''}>${l}</option>`).join('')}</select></label>
      </div>
      <div class="hint" style="margin-top:12px">Type the expense and the production for each item. Value = expense ÷ production. The total at the bottom is the final cost.</div>
      <table class="lines"><thead><tr><th style="width:4%">#</th><th style="width:34%">Item</th><th>Expense (Rs)</th><th>Production</th><th class="right">= Expense ÷ Production</th><th></th></tr></thead>
        <tbody data-items></tbody>
        <tfoot><tr><td></td><td class="bold" style="padding-top:10px">Total</td><td class="amt" data-texp></td><td></td><td class="amt" style="font-size:16px" data-tpu></td><td></td></tr></tfoot></table>
      <div class="row" style="margin-top:6px"><button type="button" class="btn sm" data-add>+ Add item</button><button type="button" class="btn sm" data-copyprod title="Fill the production of the first row into every empty production box">Copy first production to empty rows</button></div>
      <div class="totals-box" style="margin-top:14px"><div class="tr big"><span>Final cost per unit</span><span data-final>0</span></div></div>
      <label class="f" style="margin-top:10px">Notes<textarea class="i" name="notes" rows="2">${esc(r.notes || '')}</textarea></label>`,
    foot: `${editing ? '<button class="btn danger" data-del>Delete</button>' : ''}<button class="btn" data-xlsx>⬇ Excel</button><button class="btn" data-pdf>⬇ PDF</button><span class="spacer"></span><button class="btn" data-x>Cancel</button><button class="btn primary" data-save>Save sheet</button>`,
  });
  const body = $('[data-items]', m.el);
  const renumber = () => $$('tr', body).forEach((tr, i) => { $('[data-n]', tr).textContent = i + 1; });
  const addRow = (it = {}) => {
    const tr = document.createElement('tr');
    tr.innerHTML = `<td class="muted" data-n style="padding-top:10px"></td><td><input class="i" name="iname" value="${esc(it.name || '')}" placeholder="e.g. Electricity"></td>
      <td><input class="i num" data-num name="iexp" value="${it.expense || ''}" placeholder="0"></td>
      <td><input class="i num" data-num name="iprod" value="${it.production || ''}" placeholder="0"></td>
      <td class="amt" data-pu>0.00</td><td><button type="button" class="icon-btn del" title="Remove row">✕</button></td>`;
    body.appendChild(tr);
    $('.del', tr).onclick = () => { tr.remove(); renumber(); calc(); };
    tr.addEventListener('input', calc);
    renumber();
    return tr;
  };
  const read = () => $$('tr', body).map(tr => ({ name: $('[name=iname]', tr).value.trim(), expense: parseNum($('[name=iexp]', tr).value), production: parseNum($('[name=iprod]', tr).value) }));
  const calc = () => {
    let te = 0, tp = 0;
    $$('tr', body).forEach(tr => {
      const e = parseNum($('[name=iexp]', tr).value) || 0, p = parseNum($('[name=iprod]', tr).value) || 0;
      const v = p ? e / p : 0;
      $('[data-pu]', tr).textContent = p ? f4(v) : (e ? 'enter production' : '0.00');
      te += e; tp += v;
    });
    $('[data-texp]', m.el).textContent = money(te);
    $('[data-tpu]', m.el).textContent = f4(tp);
    $('[data-final]', m.el).textContent = 'Rs ' + f4(tp);
  };
  (editing || r.items ? r.items : defaults.map(name => ({ name }))).forEach(addRow);
  calc();
  $('[data-add]', m.el).onclick = () => { $('[name=iname]', addRow()).focus(); };
  $('[data-copyprod]', m.el).onclick = () => {
    const first = $$('[name=iprod]', body).find(i => parseNum(i.value) > 0);
    if (!first) return toast('Enter the production in at least one row first', true);
    $$('[name=iprod]', body).forEach(i => { if (!parseNum(i.value)) i.value = first.value; });
    calc();
  };
  const collect = () => ({ name: $('[name=name]', m.el).value.trim(), cost_type: $('[name=cost_type]', m.el).value, notes: $('[name=notes]', m.el).value, items: read().filter(i => i.name || i.expense || i.production) });
  const exp = fmt => {
    const b = collect();
    const items = b.items.map((i, k) => ({ n: k + 1, name: i.name, expense: i.expense, production: i.production, per_unit: i.production ? i.expense / i.production : 0 }));
    const total = items.reduce((s, i) => s + i.per_unit, 0);
    exportFile(fmt, `${COST_TABS.find(t => t[0] === b.cost_type)[1]}: ${b.name || 'sheet'}`, '', [{
      columns: [{ key: 'n', label: '#', type: 'number' }, { key: 'name', label: 'Item' }, { key: 'expense', label: 'Expense (Rs)', type: 'money' }, { key: 'production', label: 'Production', type: 'qty' }, { key: 'per_unit', label: 'Expense / Production', type: 'number' }],
      rows: items, totals: { name: 'Total (final cost per unit)', expense: items.reduce((s, i) => s + i.expense, 0), per_unit: Math.round(total * 10000) / 10000 },
    }]);
  };
  $('[data-xlsx]', m.el).onclick = () => exp('xlsx');
  $('[data-pdf]', m.el).onclick = () => exp('pdf');
  $('[data-save]', m.el).onclick = async () => {
    const b = collect();
    if (!b.name) return toast('Enter a sheet name', true);
    if (b.items.some(i => Number.isNaN(i.expense) || Number.isNaN(i.production))) return toast('Expense and production must be numbers', true);
    try {
      editing ? await put(`/api/recipes/${r.id}`, b) : await post('/api/recipes', b);
      toast('Costing sheet saved');
      m.close();
      after && after();
    } catch (e) { toast(e.message, true); }
  };
  if (editing) $('[data-del]', m.el).onclick = async () => { if (await confirmDelete(`costing sheet "${r.name}"`, `/api/recipes/${r.id}`, after)) m.close(); };
}
