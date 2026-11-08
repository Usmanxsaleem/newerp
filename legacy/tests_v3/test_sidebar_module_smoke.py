"""Ensure every main sidebar module has a working API on a clean client database."""
from fastapi.testclient import TestClient
import backend.app as erp


def test_sidebar_module_endpoints_and_client_master_seed(tmp_path, monkeypatch):
    monkeypatch.setattr(erp, 'DB', tmp_path / 'clean_client.sqlite')
    erp.init_db()
    erp.init_client_extensions()
    erp.seed_client_masters_from_reference()
    client = TestClient(erp.app)

    # The client-supplied sales report gives customers and sellable stock names,
    # but does not provide actual suppliers, stock quantities, or recipes.
    assert len(client.get('/api/customers').json()) == 18
    products = client.get('/api/products').json()
    assert len(products) == 29
    assert len({p['name'].strip().casefold() for p in products}) == 29
    assert all(float(p.get('stock') or 0) == 0 for p in products)
    assert client.get('/api/suppliers').json() == []
    assert client.get('/api/recipes').json() == []

    paths = [
        '/api/health', '/api/settings', '/api/dashboard', '/api/customers',
        '/api/suppliers', '/api/products', '/api/stock-adjustments',
        '/api/machines', '/api/sales', '/api/purchases', '/api/recipes',
        '/api/valuation/stock', '/api/valuation/assets', '/api/payroll',
        '/api/investors', '/api/partners', '/api/assets',
        '/api/reports/production', '/api/reports/expenses',
        '/api/reports/trial-balance', '/api/reports/pl',
        '/api/reports/balance-sheet', '/api/reports/inventory',
        '/api/reports/production-cost', '/api/reports/ar', '/api/reports/ap',
        '/api/reports/cash-flow', '/api/reports/ledger/all', '/api/closing',
        '/api/expense-categories', '/api/import/batches',
        '/api/reports/daily-stock', '/api/reports/daily-stock.pdf',
        '/api/import/templates/sales', '/api/import/templates/purchases',
        '/api/import/templates/customers', '/api/import/templates/suppliers',
        '/api/import/templates/products', '/api/import/templates/expenses',
    ]
    for path in paths:
        response = client.get(path)
        assert response.status_code == 200, f'{path}: {response.status_code} {response.text[:300]}'
    pdf = client.get('/api/reports/daily-stock.pdf')
    assert pdf.content.startswith(b'%PDF')

    # Ensure import is discoverable even when sidebar entries are below the fold.
    index_html = (erp.FRONT / 'index.html').read_text(encoding='utf-8')
    assert 'id="importQuickNav"' in index_html
    assert 'Import Excel / PDF' in index_html
    assert "onclick=\"route('imports')\"" in index_html
    assert '/static/app.js?v=3.2.2' in index_html
    assert '/static/style.css?v=3.2.2' in index_html

    frontend = (erp.FRONT / 'app.js').read_text(encoding='utf-8')
    for label in ('Customers', 'Suppliers', 'Stocks', 'Data Import', 'Generate Invoice',
                  'Sales', 'Purchases', 'Production', 'Recipe Costing',
                  'Inventory & Valuation', 'Expenses', 'Cash & Bank', 'Payroll',
                  'Investors', 'Partners', 'Factory Assets', 'Machines', 'Reports & Closing'):
        assert f"['{label}'" in frontend, f'missing sidebar tab: {label}'
    assert 'Sales update customer balances only; issue stock manually from Stocks' in frontend
