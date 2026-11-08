"""Dashboard, financial reports, journal vouchers, month closing, audit log."""
from __future__ import annotations

import json
from datetime import date, timedelta

from fastapi import APIRouter
from pydantic import BaseModel

from . import books
from .common import audit, bad, exists, iso_date, r2, require_open, text
from .db import one, ro, rows, scalar, tx

router = APIRouter(prefix='/api')


def _d(v, label):
    return iso_date(v, label, required=False) or None


@router.get('/dashboard')
def dashboard():
    today = date.today()
    month_start = today.replace(day=1).isoformat()
    t = today.isoformat()
    with ro() as c:
        cust = books.customer_balances(c)
        sup = books.supplier_balances(c)
        stock = books.stock_valuation(c)
        money = books.money_balances(c)
        month_sales = r2(scalar(c, "SELECT COALESCE(SUM(CASE kind WHEN 'sale' THEN total ELSE -total END),0) FROM sales WHERE date BETWEEN ? AND ?", (month_start, t)))
        month_purchases = r2(scalar(c, "SELECT COALESCE(SUM(CASE kind WHEN 'purchase' THEN total ELSE -total END),0) FROM purchases WHERE date BETWEEN ? AND ?", (month_start, t)))
        month_expenses = r2(scalar(c, 'SELECT COALESCE(SUM(amount),0) FROM expenses WHERE date BETWEEN ? AND ?', (month_start, t)))
        month_received = r2(scalar(c, "SELECT COALESCE(SUM(amount),0) FROM payments WHERE direction='in' AND party_type='customer' AND date BETWEEN ? AND ?", (month_start, t)))
        today_prod = rows(c, "SELECT po.category, SUM(pr.qty) qty FROM productions pr JOIN products po ON po.id=pr.product_id WHERE pr.date=? GROUP BY po.category", (t,))
        month_prod = rows(c, "SELECT po.category, SUM(pr.qty) qty FROM productions pr JOIN products po ON po.id=pr.product_id WHERE pr.date BETWEEN ? AND ? GROUP BY po.category", (month_start, t))
        top_debtors = rows(c, 'SELECT id, name FROM customers')
        top_creditors = rows(c, 'SELECT id, name FROM suppliers')
        recent = rows(c, 'SELECT ts, action, entity, summary FROM audit_log ORDER BY id DESC LIMIT 12')
        trend = rows(c, '''SELECT substr(date,1,7) month, SUM(CASE kind WHEN 'sale' THEN total ELSE -total END) sales FROM sales
                          WHERE date>=? GROUP BY month ORDER BY month''', ((today.replace(day=1) - timedelta(days=330)).replace(day=1).isoformat(),))
        exp_trend = {r['month']: r['amount'] for r in rows(c, "SELECT substr(date,1,7) month, SUM(amount) amount FROM expenses WHERE date>=? GROUP BY month", ((today.replace(day=1) - timedelta(days=330)).replace(day=1).isoformat(),))}
        pur_trend = {r['month']: r['amount'] for r in rows(c, "SELECT substr(date,1,7) month, SUM(CASE kind WHEN 'purchase' THEN total ELSE -total END) amount FROM purchases WHERE date>=? GROUP BY month", ((today.replace(day=1) - timedelta(days=330)).replace(day=1).isoformat(),))}
        checks = integrity_checks(c)
    for r in top_debtors:
        r['balance'] = cust.get(r['id'], 0)
    for r in top_creditors:
        r['balance'] = sup.get(r['id'], 0)
    for r in trend:
        r['sales'] = r2(r['sales'])
        r['purchases'] = r2(pur_trend.get(r['month'], 0))
        r['expenses'] = r2(exp_trend.get(r['month'], 0))
    return {
        'receivables': r2(sum(v for v in cust.values() if v > 0)),
        'customer_advances': r2(-sum(v for v in cust.values() if v < 0)),
        'payables': r2(sum(v for v in sup.values() if v > 0)),
        'supplier_advances': r2(-sum(v for v in sup.values() if v < 0)),
        'stock_value': stock['total_value'], 'stock_totals': stock['totals'],
        'low_stock': [i for i in stock['items'] if i['low']][:10],
        'money': money, 'cash_total': r2(sum(m['balance'] for m in money)),
        'month_sales': month_sales, 'month_purchases': month_purchases, 'month_expenses': month_expenses, 'month_received': month_received,
        'today_production': {r['category']: r['qty'] for r in today_prod},
        'month_production': {r['category']: r['qty'] for r in month_prod},
        'top_debtors': sorted([r for r in top_debtors if r['balance'] > 0.005], key=lambda r: -r['balance'])[:8],
        'top_creditors': sorted([r for r in top_creditors if r['balance'] > 0.005], key=lambda r: -r['balance'])[:8],
        'recent': recent, 'trend': trend, 'checks': checks,
    }


