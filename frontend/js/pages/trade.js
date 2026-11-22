import {
  $, $$, actBtns, comboHTML, confirmDelete, deliver, esc, fdate, get, guard, initCombos, invalidate, lookups, modal, money, n, opts, parseNum,
  post, put, qs, qty, rangeFilter, setHeader, statusBadge, table, toast, today,
} from '../core.js';
import { partyForm } from './parties.js';
import { productForm } from './stock.js';

const CUST = { title: 'Customers', one: 'Customer', api: '/api/customers', route: 'customers', obHelp: '' };
const SUPP = { title: 'Suppliers', one: 'Supplier', api: '/api/suppliers', route: 'suppliers', obHelp: '' };

// ================================================================ SALES
export async function renderSales(el, params) {
  setHeader('Sales', 'Sale invoices and returns. Invoices update the customer balance & receivables — they do not reduce stock.',
    `<button class="btn" data-ret>+ Sales return</button><button class="btn primary" data-new>+ New invoice</button>`);
  el.innerHTML = `<div class="panel"><div class="row" style="margin-bottom:10px"><div data-range></div><div style="width:240px" data-cf></div><select class="i" style="width:auto" data-kind><option value="">Invoices & returns</option><option value="sale">Invoices only</option><option value="return">Returns only</option></select></div><div data-list></div></div>`;
  const L = await lookups();
  $('[data-cf]', el).innerHTML = comboHTML('cf', [{ value: '', label: 'All customers' }, ...opts(L.customers, { activeOnly: false })], params.customer || '', 'Filter by customer');
  initCombos(el);
  let range;
  const load = async () => {
    const [s, e] = range.get();
    const rows = await get(`/api/sales?${qs({ start: s, end: e, customer_id: $('[name=cf]', el).value, kind: $('[data-kind]', el).value })}`);
    const t = table($('[data-list]', el), {
      rows, exportTitle: 'Sales register', exportSubtitle: range.label(),
      columns: [
        { key: 'date', label: 'Date', type: 'date' },
        { key: 'invoice_no', label: 'Invoice #', render: r => `<b>${esc(r.invoice_no)}</b>${r.kind === 'return' ? ' <span class="badge blue">return</span>' : ''}` },
        { key: 'customer', label: 'Customer' },
        { key: 'items', label: 'Items', cls: 'wrap' },
        { key: 'sale_type', label: 'Type', render: r => r.sale_type === 'registered' ? '<span class="badge blue">GST</span>' : '<span class="badge">Unreg.</span>' },
        { key: 'total', label: 'Total', type: 'money', total: true, value: r => r.kind === 'return' ? -r.total : r.total },
        { key: 'paid', label: 'Received', type: 'money', total: true },
        { key: 'due', label: 'Due', type: 'money', total: true },
        { key: 'status', label: 'Status', render: r => statusBadge(r.status) },
      ],
      onRow: r => viewSale(r.id, load),
      actions: () => actBtns(['print', 'Print / PDF'], ['edit', 'Edit'], ['del', 'Delete', 'del']),
    });
    t.onAct(async (a, r) => {
      if (a === 'print') printSale(r.id);
      if (a === 'edit') saleForm({ id: r.id, after: load });
      if (a === 'del') confirmDelete(`invoice ${r.invoice_no} (${r.customer}, Rs ${money(r.total)})`, `/api/sales/${r.id}`, load);
    });
  };
  range = rangeFilter($('[data-range]', el), { preset: 'month', key: 'sales', onChange: load });
  $('[name=cf]', el).addEventListener('change', load);
  $('[data-kind]', el).onchange = load;
  $('[data-new]').onclick = () => saleForm({ after: load });
  $('[data-ret]').onclick = () => saleForm({ kind: 'return', after: load });
  await load();
  if (params.new) saleForm({ party: params.party, after: load });
  if (params.open) viewSale(+params.open, load);
}

export async function printSale(id) {
  const r = await guard(() => post(`/api/sales/${id}/pdf`));
  deliver(r);
}

