"""Data import: preview → correct → commit, with one-click undo of a whole import."""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from . import importers
from .common import audit, bad, num, r2, r6, text
from .db import create_backup, one, ro, rows, scalar, tx

router = APIRouter(prefix='/api/import')

KINDS = ('sales', 'purchases', 'customers', 'suppliers', 'products', 'expenses', 'receipts', 'payments', 'legacy')


@router.get('/templates/{kind}')
def template(kind: str, fmt: str = 'xlsx'):
    if kind not in importers.TEMPLATES:
        bad('Unknown template.', 404)
    if fmt == 'csv':
        return Response(importers.template_csv(kind), media_type='text/csv', headers={'Content-Disposition': f'attachment; filename="newerp_{kind}_template.csv"'})
    return Response(importers.template_xlsx(kind), media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                    headers={'Content-Disposition': f'attachment; filename="newerp_{kind}_template.xlsx"'})


@router.post('/templates/{kind}/file')
def template_file(kind: str):
    """Save a template into the exports folder (and open it in Excel in the desktop app)."""
    from . import exporter
    if kind not in importers.TEMPLATES:
        bad('Unknown template.', 404)
    path = exporter.EXPORT_DIR / f'NewERP_{kind}_template.xlsx'
    exporter.EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    path.write_bytes(importers.template_xlsx(kind))
    opened = exporter.open_file(path)
    return {'filename': path.name, 'path': str(path), 'url': f'/api/exports/{path.name}', 'opened': opened}


@router.post('/preview')
async def preview(file: UploadFile = File(...), import_type: str = Form('auto')):
    filename = file.filename or 'upload'
    ext = Path(filename).suffix.lower()
    content = await file.read()
    if not content:
        bad('The selected file is empty.')
    if len(content) > 40 * 1024 * 1024:
        bad('File is larger than 40 MB. Split it into smaller files (for example one per year).')
    if import_type not in KINDS and import_type != 'auto':
        bad('Choose what kind of data this file contains.')
    sha = hashlib.sha256(content).hexdigest()
    if ext == '.db' or import_type == 'legacy':
        from .legacy import read_legacy
        data = read_legacy(content)
        kind = 'legacy'
    elif ext == '.pdf':
        if import_type not in ('auto', 'sales'):
            bad('PDF files can only be imported as a Sales report. Use Excel/CSV for other data.')
        data = importers.parse_pdf_sales(content, filename)
        kind = 'sales'
    elif ext in ('.xlsx', '.xlsm', '.xls', '.csv'):
        rows_, sheet = importers.read_rows(content, filename)
        kind = import_type
        data = None
        if kind in ('auto', 'sales'):
            data = importers.parse_sales_report(rows_, filename)
            if data:
                kind = 'sales'
        if data is None and kind == 'auto':
            try:
                data = importers.parse_template(rows_, 'sales')
                kind = 'sales'
            except HTTPException:
                bad('Could not detect the file type automatically. Choose the type (Customers, Sales, Purchases, ...) and try again.')
        if data is None:
            data = importers.parse_template(rows_, kind)
        data['sheet'] = sheet
    else:
        bad('Supported files: Excel (.xlsx / .xls), CSV, text PDF sales reports, or an old NewERP database (.db).')
    with ro() as c:
        done = one(c, "SELECT id, committed_at FROM import_batches WHERE sha256=? AND status='imported'", (sha,))
        data['duplicates'] = _duplicates(c, kind, data)
    data['already_imported'] = done
    token = uuid.uuid4().hex
    with tx() as c:
        c.execute("DELETE FROM import_batches WHERE status='preview' AND created_at < ?", ((datetime.now() - timedelta(days=2)).isoformat(timespec='seconds'),))
        c.execute('INSERT INTO import_batches(token,filename,sha256,import_type,status,payload_json,created_at) VALUES(?,?,?,?,?,?,?)',
                  (token, filename, sha, kind, 'preview', json.dumps(data, default=str), datetime.now().isoformat(timespec='seconds')))
    return {'token': token, 'filename': filename, 'import_type': kind, **data}


