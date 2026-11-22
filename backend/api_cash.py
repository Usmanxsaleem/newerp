"""Cash & bank: receipts, payments, transfers, expenses and the cash book."""
from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from . import books
from .common import audit, bad, exists, iso_date, money_account, r2, require_open, text
from .db import one, ro, rows, tx

router = APIRouter(prefix='/api')


class PaymentIn(BaseModel):
    date: str
    direction: str
    party_type: str
    customer_id: int | None = None
    supplier_id: int | None = None
    category_account_id: int | None = None
    account_id: int
    amount: float
    reference: str = ''
    description: str = ''
    tax_deducted: float = 0  # income tax the customer withheld (receipts from customers only)


def _payment_values(c, x: PaymentIn):
    d = iso_date(x.date)
    if x.direction not in ('in', 'out'):
        bad('Choose Receipt (money in) or Payment (money out).')
    if x.party_type not in ('customer', 'supplier', 'other'):
        bad('Choose who the money is from / to.')
    amount = r2(x.amount)
    if amount <= 0:
        bad('Amount must be more than zero.')
    tax = r2(x.tax_deducted)
    if tax < 0:
        bad('Income tax deducted cannot be negative.')
    if tax and not (x.direction == 'in' and x.party_type == 'customer'):
        bad('Income tax deducted can only be entered on a receipt from a customer.')
    money_account(c, x.account_id)
    cust = sup = cat = None
    if x.party_type == 'customer':
        cust = one(c, 'SELECT * FROM customers WHERE id=?', (x.customer_id or 0,))
        if not cust:
            bad('Choose the customer.')
    elif x.party_type == 'supplier':
        sup = one(c, 'SELECT * FROM suppliers WHERE id=?', (x.supplier_id or 0,))
        if not sup:
            bad('Choose the supplier.')
    else:
        cat = one(c, "SELECT * FROM accounts WHERE id=? AND kind='' AND code NOT IN ('1100','2000')", (x.category_account_id or 0,))
        if not cat:
            bad('Choose the account / head for this entry (e.g. Other Income, a loan, an expense head).')
    return d, amount, cust, sup, cat, tax


def _payment_label(p):
    if p['party_type'] == 'customer':
        return p.get('customer') or ''
    if p['party_type'] == 'supplier':
        return p.get('supplier') or ''
    return p.get('category') or ''


@router.get('/payments')
def payments_list(start: str = '', end: str = '', direction: str = '', party_type: str = '', account_id: int | None = None, q: str = ''):
    with ro() as c:
        sql = '''SELECT p.*, cu.name customer, su.name supplier, ca.name category, a.name account,
                 s.invoice_no linked_invoice, pu.bill_no linked_bill
                 FROM payments p LEFT JOIN customers cu ON cu.id=p.customer_id LEFT JOIN suppliers su ON su.id=p.supplier_id
                 LEFT JOIN accounts ca ON ca.id=p.category_account_id JOIN accounts a ON a.id=p.account_id
                 LEFT JOIN sales s ON s.id=p.sale_id LEFT JOIN purchases pu ON pu.id=p.purchase_id WHERE 1=1'''
        args = []
        for col, val in (('p.direction', direction), ('p.party_type', party_type)):
            if val:
                sql += f' AND {col}=?'
                args.append(val)
        if account_id:
            sql += ' AND p.account_id=?'
            args.append(account_id)
        if start:
            sql += ' AND p.date>=?'
            args.append(start)
        if end:
            sql += ' AND p.date<=?'
            args.append(end)
        if q:
            sql += ' AND (cu.name LIKE ? OR su.name LIKE ? OR p.reference LIKE ? OR p.description LIKE ?)'
            args += [f'%{q}%'] * 4
        data = rows(c, sql + ' ORDER BY p.date DESC, p.id DESC', args)
    for r in data:
        r['party'] = _payment_label(r)
    return data


@router.get('/payments/{pid}')
def payment_get(pid: int):
    with ro() as c:
        return exists(c, 'payments', pid)


@router.post('/payments')
def payment_create(x: PaymentIn):
    with tx() as c:
        d, amount, cust, sup, cat, tax = _payment_values(c, x)
        require_open(c, d)
        pid = c.execute('INSERT INTO payments(date,direction,party_type,customer_id,supplier_id,category_account_id,account_id,amount,reference,description,tax_deducted) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                        (d, x.direction, x.party_type, cust['id'] if cust else None, sup['id'] if sup else None, cat['id'] if cat else None,
                         x.account_id, amount, text(x.reference), text(x.description), tax)).lastrowid
        who = (cust or sup or cat or {}).get('name', '')
        audit(c, 'create', 'receipt' if x.direction == 'in' else 'payment', pid, f'{who} {amount:,.2f}' + (f' + income tax {tax:,.2f}' if tax else ''), x.model_dump())
        bal = None
        if cust:
            bal = books.customer_balances(c).get(cust['id'])
        if sup:
            bal = books.supplier_balances(c).get(sup['id'])
    return {'id': pid, 'party_balance': bal}


