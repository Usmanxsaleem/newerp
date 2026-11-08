"""Reading client spreadsheets / PDFs: the August sales-report format and simple templates."""
from __future__ import annotations

import csv
import io
import re
from datetime import date
from pathlib import Path

from fastapi import HTTPException

from .common import num, parse_any_date, text


def norm(value) -> str:
    return re.sub(r'[^a-z0-9]+', '', str(value or '').strip().lower())


def guess_category(name: str):
    """(category, unit) guessed from an item description; the user can correct it later."""
    n = norm(name)
    if 'preform' in n or 'prefrom' in n or re.fullmatch(r'\d+(\.\d+)?g(mix|pure|blue|clear|green|brown|white)?\w*', n):
        return 'preform', 'pcs'
    if any(t in n for t in ('resin', 'crush', 'petflake', 'flakes', 'hdpe', 'ldpe', 'masterbatch', 'granule', 'colour', 'color', 'dana')):
        return 'raw', 'kg'
    if any(t in n for t in ('cap', 'seal', 'handle', 'shrink', 'label', 'carton', 'tape', 'wrap', 'poly')):
        return 'raw', 'pcs'
    return 'bottle', 'pcs'


def read_rows(content: bytes, filename: str):
    ext = Path(filename).suffix.lower()
    if ext == '.csv':
        for enc in ('utf-8-sig', 'cp1252', 'latin-1'):
            try:
                return list(csv.reader(io.StringIO(content.decode(enc)))), 'CSV'
            except UnicodeDecodeError:
                continue
    if ext == '.xls':
        try:
            import xlrd
        except ImportError:
            raise HTTPException(400, 'Old .xls files need xlrd. Save the file as .xlsx and try again.')
        book = xlrd.open_workbook(file_contents=content)
        sheet = max(book.sheets(), key=lambda s: s.nrows)
        out = []
        for r in range(sheet.nrows):
            row = []
            for ci in range(sheet.ncols):
                cell = sheet.cell(r, ci)
                if cell.ctype == xlrd.XL_CELL_DATE:
                    try:
                        row.append(xlrd.xldate.xldate_as_datetime(cell.value, book.datemode))
                        continue
                    except Exception:
                        pass
                row.append(cell.value)
            out.append(row)
        return out, sheet.name
    from openpyxl import load_workbook
    try:
        wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as exc:
        raise HTTPException(400, f'Cannot read this Excel file ({exc}). Open it in Excel, "Save As" .xlsx, and try again.')
    best, best_name, best_score = [], '', -1
    for ws in wb.worksheets:
        data = [list(r) for r in ws.iter_rows(values_only=True)]
        score = len(data)
        for row in data[:30]:
            heads = {norm(x) for x in row if x is not None}
            if len(heads & {'customer', 'supplier', 'date', 'description', 'amount', 'name', 'product', 'quantity', 'pieces'}) >= 2:
                score += 100000
                break
        if score > best_score:
            best, best_name, best_score = data, ws.title, score
    wb.close()
    return best, best_name


