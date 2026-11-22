import {
  $, $$, actBtns, comboHTML, confirmDelete, esc, fdate, fmonth, formModal, get, guard, initCombos, invalidate, lookups, modal, money, opts,
  parseNum, post, put, qs, rangeFilter, setHeader, table, tabs, toast, today,
} from '../core.js';
import { openSource } from './parties.js';

// ================================================================ CASH & BANK
export async function renderCash(el, params) {
  setHeader('Cash & Bank', 'Receipts from customers reduce their balance and receivables; payments to suppliers reduce their balance and payables.',
    `<button class="btn" data-tr>⇄ Transfer</button><button class="btn" data-out>− Payment (money out)</button><button class="btn primary" data-in>+ Receipt (money in)</button>`);
  let tab = params.tab || 'entries';
  el.innerHTML = '<div class="grid g4" data-cards></div><div class="tabs" data-tabs style="margin-top:14px"></div><div class="panel" data-body></div>';
  const cards = async () => {
    const acc = await get('/api/money-accounts');
    $('[data-cards]', el).innerHTML = acc.filter(a => a.active || a.balance).map(a => `<div class="card click" data-acc="${a.id}"><div class="label">${a.kind === 'cash' ? '💵' : '🏦'} ${esc(a.name)}</div><div class="value ${a.balance < 0 ? 'neg' : ''}">Rs ${money(a.balance)}</div><div class="sub">Click for cash book</div></div>`).join('')
      + `<div class="card"><div class="label">Total cash & bank</div><div class="value">Rs ${money(acc.reduce((s, a) => s + a.balance, 0))}</div></div>`;
    $$('[data-acc]', el).forEach(c => c.onclick = () => { tab = 'book'; tabs($('[data-tabs]', el), TABS, tab, sw); book(+c.dataset.acc); });
  };
  const reload = async () => { await cards(); await draw(); };
  const entries = async () => {
    const body = $('[data-body]', el);
    body.innerHTML = `<div class="row" style="margin-bottom:10px"><div data-range></div><select class="i" style="width:auto" data-dir><option value="">Receipts & payments</option><option value="in">Receipts only</option><option value="out">Payments only</option></select>
      <select class="i" style="width:auto" data-pt><option value="">Everyone</option><option value="customer">Customers</option><option value="supplier">Suppliers</option><option value="other">Other</option></select></div><div data-t></div>`;
    let range;
    const load = async () => {
      const [s, e] = range.get();
      const rows = await get(`/api/payments?${qs({ start: s, end: e, direction: $('[data-dir]', body).value, party_type: $('[data-pt]', body).value })}`);
      const t = table($('[data-t]', body), {
        rows, exportTitle: 'Receipts & payments', exportSubtitle: range.label(),
        columns: [
          { key: 'date', label: 'Date', type: 'date' },
          { key: 'direction', label: 'Type', render: r => r.direction === 'in' ? '<span class="badge green">Receipt</span>' : '<span class="badge red">Payment</span>', exportValue: r => r.direction === 'in' ? 'Receipt' : 'Payment' },
          { key: 'party', label: 'From / To', render: r => `${esc(r.party)} <span class="muted small">${r.party_type === 'other' ? '' : r.party_type}</span>` },
          { key: 'account', label: 'Cash / Bank' },
          { key: 'reference', label: 'Ref / Cheque #' },
          { key: 'description', label: 'Details', cls: 'wrap', render: r => esc(r.description) + (r.linked_invoice ? ` <span class="badge blue">with ${esc(r.linked_invoice)}</span>` : '') + (r.linked_bill ? ` <span class="badge blue">with ${esc(r.linked_bill)}</span>` : '') },
          { key: 'in', label: 'Money in', type: 'money', total: true, value: r => r.direction === 'in' ? r.amount : 0, render: r => r.direction === 'in' ? money(r.amount) : '' },
          { key: 'tax_deducted', label: 'Income tax deducted', type: 'money', total: true, value: r => r.tax_deducted || 0, render: r => r.tax_deducted ? money(r.tax_deducted) : '' },
          { key: 'out', label: 'Money out', type: 'money', total: true, value: r => r.direction === 'out' ? r.amount : 0, render: r => r.direction === 'out' ? money(r.amount) : '' },
        ],
        onRow: r => paymentForm({ row: r, after: reload }),
        actions: () => actBtns(['edit', 'Edit'], ['del', 'Delete', 'del']),
      });
      t.onAct((a, r) => {
        if (a === 'edit') paymentForm({ row: r, after: reload });
        if (a === 'del') confirmDelete(`this ${r.direction === 'in' ? 'receipt' : 'payment'} of Rs ${money(r.amount)} (${r.party})${r.linked_invoice || r.linked_bill ? '. It was entered with ' + (r.linked_invoice || r.linked_bill) : ''}`, `/api/payments/${r.id}`, reload);
      });
    };
    range = rangeFilter($('[data-range]', body), { preset: 'month', key: 'payments', onChange: load });
    $('[data-dir]', body).onchange = load; $('[data-pt]', body).onchange = load;
    await load();
  };
  const book = async (accId) => {
    const body = $('[data-body]', el);
    const L = await lookups();
    accId = accId || L.money_accounts[0]?.id;
    body.innerHTML = `<div class="row" style="margin-bottom:10px"><select class="i" style="width:auto" data-a>${L.money_accounts.map(a => `<option value="${a.id}" ${a.id === accId ? 'selected' : ''}>${esc(a.name)}</option>`).join('')}</select><div data-range></div></div><div data-sum class="muted small" style="margin-bottom:8px"></div><div data-t></div>`;
    let range;
    const load = async () => {
      const [s, e] = range.get();
      const a = $('[data-a]', body);
      const d = await get(`/api/cashbook?${qs({ account_id: a.value, start: s, end: e })}`);
      $('[data-sum]', body).innerHTML = `Opening: <b>${money(d.opening)}</b> · Money in: <b>${money(d.total_debit)}</b> · Money out: <b>${money(d.total_credit)}</b> · Closing: <b>${money(d.closing)}</b>`;
      const rows = s ? [{ date: s, memo: 'Opening balance', ref: '', receipt: 0, payment: 0, balance: d.opening, _o: 1 }, ...d.rows] : d.rows;
      const t = table($('[data-t]', body), {
        rows, exportTitle: `Cash book — ${a.options[a.selectedIndex].text}`, exportSubtitle: range.label(),
        columns: [
          { key: 'date', label: 'Date', type: 'date' }, { key: 'ref', label: 'Ref' }, { key: 'memo', label: 'Details', cls: 'wrap' },
          { key: 'receipt', label: 'Money in', type: 'money', total: true, render: r => r.receipt ? money(r.receipt) : '' },
          { key: 'payment', label: 'Money out', type: 'money', total: true, render: r => r.payment ? money(r.payment) : '' },
          { key: 'balance', label: 'Balance', type: 'money', render: r => `<b>${money(r.balance)}</b>` },
        ],
        actions: r => r._o ? '' : actBtns(['view', 'Open entry']),
      });
      t.onAct((x, r) => r.source === 'transfer' ? (tab = 'transfers', tabs($('[data-tabs]', el), TABS, tab, sw), transfers()) : openSource(r));
    };
    range = rangeFilter($('[data-range]', body), { preset: 'month', key: 'cashbook', onChange: load });
    $('[data-a]', body).onchange = load;
    await load();
  };
  const transfers = async () => {
    const body = $('[data-body]', el);
    body.innerHTML = '<div class="hint">Use a transfer when you deposit cash into the bank or withdraw cash from the bank.</div><div data-t></div>';
    const rows = await get('/api/transfers');
    const t = table($('[data-t]', body), { rows, exportTitle: 'Transfers', columns: [
      { key: 'date', label: 'Date', type: 'date' }, { key: 'from_account', label: 'From' }, { key: 'to_account', label: 'To' }, { key: 'amount', label: 'Amount', type: 'money', total: true }, { key: 'notes', label: 'Notes' }],
      actions: () => actBtns(['edit', 'Edit'], ['del', 'Delete', 'del']) });
    t.onAct((a, r) => { if (a === 'edit') transferForm(r, reload); if (a === 'del') confirmDelete(`transfer of Rs ${money(r.amount)}`, `/api/transfers/${r.id}`, reload); });
  };
  const accounts = async () => {
    const body = $('[data-body]', el);
    body.innerHTML = '<div class="row" style="margin-bottom:10px"><div class="hint" style="margin:0;flex:1">Add each bank account you use. Enter its balance on the day you start using this software as the opening balance.</div><button class="btn primary" data-add>+ Add bank / cash account</button></div><div data-t></div>';
    const rows = await get('/api/money-accounts');
    const all = await get('/api/accounts');
    const full = rows.map(r => ({ ...r, ...all.find(a => a.id === r.id), balance: r.balance }));
    const t = table($('[data-t]', body), { rows: full, search: false, columns: [
      { key: 'code', label: 'Code' }, { key: 'name', label: 'Account' }, { key: 'kind', label: 'Type' }, { key: 'opening_balance', label: 'Opening balance', type: 'money' },
      { key: 'opening_date', label: 'Opening date', type: 'date' }, { key: 'balance', label: 'Balance now', type: 'money', total: true }, { key: 'active', label: 'Active', render: r => r.active ? 'Yes' : 'No' }],
      actions: () => actBtns(['edit', 'Edit'], ['del', 'Delete', 'del']) });
    t.onAct((a, r) => { if (a === 'edit') moneyAccountForm(r, reload); if (a === 'del') confirmDelete(`account "${r.name}"`, `/api/accounts/${r.id}`, reload); });
    $('[data-add]', body).onclick = () => moneyAccountForm(null, reload);
  };
  const TABS = [['entries', '🧾 Receipts & payments'], ['book', '📒 Cash book'], ['transfers', '⇄ Transfers'], ['accounts', '🏦 Bank accounts']];
  const draw = () => ({ entries, book, transfers, accounts }[tab] || entries)();
  const sw = t => { tab = t; draw(); };
  tabs($('[data-tabs]', el), TABS, tab, sw);
  $('[data-in]').onclick = () => paymentForm({ direction: 'in', after: reload });
  $('[data-out]').onclick = () => paymentForm({ direction: 'out', after: reload });
  $('[data-tr]').onclick = () => transferForm(null, reload);
  await reload();
  if (params.new) paymentForm({ direction: params.new, customer: params.customer, supplier: params.supplier, after: reload });
  if (params.open) { const r = await get(`/api/payments/${params.open}`); paymentForm({ row: r, after: reload }); }
}

