"""Excel (.xlsx) and PDF generation for any report or list on screen."""
from __future__ import annotations

import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from .db import DESKTOP, EXPORT_DIR  # noqa: F401  (EXPORT_DIR re-exported)


def safe_name(title: str, ext: str) -> str:
    base = re.sub(r'[^A-Za-z0-9 _-]+', '', title).strip().replace(' ', '_')[:60] or 'report'
    return f"{base}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.{ext}"


def open_file(path: Path) -> bool:
    """In the desktop app, open the generated file with Excel / the PDF viewer."""
    if not DESKTOP:
        return False
    try:
        if sys.platform.startswith('win'):
            os.startfile(str(path))  # type: ignore[attr-defined]
        elif sys.platform == 'darwin':
            subprocess.Popen(['open', str(path)])
        else:
            subprocess.Popen(['xdg-open', str(path)])
        return True
    except Exception:
        return False


def _fmt(v, typ):
    if v is None or v == '':
        return ''
    if typ in ('money', 'number', 'qty'):
        try:
            f = float(v)
        except (TypeError, ValueError):
            return str(v)
        if typ == 'money':
            return f'{f:,.2f}'
        return f'{f:,.3f}'.rstrip('0').rstrip('.') if f % 1 else f'{f:,.0f}'
    return str(v)


def write_xlsx(path: Path, company: str, title: str, subtitle: str, sections: list[dict]) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = re.sub(r'[\\/*?:\[\]]', '', title)[:31] or 'Report'
    thin = Side(style='thin', color='D0D7E2')
    head_fill = PatternFill('solid', fgColor='1F3A5F')
    total_fill = PatternFill('solid', fgColor='EEF3FA')
    row = 1
    ws.cell(row=row, column=1, value=company).font = Font(bold=True, size=14)
    row += 1
    ws.cell(row=row, column=1, value=title).font = Font(bold=True, size=12)
    row += 1
    if subtitle:
        ws.cell(row=row, column=1, value=subtitle).font = Font(italic=True, color='555555')
        row += 1
    ws.cell(row=row, column=1, value=f"Generated {datetime.now().strftime('%d-%b-%Y %H:%M')}").font = Font(size=9, color='888888')
    row += 2
    widths: dict[int, int] = {}
    for sec in sections:
        cols = sec.get('columns') or []
        if sec.get('title'):
            ws.cell(row=row, column=1, value=sec['title']).font = Font(bold=True, size=11, color='1F3A5F')
            row += 1
        for ci, col in enumerate(cols, 1):
            cell = ws.cell(row=row, column=ci, value=col.get('label') or col['key'])
            cell.font = Font(bold=True, color='FFFFFF')
            cell.fill = head_fill
            cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
            cell.border = Border(top=thin, bottom=thin, left=thin, right=thin)
            widths[ci] = max(widths.get(ci, 8), len(str(cell.value)) + 2)
        row += 1
        for r in sec.get('rows') or []:
            for ci, col in enumerate(cols, 1):
                v = r.get(col['key'])
                typ = col.get('type', 'text')
                if typ in ('money', 'number', 'qty') and v not in (None, ''):
                    try:
                        v = float(v)
                    except (TypeError, ValueError):
                        pass
                cell = ws.cell(row=row, column=ci, value=v)
                cell.border = Border(bottom=thin)
                if typ == 'money':
                    cell.number_format = '#,##0.00;[Red](#,##0.00)'
                elif typ in ('number', 'qty'):
                    cell.number_format = '#,##0.###'
                widths[ci] = min(60, max(widths.get(ci, 8), len(_fmt(v, typ)) + 2))
            row += 1
        totals = sec.get('totals')
        if totals:
            for ci, col in enumerate(cols, 1):
                v = totals.get(col['key'])
                if ci == 1 and v is None:
                    v = 'TOTAL'
                cell = ws.cell(row=row, column=ci, value=v)
                cell.font = Font(bold=True)
                cell.fill = total_fill
                if col.get('type') == 'money':
                    cell.number_format = '#,##0.00;[Red](#,##0.00)'
                elif col.get('type') in ('number', 'qty'):
                    cell.number_format = '#,##0.###'
            row += 1
        row += 1
    for ci, w in widths.items():
        ws.column_dimensions[get_column_letter(ci)].width = max(10, w)
    ws.freeze_panes = None
    ws.page_setup.orientation = 'landscape'
    ws.page_setup.fitToWidth = 1
    wb.save(path)