ALIASES = {
    'serial': ('srno', 'serialno', 'serial', 'sno', 'sr'),
    'customer': ('customer', 'customername', 'buyer', 'client', 'party', 'partyname'),
    'supplier': ('supplier', 'suppliername', 'vendor', 'vendorname', 'seller'),
    'date': ('date', 'invoicedate', 'transactiondate', 'billdate', 'purchasedate', 'saledate', 'paymentdate'),
    'invoice_no': ('invoiceno', 'invoicenumber', 'invoice', 'billno', 'billnumber', 'referenceno', 'voucher', 'voucherno', 'ref', 'reference'),
    'description': ('description', 'product', 'productname', 'item', 'itemname', 'stockitem', 'particulars', 'name'),
    'unit_price': ('unitprice', 'rate', 'price', 'unitrate', 'saleprice', 'purchaserate'),
    'qty': ('pieces', 'quantity', 'qty', 'units', 'pcs'),
    'unit': ('unitname', 'unit', 'uom', 'unitofmeasure'),
    'kg': ('inkgs', 'kg', 'kgs', 'weight', 'weightkg', 'inkg'),
    'amount': ('amount', 'lineamount', 'netamount', 'value', 'totalvalue'),
    'total': ('totalamount', 'invoicetotal', 'grandtotal', 'billamount'),
    'status': ('status', 'paymentstatus', 'paidstatus', 'settlement'),
    'paid': ('paid', 'paidnow', 'amountpaid', 'received', 'receivednow'),
    'category': ('category', 'stockcategory', 'productcategory', 'expensecategory', 'head', 'expensehead', 'type'),
    'opening_qty': ('openingqty', 'openingquantity', 'stockqty', 'quantityonhand', 'currentqty', 'currentstock', 'stock'),
    'rate': ('valuationrate', 'openingcost', 'unitcost', 'costperunit', 'averagecost', 'cost'),
    'weight_grams': ('weightgrams', 'grams', 'weightg', 'gram'),
    'reorder_level': ('reorderlevel', 'minimumstock', 'minstock'),
    'opening_balance': ('openingbalance', 'balance', 'previousbalance', 'prevbalance'),
    'opening_date': ('openingdate', 'balanceasof', 'asofdate', 'openingbalancedate'),
    'phone': ('phone', 'mobile', 'contact', 'phoneno', 'cell'),
    'address': ('address', 'location', 'city'),
    'ntn': ('ntn', 'strn', 'ntnstrn'),
    'gst_rate': ('gstrate', 'taxrate', 'gstpercent', 'gst'),
    'tax_type': ('purchasetype', 'saletype', 'registeredstatus', 'registered'),
    'account': ('paymentaccount', 'paidfrom', 'account', 'cashbank', 'bank', 'mode', 'paymentmode'),
    'paid_to': ('paidto', 'payee'),
}


def header_map(header) -> dict:
    normalized = [norm(x) for x in header]
    out = {}
    for key, opts in ALIASES.items():
        for ix, value in enumerate(normalized):
            if value in opts and ix not in out.values():
                out[key] = ix
                break
    return out


def cell(row, mapping, key, default=None):
    ix = mapping.get(key)
    return row[ix] if ix is not None and ix < len(row) else default


def _detect_year(rows):
    for row in rows[:25]:
        for val in row:
            m = re.search(r'(?:19|20)\d{2}', str(val or ''))
            if m:
                return int(m.group(0))
    return date.today().year


def _status_payment(statuses, total, warnings, label):
    texts = [text(x) for x in statuses if text(x)]
    merged = ' '.join(texts).lower()
    for t in texts:
        if 'pend' in t.lower() or 'due' in t.lower() or 'baqi' in t.lower():
            numbers = re.findall(r'\d[\d,]*(?:\.\d+)?', t)
            pending = num(numbers[0]) if numbers else float(total)
            pending = max(0.0, min(float(total), float(pending or 0)))
            return round(total - pending, 2), 'PENDING ' + (f'{pending:,.0f}' if numbers else 'FULL')
    if any(x in merged for x in ('received', 'paid', 'complete', 'clear', 'done', 'cash')):
        return round(total, 2), 'RECEIVED'
    if any(x in merged for x in ('unpaid', 'credit')):
        return 0.0, 'UNPAID'
    warnings.append(f'{label}: payment status is blank or unclear — treated as NOT received. Enter the received amount in the preview if it was paid.')
    return 0.0, 'UNKNOWN'


def _rate_basis(pieces, kg, rate, amount):
    if pieces and rate and abs(pieces * rate - amount) <= max(1.0, amount * 0.001):
        return 'pcs', rate
    if kg and rate and abs(kg * rate - amount) <= max(1.0, amount * 0.001):
        return 'kg', rate
    if pieces:
        return 'pcs', round(amount / pieces, 6)
    if kg:
        return 'kg', round(amount / kg, 6)
    return 'pcs', rate or 0