def integrity_checks(c):
    """Self-checks shown on the dashboard so problems are never silent."""
    out = []
    tb = books.trial_balance(c)
    out.append({'name': 'Books balanced (debits = credits)', 'ok': tb['balanced']})
    ar_gl = r2(scalar(c, "SELECT COALESCE(SUM(debit-credit),0) FROM gl WHERE account_id=(SELECT id FROM accounts WHERE code='1100')"))
    ar_sub = r2(sum(books.customer_balances(c).values()))
    out.append({'name': 'Customer balances match Receivables', 'ok': abs(ar_gl - ar_sub) < 0.05, 'detail': f'{ar_sub:,.2f} / {ar_gl:,.2f}'})
    ap_gl = r2(-scalar(c, "SELECT COALESCE(SUM(debit-credit),0) FROM gl WHERE account_id=(SELECT id FROM accounts WHERE code='2000')"))
    ap_sub = r2(sum(books.supplier_balances(c).values()))
    out.append({'name': 'Supplier balances match Payables', 'ok': abs(ap_gl - ap_sub) < 0.05, 'detail': f'{ap_sub:,.2f} / {ap_gl:,.2f}'})
    neg = [k for k, v in books.stock_qty(c).items() if v < -1e-6]
    out.append({'name': 'No negative stock', 'ok': not neg, 'detail': f'{len(neg)} item(s) negative' if neg else ''})
    return out


# ---------------------------------------------------------------- financial statements
@router.get('/reports/trial-balance')
def trial_balance(start: str = '', end: str = ''):
    with ro() as c:
        return books.trial_balance(c, _d(start, 'Start date'), _d(end, 'End date'))


@router.get('/reports/profit-loss')
def profit_loss(start: str = '', end: str = ''):
    with ro() as c:
        return books.profit_and_loss(c, _d(start, 'Start date'), _d(end, 'End date'))


@router.get('/reports/profit-loss/monthly')
def profit_loss_monthly(year: int):
    if not 1990 <= year <= 2100:
        bad('Choose a valid year.')
    out = []
    with ro() as c:
        for m in range(1, 13):
            s = date(year, m, 1)
            e = (date(year + (m == 12), (m % 12) + 1, 1) - timedelta(days=1))
            p = books.profit_and_loss(c, s.isoformat(), e.isoformat())
            out.append({'month': s.strftime('%Y-%m'), 'net_sales': p['net_sales'], 'cogs': p['cogs'], 'gross_profit': p['gross_profit'],
                        'other_income': p['total_other_income'], 'expenses': p['total_expenses'], 'net_profit': p['net_profit']})
    return out


@router.get('/reports/balance-sheet')
def balance_sheet(as_of: str = ''):
    with ro() as c:
        return books.balance_sheet(c, _d(as_of, 'Date'))


@router.get('/reports/account-ledger')
def account_ledger(account_id: int, start: str = '', end: str = ''):
    with ro() as c:
        exists(c, 'accounts', account_id)
        return books.account_ledger(c, account_id, _d(start, 'Start date'), _d(end, 'End date'))


@router.get('/reports/general-journal')
def general_journal(start: str = '', end: str = '', source: str = ''):
    with ro() as c:
        sql = 'SELECT g.*, a.code, a.name account FROM gl g JOIN accounts a ON a.id=g.account_id WHERE 1=1'
        args = []
        if start:
            sql += ' AND g.date>=?'
            args.append(start)
        if end:
            sql += ' AND g.date<=?'
            args.append(end)
        if source:
            sql += ' AND g.source=?'
            args.append(source)
        data = rows(c, sql + ' ORDER BY g.date, g.source, g.source_id, g.debit DESC', args)
    return {'rows': data, 'total_debit': r2(sum(r['debit'] for r in data)), 'total_credit': r2(sum(r['credit'] for r in data))}


