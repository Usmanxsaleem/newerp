"""v4.2 client changes:
1. Purchase bills can be entered without adding the items to stock (supplier ledger / payables only).
2. Customer receipts can record income tax deducted by the customer (default 5.5%), which also clears the customer balance.
Plus: an existing v4.1 database upgrades without any figure changing.
"""
import sqlite3

from conftest import ok
from test_erp import L, bank, cash, checks_ok, setup_items


def stock(client):
    return {p['name']: p['stock'] for p in ok(client.get('/api/products'))}


def acct(client, code):
    return next(a for a in L(client)['accounts'] if a['code'] == code)


def tb_balance(client, code):
    a = acct(client, code)
    row = next((r for r in ok(client.get('/api/reports/trial-balance'))['rows'] if r['account_id'] == a['id']), None)
    return 0 if row is None else round(row['closing_debit'] - row['closing_credit'], 2)


# ---------------------------------------------------------------- 1. purchase without stock
def test_purchase_default_still_adds_stock(client):
    items = setup_items(client)
    sup = ok(client.post('/api/suppliers', json={'name': 'S'}))['id']
    b = ok(client.post('/api/purchases', json={'date': '2026-08-01', 'supplier_id': sup, 'lines': [{'product_id': items['PET Resin'], 'qty': 100, 'rate': 300}]}))
    assert b['add_to_stock'] == 1
    assert stock(client)['PET Resin'] == 100
    checks_ok(client)


def test_purchase_bill_only_updates_supplier_not_stock(client):
    items = setup_items(client)
    sup = ok(client.post('/api/suppliers', json={'name': 'Resin House'}))['id']
    b = ok(client.post('/api/purchases', json={'date': '2026-08-01', 'bill_no': 'B1', 'supplier_id': sup, 'purchase_type': 'registered', 'gst_rate': 18,
                                               'lines': [{'product_id': items['PET Resin'], 'qty': 1000, 'rate': 300}], 'add_to_stock': False,
                                               'paid_now': {'amount': 54000, 'account_id': cash(client)}}))
    assert b['add_to_stock'] == 0 and b['total'] == 354000
    assert stock(client)['PET Resin'] == 0
    s = next(x for x in ok(client.get('/api/suppliers')) if x['id'] == sup)
    assert s['balance'] == 300000
    led = ok(client.get(f'/api/suppliers/{sup}/ledger'))
    assert [r['type'] for r in led['rows']] == ['Purchase bill', 'Payment made'] and led['closing'] == 300000
    d = checks_ok(client)
    assert d['payables'] == 300000
    # still a purchase in the P&L (periodic method) and in the purchase register
    pl = ok(client.get('/api/reports/profit-loss?start=2026-08-01&end=2026-08-31'))
    assert pl['purchases'] == 300000 and pl['closing_stock'] == 0
    assert ok(client.get('/api/purchases'))[0]['add_to_stock'] == 0
    # stock card and daily stock report show nothing for it
    assert ok(client.get(f"/api/products/{items['PET Resin']}/card"))['rows'] == [] or all(r['source'] != 'purchase' for r in ok(client.get(f"/api/products/{items['PET Resin']}/card"))['rows'])
    rep = ok(client.get('/api/reports/daily-stock?start=2026-08-01&end=2026-08-31'))
    assert all(r['purchased'] == 0 for r in rep['rows'] if r['product'] == 'PET Resin')
    # production cannot use stock that was never added
    r = client.post('/api/productions', json={'date': '2026-08-02', 'production_type': 'preform', 'product_id': items['28G Preform'], 'qty': 10,
                                              'inputs': [{'product_id': items['PET Resin'], 'qty': 1}]})
    assert r.status_code == 400


