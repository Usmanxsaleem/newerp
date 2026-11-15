"""End-to-end checks of every client requirement."""
from pathlib import Path

from conftest import ROOT, ok


def L(client):
    return client.get('/api/lookups').json()


def cash(client):
    return next(a['id'] for a in L(client)['money_accounts'] if a['kind'] == 'cash')


def bank(client):
    return next(a['id'] for a in L(client)['money_accounts'] if a['kind'] == 'bank')


def setup_items(client):
    ids = {}
    for name, cat, unit, rate, w in [('PET Resin', 'raw', 'kg', 300, 0), ('Crush', 'raw', 'kg', 180, 0), ('Handle', 'raw', 'pcs', 4, 0),
                                     ('Cap 28mm', 'raw', 'pcs', 1.5, 0), ('28G Preform', 'preform', 'pcs', 12, 28), ('1500ML Bottle', 'bottle', 'pcs', 20, 28)]:
        ids[name] = ok(client.post('/api/products', json={'name': name, 'category': cat, 'unit': unit, 'valuation_rate': rate, 'weight_grams': w}))['id']
    return ids


def checks_ok(client):
    d = ok(client.get('/api/dashboard'))
    bad = [x for x in d['checks'] if not x['ok']]
    assert not bad, bad
    assert ok(client.get('/api/reports/balance-sheet'))['balanced']
    return d


def test_purchase_adds_stock_and_payable_and_ledger(client):
    items = setup_items(client)
    sup = ok(client.post('/api/suppliers', json={'name': 'Resin House'}))['id']
    ok(client.post('/api/purchases', json={'date': '2026-08-01', 'bill_no': 'B1', 'supplier_id': sup, 'purchase_type': 'unregistered', 'gst_rate': 18,
                                           'lines': [{'product_id': items['PET Resin'], 'qty': 1000, 'rate': 310}],
                                           'paid_now': {'amount': 100000, 'account_id': cash(client)}}))
    prods = {p['name']: p for p in ok(client.get('/api/products'))}
    assert prods['PET Resin']['stock'] == 1000
    s = next(x for x in ok(client.get('/api/suppliers')) if x['id'] == sup)
    assert s['balance'] == 210000  # unregistered -> GST zero
    led = ok(client.get(f'/api/suppliers/{sup}/ledger'))
    assert [r['type'] for r in led['rows']] == ['Purchase bill', 'Payment made'] and led['closing'] == 210000
    # pay supplier from Cash & Bank -> balance and payables drop
    ok(client.post('/api/payments', json={'date': '2026-08-05', 'direction': 'out', 'party_type': 'supplier', 'supplier_id': sup, 'account_id': bank(client), 'amount': 60000}))
    d = checks_ok(client)
    assert d['payables'] == 150000


def test_sale_does_not_touch_stock_and_updates_receivable(client):
    items = setup_items(client)
    cu = ok(client.post('/api/customers', json={'name': 'Gaza Water'}))['id']
    inv = ok(client.post('/api/sales', json={'date': '2026-08-10', 'customer_id': cu, 'sale_type': 'registered', 'gst_rate': 18,
                                             'lines': [{'product_id': items['1500ML Bottle'], 'pieces': 1000.5, 'rate': 22.25, 'rate_per': 'pcs'}]}))
    assert inv['subtotal'] == round(1000.5 * 22.25, 2) and inv['gst_amount'] == round(inv['subtotal'] * 0.18, 2)
    assert inv['invoice_no'] == 'INV-0001'
    assert ok(client.get('/api/products'))[-1]['stock'] == 0  # no automatic stock out
    d = checks_ok(client)
    assert d['receivables'] == inv['total']
    # unregistered sale => GST forced to zero
    inv2 = ok(client.post('/api/sales', json={'date': '2026-08-11', 'customer_id': cu, 'sale_type': 'unregistered', 'gst_rate': 18,
                                              'lines': [{'product_id': items['28G Preform'], 'kg': 50, 'rate': 360, 'rate_per': 'kg'}]}))
    assert inv2['gst_amount'] == 0 and inv2['total'] == 18000
    # receipt from customer reduces balance + A/R
    ok(client.post('/api/payments', json={'date': '2026-08-12', 'direction': 'in', 'party_type': 'customer', 'customer_id': cu, 'account_id': cash(client), 'amount': 18000}))
    led = ok(client.get(f'/api/customers/{cu}/ledger'))
    assert led['closing'] == inv['total']
    statuses = {i['invoice_no']: i['status'] for i in led['invoices']}
    assert statuses == {'INV-0001': 'Partly paid', 'INV-0002': 'Unpaid'}  # FIFO: oldest first
    assert checks_ok(client)['receivables'] == inv['total']