@router.get('/reports/receivables')
def receivables(as_of: str = ''):
    a = _d(as_of, 'Date')
    with ro() as c:
        bal = books.customer_balances(c, a)
        status = books.invoice_status(c, None, a)
        out = []
        today = date.fromisoformat(a) if a else date.today()
        for cu in rows(c, 'SELECT * FROM customers ORDER BY name'):
            b = bal.get(cu['id'], 0)
            if abs(b) < 0.005:
                continue
            aging = {'0-30': 0.0, '31-60': 0.0, '61-90': 0.0, '90+': 0.0}
            for s in rows(c, "SELECT id, date FROM sales WHERE customer_id=? AND kind='sale'", (cu['id'],)):
                due = (status.get(s['id']) or {}).get('due', 0)
                if due > 0:
                    days = (today - date.fromisoformat(s['date'])).days
                    key = '0-30' if days <= 30 else '31-60' if days <= 60 else '61-90' if days <= 90 else '90+'
                    aging[key] = r2(aging[key] + due)
            last = one(c, "SELECT MAX(date) d FROM payments WHERE customer_id=? AND direction='in' AND date<=?", (cu['id'], a or '9999-12-31'))
            out.append({'id': cu['id'], 'name': cu['name'], 'phone': cu['phone'], 'balance': b, **aging, 'last_payment': (last or {}).get('d') or ''})
    return {'rows': sorted(out, key=lambda r: -r['balance']), 'total': r2(sum(r['balance'] for r in out))}


@router.get('/reports/payables')
def payables(as_of: str = ''):
    a = _d(as_of, 'Date')
    with ro() as c:
        bal = books.supplier_balances(c, a)
        out = []
        for su in rows(c, 'SELECT * FROM suppliers ORDER BY name'):
            b = bal.get(su['id'], 0)
            if abs(b) < 0.005:
                continue
            last = one(c, "SELECT MAX(date) d FROM payments WHERE supplier_id=? AND direction='out' AND date<=?", (su['id'], a or '9999-12-31'))
            out.append({'id': su['id'], 'name': su['name'], 'phone': su['phone'], 'balance': b, 'last_payment': (last or {}).get('d') or ''})
    return {'rows': sorted(out, key=lambda r: -r['balance']), 'total': r2(sum(r['balance'] for r in out))}


@router.get('/reports/sales-summary')
def sales_summary(start: str = '', end: str = '', group: str = 'product'):
    s, e = _d(start, 'Start date'), _d(end, 'End date')
    cl, args = [], []
    if s:
        cl.append('s.date>=?')
        args.append(s)
    if e:
        cl.append('s.date<=?')
        args.append(e)
    where = (' AND ' + ' AND '.join(cl)) if cl else ''
    sign = "CASE s.kind WHEN 'sale' THEN 1 ELSE -1 END"
    with ro() as c:
        if group == 'customer':
            data = rows(c, f'''SELECT cu.name name, COUNT(DISTINCT s.id) invoices, SUM({sign}*s.subtotal) amount, SUM({sign}*s.gst_amount) gst, SUM({sign}*s.total) total
                               FROM sales s JOIN customers cu ON cu.id=s.customer_id WHERE 1=1{where} GROUP BY cu.id ORDER BY total DESC''', args)
        elif group == 'month':
            data = rows(c, f'''SELECT substr(s.date,1,7) name, COUNT(*) invoices, SUM({sign}*s.subtotal) amount, SUM({sign}*s.gst_amount) gst, SUM({sign}*s.total) total
                               FROM sales s WHERE 1=1{where} GROUP BY name ORDER BY name''', args)
        else:
            data = rows(c, f'''SELECT p.name name, p.category, SUM({sign}*l.pieces) pieces, SUM({sign}*l.kg) kg, SUM({sign}*l.amount) amount,
                               CASE WHEN SUM({sign}*l.pieces)<>0 THEN SUM({sign}*l.amount)/SUM({sign}*l.pieces) END avg_rate
                               FROM sale_lines l JOIN sales s ON s.id=l.sale_id JOIN products p ON p.id=l.product_id WHERE 1=1{where} GROUP BY p.id ORDER BY amount DESC''', args)
    for r in data:
        for k in ('amount', 'gst', 'total'):
            if k in r:
                r[k] = r2(r[k])
    return data


