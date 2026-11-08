import {
  $, $$, actBtns, comboHTML, confirmBox, confirmDelete, esc, exportFile, fdate, fmonth, formModal, get, guard, initCombos, invalidate, lookups,
  modal, money, n, opts, parseNum, post, put, qs, qty, rangeFilter, setHeader, table, tabs, toast, today, del,
} from '../core.js';
import { openSource } from './parties.js';

// ================================================================ REPORTS
export async function renderReports(el, params) {
  setHeader('Reports', 'Profit & loss, balance sheet, trial balance, sales / purchase summaries, receivables and month closing.');
  let tab = params.tab || 'pl';
  el.innerHTML = '<div class="tabs" data-tabs></div><div class="panel" data-body></div>';
  const T = [['pl', 'Profit & Loss'], ['bs', 'Balance Sheet'], ['tb', 'Trial Balance'], ['monthly', 'Monthly P&L'], ['sales', 'Sales summary'], ['purchases', 'Purchase summary'],
    ['ar', 'Receivables'], ['ap', 'Payables'], ['closing', 'Month closing']];
  const draw = () => ({ pl, bs, tb, monthly, sales: salesSum, purchases: purSum, ar, ap, closing }[tab])($('[data-body]', el));
  tabs($('[data-tabs]', el), T, tab, t => { tab = t; draw(); });
  await draw();
}

const stmtRow = (label, v, cls = '', link = '') => `<tr class="${cls}"><td>${link ? `<a href="${link}">${esc(label)}</a>` : esc(label)}</td><td class="num">${v === '' ? '' : money(v)}</td></tr>`;
const toolbar = (extra = '') => `<div class="row" style="margin-bottom:12px">${extra}<span class="spacer"></span><button class="btn sm" data-xlsx>⬇ Excel</button><button class="btn sm" data-pdf>⬇ PDF</button></div>`;