def test_edit_customer_opening_balance_updates_dashboard(client):
    cu = ok(client.post('/api/customers', json={'name': 'Ice Berg', 'opening_balance': 5600, 'opening_date': '2026-07-31'}))['id']
    assert checks_ok(client)['receivables'] == 5600
    ok(client.put(f'/api/customers/{cu}', json={'name': 'Ice Berg', 'opening_balance': 9000, 'opening_date': '2026-07-31'}))
    assert checks_ok(client)['receivables'] == 9000
    sup = ok(client.post('/api/suppliers', json={'name': 'Cap Maker', 'opening_balance': 1000}))['id']
    ok(client.put(f'/api/suppliers/{sup}', json={'name': 'Cap Maker', 'opening_balance': 2500}))
    assert checks_ok(client)['payables'] == 2500


def test_edit_and_delete_everything(client):
    items = setup_items(client)
    cu = ok(client.post('/api/customers', json={'name': 'Badar'}))['id']
    inv = ok(client.post('/api/sales', json={'date': '2026-08-01', 'customer_id': cu, 'lines': [{'product_id': items['1500ML Bottle'], 'pieces': 100, 'rate': 20}],
                                             'paid_now': {'amount': 500, 'account_id': cash(client)}}))
    ok(client.post('/api/payments', json={'date': '2026-08-02', 'direction': 'in', 'party_type': 'customer', 'customer_id': cu, 'account_id': cash(client), 'amount': 1000}))
    # editing an invoice that already has receipts is allowed
    ok(client.put(f"/api/sales/{inv['id']}", json={'date': '2026-08-01', 'customer_id': cu, 'invoice_no': inv['invoice_no'],
                                                    'lines': [{'product_id': items['1500ML Bottle'], 'pieces': 200, 'rate': 20}],
                                                    'paid_now': {'amount': 500, 'account_id': cash(client)}}))
    assert next(c for c in ok(client.get('/api/customers')) if c['id'] == cu)['balance'] == 4000 - 1500
    ok(client.delete(f"/api/sales/{inv['id']}"))
    assert next(c for c in ok(client.get('/api/customers')) if c['id'] == cu)['balance'] == -1000  # advance remains
    checks_ok(client)
    # every list has a delete
    pay = ok(client.get('/api/payments'))[0]
    ok(client.delete(f"/api/payments/{pay['id']}"))
    assert next(c for c in ok(client.get('/api/customers')) if c['id'] == cu)['balance'] == 0
    checks_ok(client)