def test_purchase_stock_option_can_be_changed_on_edit(client):
    items = setup_items(client)
    sup = ok(client.post('/api/suppliers', json={'name': 'S'}))['id']
    body = {'date': '2026-08-01', 'supplier_id': sup, 'lines': [{'product_id': items['Crush'], 'qty': 100, 'rate': 180}], 'add_to_stock': False}
    b = ok(client.post('/api/purchases', json=body))
    assert stock(client)['Crush'] == 0
    ok(client.put(f"/api/purchases/{b['id']}", json={**body, 'add_to_stock': True}))
    assert stock(client)['Crush'] == 100
    ok(client.post('/api/stock-adjustments', json={'date': '2026-08-02', 'product_id': items['Crush'], 'direction': 'out', 'qty': 60}))
    # un-ticking now would make stock negative -> refused, nothing changed
    assert client.put(f"/api/purchases/{b['id']}", json={**body, 'add_to_stock': False}).status_code == 400
    assert stock(client)['Crush'] == 40
    assert ok(client.get(f"/api/purchases/{b['id']}"))['add_to_stock'] == 1
    checks_ok(client)


def test_purchase_return_bill_only(client):
    items = setup_items(client)
    sup = ok(client.post('/api/suppliers', json={'name': 'S'}))['id']
    ok(client.post('/api/purchases', json={'date': '2026-08-01', 'supplier_id': sup, 'lines': [{'product_id': items['Handle'], 'qty': 1000, 'rate': 4}], 'add_to_stock': False}))
    # a stock-moving return is refused (nothing in stock), a bill-only return is fine
    r = client.post('/api/purchases', json={'date': '2026-08-02', 'supplier_id': sup, 'kind': 'return', 'lines': [{'product_id': items['Handle'], 'qty': 100, 'rate': 4}]})
    assert r.status_code == 400
    ok(client.post('/api/purchases', json={'date': '2026-08-02', 'supplier_id': sup, 'kind': 'return', 'lines': [{'product_id': items['Handle'], 'qty': 100, 'rate': 4}], 'add_to_stock': False}))
    assert stock(client)['Handle'] == 0
    assert next(x for x in ok(client.get('/api/suppliers')) if x['id'] == sup)['balance'] == 3600
    checks_ok(client)


# ---------------------------------------------------------------- 2. income tax deducted on receipts
def test_default_income_tax_rate_setting(client):
    assert ok(client.get('/api/settings'))['income_tax_rate'] == '5.5'
    ok(client.put('/api/settings', json={'income_tax_rate': '4.5'}))
    assert L(client)['settings']['income_tax_rate'] == '4.5'
    assert client.put('/api/settings', json={'income_tax_rate': 'abc'}).status_code == 400
    assert client.put('/api/settings', json={'income_tax_rate': '150'}).status_code == 400


def test_receipt_with_income_tax_clears_customer_balance(client):
    items = setup_items(client)
    cu = ok(client.post('/api/customers', json={'name': 'ICE BERG'}))['id']
    inv = ok(client.post('/api/sales', json={'date': '2026-08-10', 'customer_id': cu, 'sale_type': 'registered', 'gst_rate': 18,
                                             'lines': [{'product_id': items['1500ML Bottle'], 'pieces': 5000, 'rate': 20, 'rate_per': 'pcs'}]}))
    assert inv['total'] == 118000  # invoice itself unchanged: amount + GST
    tax = round(118000 * 5.5 / 100, 2)  # 6,490
    r = ok(client.post('/api/payments', json={'date': '2026-08-20', 'direction': 'in', 'party_type': 'customer', 'customer_id': cu,
                                              'account_id': bank(client), 'amount': 118000 - tax, 'tax_deducted': tax, 'reference': 'CHQ 9'}))
    assert r['party_balance'] == 0
    led = ok(client.get(f'/api/customers/{cu}/ledger'))
    assert [(x['type'], x['credit']) for x in led['rows'][1:]] == [('Payment received', 111510), ('Income tax deducted', 6490)]
    assert led['closing'] == 0
    assert {i['invoice_no']: i['status'] for i in led['invoices']} == {inv['invoice_no']: 'Paid'}
    # bank only got the money actually received; tax sits in the advance-tax asset account
    assert next(a for a in ok(client.get('/api/money-accounts')) if a['id'] == bank(client))['balance'] == 111510
    assert tb_balance(client, '1260') == 6490
    assert tb_balance(client, '1100') == 0
    d = checks_ok(client)
    assert d['receivables'] == 0
    p = ok(client.get('/api/payments'))[0]
    assert p['amount'] == 111510 and p['tax_deducted'] == 6490
    # tax does not touch the P&L (it is an advance tax asset)
    pl = ok(client.get('/api/reports/profit-loss?start=2026-08-01&end=2026-08-31'))
    assert pl['net_sales'] == 100000