async function viewSale(id, after) {
  const s = await guard(() => get(`/api/sales/${id}`));
  const m = modal({
    title: `${s.kind === 'return' ? 'Sales return' : 'Invoice'} ${s.invoice_no}`, size: 'lg',
    body: `<div class="grid g2"><dl class="kv"><dt>Customer</dt><dd><a href="#/customers?id=${s.customer_id}">${esc(s.customer)}</a></dd><dt>Date</dt><dd>${fdate(s.date)}</dd>
      <dt>Type</dt><dd>${s.sale_type === 'registered' ? `Registered (GST ${s.gst_rate}%)` : 'Unregistered (no GST)'}</dd></dl>
      <dl class="kv"><dt>Total</dt><dd>Rs ${money(s.total)}</dd>${s.kind === 'sale' ? `<dt>Received</dt><dd>${money(s.paid)}</dd><dt>Due on this invoice</dt><dd>${money(s.due)} ${statusBadge(s.status)}</dd>` : ''}
      <dt>Customer balance now</dt><dd>${money(s.customer_balance)}</dd></dl></div>
      <table class="t" style="margin-top:12px"><thead><tr><th>Item</th><th class="num">Pieces</th><th class="num">Kg</th><th class="num">Rate</th><th class="num">Amount</th></tr></thead><tbody>
      ${s.lines.map(l => `<tr><td>${esc(l.product)}</td><td class="num">${qty(l.pieces)}</td><td class="num">${qty(l.kg)}</td><td class="num">${qty(l.rate)} /${l.rate_per === 'kg' ? 'kg' : 'pc'}</td><td class="num">${money(l.amount)}</td></tr>`).join('')}
      ${s.charges.map(c => `<tr><td colspan="4">${esc(c.description)}</td><td class="num">${money(c.amount)}</td></tr>`).join('')}
      <tr><td colspan="4" class="right">Subtotal</td><td class="num">${money(s.subtotal)}</td></tr>${s.gst_amount ? `<tr><td colspan="4" class="right">GST ${s.gst_rate}%</td><td class="num">${money(s.gst_amount)}</td></tr>` : ''}
      <tr><td colspan="4" class="right bold">Total</td><td class="num bold">${money(s.total)}</td></tr></tbody></table>
      ${s.notes ? `<p class="muted">Notes: ${esc(s.notes)}</p>` : ''}`,
    foot: `<button class="btn danger" data-del>Delete</button><button class="btn" data-disp>Record dispatch (stock out)</button><span class="spacer"></span><button class="btn" data-print>🖨 Print / PDF</button><button class="btn primary" data-edit>✎ Edit</button>`,
  });
  $('[data-print]', m.el).onclick = () => printSale(id);
  $('[data-edit]', m.el).onclick = () => { m.close(); saleForm({ id, after }); };
  $('[data-del]', m.el).onclick = async () => { if (await confirmDelete(`invoice ${s.invoice_no}`, `/api/sales/${id}`, after)) m.close(); };
  $('[data-disp]', m.el).onclick = () => { m.close(); dispatchForm(s); };
}

async function dispatchForm(s) {
  const L = await lookups();
  const m = modal({
    title: `Stock out for ${s.invoice_no}`, size: 'lg',
    body: `<div class="hint">This takes the delivered goods out of stock. Change any quantity that was not actually dispatched.</div>
      <label class="f" style="max-width:200px">Date<input class="i" type="date" name="date" value="${today()}"></label>
      <table class="lines" style="margin-top:10px"><thead><tr><th>Item</th><th>In stock</th><th>Quantity to take out</th></tr></thead><tbody>
      ${s.lines.map((l, i) => { const p = L.products.find(x => x.id === l.product_id); return `<tr><td>${esc(l.product)}</td><td class="muted" data-stock="${l.product_id}"></td><td><input class="i num" data-num data-q="${i}" value="${l.rate_per === 'kg' && p && p.unit === 'kg' ? l.kg : (l.pieces || l.kg)}"></td></tr>`; }).join('')}</tbody></table>`,
    foot: '<button class="btn" data-x>Cancel</button><button class="btn primary" data-ok>Take out of stock</button>',
  });
  const stock = await get('/api/products');
  $$('[data-stock]', m.el).forEach(td => { const p = stock.find(x => x.id === +td.dataset.stock); td.textContent = p ? `${qty(p.stock)} ${p.unit}` : ''; });
  $('[data-ok]', m.el).onclick = async () => {
    const d = $('[name=date]', m.el).value;
    const items = s.lines.map((l, i) => ({ product_id: l.product_id, qty: parseNum($(`[data-q="${i}"]`, m.el).value) || 0 }));
    if (items.some(x => Number.isNaN(x.qty) || x.qty < 0)) return toast('Enter valid quantities', true);
    try {
      await post(`/api/sales/${s.id}/dispatch`, { date: d, items });
      toast('Stock updated');
      m.close();
    } catch (e) { toast(e.message, true); }
  };
}