function moneyAccountForm(row, after) {
  formModal({
    title: row ? `Edit ${row.name}` : 'Add bank / cash account',
    fields: [
      { name: 'name', label: 'Account name', required: true, col: 8, placeholder: 'e.g. Meezan Bank – 0123' },
      { name: 'kind', label: 'Type', type: 'select', col: 4, options: [{ value: 'bank', label: 'Bank' }, { value: 'cash', label: 'Cash' }] },
      { name: 'opening_balance', label: 'Opening balance', type: 'money', col: 6 },
      { name: 'opening_date', label: 'Opening date', type: 'date', col: 6 },
      { name: 'active', label: 'Active', type: 'checkbox', col: 12 },
    ],
    values: row ? { ...row, opening_date: row.opening_date === '2000-01-01' ? '' : row.opening_date } : { kind: 'bank', active: true, opening_date: today() },
    onSubmit: async d => {
      const body = { ...d, type: 'asset', code: row?.code || '' };
      row ? await put(`/api/accounts/${row.id}`, body) : await post('/api/accounts', body);
      invalidate();
      after && await after();
    },
  });
}

function transferForm(row, after) {
  lookups().then(L => formModal({
    title: row ? 'Edit transfer' : 'Transfer between cash and bank',
    fields: [
      { name: 'date', label: 'Date', type: 'date', required: true, col: 4 },
      { name: 'from_account_id', label: 'From', type: 'select', col: 4, options: opts(L.money_accounts) },
      { name: 'to_account_id', label: 'To', type: 'select', col: 4, options: opts(L.money_accounts) },
      { name: 'amount', label: 'Amount', type: 'money', required: true, col: 6 },
      { name: 'notes', label: 'Notes', col: 6 },
    ],
    values: row || { date: today(), from_account_id: L.money_accounts[0]?.id, to_account_id: L.money_accounts[1]?.id },
    onSubmit: async d => { d.from_account_id = +d.from_account_id; d.to_account_id = +d.to_account_id; row ? await put(`/api/transfers/${row.id}`, d) : await post('/api/transfers', d); toast('Transfer saved'); after && await after(); },
  }));
}