async function pl(body) {
  body.innerHTML = toolbar('<div data-range></div>') + '<div data-s style="max-width:760px"></div><div class="muted small" style="margin-top:10px">Cost of goods sold = opening stock + purchases − closing stock. Stock is valued at the rates set in Inventory & Valuation.</div>';
  let d, range;
  const load = async () => {
    const [s, e] = range.get();
    d = await get(`/api/reports/profit-loss?${qs({ start: s, end: e })}`);
    $('[data-s]', body).innerHTML = `<table class="statement">
      <tr class="head"><td>Sales</td><td></td></tr>${stmtRow('Sales', d.sales, 'sub')}${d.sales_returns ? stmtRow('Less: sales returns', -d.sales_returns, 'sub') : ''}${stmtRow('Net sales', d.net_sales, 'bold')}
      <tr class="head"><td>Cost of goods sold</td><td></td></tr>${stmtRow('Opening stock', d.opening_stock, 'sub')}${d.opening_stock_introduced ? stmtRow('Opening stock entered (items’ opening quantity)', d.opening_stock_introduced, 'sub') : ''}
      ${stmtRow('Add: purchases', d.purchases, 'sub')}${d.purchase_returns ? stmtRow('Less: purchase returns', -d.purchase_returns, 'sub') : ''}${stmtRow('Less: closing stock', -d.closing_stock, 'sub')}${stmtRow('Cost of goods sold', d.cogs, 'bold')}
      ${stmtRow('GROSS PROFIT', d.gross_profit, 'total')}
      ${d.other_income.length ? '<tr class="head"><td>Other income</td><td></td></tr>' + d.other_income.map(x => stmtRow(x.name, x.amount, 'sub', `#/ledger?account=${x.account_id}`)).join('') : ''}
      <tr class="head"><td>Expenses</td><td></td></tr>${d.expenses.map(x => stmtRow(x.name, x.amount, 'sub', `#/ledger?account=${x.account_id}`)).join('') || '<tr class="sub"><td class="muted">No expenses</td><td></td></tr>'}${stmtRow('Total expenses', d.total_expenses, 'bold')}
      ${stmtRow(d.net_profit >= 0 ? 'NET PROFIT' : 'NET LOSS', d.net_profit, 'total')}</table>`;
  };
  range = rangeFilter($('[data-range]', body), { preset: 'month', key: 'pl', onChange: load });
  const exp = fmt => exportFile(fmt, 'Profit & Loss Statement', range.label(), [{ columns: [{ key: 'k', label: 'Particulars' }, { key: 'v', label: 'Amount (Rs)', type: 'money' }], rows: [
    { k: 'Sales', v: d.sales }, { k: 'Less: sales returns', v: -d.sales_returns }, { k: 'NET SALES', v: d.net_sales },
    { k: 'Opening stock', v: d.opening_stock }, { k: 'Opening stock entered', v: d.opening_stock_introduced }, { k: 'Add: purchases', v: d.purchases }, { k: 'Less: purchase returns', v: -d.purchase_returns }, { k: 'Less: closing stock', v: -d.closing_stock },
    { k: 'COST OF GOODS SOLD', v: d.cogs }, { k: 'GROSS PROFIT', v: d.gross_profit }, ...d.other_income.map(x => ({ k: 'Other income: ' + x.name, v: x.amount })),
    ...d.expenses.map(x => ({ k: 'Expense: ' + x.name, v: x.amount })), { k: 'TOTAL EXPENSES', v: d.total_expenses }, { k: d.net_profit >= 0 ? 'NET PROFIT' : 'NET LOSS', v: d.net_profit }] }]);
  $('[data-xlsx]', body).onclick = () => exp('xlsx'); $('[data-pdf]', body).onclick = () => exp('pdf');
  await load();
}

async function bs(body) {
  body.innerHTML = toolbar(`<label class="f">As on<input class="i" type="date" data-d value="${today()}"></label>`) + '<div data-s></div>';
  let d;
  const load = async () => {
    d = await get(`/api/reports/balance-sheet?${qs({ as_of: $('[data-d]', body).value })}`);
    const side = (title, items, total) => `<table class="statement"><tr class="head"><td>${title}</td><td></td></tr>${items.map(x => stmtRow(x.name, x.amount, 'sub', x.account_id ? `#/ledger?account=${x.account_id}` : '')).join('')}${stmtRow('Total ' + title.toLowerCase(), total, 'total')}</table>`;
    $('[data-s]', body).innerHTML = `${d.balanced ? '<div class="okbox">Balance sheet is balanced ✓</div>' : `<div class="errbox">Difference of ${money(d.difference)} — please check the opening balances.</div>`}
      <div class="grid g2"><div>${side('Assets', d.assets, d.total_assets)}</div><div>${side('Liabilities', d.liabilities, d.total_liabilities)}<br>${side('Capital & equity', d.equity, d.total_equity)}
      <table class="statement">${stmtRow('Liabilities + equity', d.total_liabilities + d.total_equity, 'total')}</table></div></div>`;
  };
  $('[data-d]', body).onchange = load;
  const exp = fmt => exportFile(fmt, 'Balance Sheet', `As on ${fdate($('[data-d]', body).value)}`, [
    { title: 'Assets', columns: [{ key: 'name', label: 'Account' }, { key: 'amount', label: 'Amount', type: 'money' }], rows: d.assets, totals: { name: 'Total assets', amount: d.total_assets } },
    { title: 'Liabilities', columns: [{ key: 'name', label: 'Account' }, { key: 'amount', label: 'Amount', type: 'money' }], rows: d.liabilities, totals: { name: 'Total liabilities', amount: d.total_liabilities } },
    { title: 'Capital & equity', columns: [{ key: 'name', label: 'Account' }, { key: 'amount', label: 'Amount', type: 'money' }], rows: d.equity, totals: { name: 'Total equity', amount: d.total_equity } }]);
  $('[data-xlsx]', body).onclick = () => exp('xlsx'); $('[data-pdf]', body).onclick = () => exp('pdf');
  await load();
}

async function tb(body) {
  body.innerHTML = '<div class="row" style="margin-bottom:10px" data-range></div><div data-ok></div><div data-t></div>';
  let range;
  const load = async () => {
    const [s, e] = range.get();
    const d = await get(`/api/reports/trial-balance?${qs({ start: s, end: e })}`);
    $('[data-ok]', body).innerHTML = d.balanced ? '<div class="okbox">Debits equal credits ✓</div>' : '<div class="errbox">Trial balance does not agree!</div>';
    table($('[data-t]', body), { rows: d.rows, exportTitle: 'Trial Balance', exportSubtitle: range.label(), onRow: r => location.hash = `#/ledger?account=${r.account_id}`,
      columns: [{ key: 'code', label: 'Code' }, { key: 'name', label: 'Account' }, { key: 'type', label: 'Type' }, { key: 'opening', label: 'Opening', type: 'money' },
        { key: 'debit', label: 'Debit (period)', type: 'money', total: true }, { key: 'credit', label: 'Credit (period)', type: 'money', total: true },
        { key: 'closing_debit', label: 'Closing Dr', type: 'money', total: true }, { key: 'closing_credit', label: 'Closing Cr', type: 'money', total: true }] });
  };
  range = rangeFilter($('[data-range]', body), { preset: 'fy', key: 'tb', onChange: load });
  await load();
}

