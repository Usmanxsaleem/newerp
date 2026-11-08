"""Investors, partners, employees & payroll, factory assets."""
from __future__ import annotations

import calendar
import re
from datetime import date

from fastapi import APIRouter
from pydantic import BaseModel

from . import books
from .common import audit, bad, exists, iso_date, money_account, r2, r6, require_open, text
from .db import one, ro, rows, scalar, tx

router = APIRouter(prefix='/api')


def month_range(period: str):
    if not re.fullmatch(r'\d{4}-\d{2}', str(period or '')):
        bad('Choose a month (YYYY-MM).')
    try:
        y, m = int(period[:4]), int(period[5:7])
        last = calendar.monthrange(y, m)[1]
    except (ValueError, IndexError):
        bad('Choose a month (YYYY-MM).')
    return f'{y:04d}-{m:02d}-01', f'{y:04d}-{m:02d}-{last:02d}'


# ---------------------------------------------------------------- investors
class InvestorIn(BaseModel):
    name: str
    phone: str = ''
    share_per_kg: float = 0
    service_charge_per_kg: float = 0
    notes: str = ''
    active: bool = True


class InvestorEntryIn(BaseModel):
    date: str
    kind: str
    period: str = ''
    production_kg: float = 0
    rate: float = 0
    service_charges: float = 0
    amount: float = 0
    account_id: int | None = None
    notes: str = ''


def _investor_balance(c, iid):
    return r2(scalar(c, "SELECT COALESCE(SUM(CASE WHEN kind IN ('investment','share') THEN amount ELSE -amount END),0) FROM investor_entries WHERE investor_id=?", (iid,)))


@router.get('/investors')
def investors_list():
    with ro() as c:
        data = rows(c, 'SELECT * FROM investors ORDER BY name')
        for r in data:
            t = one(c, '''SELECT COALESCE(SUM(CASE kind WHEN 'investment' THEN amount END),0) invested,
                 COALESCE(SUM(CASE kind WHEN 'share' THEN amount END),0) shares,
                 COALESCE(SUM(CASE kind WHEN 'share' THEN service_charges END),0) service_charges,
                 COALESCE(SUM(CASE WHEN kind IN ('payment','withdrawal') THEN amount END),0) paid,
                 COALESCE(SUM(CASE kind WHEN 'share' THEN production_kg END),0) kg
                 FROM investor_entries WHERE investor_id=?''', (r['id'],))
            r.update({k: r2(v) for k, v in t.items()})
            r['balance'] = _investor_balance(c, r['id'])
        return data


@router.post('/investors')
def investor_create(x: InvestorIn):
    name = text(x.name)
    if not name:
        bad('Investor name is required.')
    if x.share_per_kg < 0 or x.service_charge_per_kg < 0:
        bad('Rates cannot be negative.')
    with tx() as c:
        if one(c, 'SELECT id FROM investors WHERE name=?', (name,)):
            bad('An investor with this name already exists.', 409)
        iid = c.execute('INSERT INTO investors(name,phone,share_per_kg,service_charge_per_kg,notes,active) VALUES(?,?,?,?,?,?)',
                        (name, text(x.phone), x.share_per_kg, x.service_charge_per_kg, x.notes, int(x.active))).lastrowid
        audit(c, 'create', 'investor', iid, name)
    return {'id': iid}


@router.put('/investors/{iid}')
def investor_update(iid: int, x: InvestorIn):
    name = text(x.name)
    if not name:
        bad('Investor name is required.')
    with tx() as c:
        exists(c, 'investors', iid)
        if one(c, 'SELECT id FROM investors WHERE name=? AND id<>?', (name, iid)):
            bad('Another investor already has this name.', 409)
        c.execute('UPDATE investors SET name=?,phone=?,share_per_kg=?,service_charge_per_kg=?,notes=?,active=? WHERE id=?',
                  (name, text(x.phone), x.share_per_kg, x.service_charge_per_kg, x.notes, int(x.active), iid))
        audit(c, 'update', 'investor', iid, name)
    return {'ok': True}


@router.delete('/investors/{iid}')
def investor_delete(iid: int):
    with tx() as c:
        old = exists(c, 'investors', iid)
        if scalar(c, 'SELECT COUNT(*) FROM investor_entries WHERE investor_id=?', (iid,)):
            bad('This investor has entries. Delete the entries first or mark the investor Inactive.', 409)
        c.execute('DELETE FROM investors WHERE id=?', (iid,))
        audit(c, 'delete', 'investor', iid, old['name'])
    return {'ok': True}


