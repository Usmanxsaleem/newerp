import {
  $, $$, actBtns, catLabel, comboHTML, confirmDelete, esc, exportFile, fdate, formModal, get, guard, initCombos, invalidate, lookups, modal, money,
  opts, parseNum, post, put, qs, qty, rangeFilter, setHeader, table, tabs, toast, today,
} from '../core.js';

const CATS = [['raw', 'Raw Material'], ['preform', 'Preforms'], ['bottle', 'Bottles']];

export function productForm(row, after, defaults = {}) {
  return new Promise(resolve => {
    const editing = row && row.id;
    const v = editing ? { ...row, opening_date: row.opening_date === '2000-01-01' ? '' : row.opening_date } : { category: 'raw', unit: 'pcs', active: true, opening_date: today(), ...defaults };
    formModal({
      title: editing ? `Edit item — ${row.name}` : 'Add stock item', onClose: () => resolve(null),
      fields: [
        { name: 'name', label: 'Item name', required: true, col: 8 },
        { name: 'category', label: 'Heading', type: 'select', col: 4, options: CATS.map(([value, label]) => ({ value, label })) },
        { name: 'unit', label: 'Unit', type: 'select', col: 3, options: ['pcs', 'kg', 'bag', 'roll', 'carton', 'litre', 'dozen'].map(x => ({ value: x, label: x })) },
        { name: 'weight_grams', label: 'Weight per piece (grams)', type: 'number', col: 3, help: 'For preforms/bottles: lets the ERP convert pieces to kg.' },
        { name: 'valuation_rate', label: 'Valuation rate (Rs per unit)', type: 'money', col: 3, help: 'Used in Inventory & Valuation: quantity × this rate.' },
        { name: 'sale_rate', label: 'Usual sale rate', type: 'money', col: 3, help: 'Optional — fills in the invoice.' },
        { name: 'opening_qty', label: 'Opening stock quantity', type: 'number', col: 4, help: 'Stock you already had before using this software.' },
        { name: 'opening_date', label: 'Opening stock date', type: 'date', col: 4 },
        { name: 'reorder_level', label: 'Low-stock alert below', type: 'number', col: 4 },
        { name: 'notes', label: 'Notes', type: 'textarea', col: 12 },
        { name: 'active', label: 'Active (show in dropdowns)', type: 'checkbox', col: 12 },
      ],
      values: v,
      onSubmit: async d => {
        const r = editing ? await put(`/api/products/${row.id}`, d) : await post('/api/products', d);
        invalidate();
        toast(editing ? 'Item updated' : 'Item added');
        resolve(editing ? { id: row.id } : r);
        after && await after();
      },
    });
  });
}

export async function stockMoveForm({ productId = null, direction = 'out', row = null, after } = {}) {
  const L = await lookups();
  const products = await get('/api/products');
  const editing = row && row.id;
  const v = editing ? row : { date: today(), product_id: productId || '', direction, qty: '', reason: direction === 'out' ? 'Dispatch to customer' : 'Received', reference: '', customer_id: '' };
  const reasons = ['Dispatch to customer', 'Damage / Wastage', 'Physical count correction', 'Sample / Free', 'Return from customer', 'Received', 'Opening stock adjustment', 'Other'];
  const m = formModal({
    title: editing ? 'Edit stock in / out' : (v.direction === 'out' ? 'Stock OUT (take out of stock)' : 'Stock IN (add to stock)'), size: 'lg',
    intro: '<div class="hint">Use Stock OUT after dispatching goods for an invoice (sales do not reduce stock by themselves). Use Stock IN for returns or corrections.</div>',
    fields: [
      { name: 'direction', label: 'Direction', type: 'select', col: 3, options: [{ value: 'out', label: '⬇ Stock OUT' }, { value: 'in', label: '⬆ Stock IN' }] },
      { name: 'date', label: 'Date', type: 'date', required: true, col: 3 },
      { name: 'product_id', label: 'Item', type: 'combo', required: true, col: 6, options: opts(L.products, { sub: p => { const x = products.find(y => y.id === p.id); return x ? `${catLabel(p.category)} · in stock ${qty(x.stock)} ${p.unit}` : ''; }, keep: v.product_id }) },
      { name: 'qty', label: 'Quantity', type: 'number', required: true, col: 3 },
      { name: 'reason', label: 'Reason', type: 'select', col: 4, options: reasons.map(x => ({ value: x, label: x })) },
      { name: 'reference', label: 'Reference (invoice #, gate pass…)', col: 5 },
      { name: 'customer_id', label: 'Customer (for dispatch)', type: 'combo', col: 6, options: [{ value: '', label: '— none —' }, ...opts(L.customers, { keep: v.customer_id })] },
      { name: 'notes', label: 'Notes', col: 6 },
    ],
    values: v,
    onSubmit: async d => {
      if (!(d.qty > 0)) throw new Error('Enter a quantity more than zero');
      d.product_id = +d.product_id; d.customer_id = d.customer_id ? +d.customer_id : null;
      const r = editing ? await put(`/api/stock-adjustments/${row.id}`, d) : await post('/api/stock-adjustments', d);
      toast(editing ? 'Updated' : `Saved. Stock now: ${qty(r.stock_after)}`);
      after && await after();
    },
  });
  if (!reasons.includes(v.reason) && v.reason) { const sel = $('[name=reason]', m.el); sel.insertAdjacentHTML('beforeend', `<option>${esc(v.reason)}</option>`); sel.value = v.reason; }
  return m;
}