@router.put('/payments/{pid}')
def payment_update(pid: int, x: PaymentIn):
    with tx() as c:
        old = exists(c, 'payments', pid)
        require_open(c, old['date'])
        d, amount, cust, sup, cat, tax = _payment_values(c, x)
        require_open(c, d)
        if old['sale_id'] or old['purchase_id']:
            # Linked to an invoice's "paid now": keep the party consistent with that document.
            if (old['customer_id'] or None) != (cust['id'] if cust else None) or (old['supplier_id'] or None) != (sup['id'] if sup else None) or old['direction'] != x.direction:
                bad('This payment was entered with an invoice/bill. Change the party from that invoice/bill instead.', 409)
            if tax:
                bad('This payment was entered with an invoice. To record income tax deducted, enter it on a separate receipt in Cash & Bank.', 409)
        c.execute('UPDATE payments SET date=?,direction=?,party_type=?,customer_id=?,supplier_id=?,category_account_id=?,account_id=?,amount=?,reference=?,description=?,tax_deducted=? WHERE id=?',
                  (d, x.direction, x.party_type, cust['id'] if cust else None, sup['id'] if sup else None, cat['id'] if cat else None,
                   x.account_id, amount, text(x.reference), text(x.description), tax, pid))
        audit(c, 'update', 'receipt' if x.direction == 'in' else 'payment', pid, f"{old['amount']:,.2f} → {amount:,.2f}", {'before': old, 'after': x.model_dump()})
    return {'ok': True}


@router.delete('/payments/{pid}')
def payment_delete(pid: int):
    with tx() as c:
        old = exists(c, 'payments', pid)
        require_open(c, old['date'])
        c.execute('DELETE FROM payments WHERE id=?', (pid,))
        audit(c, 'delete', 'receipt' if old['direction'] == 'in' else 'payment', pid, f"{old['amount']:,.2f}", old)
    return {'ok': True}


# ---------------------------------------------------------------- transfers
class TransferIn(BaseModel):
    date: str
    from_account_id: int
    to_account_id: int
    amount: float
    notes: str = ''


def _transfer_values(c, x):
    d = iso_date(x.date)
    money_account(c, x.from_account_id)
    money_account(c, x.to_account_id)
    if x.from_account_id == x.to_account_id:
        bad('Choose two different accounts.')
    if r2(x.amount) <= 0:
        bad('Amount must be more than zero.')
    return d


@router.get('/transfers')
def transfers_list(start: str = '', end: str = ''):
    with ro() as c:
        sql = 'SELECT t.*, fa.name from_account, ta.name to_account FROM transfers t JOIN accounts fa ON fa.id=t.from_account_id JOIN accounts ta ON ta.id=t.to_account_id WHERE 1=1'
        args = []
        if start:
            sql += ' AND t.date>=?'
            args.append(start)
        if end:
            sql += ' AND t.date<=?'
            args.append(end)
        return rows(c, sql + ' ORDER BY t.date DESC, t.id DESC', args)


@router.post('/transfers')
def transfer_create(x: TransferIn):
    with tx() as c:
        d = _transfer_values(c, x)
        require_open(c, d)
        tid = c.execute('INSERT INTO transfers(date,from_account_id,to_account_id,amount,notes) VALUES(?,?,?,?,?)', (d, x.from_account_id, x.to_account_id, r2(x.amount), x.notes)).lastrowid
        audit(c, 'create', 'transfer', tid, f'{r2(x.amount):,.2f}', x.model_dump())
    return {'id': tid}


@router.put('/transfers/{tid}')
def transfer_update(tid: int, x: TransferIn):
    with tx() as c:
        old = exists(c, 'transfers', tid)
        require_open(c, old['date'])
        d = _transfer_values(c, x)
        require_open(c, d)
        c.execute('UPDATE transfers SET date=?,from_account_id=?,to_account_id=?,amount=?,notes=? WHERE id=?', (d, x.from_account_id, x.to_account_id, r2(x.amount), x.notes, tid))
        audit(c, 'update', 'transfer', tid, '', {'before': old, 'after': x.model_dump()})
    return {'ok': True}


@router.delete('/transfers/{tid}')
def transfer_delete(tid: int):
    with tx() as c:
        old = exists(c, 'transfers', tid)
        require_open(c, old['date'])
        c.execute('DELETE FROM transfers WHERE id=?', (tid,))
        audit(c, 'delete', 'transfer', tid, f"{old['amount']:,.2f}", old)
    return {'ok': True}