@router.get('/investors/{iid}/calculate')
def investor_calculate(iid: int, period: str):
    """Share = production (kg) × share rate per kg − service charges."""
    start, end = month_range(period)
    with ro() as c:
        inv = exists(c, 'investors', iid)
        kg = books.production_kg(c, start, end)
        already = rows(c, "SELECT id, date, amount FROM investor_entries WHERE investor_id=? AND kind='share' AND period=?", (iid, period))
    gross = r2(kg * inv['share_per_kg'])
    sc = r2(kg * inv['service_charge_per_kg'])
    return {'period': period, 'date': end, 'production_kg': kg, 'rate': inv['share_per_kg'], 'gross': gross,
            'service_charges': sc, 'amount': r2(gross - sc), 'already_recorded': already}


def _entry_values(c, iid, x: InvestorEntryIn):
    d = iso_date(x.date)
    if x.kind not in ('investment', 'share', 'payment', 'withdrawal'):
        bad('Invalid entry type.')
    period = text(x.period)
    if x.kind == 'share':
        if x.production_kg < 0 or x.rate < 0 or x.service_charges < 0:
            bad('Values cannot be negative.')
        gross = r2(r6(x.production_kg) * r6(x.rate))
        sc = r2(x.service_charges)
        if sc > gross + 0.005:
            bad('Service charges cannot be more than the gross share.')
        amount = r2(gross - sc)
        account = None
        period = period or d[:7]
    else:
        gross, sc = 0.0, 0.0
        amount = r2(x.amount)
        if amount <= 0:
            bad('Amount must be more than zero.')
        money_account(c, x.account_id)
        account = x.account_id
    return d, period, gross, sc, amount, account


@router.get('/investors/{iid}/ledger')
def investor_ledger(iid: int):
    with ro() as c:
        inv = exists(c, 'investors', iid)
        data = rows(c, 'SELECT e.*, a.name account FROM investor_entries e LEFT JOIN accounts a ON a.id=e.account_id WHERE e.investor_id=? ORDER BY e.date, e.id', (iid,))
    bal = 0.0
    for r in data:
        cr = r['amount'] if r['kind'] in ('investment', 'share') else 0
        dr = r['amount'] if r['kind'] in ('payment', 'withdrawal') else 0
        bal = r2(bal + cr - dr)
        r.update({'credit': cr, 'debit': dr, 'balance': bal})
    return {'investor': inv, 'rows': data, 'closing': bal}