export async function saleForm({ id = null, kind = 'sale', party = null, after } = {}) {
  let L = await lookups();
  const s = id ? await get(`/api/sales/${id}`) : null;
  if (s) kind = s.kind;
  const nextNo = s ? s.invoice_no : (await get(`/api/sales/next-number?kind=${kind}`)).invoice_no;
  const set = L.settings;
  const st = {
    sale_type: s ? s.sale_type : 'unregistered',
    gst_rate: s ? s.gst_rate || n(set.default_gst_rate) : n(set.default_gst_rate || 18),
  };
  const isRet = kind === 'return';
  const accOpts = opts(L.money_accounts).map(o => `<option value="${o.value}">${esc(o.label)}</option>`).join('');
  const m = modal({
    title: id ? `Edit ${isRet ? 'sales return' : 'invoice'} ${s.invoice_no}` : (isRet ? 'New sales return (credit note)' : 'New sale invoice'), size: 'xl',
    body: `<form autocomplete="off">
      <div class="form-grid">
        <label class="f c4">Customer <span class="req">*</span>${comboHTML('customer_id', opts(L.customers, { keep: s?.customer_id }), s ? s.customer_id : party || '', 'Type customer name…', true)}<small data-bal></small></label>
        <label class="f c2">Date <span class="req">*</span><input class="i" type="date" name="date" value="${s ? s.date : today()}"></label>
        <label class="f c2">${isRet ? 'Credit note #' : 'Invoice #'}<input class="i" name="invoice_no" value="${esc(nextNo)}"></label>
        <div class="f c4"><span style="font-size:12px;font-weight:600;color:#4b566b">Tax type</span><div class="row"><div class="seg" data-type><button type="button" data-v="unregistered">Unregistered (no GST)</button><button type="button" data-v="registered">Registered (GST)</button></div>
          <input class="i num" style="width:70px" data-num name="gst_rate" title="GST %"> <span>%</span></div></div>
      </div>
      <table class="lines" style="margin-top:14px"><thead><tr><th style="width:34%">Product</th><th>Pieces</th><th>Kg</th><th>Rate</th><th>Rate per</th><th class="right">Amount</th><th></th></tr></thead><tbody data-lines></tbody></table>
      <button type="button" class="btn sm" data-addline>+ Add item</button> <button type="button" class="btn sm" data-addcharge>+ Add charge / discount</button>
      <table class="lines" style="margin-top:8px;max-width:640px"><tbody data-charges></tbody></table>
      <div class="row" style="align-items:flex-start;margin-top:14px">
        <div style="flex:1;min-width:300px">
          <label class="f">Notes<textarea class="i" name="notes" rows="2">${esc(s?.notes || '')}</textarea></label>
          ${isRet ? '<div class="hint" style="margin-top:8px">A return reduces the customer balance. To put goods back in stock, record a Stock In from the Stocks page.</div>'
            : id ? '' : `<label class="check" style="margin-top:10px"><input type="checkbox" name="dispatch"> Also take these items out of stock now (dispatch)</label><div class="muted small">Leave unticked if you will record the dispatch later from Stocks.</div>`}
        </div>
        <div class="totals-box">
          <div class="tr"><span>Subtotal</span><b data-sub>0.00</b></div>
          <div class="tr"><span data-gstl>GST</span><b data-gst>0.00</b></div>
          <div class="tr big"><span>Total</span><span data-total>0.00</span></div>
          <div class="tr" style="margin-top:10px"><span>${isRet ? 'Refund paid now' : 'Received now'}</span><input class="i num" style="width:130px" data-num name="paid_amount" value="${s?.paid_now ? s.paid_now.amount : ''}" placeholder="0"></div>
          <div class="tr"><span>Into account</span><select class="i" style="width:170px" name="paid_account">${accOpts}</select></div>
          <div class="tr muted small"><span>Customer balance after this</span><b data-after></b></div>
        </div>
      </div></form>`,
    foot: `<span class="muted small">Tip: press <kbd>Tab</kbd> to move between boxes.</span><span class="spacer"></span><button class="btn" data-x>Cancel</button>${id ? '' : '<button class="btn" data-savenew>Save & new</button>'}<button class="btn" data-saveprint>Save & print</button><button class="btn primary" data-save>Save</button>`,
  });
  if (s?.paid_now) $('[name=paid_account]', m.el).value = s.paid_now.account_id;
  const lines = $('[data-lines]', m.el), charges = $('[data-charges]', m.el);
  const productOpts = () => opts(L.products, { sub: p => p.category === 'raw' ? 'raw material' : p.category, keep: null });
  let custBalance = 0, origTotal = s ? s.total : 0;

  const addLine = (l = {}) => {
    const tr = document.createElement('tr');
    tr.innerHTML = `<td>${comboHTML('product_id', productOpts(), l.product_id || '', 'Type product…')}</td>
      <td><input class="i num" data-num name="pieces" value="${l.pieces || ''}" placeholder="0"></td>
      <td><input class="i num" data-num name="kg" value="${l.kg || ''}" placeholder="0"></td>
      <td><input class="i num" data-num name="rate" value="${l.rate ?? ''}" placeholder="0.00"></td>
      <td><select class="i" name="rate_per"><option value="pcs">per piece</option><option value="kg">per kg</option></select></td>
      <td class="amt" data-amt>0.00</td><td><button type="button" class="icon-btn del" title="Remove line">✕</button></td>`;
    lines.appendChild(tr);
    $('[name=rate_per]', tr).value = l.rate_per || 'pcs';
    tr._kgManual = !!(l.kg && l.pieces);
    initCombos(tr, async name => {
      const r = await productForm(null, null, { name, category: 'bottle' });
      if (!r) return null;
      L = await lookups(true);
      const p = L.products.find(x => x.id === r.id);
      return { value: p.id, label: p.name };
    });
    $('[name=product_id]', tr).addEventListener('change', () => {
      const p = L.products.find(x => x.id === +$('[name=product_id]', tr).value);
      if (p) {
        if (!parseNum($('[name=rate]', tr).value) && p.sale_rate) $('[name=rate]', tr).value = p.sale_rate;
        if (p.unit === 'kg' || p.category === 'preform' && !p.weight_grams) $('[name=rate_per]', tr).value = p.unit === 'kg' ? 'kg' : $('[name=rate_per]', tr).value;
      }
      autoKg(tr); calc();
    });
    $('[name=kg]', tr).addEventListener('input', () => { tr._kgManual = true; });
    $('[name=pieces]', tr).addEventListener('input', () => autoKg(tr));
    $('.del', tr).onclick = () => { tr.remove(); calc(); };
    tr.addEventListener('input', calc);
    tr.addEventListener('change', calc);
    return tr;
  };
  const autoKg = tr => {
    const p = L.products.find(x => x.id === +$('[name=product_id]', tr).value);
    if (!p || tr._kgManual) return;
    const pcs = parseNum($('[name=pieces]', tr).value);
    if (p.weight_grams && pcs) $('[name=kg]', tr).value = +(pcs * p.weight_grams / 1000).toFixed(3);
  };
  const addCharge = (c = {}) => {
    const tr = document.createElement('tr');
    tr.innerHTML = `<td style="width:65%"><input class="i" name="cdesc" placeholder="e.g. Freight, Loading, Discount (enter minus amount)" value="${esc(c.description || '')}"></td>
      <td><input class="i num" data-num name="camt" value="${c.amount ?? ''}" placeholder="0.00"></td><td><button type="button" class="icon-btn del">✕</button></td>`;
    charges.appendChild(tr);
    $('.del', tr).onclick = () => { tr.remove(); calc(); };
    tr.addEventListener('input', calc);
  };
  const typeSeg = $('[data-type]', m.el), gstIn = $('[name=gst_rate]', m.el);
  const setType = v => {
    st.sale_type = v;
    $$('button', typeSeg).forEach(b => b.classList.toggle('on', b.dataset.v === v));
    gstIn.disabled = v !== 'registered';
    gstIn.value = v === 'registered' ? st.gst_rate : 0;
    calc();
  };
  $$('button', typeSeg).forEach(b => b.onclick = () => setType(b.dataset.v));
  gstIn.addEventListener('input', () => { st.gst_rate = parseNum(gstIn.value); calc(); });

  const collect = () => {
    const ls = $$('tr', lines).map(tr => ({
      product_id: +$('[name=product_id]', tr).value || 0, pieces: parseNum($('[name=pieces]', tr).value), kg: parseNum($('[name=kg]', tr).value),
      rate: parseNum($('[name=rate]', tr).value), rate_per: $('[name=rate_per]', tr).value,
    })).filter(l => l.product_id || l.pieces || l.kg || l.rate);
    const cs = $$('tr', charges).map(tr => ({ description: $('[name=cdesc]', tr).value.trim(), amount: parseNum($('[name=camt]', tr).value) })).filter(c => c.amount);
    return { ls, cs };
  };
  const calc = () => {
    const { cs } = collect();
    let sub = 0;
    $$('tr', lines).forEach(tr => {
      const per = $('[name=rate_per]', tr).value;
      const base = per === 'kg' ? parseNum($('[name=kg]', tr).value) : parseNum($('[name=pieces]', tr).value);
      const amt = Math.round(base * parseNum($('[name=rate]', tr).value) * 100) / 100;
      $('[data-amt]', tr).textContent = money(amt || 0);
      sub += amt || 0;
    });
    sub += cs.reduce((a, c) => a + c.amount, 0);
    sub = Math.round(sub * 100) / 100;
    const gst = st.sale_type === 'registered' ? Math.round(sub * st.gst_rate) / 100 : 0;
    const total = Math.round((sub + gst) * 100) / 100;
    $('[data-sub]', m.el).textContent = money(sub);
    $('[data-gstl]', m.el).textContent = st.sale_type === 'registered' ? `GST ${st.gst_rate}%` : 'GST (unregistered = 0)';
    $('[data-gst]', m.el).textContent = money(gst);
    $('[data-total]', m.el).textContent = 'Rs ' + money(total);
    const paid = parseNum($('[name=paid_amount]', m.el).value) || 0;
    const base = custBalance - (isRet ? -origTotal : origTotal) + (s?.paid_now ? (isRet ? -s.paid_now.amount : s.paid_now.amount) : 0);
    const after = isRet ? base - total + paid : base + total - paid;
    $('[data-after]', m.el).textContent = $('[name=customer_id]', m.el).value ? money(after) : '';
    return total;
  };
  const showBal = async () => {
    const cid = $('[name=customer_id]', m.el).value;
    if (!cid) { $('[data-bal]', m.el).textContent = ''; custBalance = 0; calc(); return; }
    const all = await get('/api/customers');
    const c = all.find(x => x.id === +cid);
    custBalance = c ? c.balance : 0;
    if (s && +cid !== s.customer_id) origTotal = 0; else if (s) origTotal = s.total;
    $('[data-bal]', m.el).innerHTML = c ? `Current balance: <b>${money(c.balance)}</b>` : '';
    calc();
  };
  initCombos(m.el, async name => {
    const r = await new Promise(res => partyForm(CUST, { name, active: true }, x => res(x), () => res(null)));
    if (!r) return null;
    L = await lookups(true);
    const c = L.customers.find(x => x.id === r.id) || L.customers.find(x => x.name.toLowerCase() === name.toLowerCase());
    return c ? { value: c.id, label: c.name } : null;
  });
  $('[name=customer_id]', m.el).addEventListener('change', showBal);
  $('[name=paid_amount]', m.el).addEventListener('input', calc);
  $('[data-addline]', m.el).onclick = () => { const tr = addLine(); $('[data-combo-input]', tr).focus(); };
  $('[data-addcharge]', m.el).onclick = () => { addCharge(); };
  (s ? s.lines : [{}]).forEach(addLine);
  (s ? s.charges : []).forEach(addCharge);
  setType(st.sale_type);
  showBal();

  const save = async mode => {
    const { ls, cs } = collect();
    const body = {
      date: $('[name=date]', m.el).value, invoice_no: $('[name=invoice_no]', m.el).value.trim(), customer_id: +$('[name=customer_id]', m.el).value || 0,
      kind, sale_type: st.sale_type, gst_rate: st.sale_type === 'registered' ? st.gst_rate : 0, lines: ls, charges: cs,
      notes: $('[name=notes]', m.el).value, paid_now: { amount: parseNum($('[name=paid_amount]', m.el).value) || 0, account_id: +$('[name=paid_account]', m.el).value },
      dispatch: !id && !!$('[name=dispatch]', m.el)?.checked,
    };
    if (!body.customer_id) return toast('Choose a customer', true);
    if (ls.some(l => !l.product_id)) return toast('Choose a product on every line (or remove the empty line)', true);
    if (ls.some(l => Number.isNaN(l.pieces) || Number.isNaN(l.kg) || Number.isNaN(l.rate))) return toast('Pieces, kg and rate must be numbers', true);
    $$('.modal-foot .btn', m.el).forEach(b => b.disabled = true);
    try {
      const r = id ? await put(`/api/sales/${id}`, body) : await post('/api/sales', body);
      toast(`${isRet ? 'Return' : 'Invoice'} ${r.invoice_no} saved — customer balance is now Rs ${money(r.customer_balance)}`);
      invalidate();
      m.close();
      if (mode === 'print') printSale(r.id);
      after && await after();
      if (mode === 'new') saleForm({ kind, after });
    } catch (e) {
      toast(e.message, true);
      $$('.modal-foot .btn', m.el).forEach(b => b.disabled = false);
    }
  };
  $('[data-save]', m.el).onclick = () => save();
  $('[data-saveprint]', m.el).onclick = () => save('print');
  const sn = $('[data-savenew]', m.el); if (sn) sn.onclick = () => save('new');
}

