"""Bring data across from the previous ChatGPT-built version (v3.x, file erp.db)."""
from __future__ import annotations

import sqlite3
import tempfile
from pathlib import Path

from fastapi import HTTPException

from .common import r2, r6, text
from .db import one, rows, scalar


def _q(c, sql, args=()):
    try:
        return [dict(r) for r in c.execute(sql, args).fetchall()]
    except sqlite3.Error:
        return []


def read_legacy(content: bytes) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / 'old.db'
        p.write_bytes(content)
        try:
            c = sqlite3.connect(p)
            c.row_factory = sqlite3.Row
            names = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        except sqlite3.Error:
            raise HTTPException(400, 'This file is not a readable database.')
        if 'sale_lines' in names:
            c.close()
            raise HTTPException(400, 'This is already a NewERP v4 database. Use Backup & Restore → Restore instead.')
        if not {'customers', 'products', 'sales', 'sale_items'}.issubset(names):
            c.close()
            raise HTTPException(400, 'This does not look like an old ERP (v3) database.')
        acc_code = {r['id']: r['code'] for r in _q(c, 'SELECT id, code FROM accounts')}
        data = {
            'customers': _q(c, 'SELECT * FROM customers'),
            'suppliers': _q(c, 'SELECT * FROM suppliers'),
            'products': _q(c, 'SELECT * FROM products'),
            'machines': _q(c, 'SELECT * FROM machines'),
            'sales': _q(c, 'SELECT * FROM sales ORDER BY id'),
            'sale_items': _q(c, 'SELECT * FROM sale_items'),
            'sale_adjustments': _q(c, 'SELECT * FROM sale_adjustments'),
            'purchases': _q(c, 'SELECT * FROM purchases ORDER BY id'),
            'purchase_items': _q(c, 'SELECT * FROM purchase_items'),
            'cash_txns': _q(c, 'SELECT * FROM cash_txns ORDER BY id'),
            'cust_alloc': _q(c, 'SELECT * FROM customer_cash_allocations'),
            'supp_alloc': _q(c, 'SELECT * FROM supplier_payment_allocations'),
            'expenses': _q(c, 'SELECT * FROM expenses'),
            'productions': _q(c, 'SELECT * FROM productions'),
            'production_inputs': _q(c, 'SELECT * FROM production_inputs'),
            'stock_adjustments': _q(c, 'SELECT * FROM stock_adjustments'),
            'stock_movements_opening': _q(c, "SELECT * FROM stock_movements WHERE movement_type IN ('opening','opening-import')"),
            'partners': _q(c, 'SELECT * FROM partners'),
            'partner_transactions': _q(c, 'SELECT * FROM partner_transactions'),
            'investors': _q(c, 'SELECT * FROM investors'),
            'investor_transactions': _q(c, 'SELECT * FROM investor_transactions'),
            'assets': _q(c, 'SELECT * FROM assets'),
            'payroll': _q(c, 'SELECT * FROM payroll'),
            'recipes': _q(c, 'SELECT * FROM recipes'),
            'recipe_items': _q(c, 'SELECT * FROM recipe_items'),
            'acc_code': acc_code,
        }
        c.close()
    counts = {k: len(v) for k, v in data.items() if isinstance(v, list)}
    records = [{'table': k, 'count': v} for k, v in counts.items() if v]
    warnings = []
    if not data['sales'] and not data['purchases'] and len(data['customers']) <= 18:
        warnings.append('The old database has no invoices — it only contains the starting customer/product names.')
    return {'type': 'legacy', 'format': 'Old ERP database (v3)', 'records': records, 'legacy': data, 'warnings': warnings,
            'line_count': sum(counts.values())}