def test_preform_and_bottle_production_move_stock(client):
    items = setup_items(client)
    sup = ok(client.post('/api/suppliers', json={'name': 'S'}))['id']
    ok(client.post('/api/purchases', json={'date': '2026-08-01', 'supplier_id': sup, 'lines': [
        {'product_id': items['PET Resin'], 'qty': 500, 'rate': 300}, {'product_id': items['Crush'], 'qty': 100, 'rate': 180},
        {'product_id': items['Handle'], 'qty': 5000, 'rate': 4}, {'product_id': items['Cap 28mm'], 'qty': 5000, 'rate': 1.5}]}))
    pre = ok(client.post('/api/productions', json={'date': '2026-08-02', 'production_type': 'preform', 'product_id': items['28G Preform'], 'qty': 20000,
                                                   'inputs': [{'product_id': items['PET Resin'], 'qty': 480}, {'product_id': items['Crush'], 'qty': 80}]}))
    ok(client.post('/api/productions', json={'date': '2026-08-03', 'production_type': 'bottle', 'product_id': items['1500ML Bottle'], 'qty': 4000,
                                             'inputs': [{'product_id': items['28G Preform'], 'qty': 4000}, {'product_id': items['Handle'], 'qty': 4000}, {'product_id': items['Cap 28mm'], 'qty': 4000}]}))
    stock = {p['name']: p['stock'] for p in ok(client.get('/api/products'))}
    assert stock == {'PET Resin': 20, 'Crush': 20, 'Handle': 1000, 'Cap 28mm': 1000, '28G Preform': 16000, '1500ML Bottle': 4000}
    # cannot consume more than available
    r = client.post('/api/productions', json={'date': '2026-08-04', 'production_type': 'preform', 'product_id': items['28G Preform'], 'qty': 1, 'inputs': [{'product_id': items['PET Resin'], 'qty': 21}]})
    assert r.status_code == 400 and 'negative' in r.json()['detail']
    # preform production must use raw materials only
    r = client.post('/api/productions', json={'date': '2026-08-04', 'production_type': 'preform', 'product_id': items['28G Preform'], 'qty': 1, 'inputs': [{'product_id': items['28G Preform'], 'qty': 1}]})
    assert r.status_code == 400
    # editing production re-computes stock
    ok(client.put(f"/api/productions/{pre['id']}", json={'date': '2026-08-02', 'production_type': 'preform', 'product_id': items['28G Preform'], 'qty': 19000,
                                                          'inputs': [{'product_id': items['PET Resin'], 'qty': 470}, {'product_id': items['Crush'], 'qty': 80}]}))
    assert {p['name']: p['stock'] for p in ok(client.get('/api/products'))}['28G Preform'] == 15000
    # manual dispatch after a sale
    ok(client.post('/api/stock-adjustments', json={'date': '2026-08-05', 'product_id': items['1500ML Bottle'], 'direction': 'out', 'qty': 1500, 'reason': 'Dispatch'}))
    rep = ok(client.get('/api/reports/daily-stock?start=2026-08-03&end=2026-08-05'))
    row = next(r for r in rep['rows'] if r['product'] == '1500ML Bottle')
    assert row['produced'] == 4000 and row['stock_out'] == 1500 and row['closing'] == 2500
    pre_row = next(r for r in rep['rows'] if r['product'] == '28G Preform')
    assert pre_row['opening'] == 19000 and pre_row['used_in_production'] == 4000
    # investor share uses preform production kg
    inv = ok(client.post('/api/investors', json={'name': 'Investor A', 'share_per_kg': 10, 'service_charge_per_kg': 1}))['id']
    calc = ok(client.get(f'/api/investors/{inv}/calculate?period=2026-08'))
    assert calc['production_kg'] == 19000 * 28 / 1000 and calc['amount'] == round(calc['production_kg'] * 9, 2)
    checks_ok(client)


def test_inventory_valuation_is_qty_times_entered_rate(client):
    items = setup_items(client)
    ok(client.put(f"/api/products/{items['PET Resin']}", json={'name': 'PET Resin', 'category': 'raw', 'unit': 'kg', 'valuation_rate': 300, 'opening_qty': 100, 'opening_date': '2026-07-01'}))
    ok(client.put(f"/api/products/{items['28G Preform']}/rate", json={'valuation_rate': 12.5}))
    ok(client.put(f"/api/products/{items['28G Preform']}", json={'name': '28G Preform', 'category': 'preform', 'valuation_rate': 12.5, 'opening_qty': 1000, 'opening_date': '2026-07-01'}))
    v = ok(client.get('/api/reports/stock-valuation'))
    assert v['totals'] == {'raw': 30000, 'preform': 12500, 'bottle': 0} and v['total_value'] == 42500
    checks_ok(client)


