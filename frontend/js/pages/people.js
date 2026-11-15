import {
  $, actBtns, confirmBox, confirmDelete, esc, fdate, fmonth, formModal, get, guard, invalidate, lookups, modal, money, n, opts, parseNum,
  post, put, qs, qty, setHeader, table, tabs, thisMonth, toast, today,
} from '../core.js';

const accSelect = (L, keep, blank) => [...(blank ? [{ value: '', label: blank }] : []), ...opts(L.money_accounts, { keep })];

// ================================================================ PARTNERS
export async function renderPartners(el, params) {
  if (params.id) return partnerView(el, +params.id);
  setHeader('Partners', 'Each partner’s dated investment, monthly profit share and drawings with a running balance.',
    '<button class="btn" data-dist>Distribute monthly profit</button><button class="btn primary" data-add>+ Add partner</button>');
  el.innerHTML = '<div class="grid g4" data-cards></div><div class="panel" style="margin-top:14px" data-t></div>';
  const load = async () => {
    const rows = await get('/api/partners');
    const sum = k => rows.reduce((s, r) => s + n(r[k]), 0);
    $('[data-cards]', el).innerHTML = `<div class="card"><div class="label">Total investment</div><div class="value">${money(sum('investment'))}</div></div>
      <div class="card"><div class="label">Profit shared</div><div class="value">${money(sum('profit') - sum('loss'))}</div></div>
      <div class="card"><div class="label">Drawings</div><div class="value">${money(sum('drawings'))}</div></div>
      <div class="card"><div class="label">Total partner balances</div><div class="value">${money(sum('balance'))}</div><div class="sub">Share total: ${rows.filter(r => r.active).reduce((s, r) => s + r.share_percent, 0)}%</div></div>`;
    const t = table($('[data-t]', el), {
      rows, exportTitle: 'Partners', empty: 'No partners yet.',
      columns: [{ key: 'name', label: 'Partner', render: r => `<b>${esc(r.name)}</b>` }, { key: 'share_percent', label: 'Profit share %', type: 'qty' }, { key: 'join_date', label: 'Joined', type: 'date' },
        { key: 'investment', label: 'Investment', type: 'money', total: true }, { key: 'profit', label: 'Profit share', type: 'money', total: true, value: r => r.profit - r.loss },
        { key: 'drawings', label: 'Drawings', type: 'money', total: true }, { key: 'balance', label: 'Balance', type: 'money', total: true, render: r => `<b>${money(r.balance)}</b>` }],
      onRow: r => location.hash = `#/partners?id=${r.id}`,
      actions: () => actBtns(['ledger', 'Open sheet'], ['edit', 'Edit'], ['del', 'Delete', 'del']),
    });
    t.onAct((a, r) => { if (a === 'ledger') location.hash = `#/partners?id=${r.id}`; if (a === 'edit') partnerForm(r, load); if (a === 'del') confirmDelete(`partner "${r.name}"`, `/api/partners/${r.id}`, load); });
  };
  $('[data-add]').onclick = () => partnerForm(null, load);
  $('[data-dist]').onclick = () => distributeProfit(load);
  await load();
}

async function partnerForm(row, after) {
  const L = await lookups();
  const fields = [
    { name: 'name', label: 'Partner name', required: true, col: 6 }, { name: 'phone', label: 'Phone', col: 6 },
    { name: 'share_percent', label: 'Profit share %', type: 'number', col: 4 }, { name: 'join_date', label: 'Joining date', type: 'date', col: 4 },
    { name: 'active', label: 'Active', type: 'checkbox', col: 4 },
  ];
  if (!row) fields.push({ name: 'initial_investment', label: 'Initial investment (Rs)', type: 'money', col: 6 },
    { name: 'initial_account_id', label: 'Received into', type: 'select', col: 6, options: accSelect(L, null, 'Not cash (machinery, building, etc.)') });
  fields.push({ name: 'notes', label: 'Notes', type: 'textarea', col: 12 });
  formModal({ title: row ? 'Edit partner' : 'Add partner', fields, values: row || { active: true, join_date: today() },
    onSubmit: async d => { if (d.initial_account_id !== undefined) d.initial_account_id = +d.initial_account_id || null; row ? await put(`/api/partners/${row.id}`, d) : await post('/api/partners', d); invalidate(); toast('Partner saved'); after && await after(); } });
}

