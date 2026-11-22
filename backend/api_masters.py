"""Customers, suppliers, stock items, machines, accounts, expense categories, settings."""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter
from pydantic import BaseModel

from . import books
from .common import audit, bad, exists, iso_date, r2, require_open, text
from .db import one, ro, rows, scalar, tx

router = APIRouter(prefix='/api')


# ---------------------------------------------------------------- customers / suppliers
class PartyIn(BaseModel):
    name: str
    phone: str = ''
    address: str = ''
    ntn: str = ''
    opening_balance: float = 0
    opening_date: str = ''
    notes: str = ''
    active: bool = True


def _party_payload(x: PartyIn, label: str):
    name = text(x.name)
    if not name:
        bad(f'{label} name is required.')
    od = iso_date(x.opening_date, 'Opening balance date', required=False) or '2000-01-01'
    return name, od


@router.get('/customers')
def customers_list(include_inactive: bool = True):
    with ro() as c:
        data = rows(c, 'SELECT * FROM customers' + ('' if include_inactive else ' WHERE active=1') + ' ORDER BY name')
        bal = books.customer_balances(c)
        stats = {r['customer_id']: r for r in rows(c, "SELECT customer_id, SUM(CASE kind WHEN 'sale' THEN total ELSE 0 END) sales, MAX(date) last_sale FROM sales GROUP BY customer_id")}
        rec = {r['customer_id']: r for r in rows(c, "SELECT customer_id, SUM(CASE direction WHEN 'in' THEN amount ELSE -amount END) received, MAX(date) last_receipt FROM payments WHERE party_type='customer' GROUP BY customer_id")}
    for r in data:
        r['balance'] = bal.get(r['id'], 0.0)
        r['total_sales'] = r2((stats.get(r['id']) or {}).get('sales'))
        r['last_sale'] = (stats.get(r['id']) or {}).get('last_sale') or ''
        r['total_received'] = r2((rec.get(r['id']) or {}).get('received'))
        r['last_receipt'] = (rec.get(r['id']) or {}).get('last_receipt') or ''
    return data


@router.post('/customers')
def customer_create(x: PartyIn):
    name, od = _party_payload(x, 'Customer')
    with tx() as c:
        if one(c, 'SELECT id FROM customers WHERE name=?', (name,)):
            bad(f'A customer named "{name}" already exists.', 409)
        if x.opening_balance:
            require_open(c, od)
        cid = c.execute('INSERT INTO customers(name,phone,address,ntn,opening_balance,opening_date,notes,active) VALUES(?,?,?,?,?,?,?,?)',
                        (name, text(x.phone), text(x.address), text(x.ntn), r2(x.opening_balance), od, x.notes or '', int(x.active))).lastrowid
        audit(c, 'create', 'customer', cid, name, x.model_dump())
    return {'id': cid}


@router.put('/customers/{cid}')
def customer_update(cid: int, x: PartyIn):
    name, od = _party_payload(x, 'Customer')
    with tx() as c:
        old = exists(c, 'customers', cid)
        if one(c, 'SELECT id FROM customers WHERE name=? AND id<>?', (name, cid)):
            bad(f'Another customer is already named "{name}".', 409)
        if r2(old['opening_balance']) != r2(x.opening_balance) or (old['opening_balance'] and old['opening_date'] != od):
            require_open(c, old['opening_date'])
            require_open(c, od)
        c.execute('UPDATE customers SET name=?,phone=?,address=?,ntn=?,opening_balance=?,opening_date=?,notes=?,active=? WHERE id=?',
                  (name, text(x.phone), text(x.address), text(x.ntn), r2(x.opening_balance), od, x.notes or '', int(x.active), cid))
        audit(c, 'update', 'customer', cid, name, {'before': old, 'after': x.model_dump()})
    return {'ok': True}


@router.delete('/customers/{cid}')
def customer_delete(cid: int):
    with tx() as c:
        old = exists(c, 'customers', cid)
        used = scalar(c, 'SELECT (SELECT COUNT(*) FROM sales WHERE customer_id=?)+(SELECT COUNT(*) FROM payments WHERE customer_id=?)+(SELECT COUNT(*) FROM stock_adjustments WHERE customer_id=?)', (cid, cid, cid))
        if used:
            bad(f'"{old["name"]}" has {used} invoice/payment entries, so it cannot be deleted. Mark it Inactive instead (Edit → Active: No) — the history stays safe.', 409)
        if old['opening_balance']:
            require_open(c, old['opening_date'])
        c.execute('DELETE FROM customers WHERE id=?', (cid,))
        audit(c, 'delete', 'customer', cid, old['name'], old)
    return {'ok': True}


