"""Sales invoices, sales returns, purchase bills and purchase returns."""
from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, Field

from . import books
from .api_masters import assert_not_negative
from .common import audit, bad, exists, iso_date, money_account, next_number, r2, r6, require_open, text
from .db import one, ro, rows, scalar, tx

router = APIRouter(prefix='/api')


class SaleLineIn(BaseModel):
    product_id: int
    pieces: float = 0
    kg: float = 0
    rate: float = 0
    rate_per: str = 'pcs'


class ChargeIn(BaseModel):
    description: str = ''
    amount: float = 0


class PaidNowIn(BaseModel):
    amount: float = 0
    account_id: int | None = None
    reference: str = ''


class SaleIn(BaseModel):
    date: str
    invoice_no: str = ''
    customer_id: int
    kind: str = 'sale'
    sale_type: str = 'unregistered'
    gst_rate: float = Field(default=0, ge=0, le=100)
    lines: list[SaleLineIn] = []
    charges: list[ChargeIn] = []
    paid_now: PaidNowIn | None = None
    notes: str = ''
    dispatch: bool = False


def _sale_values(c, x: SaleIn):
    d = iso_date(x.date, 'Invoice date')
    if x.kind not in ('sale', 'return'):
        bad('Invalid invoice kind.')
    if x.sale_type not in ('registered', 'unregistered'):
        bad('Choose Registered or Unregistered.')
    cust = one(c, 'SELECT * FROM customers WHERE id=?', (x.customer_id,))
    if not cust:
        bad('Choose a customer.')
    lines = []
    for n, ln in enumerate(x.lines, 1):
        p = one(c, 'SELECT * FROM products WHERE id=?', (ln.product_id,))
        if not p:
            bad(f'Line {n}: choose a product.')
        if ln.rate_per not in ('pcs', 'kg'):
            bad(f'Line {n}: rate must be per piece or per kg.')
        pieces, kg, rate = r6(ln.pieces), r6(ln.kg), r6(ln.rate)
        if pieces < 0 or kg < 0 or rate < 0:
            bad(f'Line {n}: quantities and rate cannot be negative.')
        if not kg and pieces and p['weight_grams']:
            kg = r6(pieces * p['weight_grams'] / 1000)
        if p['unit'] == 'kg' and not kg and pieces:
            kg = pieces
        basis = kg if ln.rate_per == 'kg' else pieces
        if basis <= 0:
            bad(f'Line {n} ({p["name"]}): enter the {"kg" if ln.rate_per == "kg" else "quantity (pieces)"}.')
        lines.append({'product_id': p['id'], 'pieces': pieces, 'kg': kg, 'rate': rate, 'rate_per': ln.rate_per, 'amount': r2(basis * rate)})
    if not lines:
        bad('Add at least one product line.')
    charges = [{'description': text(ch.description) or 'Other charges', 'amount': r2(ch.amount)} for ch in x.charges if r2(ch.amount)]
    subtotal = r2(sum(l['amount'] for l in lines) + sum(ch['amount'] for ch in charges))
    if subtotal < 0:
        bad('Invoice total cannot be negative.')
    gst_rate = x.gst_rate if x.sale_type == 'registered' else 0.0
    gst = r2(subtotal * gst_rate / 100)
    total = r2(subtotal + gst)
    paid = x.paid_now if x.paid_now and r2(x.paid_now.amount) > 0 else None
    if paid:
        if r2(paid.amount) > total + 0.005:
            bad('Amount received now cannot be more than the invoice total. Record extra money as an advance receipt in Cash & Bank.')
        money_account(c, paid.account_id)
    return d, cust, lines, charges, subtotal, gst_rate, gst, total, paid