def test_costing_sheets_are_manual_and_separate(client):
    """Client request v4.1: injection (preform) and blowing (bottle) sheets; item | expense | production | expense/production; total."""
    items = [{'name': 'Electricity', 'expense': 300000, 'production': 100000}, {'name': 'Packaging', 'expense': 50000, 'production': 50000},
             {'name': 'Rent', 'expense': 100000, 'production': 40000}, {'name': 'Labour', 'expense': 0, 'production': 0}]
    inj = ok(client.post('/api/recipes', json={'name': '28G preform Nov', 'cost_type': 'injection', 'items': items}))
    assert [i['per_unit'] for i in inj['items']] == [3.0, 1.0, 2.5, 0.0]
    assert inj['total_per_unit'] == 6.5 and inj['total_expense'] == 450000
    blow = ok(client.post('/api/recipes', json={'name': '1500ML Nov', 'cost_type': 'blowing', 'items': [{'name': 'Electricity', 'expense': 9000, 'production': 3000}]}))
    assert blow['total_per_unit'] == 3.0
    assert [r['name'] for r in ok(client.get('/api/recipes?cost_type=injection'))] == ['28G preform Nov']
    assert [r['name'] for r in ok(client.get('/api/recipes?cost_type=blowing'))] == ['1500ML Nov']
    # not linked to anything: expenses and production elsewhere do not change the sheet
    cat = L(client)['expense_categories'][0]['id']
    ok(client.post('/api/expenses', json={'date': '2026-11-02', 'category_id': cat, 'amount': 99999, 'account_id': cash(client)}))
    assert ok(client.get(f"/api/recipes/{inj['id']}"))['total_per_unit'] == 6.5
    # validation
    assert client.post('/api/recipes', json={'name': 'x', 'cost_type': 'injection', 'items': [{'name': 'Rent', 'expense': 10, 'production': 0}]}).status_code == 400
    assert client.post('/api/recipes', json={'name': 'x', 'cost_type': 'other', 'items': items}).status_code == 400
    upd = ok(client.put(f"/api/recipes/{inj['id']}", json={'name': '28G preform Nov', 'cost_type': 'injection', 'items': items[:1]}))
    assert upd['total_per_unit'] == 3.0
    ok(client.delete(f"/api/recipes/{inj['id']}"))
    assert ok(client.get('/api/recipes?cost_type=injection')) == []


def test_expense_categories_and_pl_impact(client):
    ok(client.post('/api/expense-categories', json={'name': 'Generator Fuel'}))
    cat = next(c for c in L(client)['expense_categories'] if c['name'] == 'Generator Fuel')
    ok(client.post('/api/expenses', json={'date': '2026-08-03', 'category_id': cat['id'], 'amount': 12000, 'account_id': cash(client)}))
    pl = ok(client.get('/api/reports/profit-loss?start=2026-08-01&end=2026-08-31'))
    assert any(e['name'] == 'Generator Fuel' and e['amount'] == 12000 for e in pl['expenses'])
    assert pl['net_profit'] == -12000
    s = ok(client.get('/api/expenses/summary?start=2026-08-01&end=2026-08-31'))
    assert s['by_category'][0]['category'] == 'Generator Fuel'
    checks_ok(client)


def test_partners_dated_ledger_and_monthly_profit(client):
    items = setup_items(client)
    p1 = ok(client.post('/api/partners', json={'name': 'Ali', 'share_percent': 60, 'join_date': '2026-01-01', 'initial_investment': 1000000, 'initial_account_id': bank(client)}))['id']
    p2 = ok(client.post('/api/partners', json={'name': 'Usman', 'share_percent': 40, 'join_date': '2026-01-01', 'initial_investment': 500000}))['id']
    assert client.post('/api/partners', json={'name': 'Too much', 'share_percent': 10}).status_code == 400
    cu = ok(client.post('/api/customers', json={'name': 'C'}))['id']
    ok(client.post('/api/sales', json={'date': '2026-08-05', 'customer_id': cu, 'lines': [{'product_id': items['1500ML Bottle'], 'pieces': 1000, 'rate': 100}]}))
    prev = ok(client.get('/api/partners-profit/preview?period=2026-08'))
    assert prev['net_profit'] == 100000 and [s['amount'] for s in prev['shares']] == [60000, 40000]
    ok(client.post('/api/partners-profit/distribute', json={'period': '2026-08', 'net_profit': prev['net_profit']}))
    assert client.post('/api/partners-profit/distribute', json={'period': '2026-08', 'net_profit': 1}).status_code == 409
    ok(client.post(f'/api/partners/{p1}/entries', json={'date': '2026-09-02', 'kind': 'drawing', 'amount': 20000, 'account_id': cash(client)}))
    led = ok(client.get(f'/api/partners/{p1}/ledger'))
    assert [r['balance'] for r in led['rows']] == [1000000, 1060000, 1040000]
    assert [m['month'] for m in led['monthly']] == ['2026-01', '2026-08', '2026-09']
    assert ok(client.get(f'/api/partners/{p2}/ledger'))['closing'] == 540000
    checks_ok(client)


