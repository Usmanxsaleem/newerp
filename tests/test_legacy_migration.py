"""Data typed into the old v3 build must move into v4 with the same balances."""
import importlib.util
import os
import shutil
import sys
import tempfile
from pathlib import Path

from conftest import ROOT, ok


def make_legacy_db() -> Path:
    tmp = Path(tempfile.mkdtemp(prefix='legacy_v3_'))
    (tmp / 'backend').mkdir()
    (tmp / 'frontend').mkdir()
    (tmp / 'frontend' / 'index.html').write_text('<html></html>')
    shutil.copy(ROOT / 'legacy' / 'backend_v3' / 'app.py', tmp / 'backend' / 'app.py')
    db = tmp / 'erp.db'
    old_env = os.environ.get('ERP_DB_PATH')
    os.environ['ERP_DB_PATH'] = str(db)
    try:
        spec = importlib.util.spec_from_file_location('legacy_v3_app', tmp / 'backend' / 'app.py')
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        from fastapi.testclient import TestClient
        c = TestClient(mod.app)
        cu = ok(c.post('/api/customers', json={'name': 'Old Customer', 'opening_balance': 5000}))['id']
        su = ok(c.post('/api/suppliers', json={'name': 'Old Supplier', 'opening_balance': 2000}))['id']
        resin = ok(c.post('/api/products', json={'name': 'Old Resin', 'kind': 'raw', 'stock_category': 'raw', 'unit': 'kg', 'opening_qty': 100, 'opening_cost': 300}))['id']
        bottle = ok(c.post('/api/products', json={'name': 'Old Bottle', 'kind': 'finished', 'stock_category': 'bottle'}))['id']
        ok(c.post('/api/purchases', json={'date': '2026-08-01', 'invoice_no': 'P1', 'supplier_id': su, 'items': [{'product_id': resin, 'qty': 50, 'rate': 310}], 'paid': 5000}))
        ok(c.post('/api/sales', json={'date': '2026-08-02', 'invoice_no': 'S1', 'customer_id': cu, 'items': [{'product_id': bottle, 'qty': 1000, 'rate': 20}], 'paid': 1000}))
        ok(c.post('/api/cash', json={'date': '2026-08-03', 'direction': 'receipt', 'amount': 4000, 'customer_id': cu}))
        ok(c.post('/api/cash', json={'date': '2026-08-04', 'direction': 'payment', 'amount': 3000, 'supplier_id': su}))
        ok(c.post('/api/expenses', json={'date': '2026-08-05', 'category': 'Electricity', 'amount': 7000, 'payment_account': 'Cash'}))
        old_cust = next(x for x in c.get('/api/customers').json() if x['id'] == cu)['balance']
        old_sup = next(x for x in c.get('/api/suppliers').json() if x['id'] == su)['balance']
    finally:
        if old_env is None:
            os.environ.pop('ERP_DB_PATH', None)
        else:
            os.environ['ERP_DB_PATH'] = old_env
        sys.modules.pop('legacy_v3_app', None)
    return db, old_cust, old_sup


def test_legacy_v3_database_migrates(client):
    db, old_cust, old_sup = make_legacy_db()
    prev = ok(client.post('/api/import/preview', files={'file': ('erp.db', db.read_bytes())}, data={'import_type': 'legacy'}))
    assert prev['import_type'] == 'legacy'
    ok(client.post('/api/import/commit', json={'token': prev['token']}))
    cust = next(x for x in ok(client.get('/api/customers')) if x['name'] == 'Old Customer')
    sup = next(x for x in ok(client.get('/api/suppliers')) if x['name'] == 'Old Supplier')
    assert cust['balance'] == old_cust == 5000 + 20000 - 1000 - 4000
    assert sup['balance'] == old_sup == 2000 + 15500 - 5000 - 3000
    stock = {p['name']: p['stock'] for p in ok(client.get('/api/products'))}
    assert stock['Old Resin'] == 150 and stock['Old Bottle'] == 0
    d = ok(client.get('/api/dashboard'))
    assert all(x['ok'] for x in d['checks']), d['checks']
    assert ok(client.get('/api/reports/balance-sheet'))['balanced']
    # cannot migrate twice into a database that already has entries
    prev2 = ok(client.post('/api/import/preview', files={'file': ('erp2.db', db.read_bytes() + b'')}, data={'import_type': 'legacy'}))
    r = client.post('/api/import/commit', json={'token': prev2['token'], 'allow_duplicate_file': True})
    assert r.status_code == 409