def write_pdf(path: Path, company: str, title: str, subtitle: str, sections: list[dict]) -> None:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    max_cols = max([len(s.get('columns') or []) for s in sections] + [1])
    page = landscape(A4) if max_cols > 6 else A4
    doc = SimpleDocTemplate(str(path), pagesize=page, leftMargin=12 * mm, rightMargin=12 * mm, topMargin=12 * mm, bottomMargin=12 * mm, title=title)
    styles = getSampleStyleSheet()
    cell_style = ParagraphStyle('cell', parent=styles['Normal'], fontSize=7.5, leading=9)
    head_style = ParagraphStyle('head', parent=cell_style, textColor=colors.white, fontName='Helvetica-Bold')
    story = [Paragraph(f'<b>{_esc(company)}</b>', styles['Title']), Paragraph(_esc(title), styles['Heading2'])]
    if subtitle:
        story.append(Paragraph(_esc(subtitle), styles['Normal']))
    story.append(Paragraph(f"<font size=7 color='#888888'>Generated {datetime.now().strftime('%d-%b-%Y %H:%M')}</font>", styles['Normal']))
    story.append(Spacer(1, 6))
    avail = page[0] - 24 * mm
    for sec in sections:
        cols = sec.get('columns') or []
        if not cols:
            continue
        if sec.get('title'):
            story.append(Paragraph(f"<b>{_esc(sec['title'])}</b>", styles['Heading4']))
        data = [[Paragraph(_esc(c.get('label') or c['key']), head_style) for c in cols]]
        for r in sec.get('rows') or []:
            data.append([Paragraph(_esc(_fmt(r.get(c['key']), c.get('type', 'text'))), cell_style) for c in cols])
        totals = sec.get('totals')
        if totals:
            data.append([Paragraph('<b>' + _esc(_fmt(totals.get(c['key']), c.get('type', 'text')) or ('TOTAL' if i == 0 else '')) + '</b>', cell_style) for i, c in enumerate(cols)])
        if len(data) == 1:
            data.append([Paragraph('No records', cell_style)] + [''] * (len(cols) - 1))
        weights = [3 if c.get('type', 'text') == 'text' else 1.6 for c in cols]
        tw = sum(weights)
        table = Table(data, repeatRows=1, colWidths=[avail * w / tw for w in weights])
        style = [('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1F3A5F')),
                 ('GRID', (0, 0), (-1, -1), 0.3, colors.HexColor('#C9D2DE')),
                 ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                 ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#F5F8FC')])]
        for i, c in enumerate(cols):
            if c.get('type') in ('money', 'number', 'qty'):
                style.append(('ALIGN', (i, 1), (i, -1), 'RIGHT'))
        if totals:
            style.append(('BACKGROUND', (0, -1), (-1, -1), colors.HexColor('#E6EDF7')))
        table.setStyle(TableStyle(style))
        story += [table, Spacer(1, 10)]
    doc.build(story)


