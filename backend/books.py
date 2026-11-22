"""Accounting & stock calculations shared by screens and reports.

Inventory method: periodic. Stock quantities come from the stock ledger and are
valued at the rate the client enters for each item (Inventory & Valuation).
Cost of goods sold = opening stock + opening stock introduced + purchases
- purchase returns - closing stock.
"""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import date, timedelta

from .common import r2, r6
from .db import one, rows, scalar

CATEGORY_LABEL = {'raw': 'Raw Material', 'preform': 'Preform', 'bottle': 'Bottle'}


def day_before(d: str) -> str:
    return (date.fromisoformat(d) - timedelta(days=1)).isoformat()


# ---------------------------------------------------------------- stock
def stock_qty(c, as_of: str | None = None, product_id: int | None = None) -> dict[int, float]:
    sql = 'SELECT product_id, SUM(qty) q FROM stock_moves WHERE 1=1'
    args: list = []
    if as_of:
        sql += ' AND date<=?'
        args.append(as_of)
    if product_id:
        sql += ' AND product_id=?'
        args.append(product_id)
    sql += ' GROUP BY product_id'
    return {r['product_id']: r6(r['q']) for r in rows(c, sql, args)}


def rates_for(c, as_of: str | None) -> dict[int, float]:
    """Valuation rate per item for a date. Closed months keep the rates they were closed with,
    so later rate changes never alter figures already reported."""
    rates = {r['id']: float(r['valuation_rate'] or 0) for r in rows(c, 'SELECT id, valuation_rate FROM products')}
    if as_of:
        lock = one(c, "SELECT rates_json FROM period_locks WHERE period>=? AND rates_json<>'' ORDER BY period LIMIT 1", (as_of[:7],))
        if lock:
            snap = {int(k): float(v) for k, v in json.loads(lock['rates_json']).items()}
            rates.update(snap)
    return rates


def stock_valuation(c, as_of: str | None = None, include_inactive: bool = False):
    qty = stock_qty(c, as_of)
    rates = rates_for(c, as_of)
    prods = rows(c, 'SELECT * FROM products' + ('' if include_inactive else ' WHERE active=1 OR id IN (SELECT DISTINCT product_id FROM stock_moves)') + ' ORDER BY category, name')
    items = []
    totals = defaultdict(float)
    for p in prods:
        q = qty.get(p['id'], 0.0)
        rate = rates.get(p['id'], 0.0)
        value = r2(q * rate)
        kg = r6(q * float(p['weight_grams'] or 0) / 1000) if p['unit'] != 'kg' else q
        items.append({'id': p['id'], 'name': p['name'], 'category': p['category'], 'unit': p['unit'], 'qty': q,
                      'kg': kg, 'rate': rate, 'value': value,
                      'reorder_level': p['reorder_level'], 'low': bool(p['reorder_level'] and q <= p['reorder_level']),
                      'active': p['active']})
        totals[p['category']] += value
    return {'as_of': as_of, 'items': items,
            'totals': {k: r2(totals.get(k, 0)) for k in ('raw', 'preform', 'bottle')},
            'total_value': r2(sum(totals.values()))}


def stock_value(c, as_of: str | None) -> float:
    if as_of is None:
        return stock_valuation(c, None, True)['total_value']
    return stock_valuation(c, as_of, True)['total_value']


def opening_stock_introduced(c, start: str | None, end: str | None) -> float:
    sql = 'SELECT id, opening_qty, opening_date FROM products WHERE opening_qty<>0'
    args: list = []
    if start:
        sql += ' AND opening_date>=?'
        args.append(start)
    if end:
        sql += ' AND opening_date<=?'
        args.append(end)
    total = 0.0
    cache: dict[str, dict] = {}
    for p in rows(c, sql, args):
        key = p['opening_date'][:7]
        if key not in cache:
            cache[key] = rates_for(c, p['opening_date'])
        total += p['opening_qty'] * cache[key].get(p['id'], 0.0)
    return r2(total)