def test_receipt_tax_edit_delete_and_partial(client):
    items = setup_items(client)
    cu = ok(client.post('/api/customers', json={'name': 'C', 'opening_balance': 10000, 'opening_date': '2026-07-01'}))['id']
    ok(client.post('/api/sales', json={'date': '2026-08-10', 'customer_id': cu, 'lines': [{'product_id': items['1500ML Bottle'], 'pieces': 1000, 'rate': 50}]}))
    body = {'date': '2026-08-20', 'direction': 'in', 'party_type': 'customer', 'customer_id': cu, 'account_id': cash(client), 'amount': 30000, 'tax_deducted': 1000}
    pid = ok(client.post('/api/payments', json=body))['id']
    bal = lambda: next(x for x in ok(client.get('/api/customers')) if x['id'] == cu)['balance']
    assert bal() == 60000 - 31000
    ok(client.put(f'/api/payments/{pid}', json={**body, 'tax_deducted': 0}))
    assert bal() == 30000 and tb_balance(client, '1260') == 0
    ok(client.put(f'/api/payments/{pid}', json={**body, 'tax_deducted': 2500}))
    assert bal() == 27500 and tb_balance(client, '1260') == 2500
    checks_ok(client)
    ok(client.delete(f'/api/payments/{pid}'))
    assert bal() == 60000 and tb_balance(client, '1260') == 0
    checks_ok(client)


def test_income_tax_only_on_customer_receipts(client):
    cu = ok(client.post('/api/customers', json={'name': 'C'}))['id']
    sup = ok(client.post('/api/suppliers', json={'name': 'S'}))['id']
    base = {'date': '2026-08-20', 'account_id': cash(client), 'amount': 100, 'tax_deducted': 5}
    assert client.post('/api/payments', json={**base, 'direction': 'out', 'party_type': 'supplier', 'supplier_id': sup}).status_code == 400
    assert client.post('/api/payments', json={**base, 'direction': 'out', 'party_type': 'customer', 'customer_id': cu}).status_code == 400
    assert client.post('/api/payments', json={**base, 'direction': 'in', 'party_type': 'customer', 'customer_id': cu, 'tax_deducted': -1}).status_code == 400
    # old clients that never send tax_deducted keep working
    ok(client.post('/api/payments', json={'date': '2026-08-20', 'direction': 'in', 'party_type': 'customer', 'customer_id': cu, 'account_id': cash(client), 'amount': 100}))
    checks_ok(client)


def test_tax_not_allowed_on_invoice_paid_now_receipt(client):
    items = setup_items(client)
    cu = ok(client.post('/api/customers', json={'name': 'C'}))['id']
    inv = ok(client.post('/api/sales', json={'date': '2026-08-10', 'customer_id': cu, 'lines': [{'product_id': items['1500ML Bottle'], 'pieces': 100, 'rate': 10}],
                                             'paid_now': {'amount': 500, 'account_id': cash(client)}}))
    pid = inv['paid_now']['id']
    r = client.put(f'/api/payments/{pid}', json={'date': '2026-08-10', 'direction': 'in', 'party_type': 'customer', 'customer_id': cu, 'account_id': cash(client), 'amount': 500, 'tax_deducted': 20})
    assert r.status_code == 409
    checks_ok(client)