async function partnerEntryForm(pid, row, kind, after) {
  const L = await lookups();
  formModal({
    title: row ? 'Edit entry' : ({ investment: 'Add investment', drawing: 'Record drawing', profit: 'Add profit / loss share' }[kind]),
    fields: [
      { name: 'date', label: 'Date', type: 'date', required: true, col: 4 },
      { name: 'kind', label: 'Type', type: 'select', col: 4, options: [{ value: 'investment', label: 'Investment (+)' }, { value: 'profit', label: 'Profit share (+)' }, { value: 'loss', label: 'Loss share (−)' }, { value: 'drawing', label: 'Drawing (−)' }] },
      { name: 'amount', label: 'Amount (Rs)', type: 'money', required: true, col: 4 },
      { name: 'account_id', label: 'Cash / bank (for investment & drawing)', type: 'select', col: 6, options: accSelect(L, row?.account_id, 'Not cash') },
      { name: 'period', label: 'Profit month (for profit/loss)', type: 'month', col: 6 },
      { name: 'notes', label: 'Description', col: 12 },
    ],
    values: row || { date: today(), kind, account_id: kind === 'profit' ? '' : L.money_accounts[0]?.id, period: kind === 'profit' ? thisMonth() : '' },
    onSubmit: async d => { d.account_id = +d.account_id || null; row ? await put(`/api/partner-entries/${row.id}`, d) : await post(`/api/partners/${pid}/entries`, d); toast('Saved'); after && await after(); },
  });
}

async function partnerView(el, id) {
  el.innerHTML = '<div class="grid g4" data-cards></div><div class="panel" style="margin-top:14px"><div class="panel-title">Partner sheet</div><div data-t></div></div><div class="panel"><div class="panel-title">Month by month</div><div data-m></div></div>';
  const load = async () => {
    const d = await get(`/api/partners/${id}/ledger`);
    const p = d.partner;
    setHeader(`${p.name} — partner sheet`, `Profit share ${p.share_percent}% · joined ${fdate(p.join_date)}`,
      `<a class="btn" href="#/partners">← All partners</a><button class="btn" data-inv>+ Investment</button><button class="btn" data-pr>+ Profit share</button><button class="btn primary" data-dr>− Drawing</button>`);
    $('[data-inv]').onclick = () => partnerEntryForm(id, null, 'investment', load);
    $('[data-pr]').onclick = () => partnerEntryForm(id, null, 'profit', load);
    $('[data-dr]').onclick = () => partnerEntryForm(id, null, 'drawing', load);
    const t = d.totals;
    $('[data-cards]', el).innerHTML = `<div class="card"><div class="label">Investment</div><div class="value">${money(t.investment)}</div></div><div class="card"><div class="label">Profit share</div><div class="value">${money(t.profit - t.loss)}</div></div>
      <div class="card"><div class="label">Drawings</div><div class="value">${money(t.drawings)}</div></div><div class="card"><div class="label">Balance</div><div class="value">${money(d.closing)}</div></div>`;
    const tb = table($('[data-t]', el), {
      rows: d.rows, exportTitle: `Partner sheet — ${p.name}`, empty: 'No entries yet. Add the initial investment.',
      columns: [{ key: 'date', label: 'Date', type: 'date' }, { key: 'notes', label: 'Description', cls: 'wrap', render: r => esc(r.notes || r.kind) + (r.account ? ` <span class="muted small">(${esc(r.account)})</span>` : '') },
        { key: 'investment', label: 'Investment (+)', type: 'money', total: true, render: r => r.investment ? money(r.investment) : '' },
        { key: 'profit', label: 'Profit share (+/−)', type: 'money', total: true, render: r => r.profit ? `<span class="${r.profit < 0 ? 'neg' : ''}">${money(r.profit)}</span>` : '' },
        { key: 'drawing', label: 'Drawings (−)', type: 'money', total: true, render: r => r.drawing ? money(r.drawing) : '' },
        { key: 'balance', label: 'Balance', type: 'money', render: r => `<b>${money(r.balance)}</b>` }],
      actions: () => actBtns(['edit', 'Edit'], ['del', 'Delete', 'del']),
    });
    tb.onAct((a, r) => { if (a === 'edit') partnerEntryForm(id, r, r.kind, load); if (a === 'del') confirmDelete(`this ${r.kind} entry of Rs ${money(r.amount)}`, `/api/partner-entries/${r.id}`, load); });
    table($('[data-m]', el), { rows: d.monthly, search: false, exportTitle: `Partner monthly summary — ${p.name}`, columns: [{ key: 'month', label: 'Month', render: r => fmonth(r.month), exportValue: r => fmonth(r.month) },
      { key: 'investment', label: 'Investment', type: 'money', total: true }, { key: 'profit', label: 'Profit share', type: 'money', total: true }, { key: 'drawing', label: 'Drawings', type: 'money', total: true }, { key: 'balance', label: 'Balance at month end', type: 'money' }] });
  };
  await load();
}

