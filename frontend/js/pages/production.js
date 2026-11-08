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
export async function renderRecipes(el) {
  setHeader('Recipe Costing', 'Cost per unit = materials per unit + every expense head ÷ production quantity. Add your own heads with “Add item”.', '<button class="btn primary" data-new>+ New recipe</button>');
  el.innerHTML = '<div class="panel" data-list></div>';
  const load = async () => {
    const rows = await get('/api/recipes');
    const t = table($('[data-list]', el), {
      rows, exportTitle: 'Recipe costing summary', empty: 'No recipes yet. Click “New recipe” to work out the cost of a preform or bottle.',
      columns: [
        { key: 'name', label: 'Recipe', render: r => `<b>${esc(r.name)}</b>` }, { key: 'product', label: 'Stock item' },
        { key: 'production_qty', label: 'Divided by (production qty)', type: 'qty' },
        { key: 'material_per_unit', label: 'Material / unit', type: 'money' }, { key: 'overhead_per_unit', label: 'Expenses / unit', type: 'money' },
        { key: 'unit_cost', label: 'Final cost / unit', type: 'money', render: r => `<b>${n(r.unit_cost).toFixed(4)}</b>` },
        { key: 'selling_price', label: 'Selling price', type: 'money' },
        { key: 'margin_per_unit', label: 'Profit / unit', type: 'money', render: r => r.margin_per_unit === null ? '' : `<span class="${r.margin_per_unit < 0 ? 'neg' : 'pos'}">${n(r.margin_per_unit).toFixed(4)} (${r.margin_percent}%)</span>` },
        { key: 'updated_at', label: 'Updated' },
      ],
      onRow: r => recipeForm(r, load),
      actions: () => actBtns(['edit', 'Open'], ['del', 'Delete', 'del']),
    });
    t.onAct((a, r) => { if (a === 'edit') recipeForm(r, load); if (a === 'del') confirmDelete(`recipe "${r.name}"`, `/api/recipes/${r.id}`, load); });
  };
  $('[data-new]').onclick = () => recipeForm(null, load);
  await load();
}