def test_receipt_tax_respects_month_lock(client):
    cu = ok(client.post('/api/customers', json={'name': 'C'}))['id']
    ok(client.post('/api/period-locks', json={'period': '2026-07'}))
    r = client.post('/api/payments', json={'date': '2026-07-20', 'direction': 'in', 'party_type': 'customer', 'customer_id': cu, 'account_id': cash(client), 'amount': 100, 'tax_deducted': 5})
    assert r.status_code == 409


# ---------------------------------------------------------------- 3. upgrade of an existing v4.1 database
def test_v41_database_upgrades_without_changing_figures(client):
    from backend import db
    items = setup_items(client)
    sup = ok(client.post('/api/suppliers', json={'name': 'S', 'opening_balance': 5000, 'opening_date': '2026-07-01'}))['id']
    cu = ok(client.post('/api/customers', json={'name': 'C'}))['id']
    ok(client.post('/api/purchases', json={'date': '2026-08-01', 'supplier_id': sup, 'purchase_type': 'registered', 'gst_rate': 18,
                                           'lines': [{'product_id': items['PET Resin'], 'qty': 500, 'rate': 300}]}))
    ok(client.post('/api/sales', json={'date': '2026-08-02', 'customer_id': cu, 'lines': [{'product_id': items['1500ML Bottle'], 'pieces': 100, 'rate': 25}]}))
    ok(client.post('/api/payments', json={'date': '2026-08-03', 'direction': 'in', 'party_type': 'customer', 'customer_id': cu, 'account_id': cash(client), 'amount': 1000}))
    ok(client.post('/api/accounts', json={'name': 'My own 1260 account', 'type': 'asset', 'code': '1599'}))  # renamed to 1260 below, as a v4.1 user could have

    def figures():
        return (stock(client), [(x['name'], x['balance']) for x in ok(client.get('/api/customers'))],
                [(x['name'], x['balance']) for x in ok(client.get('/api/suppliers'))],
                ok(client.get('/api/reports/balance-sheet'))['total_assets'], ok(client.get('/api/reports/trial-balance'))['totals'])
    before = figures()

    # turn the database back into a v4.1 one: no new columns, no 1260 system account, no tax setting
    c = sqlite3.connect(db.DB_PATH)
    for v in ('gl', 'gl_signed', 'stock_moves', 'acc'):
        c.execute(f'DROP VIEW IF EXISTS {v}')
    c.execute("DELETE FROM accounts WHERE code='1260' AND is_system=1")
    c.execute("UPDATE accounts SET code='1260' WHERE name='My own 1260 account'")
    c.execute('ALTER TABLE purchases DROP COLUMN add_to_stock')
    c.execute('ALTER TABLE payments DROP COLUMN tax_deducted')
    c.execute("DELETE FROM settings WHERE key='income_tax_rate'")
    c.commit()
    c.close()

    db.init_db()  # what the new version does on first start

    c = sqlite3.connect(db.DB_PATH)
    assert 'add_to_stock' in {r[1] for r in c.execute('PRAGMA table_info(purchases)')}
    assert 'tax_deducted' in {r[1] for r in c.execute('PRAGMA table_info(payments)')}
    assert c.execute('SELECT COUNT(*) FROM purchases WHERE add_to_stock<>1').fetchone()[0] == 0
    assert c.execute('SELECT COUNT(*) FROM payments WHERE tax_deducted<>0').fetchone()[0] == 0
    sysacc = c.execute("SELECT name, is_system FROM accounts WHERE code='1260'").fetchone()
    mine = c.execute("SELECT code FROM accounts WHERE name='My own 1260 account'").fetchone()[0]
    c.close()
    assert sysacc[1] == 1 and 'Income Tax' in sysacc[0] and mine != '1260'
    assert figures() == before
    assert ok(client.get('/api/settings'))['income_tax_rate'] == '5.5'
    checks_ok(client)
