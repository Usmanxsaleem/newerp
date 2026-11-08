import { $, $$, esc, get, state, setHeader, toast } from './core.js';

const NAV = [
  ['Overview', [['dashboard', '🏠', 'Dashboard']]],
  ['Sales & Purchases', [['sales', '🧾', 'Sales'], ['purchases', '🛒', 'Purchases'], ['customers', '👥', 'Customers'], ['suppliers', '🏭', 'Suppliers']]],
  ['Factory', [['production', '⚙', 'Production'], ['stocks', '📦', 'Stocks'], ['inventory', '💰', 'Inventory & Valuation'], ['daily-stock', '📋', 'Daily Stock Report'], ['recipes', '🧮', 'Recipe Costing']]],
  ['Money', [['cash', '🏦', 'Cash & Bank'], ['expenses', '💸', 'Expenses'], ['payroll', '👷', 'Payroll']]],
  ['Owners', [['partners', '🤝', 'Partners'], ['investors', '📈', 'Investors']]],
  ['Accounts', [['reports', '📊', 'Reports'], ['ledger', '📒', 'Journal & Ledger']]],
  ['Setup', [['assets', '🏗', 'Assets & Machines'], ['import', '⬆', 'Data Import'], ['settings', '🛠', 'Settings & Backup']]],
];

const PAGES = {
  dashboard: () => import('./pages/dashboard.js'),
  sales: () => import('./pages/trade.js').then(m => ({ render: m.renderSales })),
  purchases: () => import('./pages/trade.js').then(m => ({ render: m.renderPurchases })),
  customers: () => import('./pages/parties.js').then(m => ({ render: m.renderCustomers })),
  suppliers: () => import('./pages/parties.js').then(m => ({ render: m.renderSuppliers })),
  production: () => import('./pages/production.js').then(m => ({ render: m.renderProduction })),
  recipes: () => import('./pages/production.js').then(m => ({ render: m.renderRecipes })),
  stocks: () => import('./pages/stock.js').then(m => ({ render: m.renderStocks })),
  inventory: () => import('./pages/stock.js').then(m => ({ render: m.renderInventory })),
  'daily-stock': () => import('./pages/stock.js').then(m => ({ render: m.renderDailyStock })),
  cash: () => import('./pages/money.js').then(m => ({ render: m.renderCash })),
  expenses: () => import('./pages/money.js').then(m => ({ render: m.renderExpenses })),
  payroll: () => import('./pages/people.js').then(m => ({ render: m.renderPayroll })),
  partners: () => import('./pages/people.js').then(m => ({ render: m.renderPartners })),
  investors: () => import('./pages/people.js').then(m => ({ render: m.renderInvestors })),
  assets: () => import('./pages/people.js').then(m => ({ render: m.renderAssets })),
  reports: () => import('./pages/accounts.js').then(m => ({ render: m.renderReports })),
  ledger: () => import('./pages/accounts.js').then(m => ({ render: m.renderLedger })),
  import: () => import('./pages/system.js').then(m => ({ render: m.renderImport })),
  settings: () => import('./pages/system.js').then(m => ({ render: m.renderSettings })),
};

function drawNav(active) {
  $('#nav').innerHTML = NAV.map(([g, items]) => `<div class="nav-group">${g}</div>` +
    items.map(([k, ic, l]) => `<a class="nav-link ${k === active ? 'active' : ''}" href="#/${k}"><span class="ic">${ic}</span>${esc(l)}</a>`).join('')).join('');
}

export function parseHash() {
  const h = location.hash.replace(/^#\/?/, '') || 'dashboard';
  const [page, query = ''] = h.split('?');
  const params = Object.fromEntries(new URLSearchParams(query));
  return { page, params };
}

let renderSeq = 0;
async function route() {
  const { page, params } = parseHash();
  const key = PAGES[page] ? page : 'dashboard';
  drawNav(key);
  $$('.modal-back').forEach(m => m.remove());
  const seq = ++renderSeq;
  const content = $('#content');
  content.innerHTML = '<div class="loading">Loading…</div>';
  setHeader('', '', '');
  try {
    const mod = await PAGES[key]();
    if (seq !== renderSeq) return;
    content.innerHTML = '';
    await mod.render(content, params);
    // one-shot actions (open a form / record) should not repeat on refresh
    if (params.new || params.open) {
      const keep = Object.entries(params).filter(([k]) => !['new', 'open', 'party', 'customer', 'supplier'].includes(k));
      history.replaceState(null, '', `#/${key}${keep.length ? '?' + new URLSearchParams(keep) : ''}`);
    }
    window.scrollTo(0, 0);
  } catch (e) {
    console.error(e);
    content.innerHTML = `<div class="errbox">${esc(e.message)}</div>`;
    toast(e.message, true);
  }
}

window.addEventListener('hashchange', route);
setInterval(() => fetch('/api/heartbeat', { method: 'POST' }).catch(() => {}), 20000);
(async () => {
  try {
    state.health = await get('/api/health');
    state.desktop = !!state.health.desktop;
    $('#ver').textContent = 'v' + state.health.version;
    const s = await get('/api/settings');
    if (s.company_name) $('#brandName').textContent = s.company_name;
  } catch (e) { toast(e.message, true); }
  route();
})();