# ---------------------------------------------------------------- general ledger
def _range(start, end, col='date'):
    cl, args = [], []
    if start:
        cl.append(f'{col}>=?')
        args.append(start)
    if end:
        cl.append(f'{col}<=?')
        args.append(end)
    return cl, args


def account_movements(c, start=None, end=None) -> dict[int, dict]:
    cl, args = _range(start, end)
    where = (' WHERE ' + ' AND '.join(cl)) if cl else ''
    out = {}
    for r in rows(c, f'SELECT account_id, SUM(debit) d, SUM(credit) cr FROM gl{where} GROUP BY account_id', args):
        out[r['account_id']] = {'debit': r2(r['d']), 'credit': r2(r['cr'])}
    return out


def trial_balance(c, start=None, end=None):
    accounts = rows(c, 'SELECT * FROM accounts ORDER BY code')
    before = account_movements(c, None, day_before(start)) if start else {}
    during = account_movements(c, start, end)
    out = []
    for a in accounts:
        b = before.get(a['id'], {'debit': 0, 'credit': 0})
        d = during.get(a['id'], {'debit': 0, 'credit': 0})
        opening = r2(b['debit'] - b['credit'])
        closing = r2(opening + d['debit'] - d['credit'])
        if not (opening or d['debit'] or d['credit'] or closing):
            continue
        out.append({'account_id': a['id'], 'code': a['code'], 'name': a['name'], 'type': a['type'],
                    'opening': opening, 'debit': d['debit'], 'credit': d['credit'], 'closing': closing,
                    'closing_debit': closing if closing > 0 else 0.0, 'closing_credit': -closing if closing < 0 else 0.0})
    totals = {k: r2(sum(x[k] for x in out)) for k in ('debit', 'credit', 'closing_debit', 'closing_credit')}
    return {'rows': out, 'totals': totals, 'balanced': abs(totals['closing_debit'] - totals['closing_credit']) < 0.05}


def account_ledger(c, account_id: int, start=None, end=None):
    acc = one(c, 'SELECT * FROM accounts WHERE id=?', (account_id,))
    opening = 0.0
    if start:
        opening = r2(scalar(c, 'SELECT COALESCE(SUM(debit-credit),0) FROM gl WHERE account_id=? AND date<?', (account_id, start)))
    cl, args = _range(start, end)
    where = ' AND ' + ' AND '.join(cl) if cl else ''
    data = rows(c, f'SELECT date, ref, memo, source, source_id, debit, credit FROM gl WHERE account_id=?{where} ORDER BY date, source, source_id', [account_id] + args)
    bal = opening
    for r in data:
        bal = r2(bal + r['debit'] - r['credit'])
        r['balance'] = bal
    return {'account': acc, 'opening': opening, 'rows': data, 'closing': bal,
            'total_debit': r2(sum(r['debit'] for r in data)), 'total_credit': r2(sum(r['credit'] for r in data))}


def profit_and_loss(c, start=None, end=None):
    mv = account_movements(c, start, end)
    accounts = rows(c, "SELECT * FROM accounts WHERE type IN ('income','expense') ORDER BY code")

    def bal(code):
        a = next((x for x in accounts if x['code'] == code), None)
        if not a:
            return 0.0
        m = mv.get(a['id'], {'debit': 0, 'credit': 0})
        return r2(m['debit'] - m['credit'])

    sales = -bal('4000')
    returns = bal('4010')
    purchases = bal('5000')
    purchase_returns = -bal('5010')
    opening_stock = stock_value(c, day_before(start)) if start else 0.0
    introduced = opening_stock_introduced(c, start, end)
    closing_stock = stock_value(c, end)
    cogs = r2(opening_stock + introduced + purchases - purchase_returns - closing_stock)
    net_sales = r2(sales - returns)
    gross = r2(net_sales - cogs)
    other_income, expenses = [], []
    for a in accounts:
        if a['code'] in ('4000', '4010', '5000', '5010'):
            continue
        m = mv.get(a['id'], {'debit': 0, 'credit': 0})
        if a['type'] == 'income':
            v = r2(m['credit'] - m['debit'])
            if v:
                other_income.append({'account_id': a['id'], 'code': a['code'], 'name': a['name'], 'amount': v})
        else:
            v = r2(m['debit'] - m['credit'])
            if v:
                expenses.append({'account_id': a['id'], 'code': a['code'], 'name': a['name'], 'amount': v})
    total_other = r2(sum(x['amount'] for x in other_income))
    total_exp = r2(sum(x['amount'] for x in expenses))
    return {'start': start, 'end': end, 'sales': r2(sales), 'sales_returns': r2(returns), 'net_sales': net_sales,
            'opening_stock': r2(opening_stock), 'opening_stock_introduced': introduced, 'purchases': r2(purchases),
            'purchase_returns': r2(purchase_returns), 'closing_stock': r2(closing_stock), 'cogs': cogs,
            'gross_profit': gross, 'other_income': other_income, 'total_other_income': total_other,
            'expenses': expenses, 'total_expenses': total_exp, 'net_profit': r2(gross + total_other - total_exp)}


