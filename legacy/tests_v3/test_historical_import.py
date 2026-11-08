"""Regression tests for the client-provided historical-sales importer."""
import csv
import io
from datetime import date
from pathlib import Path
from fastapi.testclient import TestClient
from backend.app import app

client = TestClient(app)
REF = Path(__file__).resolve().parents[1] / 'client_reference_data'


def preview(filename, payload, content_type, import_type='auto'):
    return client.post(
        '/api/import/preview',
        files={'file': (filename, payload, content_type)},
        data={'import_type': import_type},
    )


def test_client_excel_sales_report_parses_and_flags_ambiguous_data():
    payload = (REF / 'aug sale.xlsx').read_bytes()
    response = preview('aug sale.xlsx', payload,
                       'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    assert response.status_code == 200, response.text
    data = response.json()
    assert data['import_type'] == 'sales'
    assert data['count'] == 29
    assert data['line_count'] == 57  # includes two non-stock/charge rows
    assert abs(data['total_reported'] - 5_298_463.07) < 0.02
    warnings = '\n'.join(data['warnings']).lower()
    assert 'no invoice date' in warnings
    assert 'status is blank' in warnings
    assert data['page_size'] == 100 and data['pages'] == 1


def test_client_pdf_sales_report_cross_checks_to_same_total():
    payload = (REF / 'sales of aug 2026.pdf').read_bytes()
    response = preview('sales of aug 2026.pdf', payload, 'application/pdf')
    assert response.status_code == 200, response.text
    data = response.json()
    assert data['import_type'] == 'sales'
    assert data['count'] == 29
    assert data['line_count'] == 57
    assert abs(data['total_reported'] - 5_298_463.07) < 0.02


def test_missing_historical_date_requires_user_correction_before_commit():
    payload = (REF / 'aug sale.xlsx').read_bytes()
    response = preview('aug sale.xlsx', payload,
                       'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    assert response.status_code == 200, response.text
    token = response.json()['token']
    commit = client.post('/api/import/commit', json={'token': token, 'corrections': {}})
    assert commit.status_code == 400
    assert 'missing a valid date' in commit.json()['detail'].lower()


def test_historical_import_preview_paginates_for_three_year_workbooks():
    buff = io.StringIO()
    writer = csv.writer(buff)
    writer.writerow(['date', 'invoice_no', 'customer', 'product', 'quantity', 'unit_price', 'amount', 'paid', 'status'])
    for i in range(205):
        writer.writerow(['2024-01-01', f'PAGE-{i+1:04}', 'Pagination Customer', 'Sample Bottle', 2, 3.5, 7, 0, 'PENDING'])
    payload = buff.getvalue().encode('utf-8')
    response = preview('three-years.csv', payload, 'text/csv')
    assert response.status_code == 200, response.text
    data = response.json()
    assert data['count'] == 205
    assert len(data['records']) == 100
    assert data['pages'] == 3
    page2 = client.get(f"/api/import/preview/{data['token']}?offset=100&limit=100")
    assert page2.status_code == 200, page2.text
    assert len(page2.json()['records']) == 100
    assert page2.json()['records'][0]['invoice_no'] == 'PAGE-0101'
    page3 = client.get(f"/api/import/preview/{data['token']}?offset=200&limit=100")
    assert page3.status_code == 200, page3.text
    assert len(page3.json()['records']) == 5


def test_daily_stock_pdf_is_a_valid_pdf_response():
    response = client.get('/api/reports/daily-stock.pdf?report_date=2026-08-01')
    assert response.status_code == 200, response.text
    assert response.headers['content-type'].startswith('application/pdf')
    assert response.content.startswith(b'%PDF')


def test_importing_report_is_atomic_manual_stock_safe_and_repeat_protected(tmp_path, monkeypatch):
    import backend.app as erp
    isolated_db = tmp_path / 'isolated_import.sqlite'
    monkeypatch.setattr(erp, 'DB', isolated_db)
    erp.init_db()
    erp.init_client_extensions()
    erp.seed_client_masters_from_reference()
    local = TestClient(erp.app)
    payload = (REF / 'aug sale.xlsx').read_bytes()
    response = local.post('/api/import/preview', files={'file': ('aug sale.xlsx', payload, 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')}, data={'import_type': 'auto'})
    assert response.status_code == 200, response.text
    preview_data = response.json()
    missing = next(i for i, record in enumerate(preview_data['records']) if not record.get('date'))
    result = local.post('/api/import/commit', json={'token': preview_data['token'], 'corrections': {str(missing): {'date': '2026-08-13'}}})
    assert result.status_code == 200, result.text
    summary = result.json()['summary']
    assert summary['invoices_imported'] == 29
    assert summary['line_items_imported'] == 55
    assert summary['products_created'] == 0
    assert abs(summary['report_gross_total'] - 5_298_463.07) < 0.02
    with erp.conn() as c:
        assert c.execute('SELECT COUNT(*) FROM stock_movements').fetchone()[0] == 0
        assert c.execute('SELECT COUNT(*) FROM customers').fetchone()[0] == 18
        assert c.execute('SELECT COUNT(*) FROM products').fetchone()[0] == 29
        assert c.execute('SELECT COUNT(*) FROM sales').fetchone()[0] >= 29  # includes brought-forward balance entries
        unbalanced = c.execute('''SELECT j.id FROM journals j JOIN journal_lines l ON l.journal_id=j.id GROUP BY j.id HAVING ABS(SUM(l.debit)-SUM(l.credit))>0.01''').fetchall()
        assert not unbalanced
    dash = local.get('/api/dashboard').json()
    customers = local.get('/api/customers').json()
    assert abs(sum(float(c['balance']) for c in customers)-float(dash['receivables'])) < 0.02
    ar = local.get('/api/reports/ar').json()
    assert abs(sum(float(x['outstanding']) for x in ar)-float(dash['receivables'])) < 0.02
    duplicate_file = local.post('/api/import/preview', files={'file': ('aug sale.xlsx', payload, 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')}, data={'import_type': 'auto'})
    assert duplicate_file.status_code == 409
    pdf_payload = (REF / 'sales of aug 2026.pdf').read_bytes()
    pdf_preview = local.post('/api/import/preview', files={'file': ('sales of aug 2026.pdf', pdf_payload, 'application/pdf')}, data={'import_type': 'auto'})
    assert pdf_preview.status_code == 200, pdf_preview.text
    assert len(pdf_preview.json()['duplicates']) >= 28
    duplicate_commit = local.post('/api/import/commit', json={'token': pdf_preview.json()['token'], 'corrections': {}})
    assert duplicate_commit.status_code == 409


def test_production_routes_enforce_preform_then_bottle_material_rules(tmp_path, monkeypatch):
    import backend.app as erp
    monkeypatch.setattr(erp, 'DB', tmp_path / 'production_rules.sqlite')
    erp.init_db(); erp.init_client_extensions(); erp.seed_client_masters_from_reference()
    local = TestClient(erp.app)
    resin = local.post('/api/products', json={'name': 'Rule Test Resin', 'kind': 'raw', 'stock_category': 'raw', 'unit': 'kg', 'opening_qty': 100, 'opening_cost': 2}).json()['id']
    preform = local.post('/api/products', json={'name': 'Rule Test Preform', 'kind': 'finished', 'stock_category': 'preform', 'unit': 'pcs', 'opening_qty': 100, 'opening_cost': 1}).json()['id']
    bottle = local.post('/api/products', json={'name': 'Rule Test Bottle', 'kind': 'finished', 'stock_category': 'bottle', 'unit': 'pcs'}).json()['id']
    production_date = date.today().isoformat()
    # Preform production cannot consume an already-finished preform as input.
    invalid_preform = local.post('/api/production', json={'date': production_date, 'finished_product_id': preform, 'finished_qty': 10, 'inputs': [{'product_id': preform, 'qty': 1, 'unit_cost': 1}]})
    assert invalid_preform.status_code == 400
    # Bottle production must include preforms; resin can be added as an optional raw input.
    invalid_bottle = local.post('/api/production', json={'date': production_date, 'finished_product_id': bottle, 'finished_qty': 10, 'inputs': [{'product_id': resin, 'qty': 1, 'unit_cost': 2}]})
    assert invalid_bottle.status_code == 400
    valid_bottle = local.post('/api/production', json={'date': production_date, 'finished_product_id': bottle, 'finished_qty': 10, 'inputs': [{'product_id': preform, 'qty': 10, 'unit_cost': 1}, {'product_id': resin, 'qty': 1, 'unit_cost': 2}]})
    assert valid_bottle.status_code == 200, valid_bottle.text
    stock = {p['id']: p['stock'] for p in local.get('/api/products').json()}
    assert stock[preform] == 90 and stock[resin] == 99 and stock[bottle] == 10
