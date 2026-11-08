from datetime import date, timedelta
from fastapi.testclient import TestClient
from backend.app import app
client=TestClient(app)

def post(path, body):
    r=client.post(path,json=body)
    assert r.status_code < 300, (r.status_code,r.text)
    return r.json()

def test_unregistered_invoice_gst_zero_and_manual_stock_issue():
    d=date.today().isoformat()
    customer=post('/api/customers',{'name':'Change Request Customer'})['id']
    bottle=post('/api/products',{'name':'Change Request Bottle','kind':'finished','stock_category':'bottle','unit':'pcs','opening_qty':20,'opening_cost':5})['id']
    before=next(p for p in client.get('/api/products').json() if p['id']==bottle)['stock']
    inv=post('/api/sales',{'date':d,'customer_id':customer,'sale_type':'unregistered','gst_rate':18,'items':[{'product_id':bottle,'qty':3,'rate':10}]})
    assert inv['gst_amount']==0 and inv['total']==30 and inv['stock_issue_required'] is True
    after_invoice=next(p for p in client.get('/api/products').json() if p['id']==bottle)['stock']
    assert after_invoice==before
    adj=post('/api/stock-adjustments',{'date':d,'product_id':bottle,'direction':'out','qty':3,'unit_cost':0,'reason':'Dispatch against invoice'})
    assert adj['stock_after']==before-3

def test_customer_receipt_updates_invoice_paid_and_ap():
    d=date.today().isoformat(); next_day=(date.today()+timedelta(days=1)).isoformat()
    customer=post('/api/customers',{'name':'Receipt Allocation Customer'})['id']
    supplier=post('/api/suppliers',{'name':'Payment Allocation Supplier'})['id']
    bottle=post('/api/products',{'name':'Receipt Test Bottle','kind':'finished','stock_category':'bottle','unit':'pcs'})['id']
    raw=post('/api/products',{'name':'Payment Test Resin','kind':'raw','unit':'kg'})['id']
    sale=post('/api/sales',{'date':d,'customer_id':customer,'items':[{'product_id':bottle,'qty':10,'rate':10}]})
    purchase=post('/api/purchases',{'date':d,'supplier_id':supplier,'purchase_type':'unregistered','gst_rate':18,'items':[{'product_id':raw,'qty':10,'rate':5}]})
    assert purchase['gst_amount']==0
    post('/api/cash',{'date':next_day,'direction':'receipt','account':'Cash','amount':25,'customer_id':customer,'description':'Customer payment'})
    post('/api/cash',{'date':next_day,'direction':'payment','account':'Bank','amount':20,'supplier_id':supplier,'description':'Supplier payment'})
    assert next(r for r in client.get('/api/sales').json() if r['id']==sale['id'])['paid']==25
    assert next(r for r in client.get('/api/purchases').json() if r['id']==purchase['id'])['paid']==20

def test_recipe_extra_costs_are_included():
    raw=post('/api/products',{'name':'Recipe Cost Resin','kind':'raw','unit':'kg','opening_qty':100,'opening_cost':10})['id']
    preform=post('/api/products',{'name':'Recipe Cost Preform','kind':'finished','stock_category':'preform','unit':'pcs','opening_qty':100,'opening_cost':20})['id']
    bottle=post('/api/products',{'name':'Recipe Cost Bottle','kind':'finished','stock_category':'bottle','unit':'pcs'})['id']
    recipe=post('/api/recipes',{'name':'Recipe with overheads','finished_product_id':bottle,'labor_cost':1,'molding_cost':2,'electricity_cost':3,'packaging_cost':4,'petty_expense':5,'line_losses':6,'other_factory_expenses':7,'rent_cost':8,'items':[{'product_id':raw,'qty_per_unit':0.1},{'product_id':preform,'qty_per_unit':0.05}]})
    result=client.get(f"/api/recipes/{recipe['id']}/cost?quantity=10")
    assert result.status_code==200, result.text
    data=result.json()
    # Materials 20; labour 10; molding 20; other overhead categories 330.
    assert data['total_cost']==380
    assert data['unit_cost']==38


def test_recipe_production_applies_all_overheads_and_requires_correct_inputs():
    d=date.today().isoformat()
    raw=post('/api/products',{'name':'Recipe Actual Resin','kind':'raw','unit':'kg','opening_qty':100,'opening_cost':2})['id']
    preform=post('/api/products',{'name':'Recipe Actual Preform','kind':'finished','stock_category':'preform','unit':'pcs','opening_qty':100,'opening_cost':3})['id']
    bottle=post('/api/products',{'name':'Recipe Actual Bottle','kind':'finished','stock_category':'bottle','unit':'pcs'})['id']
    invalid=client.post('/api/recipes',json={'name':'Invalid Bottle Recipe','finished_product_id':bottle,'items':[{'product_id':raw,'qty_per_unit':0.1}]})
    assert invalid.status_code==400
    recipe=post('/api/recipes',{'name':'Actual Bottle Recipe','finished_product_id':bottle,'labor_cost':1,'molding_cost':0.25,'electricity_cost':0.1,'packaging_cost':0.2,'petty_expense':0.05,'line_losses':0.05,'other_factory_expenses':0.1,'rent_cost':0.15,'items':[{'product_id':preform,'qty_per_unit':1},{'product_id':raw,'qty_per_unit':0.1}],'extra_costs':[{'name':'Custom cost','amount_per_unit':0.05}]})
    result=client.post(f"/api/production/from-recipe/{recipe['id']}",json={'date':d,'production_no':'RECIPE-ACTUAL-001','finished_qty':10})
    assert result.status_code==200,result.text
    data=result.json()
    # Preforms: 10*3 = 30; resin: 1*2 = 2; labour: 10; all overheads: (0.25+0.1+0.2+0.05+0.05+0.1+0.15+0.05)*10 = 9.5.
    assert data['total_cost']==51.5
    assert data['unit_cost']==5.15
    stock={x['id']:x['stock'] for x in client.get('/api/products').json()}
    assert stock[preform]==90 and stock[raw]==99 and stock[bottle]==10
