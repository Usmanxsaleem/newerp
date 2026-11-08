import { esc, fdate, fmonth, get, money, qty, setHeader } from '../core.js';

export async function render(el) {
  setHeader('Dashboard', 'Today at a glance — all figures update instantly after every entry',
    `<a class="btn primary" href="#/sales?new=1">+ New Sale</a><a class="btn" href="#/purchases?new=1">+ Purchase</a><a class="btn" href="#/production?new=preform">+ Production</a><a class="btn" href="#/cash?new=in">+ Receipt</a>`);
  const d = await get('/api/dashboard');
  const bad = d.checks.filter(c => !c.ok);
  const maxTrend = Math.max(1, ...d.trend.map(t => Math.max(t.sales, t.purchases, t.expenses)));
  el.innerHTML = `
    ${bad.length ? `<div class="errbox"><b>Attention:</b> ${bad.map(c => esc(c.name) + (c.detail ? ` (${esc(c.detail)})` : '')).join(' · ')}</div>` : ''}
    <div class="grid g4">
      <a class="card click" href="#/customers" style="text-decoration:none;color:inherit"><div class="label">Receivables (customers owe us)</div><div class="value">Rs ${money(d.receivables)}</div>
        <div class="sub">${d.customer_advances ? `Advances received: ${money(d.customer_advances)}` : 'Click to see each customer'}</div></a>
      <a class="card click" href="#/suppliers" style="text-decoration:none;color:inherit"><div class="label">Payables (we owe suppliers)</div><div class="value">Rs ${money(d.payables)}</div>
        <div class="sub">${d.supplier_advances ? `Advances paid: ${money(d.supplier_advances)}` : 'Click to see each supplier'}</div></a>
      <a class="card click" href="#/inventory" style="text-decoration:none;color:inherit"><div class="label">Stock value</div><div class="value">Rs ${money(d.stock_value)}</div>
        <div class="sub">Raw ${money(d.stock_totals.raw)} · Preform ${money(d.stock_totals.preform)} · Bottle ${money(d.stock_totals.bottle)}</div></a>
      <a class="card click" href="#/cash" style="text-decoration:none;color:inherit"><div class="label">Cash & bank balance</div><div class="value">Rs ${money(d.cash_total)}</div>
        <div class="sub">${d.money.filter(m => m.active || m.balance).map(m => `${esc(m.name)}: ${money(m.balance)}`).join(' · ')}</div></a>
    </div>
    <div class="grid g5" style="margin-top:14px">
      <div class="card"><div class="label">Sales this month</div><div class="value">${money(d.month_sales)}</div></div>
      <div class="card"><div class="label">Received this month</div><div class="value">${money(d.month_received)}</div></div>
      <div class="card"><div class="label">Purchases this month</div><div class="value">${money(d.month_purchases)}</div></div>
      <div class="card"><div class="label">Expenses this month</div><div class="value">${money(d.month_expenses)}</div></div>
      <div class="card"><div class="label">Production this month</div><div class="value" style="font-size:16px">${qty(d.month_production.preform || 0)} preforms<br>${qty(d.month_production.bottle || 0)} bottles</div>
        <div class="sub">Today: ${qty(d.today_production.preform || 0)} preforms, ${qty(d.today_production.bottle || 0)} bottles</div></div>
    </div>
    <div class="grid g2" style="margin-top:14px">
      <div class="panel"><div class="panel-title">Last 12 months<span class="spacer"></span><span class="legend"><span><i style="background:var(--primary)"></i>Sales</span><span><i style="background:#f0a43a"></i>Purchases</span><span><i style="background:#9aa6bd"></i>Expenses</span></span></div>
        ${d.trend.length ? `<div class="chart">${d.trend.map(t => `<div class="col" title="${fmonth(t.month)}: sales ${money(t.sales)}, purchases ${money(t.purchases)}, expenses ${money(t.expenses)}"><div class="bars">
          <span style="height:${Math.max(1, t.sales / maxTrend * 120)}px"></span><span class="b" style="height:${Math.max(1, t.purchases / maxTrend * 120)}px"></span><span class="c" style="height:${Math.max(1, t.expenses / maxTrend * 120)}px"></span></div>
          <div class="lbl">${fmonth(t.month).slice(0, 3)}</div></div>`).join('')}</div>` : '<div class="empty">No sales yet.</div>'}
      </div>
      <div class="panel"><div class="panel-title">Low stock</div>
        ${d.low_stock.length ? `<table class="t"><tbody>${d.low_stock.map(i => `<tr><td>${esc(i.name)}</td><td class="num">${qty(i.qty)} ${esc(i.unit)}</td><td class="num muted">min ${qty(i.reorder_level)}</td></tr>`).join('')}</tbody></table>` : '<div class="muted small">No item is below its minimum level. (Set a minimum level on any stock item to get alerts here.)</div>'}
      </div>
    </div>
    <div class="grid g3">
      <div class="panel"><div class="panel-title">Customers who owe the most</div>${list(d.top_debtors, 'customers')}</div>
      <div class="panel"><div class="panel-title">Suppliers we owe the most</div>${list(d.top_creditors, 'suppliers')}</div>
      <div class="panel"><div class="panel-title">Recent activity<span class="spacer"></span><a class="small" href="#/settings?tab=log">View all</a></div>
        ${d.recent.length ? d.recent.map(r => `<div class="small" style="padding:4px 0;border-bottom:1px solid #eef1f5"><span class="badge">${esc(r.action)}</span> ${esc(r.entity)} — ${esc(r.summary)}<br><span class="muted">${esc(r.ts)}</span></div>`).join('') : '<div class="muted small">Nothing yet.</div>'}
      </div>
    </div>
    <div class="panel"><div class="panel-title">Self-checks</div>
      <div class="row">${d.checks.map(c => `<span class="badge ${c.ok ? 'green' : 'red'}">${c.ok ? '✓' : '✗'} ${esc(c.name)}</span>`).join('')}</div>
      <div class="muted small" style="margin-top:8px">These checks run every time the dashboard opens. If one turns red, the books need attention — nothing is hidden.</div>
    </div>`;
}

function list(items, kind) {
  if (!items.length) return '<div class="muted small">No outstanding balances.</div>';
  return `<table class="t"><tbody>${items.map(r => `<tr class="clickable" onclick="location.hash='#/${kind}?id=${r.id}'"><td>${esc(r.name)}</td><td class="num bold">${money(r.balance)}</td></tr>`).join('')}</tbody></table>`;
}