def _duplicates(c, kind, data):
    dup = []
    if kind == 'sales':
        for r in data['records']:
            if r.get('invoice_no') and one(c, "SELECT id FROM sales WHERE kind='sale' AND invoice_no=?", (r['invoice_no'],)):
                dup.append(r['invoice_no'])
    elif kind == 'purchases':
        for r in data['records']:
            if r.get('invoice_no') and one(c, 'SELECT p.id FROM purchases p JOIN suppliers s ON s.id=p.supplier_id WHERE p.bill_no=? AND s.name=?', (r['invoice_no'], r['supplier'])):
                dup.append(r['invoice_no'])
    elif kind in ('customers', 'suppliers', 'products'):
        table = kind
        for r in data['records']:
            if one(c, f'SELECT id FROM {table} WHERE name=?', (r['name'],)):
                dup.append(r['name'])
    return dup


class CommitIn(BaseModel):
    token: str
    corrections: dict[str, dict] = Field(default_factory=dict)
    use_previous_balance: bool = True
    receipts_account_id: int | None = None
    allow_duplicate_file: bool = False


def _money_account_for(c, label, default_id):
    t = text(label).lower()
    if not t:
        return default_id
    accs = rows(c, "SELECT id, name, kind FROM accounts WHERE kind IN ('cash','bank') AND active=1 ORDER BY code")
    for a in accs:
        if a['name'].lower() == t:
            return a['id']
    for a in accs:
        if t in a['name'].lower() or a['name'].lower() in t:
            return a['id']
    if 'bank' in t or 'chq' in t or 'cheque' in t or 'online' in t or 'transfer' in t:
        b = next((a for a in accs if a['kind'] == 'bank'), None)
        if b:
            return b['id']
    return default_id


def _get_customer(c, name, batch_id, created):
    name = text(name)
    r = one(c, 'SELECT id FROM customers WHERE name=?', (name,))
    if r:
        return r['id']
    cid = c.execute('INSERT INTO customers(name,batch_id) VALUES(?,?)', (name, batch_id)).lastrowid
    created['customers'] += 1
    return cid


def _get_supplier(c, name, batch_id, created):
    name = text(name)
    r = one(c, 'SELECT id FROM suppliers WHERE name=?', (name,))
    if r:
        return r['id']
    sid = c.execute('INSERT INTO suppliers(name,batch_id) VALUES(?,?)', (name, batch_id)).lastrowid
    created['suppliers'] += 1
    return sid


def _get_product(c, item, batch_id, created):
    name = text(item.get('product') or item.get('name'))
    if not name:
        bad('An invoice line is missing the product name.')
    r = one(c, 'SELECT id FROM products WHERE name=?', (name,))
    if r:
        return r['id']
    cat = item.get('category') if item.get('category') in ('raw', 'preform', 'bottle') else importers.guess_category(name)[0]
    pid = c.execute('INSERT INTO products(name,category,unit,batch_id) VALUES(?,?,?,?)', (name, cat, item.get('unit') or 'pcs', batch_id)).lastrowid
    created['products'] += 1
    return pid


