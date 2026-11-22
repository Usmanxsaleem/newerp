"""Health, backups/restore, file exports and printing."""
from __future__ import annotations

import sys
import tempfile
import time
from pathlib import Path

from fastapi import APIRouter, File, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import db, exporter
from .common import audit, bad
from .db import BACKUP_DIR, DB_PATH, EXPORT_DIR, ro, rows, tx

router = APIRouter(prefix='/api')
VERSION = '4.2.0'


LAST_HEARTBEAT = {'t': time.time()}


@router.post('/heartbeat')
def heartbeat():
    """The open page pings this; the desktop launcher (browser fallback mode) stops when pings stop."""
    LAST_HEARTBEAT['t'] = time.time()
    return {'ok': True}


@router.get('/health')
def health():
    return {'ok': True, 'version': VERSION, 'db': str(DB_PATH), 'backups': str(BACKUP_DIR), 'exports': str(EXPORT_DIR), 'desktop': db.DESKTOP}


@router.get('/backups')
def backups():
    return {'folder': str(BACKUP_DIR), 'files': db.list_backups(), 'database': str(DB_PATH)}


@router.post('/backups')
def backup_now():
    p = db.create_backup('manual')
    return {'filename': p.name, 'path': str(p)}


@router.get('/backups/{name}')
def backup_download(name: str):
    p = (BACKUP_DIR / name).resolve()
    if p.parent != BACKUP_DIR.resolve() or not p.exists():
        bad('Backup not found.', 404)
    return FileResponse(p, filename=name, media_type='application/octet-stream')


class RestoreIn(BaseModel):
    name: str


@router.post('/backups/restore')
def backup_restore(x: RestoreIn):
    p = (BACKUP_DIR / x.name).resolve()
    if p.parent != BACKUP_DIR.resolve() or not p.exists():
        bad('Backup not found.', 404)
    try:
        safety = db.restore_backup(p)
    except ValueError as e:
        bad(str(e))
    with tx() as c:
        audit(c, 'restore', 'database', None, f'Restored {x.name}; previous data saved as {safety.name}')
    return {'ok': True, 'safety_backup': safety.name}


@router.post('/backups/restore-file')
async def backup_restore_file(file: UploadFile = File(...)):
    content = await file.read()
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / 'restore.db'
        p.write_bytes(content)
        try:
            db.validate_db_file(p)
        except Exception as e:
            bad(f'Cannot restore this file: {e}')
        kept = BACKUP_DIR / exporter.safe_name('uploaded_' + Path(file.filename or 'backup').stem, 'db')
        db.copy_file(p, kept)
    safety = db.restore_backup(kept)
    with tx() as c:
        audit(c, 'restore', 'database', None, f'Restored uploaded file {file.filename}; previous data saved as {safety.name}')
    return {'ok': True, 'safety_backup': safety.name}


@router.post('/open-folder/{which}')
def open_folder(which: str):
    folder = {'backups': BACKUP_DIR, 'exports': EXPORT_DIR, 'data': DB_PATH.parent}.get(which)
    if not folder:
        bad('Unknown folder.', 404)
    folder.mkdir(parents=True, exist_ok=True)
    opened = exporter.open_file(folder)
    return {'opened': opened, 'path': str(folder)}


# ---------------------------------------------------------------- exports
class ColumnIn(BaseModel):
    key: str
    label: str = ''
    type: str = 'text'


class SectionIn(BaseModel):
    title: str = ''
    columns: list[ColumnIn]
    rows: list[dict] = []
    totals: dict | None = None


class ExportIn(BaseModel):
    format: str = 'xlsx'
    title: str
    subtitle: str = ''
    sections: list[SectionIn]


def _company():
    with ro() as c:
        s = {r['key']: r['value'] for r in rows(c, 'SELECT * FROM settings')}
    return s


@router.post('/export')
def export(x: ExportIn):
    if x.format not in ('xlsx', 'pdf'):
        bad('Format must be Excel or PDF.')
    settings = _company()
    path = exporter.new_export_path(x.title, x.format)
    sections = [s.model_dump() for s in x.sections]
    if x.format == 'xlsx':
        exporter.write_xlsx(path, settings.get('company_name', ''), x.title, x.subtitle, sections)
    else:
        exporter.write_pdf(path, settings.get('company_name', ''), x.title, x.subtitle, sections)
    opened = exporter.open_file(path)
    return {'filename': path.name, 'path': str(path), 'url': f'/api/exports/{path.name}', 'opened': opened}


@router.get('/exports/{name}')
def export_download(name: str, inline: bool = False):
    p = (EXPORT_DIR / name).resolve()
    if p.parent != EXPORT_DIR.resolve() or not p.exists():
        bad('File not found.', 404)
    media = 'application/pdf' if p.suffix == '.pdf' else 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    return FileResponse(p, filename=name, media_type=media, content_disposition_type='inline' if inline else 'attachment')


@router.post('/sales/{sid}/pdf')
def sale_pdf(sid: int):
    from .api_trade import _sale_dict
    with ro() as c:
        inv = _sale_dict(c, sid)
    settings = _company()
    path = exporter.new_export_path(f"Invoice {inv['invoice_no']} {inv['customer']}", 'pdf')
    exporter.write_invoice_pdf(path, settings, inv)
    opened = exporter.open_file(path)
    return {'filename': path.name, 'path': str(path), 'url': f'/api/exports/{path.name}', 'opened': opened}


@router.get('/system/info')
def system_info():
    with ro() as c:
        counts = {t: c.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0] for t in
                  ('customers', 'suppliers', 'products', 'sales', 'purchases', 'payments', 'expenses', 'productions', 'stock_adjustments', 'journals')}
        integrity = c.execute('PRAGMA quick_check').fetchone()[0]
    size = DB_PATH.stat().st_size if DB_PATH.exists() else 0
    return {'version': VERSION, 'database': str(DB_PATH), 'size': size, 'integrity': integrity, 'counts': counts,
            'backups_folder': str(BACKUP_DIR), 'exports_folder': str(EXPORT_DIR), 'python': sys.version.split()[0], 'desktop': db.DESKTOP}