def test_cash_book_transfers_and_journal_voucher(client):
    acc = ok(client.post('/api/accounts', json={'name': 'Meezan Bank', 'type': 'asset', 'kind': 'bank', 'opening_balance': 50000, 'opening_date': '2026-07-31'}))
    ok(client.post('/api/transfers', json={'date': '2026-08-01', 'from_account_id': acc['id'], 'to_account_id': cash(client), 'amount': 20000}))
    cb = ok(client.get(f"/api/cashbook?account_id={acc['id']}"))
    assert cb['closing'] == 30000
    loan = ok(client.post('/api/accounts', json={'name': 'Loan from Bank', 'type': 'liability'}))
    ok(client.post('/api/journals', json={'date': '2026-08-02', 'memo': 'Loan received', 'lines': [{'account_id': acc['id'], 'debit': 100000}, {'account_id': loan['id'], 'credit': 100000}]}))
    assert client.post('/api/journals', json={'date': '2026-08-02', 'lines': [{'account_id': acc['id'], 'debit': 1}, {'account_id': loan['id'], 'credit': 2}]}).status_code == 400
    bs = checks_ok(client)
    assert bs['cash_total'] == 150000


def test_month_lock_blocks_changes(client):
    items = setup_items(client)
    cu = ok(client.post('/api/customers', json={'name': 'C'}))['id']
    inv = ok(client.post('/api/sales', json={'date': '2026-07-05', 'customer_id': cu, 'lines': [{'product_id': items['1500ML Bottle'], 'pieces': 1, 'rate': 1}]}))
    ok(client.post('/api/period-locks', json={'period': '2026-07'}))
    assert client.delete(f"/api/sales/{inv['id']}").status_code == 409
    assert client.post('/api/sales', json={'date': '2026-07-06', 'customer_id': cu, 'lines': [{'product_id': items['1500ML Bottle'], 'pieces': 1, 'rate': 1}]}).status_code == 409
    ok(client.delete('/api/period-locks/2026-07'))
    ok(client.delete(f"/api/sales/{inv['id']}"))


def test_import_client_august_sales_report_and_undo(client):
    path = ROOT / 'client_reference_data' / 'aug sale.xlsx'
    with open(path, 'rb') as f:
        prev = ok(client.post('/api/import/preview', files={'file': ('aug sale.xlsx', f.read())}, data={'import_type': 'auto'}))
    assert prev['import_type'] == 'sales' and len(prev['records']) == 29
    assert round(prev['report_total'], 2) == 5298463.07
    missing = [i for i, r in enumerate(prev['records']) if not r['date']]
    assert len(missing) == 1
    r = client.post('/api/import/commit', json={'token': prev['token']})
    assert r.status_code == 400 and 'date' in r.json()['detail']
    res = ok(client.post('/api/import/commit', json={'token': prev['token'], 'corrections': {str(missing[0]): {'date': '2026-08-31'}}}))
    s = res['summary']
    assert s['invoices_imported'] == 29 and s['lines_imported'] == 55
    assert ok(client.get('/api/products'))  # products auto-created
    assert all(p['stock'] == 0 for p in ok(client.get('/api/products')))  # sales never move stock
    d = checks_ok(client)
    # customer balances reflect the printed report: prev balance + invoice - received
    ice = next(c for c in ok(client.get('/api/customers')) if c['name'] == 'ICE BERG')
    assert ice['opening_balance'] == 5600 and ice['balance'] == 4460
    # same file again is blocked
    with open(path, 'rb') as f:
        again = ok(client.post('/api/import/preview', files={'file': ('aug sale.xlsx', f.read())}, data={'import_type': 'auto'}))
    assert again['already_imported'] and client.post('/api/import/commit', json={'token': again['token'], 'corrections': {str(missing[0]): {'date': '2026-08-31'}}}).status_code == 409
    batch = ok(client.get('/api/import/batches'))[0]
    ok(client.post(f"/api/import/batches/{batch['id']}/undo"))
    assert ok(client.get('/api/sales')) == [] and ok(client.get('/api/payments')) == []
    assert not any(c['name'] == 'ICE BERG' for c in ok(client.get('/api/customers')))  # created by the import, so removed
    assert d['receivables'] > 0
    checks_ok(client)


def test_import_pdf_matches_excel(client):
    path = ROOT / 'client_reference_data' / 'sales of aug 2026.pdf'
    with open(path, 'rb') as f:
        prev = ok(client.post('/api/import/preview', files={'file': (path.name, f.read())}, data={'import_type': 'auto'}))
    assert len(prev['records']) == 29 and round(prev['report_total'], 2) == 5298463.07