async function distributeProfit(after) {
  const m = modal({ title: 'Distribute monthly profit to partners', size: 'lg',
    body: `<div class="row"><label class="f">Month<input class="i" type="month" data-m value="${thisMonth()}"></label></div><div data-res style="margin-top:12px"></div>`,
    foot: '<button class="btn" data-x>Cancel</button><button class="btn primary" data-go>Add profit to partner sheets</button>' });
  let prev;
  const load = async () => {
    prev = await guard(() => get(`/api/partners-profit/preview?period=${$('[data-m]', m.el).value}`));
    const p = prev.pl;
    $('[data-res]', m.el).innerHTML = `
      ${prev.already_distributed.length ? `<div class="warnbox">Profit for this month was already added (${prev.already_distributed.map(x => `${esc(x.partner)}: ${money(x.amount)}`).join(', ')}). Saving again will REPLACE those entries.</div>` : ''}
      ${prev.total_percent !== 100 ? `<div class="warnbox">Partner shares add up to ${prev.total_percent}%, not 100%.</div>` : ''}
      <table class="statement"><tr><td>Net sales</td><td class="num">${money(p.net_sales)}</td></tr><tr><td>Less: cost of goods sold</td><td class="num">(${money(p.cogs)})</td></tr>
      <tr><td>Gross profit</td><td class="num">${money(p.gross_profit)}</td></tr><tr><td>Add: other income</td><td class="num">${money(p.total_other_income)}</td></tr><tr><td>Less: expenses</td><td class="num">(${money(p.total_expenses)})</td></tr>
      <tr class="total"><td>Net profit for ${fmonth(prev.period)}</td><td class="num"><input class="i num" data-num style="width:160px" data-np value="${prev.net_profit}"></td></tr></table>
      <div class="muted small" style="margin:6px 0 12px">You can change the profit figure above before sharing it (e.g. after the accountant's adjustments).</div>
      <table class="t"><thead><tr><th>Partner</th><th class="num">Share %</th><th class="num">Amount</th></tr></thead><tbody data-sh></tbody></table>`;
    const draw = () => { const np = parseNum($('[data-np]', m.el).value) || 0; $('[data-sh]', m.el).innerHTML = prev.shares.map(s => `<tr><td>${esc(s.name)}</td><td class="num">${s.share_percent}%</td><td class="num ${np < 0 ? 'neg' : ''}">${money(np * s.share_percent / 100)}</td></tr>`).join(''); };
    $('[data-np]', m.el).oninput = draw;
    draw();
  };
  $('[data-m]', m.el).onchange = load;
  $('[data-go]', m.el).onclick = async () => {
    const np = parseNum($('[data-np]', m.el).value);
    if (Number.isNaN(np)) return toast('Enter a valid profit amount', true);
    if (prev.already_distributed.length && !await confirmBox('Replace the profit entries already added for this month?')) return;
    try { await post('/api/partners-profit/distribute', { period: prev.period, net_profit: np, date: prev.date, replace: !!prev.already_distributed.length }); toast('Profit added to every partner sheet'); m.close(); after && after(); } catch (e) { toast(e.message, true); }
  };
  await load();
}

// ================================================================ INVESTORS
export async function renderInvestors(el, params) {
  if (params.id) return investorView(el, +params.id);
  setHeader('Investors', 'Investor share = production (kg) × share rate per kg − service charges.', '<button class="btn primary" data-add>+ Add investor</button>');
  el.innerHTML = '<div class="panel" data-t></div>';
  const load = async () => {
    const rows = await get('/api/investors');
    const t = table($('[data-t]', el), {
      rows, exportTitle: 'Investors', empty: 'No investors yet.',
      columns: [{ key: 'name', label: 'Investor', render: r => `<b>${esc(r.name)}</b>` }, { key: 'share_per_kg', label: 'Share / kg', type: 'money' }, { key: 'service_charge_per_kg', label: 'Service charge / kg', type: 'money' },
        { key: 'invested', label: 'Invested', type: 'money', total: true }, { key: 'kg', label: 'Production kg counted', type: 'qty', total: true }, { key: 'shares', label: 'Net share earned', type: 'money', total: true },
        { key: 'service_charges', label: 'Service charges', type: 'money', total: true }, { key: 'paid', label: 'Paid / withdrawn', type: 'money', total: true }, { key: 'balance', label: 'Balance', type: 'money', total: true, render: r => `<b>${money(r.balance)}</b>` }],
      onRow: r => location.hash = `#/investors?id=${r.id}`,
      actions: () => actBtns(['ledger', 'Open sheet'], ['edit', 'Edit'], ['del', 'Delete', 'del']),
    });
    t.onAct((a, r) => { if (a === 'ledger') location.hash = `#/investors?id=${r.id}`; if (a === 'edit') investorForm(r, load); if (a === 'del') confirmDelete(`investor "${r.name}"`, `/api/investors/${r.id}`, load); });
  };
  $('[data-add]').onclick = () => investorForm(null, load);
  await load();
}

