from fastapi.testclient import TestClient
from backend.app import app
client=TestClient(app)

def post(path, body):
    r=client.post(path,json=body)
    assert r.status_code < 300, (r.status_code,r.text)
    return r.json()

def test_registered_gst_invoice_recipe_payroll_and_closing():
    supplier=post('/api/suppliers',{'name':'GST Supplier X'})['id']
    customer=post('/api/customers',{'name':'GST Customer X'})['id']
    raw=post('/api/products',{'name':'GST PET Resin X','kind':'raw','unit':'kg'})['id']
    preform=post('/api/products',{'name':'GST Preform X','kind':'finished','stock_category':'preform','unit':'pcs','opening_qty':1000,'opening_cost':1})['id']
    bottle=post('/api/products',{'name':'GST Bottle X','kind':'finished','stock_category':'bottle','unit':'pcs'})['id']
    purchase=post('/api/purchases',{'date':'2026-10-01','invoice_no':'GST-P-TEST-X','supplier_id':supplier,'purchase_type':'registered','gst_rate':18,'items':[{'product_id':raw,'qty':100,'rate':10}]})
    assert purchase['base_amount']==1000 and purchase['gst_amount']==180 and purchase['total']==1180
    recipe=post('/api/recipes',{'name':'GST Bottle Recipe X','finished_product_id':bottle,'labor_cost':0.2,'molding_cost':0.1,'items':[{'product_id':preform,'qty_per_unit':0.05},{'product_id':raw,'qty_per_unit':0.05}]})
    estimate=client.get(f"/api/recipes/{recipe['id']}/cost?quantity=100").json()
    assert estimate['total_cost'] > 0 and estimate['unit_cost'] > 0
    production=post(f"/api/production/from-recipe/{recipe['id']}",{'date':'2026-10-02','production_no':'GST-PROD-X','finished_qty':100})
    assert production['total_cost'] > 0
    sale=post('/api/sales',{'date':'2026-10-03','invoice_no':'GST-S-TEST-X','customer_id':customer,'sale_type':'registered','gst_rate':18,'items':[{'product_id':bottle,'qty':10,'rate':2}]})
    assert sale['base_amount']==20 and sale['gst_amount']==3.6 and sale['total']==23.6
    invoice=client.get(f"/api/sales/{sale['id']}/invoice").json()
    assert invoice['gst_amount']==3.6 and invoice['total']==23.6 and len(invoice['items'])==1
    payroll=post('/api/payroll',{'date':'2026-10-04','employee_name':'Worker Test X','base_salary':1000,'allowances':100,'deductions':50,'paid':500})
    assert payroll['net_pay']==1050 and payroll['outstanding']==550
    tb=client.get('/api/reports/trial-balance').json()
    assert round(sum(x['debit'] for x in tb),2)==round(sum(x['credit'] for x in tb),2)
    closing=client.get('/api/reports/monthly-closing/2026-09').json()
    assert closing['balanced'] is True
    closed=post('/api/closing/monthly/2026-09',{})
    assert closed['closed'] is True
    assert client.post('/api/closing/monthly/2026-09',json={}).status_code==409

def test_invalid_gst_rate_and_duplicate_invoice_are_rejected():
    supplier=post('/api/suppliers',{'name':'Supplier Edge X'})['id']
    raw=post('/api/products',{'name':'Raw Edge X','kind':'raw','unit':'kg'})['id']
    body={'date':'2026-11-01','invoice_no':'DUP-EDGE-X','supplier_id':supplier,'purchase_type':'unregistered','items':[{'product_id':raw,'qty':1,'rate':10}]}
    assert client.post('/api/purchases',json={**body,'gst_rate':101}).status_code==422
    post('/api/purchases',body)
    assert client.post('/api/purchases',json=body).status_code==409

def test_registered_sales_return_reverses_gst_and_preserves_balance():
    customer=post('/api/customers',{'name':'Return Customer X'})['id']
    bottle=post('/api/products',{'name':'Return Bottle X','kind':'finished','unit':'pcs','opening_qty':100,'opening_cost':2})['id']
    sale=post('/api/sales',{'date':'2027-01-02','invoice_no':'RETURN-SALE-X','customer_id':customer,'sale_type':'registered','gst_rate':18,'items':[{'product_id':bottle,'qty':10,'rate':5}]})
    assert sale['total']==59
    ret=post(f"/api/sales/{sale['id']}/return",{'date':'2027-01-03','invoice_no':'RETURN-CN-X','items':[{'product_id':bottle,'qty':2,'rate':5}]})
    assert ret['base_amount']==10 and ret['gst_amount']==1.8 and ret['total']==11.8
    tb=client.get('/api/reports/trial-balance').json()
    assert round(sum(x['debit'] for x in tb),2)==round(sum(x['credit'] for x in tb),2)