def balance_sheet(c, as_of=None):
    mv = account_movements(c, None, as_of)
    accounts = rows(c, "SELECT * FROM accounts WHERE type IN ('asset','liability','equity') ORDER BY code")
    assets, liabilities, equity = [], [], []
    for a in accounts:
        m = mv.get(a['id'], {'debit': 0, 'credit': 0})
        b = r2(m['debit'] - m['credit'])
        if not b:
            continue
        row = {'account_id': a['id'], 'code': a['code'], 'name': a['name']}
        if a['type'] == 'asset':
            assets.append({**row, 'amount': b})
        elif a['type'] == 'liability':
            liabilities.append({**row, 'amount': -b})
        else:
            equity.append({**row, 'amount': -b})
    stock = stock_value(c, as_of)
    if stock:
        assets.append({'account_id': None, 'code': '1200', 'name': 'Stock in Hand (qty × valuation rate)', 'amount': stock})
    introduced = opening_stock_introduced(c, None, as_of)
    if introduced:
        equity.append({'account_id': None, 'code': '3050', 'name': 'Opening Stock (capital)', 'amount': introduced})
    profit = profit_and_loss(c, None, as_of)['net_profit']
    if profit:
        equity.append({'account_id': None, 'code': '3900', 'name': 'Accumulated Profit / (Loss)', 'amount': profit})
    ta = r2(sum(x['amount'] for x in assets))
    tl = r2(sum(x['amount'] for x in liabilities))
    te = r2(sum(x['amount'] for x in equity))
    return {'as_of': as_of, 'assets': assets, 'liabilities': liabilities, 'equity': equity,
            'total_assets': ta, 'total_liabilities': tl, 'total_equity': te,
            'balanced': abs(ta - tl - te) < 0.05, 'difference': r2(ta - tl - te)}


# ---------------------------------------------------------------- customers & suppliers
CUSTOMER_BALANCE_SQL = '''
SELECT c.id,
  {ob}
  + COALESCE((SELECT SUM(CASE s.kind WHEN 'sale' THEN s.total ELSE -s.total END) FROM sales s WHERE s.customer_id=c.id{d1}),0)
  - COALESCE((SELECT SUM(CASE p.direction WHEN 'in' THEN p.amount + p.tax_deducted ELSE -p.amount END) FROM payments p WHERE p.party_type='customer' AND p.customer_id=c.id{d2}),0) bal
FROM customers c'''

SUPPLIER_BALANCE_SQL = '''
SELECT s.id,
  {ob}
  + COALESCE((SELECT SUM(CASE x.kind WHEN 'purchase' THEN x.total ELSE -x.total END) FROM purchases x WHERE x.supplier_id=s.id{d1}),0)
  - COALESCE((SELECT SUM(CASE p.direction WHEN 'out' THEN p.amount ELSE -p.amount END) FROM payments p WHERE p.party_type='supplier' AND p.supplier_id=s.id{d2}),0) bal
FROM suppliers s'''