def test_template_imports(client):
    import io
    from openpyxl import Workbook
    def wb_bytes(rows):
        wb = Workbook(); ws = wb.active
        for r in rows:
            ws.append(r)
        b = io.BytesIO(); wb.save(b); return b.getvalue()
    for kind in ('customers', 'suppliers', 'products', 'sales', 'purchases', 'expenses', 'receipts', 'payments'):
        assert client.get(f'/api/import/templates/{kind}').status_code == 200
    data = wb_bytes([['name', 'category', 'unit', 'opening_qty', 'valuation_rate', 'opening_date'], ['PET Resin', 'raw', 'kg', 100, 300, '2023-07-01'], ['500ML Bottle', 'bottle', 'pcs', 0, 0, '']])
    p = ok(client.post('/api/import/preview', files={'file': ('items.xlsx', data)}, data={'import_type': 'products'}))
    ok(client.post('/api/import/commit', json={'token': p['token']}))
    data = wb_bytes([['date', 'bill_no', 'supplier', 'product', 'quantity', 'rate', 'amount', 'paid', 'account'],
                     ['2023-07-02', 'B1', 'Supplier X', 'PET Resin', 200, 300, 60000, 10000, 'Bank'], ['2023-07-02', 'B1', 'Supplier X', 'Cap', 100, 2, '', '', '']])
    p = ok(client.post('/api/import/preview', files={'file': ('pur.xlsx', data)}, data={'import_type': 'purchases'}))
    assert len(p['records']) == 1 and len(p['records'][0]['items']) == 2
    ok(client.post('/api/import/commit', json={'token': p['token']}))
    data = wb_bytes([['date', 'supplier', 'amount', 'account'], ['2023-07-09', 'Supplier X', 5000, 'cash']])
    p = ok(client.post('/api/import/preview', files={'file': ('pay.xlsx', data)}, data={'import_type': 'payments'}))
    ok(client.post('/api/import/commit', json={'token': p['token']}))
    sx = next(s for s in ok(client.get('/api/suppliers')) if s['name'] == 'Supplier X')
    assert sx['balance'] == 60200 - 10000 - 5000
    assert next(p for p in ok(client.get('/api/products')) if p['name'] == 'PET Resin')['stock'] == 300
    checks_ok(client)


def test_exports_backup_and_restore(client):
    items = setup_items(client)
    r = ok(client.post('/api/export', json={'format': 'xlsx', 'title': 'Stock', 'sections': [{'columns': [{'key': 'name'}, {'key': 'v', 'type': 'money'}], 'rows': [{'name': 'a', 'v': 1}], 'totals': {'v': 1}}]}))
    assert client.get(r['url']).status_code == 200
    r = ok(client.post('/api/export', json={'format': 'pdf', 'title': 'Stock', 'sections': [{'columns': [{'key': 'name'}], 'rows': [{'name': 'a'}]}]}))
    assert client.get(r['url']).content[:4] == b'%PDF'
    cu = ok(client.post('/api/customers', json={'name': 'C'}))['id']
    inv = ok(client.post('/api/sales', json={'date': '2026-08-05', 'customer_id': cu, 'lines': [{'product_id': items['1500ML Bottle'], 'pieces': 10, 'rate': 1}]}))
    pdf = ok(client.post(f"/api/sales/{inv['id']}/pdf"))
    assert client.get(pdf['url']).content[:4] == b'%PDF'
    b = ok(client.post('/api/backups'))
    ok(client.delete(f"/api/sales/{inv['id']}"))
    assert ok(client.get('/api/sales')) == []
    ok(client.post('/api/backups/restore', json={'name': b['filename']}))
    assert len(ok(client.get('/api/sales'))) == 1


def test_data_survives_reopen(client):
    """Data committed through the API is on disk (a fresh connection sees it)."""
    import sqlite3
    from backend.db import DB_PATH
    ok(client.post('/api/customers', json={'name': 'Persisted'}))
    con = sqlite3.connect(DB_PATH)
    assert con.execute("SELECT COUNT(*) FROM customers WHERE name='Persisted'").fetchone()[0] == 1
    assert con.execute('PRAGMA journal_mode').fetchone()[0] == 'wal'
    con.close()