@router.get('/reports/purchase-summary')
def purchase_summary(start: str = '', end: str = '', group: str = 'product'):
    s, e = _d(start, 'Start date'), _d(end, 'End date')
    cl, args = [], []
    if s:
        cl.append('p.date>=?')
        args.append(s)
    if e:
        cl.append('p.date<=?')
        args.append(e)
    where = (' AND ' + ' AND '.join(cl)) if cl else ''
    sign = "CASE p.kind WHEN 'purchase' THEN 1 ELSE -1 END"
    with ro() as c:
        if group == 'supplier':
            data = rows(c, f'''SELECT su.name name, COUNT(*) bills, SUM({sign}*p.subtotal) amount, SUM({sign}*p.gst_amount) gst, SUM({sign}*p.total) total
                               FROM purchases p JOIN suppliers su ON su.id=p.supplier_id WHERE 1=1{where} GROUP BY su.id ORDER BY total DESC''', args)
        else:
            data = rows(c, f'''SELECT pr.name name, pr.category, pr.unit, SUM({sign}*l.qty) qty, SUM({sign}*l.amount) amount,
                               CASE WHEN SUM({sign}*l.qty)<>0 THEN SUM({sign}*l.amount)/SUM({sign}*l.qty) END avg_rate
                               FROM purchase_lines l JOIN purchases p ON p.id=l.purchase_id JOIN products pr ON pr.id=l.product_id WHERE 1=1{where} GROUP BY pr.id ORDER BY amount DESC''', args)
    for r in data:
        for k in ('amount', 'gst', 'total'):
            if k in r:
                r[k] = r2(r[k])
    return data


@router.get('/reports/production-summary')
def production_summary(start: str = '', end: str = ''):
    s, e = _d(start, 'Start date'), _d(end, 'End date')
    cl, args = [], []
    if s:
        cl.append('pr.date>=?')
        args.append(s)
    if e:
        cl.append('pr.date<=?')
        args.append(e)
    where = (' AND ' + ' AND '.join(cl)) if cl else ''
    with ro() as c:
        output = rows(c, f'''SELECT po.name product, pr.production_type type, po.unit, COUNT(*) entries, SUM(pr.qty) qty, SUM(pr.waste_qty) waste
                             FROM productions pr JOIN products po ON po.id=pr.product_id WHERE 1=1{where} GROUP BY po.id ORDER BY type DESC, qty DESC''', args)
        used = rows(c, f'''SELECT p.name product, p.category, p.unit, SUM(i.qty) qty FROM production_inputs i JOIN productions pr ON pr.id=i.production_id
                           JOIN products p ON p.id=i.product_id WHERE 1=1{where} GROUP BY p.id ORDER BY p.category, qty DESC''', args)
        daily = rows(c, f'''SELECT pr.date, SUM(CASE pr.production_type WHEN 'preform' THEN pr.qty ELSE 0 END) preforms,
                            SUM(CASE pr.production_type WHEN 'bottle' THEN pr.qty ELSE 0 END) bottles FROM productions pr WHERE 1=1{where} GROUP BY pr.date ORDER BY pr.date''', args)
        kg = books.production_kg(c, s or '1900-01-01', e or '2999-12-31')
    return {'output': output, 'materials_used': used, 'daily': daily, 'preform_kg': kg}


@router.get('/reports/stock-valuation')
def stock_valuation(as_of: str = ''):
    with ro() as c:
        return books.stock_valuation(c, _d(as_of, 'Date'))


# ---------------------------------------------------------------- journal vouchers
class JLineIn(BaseModel):
    account_id: int
    debit: float = 0
    credit: float = 0
    narration: str = ''


class JournalIn(BaseModel):
    date: str
    reference: str = ''
    memo: str = ''
    lines: list[JLineIn]


def _journal_values(c, x: JournalIn):
    d = iso_date(x.date)
    lines = []
    for n, ln in enumerate(x.lines, 1):
        dr, cr = r2(ln.debit), r2(ln.credit)
        if not dr and not cr:
            continue
        if dr < 0 or cr < 0:
            bad(f'Line {n}: amounts cannot be negative.')
        if dr and cr:
            bad(f'Line {n}: enter either a debit or a credit, not both.')
        acc = one(c, 'SELECT * FROM accounts WHERE id=?', (ln.account_id,))
        if not acc:
            bad(f'Line {n}: choose an account.')
        if acc['code'] in ('1100', '2000'):
            bad('Customer and supplier balances must be changed through Sales/Purchases/Cash & Bank or their opening balance, so that their ledgers stay correct.')
        lines.append((acc['id'], dr, cr, text(ln.narration)))
    if len(lines) < 2:
        bad('A journal voucher needs at least two lines.')
    td, tc = r2(sum(l[1] for l in lines)), r2(sum(l[2] for l in lines))
    if abs(td - tc) > 0.005:
        bad(f'Debits ({td:,.2f}) and credits ({tc:,.2f}) must be equal. Difference: {r2(td - tc):,.2f}')
    return d, lines


