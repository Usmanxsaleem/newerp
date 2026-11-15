"""NewERP — Plastic bottle manufacturing ERP (FastAPI application)."""
from __future__ import annotations

import logging

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import api_cash, api_import, api_masters, api_people, api_production, api_reports, api_system, api_trade, db

log = logging.getLogger('newerp')

db.init_db()

app = FastAPI(title='NewERP', version=api_system.VERSION)

for r in (api_masters, api_trade, api_cash, api_production, api_people, api_reports, api_import, api_system):
    app.include_router(r.router)

FIELD_NAMES = {'date': 'Date', 'amount': 'Amount', 'qty': 'Quantity', 'rate': 'Rate', 'customer_id': 'Customer', 'supplier_id': 'Supplier',
               'product_id': 'Item', 'account_id': 'Cash/Bank account', 'category_id': 'Category', 'name': 'Name', 'employee_id': 'Employee',
               'pieces': 'Pieces', 'kg': 'Kg', 'gst_rate': 'GST rate'}


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    msgs = []
    for e in exc.errors():
        loc = [str(x) for x in e.get('loc', []) if x not in ('body', 'query', 'path')]
        field = FIELD_NAMES.get(loc[-1], loc[-1].replace('_', ' ').capitalize()) if loc else 'Value'
        line = next((int(x) + 1 for x in loc if x.isdigit()), None)
        where = f' (line {line})' if line else ''
        typ = e.get('type', '')
        if 'missing' in typ:
            msgs.append(f'{field}{where} is required.')
        elif 'float' in typ or 'int' in typ or 'number' in typ:
            msgs.append(f'{field}{where} must be a number.')
        else:
            msgs.append(f'{field}{where}: {e.get("msg", "invalid value")}.')
    return JSONResponse({'detail': ' '.join(dict.fromkeys(msgs)) or 'Please check the form values.'}, status_code=422)


@app.exception_handler(Exception)
async def unexpected_error(request: Request, exc: Exception):
    if isinstance(exc, HTTPException):
        return JSONResponse({'detail': exc.detail}, status_code=exc.status_code)
    log.exception('Unexpected error on %s %s', request.method, request.url.path)
    return JSONResponse({'detail': f'Something went wrong and nothing was saved. ({type(exc).__name__}: {exc})'}, status_code=500)


@app.middleware('http')
async def no_cache(request: Request, call_next):
    response = await call_next(request)
    path = request.url.path
    if path.startswith('/api/') or path in ('/', '/index.html'):
        response.headers['Cache-Control'] = 'no-store'
    elif path.startswith('/static/'):
        # Local files: always re-check so an updated installer never shows old screens.
        response.headers['Cache-Control'] = 'no-cache'
    return response


app.mount('/static', StaticFiles(directory=str(db.FRONT)), name='static')


@app.get('/')
def index():
    return FileResponse(db.FRONT / 'index.html')