export async function stockCard(p) {
  const m = modal({ title: `Stock card — ${p.name}`, size: 'xl', body: '<div class="row" data-range style="margin-bottom:10px"></div><div data-t></div>' });
  const load = async (s, e) => {
    const d = await get(`/api/products/${p.id}/card?${qs({ start: s, end: e })}`);
    const rows = (s ? [{ date: s, memo: 'Opening balance', in: 0, out: 0, balance: d.opening, source: '' }] : []).concat(d.rows);
    table($('[data-t]', m.el), {
      rows, exportTitle: `Stock card — ${p.name}`, search: true,
      columns: [
        { key: 'date', label: 'Date', type: 'date' },
        { key: 'source', label: 'Type', render: r => ({ opening: 'Opening', purchase: 'Purchase', purchase_return: 'Purchase return', production_out: 'Produced', production_in: 'Used in production', stock_in: 'Stock in', stock_out: 'Stock out' }[r.source] || '') },
        { key: 'memo', label: 'Details', cls: 'wrap' },
        { key: 'in', label: 'In', type: 'qty', total: true, render: r => r.in ? qty(r.in) : '' },
        { key: 'out', label: 'Out', type: 'qty', total: true, render: r => r.out ? qty(r.out) : '' },
        { key: 'balance', label: `Balance (${p.unit})`, type: 'qty', render: r => `<b>${qty(r.balance)}</b>` },
      ],
    });
  };
  rangeFilter($('[data-range]', m.el), { preset: 'all', onChange: load }).fire();
}