async function monthly(body) {
  const y = new Date().getFullYear();
  body.innerHTML = `<div class="row" style="margin-bottom:10px"><label class="f">Year<select class="i" data-y>${[y + 1, y, y - 1, y - 2, y - 3, y - 4].map(v => `<option ${v === y ? 'selected' : ''}>${v}</option>`).join('')}</select></label></div><div data-t></div>`;
  const load = async () => {
    const rows = await get(`/api/reports/profit-loss/monthly?year=${$('[data-y]', body).value}`);
    table($('[data-t]', body), { rows, search: false, exportTitle: `Monthly profit & loss ${$('[data-y]', body).value}`, columns: [{ key: 'month', label: 'Month', render: r => fmonth(r.month), exportValue: r => fmonth(r.month) },
      { key: 'net_sales', label: 'Net sales', type: 'money', total: true }, { key: 'cogs', label: 'Cost of goods sold', type: 'money', total: true }, { key: 'gross_profit', label: 'Gross profit', type: 'money', total: true },
      { key: 'other_income', label: 'Other income', type: 'money', total: true }, { key: 'expenses', label: 'Expenses', type: 'money', total: true },
      { key: 'net_profit', label: 'Net profit', type: 'money', total: true, render: r => `<b class="${r.net_profit < 0 ? 'neg' : ''}">${money(r.net_profit)}</b>` }] });
  };
  $('[data-y]', body).onchange = load;
  await load();
}

async function salesSum(body) {
  body.innerHTML = '<div class="row" style="margin-bottom:10px"><div data-range></div><select class="i" style="width:auto" data-g><option value="product">By product</option><option value="customer">By customer</option><option value="month">By month</option></select></div><div data-t></div>';
  let range;
  const load = async () => {
    const [s, e] = range.get(); const g = $('[data-g]', body).value;
    const rows = await get(`/api/reports/sales-summary?${qs({ start: s, end: e, group: g })}`);
    const cols = g === 'product' ? [{ key: 'name', label: 'Product' }, { key: 'category', label: 'Heading' }, { key: 'pieces', label: 'Pieces', type: 'qty', total: true }, { key: 'kg', label: 'Kg', type: 'qty', total: true }, { key: 'avg_rate', label: 'Avg rate / pc', type: 'money' }, { key: 'amount', label: 'Amount', type: 'money', total: true }]
      : [{ key: 'name', label: g === 'month' ? 'Month' : 'Customer', render: r => g === 'month' ? fmonth(r.name) : esc(r.name) }, { key: 'invoices', label: 'Invoices', type: 'qty', total: true }, { key: 'amount', label: 'Before GST', type: 'money', total: true }, { key: 'gst', label: 'GST', type: 'money', total: true }, { key: 'total', label: 'Total', type: 'money', total: true }];
    table($('[data-t]', body), { rows, exportTitle: `Sales summary by ${g}`, exportSubtitle: range.label(), columns: cols });
  };
  range = rangeFilter($('[data-range]', body), { preset: 'month', key: 'salessum', onChange: load });
  $('[data-g]', body).onchange = load;
  await load();
}