@router.post('/commit')
def commit(x: CommitIn):
    with ro() as c:
        batch = one(c, 'SELECT * FROM import_batches WHERE token=?', (x.token,))
    if not batch:
        bad('This preview has expired. Choose the file and preview it again.', 404)
    if batch['status'] != 'preview':
        bad('This preview was already imported.', 409)
    data = json.loads(batch['payload_json'])
    kind = batch['import_type']
    records = data['records']
    for k, corr in (x.corrections or {}).items():
        try:
            i = int(k)
        except ValueError:
            continue
        if not 0 <= i < len(records):
            continue
        rec = records[i]
        if corr.get('skip'):
            rec['_skip'] = True
        if corr.get('date'):
            try:
                rec['date'] = date.fromisoformat(str(corr['date'])).isoformat()
            except ValueError:
                bad(f'Row {i + 1}: corrected date is not valid.')
        for key in ('received', 'paid'):
            if key in corr and corr[key] not in (None, ''):
                v = num(corr[key])
                if v is None or v < 0:
                    bad(f'Row {i + 1}: amount is not valid.')
                rec[key] = round(v, 2)
                rec['status_label'] = 'CONFIRMED'
        if corr.get('invoice_no'):
            rec['invoice_no'] = text(corr['invoice_no'])
    records = [r for r in records if not r.get('_skip')]
    if not records:
        bad('Nothing to import (all rows skipped).')
    with ro() as c:
        if not x.allow_duplicate_file and one(c, "SELECT id FROM import_batches WHERE sha256=? AND status='imported'", (batch['sha256'],)):
            bad('This exact file has already been imported. Importing it again would create duplicate entries.', 409)
    backup = create_backup('before-import')
    created = {'customers': 0, 'suppliers': 0, 'products': 0}
    summary: dict = {'backup': backup.name}
    with tx() as c:
        locked = {r['period'] for r in rows(c, 'SELECT period FROM period_locks')}
        bid = scalar(c, 'SELECT id FROM import_batches WHERE token=?', (x.token,))
        cash_id = scalar(c, "SELECT id FROM accounts WHERE code='1000'")
        default_acc = x.receipts_account_id or cash_id
        for r in records:
            d = r.get('date') or r.get('opening_date')
            if kind not in ('customers', 'suppliers', 'products', 'legacy') and not r.get('date'):
                bad(f"Row for {r.get('customer') or r.get('supplier') or r.get('name') or ''} has no date. Enter the date in the preview.")
            if d and d[:7] in locked:
                bad(f'Entries dated {d} fall in a closed month ({d[:7]}). Unlock that month first.', 409)
        if kind == 'sales':
            summary.update(_commit_sales(c, bid, records, created, x.use_previous_balance, default_acc))
        elif kind == 'purchases':
            summary.update(_commit_purchases(c, bid, records, created, default_acc))
        elif kind in ('customers', 'suppliers'):
            summary.update(_commit_parties(c, bid, kind, records))
        elif kind == 'products':
            summary.update(_commit_products(c, bid, records))
        elif kind == 'expenses':
            summary.update(_commit_expenses(c, bid, records, default_acc))
        elif kind in ('receipts', 'payments'):
            summary.update(_commit_cash(c, bid, kind, records, created, default_acc))
        elif kind == 'legacy':
            from .legacy import commit_legacy
            summary.update(commit_legacy(c, bid, data))
        else:
            bad('Unsupported import type.')
        summary.update({f'{k}_created': v for k, v in created.items() if v})
        summary['warnings'] = data.get('warnings', [])
        c.execute("UPDATE import_batches SET status='imported', committed_at=?, summary_json=? WHERE id=?",
                  (datetime.now().isoformat(timespec='seconds'), json.dumps(summary, default=str), bid))
        audit(c, 'import', kind, bid, f"{batch['filename']}", {k: v for k, v in summary.items() if k != 'opening_changes'})
    return {'ok': True, 'summary': summary}