def parse_sales_report(rows, filename):
    """Client format: Sr No | CUSTOMER | DATE | INVOICE No | Description | Unit price | Pieces | IN kg | Amount | Total amount | Status."""
    header_idx = mapping = None
    for i, row in enumerate(rows[:40]):
        m = header_map(row)
        if all(k in m for k in ('customer', 'date', 'description', 'amount')) and ('qty' in m or 'kg' in m):
            header_idx, mapping = i, m
            break
    if header_idx is None:
        return None
    if any(k in mapping for k in ('paid', 'account', 'gst_rate')):
        return None  # this is the simple sales template, not the monthly report layout
    year = _detect_year(rows[:header_idx + 1])
    invoices, warnings = [], []
    current = None
    pending_desc: list[str] = []

    def flush():
        nonlocal current
        if not current:
            return
        items = current['items']
        lines_total = round(sum(i['amount'] for i in items) + sum(a['amount'] for a in current['charges']), 2)
        prev = round(current['previous_balance'], 2)
        computed = round(prev + lines_total, 2)
        reported = current.pop('reported_total', None)
        label = f"{current['customer']} ({current['date'] or 'no date'})"
        if reported is not None and abs(float(reported) - computed) > 0.05:
            warnings.append(f'{label}: printed total {reported:,.2f} differs from lines + previous balance {computed:,.2f}. Check this invoice.')
        current['total'] = lines_total
        current['report_total'] = computed
        current['received'], current['status_label'] = _status_payment(current.pop('statuses'), computed, warnings, label)
        if lines_total <= 0 and prev <= 0:
            warnings.append(f'{label}: empty invoice skipped.')
        else:
            invoices.append(current)
        current = None

    for row in rows[header_idx + 1:]:
        if not row or not any(v not in (None, '') for v in row):
            continue
        customer = text(cell(row, mapping, 'customer'))
        iso = parse_any_date(cell(row, mapping, 'date'), year)
        inv_src = text(cell(row, mapping, 'invoice_no'))
        serial = num(cell(row, mapping, 'serial'))
        changed = bool(current and (customer.casefold() != current['customer'].casefold() or (iso and iso != current['date']) or (inv_src and inv_src != current['source_invoice_no'])))
        if customer and (serial is not None or current is None or changed):
            flush()
            pending_desc = []
            current = {'serial': int(serial) if serial is not None else len(invoices) + 1, 'customer': customer, 'date': iso,
                       'source_invoice_no': inv_src, 'invoice_no': inv_src, 'items': [], 'charges': [], 'previous_balance': 0.0,
                       'reported_total': num(cell(row, mapping, 'total')), 'statuses': []}
            if not iso:
                warnings.append(f'{customer} (row with Sr {current["serial"]}): no invoice date in the file — enter the date in the preview before importing.')
        if current is None:
            continue
        st = cell(row, mapping, 'status')
        if text(st):
            current['statuses'].append(st)
        if current.get('reported_total') is None:
            current['reported_total'] = num(cell(row, mapping, 'total'))
        desc = text(cell(row, mapping, 'description'))
        raw_desc = str(cell(row, mapping, 'description') or '')
        desc_lines = [a.strip() for a in raw_desc.splitlines() if a.strip()]
        qty = num(cell(row, mapping, 'qty'))
        kg = num(cell(row, mapping, 'kg'))
        rate = num(cell(row, mapping, 'unit_price'))
        amount = num(cell(row, mapping, 'amount'))
        if len(desc_lines) > 1:
            pending_desc.extend(desc_lines[1:])
            desc = ' '.join(desc_lines[0].split())
        elif not desc_lines and (qty or amount) and pending_desc:
            desc = pending_desc.pop(0)
        if not desc:
            continue
        nd = norm(desc)
        if any(t in nd for t in ('prevbalance', 'previousbalance', 'balancebroughtforward', 'openingbalance', 'oldbalance', 'pichla')):
            amt = amount if amount is not None else ((rate or 0) * (qty or 0))
            current['previous_balance'] = round(current['previous_balance'] + (amt or 0), 2)
            continue
        if (qty is None or qty <= 0) and (kg is None or kg <= 0):
            if amount is None or amount == 0:
                warnings.append(f"{current['customer']} ({current['date']}): '{desc}' has no quantity or amount — skipped.")
                continue
            current['charges'].append({'description': desc, 'amount': round(float(amount), 2)})
            continue
        if amount is None or amount <= 0:
            base = qty if qty else kg
            if not rate:
                warnings.append(f"{current['customer']} ({current['date']}): '{desc}' has quantity but no rate/amount — skipped.")
                continue
            amount = base * rate
        rate_per, rate_v = _rate_basis(qty or 0, kg or 0, rate or 0, float(amount))
        category, unit = guess_category(desc)
        current['items'].append({'product': desc, 'pieces': round(float(qty or 0), 6), 'kg': round(float(kg or 0), 6), 'rate': round(float(rate_v), 6),
                                 'rate_per': rate_per, 'amount': round(float(amount), 2), 'category': category, 'unit': unit})
    flush()
    if not invoices:
        return None
    for n, inv in enumerate(invoices, 1):
        if not inv['invoice_no']:
            inv['invoice_no'] = f"HIST-{(inv['date'] or str(year))[:7].replace('-', '')}-{inv['serial']:03d}"
    return {'type': 'sales', 'format': 'Client sales report', 'records': invoices, 'warnings': warnings,
            'report_total': round(sum(r['report_total'] for r in invoices), 2), 'line_count': sum(len(r['items']) + len(r['charges']) for r in invoices)}