def _write_sale(c, sid, x, d, cust, lines, charges, paid):
    c.execute('DELETE FROM sale_lines WHERE sale_id=?', (sid,))
    c.execute('DELETE FROM sale_charges WHERE sale_id=?', (sid,))
    c.execute('DELETE FROM payments WHERE sale_id=?', (sid,))
    for l in lines:
        c.execute('INSERT INTO sale_lines(sale_id,product_id,pieces,kg,rate,rate_per,amount) VALUES(?,?,?,?,?,?,?)',
                  (sid, l['product_id'], l['pieces'], l['kg'], l['rate'], l['rate_per'], l['amount']))
    for ch in charges:
        c.execute('INSERT INTO sale_charges(sale_id,description,amount) VALUES(?,?,?)', (sid, ch['description'], ch['amount']))
    if paid:
        inv = scalar(c, 'SELECT invoice_no FROM sales WHERE id=?', (sid,), '')
        is_sale = x.kind == 'sale'
        c.execute('INSERT INTO payments(date,direction,party_type,customer_id,account_id,amount,reference,description,sale_id) VALUES(?,?,?,?,?,?,?,?,?)',
                  (d, 'in' if is_sale else 'out', 'customer', cust['id'], paid.account_id, r2(paid.amount), text(paid.reference) or inv,
                   ('Received with invoice ' if is_sale else 'Refund with return ') + inv, sid))


def _sale_dict(c, sid):
    s = one(c, 'SELECT s.*, cu.name customer, cu.phone customer_phone, cu.address customer_address, cu.ntn customer_ntn FROM sales s JOIN customers cu ON cu.id=s.customer_id WHERE s.id=?', (sid,))
    if not s:
        bad('Invoice not found.', 404)
    s['lines'] = rows(c, 'SELECT l.*, p.name product, p.unit, p.category FROM sale_lines l JOIN products p ON p.id=l.product_id WHERE l.sale_id=? ORDER BY l.id', (sid,))
    s['charges'] = rows(c, 'SELECT * FROM sale_charges WHERE sale_id=? ORDER BY id', (sid,))
    pn = one(c, 'SELECT id, amount, account_id, reference FROM payments WHERE sale_id=?', (sid,))
    s['paid_now'] = pn
    if s['kind'] == 'sale':
        s.update(books.invoice_status(c, s['customer_id']).get(sid, {}))
    s['customer_balance'] = books.customer_balances(c).get(s['customer_id'], 0)
    s['customer_balance_on_date'] = books.customer_balances(c, s['date']).get(s['customer_id'], 0)
    return s


@router.get('/sales')
def sales_list(start: str = '', end: str = '', customer_id: int | None = None, kind: str = '', q: str = ''):
    with ro() as c:
        sql = '''SELECT s.id, s.date, s.invoice_no, s.kind, s.sale_type, s.subtotal, s.gst_amount, s.total, s.notes, s.customer_id, cu.name customer,
                 (SELECT GROUP_CONCAT(p.name || ' × ' || CASE l.rate_per WHEN 'kg' THEN printf('%g kg', l.kg) ELSE printf('%g', l.pieces) END, ', ')
                  FROM sale_lines l JOIN products p ON p.id=l.product_id WHERE l.sale_id=s.id) items,
                 (SELECT COALESCE(SUM(l.pieces),0) FROM sale_lines l WHERE l.sale_id=s.id) pieces,
                 (SELECT COALESCE(SUM(l.kg),0) FROM sale_lines l WHERE l.sale_id=s.id) kg
                 FROM sales s JOIN customers cu ON cu.id=s.customer_id WHERE 1=1'''
        args = []
        if start:
            sql += ' AND s.date>=?'
            args.append(start)
        if end:
            sql += ' AND s.date<=?'
            args.append(end)
        if customer_id:
            sql += ' AND s.customer_id=?'
            args.append(customer_id)
        if kind:
            sql += ' AND s.kind=?'
            args.append(kind)
        if q:
            sql += ' AND (s.invoice_no LIKE ? OR cu.name LIKE ? OR s.notes LIKE ?)'
            args += [f'%{q}%'] * 3
        data = rows(c, sql + ' ORDER BY s.date DESC, s.id DESC', args)
        status = books.invoice_status(c, customer_id) if customer_id else books.invoice_status(c)
    for r in data:
        st = status.get(r['id'])
        if st:
            r.update(st)
        else:
            r.update({'paid': None, 'due': None, 'status': 'Return' if r['kind'] == 'return' else ''})
    return data


