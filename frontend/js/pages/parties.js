import { $, actBtns, balTxt, confirmDelete, esc, fdate, formModal, get, guard, invalidate, money, post, put, qs, rangeFilter, setHeader, statusBadge, table, tabs, today } from '../core.js';

const CFG = {
  customers: {
    title: 'Customers', one: 'Customer', api: '/api/customers', route: 'customers',
    balLabel: 'Balance (they owe us)', dr: 'Dr (owes us)', cr: 'Cr (advance)',
    obHelp: 'Amount this customer already owed you on the opening date (use minus for an advance they paid you).',
    docs: 'invoices', docRoute: 'sales', payDir: 'in', payLabel: 'Receive payment', newDoc: 'New sale invoice',
  },
  suppliers: {
    title: 'Suppliers', one: 'Supplier', api: '/api/suppliers', route: 'suppliers',
    balLabel: 'Balance (we owe them)', dr: 'Cr (we owe)', cr: 'Dr (advance)',
    obHelp: 'Amount you already owed this supplier on the opening date (use minus for an advance you paid them).',
    docs: 'bills', docRoute: 'purchases', payDir: 'out', payLabel: 'Make payment', newDoc: 'New purchase bill',
  },
};

export const renderCustomers = (el, p) => renderParties(el, p, CFG.customers);
export const renderSuppliers = (el, p) => renderParties(el, p, CFG.suppliers);

export function partyForm(cfg, row, after, onClose) {
  const fields = [
    { name: 'name', label: 'Name', required: true, col: 6 },
    { name: 'phone', label: 'Phone', col: 6 },
    { name: 'address', label: 'Address / City', col: 8 },
    { name: 'ntn', label: 'NTN / STRN', col: 4 },
    { name: 'opening_balance', label: 'Opening balance (Rs)', type: 'money', col: 6, help: cfg.obHelp },
    { name: 'opening_date', label: 'Opening balance date', type: 'date', col: 6, help: 'Usually the day before your first entry in this software.' },
    { name: 'notes', label: 'Notes', type: 'textarea', col: 12 },
    { name: 'active', label: 'Active (show in dropdowns)', type: 'checkbox', col: 12 },
  ];
  const editing = row && row.id;
  const v = row ? { ...row, opening_date: !row.opening_date || row.opening_date === '2000-01-01' ? (editing ? '' : today()) : row.opening_date } : { active: true, opening_date: today() };
  return formModal({
    title: editing ? `Edit ${cfg.one.toLowerCase()}` : `Add ${cfg.one.toLowerCase()}`, fields, values: v, onClose,
    onSubmit: async d => {
      const r = editing ? await put(`${cfg.api}/${row.id}`, d) : await post(cfg.api, d);
      invalidate();
      after && await after(r);
    },
  });
}

async function renderParties(el, params, cfg) {
  if (params.id) return renderLedger(el, +params.id, cfg);
  setHeader(cfg.title, `Every ${cfg.one.toLowerCase()} with their current balance — click a name to open the full ledger`,
    `<button class="btn primary" data-add>+ Add ${cfg.one.toLowerCase()}</button>`);
  el.innerHTML = '<div class="grid g3" data-cards></div><div class="panel" data-list></div>';
  const load = async () => {
    const rows = await get(cfg.api);
    const pos = rows.reduce((s, r) => s + Math.max(0, r.balance), 0), neg = rows.reduce((s, r) => s + Math.min(0, r.balance), 0);
    $('[data-cards]', el).innerHTML = `<div class="card"><div class="label">${cfg.balLabel}</div><div class="value">Rs ${money(pos)}</div></div>
      <div class="card"><div class="label">Advances</div><div class="value">Rs ${money(-neg)}</div></div>
      <div class="card"><div class="label">${cfg.title}</div><div class="value">${rows.filter(r => r.active).length}</div><div class="sub">${rows.filter(r => !r.active).length} inactive</div></div>`;
    const isC = cfg.route === 'customers';
    const t = table($('[data-list]', el), {
      rows, exportTitle: `${cfg.title} balances`, sort: 'balance',
      columns: [
        { key: 'name', label: 'Name', render: r => `<b>${esc(r.name)}</b>${r.active ? '' : ' <span class="badge">inactive</span>'}` },
        { key: 'phone', label: 'Phone' },
        { key: 'opening_balance', label: 'Opening', type: 'money' },
        { key: isC ? 'total_sales' : 'total_purchases', label: isC ? 'Total sales' : 'Total purchases', type: 'money', total: true },
        { key: isC ? 'total_received' : 'total_paid', label: isC ? 'Received' : 'Paid', type: 'money', total: true },
        { key: isC ? 'last_sale' : 'last_purchase', label: isC ? 'Last sale' : 'Last purchase', type: 'date' },
        { key: 'balance', label: cfg.balLabel, type: 'money', total: true, render: r => `<b class="${r.balance > 0 ? 'neg' : r.balance < 0 ? 'pos' : ''}">${money(r.balance)}</b>` },
      ],
      onRow: r => location.hash = `#/${cfg.route}?id=${r.id}`,
      actions: () => actBtns(['ledger', 'Open ledger'], ['edit', 'Edit'], ['del', 'Delete', 'del']),
    });
    t.onAct((a, r) => {
      if (a === 'ledger') location.hash = `#/${cfg.route}?id=${r.id}`;
      if (a === 'edit') partyForm(cfg, r, load);
      if (a === 'del') confirmDelete(`${cfg.one.toLowerCase()} "${r.name}"`, `${cfg.api}/${r.id}`, load);
    });
  };
  $('[data-add]', document).onclick = () => partyForm(cfg, null, load);
  await load();
}