@router.get('/customers/{cid}/ledger')
def customer_ledger(cid: int, start: str = '', end: str = ''):
    with ro() as c:
        exists(c, 'customers', cid)
        data = books.customer_ledger(c, cid, start or None, end or None)
        status = books.invoice_status(c, cid)
        sales = rows(c, 'SELECT id, date, invoice_no, total FROM sales WHERE customer_id=? AND kind=? ORDER BY date DESC, id DESC', (cid, 'sale'))
        for s in sales:
            s.update(status.get(s['id'], {}))
        data['invoices'] = sales
    return data


@router.get('/suppliers')
def suppliers_list(include_inactive: bool = True):
    with ro() as c:
        data = rows(c, 'SELECT * FROM suppliers' + ('' if include_inactive else ' WHERE active=1') + ' ORDER BY name')
        bal = books.supplier_balances(c)
        stats = {r['supplier_id']: r for r in rows(c, "SELECT supplier_id, SUM(CASE kind WHEN 'purchase' THEN total ELSE 0 END) purchases, MAX(date) last_purchase FROM purchases GROUP BY supplier_id")}
        pay = {r['supplier_id']: r for r in rows(c, "SELECT supplier_id, SUM(CASE direction WHEN 'out' THEN amount ELSE -amount END) paid, MAX(date) last_payment FROM payments WHERE party_type='supplier' GROUP BY supplier_id")}
    for r in data:
        r['balance'] = bal.get(r['id'], 0.0)
        r['total_purchases'] = r2((stats.get(r['id']) or {}).get('purchases'))
        r['last_purchase'] = (stats.get(r['id']) or {}).get('last_purchase') or ''
        r['total_paid'] = r2((pay.get(r['id']) or {}).get('paid'))
        r['last_payment'] = (pay.get(r['id']) or {}).get('last_payment') or ''
    return data


@router.post('/suppliers')
def supplier_create(x: PartyIn):
    name, od = _party_payload(x, 'Supplier')
    with tx() as c:
        if one(c, 'SELECT id FROM suppliers WHERE name=?', (name,)):
            bad(f'A supplier named "{name}" already exists.', 409)
        if x.opening_balance:
            require_open(c, od)
        sid = c.execute('INSERT INTO suppliers(name,phone,address,ntn,opening_balance,opening_date,notes,active) VALUES(?,?,?,?,?,?,?,?)',
                        (name, text(x.phone), text(x.address), text(x.ntn), r2(x.opening_balance), od, x.notes or '', int(x.active))).lastrowid
        audit(c, 'create', 'supplier', sid, name, x.model_dump())
    return {'id': sid}


@router.put('/suppliers/{sid}')
def supplier_update(sid: int, x: PartyIn):
    name, od = _party_payload(x, 'Supplier')
    with tx() as c:
        old = exists(c, 'suppliers', sid)
        if one(c, 'SELECT id FROM suppliers WHERE name=? AND id<>?', (name, sid)):
            bad(f'Another supplier is already named "{name}".', 409)
        if r2(old['opening_balance']) != r2(x.opening_balance) or (old['opening_balance'] and old['opening_date'] != od):
            require_open(c, old['opening_date'])
            require_open(c, od)
        c.execute('UPDATE suppliers SET name=?,phone=?,address=?,ntn=?,opening_balance=?,opening_date=?,notes=?,active=? WHERE id=?',
                  (name, text(x.phone), text(x.address), text(x.ntn), r2(x.opening_balance), od, x.notes or '', int(x.active), sid))
        audit(c, 'update', 'supplier', sid, name, {'before': old, 'after': x.model_dump()})
    return {'ok': True}


@router.delete('/suppliers/{sid}')
def supplier_delete(sid: int):
    with tx() as c:
        old = exists(c, 'suppliers', sid)
        used = scalar(c, 'SELECT (SELECT COUNT(*) FROM purchases WHERE supplier_id=?)+(SELECT COUNT(*) FROM payments WHERE supplier_id=?)', (sid, sid))
        if used:
            bad(f'"{old["name"]}" has {used} bill/payment entries, so it cannot be deleted. Mark it Inactive instead — the history stays safe.', 409)
        if old['opening_balance']:
            require_open(c, old['opening_date'])
        c.execute('DELETE FROM suppliers WHERE id=?', (sid,))
        audit(c, 'delete', 'supplier', sid, old['name'], old)
    return {'ok': True}