@router.get('/sales/next-number')
def sales_next_number(kind: str = 'sale'):
    with ro() as c:
        prefix = scalar(c, "SELECT value FROM settings WHERE key='invoice_prefix'", (), 'INV-') if kind == 'sale' else 'CN-'
        return {'invoice_no': next_number(c, 'sales', 'invoice_no', prefix, 'kind=?', (kind,))}


@router.get('/sales/{sid}')
def sale_get(sid: int):
    with ro() as c:
        return _sale_dict(c, sid)


@router.post('/sales')
def sale_create(x: SaleIn):
    with tx() as c:
        d, cust, lines, charges, subtotal, gst_rate, gst, total, paid = _sale_values(c, x)
        require_open(c, d)
        inv = text(x.invoice_no)
        if not inv:
            prefix = scalar(c, "SELECT value FROM settings WHERE key='invoice_prefix'", (), 'INV-') if x.kind == 'sale' else 'CN-'
            inv = next_number(c, 'sales', 'invoice_no', prefix, 'kind=?', (x.kind,))
        if one(c, 'SELECT id FROM sales WHERE kind=? AND invoice_no=?', (x.kind, inv)):
            bad(f'Invoice number {inv} is already used. Leave it blank to get the next number automatically.', 409)
        sid = c.execute('INSERT INTO sales(date,invoice_no,customer_id,kind,sale_type,gst_rate,subtotal,gst_amount,total,notes) VALUES(?,?,?,?,?,?,?,?,?,?)',
                        (d, inv, cust['id'], x.kind, x.sale_type, gst_rate, subtotal, gst, total, x.notes or '')).lastrowid
        _write_sale(c, sid, x, d, cust, lines, charges, paid)
        if x.dispatch and x.kind == 'sale':
            _dispatch(c, sid, d, [{'product_id': l['product_id'], 'qty': _dispatch_qty(c, l)} for l in lines])
        audit(c, 'create', 'sale' if x.kind == 'sale' else 'sales-return', sid, f'{inv} {cust["name"]} {total:,.2f}', x.model_dump())
        return _sale_dict(c, sid)


@router.put('/sales/{sid}')
def sale_update(sid: int, x: SaleIn):
    with tx() as c:
        old = exists(c, 'sales', sid)
        require_open(c, old['date'])
        x.kind = old['kind']
        d, cust, lines, charges, subtotal, gst_rate, gst, total, paid = _sale_values(c, x)
        require_open(c, d)
        inv = text(x.invoice_no) or old['invoice_no']
        if one(c, 'SELECT id FROM sales WHERE kind=? AND invoice_no=? AND id<>?', (old['kind'], inv, sid)):
            bad(f'Invoice number {inv} is already used by another invoice.', 409)
        before = _sale_dict(c, sid)
        c.execute("UPDATE sales SET date=?,invoice_no=?,customer_id=?,sale_type=?,gst_rate=?,subtotal=?,gst_amount=?,total=?,notes=?,updated_at=datetime('now','localtime') WHERE id=?",
                  (d, inv, cust['id'], x.sale_type, gst_rate, subtotal, gst, total, x.notes or '', sid))
        _write_sale(c, sid, x, d, cust, lines, charges, paid)
        audit(c, 'update', 'sale', sid, f'{inv} {cust["name"]} {before["total"]:,.2f} → {total:,.2f}', {'before': before, 'after': x.model_dump()})
        return _sale_dict(c, sid)