def _esc(s) -> str:
    return str(s if s is not None else '').replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def write_invoice_pdf(path: Path, settings: dict, inv: dict) -> None:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=14 * mm, bottomMargin=14 * mm,
                            title=f"Invoice {inv['invoice_no']}")
    st = getSampleStyleSheet()
    small = ParagraphStyle('s', parent=st['Normal'], fontSize=8.5, leading=11)
    right = ParagraphStyle('r', parent=small, alignment=2)
    is_return = inv['kind'] == 'return'
    heading = 'CREDIT NOTE (SALES RETURN)' if is_return else ('SALES TAX INVOICE' if inv['sale_type'] == 'registered' else 'INVOICE')
    company = [f"<font size=16><b>{_esc(settings.get('company_name', ''))}</b></font>"]
    for k in ('company_address', 'company_phone'):
        if settings.get(k):
            company.append(_esc(settings[k]))
    if settings.get('company_ntn'):
        company.append('NTN/STRN: ' + _esc(settings['company_ntn']))
    header = Table([[Paragraph('<br/>'.join(company), small),
                     Paragraph(f"<font size=13><b>{heading}</b></font><br/>No: <b>{_esc(inv['invoice_no'])}</b><br/>Date: {_d(inv['date'])}", right)]],
                   colWidths=[110 * mm, 70 * mm])
    bill_to = [f"<b>Bill to:</b> {_esc(inv['customer'])}"]
    if inv.get('customer_address'):
        bill_to.append(_esc(inv['customer_address']))
    if inv.get('customer_phone'):
        bill_to.append('Phone: ' + _esc(inv['customer_phone']))
    if inv.get('customer_ntn'):
        bill_to.append('NTN: ' + _esc(inv['customer_ntn']))
    story = [header, Spacer(1, 8), Paragraph('<br/>'.join(bill_to), small), Spacer(1, 8)]
    data = [['#', 'Description', 'Pieces', 'Kg', 'Rate', 'Amount']]
    for i, l in enumerate(inv['lines'], 1):
        data.append([str(i), Paragraph(_esc(l['product']), small), _fmt(l['pieces'], 'qty'), _fmt(l['kg'], 'qty'),
                     f"{_fmt(l['rate'], 'number')} /{'kg' if l['rate_per'] == 'kg' else 'pc'}", _fmt(l['amount'], 'money')])
    for ch in inv.get('charges') or []:
        data.append(['', Paragraph(_esc(ch['description']), small), '', '', '', _fmt(ch['amount'], 'money')])
    data.append(['', '', '', '', 'Subtotal', _fmt(inv['subtotal'], 'money')])
    if inv['gst_amount']:
        data.append(['', '', '', '', f"GST {inv['gst_rate']:g}%", _fmt(inv['gst_amount'], 'money')])
    data.append(['', '', '', '', 'TOTAL', _fmt(inv['total'], 'money')])
    t = Table(data, colWidths=[8 * mm, 72 * mm, 22 * mm, 20 * mm, 26 * mm, 32 * mm], repeatRows=1)
    n = len(data)
    t.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1F3A5F')), ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
                           ('FONTSIZE', (0, 0), (-1, -1), 8.5), ('GRID', (0, 0), (-1, n - 1 - (2 if inv['gst_amount'] else 1)), 0.3, colors.HexColor('#C9D2DE')),
                           ('ALIGN', (2, 1), (-1, -1), 'RIGHT'), ('FONTNAME', (4, n - 1), (-1, n - 1), 'Helvetica-Bold'),
                           ('LINEABOVE', (4, n - 1), (-1, n - 1), 1, colors.black), ('VALIGN', (0, 0), (-1, -1), 'MIDDLE')]))
    story += [t, Spacer(1, 10)]
    if not is_return and inv.get('paid') is not None:
        story.append(Paragraph(f"Paid against this invoice: <b>{_fmt(inv.get('paid'), 'money')}</b> &nbsp;&nbsp; Balance due on this invoice: <b>{_fmt(inv.get('due'), 'money')}</b>", small))
    story.append(Paragraph(f"Customer's total balance as on {_d(inv['date'])}: <b>{_fmt(inv.get('customer_balance_on_date'), 'money')}</b>", small))
    if inv.get('notes'):
        story += [Spacer(1, 6), Paragraph('Notes: ' + _esc(inv['notes']), small)]
    story += [Spacer(1, 30), Table([['_______________________', '_______________________'], ['Prepared by', 'Received by']], colWidths=[90 * mm, 90 * mm])]
    if settings.get('invoice_footer'):
        story += [Spacer(1, 12), Paragraph(f"<i>{_esc(settings['invoice_footer'])}</i>", small)]
    doc.build(story)


def _d(iso: str) -> str:
    try:
        return datetime.strptime(iso, '%Y-%m-%d').strftime('%d-%b-%Y')
    except (TypeError, ValueError):
        return iso or ''


def new_export_path(title: str, ext: str) -> Path:
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    return EXPORT_DIR / safe_name(title, ext)