def parse_pdf_sales(content, filename):
    import pdfplumber
    rows, year_hint = [], None
    try:
        with pdfplumber.open(io.BytesIO(content)) as pdf:
            for page in pdf.pages:
                t = page.extract_text() or ''
                y = re.search(r'(?:FOR\s+.*?\s*,?\s*)((?:19|20)\d{2})', t, re.I)
                if y:
                    year_hint = int(y.group(1))
                for table in page.extract_tables() or []:
                    rows.extend([list(r or []) for r in table])
    except Exception as exc:
        raise HTTPException(400, f'Could not read the PDF table ({exc}).')
    if not rows:
        raise HTTPException(400, 'No table found in this PDF. Scanned/photo PDFs cannot be read — please use the Excel file.')
    if year_hint:
        rows.insert(0, [f'REPORT YEAR {year_hint}'])
    data = parse_sales_report(rows, filename)
    if not data:
        raise HTTPException(400, 'Could not find the sales report columns in this PDF.')
    return data


TEMPLATES = {
    'customers': (['name', 'phone', 'address', 'ntn', 'opening_balance', 'opening_date'], ['Example Customer', '0300-0000000', 'Lahore', '', '25000', '2023-07-01']),
    'suppliers': (['name', 'phone', 'address', 'ntn', 'opening_balance', 'opening_date'], ['Example Supplier', '', 'Karachi', '', '0', '2023-07-01']),
    'products': (['name', 'category', 'unit', 'weight_grams', 'opening_qty', 'valuation_rate', 'sale_rate', 'reorder_level', 'opening_date'],
                 ['PET Resin', 'raw', 'kg', '', '1000', '320', '', '200', '2023-07-01']),
    'sales': (['date', 'invoice_no', 'customer', 'product', 'pieces', 'kg', 'rate', 'amount', 'received', 'account', 'gst_rate'],
              ['2023-07-01', 'INV-1001', 'Example Customer', '500ML BOTTLE', '1000', '', '26.5', '26500', '26500', 'Cash', '']),
    'purchases': (['date', 'bill_no', 'supplier', 'product', 'quantity', 'rate', 'amount', 'paid', 'account', 'gst_rate'],
                  ['2023-07-01', 'B-55', 'Example Supplier', 'PET Resin', '1000', '320', '320000', '100000', 'Bank', '']),
    'expenses': (['date', 'category', 'description', 'paid_to', 'amount', 'account'], ['2023-07-05', 'Electricity', 'July bill', 'LESCO', '85000', 'Bank']),
    'receipts': (['date', 'customer', 'amount', 'account', 'reference', 'description'], ['2023-07-10', 'Example Customer', '20000', 'Cash', 'R-1', 'Cash received']),
    'payments': (['date', 'supplier', 'amount', 'account', 'reference', 'description'], ['2023-07-12', 'Example Supplier', '50000', 'Bank', 'CHQ-12', 'Cheque payment']),
}


def template_csv(kind: str) -> bytes:
    head, example = TEMPLATES[kind]
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(head)
    w.writerow(example)
    return out.getvalue().encode('utf-8-sig')


def template_xlsx(kind: str) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    head, example = TEMPLATES[kind]
    wb = Workbook()
    ws = wb.active
    ws.title = kind
    ws.append(head)
    ws.append(example)
    for cell_ in ws[1]:
        cell_.font = Font(bold=True, color='FFFFFF')
        cell_.fill = PatternFill('solid', fgColor='1F3A5F')
    for col in ws.columns:
        ws.column_dimensions[col[0].column_letter].width = 18
    bio = io.BytesIO()
    wb.save(bio)
    return bio.getvalue()