async function purSum(body) {
  body.innerHTML = '<div class="row" style="margin-bottom:10px"><div data-range></div><select class="i" style="width:auto" data-g><option value="product">By item</option><option value="supplier">By supplier</option></select></div><div data-t></div>';
  let range;
  const load = async () => {
    const [s, e] = range.get(); const g = $('[data-g]', body).value;
    const rows = await get(`/api/reports/purchase-summary?${qs({ start: s, end: e, group: g })}`);
    const cols = g === 'product' ? [{ key: 'name', label: 'Item' }, { key: 'category', label: 'Heading' }, { key: 'qty', label: 'Quantity', type: 'qty', total: true }, { key: 'unit', label: 'Unit' }, { key: 'avg_rate', label: 'Avg rate', type: 'money' }, { key: 'amount', label: 'Amount', type: 'money', total: true }]
      : [{ key: 'name', label: 'Supplier' }, { key: 'bills', label: 'Bills', type: 'qty', total: true }, { key: 'amount', label: 'Before GST', type: 'money', total: true }, { key: 'gst', label: 'GST', type: 'money', total: true }, { key: 'total', label: 'Total', type: 'money', total: true }];
    table($('[data-t]', body), { rows, exportTitle: `Purchase summary by ${g}`, exportSubtitle: range.label(), columns: cols });
  };
  range = rangeFilter($('[data-range]', body), { preset: 'month', key: 'pursum', onChange: load });
  $('[data-g]', body).onchange = load;
  await load();
}

async function ar(body) {
  body.innerHTML = `<div class="row" style="margin-bottom:10px"><label class="f">As on<input class="i" type="date" data-d value="${today()}"></label></div><div data-t></div>`;
  const load = async () => {
    const d = await get(`/api/reports/receivables?${qs({ as_of: $('[data-d]', body).value })}`);
    table($('[data-t]', body), { rows: d.rows, exportTitle: 'Receivables (customer balances)', exportSubtitle: `As on ${fdate($('[data-d]', body).value)}`, onRow: r => location.hash = `#/customers?id=${r.id}`,
      columns: [{ key: 'name', label: 'Customer' }, { key: 'phone', label: 'Phone' }, { key: 'balance', label: 'Balance', type: 'money', total: true, render: r => `<b>${money(r.balance)}</b>` },
        { key: '0-30', label: '0–30 days', type: 'money', total: true }, { key: '31-60', label: '31–60 days', type: 'money', total: true }, { key: '61-90', label: '61–90 days', type: 'money', total: true }, { key: '90+', label: 'Over 90 days', type: 'money', total: true },
        { key: 'last_payment', label: 'Last payment', type: 'date' }] });
  };
  $('[data-d]', body).onchange = load;
  await load();
}

async function ap(body) {
  body.innerHTML = `<div class="row" style="margin-bottom:10px"><label class="f">As on<input class="i" type="date" data-d value="${today()}"></label></div><div data-t></div>`;
  const load = async () => {
    const d = await get(`/api/reports/payables?${qs({ as_of: $('[data-d]', body).value })}`);
    table($('[data-t]', body), { rows: d.rows, exportTitle: 'Payables (supplier balances)', exportSubtitle: `As on ${fdate($('[data-d]', body).value)}`, onRow: r => location.hash = `#/suppliers?id=${r.id}`,
      columns: [{ key: 'name', label: 'Supplier' }, { key: 'phone', label: 'Phone' }, { key: 'balance', label: 'Balance', type: 'money', total: true, render: r => `<b>${money(r.balance)}</b>` }, { key: 'last_payment', label: 'Last payment', type: 'date' }] });
  };
  $('[data-d]', body).onchange = load;
  await load();
}