async function recipeForm(r, after) {
  const L = await lookups();
  const defaults = (await get('/api/recipes/defaults')).overheads;
  const stock = await get('/api/products');
  const rateOf = id => { const p = stock.find(x => x.id === +id); return p ? (p.valuation_rate || p.last_purchase_rate || 0) : 0; };
  const m = modal({
    title: r ? `Recipe — ${r.name}` : 'New recipe', size: 'xl',
    body: `<div class="form-grid">
        <label class="f c4">Recipe name <span class="req">*</span><input class="i" name="name" value="${esc(r?.name || '')}" placeholder="e.g. 1500ML bottle"></label>
        <label class="f c4">Stock item (optional)${comboHTML('product_id', [{ value: '', label: '— none —' }, ...opts(L.products.filter(p => p.category !== 'raw'), { sub: 'category' })], r?.product_id || '', 'Preform / bottle…')}</label>
        <label class="f c2">Production quantity <span class="req">*</span><input class="i num" data-num name="production_qty" value="${r?.production_qty || ''}" placeholder="e.g. 100000"><small>All expenses are divided by this</small></label>
        <label class="f c2">Selling price / unit<input class="i num" data-num name="selling_price" value="${r?.selling_price || ''}" placeholder="optional"></label>
      </div>
      <div class="row" style="margin:14px 0 6px"><b>A. Materials per unit</b><span class="muted small">quantity per one unit × rate</span></div>
      <table class="lines"><thead><tr><th style="width:38%">Material</th><th>Qty per unit</th><th>Rate (Rs)</th><th class="right">Cost per unit</th><th></th></tr></thead><tbody data-mats></tbody></table>
      <button type="button" class="btn sm" data-addmat>+ Add material</button>
      <div class="row" style="margin:16px 0 6px"><b>B. Expenses ÷ production</b><span class="muted small">total amount ÷ production quantity = value per unit</span><span class="spacer"></span>
        <input class="i" type="month" style="width:150px" data-month value="${thisMonth()}"><button type="button" class="btn sm" data-fill>Fill from this month's expenses & production</button></div>
      <table class="lines"><thead><tr><th style="width:38%">Expense head</th><th>Total amount (Rs)</th><th class="center">÷ production</th><th class="right">= Value per unit</th><th></th></tr></thead><tbody data-ohs></tbody></table>
      <button type="button" class="btn sm" data-addoh>+ Add item</button>
      <div class="row" style="align-items:flex-start;margin-top:16px"><label class="f" style="flex:1">Notes<textarea class="i" name="notes" rows="2">${esc(r?.notes || '')}</textarea></label>
        <div class="totals-box">
          <div class="tr"><span>A. Materials per unit</span><b data-ma>0</b></div>
          <div class="tr"><span>B. Expenses per unit</span><b data-ov>0</b></div>
          <div class="tr big"><span>Final cost per unit</span><span data-uc>0</span></div>
          <div class="tr muted"><span>Cost of full production</span><span data-bc>0</span></div>
          <div class="tr"><span>Profit per unit</span><b data-mg></b></div>
        </div></div>`,
    foot: `${r ? '<button class="btn danger" data-del>Delete</button><button class="btn" data-apply title="Use the final cost as this item\'s stock valuation rate">Use as stock valuation rate</button>' : ''}<button class="btn" data-print>⬇ PDF</button><span class="spacer"></span><button class="btn" data-x>Cancel</button><button class="btn primary" data-save>Save recipe</button>`,
  });
  const mats = $('[data-mats]', m.el), ohs = $('[data-ohs]', m.el);
  const pq = () => parseNum($('[name=production_qty]', m.el).value) || 0;
  const addMat = (x = {}) => {
    const tr = document.createElement('tr');
    tr.innerHTML = `<td>${comboHTML('product_id', opts(L.products, { sub: p => p.category }), x.product_id || '', 'Material…')}</td><td><input class="i num" data-num name="q" value="${x.qty_per_unit ?? ''}" placeholder="0"></td>
      <td><input class="i num" data-num name="rate" value="${x.rate ?? ''}" placeholder="0"></td><td class="amt" data-c>0</td><td><button type="button" class="icon-btn del">✕</button></td>`;
    mats.appendChild(tr);
    initCombos(tr);
    $('[name=product_id]', tr).addEventListener('change', () => { if (!parseNum($('[name=rate]', tr).value)) $('[name=rate]', tr).value = rateOf($('[name=product_id]', tr).value); calc(); });
    $('.del', tr).onclick = () => { tr.remove(); calc(); };
    tr.addEventListener('input', calc);
  };
  const addOh = (x = {}) => {
    const tr = document.createElement('tr');
    tr.innerHTML = `<td><input class="i" name="oname" value="${esc(x.name || '')}" placeholder="e.g. Labour, Moulding, Transport"></td><td><input class="i num" data-num name="oamt" value="${x.total_amount ?? ''}" placeholder="0"></td>
      <td class="center muted" data-div style="padding-top:10px"></td><td class="amt" data-p>0</td><td><button type="button" class="icon-btn del">✕</button></td>`;
    ohs.appendChild(tr);
    $('.del', tr).onclick = () => { tr.remove(); calc(); };
    tr.addEventListener('input', calc);
  };
  const f4 = v => (Math.round(v * 10000) / 10000).toLocaleString('en-PK', { maximumFractionDigits: 4 });
  const calc = () => {
    let ma = 0, ov = 0;
    $$('tr', mats).forEach(tr => { const c = (parseNum($('[name=q]', tr).value) || 0) * (parseNum($('[name=rate]', tr).value) || 0); $('[data-c]', tr).textContent = f4(c); ma += c; });
    $$('tr', ohs).forEach(tr => { const a = parseNum($('[name=oamt]', tr).value) || 0; const p = pq() ? a / pq() : 0; $('[data-div]', tr).textContent = `÷ ${qty(pq())}`; $('[data-p]', tr).textContent = f4(p); ov += p; });
    const uc = ma + ov, sp = parseNum($('[name=selling_price]', m.el).value) || 0;
    $('[data-ma]', m.el).textContent = f4(ma); $('[data-ov]', m.el).textContent = f4(ov); $('[data-uc]', m.el).textContent = 'Rs ' + f4(uc);
    $('[data-bc]', m.el).textContent = 'Rs ' + money(uc * pq());
    $('[data-mg]', m.el).innerHTML = sp ? `<span class="${sp - uc < 0 ? 'neg' : 'pos'}">${f4(sp - uc)} (${((sp - uc) / sp * 100).toFixed(1)}%)</span>` : '<span class="muted">enter selling price</span>';
  };
  initCombos(m.el);
  (r ? r.materials : [{}]).forEach(addMat);
  (r ? r.overheads : defaults.map(name => ({ name, total_amount: '' }))).forEach(addOh);
  $('[data-addmat]', m.el).onclick = () => addMat();
  $('[data-addoh]', m.el).onclick = () => { addOh(); $$('[name=oname]', ohs).pop().focus(); };
  $('[name=production_qty]', m.el).addEventListener('input', calc);
  $('[name=selling_price]', m.el).addEventListener('input', calc);
  $('[data-fill]', m.el).onclick = async () => {
    const s = await guard(() => get(`/api/recipes/suggest?${qs({ month: $('[data-month]', m.el).value, product_id: $('[name=product_id]', m.el).value })}`));
    $$('tr', ohs).forEach(tr => { const hit = s.overheads.find(o => o.name.toLowerCase() === $('[name=oname]', tr).value.trim().toLowerCase()); if (hit) $('[name=oamt]', tr).value = hit.total_amount; });
    if (s.production_qty) $('[name=production_qty]', m.el).value = s.production_qty;
    else if (s.total_production_all_items && await confirmBox(`No production of this item found in that month. Use total production of all items (${qty(s.total_production_all_items)})?`)) $('[name=production_qty]', m.el).value = s.total_production_all_items;
    calc();
    toast('Filled from expenses entered for ' + $('[data-month]', m.el).value);
  };
  calc();
  const collect = () => ({
    name: $('[name=name]', m.el).value.trim(), product_id: +$('[name=product_id]', m.el).value || null, production_qty: pq(), selling_price: parseNum($('[name=selling_price]', m.el).value) || 0,
    notes: $('[name=notes]', m.el).value,
    materials: $$('tr', mats).map(tr => ({ product_id: +$('[name=product_id]', tr).value || null, qty_per_unit: parseNum($('[name=q]', tr).value) || 0, rate: parseNum($('[name=rate]', tr).value) || 0 })).filter(x => x.product_id),
    overheads: $$('tr', ohs).map(tr => ({ name: $('[name=oname]', tr).value.trim(), total_amount: parseNum($('[name=oamt]', tr).value) || 0 })).filter(x => x.name),
  });
  $('[data-save]', m.el).onclick = async () => {
    const b = collect();
    if (!b.name) return toast('Enter a recipe name', true);
    if (!(b.production_qty > 0)) return toast('Enter the production quantity to divide expenses by', true);
    try { r ? await put(`/api/recipes/${r.id}`, b) : await post('/api/recipes', b); toast('Recipe saved'); m.close(); after && after(); } catch (e) { toast(e.message, true); }
  };
  $('[data-print]', m.el).onclick = () => {
    const b = collect();
    const matRows = $$('tr', mats).map(tr => ({ name: $('[data-combo-input]', tr).value, q: parseNum($('[name=q]', tr).value), rate: parseNum($('[name=rate]', tr).value), c: $('[data-c]', tr).textContent }));
    const ohRows = $$('tr', ohs).map(tr => ({ name: $('[name=oname]', tr).value, amt: parseNum($('[name=oamt]', tr).value), div: pq(), per: $('[data-p]', tr).textContent }));
    exportFile('pdf', `Recipe costing — ${b.name}`, `Production quantity: ${qty(pq())}`, [
      { title: 'A. Materials per unit', columns: [{ key: 'name', label: 'Material' }, { key: 'q', label: 'Qty / unit', type: 'number' }, { key: 'rate', label: 'Rate', type: 'number' }, { key: 'c', label: 'Cost / unit' }], rows: matRows },
      { title: 'B. Expenses ÷ production', columns: [{ key: 'name', label: 'Head' }, { key: 'amt', label: 'Total', type: 'money' }, { key: 'div', label: '÷ Production', type: 'qty' }, { key: 'per', label: 'Value / unit' }], rows: ohRows },
      { title: 'Result', columns: [{ key: 'k', label: '' }, { key: 'v', label: 'Rs' }], rows: [{ k: 'Materials per unit', v: $('[data-ma]', m.el).textContent }, { k: 'Expenses per unit', v: $('[data-ov]', m.el).textContent }, { k: 'FINAL COST PER UNIT', v: $('[data-uc]', m.el).textContent }, { k: 'Profit per unit', v: $('[data-mg]', m.el).textContent }] },
    ]);
  };
  if (r) {
    $('[data-del]', m.el).onclick = async () => { if (await confirmDelete(`recipe "${r.name}"`, `/api/recipes/${r.id}`, after)) m.close(); };
    $('[data-apply]', m.el).onclick = async () => {
      if (!r.product_id) return toast('Choose a stock item for this recipe and save first', true);
      const x = await guard(() => post(`/api/recipes/${r.id}/apply-rate`));
      invalidate();
      toast(`Valuation rate of ${r.product} set to ${x.rate}`);
    };
  }
}