def _commit_sales(c, bid, records, created, use_prev, default_acc):
    invoices = lines = 0
    receipts_total = 0.0
    opening_changes = []
    seen_prev: set[int] = set()
    for r in sorted(records, key=lambda r: (r['date'], r.get('serial', 0))):
        cid = _get_customer(c, r['customer'], bid, created)
        prev = r2(r.get('previous_balance'))
        if prev and use_prev and cid not in seen_prev:
            seen_prev.add(cid)
            cu = one(c, 'SELECT * FROM customers WHERE id=?', (cid,))
            history = scalar(c, 'SELECT COUNT(*) FROM sales WHERE customer_id=? AND date<?', (cid, r['date'])) + scalar(c, 'SELECT COUNT(*) FROM payments WHERE customer_id=? AND date<?', (cid, r['date']))
            if not history and not cu['opening_balance']:
                od = (date.fromisoformat(r['date']) - timedelta(days=1)).isoformat()
                opening_changes.append({'customer_id': cid, 'opening_balance': cu['opening_balance'], 'opening_date': cu['opening_date']})
                c.execute('UPDATE customers SET opening_balance=?, opening_date=? WHERE id=?', (prev, od, cid))
        total = r2(r['total'])
        sale_id = None
        if total > 0:
            inv = text(r.get('invoice_no'))
            n = 1
            base_inv = inv
            while one(c, "SELECT id FROM sales WHERE kind='sale' AND invoice_no=?", (inv,)):
                n += 1
                inv = f'{base_inv}-{n}'
            gst_rate = float(r.get('gst_rate') or 0)
            gst = r2(total * gst_rate / 100)
            sale_id = c.execute('INSERT INTO sales(date,invoice_no,customer_id,kind,sale_type,gst_rate,subtotal,gst_amount,total,notes,batch_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                                (r['date'], inv, cid, 'sale', 'registered' if gst_rate else 'unregistered', gst_rate, total, gst, r2(total + gst),
                                 f"Imported ({r.get('status_label', '')})", bid)).lastrowid
            for it in r['items']:
                pid = _get_product(c, it, bid, created)
                c.execute('INSERT INTO sale_lines(sale_id,product_id,pieces,kg,rate,rate_per,amount) VALUES(?,?,?,?,?,?,?)',
                          (sale_id, pid, r6(it.get('pieces')), r6(it.get('kg')), r6(it['rate']), it.get('rate_per', 'pcs'), r2(it['amount'])))
                lines += 1
            for ch in r.get('charges') or []:
                c.execute('INSERT INTO sale_charges(sale_id,description,amount) VALUES(?,?,?)', (sale_id, ch['description'], r2(ch['amount'])))
            invoices += 1
        received = r2(r.get('received'))
        if received > 0:
            acc = _money_account_for(c, r.get('account'), default_acc)
            c.execute('INSERT INTO payments(date,direction,party_type,customer_id,account_id,amount,reference,description,batch_id) VALUES(?,?,?,?,?,?,?,?,?)',
                      (r['date'], 'in', 'customer', cid, acc, received, r.get('invoice_no') or '', 'Received (imported from report)', bid))
            receipts_total += received
    return {'invoices_imported': invoices, 'lines_imported': lines, 'receipts_total': r2(receipts_total), 'opening_changes': opening_changes,
            'opening_balances_set': len(opening_changes)}