function investorForm(row, after) {
  formModal({ title: row ? 'Edit investor' : 'Add investor',
    fields: [{ name: 'name', label: 'Name', required: true, col: 6 }, { name: 'phone', label: 'Phone', col: 6 },
      { name: 'share_per_kg', label: 'Share rate (Rs per kg of production)', type: 'money', col: 6 }, { name: 'service_charge_per_kg', label: 'Service charge (Rs per kg)', type: 'money', col: 6, help: 'Deducted from the share. You can change it each month.' },
      { name: 'notes', label: 'Notes', type: 'textarea', col: 12 }, { name: 'active', label: 'Active', type: 'checkbox', col: 12 }],
    values: row || { active: true },
    onSubmit: async d => { row ? await put(`/api/investors/${row.id}`, d) : await post('/api/investors', d); invalidate(); toast('Investor saved'); after && await after(); } });
}

async function investorEntryForm(iv, row, kind, after) {
  const L = await lookups();
  if ((row?.kind || kind) === 'share') {
    const m = modal({ title: row ? 'Edit monthly share' : `Monthly share — ${iv.name}`, size: 'lg',
      body: `<div class="form-grid"><label class="f c4">Month<input class="i" type="month" name="period" value="${row?.period || thisMonth()}"></label><label class="f c4">Date<input class="i" type="date" name="date" value="${row?.date || today()}"></label><div class="c4" style="align-self:end"><button class="btn" data-calc>Get production for month</button></div>
        <label class="f c4">Production (kg)<input class="i num" data-num name="production_kg" value="${row?.production_kg ?? ''}"></label>
        <label class="f c4">× Share rate (Rs/kg)<input class="i num" data-num name="rate" value="${row?.rate ?? iv.share_per_kg}"></label>
        <label class="f c4">= Gross share<input class="i num" name="gross" readonly></label>
        <label class="f c4">− Service charges (Rs)<input class="i num" data-num name="service_charges" value="${row?.service_charges ?? ''}"></label>
        <label class="f c4" style="font-size:14px">= Investor's share<input class="i num" name="net" readonly style="font-weight:800"></label>
        <label class="f c4">Notes<input class="i" name="notes" value="${esc(row?.notes || '')}"></label></div><div class="muted small" data-info style="margin-top:8px"></div>`,
      foot: '<button class="btn" data-x>Cancel</button><button class="btn primary" data-save>Save share</button>' });
    const f = k => $(`[name=${k}]`, m.el);
    const calc = () => { const g = (parseNum(f('production_kg').value) || 0) * (parseNum(f('rate').value) || 0); f('gross').value = money(g); f('net').value = money(g - (parseNum(f('service_charges').value) || 0)); };
    m.el.addEventListener('input', calc);
    $('[data-calc]', m.el).onclick = async () => {
      const c = await guard(() => get(`/api/investors/${iv.id}/calculate?period=${f('period').value}`));
      f('production_kg').value = c.production_kg; f('rate').value = c.rate; f('service_charges').value = c.service_charges; f('date').value = c.date;
      $('[data-info]', m.el).innerHTML = `Preform production in ${fmonth(c.period)}: <b>${qty(c.production_kg)} kg</b> (from the production entries).` + (c.already_recorded.length ? ' <span class="badge amber">a share for this month is already recorded</span>' : '');
      calc();
    };
    calc();
    if (!row) $('[data-calc]', m.el).click();
    $('[data-save]', m.el).onclick = async () => {
      const body = { kind: 'share', period: f('period').value, date: f('date').value, production_kg: parseNum(f('production_kg').value) || 0, rate: parseNum(f('rate').value) || 0, service_charges: parseNum(f('service_charges').value) || 0, notes: f('notes').value };
      try { row ? await put(`/api/investor-entries/${row.id}`, body) : await post(`/api/investors/${iv.id}/entries`, body); toast('Share saved'); m.close(); after && after(); } catch (e) { toast(e.message, true); }
    };
    return;
  }
  formModal({ title: row ? 'Edit entry' : (kind === 'investment' ? 'Investment received' : 'Payment to investor'),
    fields: [{ name: 'date', label: 'Date', type: 'date', required: true, col: 4 },
      { name: 'kind', label: 'Type', type: 'select', col: 4, options: [{ value: 'investment', label: 'Investment received (+)' }, { value: 'payment', label: 'Share paid to investor (−)' }, { value: 'withdrawal', label: 'Capital returned (−)' }] },
      { name: 'amount', label: 'Amount', type: 'money', required: true, col: 4 }, { name: 'account_id', label: 'Cash / bank', type: 'select', col: 6, options: accSelect(L, row?.account_id) },
      { name: 'notes', label: 'Notes', col: 6 }],
    values: row || { date: today(), kind },
    onSubmit: async d => { d.account_id = +d.account_id; row ? await put(`/api/investor-entries/${row.id}`, d) : await post(`/api/investors/${iv.id}/entries`, d); toast('Saved'); after && await after(); } });
}