async function closing(body) {
  const load = async () => {
    const rows = await get('/api/period-locks');
    body.innerHTML = `<div class="hint">Closing a month locks it: nobody can add, change or delete entries dated in that month (protects figures already reported). You can unlock it again if a correction is needed.</div>
      <div class="row" style="margin-bottom:12px"><input class="i" type="month" style="width:180px" data-m><button class="btn primary" data-lock>🔒 Close month</button></div><div data-t></div>`;
    const t = table($('[data-t]', body), { rows, search: false, empty: 'No month is closed.', columns: [{ key: 'period', label: 'Month', render: r => fmonth(r.period) }, { key: 'locked_at', label: 'Closed on' }], actions: () => actBtns(['del', '🔓 Unlock']) });
    t.onAct(async (a, r) => { if (await confirmBox(`Unlock ${fmonth(r.period)}? Entries in that month can be changed again.`)) { await guard(() => del(`/api/period-locks/${r.period}`), 'Month unlocked'); load(); } });
    $('[data-lock]', body).onclick = async () => {
      const p = $('[data-m]', body).value;
      if (!p) return toast('Choose a month', true);
      if (!await confirmBox(`Close ${fmonth(p)}? Entries dated in this month will be locked.`)) return;
      await guard(() => post('/api/period-locks', { period: p }), 'Month closed');
      load();
    };
  };
  await load();
}

// ================================================================ JOURNAL & LEDGER
export async function renderLedger(el, params) {
  setHeader('Journal & Ledger', 'Every entry in the software becomes a double-entry journal automatically. Use journal vouchers only for accountant adjustments.', '<button class="btn primary" data-jv>+ Journal voucher</button>');
  let tab = params.account ? 'ledger' : (params.open ? 'vouchers' : (params.tab || 'ledger'));
  el.innerHTML = '<div class="tabs" data-tabs></div><div class="panel" data-body></div>';
  const draw = () => ({ ledger: () => accountLedger($('[data-body]', el), params.account), journal: () => journal($('[data-body]', el)), vouchers: () => vouchers($('[data-body]', el), params.open), coa: () => coa($('[data-body]', el)) }[tab])();
  tabs($('[data-tabs]', el), [['ledger', '📒 Account ledger'], ['journal', '📜 General journal'], ['vouchers', '✍ Journal vouchers'], ['coa', '🗂 Chart of accounts']], tab, t => { tab = t; draw(); });
  $('[data-jv]').onclick = () => jvForm(null, () => { tab = 'vouchers'; tabs($('[data-tabs]', el), [['ledger', '📒 Account ledger'], ['journal', '📜 General journal'], ['vouchers', '✍ Journal vouchers'], ['coa', '🗂 Chart of accounts']], tab, t => { tab = t; draw(); }); draw(); });
  await draw();
}