def _dispatch_qty(c, line) -> float:
    unit = scalar(c, 'SELECT unit FROM products WHERE id=?', (line['product_id'],), 'pcs')
    if unit == 'kg' or not line['pieces']:
        return line['kg'] or line['pieces']
    return line['pieces']


def _dispatch(c, sid, d, items):
    s = one(c, 'SELECT * FROM sales WHERE id=?', (sid,))
    require_open(c, d)
    for it in items:
        q = r6(it['qty'])
        if q > 0:
            c.execute('INSERT INTO stock_adjustments(date,product_id,direction,qty,reason,reference,customer_id,notes) VALUES(?,?,?,?,?,?,?,?)',
                      (d, it['product_id'], 'out', q, 'Dispatch to customer', s['invoice_no'], s['customer_id'], ''))
    assert_not_negative(c, [it['product_id'] for it in items], 'This dispatch')
    audit(c, 'create', 'stock-out', sid, f"Dispatch for {s['invoice_no']}", items)


class DispatchIn(BaseModel):
    date: str
    items: list[dict]


@router.post('/sales/{sid}/dispatch')
def sale_dispatch(sid: int, x: DispatchIn):
    """Take an invoice's goods out of stock (all lines in one save)."""
    d = iso_date(x.date)
    with tx() as c:
        exists(c, 'sales', sid)
        items = [{'product_id': int(i['product_id']), 'qty': float(i.get('qty') or 0)} for i in x.items]
        if any(i['qty'] < 0 for i in items):
            bad('Quantities cannot be negative.')
        _dispatch(c, sid, d, items)
    return {'ok': True}


@router.delete('/sales/{sid}')
def sale_delete(sid: int):
    with tx() as c:
        old = exists(c, 'sales', sid)
        require_open(c, old['date'])
        before = _sale_dict(c, sid)
        c.execute('DELETE FROM sales WHERE id=?', (sid,))  # lines, charges and linked payment cascade
        audit(c, 'delete', 'sale', sid, f"{old['invoice_no']} {before['customer']} {old['total']:,.2f}", before)
    return {'ok': True}


# ---------------------------------------------------------------- purchases
class PurchaseLineIn(BaseModel):
    product_id: int
    qty: float
    rate: float = 0


class PurchaseIn(BaseModel):
    date: str
    bill_no: str = ''
    supplier_id: int
    kind: str = 'purchase'
    purchase_type: str = 'unregistered'
    gst_rate: float = Field(default=0, ge=0, le=100)
    lines: list[PurchaseLineIn] = []
    paid_now: PaidNowIn | None = None
    notes: str = ''
    add_to_stock: bool = True  # False = enter the bill in the supplier ledger only, stock is not changed


def _purchase_values(c, x: PurchaseIn):
    d = iso_date(x.date, 'Bill date')
    if x.kind not in ('purchase', 'return'):
        bad('Invalid bill kind.')
    if x.purchase_type not in ('registered', 'unregistered'):
        bad('Choose Registered or Unregistered.')
    sup = one(c, 'SELECT * FROM suppliers WHERE id=?', (x.supplier_id,))
    if not sup:
        bad('Choose a supplier.')
    lines = []
    for n, ln in enumerate(x.lines, 1):
        p = one(c, 'SELECT * FROM products WHERE id=?', (ln.product_id,))
        if not p:
            bad(f'Line {n}: choose a stock item.')
        qty, rate = r6(ln.qty), r6(ln.rate)
        if qty <= 0:
            bad(f'Line {n} ({p["name"]}): quantity must be more than zero.')
        if rate < 0:
            bad(f'Line {n}: rate cannot be negative.')
        lines.append({'product_id': p['id'], 'qty': qty, 'rate': rate, 'amount': r2(qty * rate)})
    if not lines:
        bad('Add at least one item line.')
    subtotal = r2(sum(l['amount'] for l in lines))
    gst_rate = x.gst_rate if x.purchase_type == 'registered' else 0.0
    gst = r2(subtotal * gst_rate / 100)
    total = r2(subtotal + gst)
    paid = x.paid_now if x.paid_now and r2(x.paid_now.amount) > 0 else None
    if paid:
        if r2(paid.amount) > total + 0.005:
            bad('Amount paid now cannot be more than the bill total. Record an advance in Cash & Bank instead.')
        money_account(c, paid.account_id)
    return d, sup, lines, subtotal, gst_rate, gst, total, paid