def commit_legacy(c, bid: int, data: dict) -> dict:
    d = data['legacy']
    busy = scalar(c, 'SELECT (SELECT COUNT(*) FROM sales)+(SELECT COUNT(*) FROM purchases)+(SELECT COUNT(*) FROM payments)+(SELECT COUNT(*) FROM expenses)+(SELECT COUNT(*) FROM productions)')
    if busy:
        raise HTTPException(409, 'Old data can only be brought into a NEW, empty database (this one already has transactions). Restore an empty backup first.')
    acc_code = {int(k): v for k, v in d['acc_code'].items()}
    cash = scalar(c, "SELECT id FROM accounts WHERE code='1000'")
    bank = scalar(c, "SELECT id FROM accounts WHERE code='1010'")
    other_income = scalar(c, "SELECT id FROM accounts WHERE code='4100'")
    misc_exp = scalar(c, "SELECT id FROM accounts WHERE code='5290'") or scalar(c, "SELECT id FROM accounts WHERE type='expense' AND code NOT IN ('5000','5010') ORDER BY code")

    def money(acc_id):
        return bank if acc_code.get(acc_id) == '1010' else cash

    cmap, smap, pmap, mmap, sale_map, pur_map = {}, {}, {}, {}, {}, {}
    for r in d['customers']:
        ex = one(c, 'SELECT id FROM customers WHERE name=?', (text(r['name']),))
        cmap[r['id']] = ex['id'] if ex else c.execute('INSERT INTO customers(name,phone,address,batch_id) VALUES(?,?,?,?)', (text(r['name']), r.get('phone') or '', r.get('address') or '', bid)).lastrowid
    for r in d['suppliers']:
        ex = one(c, 'SELECT id FROM suppliers WHERE name=?', (text(r['name']),))
        smap[r['id']] = ex['id'] if ex else c.execute('INSERT INTO suppliers(name,phone,address,batch_id) VALUES(?,?,?,?)', (text(r['name']), r.get('phone') or '', r.get('address') or '', bid)).lastrowid
    opening_moves = {}
    for m in d['stock_movements_opening']:
        o = opening_moves.setdefault(m['product_id'], {'qty': 0.0, 'cost': 0.0, 'date': m['date']})
        o['qty'] += m['qty']
        o['cost'] = m['unit_cost'] or o['cost']
        o['date'] = min(o['date'], m['date'])
    for r in d['products']:
        cat = r.get('stock_category') or ('raw' if r.get('kind') == 'raw' else 'bottle')
        if cat not in ('raw', 'preform', 'bottle'):
            cat = 'bottle'
        o = opening_moves.get(r['id'], {})
        ex = one(c, 'SELECT id FROM products WHERE name=?', (text(r['name']),))
        if ex:
            pmap[r['id']] = ex['id']
            continue
        pmap[r['id']] = c.execute('INSERT INTO products(name,category,unit,valuation_rate,reorder_level,opening_qty,opening_date,batch_id) VALUES(?,?,?,?,?,?,?,?)',
                                  (text(r['name']), cat, r.get('unit') or 'pcs', o.get('cost') or r.get('opening_cost') or 0, r.get('reorder_level') or 0,
                                   r6(o.get('qty', 0)), o.get('date', '2000-01-01'), bid)).lastrowid
    for r in d['machines']:
        ex = one(c, 'SELECT id FROM machines WHERE name=?', (text(r['name']),))
        mmap[r['id']] = ex['id'] if ex else c.execute('INSERT INTO machines(name,code,notes) VALUES(?,?,?)', (text(r['name']), r.get('code') or '', r.get('notes') or '')).lastrowid

    items_by_sale, adj_by_sale = {}, {}
    for it in d['sale_items']:
        items_by_sale.setdefault(it['sale_id'], []).append(it)
    for a in d['sale_adjustments']:
        adj_by_sale.setdefault(a['sale_id'], []).append(a)
    n_sales = 0
    for s in d['sales']:
        cid = cmap.get(s['customer_id'])
        notes = str(s.get('notes') or '')
        is_opening = 'opening' in notes.lower() and not items_by_sale.get(s['id'])
        if is_opening:
            cur = one(c, 'SELECT opening_balance, opening_date FROM customers WHERE id=?', (cid,))
            od = min(cur['opening_date'], s['date']) if cur['opening_balance'] else s['date']
            c.execute('UPDATE customers SET opening_balance=opening_balance+?, opening_date=? WHERE id=?', (r2(s['total']), od, cid))
            sale_map[s['id']] = None
            continue
        kind = 'return' if s.get('return_of') else 'sale'
        inv = text(s.get('invoice_no')) or f"OLD-{s['id']}"
        while one(c, 'SELECT id FROM sales WHERE kind=? AND invoice_no=?', (kind, inv)):
            inv += 'A'
        total = abs(r2(s['total']))
        gst = abs(r2(s.get('gst_amount') or 0))
        sid = c.execute('INSERT INTO sales(date,invoice_no,customer_id,kind,sale_type,gst_rate,subtotal,gst_amount,total,notes,batch_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                        (s['date'], inv, cid, kind, s.get('sale_type') or 'unregistered', s.get('gst_rate') or 0, r2(total - gst), gst, total, notes, bid)).lastrowid
        sale_map[s['id']] = sid
        for it in items_by_sale.get(s['id'], []):
            c.execute('INSERT INTO sale_lines(sale_id,product_id,pieces,kg,rate,rate_per,amount) VALUES(?,?,?,?,?,?,?)',
                      (sid, pmap[it['product_id']], abs(r6(it['qty'])), abs(r6(it.get('kg') or 0)), r6(it['rate']), 'pcs', abs(r2(it['amount']))))
        for a in adj_by_sale.get(s['id'], []):
            if not r2(a['amount']):
                continue
            c.execute('INSERT INTO sale_charges(sale_id,description,amount) VALUES(?,?,?)', (sid, a['description'], r2(a['amount'])))
        ip = r2(s.get('initial_paid') or 0)
        if ip > 0:
            c.execute('INSERT INTO payments(date,direction,party_type,customer_id,account_id,amount,reference,description,sale_id,batch_id) VALUES(?,?,?,?,?,?,?,?,?,?)',
                      (s['date'], 'in' if kind == 'sale' else 'out', 'customer', cid, cash, ip, inv, 'Received with invoice', sid, bid))
        n_sales += 1

    items_by_pur = {}
    for it in d['purchase_items']:
        items_by_pur.setdefault(it['purchase_id'], []).append(it)
    n_pur = 0
    for p in d['purchases']:
        sid = smap.get(p['supplier_id'])
        notes = str(p.get('notes') or '')
        if 'opening' in notes.lower() and not items_by_pur.get(p['id']):
            cur = one(c, 'SELECT opening_balance, opening_date FROM suppliers WHERE id=?', (sid,))
            od = min(cur['opening_date'], p['date']) if cur['opening_balance'] else p['date']
            c.execute('UPDATE suppliers SET opening_balance=opening_balance+?, opening_date=? WHERE id=?', (r2(p['total']), od, sid))
            continue
        gst = r2(p.get('gst_amount') or 0)
        pid = c.execute('INSERT INTO purchases(date,bill_no,supplier_id,kind,purchase_type,gst_rate,subtotal,gst_amount,total,notes,batch_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                        (p['date'], text(p.get('invoice_no')) or f"OLD-{p['id']}", sid, 'purchase', p.get('purchase_type') or 'unregistered', p.get('gst_rate') or 0,
                         r2(p['total'] - gst), gst, r2(p['total']), notes, bid)).lastrowid
        pur_map[p['id']] = pid
        for it in items_by_pur.get(p['id'], []):
            if r6(it['qty']) <= 0:
                continue
            c.execute('INSERT INTO purchase_lines(purchase_id,product_id,qty,rate,amount) VALUES(?,?,?,?,?)', (pid, pmap[it['product_id']], r6(it['qty']), r6(it['rate']), r2(it['amount'])))
        ip = r2(p.get('initial_paid') or 0)
        if ip > 0:
            c.execute('INSERT INTO payments(date,direction,party_type,supplier_id,account_id,amount,reference,description,purchase_id,batch_id) VALUES(?,?,?,?,?,?,?,?,?,?)',
                      (p['date'], 'out', 'supplier', sid, cash, ip, text(p.get('invoice_no')), 'Paid with bill', pid, bid))
        n_pur += 1

    ca = {}
    for a in d['cust_alloc']:
        ca.setdefault(a['cash_txn_id'], []).append(a)
    sa = {}
    for a in d['supp_alloc']:
        sa.setdefault(a['cash_txn_id'], []).append(a)
    n_cash = 0
    for t in d['cash_txns']:
        if r2(t['amount']) <= 0:
            continue
        acc = money(t['account_id'])
        if ca.get(t['id']):
            by_c = {}
            for a in ca[t['id']]:
                by_c[a['customer_id']] = by_c.get(a['customer_id'], 0) + a['amount']
            for old_cid, amt in by_c.items():
                c.execute('INSERT INTO payments(date,direction,party_type,customer_id,account_id,amount,reference,description,batch_id) VALUES(?,?,?,?,?,?,?,?,?)',
                          (t['date'], 'in', 'customer', cmap[old_cid], acc, r2(amt), t.get('reference') or '', t.get('description') or '', bid))
        elif sa.get(t['id']):
            by_s = {}
            for a in sa[t['id']]:
                by_s[a['supplier_id']] = by_s.get(a['supplier_id'], 0) + a['amount']
            for old_sid, amt in by_s.items():
                c.execute('INSERT INTO payments(date,direction,party_type,supplier_id,account_id,amount,reference,description,batch_id) VALUES(?,?,?,?,?,?,?,?,?)',
                          (t['date'], 'out', 'supplier', smap[old_sid], acc, r2(amt), t.get('reference') or '', t.get('description') or '', bid))
        else:
            c.execute('INSERT INTO payments(date,direction,party_type,category_account_id,account_id,amount,reference,description,batch_id) VALUES(?,?,?,?,?,?,?,?,?)',
                      (t['date'], 'in' if t['direction'] == 'receipt' else 'out', 'other', other_income if t['direction'] == 'receipt' else misc_exp,
                       acc, r2(t['amount']), t.get('reference') or '', (t.get('category') or '') + ' ' + (t.get('description') or ''), bid))
        n_cash += 1

    n_exp = 0
    for e in d['expenses']:
        if r2(e['amount']) <= 0:
            continue
        name = text(e['category']) or 'Miscellaneous'
        cat = one(c, 'SELECT id FROM expense_categories WHERE name=?', (name,))
        if not cat:
            from .api_masters import _next_code
            acc_id = c.execute("INSERT INTO accounts(code,name,type) VALUES(?,?,'expense')", (_next_code(c, 'expense', ''), name)).lastrowid
            cat = {'id': c.execute('INSERT INTO expense_categories(name,account_id) VALUES(?,?)', (name, acc_id)).lastrowid}
        c.execute('INSERT INTO expenses(date,category_id,description,amount,account_id,notes,batch_id) VALUES(?,?,?,?,?,?,?)',
                  (e['date'], cat['id'], e.get('description') or '', r2(e['amount']), money(e['payment_account_id']), e.get('notes') or '', bid))
        n_exp += 1

    inputs = {}
    for i in d['production_inputs']:
        inputs.setdefault(i['production_id'], []).append(i)
    n_prod = 0
    prod_cat = {r['id']: r['category'] for r in rows(c, 'SELECT id, category FROM products')}
    for p in d['productions']:
        if r6(p['finished_qty']) <= 0:
            continue
        out = pmap.get(p['finished_product_id'])
        typ = 'preform' if prod_cat.get(out) == 'preform' else 'bottle'
        pid = c.execute('INSERT INTO productions(date,production_type,product_id,qty,waste_qty,machine_id,notes,batch_id) VALUES(?,?,?,?,?,?,?,?)',
                        (p['date'], typ, out, r6(p['finished_qty']), r6(p.get('waste_qty') or 0), mmap.get(p.get('machine_id')), p.get('notes') or '', bid)).lastrowid
        for i in inputs.get(p['id'], []):
            if r6(i['qty']) <= 0:
                continue
            c.execute('INSERT INTO production_inputs(production_id,product_id,qty) VALUES(?,?,?)', (pid, pmap[i['product_id']], r6(i['qty'])))
        n_prod += 1
    for a in d['stock_adjustments']:
        q = float(a['qty'] or 0)
        if abs(q) < 1e-9:
            continue
        c.execute('INSERT INTO stock_adjustments(date,product_id,direction,qty,reason,notes,batch_id) VALUES(?,?,?,?,?,?,?)',
                  (a['date'], pmap[a['product_id']], 'in' if q > 0 else 'out', abs(r6(q)), a.get('reason') or '', a.get('notes') or '', bid))

    for p in d['partners']:
        ex = one(c, 'SELECT id FROM partners WHERE name=?', (text(p['name']),))
        pid = ex['id'] if ex else c.execute('INSERT INTO partners(name,share_percent,join_date,notes) VALUES(?,?,?,?)', (text(p['name']), p.get('share_percent') or 0, p.get('investment_date') or '', p.get('notes') or '')).lastrowid
        if p.get('investment'):
            c.execute('INSERT INTO partner_entries(partner_id,date,kind,amount,notes) VALUES(?,?,?,?,?)', (pid, p.get('investment_date') or '2000-01-01', 'investment', r2(p['investment']), 'Initial investment'))
        for t in [t for t in d['partner_transactions'] if t['partner_id'] == p['id']]:
            if t['amount'] > 0:
                c.execute('INSERT INTO partner_entries(partner_id,date,kind,period,amount,notes) VALUES(?,?,?,?,?,?)', (pid, t['date'], t['kind'], t['date'][:7] if t['kind'] == 'profit' else '', r2(t['amount']), t.get('notes') or ''))
    for iv in d['investors']:
        ex = one(c, 'SELECT id FROM investors WHERE name=?', (text(iv['name']),))
        iid = ex['id'] if ex else c.execute('INSERT INTO investors(name,share_per_kg,notes) VALUES(?,?,?)', (text(iv['name']), iv.get('share_per_kg') or 0, iv.get('notes') or '')).lastrowid
        for t in [t for t in d['investor_transactions'] if t['investor_id'] == iv['id']]:
            if t['kind'] == 'monthly_share':
                sc = r2(t.get('service_charge') or 0)
                gross = r2(t['amount'] + sc)
                kg = r6(t.get('kg') or 0)
                c.execute('INSERT INTO investor_entries(investor_id,date,kind,period,production_kg,rate,gross,service_charges,amount,notes) VALUES(?,?,?,?,?,?,?,?,?,?)',
                          (iid, t['date'], 'share', t['date'][:7], kg, r6(gross / kg) if kg else 0, gross, sc, r2(t['amount']), t.get('notes') or ''))
            elif t['amount'] > 0:
                c.execute('INSERT INTO investor_entries(investor_id,date,kind,amount,account_id,notes) VALUES(?,?,?,?,?,?)',
                          (iid, t['date'], 'investment' if t['kind'] == 'investment' else 'payment', r2(t['amount']), cash, t.get('notes') or ''))
    for a in d['assets']:
        c.execute('INSERT INTO assets(name,asset_type,purchase_date,cost,current_value,funding,notes) VALUES(?,?,?,?,?,?,?)',
                  (a['name'], a.get('asset_type') or '', a.get('acquisition_date') or '2000-01-01', r2(a['value']), r2(a['value']), 'opening', a.get('notes') or ''))
    for p in d['payroll']:
        ex = one(c, 'SELECT id FROM employees WHERE name=?', (text(p['employee_name']),))
        eid = ex['id'] if ex else c.execute('INSERT INTO employees(name,role,monthly_salary) VALUES(?,?,?)', (text(p['employee_name']), p.get('role') or '', p.get('base_salary') or 0)).lastrowid
        net = r2(p['base_salary'] + (p.get('allowances') or 0) - (p.get('deductions') or 0))
        if net < 0:
            continue
        paid = max(0.0, min(net, r2(p.get('paid') or 0)))
        c.execute('INSERT INTO payroll(date,period,employee_id,basic,allowances,deductions,net,paid,account_id,notes) VALUES(?,?,?,?,?,?,?,?,?,?)',
                  (p['date'], p['date'][:7], eid, p['base_salary'], p.get('allowances') or 0, p.get('deductions') or 0, net, paid, cash if paid else None, p.get('notes') or ''))
    return {'customers': len(cmap), 'suppliers': len(smap), 'items': len(pmap), 'sales': n_sales, 'purchases': n_pur,
            'cash_entries': n_cash, 'expenses': n_exp, 'productions': n_prod, 'note': 'To undo this, restore the "before-import" backup.'}