// ================================================================ PURCHASES
export async function renderPurchases(el, params) {
  setHeader('Purchases', 'Purchase bills increase the supplier balance & payables and add the items to stock. Untick "Also add these items to stock" on a bill to leave stock unchanged.',
    `<button class="btn" data-ret>+ Purchase return</button><button class="btn primary" data-new>+ New purchase</button>`);
  el.innerHTML = `<div class="panel"><div class="row" style="margin-bottom:10px"><div data-range></div><div style="width:240px" data-sf></div></div><div data-list></div></div>`;
  const L = await lookups();
  $('[data-sf]', el).innerHTML = comboHTML('sf', [{ value: '', label: 'All suppliers' }, ...opts(L.suppliers, { activeOnly: false })], params.supplier || '', 'Filter by supplier');
  initCombos(el);
  let range;
  const load = async () => {
    const [s, e] = range.get();
    const rows = await get(`/api/purchases?${qs({ start: s, end: e, supplier_id: $('[name=sf]', el).value })}`);
    const t = table($('[data-list]', el), {
      rows, exportTitle: 'Purchase register', exportSubtitle: range.label(),
      columns: [
        { key: 'date', label: 'Date', type: 'date' },
        { key: 'bill_no', label: 'Bill #', render: r => `<b>${esc(r.bill_no)}</b>${r.kind === 'return' ? ' <span class="badge blue">return</span>' : ''}` },
        { key: 'supplier', label: 'Supplier' },
        { key: 'add_to_stock', label: 'Stock', render: r => r.add_to_stock ? '<span class="badge green">in stock</span>' : '<span class="badge">bill only</span>', exportValue: r => r.add_to_stock ? 'Added to stock' : 'Bill only' },
        { key: 'items', label: 'Items', cls: 'wrap' },
        { key: 'total', label: 'Total', type: 'money', total: true, value: r => r.kind === 'return' ? -r.total : r.total },
        { key: 'paid', label: 'Paid', type: 'money', total: true },
        { key: 'due', label: 'Due', type: 'money', total: true },
        { key: 'status', label: 'Status', render: r => statusBadge(r.status) },
      ],
      onRow: r => purchaseForm({ id: r.id, after: load }),
      actions: () => actBtns(['edit', 'Edit'], ['del', 'Delete', 'del']),
    });
    t.onAct((a, r) => {
      if (a === 'edit') purchaseForm({ id: r.id, after: load });
      if (a === 'del') confirmDelete(`bill ${r.bill_no} (${r.supplier})${r.add_to_stock ? (r.kind === 'return' ? '. The returned items will go back into stock' : '. The items will be removed from stock') : ''}`, `/api/purchases/${r.id}`, load);
    });
  };
  range = rangeFilter($('[data-range]', el), { preset: 'month', key: 'purchases', onChange: load });
  $('[name=sf]', el).addEventListener('change', load);
  $('[data-new]').onclick = () => purchaseForm({ after: load });
  $('[data-ret]').onclick = () => purchaseForm({ kind: 'return', after: load });
  await load();
  if (params.new) purchaseForm({ party: params.party, after: load });
  if (params.open) purchaseForm({ id: +params.open, after: load });
}

