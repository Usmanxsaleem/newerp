"""Database location, connections, schema and backups.

Design rules that keep the client's data safe:
* Every write request runs inside ONE transaction (``tx()``). Either everything a
  request changes is saved, or nothing is. There are no half-saved invoices.
* SQLite runs in WAL mode with ``synchronous=FULL`` so a committed save survives
  a power cut or the window being closed.
* The general ledger and the stock ledger are SQL VIEWS computed from the source
  documents (invoices, receipts, production...). They can never drift out of sync
  with the documents, and editing a document automatically corrects the books.
* Automatic backups are taken on start-up, on shutdown and before risky actions.
"""
from __future__ import annotations

import os
import shutil
import sqlite3
import sys
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

APP_NAME = 'NewERP'
ROOT = Path(__file__).resolve().parent.parent
BUNDLE_ROOT = Path(getattr(sys, '_MEIPASS', ROOT))
FRONT = BUNDLE_ROOT / 'frontend'
DESKTOP = bool(getattr(sys, 'frozen', False) or os.environ.get('ERP_DESKTOP'))


def _user_data_dir() -> Path:
    if sys.platform.startswith('win'):
        base = Path(os.environ.get('LOCALAPPDATA') or (Path.home() / 'AppData' / 'Local'))
    elif sys.platform == 'darwin':
        base = Path.home() / 'Library' / 'Application Support'
    else:
        base = Path(os.environ.get('XDG_DATA_HOME') or (Path.home() / '.local' / 'share'))
    return base / APP_NAME


def _resolve_data_dir() -> Path:
    if os.environ.get('ERP_DATA_DIR'):
        return Path(os.environ['ERP_DATA_DIR'])
    if DESKTOP:
        return _user_data_dir()
    return ROOT / 'data'


DATA_DIR = _resolve_data_dir()
DB_PATH = Path(os.environ.get('ERP_DB_PATH') or (DATA_DIR / 'newerp.db')).resolve()
LOG_DIR = DB_PATH.parent / 'logs'


def documents_dir() -> Path | None:
    """The user's real Documents folder (also when Windows redirects it to OneDrive)."""
    if sys.platform.startswith('win'):
        try:
            import ctypes
            from ctypes import wintypes
            from uuid import UUID

            class GUID(ctypes.Structure):
                _fields_ = [('Data1', wintypes.DWORD), ('Data2', wintypes.WORD), ('Data3', wintypes.WORD), ('Data4', ctypes.c_ubyte * 8)]
            u = UUID('{FDD39AD0-238F-46AF-ADB4-6C85480369C7}')  # FOLDERID_Documents
            g = GUID(u.fields[0], u.fields[1], u.fields[2], (ctypes.c_ubyte * 8)(*u.bytes[8:]))
            ptr = ctypes.c_wchar_p()
            if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(ptr)) == 0:
                path = Path(ptr.value)
                ctypes.windll.ole32.CoTaskMemFree(ptr)
                return path
        except Exception:
            pass
    docs = Path.home() / 'Documents'
    return docs if docs.exists() else None


def _visible_dir(env: str, name: str, fallback: Path) -> Path:
    if os.environ.get(env):
        return Path(os.environ[env])
    if DESKTOP and not os.environ.get('ERP_DATA_DIR'):
        docs = documents_dir()
        if docs:
            return docs / f'{APP_NAME} {name}'
    return fallback


# In the desktop app backups and exports live in Documents so the client can find and copy them.
BACKUP_DIR = _visible_dir('ERP_BACKUP_DIR', 'Backups', DB_PATH.parent / 'backups')
EXPORT_DIR = _visible_dir('ERP_EXPORT_DIR', 'Exports', DB_PATH.parent / 'exports')

for _d in (DB_PATH.parent, BACKUP_DIR, LOG_DIR):
    _d.mkdir(parents=True, exist_ok=True)