@router.get('/suppliers/{sid}/ledger')
def supplier_ledger(sid: int, start: str = '', end: str = ''):
    with ro() as c:
        exists(c, 'suppliers', sid)
        data = books.supplier_ledger(c, sid, start or None, end or None)
        status = books.bill_status(c, sid)
        bills = rows(c, 'SELECT id, date, bill_no, total FROM purchases WHERE supplier_id=? AND kind=? ORDER BY date DESC, id DESC', (sid, 'purchase'))
        for s in bills:
            s.update(status.get(s['id'], {}))
        data['bills'] = bills
    return data


# ---------------------------------------------------------------- stock items
class ProductIn(BaseModel):
    name: str
    category: str
    unit: str = 'pcs'
    weight_grams: float = 0
    valuation_rate: float = 0
    sale_rate: float = 0
    reorder_level: float = 0
    opening_qty: float = 0
    opening_date: str = ''
    notes: str = ''
    active: bool = True


def _product_payload(x: ProductIn):
    name = text(x.name)
    if not name:
        bad('Item name is required.')
    if x.category not in ('raw', 'preform', 'bottle'):
        bad('Category must be Raw Material, Preform or Bottle.')
    for label, v in (('Weight', x.weight_grams), ('Valuation rate', x.valuation_rate), ('Sale rate', x.sale_rate), ('Reorder level', x.reorder_level), ('Opening stock', x.opening_qty)):
        if v < 0:
            bad(f'{label} cannot be negative.')
    od = iso_date(x.opening_date, 'Opening stock date', required=False) or '2000-01-01'
    return name, od


@router.get('/products')
def products_list(category: str = '', include_inactive: bool = True):
    with ro() as c:
        sql = 'SELECT * FROM products WHERE 1=1'
        args = []
        if category:
            sql += ' AND category=?'
            args.append(category)
        if not include_inactive:
            sql += ' AND active=1'
        data = rows(c, sql + ' ORDER BY category, name', args)
        qty = books.stock_qty(c)
        last_rate = {r['product_id']: r['rate'] for r in rows(c, '''SELECT l.product_id, l.rate FROM purchase_lines l JOIN purchases p ON p.id=l.purchase_id
             WHERE p.kind='purchase' AND l.id IN (SELECT MAX(l2.id) FROM purchase_lines l2 JOIN purchases p2 ON p2.id=l2.purchase_id WHERE p2.kind='purchase' GROUP BY l2.product_id)''')}
    for r in data:
        r['stock'] = qty.get(r['id'], 0.0)
        r['value'] = r2(r['stock'] * r['valuation_rate'])
        r['last_purchase_rate'] = last_rate.get(r['id'])
        r['low'] = bool(r['reorder_level'] and r['stock'] <= r['reorder_level'])
    return data