// ================================================================ STOCKS page
export async function renderStocks(el, params) {
  setHeader('Stocks', 'Raw material, preforms and bottles with their present quantity. Add items, take stock in or out, and see every movement.',
    `<button class="btn" data-in>⬆ Stock IN</button><button class="btn" data-out>⬇ Stock OUT</button><button class="btn primary" data-add>+ Add item</button>`);
  let tab = params.tab || 'raw';
  el.innerHTML = '<div class="tabs" data-tabs></div><div class="panel" data-body></div>';
  const load = async () => {
    const body = $('[data-body]', el);
    if (tab === 'moves') {
      body.innerHTML = '<div class="row" style="margin-bottom:10px" data-range></div><div data-t></div>';
      const r = rangeFilter($('[data-range]', body), { preset: 'month', key: 'stockmoves', onChange: async (s, e) => {
        const rows = await get(`/api/stock-adjustments?${qs({ start: s, end: e })}`);
        const t = table($('[data-t]', body), {
          rows, exportTitle: 'Stock in / out register', exportSubtitle: r.label(),
          columns: [
            { key: 'date', label: 'Date', type: 'date' },
            { key: 'direction', label: 'In/Out', render: x => x.direction === 'in' ? '<span class="badge green">IN</span>' : '<span class="badge red">OUT</span>' },
            { key: 'product', label: 'Item' }, { key: 'category', label: 'Heading', render: x => catLabel(x.category) },
            { key: 'qty', label: 'Quantity', type: 'qty' }, { key: 'unit', label: 'Unit' },
            { key: 'reason', label: 'Reason' }, { key: 'reference', label: 'Reference' }, { key: 'customer', label: 'Customer' }, { key: 'notes', label: 'Notes' },
          ],
          actions: () => actBtns(['edit', 'Edit'], ['del', 'Delete', 'del']),
        });
        t.onAct((a, x) => {
          if (a === 'edit') stockMoveForm({ row: x, after: load });
          if (a === 'del') confirmDelete(`this stock ${x.direction} of ${qty(x.qty)} ${x.product}`, `/api/stock-adjustments/${x.id}`, load);
        });
      } });
      r.fire();
      return;
    }
    const rows = (await get(`/api/products?category=${tab}`));
    const totalValue = rows.reduce((s, r) => s + r.value, 0);
    body.innerHTML = `<div class="row" style="margin-bottom:8px"><b>${CATS.find(c => c[0] === tab)[1]}</b><span class="muted">— ${rows.filter(r => r.active).length} items · value Rs ${money(totalValue)}</span></div><div data-t></div>`;
    const t = table($('[data-t]', body), {
      rows, exportTitle: `Stock — ${CATS.find(c => c[0] === tab)[1]}`, exportSubtitle: `As on ${fdate(today())}`,
      columns: [
        { key: 'name', label: 'Item', render: r => `<b>${esc(r.name)}</b>${r.active ? '' : ' <span class="badge">inactive</span>'}${r.low ? ' <span class="badge red">low</span>' : ''}` },
        { key: 'stock', label: 'Present quantity', type: 'qty', render: r => `<b class="${r.stock < 0 ? 'neg' : ''}">${qty(r.stock)}</b>`, total: true },
        { key: 'unit', label: 'Unit' },
        { key: 'kg', label: 'Approx. kg', type: 'qty', value: r => r.unit === 'kg' ? r.stock : (r.weight_grams ? r.stock * r.weight_grams / 1000 : null), render: r => r.unit === 'kg' ? '' : (r.weight_grams ? qty(r.stock * r.weight_grams / 1000) : '') },
        { key: 'valuation_rate', label: 'Rate', type: 'money' },
        { key: 'value', label: 'Value (Rs)', type: 'money', total: true },
        { key: 'last_purchase_rate', label: 'Last purchase rate', type: 'money' },
        { key: 'reorder_level', label: 'Alert below', type: 'qty' },
      ],
      onRow: r => stockCard(r),
      actions: () => actBtns(['in', 'Stock IN'], ['out', 'Stock OUT'], ['ledger', 'Stock card'], ['edit', 'Edit'], ['del', 'Delete', 'del']),
    });
    t.onAct((a, r) => {
      if (a === 'in' || a === 'out') stockMoveForm({ productId: r.id, direction: a, after: load });
      if (a === 'ledger') stockCard(r);
      if (a === 'edit') productForm(r, load);
      if (a === 'del') confirmDelete(`item "${r.name}"`, `/api/products/${r.id}`, load);
    });
  };
  tabs($('[data-tabs]', el), [...CATS.map(([k, l]) => [k, (k === 'raw' ? '🧪 ' : k === 'preform' ? '🔹 ' : '🍶 ') + l]), ['moves', '↕ Stock in / out history']], tab, t => { tab = t; load(); });
  $('[data-add]').onclick = () => productForm(null, load, { category: tab === 'moves' ? 'raw' : tab, unit: tab === 'raw' ? 'kg' : 'pcs' });
  $('[data-in]').onclick = () => stockMoveForm({ direction: 'in', after: load });
  $('[data-out]').onclick = () => stockMoveForm({ direction: 'out', after: load });
  await load();
}