export async function paymentForm({ row = null, direction = 'in', customer = null, supplier = null, after } = {}) {
  const L = await lookups();
  const st = {
    direction: row ? row.direction : direction,
    party_type: row ? row.party_type : (supplier ? 'supplier' : customer ? 'customer' : (direction === 'in' ? 'customer' : 'supplier')),
  };
  const otherAccounts = L.accounts.filter(a => !a.kind && !['1100', '2000', '4000', '4010', '5000', '5010'].includes(a.code));
  const m = modal({
    title: row ? 'Edit entry' : 'New cash / bank entry', size: 'lg',
    body: `<div class="row" style="margin-bottom:14px"><div class="seg" data-dir><button type="button" data-v="in">+ Receipt (money in)</button><button type="button" data-v="out">− Payment (money out)</button></div>
        <span class="muted">from / to</span><div class="seg" data-pt><button type="button" data-v="customer">Customer</button><button type="button" data-v="supplier">Supplier</button><button type="button" data-v="other">Other</button></div></div>
      <div class="form-grid">
        <label class="f c6" data-wc>Customer <span class="req">*</span>${comboHTML('customer_id', opts(L.customers, { keep: row?.customer_id }), row?.customer_id || customer || '', 'Type customer name…')}</label>
        <label class="f c6" data-ws>Supplier <span class="req">*</span>${comboHTML('supplier_id', opts(L.suppliers, { keep: row?.supplier_id }), row?.supplier_id || supplier || '', 'Type supplier name…')}</label>
        <label class="f c6" data-wo>Account head <span class="req">*</span>${comboHTML('category_account_id', opts(otherAccounts, { label: a => `${a.name}`, sub: a => a.type }), row?.category_account_id || '', 'e.g. Other Income, Loan, Rent…')}<small>For expenses with a category, use the Expenses page instead.</small></label>
        <div class="c6" data-bal style="align-self:center"></div>
        <div class="c12" data-wtax>
          <label class="check"><input type="checkbox" name="has_tax" ${row?.tax_deducted ? 'checked' : ''}> Customer deducted income tax from this payment</label>
          <div class="form-grid" data-taxbox style="margin-top:8px">
            <label class="f c4">Bill amount before tax (optional)<input class="i num" data-num name="gross" placeholder="e.g. 100,000"><small>Type it and the tax and amount received are worked out.</small></label>
            <label class="f c2">Income tax %<input class="i num" data-num name="tax_rate" value="${esc(String(L.settings.income_tax_rate ?? '5.5'))}"></label>
            <label class="f c3">Income tax deducted (Rs)<input class="i num" data-num name="tax_deducted" value="${row?.tax_deducted || ''}" placeholder="0"></label>
            <div class="c3" data-taxsum style="align-self:center"></div>
          </div>
        </div>
        <label class="f c4"><span data-amtl>Amount (Rs)</span> <span class="req">*</span><input class="i num" data-num name="amount" style="font-size:17px;font-weight:700" value="${row?.amount || ''}"></label>
        <label class="f c4">Cash / Bank account<select class="i" name="account_id">${opts(L.money_accounts, { keep: row?.account_id }).map(o => `<option value="${o.value}" ${row && o.value === row.account_id ? 'selected' : ''}>${esc(o.label)}</option>`).join('')}</select></label>
        <label class="f c4">Date<input class="i" type="date" name="date" value="${row?.date || today()}"></label>
        <label class="f c4">Reference / cheque #<input class="i" name="reference" value="${esc(row?.reference || '')}"></label>
        <label class="f c8">Details<input class="i" name="description" value="${esc(row?.description || '')}"></label>
      </div>`,
    foot: `${row ? '<button class="btn danger" data-del>Delete</button>' : ''}<span class="spacer"></span><button class="btn" data-x>Cancel</button>${row ? '' : '<button class="btn" data-savenew>Save & new</button>'}<button class="btn primary" data-save>Save</button>`,
  });
  initCombos(m.el);
  const balances = { customer: await get('/api/customers'), supplier: await get('/api/suppliers') };
  // ---- income tax deducted by the customer (receipts from customers only)
  const taxOn = () => st.direction === 'in' && st.party_type === 'customer' && !row?.sale_id && $('[name=has_tax]', m.el).checked;
  const taxNow = () => taxOn() ? parseNum($('[name=tax_deducted]', m.el).value) : 0;
  const rate = () => { const r = parseNum($('[name=tax_rate]', m.el).value); return r > 0 && r < 100 ? r : 0; };
  const round2 = x => Math.round(x * 100) / 100;
  let taxManual = !!row?.tax_deducted;
  const showTax = () => {
    const can = st.direction === 'in' && st.party_type === 'customer' && !row?.sale_id;
    $('[data-wtax]', m.el).style.display = can ? '' : 'none';
    $('[data-taxbox]', m.el).style.display = taxOn() ? '' : 'none';
    $('[data-amtl]', m.el).textContent = taxOn() ? 'Amount actually received (Rs)' : 'Amount (Rs)';
    const amt = parseNum($('[name=amount]', m.el).value) || 0;
    $('[data-taxsum]', m.el).innerHTML = taxOn() && amt ? `Cleared from customer balance:<br><b>Rs ${money(round2(amt + (taxNow() || 0)))}</b>` : '';
  };
  const fromGross = () => {
    const g = parseNum($('[name=gross]', m.el).value) || 0;
    if (!g) return;
    const t = round2(g * rate() / 100);
    $('[name=tax_deducted]', m.el).value = t || '';
    $('[name=amount]', m.el).value = round2(g - t);
    taxManual = false;
  };
  const fromReceived = () => {
    if (taxManual) return;
    const a = parseNum($('[name=amount]', m.el).value) || 0;
    const r = rate();
    $('[name=tax_deducted]', m.el).value = a && r ? round2(a * r / (100 - r)) : '';
  };
  $('[name=has_tax]', m.el).addEventListener('change', () => { if ($('[name=has_tax]', m.el).checked && !parseNum($('[name=tax_deducted]', m.el).value)) { taxManual = false; fromReceived(); } showTax(); showBal(); });
  $('[name=gross]', m.el).addEventListener('input', () => { fromGross(); showTax(); showBal(); });
  $('[name=tax_rate]', m.el).addEventListener('input', () => { taxManual = false; if (parseNum($('[name=gross]', m.el).value)) fromGross(); else fromReceived(); showTax(); showBal(); });
  $('[name=tax_deducted]', m.el).addEventListener('input', () => { taxManual = true; $('[name=gross]', m.el).value = ''; showTax(); showBal(); });
  $('[name=amount]', m.el).addEventListener('input', () => { $('[name=gross]', m.el).value = ''; fromReceived(); showTax(); });
  const showBal = () => {
    const box = $('[data-bal]', m.el);
    const amt = (parseNum($('[name=amount]', m.el).value) || 0) + (taxNow() || 0);
    if (st.party_type === 'other') { box.innerHTML = ''; return; }
    const id = +$(`[name=${st.party_type}_id]`, m.el).value;
    const p = balances[st.party_type].find(x => x.id === id);
    if (!p) { box.innerHTML = ''; return; }
    let bal = p.balance;
    const same = row && row.party_type === st.party_type && (row.customer_id === id || row.supplier_id === id);
    if (same) bal += st.party_type === 'customer' ? (row.direction === 'in' ? row.amount + (row.tax_deducted || 0) : -row.amount) : (row.direction === 'out' ? row.amount : -row.amount);
    const effect = st.party_type === 'customer' ? (st.direction === 'in' ? -amt : amt) : (st.direction === 'out' ? -amt : amt);
    box.innerHTML = `<div class="okbox" style="margin:0">Balance ${same ? 'before this entry' : 'now'}: <b>Rs ${money(Math.abs(bal))}${bal < -0.005 ? ' advance' : ''}</b>${amt ? `<br>After this entry: <b>Rs ${money(Math.abs(bal + effect))}${bal + effect < -0.005 ? ' advance' : ''}</b>` : ''}</div>`;
  };
  const setDir = v => { st.direction = v; $$('[data-dir] button', m.el).forEach(b => b.classList.toggle('on', b.dataset.v === v)); showTax(); showBal(); };
  const setPt = v => {
    st.party_type = v;
    $$('[data-pt] button', m.el).forEach(b => b.classList.toggle('on', b.dataset.v === v));
    $('[data-wc]', m.el).style.display = v === 'customer' ? '' : 'none';
    $('[data-ws]', m.el).style.display = v === 'supplier' ? '' : 'none';
    $('[data-wo]', m.el).style.display = v === 'other' ? '' : 'none';
    showTax(); showBal();
  };
  $$('[data-dir] button', m.el).forEach(b => b.onclick = () => { setDir(b.dataset.v); if (!row) setPt(b.dataset.v === 'in' ? 'customer' : 'supplier'); });
  $$('[data-pt] button', m.el).forEach(b => b.onclick = () => setPt(b.dataset.v));
  m.el.addEventListener('change', showBal);
  $('[name=amount]', m.el).addEventListener('input', showBal);
  setDir(st.direction); setPt(st.party_type);
  const save = async next => {
    const body = { date: $('[name=date]', m.el).value, direction: st.direction, party_type: st.party_type, account_id: +$('[name=account_id]', m.el).value,
      amount: parseNum($('[name=amount]', m.el).value), reference: $('[name=reference]', m.el).value, description: $('[name=description]', m.el).value,
      customer_id: st.party_type === 'customer' ? +$('[name=customer_id]', m.el).value || null : null,
      supplier_id: st.party_type === 'supplier' ? +$('[name=supplier_id]', m.el).value || null : null,
      category_account_id: st.party_type === 'other' ? +$('[name=category_account_id]', m.el).value || null : null,
      tax_deducted: taxNow() };
    if (!(body.amount > 0)) return toast('Enter the amount', true);
    if (Number.isNaN(body.tax_deducted) || body.tax_deducted < 0) return toast('Enter a valid income tax amount', true);
    if (st.party_type === 'customer' && !body.customer_id) return toast('Choose the customer', true);
    if (st.party_type === 'supplier' && !body.supplier_id) return toast('Choose the supplier', true);
    if (st.party_type === 'other' && !body.category_account_id) return toast('Choose the account head', true);
    try {
      const r = row ? await put(`/api/payments/${row.id}`, body) : await post('/api/payments', body);
      toast(r.party_balance !== undefined && r.party_balance !== null ? `Saved. ${st.party_type === 'customer' ? 'Customer' : 'Supplier'} balance is now Rs ${money(r.party_balance)}` : 'Saved');
      m.close();
      after && await after();
      if (next) paymentForm({ direction: st.direction, after });
    } catch (e) { toast(e.message, true); }
  };
  $('[data-save]', m.el).onclick = () => save();
  const sn = $('[data-savenew]', m.el); if (sn) sn.onclick = () => save(true);
  const dl = $('[data-del]', m.el); if (dl) dl.onclick = async () => { if (await confirmDelete(`this entry of Rs ${money(row.amount)}${row.tax_deducted ? ` (and its income tax of Rs ${money(row.tax_deducted)})` : ''}`, `/api/payments/${row.id}`, after)) m.close(); };
}