export async function purchaseForm({ id = null, kind = 'purchase', party = null, after } = {}) {
  let L = await lookups();
  const p = id ? await get(`/api/purchases/${id}`) : null;
  if (p) kind = p.kind;
  const isRet = kind === 'return';
  const st = { type: p ? p.purchase_type : 'unregistered', gst: p ? (p.gst_rate || n(L.settings.default_gst_rate)) : n(L.settings.default_gst_rate || 18) };
  const accOpts = opts(L.money_accounts).map(o => `<option value="${o.value}">${esc(o.label)}</option>`).join('');
  const stock = await get('/api/products');
  const m = modal({
    title: id ? `Edit ${isRet ? 'purchase return' : 'purchase'} ${p.bill_no}` : (isRet ? 'New purchase return' : 'New purchase bill'), size: 'xl',
    body: `<form autocomplete="off"><div class="form-grid">
        <label class="f c4">Supplier <span class="req">*</span>${comboHTML('supplier_id', opts(L.suppliers, { keep: p?.supplier_id }), p ? p.supplier_id : party || '', 'Type supplier name…', true)}<small data-bal></small></label>
        <label class="f c2">Date <span class="req">*</span><input class="i" type="date" name="date" value="${p ? p.date : today()}"></label>
        <label class="f c2">Supplier bill #<input class="i" name="bill_no" value="${esc(p?.bill_no || '')}" placeholder="auto"></label>
        <div class="f c4"><span style="font-size:12px;font-weight:600;color:#4b566b">Tax type</span><div class="row"><div class="seg" data-type><button type="button" data-v="unregistered">Unregistered (no GST)</button><button type="button" data-v="registered">Registered (GST)</button></div>
          <input class="i num" style="width:70px" data-num name="gst_rate"> <span>%</span></div></div>
      </div>
      <label class="check" style="margin-top:12px"><input type="checkbox" name="add_to_stock" ${!p || p.add_to_stock ? 'checked' : ''}> ${isRet ? 'Also take these items OUT of stock' : 'Also add these items to stock'}</label>
      <div class="hint" style="margin-top:6px" data-stockhint></div>
      <table class="lines"><thead><tr><th style="width:40%">Item</th><th>In stock</th><th>Quantity</th><th>Rate</th><th class="right">Amount</th><th></th></tr></thead><tbody data-lines></tbody></table>
      <button type="button" class="btn sm" data-addline>+ Add item</button>
      <div class="row" style="align-items:flex-start;margin-top:14px">
        <div style="flex:1;min-width:300px"><label class="f">Notes<textarea class="i" name="notes" rows="2">${esc(p?.notes || '')}</textarea></label></div>
        <div class="totals-box">
          <div class="tr"><span>Subtotal</span><b data-sub>0.00</b></div>
          <div class="tr"><span data-gstl>GST</span><b data-gst>0.00</b></div>
          <div class="tr big"><span>Total</span><span data-total>0.00</span></div>
          <div class="tr" style="margin-top:10px"><span>${isRet ? 'Refund received now' : 'Paid now'}</span><input class="i num" style="width:130px" data-num name="paid_amount" value="${p?.paid_now ? p.paid_now.amount : ''}" placeholder="0"></div>
          <div class="tr"><span>From account</span><select class="i" style="width:170px" name="paid_account">${accOpts}</select></div>
          <div class="tr muted small"><span>Supplier balance after this</span><b data-after></b></div>
        </div></div></form>`,
    foot: `<span class="spacer"></span><button class="btn" data-x>Cancel</button>${id ? '<button class="btn danger" data-del>Delete</button>' : '<button class="btn" data-savenew>Save & new</button>'}<button class="btn primary" data-save>Save</button>`,
  });
  if (p?.paid_now) $('[name=paid_account]', m.el).value = p.paid_now.account_id;
  const lines = $('[data-lines]', m.el);
  let supBalance = 0, origTotal = p ? p.total : 0;
  const stockBox = $('[name=add_to_stock]', m.el);
  const stockHint = () => {
    $('[data-stockhint]', m.el).textContent = stockBox.checked
      ? (isRet ? 'Returned items are taken OUT of stock and the supplier balance goes down.' : 'Items on this bill are ADDED to stock and the supplier balance goes up.')
      : (isRet ? 'Only the supplier balance goes down. Stock is not changed.' : 'Only the supplier ledger and balance are updated. Stock is not changed (you can add it later with Stock IN on the Stocks page).');
  };
  stockBox.addEventListener('change', stockHint);
  stockHint();
  const addLine = (l = {}) => {
    const tr = document.createElement('tr');
    tr.innerHTML = `<td>${comboHTML('product_id', opts(L.products, { sub: x => x.category === 'raw' ? 'raw material' : x.category }), l.product_id || '', 'Type item…')}</td>
      <td class="muted small" data-stock style="padding-top:10px"></td>
      <td><input class="i num" data-num name="qty" value="${l.qty || ''}" placeholder="0"></td>
      <td><input class="i num" data-num name="rate" value="${l.rate ?? ''}" placeholder="0.00"></td>
      <td class="amt" data-amt>0.00</td><td><button type="button" class="icon-btn del">✕</button></td>`;
    lines.appendChild(tr);
    initCombos(tr, async name => {
      const r = await productForm(null, null, { name, category: 'raw', unit: 'kg' });
      if (!r) return null;
      L = await lookups(true);
      const x = L.products.find(y => y.id === r.id);
      return { value: x.id, label: x.name };
    });
    const showStock = () => {
      const x = stock.find(y => y.id === +$('[name=product_id]', tr).value);
      $('[data-stock]', tr).textContent = x ? `${qty(x.stock)} ${x.unit}` : '';
      if (x && !parseNum($('[name=rate]', tr).value) && x.last_purchase_rate) $('[name=rate]', tr).value = x.last_purchase_rate;
    };
    $('[name=product_id]', tr).addEventListener('change', () => { showStock(); calc(); });
    showStock();
    $('.del', tr).onclick = () => { tr.remove(); calc(); };
    tr.addEventListener('input', calc);
    return tr;
  };
  const typeSeg = $('[data-type]', m.el), gstIn = $('[name=gst_rate]', m.el);
  const setType = v => { st.type = v; $$('button', typeSeg).forEach(b => b.classList.toggle('on', b.dataset.v === v)); gstIn.disabled = v !== 'registered'; gstIn.value = v === 'registered' ? st.gst : 0; calc(); };
  $$('button', typeSeg).forEach(b => b.onclick = () => setType(b.dataset.v));
  gstIn.addEventListener('input', () => { st.gst = parseNum(gstIn.value); calc(); });
  const collect = () => $$('tr', lines).map(tr => ({ product_id: +$('[name=product_id]', tr).value || 0, qty: parseNum($('[name=qty]', tr).value), rate: parseNum($('[name=rate]', tr).value) }))
    .filter(l => l.product_id || l.qty || l.rate);
  const calc = () => {
    let sub = 0;
    $$('tr', lines).forEach(tr => { const a = Math.round(parseNum($('[name=qty]', tr).value) * parseNum($('[name=rate]', tr).value) * 100) / 100 || 0; $('[data-amt]', tr).textContent = money(a); sub += a; });
    sub = Math.round(sub * 100) / 100;
    const gst = st.type === 'registered' ? Math.round(sub * st.gst) / 100 : 0;
    const total = Math.round((sub + gst) * 100) / 100;
    $('[data-sub]', m.el).textContent = money(sub);
    $('[data-gstl]', m.el).textContent = st.type === 'registered' ? `GST ${st.gst}%` : 'GST (unregistered = 0)';
    $('[data-gst]', m.el).textContent = money(gst);
    $('[data-total]', m.el).textContent = 'Rs ' + money(total);
    const paid = parseNum($('[name=paid_amount]', m.el).value) || 0;
    const base = supBalance - (isRet ? -origTotal : origTotal) + (p?.paid_now ? (isRet ? -p.paid_now.amount : p.paid_now.amount) : 0);
    $('[data-after]', m.el).textContent = $('[name=supplier_id]', m.el).value ? money(isRet ? base - total + paid : base + total - paid) : '';
  };
  const showBal = async () => {
    const sid = $('[name=supplier_id]', m.el).value;
    if (!sid) { $('[data-bal]', m.el).textContent = ''; supBalance = 0; calc(); return; }
    const sp = (await get('/api/suppliers')).find(x => x.id === +sid);
    supBalance = sp ? sp.balance : 0;
    if (p && +sid !== p.supplier_id) origTotal = 0; else if (p) origTotal = p.total;
    $('[data-bal]', m.el).innerHTML = sp ? `Current balance: <b>${money(sp.balance)}</b>` : '';
    calc();
  };
  initCombos(m.el, async name => {
    const r = await new Promise(res => partyForm(SUPP, { name, active: true }, x => res(x), () => res(null)));
    if (!r) return null;
    L = await lookups(true);
    const sp = L.suppliers.find(x => x.id === r.id) || L.suppliers.find(x => x.name.toLowerCase() === name.toLowerCase());
    return sp ? { value: sp.id, label: sp.name } : null;
  });
  $('[name=supplier_id]', m.el).addEventListener('change', showBal);
  $('[name=paid_amount]', m.el).addEventListener('input', calc);
  $('[data-addline]', m.el).onclick = () => { const tr = addLine(); $('[data-combo-input]', tr).focus(); };
  (p ? p.lines : [{}]).forEach(addLine);
  setType(st.type);
  showBal();
  const save = async mode => {
    const ls = collect();
    const body = { date: $('[name=date]', m.el).value, bill_no: $('[name=bill_no]', m.el).value.trim(), supplier_id: +$('[name=supplier_id]', m.el).value || 0, kind,
      purchase_type: st.type, gst_rate: st.type === 'registered' ? st.gst : 0, lines: ls, notes: $('[name=notes]', m.el).value, add_to_stock: stockBox.checked,
      paid_now: { amount: parseNum($('[name=paid_amount]', m.el).value) || 0, account_id: +$('[name=paid_account]', m.el).value } };
    if (!body.supplier_id) return toast('Choose a supplier', true);
    if (ls.some(l => !l.product_id)) return toast('Choose an item on every line (or remove the empty line)', true);
    $$('.modal-foot .btn', m.el).forEach(b => b.disabled = true);
    try {
      const r = id ? await put(`/api/purchases/${id}`, body) : await post('/api/purchases', body);
      toast(`Bill ${r.bill_no} saved${r.add_to_stock ? ', stock updated' : ' (stock not changed)'}. Supplier balance is now Rs ${money(r.supplier_balance)}`);
      invalidate();
      m.close();
      after && await after();
      if (mode === 'new') purchaseForm({ kind, after });
    } catch (e) { toast(e.message, true); $$('.modal-foot .btn', m.el).forEach(b => b.disabled = false); }
  };
  $('[data-save]', m.el).onclick = () => save();
  const sn = $('[data-savenew]', m.el); if (sn) sn.onclick = () => save('new');
  const dl = $('[data-del]', m.el); if (dl) dl.onclick = async () => { if (await confirmDelete(`bill ${p.bill_no}`, `/api/purchases/${id}`, after)) m.close(); };
}