@router.get('/cashbook')
def cashbook(account_id: int, start: str = '', end: str = ''):
    with ro() as c:
        acc = one(c, "SELECT * FROM accounts WHERE id=? AND kind IN ('cash','bank')", (account_id,))
        if not acc:
            bad('Cash/bank account not found.', 404)
        data = books.account_ledger(c, account_id, start or None, end or None)
    for r in data['rows']:
        r['receipt'] = r['debit']
        r['payment'] = r['credit']
    return data


# ---------------------------------------------------------------- expenses
class ExpenseIn(BaseModel):
    date: str
    category_id: int
    description: str = ''
    paid_to: str = ''
    amount: float
    account_id: int
    notes: str = ''


def _expense_values(c, x: ExpenseIn):
    d = iso_date(x.date)
    cat = one(c, 'SELECT * FROM expense_categories WHERE id=?', (x.category_id,))
    if not cat:
        bad('Choose an expense category.')
    if r2(x.amount) <= 0:
        bad('Amount must be more than zero.')
    money_account(c, x.account_id)
    return d, cat


@router.get('/expenses')
def expenses_list(start: str = '', end: str = '', category_id: int | None = None, q: str = ''):
    with ro() as c:
        sql = 'SELECT e.*, ec.name category, a.name account FROM expenses e JOIN expense_categories ec ON ec.id=e.category_id JOIN accounts a ON a.id=e.account_id WHERE 1=1'
        args = []
        if start:
            sql += ' AND e.date>=?'
            args.append(start)
        if end:
            sql += ' AND e.date<=?'
            args.append(end)
        if category_id:
            sql += ' AND e.category_id=?'
            args.append(category_id)
        if q:
            sql += ' AND (e.description LIKE ? OR e.paid_to LIKE ? OR ec.name LIKE ?)'
            args += [f'%{q}%'] * 3
        return rows(c, sql + ' ORDER BY e.date DESC, e.id DESC', args)


@router.get('/expenses/summary')
def expenses_summary(start: str = '', end: str = ''):
    """Expense totals by category and by month (shows the impact of each category)."""
    with ro() as c:
        cl, args = [], []
        if start:
            cl.append('e.date>=?')
            args.append(start)
        if end:
            cl.append('e.date<=?')
            args.append(end)
        where = (' WHERE ' + ' AND '.join(cl)) if cl else ''
        by_cat = rows(c, f'SELECT ec.name category, COUNT(*) entries, SUM(e.amount) amount FROM expenses e JOIN expense_categories ec ON ec.id=e.category_id{where} GROUP BY ec.id ORDER BY amount DESC', args)
        by_month = rows(c, f'SELECT substr(e.date,1,7) month, ec.name category, SUM(e.amount) amount FROM expenses e JOIN expense_categories ec ON ec.id=e.category_id{where} GROUP BY month, ec.id ORDER BY month', args)
    total = r2(sum(r['amount'] for r in by_cat))
    for r in by_cat:
        r['amount'] = r2(r['amount'])
        r['share'] = round(r['amount'] * 100 / total, 1) if total else 0
    return {'by_category': by_cat, 'by_month': by_month, 'total': total}


@router.post('/expenses')
def expense_create(x: ExpenseIn):
    with tx() as c:
        d, cat = _expense_values(c, x)
        require_open(c, d)
        eid = c.execute('INSERT INTO expenses(date,category_id,description,paid_to,amount,account_id,notes) VALUES(?,?,?,?,?,?,?)',
                        (d, cat['id'], text(x.description), text(x.paid_to), r2(x.amount), x.account_id, x.notes)).lastrowid
        audit(c, 'create', 'expense', eid, f"{cat['name']} {r2(x.amount):,.2f}", x.model_dump())
    return {'id': eid}


@router.put('/expenses/{eid}')
def expense_update(eid: int, x: ExpenseIn):
    with tx() as c:
        old = exists(c, 'expenses', eid)
        require_open(c, old['date'])
        d, cat = _expense_values(c, x)
        require_open(c, d)
        c.execute('UPDATE expenses SET date=?,category_id=?,description=?,paid_to=?,amount=?,account_id=?,notes=? WHERE id=?',
                  (d, cat['id'], text(x.description), text(x.paid_to), r2(x.amount), x.account_id, x.notes, eid))
        audit(c, 'update', 'expense', eid, f"{old['amount']:,.2f} → {r2(x.amount):,.2f}", {'before': old, 'after': x.model_dump()})
    return {'ok': True}


@router.delete('/expenses/{eid}')
def expense_delete(eid: int):
    with tx() as c:
        old = exists(c, 'expenses', eid)
        require_open(c, old['date'])
        c.execute('DELETE FROM expenses WHERE id=?', (eid,))
        audit(c, 'delete', 'expense', eid, f"{old['amount']:,.2f}", old)
    return {'ok': True}