async function accountLedger(body, accountId) {
  const L = await lookups();
  body.innerHTML = `<div class="row" style="margin-bottom:10px"><div style="width:320px">${comboHTML('acc', opts(L.accounts, { activeOnly: false, label: a => `${a.code} · ${a.name}`, sub: 'type' }), accountId || L.accounts[0]?.id, 'Choose account…')}</div><div data-range></div></div><div data-sum class="muted small" style="margin-bottom:8px"></div><div data-t></div>`;
  initCombos(body);
  let range;
  const load = async () => {
    const id = $('[name=acc]', body).value;
    if (!id) return;
    const [s, e] = range.get();
    const d = await get(`/api/reports/account-ledger?${qs({ account_id: id, start: s, end: e })}`);
    $('[data-sum]', body).innerHTML = `Opening: <b>${money(d.opening)}</b> · Debits: <b>${money(d.total_debit)}</b> · Credits: <b>${money(d.total_credit)}</b> · Closing: <b>${money(d.closing)}</b> ${d.closing >= 0 ? 'Dr' : 'Cr'}`;
    const rows = s ? [{ date: s, ref: '', memo: 'Opening balance', debit: 0, credit: 0, balance: d.opening, _o: 1 }, ...d.rows] : d.rows;
    const t = table($('[data-t]', body), { rows, exportTitle: `Ledger — ${d.account.code} ${d.account.name}`, exportSubtitle: range.label(),
      columns: [{ key: 'date', label: 'Date', type: 'date' }, { key: 'ref', label: 'Ref' }, { key: 'memo', label: 'Details', cls: 'wrap' }, { key: 'debit', label: 'Debit', type: 'money', total: true, render: r => r.debit ? money(r.debit) : '' },
        { key: 'credit', label: 'Credit', type: 'money', total: true, render: r => r.credit ? money(r.credit) : '' }, { key: 'balance', label: 'Balance', type: 'money', render: r => `<b>${money(r.balance)}</b>` }],
      actions: r => r._o ? '' : actBtns(['view', 'Open entry']) });
    t.onAct((a, r) => openSource(r));
  };
  range = rangeFilter($('[data-range]', body), { preset: 'fy', key: 'accledger', onChange: load });
  $('[name=acc]', body).addEventListener('change', load);
  await load();
}

async function journal(body) {
  body.innerHTML = '<div class="row" style="margin-bottom:10px"><div data-range></div><select class="i" style="width:auto" data-src><option value="">All sources</option><option value="sale">Sales</option><option value="purchase">Purchases</option><option value="payment">Receipts / payments</option><option value="expense">Expenses</option><option value="payroll">Payroll</option><option value="partner">Partners</option><option value="investor">Investors</option><option value="transfer">Transfers</option><option value="journal">Journal vouchers</option><option value="customer_opening">Customer opening</option><option value="supplier_opening">Supplier opening</option><option value="account_opening">Account opening</option><option value="asset">Assets</option></select></div><div data-t></div>';
  let range;
  const load = async () => {
    const [s, e] = range.get();
    const d = await get(`/api/reports/general-journal?${qs({ start: s, end: e, source: $('[data-src]', body).value })}`);
    const t = table($('[data-t]', body), { rows: d.rows, exportTitle: 'General journal', exportSubtitle: range.label(), pageSize: 500,
      columns: [{ key: 'date', label: 'Date', type: 'date' }, { key: 'ref', label: 'Ref' }, { key: 'source', label: 'Source' }, { key: 'code', label: 'Code' }, { key: 'account', label: 'Account' }, { key: 'memo', label: 'Details', cls: 'wrap' },
        { key: 'debit', label: 'Debit', type: 'money', total: true, render: r => r.debit ? money(r.debit) : '' }, { key: 'credit', label: 'Credit', type: 'money', total: true, render: r => r.credit ? money(r.credit) : '' }],
      actions: () => actBtns(['view', 'Open entry']) });
    t.onAct((a, r) => openSource(r));
  };
  range = rangeFilter($('[data-range]', body), { preset: 'month', key: 'gj', onChange: load });
  $('[data-src]', body).onchange = load;
  await load();
}