@router.post('/investors/{iid}/entries')
def investor_entry_create(iid: int, x: InvestorEntryIn):
    with tx() as c:
        inv = exists(c, 'investors', iid)
        d, period, gross, sc, amount, account = _entry_values(c, iid, x)
        require_open(c, d)
        eid = c.execute('INSERT INTO investor_entries(investor_id,date,kind,period,production_kg,rate,gross,service_charges,amount,account_id,notes) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                        (iid, d, x.kind, period, r6(x.production_kg) if x.kind == 'share' else 0, r6(x.rate) if x.kind == 'share' else 0, gross, sc, amount, account, x.notes)).lastrowid
        audit(c, 'create', 'investor-entry', eid, f"{inv['name']} {x.kind} {amount:,.2f}", x.model_dump())
    return {'id': eid, 'amount': amount}


@router.put('/investor-entries/{eid}')
def investor_entry_update(eid: int, x: InvestorEntryIn):
    with tx() as c:
        old = exists(c, 'investor_entries', eid)
        require_open(c, old['date'])
        d, period, gross, sc, amount, account = _entry_values(c, old['investor_id'], x)
        require_open(c, d)
        c.execute('UPDATE investor_entries SET date=?,kind=?,period=?,production_kg=?,rate=?,gross=?,service_charges=?,amount=?,account_id=?,notes=? WHERE id=?',
                  (d, x.kind, period, r6(x.production_kg) if x.kind == 'share' else 0, r6(x.rate) if x.kind == 'share' else 0, gross, sc, amount, account, x.notes, eid))
        audit(c, 'update', 'investor-entry', eid, f"{old['amount']:,.2f} → {amount:,.2f}", {'before': old, 'after': x.model_dump()})
    return {'ok': True}


@router.delete('/investor-entries/{eid}')
def investor_entry_delete(eid: int):
    with tx() as c:
        old = exists(c, 'investor_entries', eid)
        require_open(c, old['date'])
        c.execute('DELETE FROM investor_entries WHERE id=?', (eid,))
        audit(c, 'delete', 'investor-entry', eid, f"{old['kind']} {old['amount']:,.2f}", old)
    return {'ok': True}


# ---------------------------------------------------------------- partners
class PartnerIn(BaseModel):
    name: str
    phone: str = ''
    share_percent: float = 0
    join_date: str = ''
    notes: str = ''
    active: bool = True
    initial_investment: float = 0
    initial_account_id: int | None = None


class PartnerEntryIn(BaseModel):
    date: str
    kind: str
    amount: float
    period: str = ''
    account_id: int | None = None
    notes: str = ''


def _partner_totals(c, pid):
    t = one(c, '''SELECT COALESCE(SUM(CASE kind WHEN 'investment' THEN amount END),0) investment,
               COALESCE(SUM(CASE kind WHEN 'profit' THEN amount END),0) profit,
               COALESCE(SUM(CASE kind WHEN 'loss' THEN amount END),0) loss,
               COALESCE(SUM(CASE kind WHEN 'drawing' THEN amount END),0) drawings
               FROM partner_entries WHERE partner_id=?''', (pid,))
    t = {k: r2(v) for k, v in t.items()}
    t['balance'] = r2(t['investment'] + t['profit'] - t['loss'] - t['drawings'])
    return t


@router.get('/partners')
def partners_list():
    with ro() as c:
        data = rows(c, 'SELECT * FROM partners ORDER BY name')
        for r in data:
            r.update(_partner_totals(c, r['id']))
    return data


@router.post('/partners')
def partner_create(x: PartnerIn):
    name = text(x.name)
    if not name:
        bad('Partner name is required.')
    if not 0 <= x.share_percent <= 100:
        bad('Profit share must be between 0 and 100%.')
    jd = iso_date(x.join_date, 'Joining date', required=False) or date.today().isoformat()
    with tx() as c:
        if one(c, 'SELECT id FROM partners WHERE name=?', (name,)):
            bad('A partner with this name already exists.', 409)
        total = r2(scalar(c, 'SELECT COALESCE(SUM(share_percent),0) FROM partners WHERE active=1') + x.share_percent)
        if total > 100.0001:
            bad(f'Total partner share would be {total:g}%. It cannot be more than 100%.')
        pid = c.execute('INSERT INTO partners(name,phone,share_percent,join_date,notes,active) VALUES(?,?,?,?,?,?)', (name, text(x.phone), x.share_percent, jd, x.notes, int(x.active))).lastrowid
        if r2(x.initial_investment) > 0:
            require_open(c, jd)
            if x.initial_account_id:
                money_account(c, x.initial_account_id)
            c.execute('INSERT INTO partner_entries(partner_id,date,kind,amount,account_id,notes) VALUES(?,?,?,?,?,?)', (pid, jd, 'investment', r2(x.initial_investment), x.initial_account_id, 'Initial investment'))
        audit(c, 'create', 'partner', pid, name, x.model_dump())
    return {'id': pid}


@router.put('/partners/{pid}')
def partner_update(pid: int, x: PartnerIn):
    name = text(x.name)
    if not name:
        bad('Partner name is required.')
    if not 0 <= x.share_percent <= 100:
        bad('Profit share must be between 0 and 100%.')
    jd = iso_date(x.join_date, 'Joining date', required=False) or date.today().isoformat()
    with tx() as c:
        exists(c, 'partners', pid)
        if one(c, 'SELECT id FROM partners WHERE name=? AND id<>?', (name, pid)):
            bad('Another partner already has this name.', 409)
        total = r2(scalar(c, 'SELECT COALESCE(SUM(share_percent),0) FROM partners WHERE active=1 AND id<>?', (pid,)) + (x.share_percent if x.active else 0))
        if total > 100.0001:
            bad(f'Total partner share would be {total:g}%. It cannot be more than 100%.')
        c.execute('UPDATE partners SET name=?,phone=?,share_percent=?,join_date=?,notes=?,active=? WHERE id=?', (name, text(x.phone), x.share_percent, jd, x.notes, int(x.active), pid))
        audit(c, 'update', 'partner', pid, name, x.model_dump())
    return {'ok': True}


@router.delete('/partners/{pid}')
def partner_delete(pid: int):
    with tx() as c:
        old = exists(c, 'partners', pid)
        if scalar(c, 'SELECT COUNT(*) FROM partner_entries WHERE partner_id=?', (pid,)):
            bad('This partner has entries. Delete them first or mark the partner Inactive.', 409)
        c.execute('DELETE FROM partners WHERE id=?', (pid,))
        audit(c, 'delete', 'partner', pid, old['name'])
    return {'ok': True}


@router.get('/partners/{pid}/ledger')
def partner_ledger(pid: int):
    with ro() as c:
        p = exists(c, 'partners', pid)
        data = rows(c, 'SELECT e.*, a.name account FROM partner_entries e LEFT JOIN accounts a ON a.id=e.account_id WHERE e.partner_id=? ORDER BY e.date, e.id', (pid,))
        totals = _partner_totals(c, pid)
    bal = 0.0
    monthly: dict[str, dict] = {}
    for r in data:
        inv = r['amount'] if r['kind'] == 'investment' else 0
        prof = r['amount'] if r['kind'] == 'profit' else (-r['amount'] if r['kind'] == 'loss' else 0)
        draw = r['amount'] if r['kind'] == 'drawing' else 0
        bal = r2(bal + inv + prof - draw)
        r.update({'investment': inv, 'profit': prof, 'drawing': draw, 'balance': bal})
        m = monthly.setdefault(r['date'][:7], {'month': r['date'][:7], 'investment': 0.0, 'profit': 0.0, 'drawing': 0.0})
        m['investment'] = r2(m['investment'] + inv)
        m['profit'] = r2(m['profit'] + prof)
        m['drawing'] = r2(m['drawing'] + draw)
        m['balance'] = bal
    return {'partner': p, 'rows': data, 'monthly': list(monthly.values()), 'totals': totals, 'closing': bal}


def _partner_entry_values(c, x: PartnerEntryIn):
    d = iso_date(x.date)
    if x.kind not in ('investment', 'profit', 'loss', 'drawing'):
        bad('Invalid entry type.')
    if r2(x.amount) <= 0:
        bad('Amount must be more than zero.')
    acc = None
    if x.kind == 'drawing' and not x.account_id:
        bad('Choose the cash / bank account the drawing was paid from.')
    if x.kind in ('investment', 'drawing') and x.account_id:
        money_account(c, x.account_id)
        acc = x.account_id
    return d, acc


@router.post('/partners/{pid}/entries')
def partner_entry_create(pid: int, x: PartnerEntryIn):
    with tx() as c:
        p = exists(c, 'partners', pid)
        d, acc = _partner_entry_values(c, x)
        require_open(c, d)
        eid = c.execute('INSERT INTO partner_entries(partner_id,date,kind,period,amount,account_id,notes) VALUES(?,?,?,?,?,?,?)',
                        (pid, d, x.kind, text(x.period) or (d[:7] if x.kind in ('profit', 'loss') else ''), r2(x.amount), acc, x.notes)).lastrowid
        audit(c, 'create', 'partner-entry', eid, f"{p['name']} {x.kind} {r2(x.amount):,.2f}", x.model_dump())
    return {'id': eid}


@router.put('/partner-entries/{eid}')
def partner_entry_update(eid: int, x: PartnerEntryIn):
    with tx() as c:
        old = exists(c, 'partner_entries', eid)
        require_open(c, old['date'])
        d, acc = _partner_entry_values(c, x)
        require_open(c, d)
        c.execute('UPDATE partner_entries SET date=?,kind=?,period=?,amount=?,account_id=?,notes=? WHERE id=?',
                  (d, x.kind, text(x.period) or old['period'] or (d[:7] if x.kind in ('profit', 'loss') else ''), r2(x.amount), acc, x.notes, eid))
        audit(c, 'update', 'partner-entry', eid, f"{old['amount']:,.2f} → {r2(x.amount):,.2f}", {'before': old, 'after': x.model_dump()})
    return {'ok': True}


@router.delete('/partner-entries/{eid}')
def partner_entry_delete(eid: int):
    with tx() as c:
        old = exists(c, 'partner_entries', eid)
        require_open(c, old['date'])
        c.execute('DELETE FROM partner_entries WHERE id=?', (eid,))
        audit(c, 'delete', 'partner-entry', eid, f"{old['kind']} {old['amount']:,.2f}", old)
    return {'ok': True}


@router.get('/partners-profit/preview')
def partner_profit_preview(period: str):
    start, end = month_range(period)
    with ro() as c:
        pl = books.profit_and_loss(c, start, end)
        partners = rows(c, 'SELECT * FROM partners WHERE active=1 ORDER BY name')
        existing = rows(c, "SELECT e.*, p.name partner FROM partner_entries e JOIN partners p ON p.id=e.partner_id WHERE e.kind IN ('profit','loss') AND e.period=?", (period,))
    profit = pl['net_profit']
    shares = [{'partner_id': p['id'], 'name': p['name'], 'share_percent': p['share_percent'], 'amount': r2(profit * p['share_percent'] / 100)} for p in partners]
    return {'period': period, 'date': end, 'net_profit': profit, 'pl': pl, 'shares': shares,
            'total_percent': r2(sum(p['share_percent'] for p in partners)), 'already_distributed': existing}


class DistributeIn(BaseModel):
    period: str
    date: str = ''
    net_profit: float
    replace: bool = False


@router.post('/partners-profit/distribute')
def partner_profit_distribute(x: DistributeIn):
    start, end = month_range(x.period)
    d = iso_date(x.date or end)
    with tx() as c:
        require_open(c, d)
        existing = rows(c, "SELECT * FROM partner_entries WHERE kind IN ('profit','loss') AND period=?", (x.period,))
        if existing and not x.replace:
            bad(f'Profit for {x.period} has already been distributed. Choose "Replace" to redo it.', 409)
        for e in existing:
            require_open(c, e['date'])
        c.execute("DELETE FROM partner_entries WHERE kind IN ('profit','loss') AND period=?", (x.period,))
        partners = rows(c, 'SELECT * FROM partners WHERE active=1 AND share_percent>0')
        if not partners:
            bad('Add partners with a profit share % first.')
        created = []
        for p in partners:
            amt = r2(x.net_profit * p['share_percent'] / 100)
            if not amt:
                continue
            kind = 'profit' if amt > 0 else 'loss'
            eid = c.execute('INSERT INTO partner_entries(partner_id,date,kind,period,amount,notes) VALUES(?,?,?,?,?,?)',
                            (p['id'], d, kind, x.period, abs(amt), f"{'Profit' if amt > 0 else 'Loss'} share {p['share_percent']:g}% of {x.period} net {'profit' if x.net_profit >= 0 else 'loss'} {x.net_profit:,.2f}")).lastrowid
            created.append({'id': eid, 'partner': p['name'], 'amount': amt})
        audit(c, 'create', 'profit-distribution', None, f'{x.period}: {x.net_profit:,.2f}', {'shares': created})
    return {'ok': True, 'entries': created}


# ---------------------------------------------------------------- employees & payroll
class EmployeeIn(BaseModel):
    name: str
    role: str = ''
    phone: str = ''
    cnic: str = ''
    monthly_salary: float = 0
    join_date: str = ''
    notes: str = ''
    active: bool = True


@router.get('/employees')
def employees_list():
    with ro() as c:
        data = rows(c, 'SELECT * FROM employees ORDER BY name')
        for e in data:
            t = one(c, 'SELECT COALESCE(SUM(net),0) earned, COALESCE(SUM(paid),0) paid, MAX(period) last_period FROM payroll WHERE employee_id=?', (e['id'],))
            later = scalar(c, 'SELECT COALESCE(SUM(amount),0) FROM salary_payments WHERE employee_id=?', (e['id'],))
            e['earned'] = r2(t['earned'])
            e['paid'] = r2(t['paid'] + later)
            e['outstanding'] = r2(e['earned'] - e['paid'])
            e['last_period'] = t['last_period'] or ''
    return data


@router.post('/employees')
def employee_create(x: EmployeeIn):
    name = text(x.name)
    if not name:
        bad('Employee name is required.')
    with tx() as c:
        if one(c, 'SELECT id FROM employees WHERE name=?', (name,)):
            bad('An employee with this name already exists.', 409)
        eid = c.execute('INSERT INTO employees(name,role,phone,cnic,monthly_salary,join_date,notes,active) VALUES(?,?,?,?,?,?,?,?)',
                        (name, text(x.role), text(x.phone), text(x.cnic), r2(x.monthly_salary), iso_date(x.join_date, 'Joining date', False), x.notes, int(x.active))).lastrowid
        audit(c, 'create', 'employee', eid, name)
    return {'id': eid}


@router.put('/employees/{eid}')
def employee_update(eid: int, x: EmployeeIn):
    name = text(x.name)
    if not name:
        bad('Employee name is required.')
    with tx() as c:
        exists(c, 'employees', eid)
        if one(c, 'SELECT id FROM employees WHERE name=? AND id<>?', (name, eid)):
            bad('Another employee already has this name.', 409)
        c.execute('UPDATE employees SET name=?,role=?,phone=?,cnic=?,monthly_salary=?,join_date=?,notes=?,active=? WHERE id=?',
                  (name, text(x.role), text(x.phone), text(x.cnic), r2(x.monthly_salary), iso_date(x.join_date, 'Joining date', False), x.notes, int(x.active), eid))
        audit(c, 'update', 'employee', eid, name)
    return {'ok': True}


@router.delete('/employees/{eid}')
def employee_delete(eid: int):
    with tx() as c:
        old = exists(c, 'employees', eid)
        if scalar(c, 'SELECT (SELECT COUNT(*) FROM payroll WHERE employee_id=?)+(SELECT COUNT(*) FROM salary_payments WHERE employee_id=?)', (eid, eid)):
            bad('This employee has salary records. Mark them Inactive instead.', 409)
        c.execute('DELETE FROM employees WHERE id=?', (eid,))
        audit(c, 'delete', 'employee', eid, old['name'])
    return {'ok': True}


class PayrollIn(BaseModel):
    date: str
    period: str
    employee_id: int
    basic: float = 0
    allowances: float = 0
    deductions: float = 0
    paid: float = 0
    account_id: int | None = None
    notes: str = ''


def _payroll_values(c, x: PayrollIn):
    d = iso_date(x.date)
    month_range(text(x.period))
    if not re.fullmatch(r'\d{4}-\d{2}', text(x.period)):
        bad('Choose the salary month.')
    if not one(c, 'SELECT id FROM employees WHERE id=?', (x.employee_id,)):
        bad('Choose an employee.')
    for label, v in (('Basic salary', x.basic), ('Allowances', x.allowances), ('Deductions', x.deductions), ('Paid', x.paid)):
        if v < 0:
            bad(f'{label} cannot be negative.')
    net = r2(x.basic + x.allowances - x.deductions)
    if net < 0:
        bad('Deductions cannot be more than salary plus allowances.')
    if r2(x.paid) > net + 0.005:
        bad('Paid amount cannot be more than the net salary.')
    if r2(x.paid) > 0:
        money_account(c, x.account_id)
    return d, net


@router.get('/payroll')
def payroll_list(start: str = '', end: str = '', period: str = '', employee_id: int | None = None):
    with ro() as c:
        sql = 'SELECT p.*, e.name employee, e.role, a.name account FROM payroll p JOIN employees e ON e.id=p.employee_id LEFT JOIN accounts a ON a.id=p.account_id WHERE 1=1'
        args = []
        for col, val in (('p.date>=', start), ('p.date<=', end), ('p.period=', period)):
            if val:
                sql += f' AND {col}?'
                args.append(val)
        if employee_id:
            sql += ' AND p.employee_id=?'
            args.append(employee_id)
        data = rows(c, sql + ' ORDER BY p.period DESC, e.name', args)
    for r in data:
        r['outstanding'] = r2(r['net'] - r['paid'])
    return data


@router.post('/payroll')
def payroll_create(x: PayrollIn):
    with tx() as c:
        d, net = _payroll_values(c, x)
        require_open(c, d)
        pid = c.execute('INSERT INTO payroll(date,period,employee_id,basic,allowances,deductions,net,paid,account_id,notes) VALUES(?,?,?,?,?,?,?,?,?,?)',
                        (d, text(x.period), x.employee_id, r2(x.basic), r2(x.allowances), r2(x.deductions), net, r2(x.paid), x.account_id if r2(x.paid) else None, x.notes)).lastrowid
        audit(c, 'create', 'payroll', pid, f'{x.period} {net:,.2f}', x.model_dump())
    return {'id': pid}


@router.put('/payroll/{pid}')
def payroll_update(pid: int, x: PayrollIn):
    with tx() as c:
        old = exists(c, 'payroll', pid)
        require_open(c, old['date'])
        d, net = _payroll_values(c, x)
        require_open(c, d)
        for emp in {old['employee_id'], x.employee_id}:
            unpaid = scalar(c, 'SELECT COALESCE(SUM(net-paid),0) FROM payroll WHERE employee_id=? AND id<>?', (emp, pid)) + (net - r2(x.paid) if emp == x.employee_id else 0)
            if unpaid + 0.005 < scalar(c, 'SELECT COALESCE(SUM(amount),0) FROM salary_payments WHERE employee_id=?', (emp,)):
                bad('Later salary payments already cover this amount. Delete or reduce those payments first (Payroll → Salary payments).')
        c.execute('UPDATE payroll SET date=?,period=?,employee_id=?,basic=?,allowances=?,deductions=?,net=?,paid=?,account_id=?,notes=? WHERE id=?',
                  (d, text(x.period), x.employee_id, r2(x.basic), r2(x.allowances), r2(x.deductions), net, r2(x.paid), x.account_id if r2(x.paid) else None, x.notes, pid))
        audit(c, 'update', 'payroll', pid, f"{old['net']:,.2f} → {net:,.2f}", {'before': old, 'after': x.model_dump()})
    return {'ok': True}


@router.delete('/payroll/{pid}')
def payroll_delete(pid: int):
    with tx() as c:
        old = exists(c, 'payroll', pid)
        require_open(c, old['date'])
        c.execute('DELETE FROM payroll WHERE id=?', (pid,))
        if scalar(c, 'SELECT COALESCE(SUM(net-paid),0) FROM payroll WHERE employee_id=?', (old['employee_id'],)) + 0.005 < scalar(c, 'SELECT COALESCE(SUM(amount),0) FROM salary_payments WHERE employee_id=?', (old['employee_id'],)):
            bad('Later salary payments were made against this salary. Delete those payments first (Payroll → Salary payments).')
        audit(c, 'delete', 'payroll', pid, f"{old['period']} {old['net']:,.2f}", old)
    return {'ok': True}


class PayrollRunIn(BaseModel):
    period: str
    date: str = ''
    pay_now: bool = True
    account_id: int | None = None


@router.post('/payroll/generate')
def payroll_generate(x: PayrollRunIn):
    """Create salary entries for every active employee who has none for the month."""
    start, end = month_range(x.period)
    d = iso_date(x.date or end)
    with tx() as c:
        require_open(c, d)
        if x.pay_now:
            money_account(c, x.account_id)
        made = 0
        for e in rows(c, 'SELECT * FROM employees WHERE active=1 AND monthly_salary>0'):
            if one(c, 'SELECT id FROM payroll WHERE employee_id=? AND period=?', (e['id'], x.period)):
                continue
            net = r2(e['monthly_salary'])
            c.execute('INSERT INTO payroll(date,period,employee_id,basic,allowances,deductions,net,paid,account_id,notes) VALUES(?,?,?,?,0,0,?,?,?,?)',
                      (d, x.period, e['id'], net, net, net if x.pay_now else 0, x.account_id if x.pay_now else None, 'Monthly salary'))
            made += 1
        audit(c, 'create', 'payroll-run', None, f'{x.period}: {made} salaries')
    return {'created': made}


# ---------------------------------------------------------------- salary paid later
class SalaryPaymentIn(BaseModel):
    date: str
    employee_id: int
    amount: float
    account_id: int
    notes: str = ''


def _salary_payment_values(c, x: SalaryPaymentIn, own_id=None):
    d = iso_date(x.date)
    if not one(c, 'SELECT id FROM employees WHERE id=?', (x.employee_id,)):
        bad('Choose an employee.')
    if r2(x.amount) <= 0:
        bad('Amount must be more than zero.')
    money_account(c, x.account_id)
    unpaid = r2(scalar(c, 'SELECT COALESCE(SUM(net-paid),0) FROM payroll WHERE employee_id=?', (x.employee_id,))
                - scalar(c, 'SELECT COALESCE(SUM(amount),0) FROM salary_payments WHERE employee_id=? AND id<>?', (x.employee_id, own_id or 0)))
    if r2(x.amount) > unpaid + 0.005:
        bad(f'Only Rs {unpaid:,.2f} salary is unpaid for this employee. For an advance, enter it as a deduction in next month\'s salary.')
    return d


@router.get('/salary-payments')
def salary_payments_list():
    with ro() as c:
        return rows(c, 'SELECT sp.*, e.name employee, a.name account FROM salary_payments sp JOIN employees e ON e.id=sp.employee_id JOIN accounts a ON a.id=sp.account_id ORDER BY sp.date DESC, sp.id DESC')


@router.post('/salary-payments')
def salary_payment_create(x: SalaryPaymentIn):
    with tx() as c:
        d = _salary_payment_values(c, x)
        require_open(c, d)
        sid = c.execute('INSERT INTO salary_payments(date,employee_id,amount,account_id,notes) VALUES(?,?,?,?,?)', (d, x.employee_id, r2(x.amount), x.account_id, x.notes)).lastrowid
        audit(c, 'create', 'salary-payment', sid, f'{r2(x.amount):,.2f}', x.model_dump())
    return {'id': sid}


@router.put('/salary-payments/{sid}')
def salary_payment_update(sid: int, x: SalaryPaymentIn):
    with tx() as c:
        old = exists(c, 'salary_payments', sid)
        require_open(c, old['date'])
        d = _salary_payment_values(c, x, sid)
        require_open(c, d)
        c.execute('UPDATE salary_payments SET date=?,employee_id=?,amount=?,account_id=?,notes=? WHERE id=?', (d, x.employee_id, r2(x.amount), x.account_id, x.notes, sid))
        audit(c, 'update', 'salary-payment', sid, '', {'before': old, 'after': x.model_dump()})
    return {'ok': True}


@router.delete('/salary-payments/{sid}')
def salary_payment_delete(sid: int):
    with tx() as c:
        old = exists(c, 'salary_payments', sid)
        require_open(c, old['date'])
        c.execute('DELETE FROM salary_payments WHERE id=?', (sid,))
        audit(c, 'delete', 'salary-payment', sid, f"{old['amount']:,.2f}", old)
    return {'ok': True}


# ---------------------------------------------------------------- factory assets
class AssetIn(BaseModel):
    name: str
    asset_type: str = ''
    purchase_date: str
    cost: float = 0
    current_value: float = 0
    funding: str = 'opening'
    account_id: int | None = None
    notes: str = ''


def _asset_values(c, x: AssetIn):
    if not text(x.name):
        bad('Asset name is required.')
    d = iso_date(x.purchase_date, 'Purchase date')
    if x.cost < 0 or x.current_value < 0:
        bad('Values cannot be negative.')
    if x.funding not in ('opening', 'paid'):
        bad('Choose how the asset was paid for.')
    if x.funding == 'paid':
        money_account(c, x.account_id)
    return d


@router.get('/assets')
def assets_list():
    with ro() as c:
        data = rows(c, 'SELECT a.*, ac.name account FROM assets a LEFT JOIN accounts ac ON ac.id=a.account_id ORDER BY a.purchase_date DESC, a.id DESC')
    return data


@router.post('/assets')
def asset_create(x: AssetIn):
    with tx() as c:
        d = _asset_values(c, x)
        require_open(c, d)
        aid = c.execute('INSERT INTO assets(name,asset_type,purchase_date,cost,current_value,funding,account_id,notes) VALUES(?,?,?,?,?,?,?,?)',
                        (text(x.name), text(x.asset_type), d, r2(x.cost), r2(x.current_value or x.cost), x.funding, x.account_id if x.funding == 'paid' else None, x.notes)).lastrowid
        audit(c, 'create', 'asset', aid, text(x.name), x.model_dump())
    return {'id': aid}


@router.put('/assets/{aid}')
def asset_update(aid: int, x: AssetIn):
    with tx() as c:
        old = exists(c, 'assets', aid)
        d = _asset_values(c, x)
        if r2(old['cost']) != r2(x.cost) or old['purchase_date'] != d or old['funding'] != x.funding or (old['account_id'] or None) != (x.account_id if x.funding == 'paid' else None):
            require_open(c, old['purchase_date'])
            require_open(c, d)
        c.execute('UPDATE assets SET name=?,asset_type=?,purchase_date=?,cost=?,current_value=?,funding=?,account_id=?,notes=? WHERE id=?',
                  (text(x.name), text(x.asset_type), d, r2(x.cost), r2(x.current_value), x.funding, x.account_id if x.funding == 'paid' else None, x.notes, aid))
        audit(c, 'update', 'asset', aid, text(x.name), {'before': old, 'after': x.model_dump()})
    return {'ok': True}


@router.delete('/assets/{aid}')
def asset_delete(aid: int):
    with tx() as c:
        old = exists(c, 'assets', aid)
        require_open(c, old['purchase_date'])
        c.execute('DELETE FROM assets WHERE id=?', (aid,))
        audit(c, 'delete', 'asset', aid, old['name'], old)
    return {'ok': True}
