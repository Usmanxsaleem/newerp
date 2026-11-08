"""Shared helpers: validation, parsing, audit trail, period locks."""
from __future__ import annotations

import json
import re
from datetime import date, datetime

from fastapi import HTTPException

from .db import one, scalar


def bad(msg: str, code: int = 400):
    raise HTTPException(code, msg)


def r2(x) -> float:
    return round(float(x or 0) + 0.0, 2)


def r6(x) -> float:
    return round(float(x or 0) + 0.0, 6)


def text(v) -> str:
    return '' if v is None else ' '.join(str(v).split())


def num(v):
    """Parse numbers like '1,250.50', 'Rs 300', '(200)'. Returns None when blank/invalid."""
    if v is None or v == '':
        return None
    if isinstance(v, bool):
        return float(v)
    if isinstance(v, (int, float)):
        return float(v)
    t = str(v).strip().replace(',', '')
    for token in ('PKR', 'Rs.', 'Rs', 'rs'):
        t = t.replace(token, '')
    t = t.strip()
    if not t or t in ('-', '—', 'N/A', 'n/a'):
        return None
    neg = t.startswith('(') and t.endswith(')')
    if neg:
        t = t[1:-1]
    try:
        val = float(t)
    except ValueError:
        return None
    return -val if neg else val


def iso_date(v, field: str = 'Date', required: bool = True) -> str:
    if v is None or str(v).strip() == '':
        if required:
            bad(f'{field} is required.')
        return ''
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    s = str(v).strip()[:10]
    try:
        d = date.fromisoformat(s)
    except ValueError:
        bad(f'{field} "{v}" is not a valid date (use YYYY-MM-DD).')
    if d.year < 1990 or d.year > 2100:
        bad(f'{field} {s} is out of range.')
    return d.isoformat()


def parse_any_date(value, year_hint=None) -> str:
    """Lenient date parser for imports. Returns '' when it cannot parse."""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, (int, float)) and 20000 < float(value) < 80000:  # Excel serial date
        from datetime import timedelta
        return (date(1899, 12, 30) + timedelta(days=int(value))).isoformat()
    raw = text(value)
    if not raw:
        return ''
    m = re.fullmatch(r'(\d{1,2})[-\s/]([A-Za-z]{3,9})', raw)
    if m:
        year = int(year_hint or date.today().year)
        for fmt in ('%d-%b-%Y', '%d-%B-%Y'):
            try:
                return datetime.strptime(f'{m.group(1)}-{m.group(2)}-{year}', fmt).date().isoformat()
            except ValueError:
                pass
        return ''
    for fmt in ('%Y-%m-%d', '%d/%m/%Y', '%d-%m-%Y', '%d.%m.%Y', '%d-%b-%Y', '%d-%b-%y', '%d %b %Y', '%d %B %Y',
                '%d/%m/%y', '%Y/%m/%d', '%b %d, %Y', '%d-%B-%Y'):
        try:
            return datetime.strptime(raw, fmt).date().isoformat()
        except ValueError:
            pass
    try:
        return datetime.fromisoformat(raw).date().isoformat()
    except ValueError:
        return ''


def require_open(c, d: str) -> None:
    """Block changes inside a locked (closed) month."""
    if not d:
        return
    period = d[:7]
    if one(c, 'SELECT period FROM period_locks WHERE period=?', (period,)):
        bad(f'The month {period} is closed (locked). Unlock it from Reports & Closing before changing entries dated {d}.', 409)


def audit(c, action: str, entity: str, entity_id, summary: str = '', data=None) -> None:
    c.execute('INSERT INTO audit_log(action,entity,entity_id,summary,data_json) VALUES(?,?,?,?,?)',
              (action, entity, entity_id, summary[:500], json.dumps(data, default=str, ensure_ascii=False)[:20000] if data is not None else ''))


def money_account(c, account_id) -> dict:
    if not account_id:
        bad('Choose a Cash or Bank account.')
    acc = one(c, "SELECT * FROM accounts WHERE id=? AND kind IN ('cash','bank')", (int(account_id),))
    if not acc:
        bad('The selected cash/bank account was not found.')
    return acc


def default_cash_account(c) -> int:
    return int(scalar(c, "SELECT id FROM accounts WHERE code='1000'"))


def account_by_code(c, code: str) -> int:
    v = scalar(c, 'SELECT id FROM accounts WHERE code=?', (code,), None)
    if v is None:
        bad(f'System account {code} is missing.', 500)
    return int(v)


def exists(c, table: str, id_) -> dict:
    row = one(c, f'SELECT * FROM {table} WHERE id=?', (id_,))
    if not row:
        bad('Record not found. It may have been deleted already.', 404)
    return row


def next_number(c, table: str, column: str, prefix: str, where: str = '', args=()) -> str:
    """Next sequential document number such as INV-0042 for the given prefix."""
    pattern = re.compile(re.escape(prefix) + r'(\d+)$')
    best = 0
    sql = f'SELECT {column} FROM {table}' + (f' WHERE {where}' if where else '')
    for (val,) in c.execute(sql, args).fetchall():
        m = pattern.match(str(val or ''))
        if m:
            best = max(best, int(m.group(1)))
    return f'{prefix}{best + 1:04d}'