// ================================================================ INVENTORY & VALUATION
export async function renderInventory(el) {
  setHeader('Inventory & Valuation', 'What stock we own right now: quantity × the rate you enter = value. Change any rate directly in the table.');
  el.innerHTML = `<div class="panel"><div class="row"><label class="f" style="width:200px">Value as on<input class="i" type="date" data-asof value="${today()}"></label>
    <span class="spacer"></span><button class="btn sm" data-xlsx>⬇ Excel</button><button class="btn sm" data-pdf>⬇ PDF</button></div></div><div class="grid g4" data-cards></div><div data-sections></div>`;
  let data;
  const load = async () => {
    const asof = $('[data-asof]', el).value;
    data = await get(`/api/reports/stock-valuation?${qs({ as_of: asof })}`);
    $('[data-cards]', el).innerHTML = CATS.map(([k, l]) => `<div class="card"><div class="label">${l}</div><div class="value">Rs ${money(data.totals[k])}</div></div>`).join('')
      + `<div class="card" style="border-color:var(--primary)"><div class="label">Total stock we own</div><div class="value">Rs ${money(data.total_value)}</div></div>`;
    $('[data-sections]', el).innerHTML = CATS.map(([k, l]) => {
      const items = data.items.filter(i => i.category === k && (i.active || i.qty));
      return `<div class="panel"><div class="panel-title">${l}<span class="spacer"></span><span class="muted small">${items.length} items</span></div>
        ${items.length ? `<div class="tbl-wrap"><table class="t"><thead><tr><th>Item</th><th class="num">Quantity</th><th>Unit</th><th class="num" style="width:160px">Rate (Rs) — editable</th><th class="num">Value (Rs)</th></tr></thead><tbody>
        ${items.map(i => `<tr><td>${esc(i.name)}</td><td class="num">${qty(i.qty)}</td><td>${esc(i.unit)}</td>
          <td class="num"><input class="i num" style="width:130px" data-rate="${i.id}" value="${i.rate}" ${asof !== today() ? 'title="Rates are current rates; past values use today\'s rate"' : ''}></td>
          <td class="num bold" data-val="${i.id}">${money(i.value)}</td></tr>`).join('')}</tbody>
        <tfoot><tr><td>Total ${l}</td><td></td><td></td><td></td><td class="num">${money(data.totals[k])}</td></tr></tfoot></table></div>` : '<div class="muted small">No items.</div>'}</div>`;
    }).join('');
    $$('[data-rate]', el).forEach(inp => {
      inp.setAttribute('data-num', '');
      inp.addEventListener('change', async () => {
        const v = parseNum(inp.value);
        if (Number.isNaN(v) || v < 0) { toast('Enter a valid rate', true); return; }
        await guard(() => put(`/api/products/${inp.dataset.rate}/rate`, { valuation_rate: v }), 'Rate saved');
        invalidate();
        load();
      });
    });
  };
  const exp = fmt => exportFile(fmt, 'Inventory & Valuation', `As on ${fdate($('[data-asof]', el).value)}`, CATS.map(([k, l]) => ({
    title: l, columns: [{ key: 'name', label: 'Item' }, { key: 'qty', label: 'Quantity', type: 'qty' }, { key: 'unit', label: 'Unit' }, { key: 'rate', label: 'Rate', type: 'money' }, { key: 'value', label: 'Value', type: 'money' }],
    rows: data.items.filter(i => i.category === k && (i.active || i.qty)), totals: { name: `Total ${l}`, value: data.totals[k] },
  })).concat([{ title: 'Grand total', columns: [{ key: 'name', label: 'Description' }, { key: 'value', label: 'Value', type: 'money' }], rows: [{ name: 'Total stock we own', value: data.total_value }] }]));
  $('[data-asof]', el).onchange = load;
  $('[data-xlsx]', el).onclick = () => exp('xlsx');
  $('[data-pdf]', el).onclick = () => exp('pdf');
  await load();
}

