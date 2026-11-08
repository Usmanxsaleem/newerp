"""Regression tests for defects found in the independent code review."""
import io

from openpyxl import Workbook

from conftest import ok
from test_erp import L, cash, checks_ok, setup_items


def xlsx(rows):
    wb = Workbook(); ws = wb.active
    for r in rows:
        ws.append(r)
    b = io.BytesIO(); wb.save(b); return b.getvalue()


def test_sales_template_keeps_received_and_gst(client):
    data = xlsx([['date', 'invoice_no', 'customer', 'product', 'pieces', 'kg', 'rate', 'amount', 'received', 'account', 'gst_rate'],
                 ['2026-08-01', 'T-1', 'Cust', '500ML', 100, '', 10, 1000, 400, 'Cash', 18]])
    p = ok(client.post('/api/import/preview', files={'file': ('s.xlsx', data)}, data={'import_type': 'auto'}))
    assert p['records'][0]['received'] == 400
    ok(client.post('/api/import/commit', json={'token': p['token']}))
    s = ok(client.get('/api/sales'))[0]
    assert s['gst_amount'] == 180 and s['total'] == 1180
    assert next(c for c in ok(client.get('/api/customers')) if c['name'] == 'Cust')['balance'] == 780
    checks_ok(client)


def test_stock_never_negative_paths(client):
    items = setup_items(client)
    pid = items['PET Resin']
    ok(client.put(f'/api/products/{pid}', json={'name': 'PET Resin', 'category': 'raw', 'unit': 'kg', 'opening_qty': 100, 'opening_date': '2026-01-01'}))
    ok(client.post('/api/stock-adjustments', json={'date': '2026-02-01', 'product_id': pid, 'direction': 'out', 'qty': 80}))
    r = client.put(f'/api/products/{pid}', json={'name': 'PET Resin', 'category': 'raw', 'unit': 'kg', 'opening_qty': 100, 'opening_date': '2026-03-01'})
    assert r.status_code == 400
    assert client.post('/api/products', json={'name': 'Neg', 'category': 'raw', 'opening_qty': -5}).status_code == 400
    # undo of an import whose stock was already used is refused
    data = xlsx([['date', 'bill_no', 'supplier', 'product', 'quantity', 'rate'], ['2026-04-01', 'B', 'S', 'Crush', 100, 10]])
    p = ok(client.post('/api/import/preview', files={'file': ('p.xlsx', data)}, data={'import_type': 'purchases'}))
    ok(client.post('/api/import/commit', json={'token': p['token']}))
    crush = next(x for x in ok(client.get('/api/products')) if x['name'] == 'Crush')['id']
    ok(client.post('/api/stock-adjustments', json={'date': '2026-04-02', 'product_id': crush, 'direction': 'out', 'qty': 60}))
    batch = ok(client.get('/api/import/batches'))[0]
    assert client.post(f"/api/import/batches/{batch['id']}/undo").status_code == 400
    checks_ok(client)


def test_receivable_accounts_protected(client):
    ar = next(a for a in L(client)['accounts'] if a['code'] == '1100')
    assert client.put(f"/api/accounts/{ar['id']}", json={'name': ar['name'], 'type': 'asset', 'opening_balance': 1000}).status_code == 400
    cu = ok(client.post('/api/customers', json={'name': 'C'}))['id']
    r = client.post('/api/payments', json={'date': '2026-08-01', 'direction': 'in', 'party_type': 'other', 'category_account_id': ar['id'], 'account_id': cash(client), 'amount': 5})
    assert r.status_code == 400
    checks_ok(client)


def test_closed_month_figures_do_not_change_with_rate(client):
    items = setup_items(client)
    pid = items['PET Resin']
    sup = ok(client.post('/api/suppliers', json={'name': 'S'}))['id']
    ok(client.post('/api/purchases', json={'date': '2026-01-10', 'supplier_id': sup, 'lines': [{'product_id': pid, 'qty': 10, 'rate': 300}]}))
    before = ok(client.get('/api/reports/profit-loss?start=2026-01-01&end=2026-01-31'))['net_profit']
    ok(client.post('/api/period-locks', json={'period': '2026-01'}))
    ok(client.put(f'/api/products/{pid}/rate', json={'valuation_rate': 999}))
    after = ok(client.get('/api/reports/profit-loss?start=2026-01-01&end=2026-01-31'))['net_profit']
    assert before == after
    assert ok(client.get('/api/reports/balance-sheet?as_of=2026-01-31'))['balanced']
    assert ok(client.get('/api/reports/balance-sheet'))['balanced']


def test_dispatch_is_one_save_and_salary_paid_later(client):
    items = setup_items(client)
    cu = ok(client.post('/api/customers', json={'name': 'C'}))['id']
    b = items['1500ML Bottle']
    ok(client.put(f'/api/products/{b}', json={'name': '1500ML Bottle', 'category': 'bottle', 'opening_qty': 50, 'opening_date': '2026-01-01'}))
    inv = ok(client.post('/api/sales', json={'date': '2026-08-01', 'customer_id': cu, 'dispatch': True, 'lines': [{'product_id': b, 'pieces': 40, 'rate': 1}]}))
    assert next(p for p in ok(client.get('/api/products')) if p['id'] == b)['stock'] == 10
    # too much: nothing at all is saved
    r = client.post(f"/api/sales/{inv['id']}/dispatch", json={'date': '2026-08-02', 'items': [{'product_id': b, 'qty': 5}, {'product_id': b, 'qty': 50}]})
    assert r.status_code == 400
    assert next(p for p in ok(client.get('/api/products')) if p['id'] == b)['stock'] == 10
    e = ok(client.post('/api/employees', json={'name': 'E', 'monthly_salary': 1000}))['id']
    ok(client.post('/api/payroll/generate', json={'period': '2026-08', 'pay_now': False}))
    ok(client.post('/api/salary-payments', json={'date': '2026-09-03', 'employee_id': e, 'amount': 600, 'account_id': cash(client)}))
    assert next(x for x in ok(client.get('/api/employees')) if x['id'] == e)['outstanding'] == 400
    assert client.post('/api/salary-payments', json={'date': '2026-09-04', 'employee_id': e, 'amount': 500, 'account_id': cash(client)}).status_code == 400
    checks_ok(client)