// ================================================================ EXPENSES
export async function renderExpenses(el, params) {
  setHeader('Expenses', 'Factory and office expenses by category. Add your own categories — every category shows in the Profit & Loss report.',
    '<button class="btn primary" data-new>+ New expense</button>');
  let tab = params.tab || 'entries';
  el.innerHTML = '<div class="tabs" data-tabs></div><div class="panel" data-body></div>';
  const draw = async () => {
    const body = $('[data-body]', el);
    const L = await lookups();
    if (tab === 'entries') {
      body.innerHTML = `<div class="row" style="margin-bottom:10px"><div data-range></div><select class="i" style="width:auto" data-cat><option value="">All categories</option>${L.expense_categories.map(c => `<option value="${c.id}">${esc(c.name)}</option>`).join('')}</select></div><div data-t></div>`;
      let range;
      const load = async () => {
        const [s, e] = range.get();
        const rows = await get(`/api/expenses?${qs({ start: s, end: e, category_id: $('[data-cat]', body).value })}`);
        const t = table($('[data-t]', body), {
          rows, exportTitle: 'Expenses', exportSubtitle: range.label(),
          columns: [{ key: 'date', label: 'Date', type: 'date' }, { key: 'category', label: 'Category' }, { key: 'description', label: 'Description', cls: 'wrap' },
            { key: 'paid_to', label: 'Paid to' }, { key: 'account', label: 'Paid from' }, { key: 'amount', label: 'Amount', type: 'money', total: true }],
          onRow: r => expenseForm(r, draw),
          actions: () => actBtns(['edit', 'Edit'], ['del', 'Delete', 'del']),
        });
        t.onAct((a, r) => { if (a === 'edit') expenseForm(r, draw); if (a === 'del') confirmDelete(`expense of Rs ${money(r.amount)} (${r.category})`, `/api/expenses/${r.id}`, draw); });
      };
      range = rangeFilter($('[data-range]', body), { preset: 'month', key: 'expenses', onChange: load });
      $('[data-cat]', body).onchange = load;
      await load();
    } else if (tab === 'summary') {
      body.innerHTML = '<div class="row" style="margin-bottom:10px" data-range></div><div class="grid g2"><div data-a></div><div data-b></div></div>';
      let range;
      const load = async () => {
        const [s, e] = range.get();
        const d = await get(`/api/expenses/summary?${qs({ start: s, end: e })}`);
        $('[data-a]', body).innerHTML = `<div class="panel-title">By category — total Rs ${money(d.total)}</div>` + (d.by_category.length ? d.by_category.map(c => `<div style="margin:8px 0"><div class="row"><span>${esc(c.category)}</span><span class="spacer"></span><b>${money(c.amount)}</b><span class="muted small" style="width:48px;text-align:right">${c.share}%</span></div><div class="bar"><span style="width:${c.share}%"></span></div></div>`).join('') : '<div class="muted">No expenses in this period.</div>');
        const months = [...new Set(d.by_month.map(r => r.month))];
        const cats = [...new Set(d.by_month.map(r => r.category))];
        const pivot = cats.map(c => ({ category: c, ...Object.fromEntries(months.map(mo => [mo, d.by_month.filter(r => r.category === c && r.month === mo).reduce((s, r) => s + r.amount, 0)])), total: d.by_month.filter(r => r.category === c).reduce((s, r) => s + r.amount, 0) }));
        table($('[data-b]', body), { rows: pivot, search: false, exportTitle: 'Expenses by month', exportSubtitle: range.label(), columns: [{ key: 'category', label: 'Category' }, ...months.map(mo => ({ key: mo, label: fmonth(mo), type: 'money', total: true })), { key: 'total', label: 'Total', type: 'money', total: true }] });
      };
      range = rangeFilter($('[data-range]', body), { preset: 'fy', key: 'expsum', onChange: load });
      await load();
    } else {
      body.innerHTML = '<div class="row" style="margin-bottom:10px"><div class="hint" style="margin:0;flex:1">Add a new category here and it will appear in the expense form and as its own line in Profit & Loss.</div><button class="btn primary" data-addcat>+ Add category</button></div><div data-t></div>';
      const rows = await get('/api/expense-categories');
      const t = table($('[data-t]', body), { rows, columns: [{ key: 'name', label: 'Category' }, { key: 'account_code', label: 'Account code' }, { key: 'entries', label: 'Entries', type: 'qty' }, { key: 'total', label: 'Total spent', type: 'money', total: true }, { key: 'active', label: 'Active', render: r => r.active ? 'Yes' : '<span class="badge">inactive</span>' }],
        actions: () => actBtns(['edit', 'Rename'], ['del', 'Delete', 'del']) });
      t.onAct((a, r) => { if (a === 'edit') categoryForm(r, draw); if (a === 'del') confirmDelete(`category "${r.name}"`, `/api/expense-categories/${r.id}`, async () => { invalidate(); await draw(); }); });
      $('[data-addcat]', body).onclick = () => categoryForm(null, draw);
    }
  };
  tabs($('[data-tabs]', el), [['entries', '💸 Expenses'], ['summary', '📊 Summary by category'], ['categories', '🏷 Categories']], tab, t => { tab = t; draw(); });
  $('[data-new]').onclick = () => expenseForm(null, draw);
  await draw();
  if (params.open) { const rows = await get('/api/expenses'); const r = rows.find(x => x.id === +params.open); if (r) expenseForm(r, draw); }
}