// ================================================================ DAILY STOCK REPORT
export async function renderDailyStock(el) {
  setHeader('Daily Stock Report', 'Preforms made & used, bottles made & sold, raw material used in production — for any day or period.');
  el.innerHTML = `<div class="panel"><div class="row"><label class="f">From<input class="i" type="date" data-s value="${today()}"></label><label class="f">To<input class="i" type="date" data-e value="${today()}"></label>
    <div class="row" style="align-self:flex-end"><button class="btn sm" data-d="-1">◀ Previous day</button><button class="btn sm" data-d="0">Today</button><button class="btn sm" data-d="1">Next day ▶</button></div>
    <span class="spacer"></span><div class="row" style="align-self:flex-end"><button class="btn" data-xlsx>⬇ Excel</button><button class="btn" data-pdf>⬇ PDF</button></div></div></div>
    <div class="grid g4" data-cards></div><div data-body></div>`;
  let data;
  const S = $('[data-s]', el), E = $('[data-e]', el);
  const COLS = [
    { key: 'product', label: 'Item' }, { key: 'unit', label: 'Unit' },
    { key: 'opening', label: 'Opening', type: 'qty' }, { key: 'purchased', label: 'Purchased', type: 'qty' }, { key: 'produced', label: 'Produced', type: 'qty' },
    { key: 'used_in_production', label: 'Used in production', type: 'qty' }, { key: 'stock_in', label: 'Stock in', type: 'qty' }, { key: 'stock_out', label: 'Stock out / dispatch', type: 'qty' },
    { key: 'sold_pieces', label: 'Sold (invoiced pcs)', type: 'qty' }, { key: 'closing', label: 'Closing', type: 'qty' },
  ];
  const load = async () => {
    if (E.value < S.value) E.value = S.value;
    data = await get(`/api/reports/daily-stock?${qs({ start: S.value, end: E.value })}`);
    const sm = data.summary;
    $('[data-cards]', el).innerHTML = `
      <div class="card"><div class="label">Preforms manufactured</div><div class="value">${qty(sm.preform_produced)}</div><div class="sub">Used for bottles: ${qty(sm.preform_used)}</div></div>
      <div class="card"><div class="label">Bottles manufactured</div><div class="value">${qty(sm.bottles_produced)}</div></div>
      <div class="card"><div class="label">Bottles sold (invoiced)</div><div class="value">${qty(sm.bottles_sold)}</div><div class="sub">Dispatched (stock out): ${qty(sm.bottles_dispatched)}</div></div>
      <div class="card"><div class="label">Raw material used</div><div class="value">${qty(sm.raw_used_kg)} kg</div><div class="sub">${sm.raw_used_pcs ? `+ ${qty(sm.raw_used_pcs)} pcs (caps, handles…) · ` : ''}Purchased: ${qty(sm.raw_purchased_kg)} kg</div></div>`;
    const body = $('[data-body]', el);
    body.innerHTML = CATS.map(([k, l]) => `<div class="panel"><div class="panel-title">${l}</div><div data-cat="${k}"></div></div>`).join('')
      + `<div class="panel"><div class="panel-title">${esc(data.productions_label)} — raw material used</div><div data-prod></div></div>`;
    CATS.forEach(([k]) => {
      const rows = data.rows.filter(r => r.category === k && (r.opening || r.purchased || r.produced || r.used_in_production || r.stock_in || r.stock_out || r.sold_pieces || r.closing));
      table($(`[data-cat="${k}"]`, body), { rows, search: false, columns: COLS.map(c => ({ ...c, total: c.type === 'qty' && !['opening', 'closing'].includes(c.key) })), empty: 'No stock or movement.' });
    });
    const prodRows = data.productions.flatMap(p => p.inputs.map((i, n) => ({ date: n ? '' : p.date, output: n ? '' : `${p.product} — ${qty(p.qty)} ${p.unit}`, machine: n ? '' : (p.machine || ''), input: i.product, qty: i.qty, unit: i.unit })));
    table($('[data-prod]', body), { rows: prodRows, search: false, empty: 'No production entered.', columns: [
      { key: 'date', label: 'Date', type: 'date' }, { key: 'output', label: 'Manufactured' }, { key: 'machine', label: 'Machine' },
      { key: 'input', label: 'Material used' }, { key: 'qty', label: 'Quantity', type: 'qty' }, { key: 'unit', label: 'Unit' }] });
  };
  const exp = fmt => {
    const label = S.value === E.value ? fdate(S.value) : `${fdate(S.value)} to ${fdate(E.value)}`;
    const sm = data.summary;
    exportFile(fmt, 'Daily Stock Report', label, [
      { title: 'Summary', columns: [{ key: 'k', label: 'Item' }, { key: 'v', label: 'Quantity', type: 'qty' }], rows: [
        { k: 'Preforms manufactured', v: sm.preform_produced }, { k: 'Preforms used for bottles', v: sm.preform_used }, { k: 'Bottles manufactured', v: sm.bottles_produced },
        { k: 'Bottles sold (invoiced)', v: sm.bottles_sold }, { k: 'Bottles dispatched (stock out)', v: sm.bottles_dispatched }, { k: 'Raw material used (kg)', v: sm.raw_used_kg }, { k: 'Caps / handles / other used (pcs)', v: sm.raw_used_pcs }] },
      ...CATS.map(([k, l]) => ({ title: l, columns: COLS, rows: data.rows.filter(r => r.category === k && (r.opening || r.purchased || r.produced || r.used_in_production || r.stock_in || r.stock_out || r.sold_pieces || r.closing)) })),
      { title: `${data.productions_label} — raw material used`, columns: [{ key: 'date', label: 'Date' }, { key: 'output', label: 'Manufactured' }, { key: 'input', label: 'Material used' }, { key: 'qty', label: 'Qty', type: 'qty' }, { key: 'unit', label: 'Unit' }],
        rows: data.productions.flatMap(p => p.inputs.map(i => ({ date: fdate(p.date), output: `${p.product} (${qty(p.qty)})`, input: i.product, qty: i.qty, unit: i.unit }))) },
    ]);
  };
  const shift = d => { const base = new Date(S.value + 'T00:00:00'); base.setDate(base.getDate() + d); const v = d === 0 ? today() : `${base.getFullYear()}-${String(base.getMonth() + 1).padStart(2, '0')}-${String(base.getDate()).padStart(2, '0')}`; S.value = v; E.value = v; load(); };
  $$('[data-d]', el).forEach(b => b.onclick = () => shift(+b.dataset.d));
  S.onchange = load; E.onchange = load;
  $('[data-xlsx]', el).onclick = () => exp('xlsx');
  $('[data-pdf]', el).onclick = () => exp('pdf');
  await load();
}
