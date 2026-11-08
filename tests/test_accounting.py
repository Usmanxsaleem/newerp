import os, tempfile
os.environ['ERP_TEST']='1'
from fastapi.testclient import TestClient
from backend.app import app, DB

# These tests use the app's DB. They reset it before the suite.
if DB.exists(): DB.unlink()
from backend.app import init_db
init_db()
client=TestClient(app)

def post(path,obj):
    r=client.post(path,json=obj); assert r.status_code<300,(r.status_code,r.text); return r.json()

def test_purchase_sale_production_flow():
    s=post('/api/suppliers',{'name':'Supplier A'})['id']
    c=post('/api/customers',{'name':'Customer A'})['id']
    raw=post('/api/products',{'name':'PET Resin','kind':'raw','unit':'kg'})['id']
    preform=post('/api/products',{'name':'28G Preform','kind':'finished','stock_category':'preform','unit':'pcs','opening_qty':1000,'opening_cost':1})['id']
    fg=post('/api/products',{'name':'500ml Bottle','kind':'finished','stock_category':'bottle','unit':'pcs'})['id']
    post('/api/purchases',{'date':'2026-09-23','invoice_no':'P-1','supplier_id':s,'items':[{'product_id':raw,'qty':100,'rate':200}]})
    post('/api/production',{'date':'2026-09-23','production_no':'PR-1','finished_product_id':fg,'finished_qty':1000,'inputs':[{'product_id':raw,'qty':50,'unit_cost':200},{'product_id':preform,'qty':1000,'unit_cost':1}],'labor_cost':10000,'overhead_cost':5000,'waste_qty':2})
    post('/api/sales',{'date':'2026-09-23','invoice_no':'S-1','customer_id':c,'items':[{'product_id':fg,'qty':100,'rate':50}]})
    tb=client.get('/api/reports/trial-balance').json()
    assert round(sum(x['debit'] for x in tb),2)==round(sum(x['credit'] for x in tb),2)
    bs=client.get('/api/reports/balance-sheet').json(); assert bs['balanced']
    inv=client.get('/api/reports/inventory').json(); assert any(x['id']==raw and x['qty']==50 for x in inv); assert any(x['id']==fg and x['qty']==1000 for x in inv)

def test_invoice_does_not_deduct_stock_and_manual_issue_validates_stock():
    c=post('/api/customers',{'name':'Customer B'})['id']
    fg=post('/api/products',{'name':'Bottle B','kind':'finished','stock_category':'bottle','unit':'pcs'})['id']
    sale=post('/api/sales',{'date':'2026-09-23','customer_id':c,'items':[{'product_id':fg,'qty':1,'rate':10}]})
    assert sale['stock_issue_required'] is True
    assert next(x for x in client.get('/api/products').json() if x['id']==fg)['stock']==0
    r=client.post('/api/stock-adjustments',json={'date':'2026-09-23','product_id':fg,'direction':'out','qty':1,'unit_cost':0,'reason':'Customer dispatch'})
    assert r.status_code==400