async function investorView(el, id) {
  el.innerHTML = '<div class="grid g4" data-cards></div><div class="panel" style="margin-top:14px" data-t></div>';
  const load = async () => {
    const d = await get(`/api/investors/${id}/ledger`);
    const iv = d.investor;
    setHeader(`${iv.name} — investor sheet`, `Share Rs ${money(iv.share_per_kg)} per kg · service charge Rs ${money(iv.service_charge_per_kg)} per kg`,
      `<a class="btn" href="#/investors">← All investors</a><button class="btn" data-inv>+ Investment</button><button class="btn" data-pay>− Payment</button><button class="btn primary" data-share>Calculate monthly share</button>`);
    $('[data-inv]').onclick = () => investorEntryForm(iv, null, 'investment', load);
    $('[data-pay]').onclick = () => investorEntryForm(iv, null, 'payment', load);
    $('[data-share]').onclick = () => investorEntryForm(iv, null, 'share', load);
    const sum = k => d.rows.filter(r => r.kind === k).reduce((s, r) => s + r.amount, 0);
    $('[data-cards]', el).innerHTML = `<div class="card"><div class="label">Invested</div><div class="value">${money(sum('investment'))}</div></div><div class="card"><div class="label">Shares earned (net)</div><div class="value">${money(sum('share'))}</div></div>
      <div class="card"><div class="label">Paid / withdrawn</div><div class="value">${money(sum('payment') + sum('withdrawal'))}</div></div><div class="card"><div class="label">Balance payable</div><div class="value">${money(d.closing)}</div></div>`;
    const t = table($('[data-t]', el), {
      rows: d.rows, exportTitle: `Investor sheet — ${iv.name}`, empty: 'No entries yet.',
      columns: [{ key: 'date', label: 'Date', type: 'date' }, { key: 'kind', label: 'Type', render: r => ({ investment: 'Investment', share: `Share ${fmonth(r.period)}`, payment: 'Paid', withdrawal: 'Capital returned' }[r.kind]) },
        { key: 'production_kg', label: 'Production kg', type: 'qty', render: r => r.kind === 'share' ? qty(r.production_kg) : '' }, { key: 'rate', label: 'Rate/kg', type: 'money', render: r => r.kind === 'share' ? money(r.rate) : '' },
        { key: 'gross', label: 'Gross share', type: 'money', render: r => r.kind === 'share' ? money(r.gross) : '' }, { key: 'service_charges', label: 'Service charges', type: 'money', total: true, render: r => r.kind === 'share' ? money(r.service_charges) : '' },
        { key: 'credit', label: 'Credit (+)', type: 'money', total: true, render: r => r.credit ? money(r.credit) : '' }, { key: 'debit', label: 'Debit (−)', type: 'money', total: true, render: r => r.debit ? money(r.debit) : '' },
        { key: 'balance', label: 'Balance', type: 'money', render: r => `<b>${money(r.balance)}</b>` }, { key: 'notes', label: 'Notes' }],
      actions: () => actBtns(['edit', 'Edit'], ['del', 'Delete', 'del']),
    });
    t.onAct((a, r) => { if (a === 'edit') investorEntryForm(iv, r, r.kind, load); if (a === 'del') confirmDelete(`this ${r.kind} entry`, `/api/investor-entries/${r.id}`, load); });
  };
  await load();
}