def _write_purchase(c, pid, x, d, sup, lines, paid):
    c.execute('DELETE FROM purchase_lines WHERE purchase_id=?', (pid,))
    c.execute('DELETE FROM payments WHERE purchase_id=?', (pid,))
    for l in lines:
        c.execute('INSERT INTO purchase_lines(purchase_id,product_id,qty,rate,amount) VALUES(?,?,?,?,?)', (pid, l['product_id'], l['qty'], l['rate'], l['amount']))
    if paid:
        bill = scalar(c, 'SELECT bill_no FROM purchases WHERE id=?', (pid,), '') or f'PUR-{pid}'
        is_purchase = x.kind == 'purchase'
        c.execute('INSERT INTO payments(date,direction,party_type,supplier_id,account_id,amount,reference,description,purchase_id) VALUES(?,?,?,?,?,?,?,?,?)',
                  (d, 'out' if is_purchase else 'in', 'supplier', sup['id'], paid.account_id, r2(paid.amount), text(paid.reference) or bill,
                   ('Paid with bill ' if is_purchase else 'Refund for return ') + bill, pid))


def _purchase_dict(c, pid):
    p = one(c, 'SELECT p.*, s.name supplier FROM purchases p JOIN suppliers s ON s.id=p.supplier_id WHERE p.id=?', (pid,))
    if not p:
        bad('Purchase bill not found.', 404)
    p['lines'] = rows(c, 'SELECT l.*, pr.name product, pr.unit, pr.category FROM purchase_lines l JOIN products pr ON pr.id=l.product_id WHERE l.purchase_id=? ORDER BY l.id', (pid,))
    p['paid_now'] = one(c, 'SELECT id, amount, account_id, reference FROM payments WHERE purchase_id=?', (pid,))
    if p['kind'] == 'purchase':
        p.update(books.bill_status(c, p['supplier_id']).get(pid, {}))
    p['supplier_balance'] = books.supplier_balances(c).get(p['supplier_id'], 0)
    return p


@router.get('/purchases')
def purchases_list(start: str = '', end: str = '', supplier_id: int | None = None, kind: str = '', q: str = ''):
    with ro() as c:
        sql = '''SELECT p.id, p.date, p.bill_no, p.kind, p.purchase_type, p.subtotal, p.gst_amount, p.total, p.notes, p.supplier_id, s.name supplier, p.add_to_stock,
                 (SELECT GROUP_CONCAT(pr.name || ' × ' || printf('%g', l.qty) || ' ' || pr.unit, ', ') FROM purchase_lines l JOIN products pr ON pr.id=l.product_id WHERE l.purchase_id=p.id) items
                 FROM purchases p JOIN suppliers s ON s.id=p.supplier_id WHERE 1=1'''
        args = []
        if start:
            sql += ' AND p.date>=?'
            args.append(start)
        if end:
            sql += ' AND p.date<=?'
            args.append(end)
        if supplier_id:
            sql += ' AND p.supplier_id=?'
            args.append(supplier_id)
        if kind:
            sql += ' AND p.kind=?'
            args.append(kind)
        if q:
            sql += ' AND (p.bill_no LIKE ? OR s.name LIKE ? OR p.notes LIKE ?)'
            args += [f'%{q}%'] * 3
        data = rows(c, sql + ' ORDER BY p.date DESC, p.id DESC', args)
        status = books.bill_status(c, supplier_id) if supplier_id else books.bill_status(c)
    for r in data:
        st = status.get(r['id'])
        if st:
            r.update(st)
        else:
            r.update({'paid': None, 'due': None, 'status': 'Return' if r['kind'] == 'return' else ''})
    return data