export function categoryForm(row, after) {
  return formModal({
    title: row ? 'Rename category' : 'Add expense category',
    fields: [{ name: 'name', label: 'Category name', required: true, col: 12 }, { name: 'active', label: 'Active', type: 'checkbox', col: 12 }],
    values: row || { active: true },
    onSubmit: async d => { row ? await put(`/api/expense-categories/${row.id}`, d) : await post('/api/expense-categories', d); invalidate(); toast('Category saved'); after && await after(); },
  });
}

async function expenseForm(row, after) {
  const L = await lookups();
  const m = formModal({
    title: row ? 'Edit expense' : 'New expense', size: 'lg',
    fields: [
      { name: 'date', label: 'Date', type: 'date', required: true, col: 3 },
      { name: 'category_id', label: 'Category', type: 'combo', required: true, col: 5, options: opts(L.expense_categories, { keep: row?.category_id }) },
      { name: 'amount', label: 'Amount (Rs)', type: 'money', required: true, col: 4 },
      { name: 'description', label: 'Description', col: 8 },
      { name: 'account_id', label: 'Paid from', type: 'select', col: 4, options: opts(L.money_accounts, { keep: row?.account_id }) },
      { name: 'paid_to', label: 'Paid to', col: 6 },
      { name: 'notes', label: 'Notes', col: 6 },
    ],
    values: row || { date: today() },
    extraFoot: '<button class="btn sm" data-newcat type="button">+ New category</button>',
    onSubmit: async d => {
      d.category_id = +d.category_id; d.account_id = +d.account_id;
      row ? await put(`/api/expenses/${row.id}`, d) : await post('/api/expenses', d);
      toast('Expense saved');
      after && await after();
    },
  });
  $('[data-newcat]', m.el).onclick = () => categoryForm(null, async () => {
    const L2 = await lookups(true);
    const box = $('[data-combo]', m.el);
    box.setOptions(opts(L2.expense_categories));
    const newest = L2.expense_categories.reduce((a, b) => (a.id > b.id ? a : b));
    box.setValue(newest.id);
  });
}