async function vouchers(body, openId) {
  body.innerHTML = '<div data-range class="row" style="margin-bottom:10px"></div><div data-t></div>';
  let range;
  const load = async () => {
    const [s, e] = range.get();
    const rows = await get(`/api/journals?${qs({ start: s, end: e })}`);
    const t = table($('[data-t]', body), { rows, exportTitle: 'Journal vouchers', empty: 'No journal vouchers. They are only needed for accountant adjustments (loans, depreciation, corrections).',
      columns: [{ key: 'date', label: 'Date', type: 'date' }, { key: 'reference', label: 'Ref', render: r => esc(r.reference || 'JV-' + r.id) }, { key: 'memo', label: 'Narration' },
        { key: 'lines', label: 'Entries', cls: 'wrap', render: r => r.lines.map(l => `${esc(l.name || l.account)} ${l.debit ? 'Dr ' + money(l.debit) : 'Cr ' + money(l.credit)}`).join('<br>'), exportValue: r => r.lines.map(l => `${l.account} ${l.debit ? 'Dr ' + l.debit : 'Cr ' + l.credit}`).join('; ') },
        { key: 'amount', label: 'Amount', type: 'money', total: true }],
      onRow: r => jvForm(r, load), actions: () => actBtns(['edit', 'Edit'], ['del', 'Delete', 'del']) });
    t.onAct((a, r) => { if (a === 'edit') jvForm(r, load); if (a === 'del') confirmDelete('this journal voucher', `/api/journals/${r.id}`, load); });
    if (openId) { const r = rows.find(x => x.id === +openId); openId = null; if (r) jvForm(r, load); }
  };
  range = rangeFilter($('[data-range]', body), { preset: 'all', key: 'jv', onChange: load });
  await load();
}

async function jvForm(row, after) {
  const L = await lookups();
  const accs = opts(L.accounts.filter(a => !['1100', '2000'].includes(a.code)), { label: a => `${a.code} · ${a.name}`, sub: 'type' });
  const m = modal({ title: row ? 'Edit journal voucher' : 'New journal voucher', size: 'lg',
    body: `<div class="hint">Debits must equal credits. Customer and supplier balances are changed from their own pages, not here.</div>
      <div class="form-grid"><label class="f c3">Date<input class="i" type="date" name="date" value="${row?.date || today()}"></label><label class="f c3">Reference<input class="i" name="reference" value="${esc(row?.reference || '')}"></label><label class="f c6">Narration<input class="i" name="memo" value="${esc(row?.memo || '')}"></label></div>
      <table class="lines" style="margin-top:12px"><thead><tr><th style="width:45%">Account</th><th>Debit</th><th>Credit</th><th>Line note</th><th></th></tr></thead><tbody data-l></tbody>
      <tfoot><tr><td class="right bold">Totals</td><td class="amt" data-td></td><td class="amt" data-tc></td><td data-diff></td><td></td></tr></tfoot></table><button class="btn sm" data-add>+ Add line</button>`,
    foot: '<button class="btn" data-x>Cancel</button><button class="btn primary" data-save>Save voucher</button>' });
  const tb = $('[data-l]', m.el);
  const add = (l = {}) => {
    const tr = document.createElement('tr');
    tr.innerHTML = `<td>${comboHTML('account_id', accs, l.account_id || '', 'Account…')}</td><td><input class="i num" data-num name="debit" value="${l.debit || ''}"></td><td><input class="i num" data-num name="credit" value="${l.credit || ''}"></td><td><input class="i" name="narration" value="${esc(l.narration || '')}"></td><td><button class="icon-btn del">✕</button></td>`;
    tb.appendChild(tr); initCombos(tr);
    $('.del', tr).onclick = () => { tr.remove(); calc(); };
    tr.addEventListener('input', calc);
  };
  const calc = () => {
    let d = 0, c = 0;
    $$('tr', tb).forEach(tr => { d += parseNum($('[name=debit]', tr).value) || 0; c += parseNum($('[name=credit]', tr).value) || 0; });
    $('[data-td]', m.el).textContent = money(d); $('[data-tc]', m.el).textContent = money(c);
    $('[data-diff]', m.el).innerHTML = Math.abs(d - c) < 0.005 ? '<span class="badge green">balanced</span>' : `<span class="badge red">difference ${money(d - c)}</span>`;
  };
  (row ? row.lines : [{}, {}]).forEach(add);
  calc();
  $('[data-add]', m.el).onclick = () => add();
  $('[data-save]', m.el).onclick = async () => {
    const body = { date: $('[name=date]', m.el).value, reference: $('[name=reference]', m.el).value, memo: $('[name=memo]', m.el).value,
      lines: $$('tr', tb).map(tr => ({ account_id: +$('[name=account_id]', tr).value || 0, debit: parseNum($('[name=debit]', tr).value) || 0, credit: parseNum($('[name=credit]', tr).value) || 0, narration: $('[name=narration]', tr).value })).filter(l => l.debit || l.credit) };
    if (body.lines.some(l => !l.account_id)) return toast('Choose an account on every line with an amount', true);
    try { row ? await put(`/api/journals/${row.id}`, body) : await post('/api/journals', body); toast('Journal voucher saved'); m.close(); after && after(); } catch (e) { toast(e.message, true); }
  };
}