def customer_balances(c, as_of=None) -> dict[int, float]:
    if as_of:
        sql = CUSTOMER_BALANCE_SQL.format(ob='CASE WHEN c.opening_date<=? THEN c.opening_balance ELSE 0 END', d1=' AND s.date<=?', d2=' AND p.date<=?')
        data = rows(c, sql, (as_of, as_of, as_of))
    else:
        data = rows(c, CUSTOMER_BALANCE_SQL.format(ob='c.opening_balance', d1='', d2=''))
    return {r['id']: r2(r['bal']) for r in data}


def supplier_balances(c, as_of=None) -> dict[int, float]:
    if as_of:
        sql = SUPPLIER_BALANCE_SQL.format(ob='CASE WHEN s.opening_date<=? THEN s.opening_balance ELSE 0 END', d1=' AND x.date<=?', d2=' AND p.date<=?')
        data = rows(c, sql, (as_of, as_of, as_of))
    else:
        data = rows(c, SUPPLIER_BALANCE_SQL.format(ob='s.opening_balance', d1='', d2=''))
    return {r['id']: r2(r['bal']) for r in data}


def _items_summary(c, table, fk, doc_id, qty_col):
    if table == 'sale_lines':
        data = rows(c, 'SELECT p.name, l.pieces, l.kg, l.rate, l.rate_per FROM sale_lines l JOIN products p ON p.id=l.product_id WHERE l.sale_id=?', (doc_id,))
        parts = []
        for d in data:
            q = d['kg'] if d['rate_per'] == 'kg' else d['pieces']
            unit = 'kg' if d['rate_per'] == 'kg' else 'pcs'
            parts.append(f"{d['name']} {q:g} {unit} @ {d['rate']:g}")
        return '; '.join(parts)
    data = rows(c, 'SELECT p.name, l.qty, l.rate, p.unit FROM purchase_lines l JOIN products p ON p.id=l.product_id WHERE l.purchase_id=?', (doc_id,))
    return '; '.join(f"{d['name']} {d['qty']:g} {d['unit']} @ {d['rate']:g}" for d in data)


def customer_ledger(c, customer_id: int, start=None, end=None):
    cu = one(c, 'SELECT * FROM customers WHERE id=?', (customer_id,))
    entries = []
    if cu['opening_balance']:
        ob = cu['opening_balance']
        entries.append({'date': cu['opening_date'], 'type': 'Opening balance', 'ref': 'OPENING', 'description': 'Balance brought forward',
                        'debit': ob if ob > 0 else 0, 'credit': -ob if ob < 0 else 0, 'source': 'customer', 'source_id': cu['id'], 'order': 0})
    for s in rows(c, 'SELECT * FROM sales WHERE customer_id=? ORDER BY date, id', (customer_id,)):
        desc = _items_summary(c, 'sale_lines', 'sale_id', s['id'], 'pieces')
        if s['gst_amount']:
            desc += f" + GST {s['gst_rate']:g}%"
        if s['kind'] == 'sale':
            entries.append({'date': s['date'], 'type': 'Sale invoice', 'ref': s['invoice_no'], 'description': desc, 'debit': s['total'], 'credit': 0, 'source': 'sale', 'source_id': s['id'], 'order': 1})
        else:
            entries.append({'date': s['date'], 'type': 'Sales return', 'ref': s['invoice_no'], 'description': desc, 'debit': 0, 'credit': s['total'], 'source': 'sale', 'source_id': s['id'], 'order': 1})
    for p in rows(c, "SELECT p.*, a.name account FROM payments p JOIN accounts a ON a.id=p.account_id WHERE p.party_type='customer' AND p.customer_id=? ORDER BY p.date, p.id", (customer_id,)):
        desc = (p['description'] or '') + (f" ({p['account']})" if p['account'] else '')
        if p['direction'] == 'in':
            entries.append({'date': p['date'], 'type': 'Payment received', 'ref': p['reference'], 'description': desc.strip(), 'debit': 0, 'credit': p['amount'], 'source': 'payment', 'source_id': p['id'], 'order': 2})
            if p['tax_deducted']:
                # kept right after its receipt (same sort key, stable sort)
                entries.append({'date': p['date'], 'type': 'Income tax deducted', 'ref': p['reference'], 'description': 'Income tax deducted by customer on this payment',
                                'debit': 0, 'credit': p['tax_deducted'], 'source': 'payment', 'source_id': p['id'], 'order': 2})
        else:
            entries.append({'date': p['date'], 'type': 'Refund paid', 'ref': p['reference'], 'description': desc.strip(), 'debit': p['amount'], 'credit': 0, 'source': 'payment', 'source_id': p['id'], 'order': 2})
    return _ledger_rows(entries, start, end, {'party': cu})