// ================================================================ PAYROLL
export async function renderPayroll(el, params) {
  setHeader('Payroll', 'Employees and monthly salaries. Unpaid salary stays as “salaries payable” until paid.', '<button class="btn" data-gen>Create salaries for a month</button><button class="btn primary" data-add>+ Salary entry</button>');
  let tab = params.tab || 'salaries';
  el.innerHTML = '<div class="tabs" data-tabs></div><div class="panel" data-body></div>';
  const draw = async () => {
    const body = $('[data-body]', el);
    if (tab === 'payments') {
      body.innerHTML = '<div class="row" style="margin-bottom:10px"><div class="hint" style="margin:0;flex:1">Use this when a salary that was left unpaid is paid later. It reduces “salaries payable” and the cash/bank on the day it is actually paid.</div><button class="btn primary" data-pay>+ Pay unpaid salary</button></div><div data-t></div>';
      const rows = await get('/api/salary-payments');
      const t = table($('[data-t]', body), { rows, exportTitle: 'Salary payments', empty: 'No later salary payments.', columns: [{ key: 'date', label: 'Date', type: 'date' }, { key: 'employee', label: 'Employee' }, { key: 'amount', label: 'Amount', type: 'money', total: true }, { key: 'account', label: 'Paid from' }, { key: 'notes', label: 'Notes' }],
        actions: () => actBtns(['edit', 'Edit'], ['del', 'Delete', 'del']) });
      t.onAct((a, r) => { if (a === 'edit') salaryPaymentForm(r, draw); if (a === 'del') confirmDelete(`salary payment of Rs ${money(r.amount)} to ${r.employee}`, `/api/salary-payments/${r.id}`, draw); });
      $('[data-pay]', body).onclick = () => salaryPaymentForm(null, draw);
      return;
    }
    if (tab === 'employees') {
      body.innerHTML = '<div class="row end" style="margin-bottom:10px"><button class="btn primary" data-emp>+ Add employee</button></div><div data-t></div>';
      const rows = await get('/api/employees');
      const t = table($('[data-t]', body), { rows, exportTitle: 'Employees', columns: [{ key: 'name', label: 'Name', render: r => `<b>${esc(r.name)}</b>${r.active ? '' : ' <span class="badge">inactive</span>'}` }, { key: 'role', label: 'Role' }, { key: 'phone', label: 'Phone' },
        { key: 'monthly_salary', label: 'Monthly salary', type: 'money', total: true }, { key: 'join_date', label: 'Joined', type: 'date' }, { key: 'earned', label: 'Total earned', type: 'money' }, { key: 'paid', label: 'Total paid', type: 'money' }, { key: 'outstanding', label: 'Unpaid', type: 'money', total: true }],
        actions: r => actBtns(r.outstanding > 0.005 ? ['pay', '💵 Pay'] : null, ['edit', 'Edit'], ['del', 'Delete', 'del']) });
      t.onAct((a, r) => { if (a === 'pay') salaryPaymentForm({ employee_id: r.id, amount: r.outstanding }, draw); if (a === 'edit') employeeForm(r, draw); if (a === 'del') confirmDelete(`employee "${r.name}"`, `/api/employees/${r.id}`, draw); });
      $('[data-emp]', body).onclick = () => employeeForm(null, draw);
      return;
    }
    body.innerHTML = `<div class="row" style="margin-bottom:10px"><label class="f">Month<input class="i" type="month" data-p value="${params.period || thisMonth()}"></label><button class="btn sm" style="align-self:end" data-all>Show all months</button></div><div data-t></div>`;
    const load = async all => {
      const rows = await get(`/api/payroll?${qs({ period: all ? '' : $('[data-p]', body).value })}`);
      const t = table($('[data-t]', body), { rows, exportTitle: 'Payroll', exportSubtitle: all ? 'All months' : fmonth($('[data-p]', body).value), empty: 'No salary entries for this month. Use “Create salaries for a month”.',
        columns: [{ key: 'period', label: 'Month', chrono: true, render: r => fmonth(r.period), exportValue: r => fmonth(r.period) }, { key: 'employee', label: 'Employee' }, { key: 'role', label: 'Role' },
          { key: 'basic', label: 'Basic', type: 'money', total: true }, { key: 'allowances', label: 'Allowances / overtime', type: 'money', total: true }, { key: 'deductions', label: 'Deductions / advance', type: 'money', total: true },
          { key: 'net', label: 'Net salary', type: 'money', total: true }, { key: 'paid', label: 'Paid', type: 'money', total: true }, { key: 'outstanding', label: 'Unpaid', type: 'money', total: true, render: r => r.outstanding ? `<b class="neg">${money(r.outstanding)}</b>` : '0.00' }, { key: 'account', label: 'Paid from' }],
        onRow: r => payrollForm(r, draw), actions: () => actBtns(['edit', 'Edit / pay'], ['del', 'Delete', 'del']) });
      t.onAct((a, r) => { if (a === 'edit') payrollForm(r, draw); if (a === 'del') confirmDelete(`salary of ${r.employee} for ${fmonth(r.period)}`, `/api/payroll/${r.id}`, draw); });
    };
    $('[data-p]', body).onchange = () => load(false);
    $('[data-all]', body).onclick = () => load(true);
    await load(false);
  };
  tabs($('[data-tabs]', el), [['salaries', '💵 Salaries'], ['employees', '👷 Employees'], ['payments', '💳 Salary payments (paid later)']], tab, t => { tab = t; draw(); });
  $('[data-add]').onclick = () => payrollForm(null, draw);
  $('[data-gen]').onclick = async () => {
    const L = await lookups();
    formModal({ title: 'Create salaries for a month', intro: '<div class="hint">Adds one salary entry (monthly salary) for every active employee who does not have one for this month yet. You can edit each one afterwards for overtime or deductions.</div>',
      fields: [{ name: 'period', label: 'Month', type: 'month', required: true, col: 4 }, { name: 'date', label: 'Date', type: 'date', col: 4 }, { name: 'pay_now', label: 'Mark as paid now', type: 'checkbox', col: 4 },
        { name: 'account_id', label: 'Paid from', type: 'select', col: 6, options: accSelect(L) }],
      values: { period: thisMonth(), date: today(), pay_now: true },
      onSubmit: async d => { d.account_id = +d.account_id; const r = await post('/api/payroll/generate', d); toast(`${r.created} salary entries created`); await draw(); } });
  };
  await draw();
}