def _commit_purchases(c, bid, records, created, default_acc):
    bills = lines = 0
    paid_total = 0.0
    for r in records:
        sid = _get_supplier(c, r['supplier'], bid, created)
        gst_rate = float(r.get('gst_rate') or 0)
        sub = r2(r['total'])
        gst = r2(sub * gst_rate / 100)
        pid = c.execute('INSERT INTO purchases(date,bill_no,supplier_id,kind,purchase_type,gst_rate,subtotal,gst_amount,total,notes,batch_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                        (r['date'], text(r.get('invoice_no')), sid, 'purchase', 'registered' if gst_rate else 'unregistered', gst_rate, sub, gst, r2(sub + gst), 'Imported', bid)).lastrowid
        if not text(r.get('invoice_no')):
            c.execute('UPDATE purchases SET bill_no=? WHERE id=?', (f'PUR-{pid:04d}', pid))
        for it in r['items']:
            if r6(it['qty']) <= 0:
                bad(f"Bill {r.get('invoice_no') or ''} ({r['supplier']}): quantity must be more than zero.")
            prod = _get_product(c, it, bid, created)
            c.execute('INSERT INTO purchase_lines(purchase_id,product_id,qty,rate,amount) VALUES(?,?,?,?,?)', (pid, prod, r6(it['qty']), r6(it['rate']), r2(it['amount'])))
            lines += 1
        paid = r2(r.get('paid'))
        if paid > 0:
            acc = _money_account_for(c, r.get('account'), default_acc)
            c.execute('INSERT INTO payments(date,direction,party_type,supplier_id,account_id,amount,reference,description,purchase_id,batch_id) VALUES(?,?,?,?,?,?,?,?,?,?)',
                      (r['date'], 'out', 'supplier', sid, acc, paid, r.get('invoice_no') or '', 'Paid with bill (imported)', pid, bid))
            paid_total += paid
        bills += 1
    return {'bills_imported': bills, 'lines_imported': lines, 'paid_total': r2(paid_total)}


def _commit_parties(c, bid, kind, records):
    made = skipped = 0
    for r in records:
        if one(c, f'SELECT id FROM {kind} WHERE name=?', (r['name'],)):
            skipped += 1
            continue
        c.execute(f'INSERT INTO {kind}(name,phone,address,ntn,opening_balance,opening_date,batch_id) VALUES(?,?,?,?,?,?,?)',
                  (r['name'], r.get('phone', ''), r.get('address', ''), r.get('ntn', ''), r2(r.get('opening_balance')), r.get('opening_date') or '2000-01-01', bid))
        made += 1
    return {f'{kind}_imported': made, 'skipped_existing': skipped}


def _commit_products(c, bid, records):
    made = skipped = 0
    for r in records:
        if one(c, 'SELECT id FROM products WHERE name=?', (r['name'],)):
            skipped += 1
            continue
        c.execute('INSERT INTO products(name,category,unit,weight_grams,valuation_rate,sale_rate,reorder_level,opening_qty,opening_date,batch_id) VALUES(?,?,?,?,?,?,?,?,?,?)',
                  (r['name'], r['category'], r['unit'] or 'pcs', max(0, r['weight_grams']), max(0, r['valuation_rate']), max(0, r['sale_rate']), max(0, r['reorder_level']), max(0, r['opening_qty']), r.get('opening_date') or '2000-01-01', bid))
        made += 1
    return {'items_imported': made, 'skipped_existing': skipped}


def _commit_expenses(c, bid, records, default_acc):
    made = 0
    total = 0.0
    for r in records:
        cat = one(c, 'SELECT id FROM expense_categories WHERE name=?', (r['category'],))
        if cat:
            cat_id = cat['id']
        else:
            from .api_masters import _next_code
            acc = one(c, "SELECT id FROM accounts WHERE name=? AND type='expense'", (r['category'],))
            acc_id = acc['id'] if acc else c.execute("INSERT INTO accounts(code,name,type) VALUES(?,?,'expense')", (_next_code(c, 'expense', ''), r['category'])).lastrowid
            cat_id = c.execute('INSERT INTO expense_categories(name,account_id) VALUES(?,?)', (r['category'], acc_id)).lastrowid
        acc = _money_account_for(c, r.get('account'), default_acc)
        c.execute('INSERT INTO expenses(date,category_id,description,paid_to,amount,account_id,notes,batch_id) VALUES(?,?,?,?,?,?,?,?)',
                  (r['date'], cat_id, r.get('description', ''), r.get('paid_to', ''), r['amount'], acc, 'Imported', bid))
        made += 1
        total += r['amount']
    return {'expenses_imported': made, 'total': r2(total)}


def _commit_cash(c, bid, kind, records, created, default_acc):
    made = 0
    total = 0.0
    for r in records:
        acc = _money_account_for(c, r.get('account'), default_acc)
        if kind == 'receipts':
            cid = _get_customer(c, r['customer'], bid, created)
            c.execute('INSERT INTO payments(date,direction,party_type,customer_id,account_id,amount,reference,description,batch_id) VALUES(?,?,?,?,?,?,?,?,?)',
                      (r['date'], 'in', 'customer', cid, acc, r['amount'], r.get('reference', ''), r.get('description', '') or 'Imported receipt', bid))
        else:
            sid = _get_supplier(c, r['supplier'], bid, created)
            c.execute('INSERT INTO payments(date,direction,party_type,supplier_id,account_id,amount,reference,description,batch_id) VALUES(?,?,?,?,?,?,?,?,?)',
                      (r['date'], 'out', 'supplier', sid, acc, r['amount'], r.get('reference', ''), r.get('description', '') or 'Imported payment', bid))
        made += 1
        total += r['amount']
    return {f'{kind}_imported': made, 'total': r2(total)}


@router.get('/batches')
def batches():
    with ro() as c:
        data = rows(c, "SELECT id, filename, import_type, status, created_at, committed_at, undone_at, summary_json FROM import_batches WHERE status<>'preview' ORDER BY id DESC LIMIT 100")
    for r in data:
        try:
            r['summary'] = json.loads(r.pop('summary_json') or '{}')
            r['summary'].pop('opening_changes', None)
        except ValueError:
            r['summary'] = {}
    return data


@router.post('/batches/{bid}/undo')
def undo(bid: int):
    """Remove everything that one import created (a backup is taken first)."""
    with ro() as c:
        b = one(c, 'SELECT * FROM import_batches WHERE id=?', (bid,))
    if not b or b['status'] != 'imported':
        bad('Only a completed import can be undone.', 409)
    if b['import_type'] == 'legacy':
        bad('A full migration from the old database is undone by restoring the "before-import" backup (Settings & Backup → Restore).', 409)
    backup = create_backup('before-undo-import')
    with tx() as c:
        locked = {r['period'] for r in rows(c, 'SELECT period FROM period_locks')}
        for t in ('sales', 'purchases', 'payments', 'expenses', 'productions', 'stock_adjustments'):
            for r in rows(c, f'SELECT DISTINCT substr(date,1,7) p FROM {t} WHERE batch_id=?', (bid,)):
                if r['p'] in locked:
                    bad(f'This import has entries in the closed month {r["p"]}. Unlock it first.', 409)
        affected = {r['product_id'] for r in rows(c, '''SELECT l.product_id FROM purchase_lines l JOIN purchases p ON p.id=l.purchase_id WHERE p.batch_id=?
            UNION SELECT product_id FROM productions WHERE batch_id=? UNION SELECT i.product_id FROM production_inputs i JOIN productions p ON p.id=i.production_id WHERE p.batch_id=?
            UNION SELECT product_id FROM stock_adjustments WHERE batch_id=? UNION SELECT id FROM products WHERE batch_id=?''', (bid,) * 5)}
        removed = {}
        for t in ('payments', 'sales', 'purchases', 'expenses', 'stock_adjustments', 'productions', 'investor_entries', 'partner_entries', 'payroll', 'assets', 'journals', 'transfers'):
            cols = {r['name'] for r in rows(c, f'PRAGMA table_info({t})')}
            if 'batch_id' in cols:
                removed[t] = c.execute(f'DELETE FROM {t} WHERE batch_id=?', (bid,)).rowcount
        summary = json.loads(b['summary_json'] or '{}')
        for ch in summary.get('opening_changes', []):
            c.execute('UPDATE customers SET opening_balance=?, opening_date=? WHERE id=?', (ch['opening_balance'], ch['opening_date'], ch['customer_id']))
        kept = 0
        for t, refs in (('customers', ('sales', 'payments', 'stock_adjustments')), ('suppliers', ('purchases', 'payments')),
                        ('products', ('sale_lines', 'purchase_lines', 'productions', 'production_inputs', 'stock_adjustments'))):
            fk = {'customers': 'customer_id', 'suppliers': 'supplier_id', 'products': 'product_id'}[t]
            for r in rows(c, f'SELECT id FROM {t} WHERE batch_id=?', (bid,)):
                used = sum(scalar(c, f'SELECT COUNT(*) FROM {ref} WHERE {fk}=?', (r['id'],)) for ref in refs)
                if used:
                    c.execute(f'UPDATE {t} SET batch_id=NULL WHERE id=?', (r['id'],))
                    kept += 1
                else:
                    c.execute(f'DELETE FROM {t} WHERE id=?', (r['id'],))
                    removed[t] = removed.get(t, 0) + 1
        from .api_masters import assert_not_negative
        assert_not_negative(c, [p for p in affected if one(c, 'SELECT id FROM products WHERE id=?', (p,))], 'Undoing this import')
        c.execute("UPDATE import_batches SET status='undone', undone_at=? WHERE id=?", (datetime.now().isoformat(timespec='seconds'), bid))
        audit(c, 'undo-import', b['import_type'], bid, b['filename'], removed)
    return {'ok': True, 'removed': removed, 'kept_in_use': kept, 'backup': backup.name}