def supplier_ledger(c, supplier_id: int, start=None, end=None):
    su = one(c, 'SELECT * FROM suppliers WHERE id=?', (supplier_id,))
    entries = []
    if su['opening_balance']:
        ob = su['opening_balance']
        entries.append({'date': su['opening_date'], 'type': 'Opening balance', 'ref': 'OPENING', 'description': 'Balance brought forward',
                        'debit': -ob if ob < 0 else 0, 'credit': ob if ob > 0 else 0, 'source': 'supplier', 'source_id': su['id'], 'order': 0})
    for s in rows(c, 'SELECT * FROM purchases WHERE supplier_id=? ORDER BY date, id', (supplier_id,)):
        desc = _items_summary(c, 'purchase_lines', 'purchase_id', s['id'], 'qty')
        if s['gst_amount']:
            desc += f" + GST {s['gst_rate']:g}%"
        if s['kind'] == 'purchase':
            entries.append({'date': s['date'], 'type': 'Purchase bill', 'ref': s['bill_no'], 'description': desc, 'debit': 0, 'credit': s['total'], 'source': 'purchase', 'source_id': s['id'], 'order': 1})
        else:
            entries.append({'date': s['date'], 'type': 'Purchase return', 'ref': s['bill_no'], 'description': desc, 'debit': s['total'], 'credit': 0, 'source': 'purchase', 'source_id': s['id'], 'order': 1})
    for p in rows(c, "SELECT p.*, a.name account FROM payments p JOIN accounts a ON a.id=p.account_id WHERE p.party_type='supplier' AND p.supplier_id=? ORDER BY p.date, p.id", (supplier_id,)):
        desc = (p['description'] or '') + (f" ({p['account']})" if p['account'] else '')
        if p['direction'] == 'out':
            entries.append({'date': p['date'], 'type': 'Payment made', 'ref': p['reference'], 'description': desc.strip(), 'debit': p['amount'], 'credit': 0, 'source': 'payment', 'source_id': p['id'], 'order': 2})
        else:
            entries.append({'date': p['date'], 'type': 'Refund received', 'ref': p['reference'], 'description': desc.strip(), 'debit': 0, 'credit': p['amount'], 'source': 'payment', 'source_id': p['id'], 'order': 2})
    # supplier balance = credit - debit (what we owe)
    return _ledger_rows(entries, start, end, {'party': su}, credit_positive=True)


def _ledger_rows(entries, start, end, extra, credit_positive=False):
    entries.sort(key=lambda e: (e['date'], e['order'], e['source_id']))
    sign = -1 if credit_positive else 1
    opening = 0.0
    out = []
    bal = 0.0
    for e in entries:
        delta = sign * (float(e['debit'] or 0) - float(e['credit'] or 0))
        if start and e['date'] < start:
            opening = r2(opening + delta)
            bal = opening
            continue
        if end and e['date'] > end:
            continue
        bal = r2(bal + delta)
        e = dict(e)
        e['balance'] = bal
        e.pop('order', None)
        out.append(e)
    return {**extra, 'opening': opening, 'rows': out, 'closing': r2(bal if out else opening),
            'total_debit': r2(sum(float(e['debit'] or 0) for e in out)), 'total_credit': r2(sum(float(e['credit'] or 0) for e in out))}