async function salaryPaymentForm(row, after) {
  const L = await lookups();
  formModal({ title: row?.id ? 'Edit salary payment' : 'Pay unpaid salary',
    fields: [{ name: 'employee_id', label: 'Employee', type: 'combo', required: true, col: 6, options: opts(L.employees, { keep: row?.employee_id }) },
      { name: 'date', label: 'Date paid', type: 'date', required: true, col: 6 }, { name: 'amount', label: 'Amount', type: 'money', required: true, col: 6 },
      { name: 'account_id', label: 'Paid from', type: 'select', col: 6, options: accSelect(L, row?.account_id) }, { name: 'notes', label: 'Notes', col: 12 }],
    values: { date: today(), ...(row || {}) },
    onSubmit: async d => { d.employee_id = +d.employee_id; d.account_id = +d.account_id; row?.id ? await put(`/api/salary-payments/${row.id}`, d) : await post('/api/salary-payments', d); toast('Salary payment saved'); after && await after(); } });
}

async function employeeForm(row, after) {
  formModal({ title: row ? 'Edit employee' : 'Add employee',
    fields: [{ name: 'name', label: 'Name', required: true, col: 6 }, { name: 'role', label: 'Role / job', col: 6 }, { name: 'phone', label: 'Phone', col: 4 }, { name: 'cnic', label: 'CNIC', col: 4 },
      { name: 'monthly_salary', label: 'Monthly salary', type: 'money', col: 4 }, { name: 'join_date', label: 'Joining date', type: 'date', col: 4 }, { name: 'active', label: 'Active', type: 'checkbox', col: 4 }, { name: 'notes', label: 'Notes', col: 12 }],
    values: row || { active: true, join_date: today() },
    onSubmit: async d => { row ? await put(`/api/employees/${row.id}`, d) : await post('/api/employees', d); invalidate(); toast('Employee saved'); after && await after(); } });
}

async function payrollForm(row, after) {
  const L = await lookups();
  const m = formModal({ title: row ? `Salary — ${row.employee}` : 'Salary entry',
    fields: [{ name: 'employee_id', label: 'Employee', type: 'combo', required: true, col: 6, options: opts(L.employees, { keep: row?.employee_id, sub: 'role' }) },
      { name: 'period', label: 'Salary month', type: 'month', required: true, col: 3 }, { name: 'date', label: 'Date', type: 'date', required: true, col: 3 },
      { name: 'basic', label: 'Basic salary', type: 'money', col: 4 }, { name: 'allowances', label: '+ Allowances / overtime', type: 'money', col: 4 }, { name: 'deductions', label: '− Deductions / advance', type: 'money', col: 4 },
      { name: 'paid', label: 'Amount paid', type: 'money', col: 4, help: 'Leave 0 if not paid yet.' }, { name: 'account_id', label: 'Paid from', type: 'select', col: 4, options: accSelect(L, row?.account_id) },
      { name: 'notes', label: 'Notes', col: 4 }, { name: 'net_html', type: 'html', col: 12, html: '<div class="okbox" data-net style="margin:0"></div>' }],
    values: row || { period: thisMonth(), date: today() },
    onSubmit: async d => { d.employee_id = +d.employee_id; d.account_id = +d.account_id || null; delete d.net_html; row ? await put(`/api/payroll/${row.id}`, d) : await post('/api/payroll', d); toast('Salary saved'); after && await after(); } });
  const f = k => $(`[name=${k}]`, m.el);
  const calc = () => { const net = (parseNum(f('basic').value) || 0) + (parseNum(f('allowances').value) || 0) - (parseNum(f('deductions').value) || 0); $('[data-net]', m.el).innerHTML = `Net salary: <b>Rs ${money(net)}</b> · Unpaid after this: <b>Rs ${money(net - (parseNum(f('paid').value) || 0))}</b>`; };
  m.el.addEventListener('input', calc);
  f('employee_id').addEventListener('change', () => { const e = L.employees.find(x => x.id === +f('employee_id').value); if (e && !parseNum(f('basic').value)) { f('basic').value = e.monthly_salary; if (!row) f('paid').value = e.monthly_salary; } calc(); });
  calc();
}