async function coa(body) {
  body.innerHTML = '<div class="row end" style="margin-bottom:10px"><button class="btn primary" data-add>+ Add account</button></div><div data-t></div>';
  const load = async () => {
    const rows = await get('/api/accounts');
    const t = table($('[data-t]', body), { rows, exportTitle: 'Chart of accounts', pageSize: 1000, onRow: r => location.hash = `#/ledger?account=${r.id}`,
      columns: [{ key: 'code', label: 'Code' }, { key: 'name', label: 'Account', render: r => `${esc(r.name)}${r.is_system ? ' <span class="badge">system</span>' : ''}${r.active ? '' : ' <span class="badge">inactive</span>'}` },
        { key: 'type', label: 'Type' }, { key: 'kind', label: 'Cash/bank' }, { key: 'opening_balance', label: 'Opening (Dr +)', type: 'money' }, { key: 'balance', label: 'Balance (Dr +)', type: 'money' }],
      actions: r => actBtns(['ledger', 'Ledger'], ['edit', 'Edit'], r.is_system ? null : ['del', 'Delete', 'del']) });
    t.onAct((a, r) => { if (a === 'ledger') location.hash = `#/ledger?account=${r.id}`; if (a === 'edit') accountForm(r, load); if (a === 'del') confirmDelete(`account "${r.name}"`, `/api/accounts/${r.id}`, load); });
  };
  $('[data-add]', body).onclick = () => accountForm(null, load);
  await load();
}

function accountForm(row, after) {
  formModal({ title: row ? `Edit account ${row.code}` : 'Add account',
    intro: '<div class="hint">Use this for loans, advances, owner capital, other income heads etc. Expense heads are easier to add from Expenses → Categories. Opening balance: positive = debit (asset), negative = credit (liability / capital).</div>',
    fields: [{ name: 'code', label: 'Code (blank = automatic)', col: 3, readonly: !!row }, { name: 'name', label: 'Account name', required: true, col: 9 },
      { name: 'type', label: 'Type', type: 'select', col: 4, options: [['asset', 'Asset'], ['liability', 'Liability (loan, payable)'], ['equity', 'Capital / equity'], ['income', 'Income'], ['expense', 'Expense']].map(([value, label]) => ({ value, label })) },
      { name: 'kind', label: 'Cash/bank?', type: 'select', col: 4, options: [{ value: '', label: 'No' }, { value: 'bank', label: 'Bank account' }, { value: 'cash', label: 'Cash account' }] },
      { name: 'active', label: 'Active', type: 'checkbox', col: 4 },
      { name: 'opening_balance', label: 'Opening balance (Dr + / Cr −)', type: 'money', col: 6 }, { name: 'opening_date', label: 'Opening date', type: 'date', col: 6 }, { name: 'notes', label: 'Notes', col: 12 }],
    values: row ? { ...row, opening_date: row.opening_date === '2000-01-01' ? '' : row.opening_date } : { type: 'liability', active: true, opening_date: today() },
    onSubmit: async d => { row ? await put(`/api/accounts/${row.id}`, d) : await post('/api/accounts', d); invalidate(); toast('Account saved'); after && await after(); } });
}