def invoice_status(c, customer_id: int | None = None, as_of: str | None = None) -> dict[int, dict]:
    """Allocate each customer's receipts/returns to invoices oldest-first (FIFO)."""
    d = as_of or '9999-12-31'
    out = {}
    custs = [customer_id] if customer_id else [r['id'] for r in rows(c, 'SELECT id FROM customers')]
    for cid in custs:
        cu = one(c, 'SELECT opening_balance, opening_date FROM customers WHERE id=?', (cid,))
        if not cu:
            continue
        credit = r2(scalar(c, "SELECT COALESCE(SUM(CASE direction WHEN 'in' THEN amount + tax_deducted ELSE -amount END),0) FROM payments WHERE party_type='customer' AND customer_id=? AND date<=?", (cid, d)))
        credit += r2(scalar(c, "SELECT COALESCE(SUM(total),0) FROM sales WHERE customer_id=? AND kind='return' AND date<=?", (cid, d)))
        ob = float(cu['opening_balance'] or 0) if cu['opening_date'] <= d else 0.0
        if ob < 0:
            credit += -ob
        elif ob > 0:
            used = min(credit, ob)
            credit -= used
        for s in rows(c, "SELECT id, total FROM sales WHERE customer_id=? AND kind='sale' AND date<=? ORDER BY date, id", (cid, d)):
            paid = min(max(credit, 0), s['total'])
            credit -= paid
            due = r2(s['total'] - paid)
            out[s['id']] = {'paid': r2(paid), 'due': due, 'status': 'Paid' if due <= 0.005 else ('Partly paid' if paid > 0.005 else 'Unpaid')}
    return out


def bill_status(c, supplier_id: int | None = None) -> dict[int, dict]:
    out = {}
    sups = [supplier_id] if supplier_id else [r['id'] for r in rows(c, 'SELECT id FROM suppliers')]
    for sid in sups:
        su = one(c, 'SELECT opening_balance FROM suppliers WHERE id=?', (sid,))
        if not su:
            continue
        credit = r2(scalar(c, "SELECT COALESCE(SUM(CASE direction WHEN 'out' THEN amount ELSE -amount END),0) FROM payments WHERE party_type='supplier' AND supplier_id=?", (sid,)))
        credit += r2(scalar(c, "SELECT COALESCE(SUM(total),0) FROM purchases WHERE supplier_id=? AND kind='return'", (sid,)))
        ob = float(su['opening_balance'] or 0)
        if ob < 0:
            credit += -ob
        elif ob > 0:
            credit -= min(credit, ob)
        for s in rows(c, "SELECT id, total FROM purchases WHERE supplier_id=? AND kind='purchase' ORDER BY date, id", (sid,)):
            paid = min(max(credit, 0), s['total'])
            credit -= paid
            due = r2(s['total'] - paid)
            out[s['id']] = {'paid': r2(paid), 'due': due, 'status': 'Paid' if due <= 0.005 else ('Partly paid' if paid > 0.005 else 'Unpaid')}
    return out


def money_balances(c, as_of=None):
    accts = rows(c, "SELECT * FROM accounts WHERE kind IN ('cash','bank') ORDER BY code")
    mv = account_movements(c, None, as_of)
    out = []
    for a in accts:
        m = mv.get(a['id'], {'debit': 0, 'credit': 0})
        out.append({'id': a['id'], 'code': a['code'], 'name': a['name'], 'kind': a['kind'], 'active': a['active'],
                    'balance': r2(m['debit'] - m['credit'])})
    return out


def production_kg(c, start: str, end: str) -> float:
    """Total kg produced in preform production = raw material (kg) consumed, or pieces × weight if set."""
    total = 0.0
    for p in rows(c, "SELECT pr.id, pr.qty, po.weight_grams, po.unit FROM productions pr JOIN products po ON po.id=pr.product_id WHERE pr.production_type='preform' AND pr.date BETWEEN ? AND ?", (start, end)):
        if p['unit'] == 'kg':
            total += p['qty']
        elif p['weight_grams']:
            total += p['qty'] * p['weight_grams'] / 1000
        else:
            total += scalar(c, "SELECT COALESCE(SUM(i.qty),0) FROM production_inputs i JOIN products r ON r.id=i.product_id WHERE i.production_id=? AND r.unit='kg'", (p['id'],))
    return r2(total)