REQUIRED = {
    'customers': ['description'], 'suppliers': ['description'], 'products': ['description'],
    'sales': ['date', 'customer', 'description'], 'purchases': ['date', 'supplier', 'description', 'qty'],
    'expenses': ['date', 'amount'], 'receipts': ['date', 'customer', 'amount'], 'payments': ['date', 'supplier', 'amount'],
}


def parse_template(rows, kind: str):
    header_idx = mapping = None
    for i, row in enumerate(rows[:40]):
        m = header_map(row)
        nh = [norm(v) for v in row]
        if kind in ('customers', 'suppliers', 'products') and 'description' not in m:
            for alt in ('name', 'customer', 'supplier', 'item', 'product'):
                if alt in nh:
                    m['description'] = nh.index(alt)
                    break
        if kind == 'purchases' and 'qty' not in m and 'quantity' in nh:
            m['qty'] = nh.index('quantity')
        if kind == 'products' and 'rate' not in m and 'valuationrate' in nh:
            m['rate'] = nh.index('valuationrate')
        if kind == 'sales' and 'paid' not in m and 'received' in nh:
            m['paid'] = nh.index('received')
        if all(k in m for k in REQUIRED[kind]):
            header_idx, mapping = i, m
            break
    if header_idx is None:
        need = ', '.join(REQUIRED[kind])
        raise HTTPException(400, f'Could not find the column headings for {kind}. The first row must contain columns like: {need}. Download the template to see the exact layout.')
    records, warnings = [], []
    if kind in ('customers', 'suppliers', 'products', 'expenses', 'receipts', 'payments'):
        for n, row in enumerate(rows[header_idx + 1:], header_idx + 2):
            if not any(v not in (None, '') for v in row):
                continue
            if kind in ('customers', 'suppliers'):
                name = text(cell(row, mapping, 'description'))
                if not name:
                    continue
                records.append({'row': n, 'name': name, 'phone': text(cell(row, mapping, 'phone')), 'address': text(cell(row, mapping, 'address')),
                                'ntn': text(cell(row, mapping, 'ntn')), 'opening_balance': num(cell(row, mapping, 'opening_balance')) or 0,
                                'opening_date': parse_any_date(cell(row, mapping, 'opening_date'))})
            elif kind == 'products':
                name = text(cell(row, mapping, 'description'))
                if not name:
                    continue
                gcat, gunit = guess_category(name)
                cat = norm(cell(row, mapping, 'category'))
                cat = {'raw': 'raw', 'rawmaterial': 'raw', 'material': 'raw', 'preform': 'preform', 'preforms': 'preform', 'bottle': 'bottle', 'bottles': 'bottle', 'finished': 'bottle'}.get(cat, gcat)
                if (num(cell(row, mapping, 'opening_qty')) or 0) < 0:
                    warnings.append(f'Row {n} ({name}): negative opening quantity set to 0.')
                records.append({'row': n, 'name': name, 'category': cat, 'unit': text(cell(row, mapping, 'unit')) or gunit,
                                'weight_grams': num(cell(row, mapping, 'weight_grams')) or 0, 'opening_qty': max(0.0, num(cell(row, mapping, 'opening_qty')) or 0),
                                'valuation_rate': num(cell(row, mapping, 'rate')) or 0, 'sale_rate': num(cell(row, mapping, 'unit_price')) or 0,
                                'reorder_level': num(cell(row, mapping, 'reorder_level')) or 0, 'opening_date': parse_any_date(cell(row, mapping, 'opening_date'))})
            else:
                d = parse_any_date(cell(row, mapping, 'date'))
                amt = num(cell(row, mapping, 'amount'))
                if not d or not amt or amt <= 0:
                    warnings.append(f'Row {n}: missing/invalid date or amount — skipped.')
                    continue
                rec = {'row': n, 'date': d, 'amount': round(amt, 2), 'account': text(cell(row, mapping, 'account')) or 'Cash',
                       'reference': text(cell(row, mapping, 'invoice_no')), 'description': text(cell(row, mapping, 'description'))}
                if kind == 'expenses':
                    rec.update({'category': text(cell(row, mapping, 'category')) or 'Miscellaneous', 'paid_to': text(cell(row, mapping, 'paid_to'))})
                elif kind == 'receipts':
                    rec['customer'] = text(cell(row, mapping, 'customer'))
                    if not rec['customer']:
                        warnings.append(f'Row {n}: customer missing — skipped.')
                        continue
                else:
                    rec['supplier'] = text(cell(row, mapping, 'supplier'))
                    if not rec['supplier']:
                        warnings.append(f'Row {n}: supplier missing — skipped.')
                        continue
                records.append(rec)
    else:
        grouped: dict = {}
        party_key = 'customer' if kind == 'sales' else 'supplier'
        for n, row in enumerate(rows[header_idx + 1:], header_idx + 2):
            if not any(v not in (None, '') for v in row):
                continue
            party = text(cell(row, mapping, party_key))
            d = parse_any_date(cell(row, mapping, 'date'))
            prod = text(cell(row, mapping, 'description'))
            qty = num(cell(row, mapping, 'qty'))
            kg = num(cell(row, mapping, 'kg'))
            rate = num(cell(row, mapping, 'unit_price')) if 'unit_price' in mapping else num(cell(row, mapping, 'rate'))
            amount = num(cell(row, mapping, 'amount'))
            inv = text(cell(row, mapping, 'invoice_no'))
            if not party or not d or not prod:
                warnings.append(f'Row {n}: date, {party_key} or product missing — skipped.')
                continue
            base = qty or kg
            if (qty is not None and qty < 0) or (kg is not None and kg < 0) or (rate is not None and rate < 0) or (amount is not None and amount < 0):
                warnings.append(f'Row {n}: negative quantity / rate / amount — skipped (enter returns separately).')
                continue
            if not base or (not rate and not amount):
                warnings.append(f'Row {n}: quantity and rate/amount are required — skipped.')
                continue
            if not amount:
                amount = base * rate
            key = (party.casefold(), d, inv or f'NOINV-{party.casefold()}-{d}')
            if key not in grouped:
                grouped[key] = {'row': n, 'date': d, 'invoice_no': inv, party_key: party, 'items': [], 'paid_raw': None,
                                'account': text(cell(row, mapping, 'account')) or 'Cash', 'gst_rate': num(cell(row, mapping, 'gst_rate')) or 0,
                                'status': text(cell(row, mapping, 'status'))}
            g = grouped[key]
            p = num(cell(row, mapping, 'paid'))
            if p is not None:
                g['paid_raw'] = round((g['paid_raw'] or 0) + p, 2)
            category, unit = guess_category(prod)
            if kind == 'sales':
                rate_per, rate_v = _rate_basis(qty or 0, kg or 0, rate or 0, float(amount))
                g['items'].append({'product': prod, 'pieces': qty or 0, 'kg': kg or 0, 'rate': rate_v, 'rate_per': rate_per, 'amount': round(float(amount), 2), 'category': category, 'unit': unit})
            else:
                g['items'].append({'product': prod, 'qty': qty or kg, 'rate': round(float(amount) / float(qty or kg), 6), 'amount': round(float(amount), 2), 'category': category, 'unit': unit})
        for g in grouped.values():
            sub = round(sum(i['amount'] for i in g['items']), 2)
            total = round(sub * (1 + (g['gst_rate'] or 0) / 100), 2)
            if kind == 'sales':
                if g['paid_raw'] is None:
                    received, label = _status_payment([g['status']], total, warnings, f"{g['customer']} {g['date']}") if g['status'] else (0.0, 'NOT RECEIVED')
                else:
                    received, label = min(total, max(0, g['paid_raw'])), 'FROM FILE'
                g.update({'total': sub, 'report_total': total, 'received': received, 'status_label': label, 'previous_balance': 0.0, 'charges': []})
            else:
                g.update({'total': sub, 'report_total': total, 'paid': min(total, max(0, g['paid_raw'] or 0))})
            g.pop('paid_raw', None)
            records.append(g)
    if not records:
        raise HTTPException(400, f'No valid {kind} rows were found in this file.')
    return {'type': kind, 'format': 'Template', 'records': records, 'warnings': warnings,
            'line_count': sum(len(r.get('items', [])) for r in records)}