// ================================================================ ASSETS & MACHINES
export async function renderAssets(el, params) {
  setHeader('Assets & Machines', 'Factory assets with their value, and the machines used in production.');
  let tab = params.tab || 'assets';
  el.innerHTML = '<div class="tabs" data-tabs></div><div class="panel" data-body></div>';
  const draw = async () => {
    const body = $('[data-body]', el);
    if (tab === 'machines') {
      body.innerHTML = '<div class="row end" style="margin-bottom:10px"><button class="btn primary" data-add>+ Add machine</button></div><div data-t></div>';
      const rows = await get('/api/machines');
      const t = table($('[data-t]', body), { rows, exportTitle: 'Machines', columns: [{ key: 'name', label: 'Machine', render: r => `<b>${esc(r.name)}</b>${r.active ? '' : ' <span class="badge">inactive</span>'}` }, { key: 'code', label: 'Code' }, { key: 'machine_type', label: 'Type' }, { key: 'production_count', label: 'Production entries', type: 'qty' }, { key: 'last_used', label: 'Last used', type: 'date' }, { key: 'notes', label: 'Notes' }],
        actions: () => actBtns(['edit', 'Edit'], ['del', 'Delete', 'del']) });
      t.onAct((a, r) => { if (a === 'edit') machineForm(r, draw); if (a === 'del') confirmDelete(`machine "${r.name}"`, `/api/machines/${r.id}`, draw); });
      $('[data-add]', body).onclick = () => machineForm(null, draw);
      return;
    }
    body.innerHTML = '<div class="row end" style="margin-bottom:10px"><button class="btn primary" data-add>+ Add asset</button></div><div data-t></div>';
    const rows = await get('/api/assets');
    const t = table($('[data-t]', body), { rows, exportTitle: 'Factory assets', columns: [{ key: 'name', label: 'Asset', render: r => `<b>${esc(r.name)}</b>` }, { key: 'asset_type', label: 'Type' }, { key: 'purchase_date', label: 'Purchased', type: 'date' },
      { key: 'cost', label: 'Cost', type: 'money', total: true }, { key: 'current_value', label: 'Current value', type: 'money', total: true }, { key: 'funding', label: 'Paid by', render: r => r.funding === 'paid' ? esc(r.account || 'Cash/bank') : 'Owner capital / opening' }, { key: 'notes', label: 'Notes' }],
      actions: () => actBtns(['edit', 'Edit'], ['del', 'Delete', 'del']) });
    t.onAct((a, r) => { if (a === 'edit') assetForm(r, draw); if (a === 'del') confirmDelete(`asset "${r.name}"`, `/api/assets/${r.id}`, draw); });
    $('[data-add]', body).onclick = () => assetForm(null, draw);
  };
  tabs($('[data-tabs]', el), [['assets', '🏗 Factory assets'], ['machines', '⚙ Machines']], tab, t => { tab = t; draw(); });
  await draw();
}

function machineForm(row, after) {
  formModal({ title: row ? 'Edit machine' : 'Add machine',
    fields: [{ name: 'name', label: 'Machine name', required: true, col: 6 }, { name: 'code', label: 'Code', col: 3 }, { name: 'machine_type', label: 'Type', type: 'select', col: 3, options: ['', 'Preform injection', 'Blow moulding', 'Crusher', 'Chiller', 'Compressor', 'Other'].map(x => ({ value: x, label: x || '—' })) },
      { name: 'notes', label: 'Notes', col: 12 }, { name: 'active', label: 'Active', type: 'checkbox', col: 12 }],
    values: row || { active: true },
    onSubmit: async d => { row ? await put(`/api/machines/${row.id}`, d) : await post('/api/machines', d); invalidate(); toast('Machine saved'); after && await after(); } });
}

async function assetForm(row, after) {
  const L = await lookups();
  formModal({ title: row ? 'Edit asset' : 'Add factory asset',
    fields: [{ name: 'name', label: 'Asset name', required: true, col: 6 }, { name: 'asset_type', label: 'Type', type: 'select', col: 6, options: ['Machinery', 'Building', 'Land', 'Vehicle', 'Generator', 'Moulds', 'Furniture', 'Electrical', 'Other'].map(x => ({ value: x, label: x })) },
      { name: 'purchase_date', label: 'Purchase date', type: 'date', required: true, col: 4 }, { name: 'cost', label: 'Cost (Rs)', type: 'money', col: 4 }, { name: 'current_value', label: 'Current value (Rs)', type: 'money', col: 4 },
      { name: 'funding', label: 'How was it paid?', type: 'select', col: 6, options: [{ value: 'opening', label: 'Already owned / owner capital' }, { value: 'paid', label: 'Paid from cash / bank' }] },
      { name: 'account_id', label: 'Paid from (if cash/bank)', type: 'select', col: 6, options: accSelect(L, row?.account_id) }, { name: 'notes', label: 'Notes', col: 12 }],
    values: row || { purchase_date: today(), funding: 'opening' },
    onSubmit: async d => { d.account_id = +d.account_id || null; row ? await put(`/api/assets/${row.id}`, d) : await post('/api/assets', d); toast('Asset saved'); after && await after(); } });
}