@router.post('/products')
def product_create(x: ProductIn):
    name, od = _product_payload(x)
    with tx() as c:
        if one(c, 'SELECT id FROM products WHERE name=?', (name,)):
            bad(f'A stock item named "{name}" already exists.', 409)
        if x.opening_qty:
            require_open(c, od)
        pid = c.execute('INSERT INTO products(name,category,unit,weight_grams,valuation_rate,sale_rate,reorder_level,opening_qty,opening_date,notes,active) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                        (name, x.category, text(x.unit) or 'pcs', x.weight_grams, x.valuation_rate, x.sale_rate, x.reorder_level, x.opening_qty, od, x.notes or '', int(x.active))).lastrowid
        audit(c, 'create', 'product', pid, name, x.model_dump())
    return {'id': pid}


@router.put('/products/{pid}')
def product_update(pid: int, x: ProductIn):
    name, od = _product_payload(x)
    with tx() as c:
        old = exists(c, 'products', pid)
        if one(c, 'SELECT id FROM products WHERE name=? AND id<>?', (name, pid)):
            bad(f'Another stock item is already named "{name}".', 409)
        if r2(old['opening_qty']) != r2(x.opening_qty) or (old['opening_qty'] and old['opening_date'] != od):
            require_open(c, old['opening_date'])
            require_open(c, od)
        c.execute('UPDATE products SET name=?,category=?,unit=?,weight_grams=?,valuation_rate=?,sale_rate=?,reorder_level=?,opening_qty=?,opening_date=?,notes=?,active=? WHERE id=?',
                  (name, x.category, text(x.unit) or 'pcs', x.weight_grams, x.valuation_rate, x.sale_rate, x.reorder_level, x.opening_qty, od, x.notes or '', int(x.active), pid))
        if x.opening_qty != old['opening_qty'] or (od != old['opening_date'] and old['opening_qty']):
            _assert_not_negative(c, [pid])
        audit(c, 'update', 'product', pid, name, {'before': old, 'after': x.model_dump()})
    return {'ok': True}


class RateIn(BaseModel):
    valuation_rate: float


@router.put('/products/{pid}/rate')
def product_rate(pid: int, x: RateIn):
    if x.valuation_rate < 0:
        bad('Rate cannot be negative.')
    with tx() as c:
        old = exists(c, 'products', pid)
        c.execute('UPDATE products SET valuation_rate=? WHERE id=?', (x.valuation_rate, pid))
        audit(c, 'update', 'product-rate', pid, f"{old['name']}: {old['valuation_rate']} → {x.valuation_rate}")
    return {'ok': True}


@router.delete('/products/{pid}')
def product_delete(pid: int):
    with tx() as c:
        old = exists(c, 'products', pid)
        used = scalar(c, '''SELECT (SELECT COUNT(*) FROM sale_lines WHERE product_id=?)+(SELECT COUNT(*) FROM purchase_lines WHERE product_id=?)
            +(SELECT COUNT(*) FROM productions WHERE product_id=?)+(SELECT COUNT(*) FROM production_inputs WHERE product_id=?)
            +(SELECT COUNT(*) FROM stock_adjustments WHERE product_id=?)''', (pid,) * 5)
        if used:
            bad(f'"{old["name"]}" is used in {used} transactions, so it cannot be deleted. Mark it Inactive instead — it will be hidden from new entries.', 409)
        c.execute('UPDATE recipes SET product_id=NULL WHERE product_id=?', (pid,))
        c.execute('UPDATE recipe_materials SET product_id=NULL, name=? WHERE product_id=?', (old['name'], pid))
        c.execute('DELETE FROM products WHERE id=?', (pid,))
        audit(c, 'delete', 'product', pid, old['name'], old)
    return {'ok': True}


@router.get('/products/{pid}/card')
def product_card(pid: int, start: str = '', end: str = ''):
    """Stock card: every movement of one item with running balance."""
    with ro() as c:
        p = exists(c, 'products', pid)
        opening = 0.0
        if start:
            opening = float(scalar(c, 'SELECT COALESCE(SUM(qty),0) FROM stock_moves WHERE product_id=? AND date<?', (pid, start)))
        sql = 'SELECT * FROM stock_moves WHERE product_id=?'
        args = [pid]
        if start:
            sql += ' AND date>=?'
            args.append(start)
        if end:
            sql += ' AND date<=?'
            args.append(end)
        data = rows(c, sql + " ORDER BY date, CASE source WHEN 'opening' THEN 0 WHEN 'purchase' THEN 1 WHEN 'stock_in' THEN 2 WHEN 'production_out' THEN 3 ELSE 4 END, source_id", args)
        bal = opening
        for r in data:
            bal = round(bal + r['qty'], 6)
            r['in'] = r['qty'] if r['qty'] > 0 else 0
            r['out'] = -r['qty'] if r['qty'] < 0 else 0
            r['balance'] = bal
    return {'product': p, 'opening': round(opening, 6), 'rows': data, 'closing': round(bal, 6)}


def _assert_not_negative(c, product_ids, label='This change'):
    """Stock may never fall below zero at any date after the change."""
    for pid in set(product_ids):
        running = 0.0
        for r in rows(c, 'SELECT date, SUM(qty) q FROM stock_moves WHERE product_id=? GROUP BY date ORDER BY date', (pid,)):
            running += r['q']
            if running < -1e-6:
                name = scalar(c, 'SELECT name FROM products WHERE id=?', (pid,), '')
                bad(f'{label} would make the stock of "{name}" negative ({running:,.3f}) on {r["date"]}. Check the quantities or record the purchase/production first.')


assert_not_negative = _assert_not_negative


# ---------------------------------------------------------------- machines
class MachineIn(BaseModel):
    name: str
    code: str = ''
    machine_type: str = ''
    notes: str = ''
    active: bool = True


@router.get('/machines')
def machines_list():
    with ro() as c:
        data = rows(c, 'SELECT * FROM machines ORDER BY name')
        stats = {r['machine_id']: r for r in rows(c, 'SELECT machine_id, COUNT(*) n, SUM(qty) q, MAX(date) last FROM productions WHERE machine_id IS NOT NULL GROUP BY machine_id')}
    for r in data:
        s = stats.get(r['id']) or {}
        r['production_count'] = s.get('n', 0)
        r['last_used'] = s.get('last') or ''
    return data


@router.post('/machines')
def machine_create(x: MachineIn):
    name = text(x.name)
    if not name:
        bad('Machine name is required.')
    with tx() as c:
        if one(c, 'SELECT id FROM machines WHERE name=?', (name,)):
            bad('A machine with this name already exists.', 409)
        mid = c.execute('INSERT INTO machines(name,code,machine_type,notes,active) VALUES(?,?,?,?,?)', (name, text(x.code), text(x.machine_type), x.notes, int(x.active))).lastrowid
        audit(c, 'create', 'machine', mid, name)
    return {'id': mid}


@router.put('/machines/{mid}')
def machine_update(mid: int, x: MachineIn):
    name = text(x.name)
    if not name:
        bad('Machine name is required.')
    with tx() as c:
        exists(c, 'machines', mid)
        if one(c, 'SELECT id FROM machines WHERE name=? AND id<>?', (name, mid)):
            bad('Another machine already has this name.', 409)
        c.execute('UPDATE machines SET name=?,code=?,machine_type=?,notes=?,active=? WHERE id=?', (name, text(x.code), text(x.machine_type), x.notes, int(x.active), mid))
        audit(c, 'update', 'machine', mid, name)
    return {'ok': True}


@router.delete('/machines/{mid}')
def machine_delete(mid: int):
    with tx() as c:
        old = exists(c, 'machines', mid)
        if scalar(c, 'SELECT COUNT(*) FROM productions WHERE machine_id=?', (mid,)):
            bad('This machine appears in production records. Mark it Inactive instead of deleting.', 409)
        c.execute('DELETE FROM machines WHERE id=?', (mid,))
        audit(c, 'delete', 'machine', mid, old['name'])
    return {'ok': True}


# ---------------------------------------------------------------- chart of accounts
class AccountIn(BaseModel):
    code: str = ''
    name: str
    type: str
    kind: str = ''
    opening_balance: float = 0
    opening_date: str = ''
    notes: str = ''
    active: bool = True


@router.get('/accounts')
def accounts_list():
    with ro() as c:
        data = rows(c, 'SELECT * FROM accounts ORDER BY code')
        mv = books.account_movements(c)
    for a in data:
        m = mv.get(a['id'], {'debit': 0, 'credit': 0})
        a['balance'] = r2(m['debit'] - m['credit'])
    return data


@router.get('/money-accounts')
def money_accounts():
    with ro() as c:
        return books.money_balances(c)


def _next_code(c, typ, kind):
    base = {'asset': 1000, 'liability': 2000, 'equity': 3000, 'income': 4000, 'expense': 5000}[typ]
    if kind == 'bank':
        start, stop = 1011, 1099
    elif kind == 'cash':
        start, stop = 1001, 1009
    elif typ == 'expense':
        start, stop = 5300, 5999
    else:
        start, stop = base + 500, base + 999
    used = {r['code'] for r in rows(c, 'SELECT code FROM accounts')}
    for n in range(start, stop + 1):
        if str(n) not in used:
            return str(n)
    bad('No free account code available in this range; enter a code manually.')


@router.post('/accounts')
def account_create(x: AccountIn):
    name = text(x.name)
    if not name:
        bad('Account name is required.')
    if x.type not in ('asset', 'liability', 'equity', 'income', 'expense'):
        bad('Choose a valid account type.')
    if x.kind not in ('', 'cash', 'bank'):
        bad('Invalid account kind.')
    if x.kind and x.type != 'asset':
        bad('Cash and bank accounts must be asset accounts.')
    od = iso_date(x.opening_date, 'Opening date', required=False) or '2000-01-01'
    with tx() as c:
        code = text(x.code) or _next_code(c, x.type, x.kind)
        if code in ('1100', '2000'):
            bad('This code is reserved for customer / supplier balances.')
        if one(c, 'SELECT id FROM accounts WHERE code=?', (code,)):
            bad(f'Account code {code} is already used.', 409)
        if x.opening_balance:
            require_open(c, od)
        aid = c.execute('INSERT INTO accounts(code,name,type,kind,opening_balance,opening_date,notes,active) VALUES(?,?,?,?,?,?,?,?)',
                        (code, name, x.type, x.kind, r2(x.opening_balance), od, x.notes, int(x.active))).lastrowid
        audit(c, 'create', 'account', aid, f'{code} {name}')
    return {'id': aid, 'code': code}


@router.put('/accounts/{aid}')
def account_update(aid: int, x: AccountIn):
    name = text(x.name)
    if not name:
        bad('Account name is required.')
    od = iso_date(x.opening_date, 'Opening date', required=False) or '2000-01-01'
    with tx() as c:
        old = exists(c, 'accounts', aid)
        typ = old['type'] if old['is_system'] else x.type
        kind = old['kind'] if old['is_system'] else x.kind
        if typ not in ('asset', 'liability', 'equity', 'income', 'expense'):
            bad('Choose a valid account type.')
        if kind and typ != 'asset':
            bad('Cash and bank accounts must be asset accounts.')
        if old['code'] in ('1100', '2000') and r2(x.opening_balance):
            bad('Receivables / payables opening balances are entered on each customer or supplier, so their ledgers stay correct.')
        if r2(old['opening_balance']) != r2(x.opening_balance) or old['opening_date'] != od:
            require_open(c, old['opening_date'])
            require_open(c, od)
        c.execute('UPDATE accounts SET name=?,type=?,kind=?,opening_balance=?,opening_date=?,notes=?,active=? WHERE id=?',
                  (name, typ, kind, r2(x.opening_balance), od, x.notes, int(x.active) if not old['is_system'] else 1, aid))
        audit(c, 'update', 'account', aid, f"{old['code']} {name}", {'before': old, 'after': x.model_dump()})
    return {'ok': True}


@router.delete('/accounts/{aid}')
def account_delete(aid: int):
    with tx() as c:
        old = exists(c, 'accounts', aid)
        if old['is_system']:
            bad('System accounts cannot be deleted.', 409)
        if scalar(c, 'SELECT COUNT(*) FROM gl WHERE account_id=?', (aid,)) or scalar(c, 'SELECT COUNT(*) FROM expense_categories WHERE account_id=?', (aid,)):
            bad('This account has entries (or is linked to an expense category). Mark it Inactive instead.', 409)
        c.execute('DELETE FROM accounts WHERE id=?', (aid,))
        audit(c, 'delete', 'account', aid, f"{old['code']} {old['name']}")
    return {'ok': True}


# ---------------------------------------------------------------- expense categories
class CategoryIn(BaseModel):
    name: str
    active: bool = True


@router.get('/expense-categories')
def categories_list():
    with ro() as c:
        return rows(c, '''SELECT ec.*, a.code account_code,
                 (SELECT COUNT(*) FROM expenses e WHERE e.category_id=ec.id) entries,
                 (SELECT COALESCE(SUM(amount),0) FROM expenses e WHERE e.category_id=ec.id) total
                 FROM expense_categories ec JOIN accounts a ON a.id=ec.account_id ORDER BY ec.name''')


@router.post('/expense-categories')
def category_create(x: CategoryIn):
    name = text(x.name)
    if not name:
        bad('Category name is required.')
    with tx() as c:
        if one(c, 'SELECT id FROM expense_categories WHERE name=?', (name,)):
            bad('This expense category already exists.', 409)
        acc = one(c, "SELECT id FROM accounts WHERE name=? AND type='expense'", (name,))
        if acc:
            acc_id = acc['id']
        else:
            code = _next_code(c, 'expense', '')
            acc_id = c.execute("INSERT INTO accounts(code,name,type) VALUES(?,?,'expense')", (code, name)).lastrowid
        cid = c.execute('INSERT INTO expense_categories(name,account_id,active) VALUES(?,?,?)', (name, acc_id, int(x.active))).lastrowid
        audit(c, 'create', 'expense-category', cid, name)
    return {'id': cid}


@router.put('/expense-categories/{cid}')
def category_update(cid: int, x: CategoryIn):
    name = text(x.name)
    if not name:
        bad('Category name is required.')
    with tx() as c:
        old = exists(c, 'expense_categories', cid)
        if one(c, 'SELECT id FROM expense_categories WHERE name=? AND id<>?', (name, cid)):
            bad('Another category already has this name.', 409)
        c.execute('UPDATE expense_categories SET name=?, active=? WHERE id=?', (name, int(x.active), cid))
        c.execute('UPDATE accounts SET name=? WHERE id=? AND is_system=0', (name, old['account_id']))
        audit(c, 'update', 'expense-category', cid, f"{old['name']} → {name}")
    return {'ok': True}


@router.delete('/expense-categories/{cid}')
def category_delete(cid: int):
    with tx() as c:
        old = exists(c, 'expense_categories', cid)
        if scalar(c, 'SELECT COUNT(*) FROM expenses WHERE category_id=?', (cid,)):
            bad('This category has expenses recorded. Mark it Inactive instead of deleting.', 409)
        c.execute('DELETE FROM expense_categories WHERE id=?', (cid,))
        if not scalar(c, 'SELECT COUNT(*) FROM gl WHERE account_id=?', (old['account_id'],)):
            c.execute('DELETE FROM accounts WHERE id=? AND is_system=0', (old['account_id'],))
        audit(c, 'delete', 'expense-category', cid, old['name'])
    return {'ok': True}


# ---------------------------------------------------------------- settings
@router.get('/settings')
def settings_get():
    with ro() as c:
        return {r['key']: r['value'] for r in rows(c, 'SELECT * FROM settings')}


@router.put('/settings')
def settings_put(data: dict):
    allowed = {'company_name', 'company_address', 'company_phone', 'company_ntn', 'currency', 'default_gst_rate', 'invoice_prefix', 'invoice_footer', 'income_tax_rate'}
    for k in ('default_gst_rate', 'income_tax_rate'):
        if k in data and data[k] not in (None, ''):
            try:
                v = float(str(data[k]).replace('%', '').strip())
            except ValueError:
                v = -1
            if not 0 <= v <= 100:
                bad('Tax rates must be a number between 0 and 100.')
    with tx() as c:
        for k, v in data.items():
            if k in allowed:
                c.execute('INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value', (k, str(v if v is not None else '')))
        audit(c, 'update', 'settings', None, 'Company settings', data)
    return settings_get()


@router.get('/lookups')
def lookups():
    """Everything the entry forms need for their dropdowns, in one request."""
    with ro() as c:
        return {
            'customers': rows(c, 'SELECT id, name, active FROM customers ORDER BY name'),
            'suppliers': rows(c, 'SELECT id, name, active FROM suppliers ORDER BY name'),
            'products': rows(c, 'SELECT id, name, category, unit, weight_grams, valuation_rate, sale_rate, active FROM products ORDER BY category, name'),
            'machines': rows(c, 'SELECT id, name, active FROM machines ORDER BY name'),
            'money_accounts': rows(c, "SELECT id, code, name, kind, active FROM accounts WHERE kind IN ('cash','bank') ORDER BY code"),
            'income_accounts': rows(c, "SELECT id, code, name FROM accounts WHERE type='income' AND code NOT IN ('4000','4010') AND active=1 ORDER BY code"),
            'expense_accounts': rows(c, "SELECT id, code, name FROM accounts WHERE type='expense' AND code NOT IN ('5000','5010') AND active=1 ORDER BY code"),
            'accounts': rows(c, 'SELECT id, code, name, type, kind, active FROM accounts ORDER BY code'),
            'expense_categories': rows(c, 'SELECT id, name, active FROM expense_categories ORDER BY name'),
            'employees': rows(c, 'SELECT id, name, role, monthly_salary, active FROM employees ORDER BY name'),
            'partners': rows(c, 'SELECT id, name, share_percent, active FROM partners ORDER BY name'),
            'investors': rows(c, 'SELECT id, name, share_per_kg, service_charge_per_kg, active FROM investors ORDER BY name'),
            'settings': {r['key']: r['value'] for r in rows(c, 'SELECT * FROM settings')},
            'today': date.today().isoformat(),
        }