def connect() -> sqlite3.Connection:
    c = sqlite3.connect(DB_PATH, timeout=30, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute('PRAGMA foreign_keys=ON')
    c.execute('PRAGMA busy_timeout=30000')
    c.execute('PRAGMA synchronous=FULL')
    return c


@contextmanager
def tx():
    """Atomic write transaction. Commits on success, rolls back on any error."""
    c = connect()
    try:
        c.execute('BEGIN IMMEDIATE')
        yield c
        c.execute('COMMIT')
    except BaseException:
        if c.in_transaction:
            c.execute('ROLLBACK')
        raise
    finally:
        c.close()


@contextmanager
def ro():
    """Read-only connection (a consistent snapshot for the whole report)."""
    c = connect()
    try:
        c.execute('BEGIN')
        yield c
    finally:
        if c.in_transaction:
            c.execute('ROLLBACK')
        c.close()


def rows(c, sql, args=()):
    return [dict(r) for r in c.execute(sql, args).fetchall()]


def one(c, sql, args=()):
    r = c.execute(sql, args).fetchone()
    return dict(r) if r else None


def scalar(c, sql, args=(), default=0):
    r = c.execute(sql, args).fetchone()
    return default if r is None or r[0] is None else r[0]


# ---------------------------------------------------------------- schema
SCHEMA = r'''
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS accounts(
  id INTEGER PRIMARY KEY,
  code TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL COLLATE NOCASE,
  type TEXT NOT NULL CHECK(type IN ('asset','liability','equity','income','expense')),
  kind TEXT NOT NULL DEFAULT '',            -- 'cash' / 'bank' for money accounts
  is_system INTEGER NOT NULL DEFAULT 0,
  active INTEGER NOT NULL DEFAULT 1,
  opening_balance REAL NOT NULL DEFAULT 0,  -- debit positive
  opening_date TEXT NOT NULL DEFAULT '2000-01-01',
  notes TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS customers(
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE COLLATE NOCASE,
  phone TEXT NOT NULL DEFAULT '', address TEXT NOT NULL DEFAULT '', ntn TEXT NOT NULL DEFAULT '',
  opening_balance REAL NOT NULL DEFAULT 0,  -- positive = customer owes us
  opening_date TEXT NOT NULL DEFAULT '2000-01-01',
  notes TEXT NOT NULL DEFAULT '', active INTEGER NOT NULL DEFAULT 1,
  batch_id INTEGER, created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS suppliers(
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE COLLATE NOCASE,
  phone TEXT NOT NULL DEFAULT '', address TEXT NOT NULL DEFAULT '', ntn TEXT NOT NULL DEFAULT '',
  opening_balance REAL NOT NULL DEFAULT 0,  -- positive = we owe the supplier
  opening_date TEXT NOT NULL DEFAULT '2000-01-01',
  notes TEXT NOT NULL DEFAULT '', active INTEGER NOT NULL DEFAULT 1,
  batch_id INTEGER, created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS products(
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE COLLATE NOCASE,
  category TEXT NOT NULL CHECK(category IN ('raw','preform','bottle')),
  unit TEXT NOT NULL DEFAULT 'pcs',
  weight_grams REAL NOT NULL DEFAULT 0,     -- per piece, used to convert pieces to kg
  valuation_rate REAL NOT NULL DEFAULT 0,   -- the rate the client enters for stock valuation
  sale_rate REAL NOT NULL DEFAULT 0,
  reorder_level REAL NOT NULL DEFAULT 0,
  opening_qty REAL NOT NULL DEFAULT 0,
  opening_date TEXT NOT NULL DEFAULT '2000-01-01',
  notes TEXT NOT NULL DEFAULT '', active INTEGER NOT NULL DEFAULT 1,
  batch_id INTEGER, created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS machines(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, code TEXT NOT NULL DEFAULT '',
  machine_type TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '', active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS sales(
  id INTEGER PRIMARY KEY,
  date TEXT NOT NULL,
  invoice_no TEXT NOT NULL,
  customer_id INTEGER NOT NULL REFERENCES customers(id),
  kind TEXT NOT NULL DEFAULT 'sale' CHECK(kind IN ('sale','return')),
  sale_type TEXT NOT NULL DEFAULT 'unregistered' CHECK(sale_type IN ('registered','unregistered')),
  gst_rate REAL NOT NULL DEFAULT 0,
  subtotal REAL NOT NULL DEFAULT 0, gst_amount REAL NOT NULL DEFAULT 0, total REAL NOT NULL DEFAULT 0,
  notes TEXT NOT NULL DEFAULT '', batch_id INTEGER,
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')), updated_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_sales_invoice ON sales(kind, invoice_no);
CREATE INDEX IF NOT EXISTS ix_sales_customer ON sales(customer_id, date);
CREATE INDEX IF NOT EXISTS ix_sales_date ON sales(date);

CREATE TABLE IF NOT EXISTS sale_lines(
  id INTEGER PRIMARY KEY,
  sale_id INTEGER NOT NULL REFERENCES sales(id) ON DELETE CASCADE,
  product_id INTEGER NOT NULL REFERENCES products(id),
  pieces REAL NOT NULL DEFAULT 0, kg REAL NOT NULL DEFAULT 0,
  rate REAL NOT NULL DEFAULT 0, rate_per TEXT NOT NULL DEFAULT 'pcs' CHECK(rate_per IN ('pcs','kg')),
  amount REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_sale_lines_sale ON sale_lines(sale_id);
CREATE INDEX IF NOT EXISTS ix_sale_lines_product ON sale_lines(product_id);

CREATE TABLE IF NOT EXISTS sale_charges(
  id INTEGER PRIMARY KEY,
  sale_id INTEGER NOT NULL REFERENCES sales(id) ON DELETE CASCADE,
  description TEXT NOT NULL, amount REAL NOT NULL      -- negative = discount
);

CREATE TABLE IF NOT EXISTS purchases(
  id INTEGER PRIMARY KEY,
  date TEXT NOT NULL,
  bill_no TEXT NOT NULL DEFAULT '',
  supplier_id INTEGER NOT NULL REFERENCES suppliers(id),
  kind TEXT NOT NULL DEFAULT 'purchase' CHECK(kind IN ('purchase','return')),
  purchase_type TEXT NOT NULL DEFAULT 'unregistered' CHECK(purchase_type IN ('registered','unregistered')),
  gst_rate REAL NOT NULL DEFAULT 0,
  subtotal REAL NOT NULL DEFAULT 0, gst_amount REAL NOT NULL DEFAULT 0, total REAL NOT NULL DEFAULT 0,
  notes TEXT NOT NULL DEFAULT '', batch_id INTEGER,
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')), updated_at TEXT,
  add_to_stock INTEGER NOT NULL DEFAULT 1   -- 0 = bill only (supplier ledger / payables), stock not moved
);
CREATE INDEX IF NOT EXISTS ix_purchases_supplier ON purchases(supplier_id, date);
CREATE INDEX IF NOT EXISTS ix_purchases_date ON purchases(date);

CREATE TABLE IF NOT EXISTS purchase_lines(
  id INTEGER PRIMARY KEY,
  purchase_id INTEGER NOT NULL REFERENCES purchases(id) ON DELETE CASCADE,
  product_id INTEGER NOT NULL REFERENCES products(id),
  qty REAL NOT NULL, rate REAL NOT NULL DEFAULT 0, amount REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_purchase_lines_purchase ON purchase_lines(purchase_id);
CREATE INDEX IF NOT EXISTS ix_purchase_lines_product ON purchase_lines(product_id);

-- Unified cash & bank book: receipts (in) and payments (out).
CREATE TABLE IF NOT EXISTS payments(
  id INTEGER PRIMARY KEY,
  date TEXT NOT NULL,
  direction TEXT NOT NULL CHECK(direction IN ('in','out')),
  party_type TEXT NOT NULL CHECK(party_type IN ('customer','supplier','other')),
  customer_id INTEGER REFERENCES customers(id),
  supplier_id INTEGER REFERENCES suppliers(id),
  category_account_id INTEGER REFERENCES accounts(id),  -- for 'other' receipts/payments
  account_id INTEGER NOT NULL REFERENCES accounts(id),  -- cash / bank account
  amount REAL NOT NULL CHECK(amount > 0),
  reference TEXT NOT NULL DEFAULT '', description TEXT NOT NULL DEFAULT '',
  tax_deducted REAL NOT NULL DEFAULT 0,  -- income tax withheld by the customer on a receipt (extra credit to the customer)
  sale_id INTEGER REFERENCES sales(id) ON DELETE CASCADE,          -- "paid now" on an invoice
  purchase_id INTEGER REFERENCES purchases(id) ON DELETE CASCADE,  -- "paid now" on a bill
  batch_id INTEGER, created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS ix_payments_date ON payments(date);
CREATE INDEX IF NOT EXISTS ix_payments_customer ON payments(customer_id, date);
CREATE INDEX IF NOT EXISTS ix_payments_supplier ON payments(supplier_id, date);

CREATE TABLE IF NOT EXISTS transfers(
  id INTEGER PRIMARY KEY, date TEXT NOT NULL,
  from_account_id INTEGER NOT NULL REFERENCES accounts(id),
  to_account_id INTEGER NOT NULL REFERENCES accounts(id),
  amount REAL NOT NULL CHECK(amount > 0), notes TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS expense_categories(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE,
  account_id INTEGER NOT NULL REFERENCES accounts(id), active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS expenses(
  id INTEGER PRIMARY KEY, date TEXT NOT NULL,
  category_id INTEGER NOT NULL REFERENCES expense_categories(id),
  description TEXT NOT NULL DEFAULT '', paid_to TEXT NOT NULL DEFAULT '',
  amount REAL NOT NULL CHECK(amount > 0),
  account_id INTEGER NOT NULL REFERENCES accounts(id),
  notes TEXT NOT NULL DEFAULT '', batch_id INTEGER,
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS ix_expenses_date ON expenses(date);

CREATE TABLE IF NOT EXISTS productions(
  id INTEGER PRIMARY KEY, date TEXT NOT NULL,
  production_type TEXT NOT NULL CHECK(production_type IN ('preform','bottle')),
  product_id INTEGER NOT NULL REFERENCES products(id),
  qty REAL NOT NULL CHECK(qty > 0),
  waste_qty REAL NOT NULL DEFAULT 0,
  machine_id INTEGER REFERENCES machines(id),
  shift TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '', batch_id INTEGER,
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS ix_productions_date ON productions(date);

CREATE TABLE IF NOT EXISTS production_inputs(
  id INTEGER PRIMARY KEY,
  production_id INTEGER NOT NULL REFERENCES productions(id) ON DELETE CASCADE,
  product_id INTEGER NOT NULL REFERENCES products(id),
  qty REAL NOT NULL CHECK(qty > 0)
);
CREATE INDEX IF NOT EXISTS ix_production_inputs_prod ON production_inputs(production_id);

CREATE TABLE IF NOT EXISTS stock_adjustments(
  id INTEGER PRIMARY KEY, date TEXT NOT NULL,
  product_id INTEGER NOT NULL REFERENCES products(id),
  direction TEXT NOT NULL CHECK(direction IN ('in','out')),
  qty REAL NOT NULL CHECK(qty > 0),
  reason TEXT NOT NULL DEFAULT '', reference TEXT NOT NULL DEFAULT '',
  customer_id INTEGER REFERENCES customers(id),
  notes TEXT NOT NULL DEFAULT '', batch_id INTEGER,
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS ix_stock_adj_date ON stock_adjustments(date);

CREATE TABLE IF NOT EXISTS recipes(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL,
  product_id INTEGER REFERENCES products(id),
  production_qty REAL NOT NULL DEFAULT 1 CHECK(production_qty > 0),
  selling_price REAL NOT NULL DEFAULT 0,
  notes TEXT NOT NULL DEFAULT '', updated_at TEXT
);
CREATE TABLE IF NOT EXISTS recipe_materials(
  id INTEGER PRIMARY KEY, recipe_id INTEGER NOT NULL REFERENCES recipes(id) ON DELETE CASCADE,
  product_id INTEGER REFERENCES products(id), name TEXT NOT NULL DEFAULT '',
  qty_per_unit REAL NOT NULL DEFAULT 0, rate REAL NOT NULL DEFAULT 0, sort INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS recipe_overheads(
  id INTEGER PRIMARY KEY, recipe_id INTEGER NOT NULL REFERENCES recipes(id) ON DELETE CASCADE,
  name TEXT NOT NULL, total_amount REAL NOT NULL DEFAULT 0, sort INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS investors(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, phone TEXT NOT NULL DEFAULT '',
  share_per_kg REAL NOT NULL DEFAULT 0, service_charge_per_kg REAL NOT NULL DEFAULT 0,
  notes TEXT NOT NULL DEFAULT '', active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS investor_entries(
  id INTEGER PRIMARY KEY, investor_id INTEGER NOT NULL REFERENCES investors(id),
  date TEXT NOT NULL, kind TEXT NOT NULL CHECK(kind IN ('investment','share','payment','withdrawal')),
  period TEXT NOT NULL DEFAULT '', production_kg REAL NOT NULL DEFAULT 0, rate REAL NOT NULL DEFAULT 0,
  gross REAL NOT NULL DEFAULT 0, service_charges REAL NOT NULL DEFAULT 0,
  amount REAL NOT NULL CHECK(amount >= 0),
  account_id INTEGER REFERENCES accounts(id), notes TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS partners(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, phone TEXT NOT NULL DEFAULT '',
  share_percent REAL NOT NULL DEFAULT 0 CHECK(share_percent >= 0 AND share_percent <= 100),
  join_date TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '', active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS partner_entries(
  id INTEGER PRIMARY KEY, partner_id INTEGER NOT NULL REFERENCES partners(id),
  date TEXT NOT NULL, kind TEXT NOT NULL CHECK(kind IN ('investment','profit','loss','drawing')),
  period TEXT NOT NULL DEFAULT '', amount REAL NOT NULL CHECK(amount > 0),
  account_id INTEGER REFERENCES accounts(id),   -- cash/bank for investment & drawing; NULL = non-cash
  notes TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS employees(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, role TEXT NOT NULL DEFAULT '',
  phone TEXT NOT NULL DEFAULT '', cnic TEXT NOT NULL DEFAULT '', monthly_salary REAL NOT NULL DEFAULT 0,
  join_date TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '', active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS payroll(
  id INTEGER PRIMARY KEY, date TEXT NOT NULL, period TEXT NOT NULL,
  employee_id INTEGER NOT NULL REFERENCES employees(id),
  basic REAL NOT NULL DEFAULT 0, allowances REAL NOT NULL DEFAULT 0, deductions REAL NOT NULL DEFAULT 0,
  net REAL NOT NULL DEFAULT 0, paid REAL NOT NULL DEFAULT 0,
  account_id INTEGER REFERENCES accounts(id), notes TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS salary_payments(
  id INTEGER PRIMARY KEY, date TEXT NOT NULL, employee_id INTEGER NOT NULL REFERENCES employees(id),
  amount REAL NOT NULL CHECK(amount > 0), account_id INTEGER NOT NULL REFERENCES accounts(id), notes TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS assets(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, asset_type TEXT NOT NULL DEFAULT '',
  purchase_date TEXT NOT NULL, cost REAL NOT NULL DEFAULT 0 CHECK(cost >= 0),
  current_value REAL NOT NULL DEFAULT 0,
  funding TEXT NOT NULL DEFAULT 'opening' CHECK(funding IN ('opening','paid')),
  account_id INTEGER REFERENCES accounts(id), notes TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS journals(
  id INTEGER PRIMARY KEY, date TEXT NOT NULL, reference TEXT NOT NULL DEFAULT '',
  memo TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS journal_lines(
  id INTEGER PRIMARY KEY, journal_id INTEGER NOT NULL REFERENCES journals(id) ON DELETE CASCADE,
  account_id INTEGER NOT NULL REFERENCES accounts(id),
  debit REAL NOT NULL DEFAULT 0, credit REAL NOT NULL DEFAULT 0, narration TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS period_locks(period TEXT PRIMARY KEY, locked_at TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS audit_log(
  id INTEGER PRIMARY KEY, ts TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  action TEXT NOT NULL, entity TEXT NOT NULL, entity_id INTEGER, summary TEXT NOT NULL DEFAULT '',
  data_json TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS ix_audit_ts ON audit_log(ts);

CREATE TABLE IF NOT EXISTS import_batches(
  id INTEGER PRIMARY KEY, token TEXT NOT NULL UNIQUE, filename TEXT NOT NULL, sha256 TEXT NOT NULL,
  import_type TEXT NOT NULL, status TEXT NOT NULL, payload_json TEXT NOT NULL,
  summary_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL, committed_at TEXT, undone_at TEXT
);
'''

# Views: one place that turns documents into accounting and stock entries.
VIEWS = r'''
DROP VIEW IF EXISTS gl;
DROP VIEW IF EXISTS gl_signed;
DROP VIEW IF EXISTS stock_moves;
DROP VIEW IF EXISTS acc;

CREATE VIEW acc AS SELECT
  (SELECT id FROM accounts WHERE code='3000') equity_open,
  (SELECT id FROM accounts WHERE code='1100') ar,
  (SELECT id FROM accounts WHERE code='1250') gst_in,
  (SELECT id FROM accounts WHERE code='1260') wht,
  (SELECT id FROM accounts WHERE code='1400') fixed_assets,
  (SELECT id FROM accounts WHERE code='2000') ap,
  (SELECT id FROM accounts WHERE code='2050') gst_out,
  (SELECT id FROM accounts WHERE code='2100') salaries_payable,
  (SELECT id FROM accounts WHERE code='2200') investors,
  (SELECT id FROM accounts WHERE code='3100') retained,
  (SELECT id FROM accounts WHERE code='3200') partners,
  (SELECT id FROM accounts WHERE code='4000') sales,
  (SELECT id FROM accounts WHERE code='4010') sales_returns,
  (SELECT id FROM accounts WHERE code='5000') purchases,
  (SELECT id FROM accounts WHERE code='5010') purchase_returns,
  (SELECT id FROM accounts WHERE code='5050') investor_share,
  (SELECT id FROM accounts WHERE code='5110') salaries;

-- Signed amounts: positive = debit, negative = credit.
CREATE VIEW gl_signed AS
  -- opening balances of accounts (cash, bank, assets, loans...)
  SELECT a.opening_date date, a.id account_id, a.opening_balance amt, 'account_opening' source, a.id source_id, 'OPENING' ref, 'Opening balance: '||a.name memo FROM accounts a WHERE a.opening_balance<>0
  UNION ALL SELECT a.opening_date, acc.equity_open, -a.opening_balance, 'account_opening', a.id, 'OPENING', 'Opening balance: '||a.name FROM accounts a, acc WHERE a.opening_balance<>0
  -- customer / supplier opening balances
  UNION ALL SELECT c.opening_date, acc.ar, c.opening_balance, 'customer_opening', c.id, 'OPENING', 'Opening balance: '||c.name FROM customers c, acc WHERE c.opening_balance<>0
  UNION ALL SELECT c.opening_date, acc.equity_open, -c.opening_balance, 'customer_opening', c.id, 'OPENING', 'Opening balance: '||c.name FROM customers c, acc WHERE c.opening_balance<>0
  UNION ALL SELECT s.opening_date, acc.ap, -s.opening_balance, 'supplier_opening', s.id, 'OPENING', 'Opening balance: '||s.name FROM suppliers s, acc WHERE s.opening_balance<>0
  UNION ALL SELECT s.opening_date, acc.equity_open, s.opening_balance, 'supplier_opening', s.id, 'OPENING', 'Opening balance: '||s.name FROM suppliers s, acc WHERE s.opening_balance<>0
  -- sales invoices and returns
  UNION ALL SELECT x.date, acc.ar, CASE x.kind WHEN 'sale' THEN x.total ELSE -x.total END, 'sale', x.id, x.invoice_no, CASE x.kind WHEN 'sale' THEN 'Sale' ELSE 'Sales return' END||': '||cu.name FROM sales x JOIN customers cu ON cu.id=x.customer_id, acc
  UNION ALL SELECT x.date, CASE x.kind WHEN 'sale' THEN acc.sales ELSE acc.sales_returns END, CASE x.kind WHEN 'sale' THEN -x.subtotal ELSE x.subtotal END, 'sale', x.id, x.invoice_no, CASE x.kind WHEN 'sale' THEN 'Sale' ELSE 'Sales return' END||': '||cu.name FROM sales x JOIN customers cu ON cu.id=x.customer_id, acc
  UNION ALL SELECT x.date, acc.gst_out, CASE x.kind WHEN 'sale' THEN -x.gst_amount ELSE x.gst_amount END, 'sale', x.id, x.invoice_no, 'GST on '||x.invoice_no FROM sales x, acc WHERE x.gst_amount<>0
  -- purchases and purchase returns
  UNION ALL SELECT x.date, acc.ap, CASE x.kind WHEN 'purchase' THEN -x.total ELSE x.total END, 'purchase', x.id, x.bill_no, CASE x.kind WHEN 'purchase' THEN 'Purchase' ELSE 'Purchase return' END||': '||su.name FROM purchases x JOIN suppliers su ON su.id=x.supplier_id, acc
  UNION ALL SELECT x.date, CASE x.kind WHEN 'purchase' THEN acc.purchases ELSE acc.purchase_returns END, CASE x.kind WHEN 'purchase' THEN x.subtotal ELSE -x.subtotal END, 'purchase', x.id, x.bill_no, CASE x.kind WHEN 'purchase' THEN 'Purchase' ELSE 'Purchase return' END||': '||su.name FROM purchases x JOIN suppliers su ON su.id=x.supplier_id, acc
  UNION ALL SELECT x.date, acc.gst_in, CASE x.kind WHEN 'purchase' THEN x.gst_amount ELSE -x.gst_amount END, 'purchase', x.id, x.bill_no, 'GST on '||x.bill_no FROM purchases x, acc WHERE x.gst_amount<>0
  -- receipts & payments
  UNION ALL SELECT p.date, p.account_id, CASE p.direction WHEN 'in' THEN p.amount ELSE -p.amount END, 'payment', p.id, p.reference, COALESCE(p.description,'') FROM payments p
  UNION ALL SELECT p.date,
       CASE p.party_type WHEN 'customer' THEN acc.ar WHEN 'supplier' THEN acc.ap ELSE p.category_account_id END,
       CASE p.direction WHEN 'in' THEN -p.amount ELSE p.amount END, 'payment', p.id, p.reference, COALESCE(p.description,'')
       FROM payments p, acc
  -- income tax deducted by customers on receipts: clears receivable, held as advance tax
  UNION ALL SELECT p.date, acc.wht, p.tax_deducted, 'payment', p.id, p.reference, 'Income tax deducted by customer' FROM payments p, acc WHERE p.tax_deducted<>0
  UNION ALL SELECT p.date, acc.ar, -p.tax_deducted, 'payment', p.id, p.reference, 'Income tax deducted by customer' FROM payments p, acc WHERE p.tax_deducted<>0
  -- transfers between cash and bank
  UNION ALL SELECT t.date, t.to_account_id, t.amount, 'transfer', t.id, 'TRANSFER', t.notes FROM transfers t
  UNION ALL SELECT t.date, t.from_account_id, -t.amount, 'transfer', t.id, 'TRANSFER', t.notes FROM transfers t
  -- expenses
  UNION ALL SELECT e.date, ec.account_id, e.amount, 'expense', e.id, 'EXP-'||e.id, ec.name||CASE WHEN e.description<>'' THEN ': '||e.description ELSE '' END FROM expenses e JOIN expense_categories ec ON ec.id=e.category_id
  UNION ALL SELECT e.date, e.account_id, -e.amount, 'expense', e.id, 'EXP-'||e.id, ec.name||CASE WHEN e.description<>'' THEN ': '||e.description ELSE '' END FROM expenses e JOIN expense_categories ec ON ec.id=e.category_id
  -- payroll
  UNION ALL SELECT p.date, acc.salaries, p.net, 'payroll', p.id, 'PAY-'||p.id, 'Salary '||p.period||': '||em.name FROM payroll p JOIN employees em ON em.id=p.employee_id, acc WHERE p.net<>0
  UNION ALL SELECT p.date, p.account_id, -p.paid, 'payroll', p.id, 'PAY-'||p.id, 'Salary paid '||p.period||': '||em.name FROM payroll p JOIN employees em ON em.id=p.employee_id WHERE p.paid<>0
  UNION ALL SELECT p.date, acc.salaries_payable, -(p.net-p.paid), 'payroll', p.id, 'PAY-'||p.id, 'Salary payable '||p.period||': '||em.name FROM payroll p JOIN employees em ON em.id=p.employee_id, acc WHERE abs(p.net-p.paid)>0.0001
  -- later salary payments (clear salaries payable)
  UNION ALL SELECT sp.date, acc.salaries_payable, sp.amount, 'salary_payment', sp.id, 'SAL-'||sp.id, 'Salary paid: '||em.name FROM salary_payments sp JOIN employees em ON em.id=sp.employee_id, acc
  UNION ALL SELECT sp.date, sp.account_id, -sp.amount, 'salary_payment', sp.id, 'SAL-'||sp.id, 'Salary paid: '||em.name FROM salary_payments sp JOIN employees em ON em.id=sp.employee_id
  -- investors
  UNION ALL SELECT i.date, CASE WHEN i.kind='share' THEN acc.investor_share ELSE i.account_id END,
       CASE WHEN i.kind IN ('share','investment') THEN i.amount ELSE -i.amount END, 'investor', i.id, 'INV-'||i.id, iv.name||': '||i.kind
       FROM investor_entries i JOIN investors iv ON iv.id=i.investor_id, acc WHERE i.amount<>0
  UNION ALL SELECT i.date, acc.investors, CASE WHEN i.kind IN ('share','investment') THEN -i.amount ELSE i.amount END, 'investor', i.id, 'INV-'||i.id, iv.name||': '||i.kind
       FROM investor_entries i JOIN investors iv ON iv.id=i.investor_id, acc WHERE i.amount<>0
  -- partners
  UNION ALL SELECT e.date,
       CASE e.kind WHEN 'profit' THEN acc.retained WHEN 'loss' THEN acc.retained ELSE COALESCE(e.account_id, acc.equity_open) END,
       CASE e.kind WHEN 'investment' THEN e.amount WHEN 'profit' THEN e.amount WHEN 'loss' THEN -e.amount ELSE -e.amount END,
       'partner', e.id, 'PRT-'||e.id, pa.name||': '||e.kind FROM partner_entries e JOIN partners pa ON pa.id=e.partner_id, acc
  UNION ALL SELECT e.date, acc.partners,
       CASE e.kind WHEN 'investment' THEN -e.amount WHEN 'profit' THEN -e.amount WHEN 'loss' THEN e.amount ELSE e.amount END,
       'partner', e.id, 'PRT-'||e.id, pa.name||': '||e.kind FROM partner_entries e JOIN partners pa ON pa.id=e.partner_id, acc
  -- fixed assets
  UNION ALL SELECT a.purchase_date, acc.fixed_assets, a.cost, 'asset', a.id, 'ASSET-'||a.id, 'Asset: '||a.name FROM assets a, acc WHERE a.cost<>0
  UNION ALL SELECT a.purchase_date, CASE a.funding WHEN 'paid' THEN a.account_id ELSE acc.equity_open END, -a.cost, 'asset', a.id, 'ASSET-'||a.id, 'Asset: '||a.name FROM assets a, acc WHERE a.cost<>0
  -- manual journal vouchers
  UNION ALL SELECT j.date, l.account_id, l.debit-l.credit, 'journal', j.id, CASE WHEN j.reference<>'' THEN j.reference ELSE 'JV-'||j.id END, CASE WHEN l.narration<>'' THEN l.narration ELSE j.memo END FROM journal_lines l JOIN journals j ON j.id=l.journal_id;

CREATE VIEW gl AS SELECT date, account_id, CASE WHEN amt>0 THEN amt ELSE 0 END debit, CASE WHEN amt<0 THEN -amt ELSE 0 END credit,
  source, source_id, ref, memo FROM gl_signed WHERE amt<>0;

-- Stock quantities. Sales invoices do NOT move stock (client rule): dispatch is a manual stock-out.
CREATE VIEW stock_moves AS
  SELECT p.opening_date date, p.id product_id, p.opening_qty qty, 'opening' source, p.id source_id, 'Opening stock' memo FROM products p WHERE p.opening_qty<>0
  UNION ALL SELECT pu.date, l.product_id, CASE pu.kind WHEN 'purchase' THEN l.qty ELSE -l.qty END, CASE pu.kind WHEN 'purchase' THEN 'purchase' ELSE 'purchase_return' END, pu.id, su.name||CASE WHEN pu.bill_no<>'' THEN ' / '||pu.bill_no ELSE '' END FROM purchase_lines l JOIN purchases pu ON pu.id=l.purchase_id JOIN suppliers su ON su.id=pu.supplier_id WHERE pu.add_to_stock=1
  UNION ALL SELECT pr.date, pr.product_id, pr.qty, 'production_out', pr.id, 'Produced ('||pr.production_type||')' FROM productions pr
  UNION ALL SELECT pr.date, i.product_id, -i.qty, 'production_in', pr.id, 'Used in production of '||po.name FROM production_inputs i JOIN productions pr ON pr.id=i.production_id JOIN products po ON po.id=pr.product_id
  UNION ALL SELECT a.date, a.product_id, CASE a.direction WHEN 'in' THEN a.qty ELSE -a.qty END, CASE a.direction WHEN 'in' THEN 'stock_in' ELSE 'stock_out' END, a.id, a.reason||CASE WHEN a.reference<>'' THEN ' / '||a.reference ELSE '' END FROM stock_adjustments a;
'''

SYSTEM_ACCOUNTS = [
    ('1000', 'Cash in Hand', 'asset', 'cash'),
    ('1010', 'Bank Account', 'asset', 'bank'),
    ('1100', 'Accounts Receivable (Customers)', 'asset', ''),
    ('1250', 'Input GST (Sales Tax Receivable)', 'asset', ''),
    ('1260', 'Income Tax Deducted by Customers (Advance Tax)', 'asset', ''),
    ('1400', 'Fixed Assets', 'asset', ''),
    ('2000', 'Accounts Payable (Suppliers)', 'liability', ''),
    ('2050', 'Output GST (Sales Tax Payable)', 'liability', ''),
    ('2100', 'Salaries Payable', 'liability', ''),
    ('2200', 'Investor Accounts', 'liability', ''),
    ('3000', "Owner's Capital / Opening Balances", 'equity', ''),
    ('3100', 'Retained Earnings', 'equity', ''),
    ('3200', "Partners' Capital", 'equity', ''),
    ('4000', 'Sales', 'income', ''),
    ('4010', 'Sales Returns', 'income', ''),
    ('4100', 'Other Income', 'income', ''),
    ('5000', 'Purchases', 'expense', ''),
    ('5010', 'Purchase Returns', 'expense', ''),
    ('5050', 'Investor Profit Share', 'expense', ''),
    ('5110', 'Salaries & Wages', 'expense', ''),
]

DEFAULT_EXPENSE_CATEGORIES = [
    ('Electricity', '5100'), ('Packaging', '5120'), ('Petty Expenses', '5130'), ('Line Losses', '5140'),
    ('Other Factory Expenses', '5150'), ('Rent', '5160'), ('Fuel / Diesel', '5170'),
    ('Repairs & Maintenance', '5180'), ('Transportation / Freight', '5190'), ('Office Expenses', '5200'),
    ('Labour (Daily Wages)', '5210'), ('Bank Charges', '5220'), ('Miscellaneous', '5290'),
]

DEFAULT_SETTINGS = {
    'company_name': 'Tawakal Packagings',
    'company_address': '',
    'company_phone': '',
    'company_ntn': '',
    'currency': 'PKR',
    'default_gst_rate': '18',
    'income_tax_rate': '5.5',  # income tax customers deduct when paying (Cash & Bank receipt)
    'invoice_prefix': 'INV-',
    'invoice_footer': 'Thank you for your business.',
}

SCHEMA_VERSION = 1


def init_db() -> None:
    c = connect()
    try:
        c.execute('PRAGMA journal_mode=WAL')
        c.execute('BEGIN IMMEDIATE')
        for stmt in _split_sql(SCHEMA):
            c.execute(stmt)
        _free_system_code(c, '1260')
        for code, name, typ, kind in SYSTEM_ACCOUNTS:
            c.execute('INSERT OR IGNORE INTO accounts(code,name,type,kind,is_system) VALUES(?,?,?,?,1)', (code, name, typ, kind))
        if not c.execute('SELECT 1 FROM expense_categories LIMIT 1').fetchone():
            for name, code in DEFAULT_EXPENSE_CATEGORIES:
                c.execute('INSERT OR IGNORE INTO accounts(code,name,type,is_system) VALUES(?,?,?,0)', (code, name, 'expense'))
                acc_id = c.execute('SELECT id FROM accounts WHERE code=?', (code,)).fetchone()[0]
                c.execute('INSERT OR IGNORE INTO expense_categories(name,account_id) VALUES(?,?)', (name, acc_id))
        for k, v in DEFAULT_SETTINGS.items():
            c.execute('INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)', (k, v))
        _add_column(c, 'period_locks', 'rates_json', "TEXT NOT NULL DEFAULT ''")
        _migrate_costing_sheets(c)
        _add_column(c, 'recipes', 'cost_type', "TEXT NOT NULL DEFAULT 'injection'")
        _add_column(c, 'investor_entries', 'batch_id', 'INTEGER')
        _add_column(c, 'partner_entries', 'batch_id', 'INTEGER')
        _add_column(c, 'payroll', 'batch_id', 'INTEGER')
        _add_column(c, 'assets', 'batch_id', 'INTEGER')
        _add_column(c, 'purchases', 'add_to_stock', 'INTEGER NOT NULL DEFAULT 1')
        _add_column(c, 'payments', 'tax_deducted', 'REAL NOT NULL DEFAULT 0')
        for stmt in _split_sql(VIEWS):
            c.execute(stmt)
        c.execute(f'PRAGMA user_version={SCHEMA_VERSION}')
        c.execute('COMMIT')
    except BaseException:
        if c.in_transaction:
            c.execute('ROLLBACK')
        raise
    finally:
        c.close()


def _free_system_code(c, code: str) -> None:
    """v4.2 added system account 1260. If the user had already typed that code for an account of
    their own, give their account the next free code (all links use the id, so nothing else changes)."""
    r = c.execute('SELECT id, type FROM accounts WHERE code=? AND is_system=0', (code,)).fetchone()
    if not r:
        return
    used = {x[0] for x in c.execute('SELECT code FROM accounts')}
    base = {'asset': 1500, 'liability': 2500, 'equity': 3500, 'income': 4500, 'expense': 5300}.get(r[1], 1500)
    new = next(str(n) for n in range(base, base + 5000) if str(n) not in used)
    c.execute('UPDATE accounts SET code=? WHERE id=?', (new, r[0]))


def _add_column(c, table: str, col: str, spec: str) -> None:
    """Additive migration: never drops or rewrites existing data."""
    if col not in {r[1] for r in c.execute(f'PRAGMA table_info({table})')}:
        c.execute(f'ALTER TABLE {table} ADD COLUMN {col} {spec}')


def _migrate_costing_sheets(c) -> None:
    """v4.1: recipe costing became two manual sheets (injection / blowing) where every row has its
    own typed expense and production. Older recipes are converted once, keeping the same cost per unit."""
    if 'production' in {r[1] for r in c.execute('PRAGMA table_info(recipe_overheads)')}:
        return
    c.execute('ALTER TABLE recipe_overheads ADD COLUMN production REAL NOT NULL DEFAULT 0')
    _add_column(c, 'recipes', 'cost_type', "TEXT NOT NULL DEFAULT 'injection'")
    for r in c.execute('SELECT r.id, r.production_qty, p.category FROM recipes r LEFT JOIN products p ON p.id=r.product_id').fetchall():
        rid, qty, cat = r[0], float(r[1] or 1), r[2]
        c.execute('UPDATE recipes SET cost_type=? WHERE id=?', ('blowing' if cat == 'bottle' else 'injection', rid))
        c.execute('UPDATE recipe_overheads SET production=? WHERE recipe_id=?', (qty, rid))
        base = c.execute('SELECT COALESCE(MAX(sort),0) FROM recipe_overheads WHERE recipe_id=?', (rid,)).fetchone()[0]
        for n, m in enumerate(c.execute('SELECT COALESCE(NULLIF(m.name,\'\'), p.name, \'Material\'), m.qty_per_unit, m.rate FROM recipe_materials m '
                                        'LEFT JOIN products p ON p.id=m.product_id WHERE m.recipe_id=? ORDER BY m.sort, m.id', (rid,)).fetchall(), 1):
            c.execute('INSERT INTO recipe_overheads(recipe_id,name,total_amount,production,sort) VALUES(?,?,?,?,?)',
                      (rid, m[0], round(float(m[1] or 0) * float(m[2] or 0) * qty, 2), qty, base + n))
        c.execute('DELETE FROM recipe_materials WHERE recipe_id=?', (rid,))


def _split_sql(script: str):
    buf = []
    for line in script.splitlines():
        stripped = line.strip()
        if stripped.startswith('--') or not stripped:
            continue
        buf.append(line)
        if stripped.endswith(';'):
            stmt = '\n'.join(buf).strip()
            buf = []
            if sqlite3.complete_statement(stmt):
                yield stmt
            else:  # statement spans further lines (e.g. a ';' inside a string)
                buf = [stmt]
    if buf:
        yield '\n'.join(buf)


# ---------------------------------------------------------------- backups
def create_backup(label: str = 'manual') -> Path:
    """Consistent online backup (safe while the app is running)."""
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime('%Y-%m-%d_%H-%M-%S')
    safe_label = ''.join(ch for ch in label if ch.isalnum() or ch in '-_') or 'backup'
    out = BACKUP_DIR / f'newerp_{stamp}_{safe_label}.db'
    n = 1
    while out.exists():
        out = BACKUP_DIR / f'newerp_{stamp}_{safe_label}_{n}.db'
        n += 1
    src = connect()
    dst = sqlite3.connect(out)
    try:
        src.backup(dst)
        ok = dst.execute('PRAGMA integrity_check').fetchone()[0]
        if ok != 'ok':
            raise RuntimeError(f'Backup integrity check failed: {ok}')
    finally:
        dst.close()
        src.close()
    prune_backups()
    return out


def list_backups():
    out = []
    for p in sorted(BACKUP_DIR.glob('*.db'), key=lambda x: x.stat().st_mtime, reverse=True):
        st = p.stat()
        out.append({'name': p.name, 'size': st.st_size, 'modified': datetime.fromtimestamp(st.st_mtime).isoformat(timespec='seconds')})
    return out


def prune_backups(keep_auto: int = 40, keep_other: int = 60) -> None:
    files = sorted(BACKUP_DIR.glob('*.db'), key=lambda x: x.stat().st_mtime, reverse=True)
    autos = [f for f in files if '_auto' in f.name]
    others = [f for f in files if '_auto' not in f.name]
    for f in autos[keep_auto:] + others[keep_other:]:
        try:
            f.unlink()
        except OSError:
            pass


def auto_backup_if_due(hours: float = 12) -> Path | None:
    if not DB_PATH.exists():
        return None
    autos = sorted(BACKUP_DIR.glob('*_auto*.db'), key=lambda x: x.stat().st_mtime, reverse=True)
    if autos and (datetime.now().timestamp() - autos[0].stat().st_mtime) < hours * 3600:
        return None
    return create_backup('auto')


def validate_db_file(path: Path) -> None:
    c = sqlite3.connect(path)
    try:
        if c.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
            raise ValueError('The selected backup file is damaged (integrity check failed).')
        names = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        needed = {'customers', 'suppliers', 'products', 'sales', 'purchases', 'payments', 'accounts'}
        if not needed.issubset(names) or 'sale_lines' not in names:
            raise ValueError('This file is not a NewERP v4 database backup.')
    finally:
        c.close()


def restore_backup(path: Path) -> Path:
    """Replace the live database with a backup. A safety backup is taken first."""
    validate_db_file(path)
    safety = create_backup('before-restore')
    checkpoint()
    src = sqlite3.connect(path)
    dst = connect()
    try:
        src.backup(dst)
    finally:
        src.close()
        dst.close()
    init_db()  # bring an older backup up to the current schema/views
    return safety


def checkpoint() -> None:
    try:
        c = connect()
        c.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        c.close()
    except sqlite3.Error:
        pass


def copy_file(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