async function renderLedger(el, id, cfg) {
  const isC = cfg.route === 'customers';
  el.innerHTML = `<div class="panel"><div class="row" data-head></div></div>
    <div class="tabs" data-tabs></div><div class="panel"><div class="row" style="margin-bottom:10px" data-range></div><div data-body></div></div>`;
  let tab = 'ledger', range;
  const draw = async () => {
    const [s, e] = range.get();
    const d = await get(`${cfg.api}/${id}/ledger?${qs({ start: s, end: e })}`);
    const p = d.party;
    setHeader(p.name, `${cfg.one} ledger${p.phone ? ' · ' + p.phone : ''}${p.address ? ' · ' + p.address : ''}`,
      `<a class="btn" href="#/${cfg.route}">← All ${cfg.title.toLowerCase()}</a><a class="btn" href="#/${cfg.docRoute}?new=1&party=${id}">+ ${cfg.newDoc}</a><a class="btn primary" href="#/cash?new=${cfg.payDir}&${isC ? 'customer' : 'supplier'}=${id}">${cfg.payLabel}</a>`);
    const bal = d.closing;
    $('[data-head]', el).innerHTML = `<div><div class="muted small">Balance ${range.get()[1] ? 'on ' + fdate(range.get()[1]) : 'today'}</div><div style="font-size:24px;font-weight:800" class="${bal > 0 ? 'neg' : bal < 0 ? 'pos' : ''}">Rs ${money(Math.abs(bal))} <span style="font-size:14px">${bal > 0 ? (isC ? 'they owe us' : 'we owe them') : bal < 0 ? 'advance' : ''}</span></div></div>
      <span class="spacer"></span><div class="right small muted">Opening for this period: <b>${money(d.opening)}</b><br>${isC ? 'Sales' : 'Purchases'} in period: <b>${money(isC ? d.total_debit : d.total_credit)}</b> · ${isC ? 'Received' : 'Paid'}: <b>${money(isC ? d.total_credit : d.total_debit)}</b></div>
      <button class="btn sm" data-edit>✎ Edit details</button>`;
    $('[data-edit]', el).onclick = () => partyForm(cfg, p, draw);
    const body = $('[data-body]', el);
    if (tab === 'ledger') {
      const rows = d.opening && range.get()[0] ? [{ date: range.get()[0], type: 'Opening balance', ref: '', description: 'Balance brought forward', debit: 0, credit: 0, balance: d.opening, _open: true }, ...d.rows] : d.rows;
      const t = table(body, {
        rows, search: true, exportTitle: `${cfg.one} ledger — ${p.name}`, exportSubtitle: range.label(),
        empty: 'No entries in this period.',
        columns: [
          { key: 'date', label: 'Date', type: 'date' },
          { key: 'type', label: 'Type' },
          { key: 'ref', label: 'Ref / Invoice #' },
          { key: 'description', label: 'Details', cls: 'wrap' },
          { key: 'debit', label: isC ? 'Debit (sale)' : 'Debit (paid)', type: 'money', total: true, render: r => r.debit ? money(r.debit) : '' },
          { key: 'credit', label: isC ? 'Credit (received)' : 'Credit (purchase)', type: 'money', total: true, render: r => r.credit ? money(r.credit) : '' },
          { key: 'balance', label: 'Balance', type: 'money', render: r => `<b>${money(r.balance)}</b>` },
        ],
        actions: r => r._open || r.source === 'customer' || r.source === 'supplier' ? '' : actBtns(['view', 'Open']),
      });
      t.onAct((a, r) => openSource(r));
    } else {
      const docs = d[cfg.docs] || [];
      table(body, {
        rows: docs, exportTitle: `${isC ? 'Invoices' : 'Bills'} — ${p.name}`,
        columns: [
          { key: 'date', label: 'Date', type: 'date' },
          { key: isC ? 'invoice_no' : 'bill_no', label: isC ? 'Invoice #' : 'Bill #' },
          { key: 'total', label: 'Total', type: 'money', total: true },
          { key: 'paid', label: isC ? 'Received' : 'Paid', type: 'money', total: true },
          { key: 'due', label: 'Due', type: 'money', total: true },
          { key: 'status', label: 'Status', render: r => statusBadge(r.status) },
        ],
        onRow: r => location.hash = `#/${cfg.docRoute}?open=${r.id}`,
      });
      body.insertAdjacentHTML('afterbegin', '<div class="hint">Payments are applied to the oldest unpaid invoice first, so you can see exactly which invoices are still open.</div>');
    }
  };
  range = rangeFilter($('[data-range]', el), { preset: 'all', key: 'party-ledger', onChange: draw });
  tabs($('[data-tabs]', el), [['ledger', '📒 Ledger'], ['docs', isC ? '🧾 Invoices & status' : '🧾 Bills & status']], tab, t => { tab = t; draw(); });
  await draw();
}

export function openSource(r) {
  const map = { sale: 'sales', purchase: 'purchases', payment: 'cash', expense: 'expenses', production: 'production', journal: 'ledger' };
  const page = map[r.source];
  if (page) { location.hash = `#/${page}?open=${r.source_id}`; return; }
  const other = {
    customer_opening: `#/customers?id=${r.source_id}`, supplier_opening: `#/suppliers?id=${r.source_id}`, customer: `#/customers?id=${r.source_id}`, supplier: `#/suppliers?id=${r.source_id}`,
    account_opening: '#/ledger?tab=coa', payroll: '#/payroll', salary_payment: '#/payroll?tab=payments', investor: '#/investors', partner: '#/partners',
    asset: '#/assets', transfer: '#/cash?tab=transfers',
  }[r.source];
  if (other) location.hash = other;
}