@router.get('/purchases/{pid}')
def purchase_get(pid: int):
    with ro() as c:
        return _purchase_dict(c, pid)


@router.post('/purchases')
def purchase_create(x: PurchaseIn):
    with tx() as c:
        d, sup, lines, subtotal, gst_rate, gst, total, paid = _purchase_values(c, x)
        require_open(c, d)
        bill = text(x.bill_no)
        if bill and one(c, 'SELECT id FROM purchases WHERE supplier_id=? AND bill_no=? AND kind=?', (sup['id'], bill, x.kind)):
            bad(f'Bill number {bill} from {sup["name"]} is already entered.', 409)
        pid = c.execute('INSERT INTO purchases(date,bill_no,supplier_id,kind,purchase_type,gst_rate,subtotal,gst_amount,total,notes,add_to_stock) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                        (d, bill, sup['id'], x.kind, x.purchase_type, gst_rate, subtotal, gst, total, x.notes or '', int(x.add_to_stock))).lastrowid
        if not bill:
            c.execute('UPDATE purchases SET bill_no=? WHERE id=?', (('PUR-' if x.kind == 'purchase' else 'PRET-') + f'{pid:04d}', pid))
        _write_purchase(c, pid, x, d, sup, lines, paid)
        if x.kind == 'return' and x.add_to_stock:
            assert_not_negative(c, [l['product_id'] for l in lines], 'This purchase return')
        audit(c, 'create', 'purchase' if x.kind == 'purchase' else 'purchase-return', pid, f'{bill} {sup["name"]} {total:,.2f}', x.model_dump())
        return _purchase_dict(c, pid)


@router.put('/purchases/{pid}')
def purchase_update(pid: int, x: PurchaseIn):
    with tx() as c:
        old = exists(c, 'purchases', pid)
        require_open(c, old['date'])
        x.kind = old['kind']
        d, sup, lines, subtotal, gst_rate, gst, total, paid = _purchase_values(c, x)
        require_open(c, d)
        bill = text(x.bill_no) or old['bill_no']
        if one(c, 'SELECT id FROM purchases WHERE supplier_id=? AND bill_no=? AND kind=? AND id<>?', (sup['id'], bill, old['kind'], pid)):
            bad(f'Bill number {bill} from {sup["name"]} is already entered.', 409)
        before = _purchase_dict(c, pid)
        affected = [l['product_id'] for l in before['lines']] + [l['product_id'] for l in lines]
        c.execute("UPDATE purchases SET date=?,bill_no=?,supplier_id=?,purchase_type=?,gst_rate=?,subtotal=?,gst_amount=?,total=?,notes=?,add_to_stock=?,updated_at=datetime('now','localtime') WHERE id=?",
                  (d, bill, sup['id'], x.purchase_type, gst_rate, subtotal, gst, total, x.notes or '', int(x.add_to_stock), pid))
        _write_purchase(c, pid, x, d, sup, lines, paid)
        assert_not_negative(c, affected, 'This change')
        audit(c, 'update', 'purchase', pid, f'{bill} {sup["name"]} {before["total"]:,.2f} → {total:,.2f}', {'before': before, 'after': x.model_dump()})
        return _purchase_dict(c, pid)


@router.delete('/purchases/{pid}')
def purchase_delete(pid: int):
    with tx() as c:
        old = exists(c, 'purchases', pid)
        require_open(c, old['date'])
        before = _purchase_dict(c, pid)
        c.execute('DELETE FROM purchases WHERE id=?', (pid,))
        assert_not_negative(c, [l['product_id'] for l in before['lines']], 'Deleting this bill')
        audit(c, 'delete', 'purchase', pid, f"{old['bill_no']} {before['supplier']} {old['total']:,.2f}", before)
    return {'ok': True}
