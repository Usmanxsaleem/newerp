from pathlib import Path
import sqlite3
from fastapi.testclient import TestClient
from backend.app import app, DB

client = TestClient(app)

def post(path, body):
    r = client.post(path, json=body)
    assert r.status_code < 300, (r.status_code, r.text)
    return r.json()

def test_saved_records_survive_database_reopen():
    marker = 'PERSISTENCE-QA-CLIENT-TEST'
    r = client.post('/api/customers', json={'name': marker})
    assert r.status_code < 300, r.text
    # Close/reopen a direct SQLite connection to simulate application restart.
    with sqlite3.connect(DB) as db:
        assert db.execute('SELECT name FROM customers WHERE name=?', (marker,)).fetchone()[0] == marker
    assert any(x['name'] == marker for x in client.get('/api/customers').json())

def test_backup_is_valid_sqlite_snapshot():
    r = client.post('/api/backup')
    assert r.status_code == 200, r.text
    payload = r.json()
    backup_path = Path(payload['path'])
    assert backup_path.exists()
    with sqlite3.connect(backup_path) as db:
        assert db.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
        assert db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='customers'").fetchone()
    backup_path.unlink(missing_ok=True)

def test_report_date_range_validation_and_production_cost_filter():
    bad = client.get('/api/reports/production-cost?start_date=2026-12-31&end_date=2026-01-01')
    assert bad.status_code == 400
    filtered = client.get('/api/reports/production-cost?start_date=2099-01-01&end_date=2099-01-31')
    assert filtered.status_code == 200 and filtered.json() == []
    assert client.get('/api/reports/ar?start_date=not-a-date').status_code == 400