@router.get('/journals')
def journals_list(start: str = '', end: str = ''):
    with ro() as c:
        sql = 'SELECT j.*, (SELECT SUM(debit) FROM journal_lines WHERE journal_id=j.id) amount FROM journals j WHERE 1=1'
        args = []
        if start:
            sql += ' AND j.date>=?'
            args.append(start)
        if end:
            sql += ' AND j.date<=?'
            args.append(end)
        data = rows(c, sql + ' ORDER BY j.date DESC, j.id DESC', args)
        for j in data:
            j['lines'] = rows(c, 'SELECT l.*, a.code, a.name account FROM journal_lines l JOIN accounts a ON a.id=l.account_id WHERE l.journal_id=? ORDER BY l.id', (j['id'],))
    return data


@router.post('/journals')
def journal_create(x: JournalIn):
    with tx() as c:
        d, lines = _journal_values(c, x)
        require_open(c, d)
        jid = c.execute('INSERT INTO journals(date,reference,memo) VALUES(?,?,?)', (d, text(x.reference), text(x.memo))).lastrowid
        for acc, dr, cr, nar in lines:
            c.execute('INSERT INTO journal_lines(journal_id,account_id,debit,credit,narration) VALUES(?,?,?,?,?)', (jid, acc, dr, cr, nar))
        audit(c, 'create', 'journal', jid, text(x.memo) or text(x.reference), x.model_dump())
    return {'id': jid}


@router.put('/journals/{jid}')
def journal_update(jid: int, x: JournalIn):
    with tx() as c:
        old = exists(c, 'journals', jid)
        require_open(c, old['date'])
        d, lines = _journal_values(c, x)
        require_open(c, d)
        c.execute('UPDATE journals SET date=?,reference=?,memo=? WHERE id=?', (d, text(x.reference), text(x.memo), jid))
        c.execute('DELETE FROM journal_lines WHERE journal_id=?', (jid,))
        for acc, dr, cr, nar in lines:
            c.execute('INSERT INTO journal_lines(journal_id,account_id,debit,credit,narration) VALUES(?,?,?,?,?)', (jid, acc, dr, cr, nar))
        audit(c, 'update', 'journal', jid, text(x.memo), x.model_dump())
    return {'ok': True}


@router.delete('/journals/{jid}')
def journal_delete(jid: int):
    with tx() as c:
        old = exists(c, 'journals', jid)
        require_open(c, old['date'])
        c.execute('DELETE FROM journals WHERE id=?', (jid,))
        audit(c, 'delete', 'journal', jid, old['memo'], old)
    return {'ok': True}


# ---------------------------------------------------------------- month closing (lock)
@router.get('/period-locks')
def period_locks():
    with ro() as c:
        return rows(c, 'SELECT * FROM period_locks ORDER BY period DESC')


class LockIn(BaseModel):
    period: str


@router.post('/period-locks')
def period_lock(x: LockIn):
    p = text(x.period)
    try:
        date.fromisoformat(p + '-01')
    except ValueError:
        bad('Choose a month (YYYY-MM).')
    with tx() as c:
        if one(c, 'SELECT period FROM period_locks WHERE period=?', (p,)):
            bad(f'{p} is already closed.', 409)
        if not books.trial_balance(c, None, p + '-31')['balanced']:
            bad('The books are not balanced; fix this before closing the month.')
        rates = books.rates_for(c, p + '-01')
        c.execute("INSERT INTO period_locks(period,locked_at,rates_json) VALUES(?,datetime('now','localtime'),?)", (p, json.dumps(rates)))
        audit(c, 'lock', 'period', None, p)
    return {'ok': True}


@router.delete('/period-locks/{period}')
def period_unlock(period: str):
    with tx() as c:
        if not one(c, 'SELECT period FROM period_locks WHERE period=?', (period,)):
            bad('This month is not closed.', 404)
        c.execute('DELETE FROM period_locks WHERE period=?', (period,))
        audit(c, 'unlock', 'period', None, period)
    return {'ok': True}


@router.get('/audit-log')
def audit_log(limit: int = 300, entity: str = '', q: str = ''):
    with ro() as c:
        sql = 'SELECT id, ts, action, entity, entity_id, summary FROM audit_log WHERE 1=1'
        args = []
        if entity:
            sql += ' AND entity=?'
            args.append(entity)
        if q:
            sql += ' AND summary LIKE ?'
            args.append(f'%{q}%')
        return rows(c, sql + ' ORDER BY id DESC LIMIT ?', args + [min(max(limit, 1), 2000)])


@router.get('/audit-log/{aid}')
def audit_detail(aid: int):
    with ro() as c:
        return exists(c, 'audit_log', aid)
