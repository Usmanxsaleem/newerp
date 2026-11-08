from fastapi import FastAPI, HTTPException, Query, UploadFile, File, Form
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from datetime import date, datetime
from pathlib import Path
import sqlite3, json, csv, io, shutil, os, sys, re, hashlib, uuid, tempfile
from collections import defaultdict
from openpyxl import load_workbook
import pdfplumber

ROOT=Path(__file__).resolve().parent.parent
BUNDLE_ROOT=Path(getattr(sys,'_MEIPASS',ROOT))
if getattr(sys,'frozen',False):
    DB_DIR=Path(os.environ.get('LOCALAPPDATA',str(Path.home()))) / 'PlasticBottleERP' / 'data'
else:
    DB_DIR=ROOT/'data'
DB_DIR.mkdir(parents=True,exist_ok=True)
DB=Path(os.environ.get('ERP_DB_PATH', str(DB_DIR/'erp.db'))).resolve()
DB.parent.mkdir(parents=True,exist_ok=True)
FRONT=BUNDLE_ROOT/'frontend'
app=FastAPI(title='Plastic Bottle Manufacturing ERP', version='3.2.2-client-review')


def conn():
    c=sqlite3.connect(DB)
    c.row_factory=sqlite3.Row
    c.execute('PRAGMA foreign_keys=ON')
    return c

def q(sql,args=(),one=False,commit=False):
    with conn() as c:
        cur=c.execute(sql,args)
        if commit: c.commit()
        if sql.lstrip().upper().startswith(('SELECT','WITH')):
            rows=cur.fetchall(); return (dict(rows[0]) if rows and one else [dict(r) for r in rows])
        return cur.lastrowid

def init_db():
    with conn() as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS customers(id INTEGER PRIMARY KEY,name TEXT NOT NULL,phone TEXT,email TEXT,address TEXT,opening_balance REAL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS suppliers(id INTEGER PRIMARY KEY,name TEXT NOT NULL,phone TEXT,email TEXT,address TEXT,opening_balance REAL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS products(id INTEGER PRIMARY KEY,name TEXT NOT NULL UNIQUE,sku TEXT UNIQUE,kind TEXT NOT NULL CHECK(kind IN ('raw','finished')),unit TEXT NOT NULL DEFAULT 'pcs',opening_qty REAL DEFAULT 0,opening_cost REAL DEFAULT 0,reorder_level REAL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS machines(id INTEGER PRIMARY KEY,name TEXT NOT NULL UNIQUE,code TEXT UNIQUE,notes TEXT);
        CREATE TABLE IF NOT EXISTS accounts(id INTEGER PRIMARY KEY,code TEXT UNIQUE NOT NULL,name TEXT NOT NULL,type TEXT NOT NULL CHECK(type IN ('asset','liability','equity','income','expense')),parent_id INTEGER,FOREIGN KEY(parent_id) REFERENCES accounts(id));
        CREATE TABLE IF NOT EXISTS journals(id INTEGER PRIMARY KEY,date TEXT NOT NULL,reference TEXT,memo TEXT,source TEXT NOT NULL,source_id INTEGER);
        CREATE TABLE IF NOT EXISTS journal_lines(id INTEGER PRIMARY KEY,journal_id INTEGER NOT NULL,account_id INTEGER NOT NULL,debit REAL DEFAULT 0,credit REAL DEFAULT 0,FOREIGN KEY(journal_id) REFERENCES journals(id) ON DELETE CASCADE,FOREIGN KEY(account_id) REFERENCES accounts(id));
        CREATE TABLE IF NOT EXISTS stock_movements(id INTEGER PRIMARY KEY,date TEXT NOT NULL,product_id INTEGER NOT NULL,qty REAL NOT NULL,unit_cost REAL NOT NULL,movement_type TEXT NOT NULL,reference TEXT,FOREIGN KEY(product_id) REFERENCES products(id));
        CREATE TABLE IF NOT EXISTS purchases(id INTEGER PRIMARY KEY,date TEXT NOT NULL,invoice_no TEXT,supplier_id INTEGER NOT NULL,total REAL NOT NULL,paid REAL DEFAULT 0,notes TEXT,purchase_type TEXT NOT NULL DEFAULT 'unregistered',gst_rate REAL NOT NULL DEFAULT 0,gst_amount REAL NOT NULL DEFAULT 0,FOREIGN KEY(supplier_id) REFERENCES suppliers(id));
        CREATE TABLE IF NOT EXISTS purchase_items(id INTEGER PRIMARY KEY,purchase_id INTEGER NOT NULL,product_id INTEGER NOT NULL,qty REAL NOT NULL,rate REAL NOT NULL,amount REAL NOT NULL,FOREIGN KEY(purchase_id) REFERENCES purchases(id) ON DELETE CASCADE,FOREIGN KEY(product_id) REFERENCES products(id));
        CREATE TABLE IF NOT EXISTS sales(id INTEGER PRIMARY KEY,date TEXT NOT NULL,invoice_no TEXT,customer_id INTEGER NOT NULL,total REAL NOT NULL,paid REAL DEFAULT 0,return_of INTEGER,notes TEXT,sale_type TEXT NOT NULL DEFAULT 'unregistered',gst_rate REAL NOT NULL DEFAULT 0,gst_amount REAL NOT NULL DEFAULT 0,FOREIGN KEY(customer_id) REFERENCES customers(id),FOREIGN KEY(return_of) REFERENCES sales(id));
        CREATE TABLE IF NOT EXISTS sale_items(id INTEGER PRIMARY KEY,sale_id INTEGER NOT NULL,product_id INTEGER NOT NULL,qty REAL NOT NULL,rate REAL NOT NULL,amount REAL NOT NULL,kg REAL NOT NULL DEFAULT 0,FOREIGN KEY(sale_id) REFERENCES sales(id) ON DELETE CASCADE,FOREIGN KEY(product_id) REFERENCES products(id));
        CREATE TABLE IF NOT EXISTS productions(id INTEGER PRIMARY KEY,date TEXT NOT NULL,production_no TEXT,machine_id INTEGER,finished_product_id INTEGER NOT NULL,finished_qty REAL NOT NULL,labor_cost REAL DEFAULT 0,overhead_cost REAL DEFAULT 0,waste_qty REAL DEFAULT 0,total_cost REAL NOT NULL,notes TEXT,FOREIGN KEY(machine_id) REFERENCES machines(id),FOREIGN KEY(finished_product_id) REFERENCES products(id));
        CREATE TABLE IF NOT EXISTS production_inputs(id INTEGER PRIMARY KEY,production_id INTEGER NOT NULL,product_id INTEGER NOT NULL,qty REAL NOT NULL,unit_cost REAL NOT NULL,amount REAL NOT NULL,FOREIGN KEY(production_id) REFERENCES productions(id) ON DELETE CASCADE,FOREIGN KEY(product_id) REFERENCES products(id));
        CREATE TABLE IF NOT EXISTS expenses(id INTEGER PRIMARY KEY,date TEXT NOT NULL,category TEXT NOT NULL,description TEXT,amount REAL NOT NULL,payment_account_id INTEGER NOT NULL,notes TEXT,FOREIGN KEY(payment_account_id) REFERENCES accounts(id));
        CREATE TABLE IF NOT EXISTS cash_txns(id INTEGER PRIMARY KEY,date TEXT NOT NULL,account_id INTEGER NOT NULL,direction TEXT NOT NULL CHECK(direction IN ('receipt','payment')),category TEXT,description TEXT,amount REAL NOT NULL,reference TEXT,FOREIGN KEY(account_id) REFERENCES accounts(id));
        CREATE INDEX IF NOT EXISTS idx_stock_product_date ON stock_movements(product_id,date,id);
        CREATE INDEX IF NOT EXISTS idx_journal_date ON journals(date);
        ''')
        if not c.execute('SELECT 1 FROM accounts LIMIT 1').fetchone():
            accounts=[
              ('1000','Cash','asset'),('1010','Bank','asset'),('1100','Accounts Receivable','asset'),('1200','Raw Material Inventory','asset'),('1210','Finished Goods Inventory','asset'),('1250','Input GST Receivable','asset'),('1300','Production Cost Clearing','asset'),('1400','Fixed Assets','asset'),
              ('2000','Accounts Payable','liability'),('2050','Output GST Payable','liability'),('2100','Accrued Production Costs','liability'),
              ('3000','Owner Equity','equity'),('3100','Retained Earnings','equity'),
              ('4000','Sales Revenue','income'),('4100','Sales Returns','income'),
              ('5000','Cost of Goods Sold','expense'),('5100','Electricity','expense'),('5110','Salaries','expense'),('5120','Fuel / Diesel','expense'),('5130','Repairs & Maintenance','expense'),('5140','Machine Expenses','expense'),('5150','Factory Expenses','expense'),('5160','Office Expenses','expense'),('5170','Transportation','expense'),('5190','Other Expenses','expense'),
            ]
            c.executemany('INSERT INTO accounts(code,name,type) VALUES(?,?,?)',accounts)
        # Ensure new accounts are present even when upgrading an existing database.
        c.executemany('INSERT OR IGNORE INTO accounts(code,name,type) VALUES(?,?,?)', [
            ('1250','Input GST Receivable','asset'),('2050','Output GST Payable','liability'),('2150','Salaries Payable','liability')])
        for k,v in [('company_name','Plastic Bottle Manufacturing ERP'),('currency','PKR')]:
            c.execute('INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)',(k,v))
        # Migrate databases created by earlier MVP versions.
        for table, cols in {'sales': [('sale_type', "TEXT NOT NULL DEFAULT 'unregistered'"), ('gst_rate','REAL NOT NULL DEFAULT 0'), ('gst_amount','REAL NOT NULL DEFAULT 0')], 'purchases': [('purchase_type', "TEXT NOT NULL DEFAULT 'unregistered'"), ('gst_rate','REAL NOT NULL DEFAULT 0'), ('gst_amount','REAL NOT NULL DEFAULT 0')]}.items():
            existing={r['name'] for r in c.execute(f'PRAGMA table_info({table})').fetchall()}
            for col, spec in cols:
                if col not in existing: c.execute(f'ALTER TABLE {table} ADD COLUMN {col} {spec}')
        # Preserve weight from historical sales reports without breaking older databases.
        sale_item_cols={r['name'] for r in c.execute('PRAGMA table_info(sale_items)').fetchall()}
        if 'kg' not in sale_item_cols: c.execute('ALTER TABLE sale_items ADD COLUMN kg REAL NOT NULL DEFAULT 0')
        # Safe additive migrations for stock categories and recipe overheads.
        product_cols={r['name'] for r in c.execute('PRAGMA table_info(products)').fetchall()}
        if 'stock_category' not in product_cols:
            c.execute("ALTER TABLE products ADD COLUMN stock_category TEXT NOT NULL DEFAULT 'raw'")
            c.execute("UPDATE products SET stock_category=CASE WHEN kind='raw' THEN 'raw' ELSE 'bottle' END")
        recipe_cols={r['name'] for r in c.execute('PRAGMA table_info(recipes)').fetchall()} if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='recipes'").fetchone() else set()
        for col in ('electricity_cost','packaging_cost','petty_expense','line_losses','other_factory_expenses','rent_cost'):
            if col not in recipe_cols:
                try: c.execute(f'ALTER TABLE recipes ADD COLUMN {col} REAL NOT NULL DEFAULT 0')
                except sqlite3.OperationalError: pass
        c.executescript('''
        CREATE TABLE IF NOT EXISTS stock_adjustments(id INTEGER PRIMARY KEY,date TEXT NOT NULL,product_id INTEGER NOT NULL,qty REAL NOT NULL,unit_cost REAL NOT NULL,reason TEXT NOT NULL,notes TEXT,FOREIGN KEY(product_id) REFERENCES products(id));
        CREATE TABLE IF NOT EXISTS recipes(id INTEGER PRIMARY KEY,name TEXT NOT NULL,finished_product_id INTEGER NOT NULL UNIQUE,labor_cost REAL NOT NULL DEFAULT 0,molding_cost REAL NOT NULL DEFAULT 0,notes TEXT,FOREIGN KEY(finished_product_id) REFERENCES products(id));
        CREATE TABLE IF NOT EXISTS recipe_items(id INTEGER PRIMARY KEY,recipe_id INTEGER NOT NULL,product_id INTEGER NOT NULL,qty_per_unit REAL NOT NULL CHECK(qty_per_unit>0),FOREIGN KEY(recipe_id) REFERENCES recipes(id) ON DELETE CASCADE,FOREIGN KEY(product_id) REFERENCES products(id));
        CREATE TABLE IF NOT EXISTS recipe_extra_costs(id INTEGER PRIMARY KEY,recipe_id INTEGER NOT NULL,name TEXT NOT NULL,amount_per_unit REAL NOT NULL CHECK(amount_per_unit>=0),FOREIGN KEY(recipe_id) REFERENCES recipes(id) ON DELETE CASCADE);
        CREATE TABLE IF NOT EXISTS investors(id INTEGER PRIMARY KEY,name TEXT NOT NULL,share_per_kg REAL NOT NULL DEFAULT 0,notes TEXT);
        CREATE TABLE IF NOT EXISTS investor_transactions(id INTEGER PRIMARY KEY,investor_id INTEGER NOT NULL,date TEXT NOT NULL,kind TEXT NOT NULL CHECK(kind IN ('investment','drawing','monthly_share')),amount REAL NOT NULL CHECK(amount>=0),kg REAL NOT NULL DEFAULT 0,notes TEXT,FOREIGN KEY(investor_id) REFERENCES investors(id));
        CREATE TABLE IF NOT EXISTS partners(id INTEGER PRIMARY KEY,name TEXT NOT NULL,share_percent REAL NOT NULL DEFAULT 0 CHECK(share_percent>=0 AND share_percent<=100),investment REAL NOT NULL DEFAULT 0,notes TEXT);
        CREATE TABLE IF NOT EXISTS partner_transactions(id INTEGER PRIMARY KEY,partner_id INTEGER NOT NULL,date TEXT NOT NULL,kind TEXT NOT NULL CHECK(kind IN ('investment','drawing','profit')),amount REAL NOT NULL CHECK(amount>=0),notes TEXT,FOREIGN KEY(partner_id) REFERENCES partners(id));
        CREATE TABLE IF NOT EXISTS assets(id INTEGER PRIMARY KEY,name TEXT NOT NULL,asset_type TEXT NOT NULL,acquisition_date TEXT,value REAL NOT NULL CHECK(value>=0),notes TEXT);
        CREATE TABLE IF NOT EXISTS payroll(id INTEGER PRIMARY KEY,date TEXT NOT NULL,employee_name TEXT NOT NULL,role TEXT,base_salary REAL NOT NULL CHECK(base_salary>=0),allowances REAL NOT NULL DEFAULT 0,deductions REAL NOT NULL DEFAULT 0,paid REAL NOT NULL DEFAULT 0,notes TEXT);
        CREATE TABLE IF NOT EXISTS period_closings(id INTEGER PRIMARY KEY,period_type TEXT NOT NULL CHECK(period_type IN ('monthly','yearly')),period_key TEXT NOT NULL,closed_at TEXT NOT NULL,trial_balance_ok INTEGER NOT NULL,notes TEXT,UNIQUE(period_type,period_key));
        ''')
        recipe_cols={r['name'] for r in c.execute('PRAGMA table_info(recipes)').fetchall()}
        for col in ('electricity_cost','packaging_cost','petty_expense','line_losses','other_factory_expenses','rent_cost'):
            if col not in recipe_cols: c.execute(f'ALTER TABLE recipes ADD COLUMN {col} REAL NOT NULL DEFAULT 0')
        c.commit()
    # Tests and recovery tools may call init_db again after removing a database.
    # Recreate additive extension tables whenever the initializer is reused.
    extension_initializer=globals().get('init_client_extensions')
    if callable(extension_initializer): extension_initializer()
    seed_initializer=globals().get('seed_client_masters_from_reference')
    if callable(seed_initializer): seed_initializer()
init_db()

def seed_client_masters_from_reference():
    """Seed customer/product master names from the supplied client sales report on a new database only.

    Historical invoices, quantities, balances and stock are deliberately NOT imported here.
    The report is used only to avoid empty customer/product dropdowns on first launch.
    """
    seed_path = ROOT / 'client_reference_data' / 'august_2026_master_seed.json'
    if not seed_path.exists():
        return
    try:
        seed = json.loads(seed_path.read_text(encoding='utf-8'))
    except Exception:
        return
    with conn() as c:
        if c.execute('SELECT COUNT(*) FROM customers').fetchone()[0] == 0:
            c.executemany('INSERT OR IGNORE INTO customers(name,phone,email,address,opening_balance) VALUES(?,?,?,?,0)',
                          [(' '.join(str(name).split()), '', '', '') for name in seed.get('customers', [])])
        if c.execute('SELECT COUNT(*) FROM products').fetchone()[0] == 0:
            for item in seed.get('products', []):
                c.execute("INSERT OR IGNORE INTO products(name,sku,kind,stock_category,unit,opening_qty,opening_cost,reorder_level) VALUES(?,NULL,?,?,?,0,0,0)",
                          (' '.join(str(item['name']).split()), item['kind'], item['stock_category'], item.get('unit','pcs')))
        c.commit()

seed_client_masters_from_reference()

app.mount('/static',StaticFiles(directory=str(FRONT)),name='static')
@app.get('/')
def home(): return FileResponse(FRONT/'index.html')

class Master(BaseModel):
    name:str
    phone:str=''; email:str=''; address:str=''; opening_balance:float=0
class ProductIn(BaseModel):
    name:str; sku:str=''; kind:str; stock_category:str|None=None; unit:str='pcs'; opening_qty:float=0; opening_cost:float=0; reorder_level:float=0
class MachineIn(BaseModel): name:str; code:str=''; notes:str=''
class Item(BaseModel): product_id:int; qty:float=Field(gt=0); rate:float=Field(ge=0)
class SaleAdjustmentIn(BaseModel): description:str; amount:float=Field(ge=0)
class PurchaseIn(BaseModel): date:str; invoice_no:str=''; supplier_id:int; items:list[Item]; paid:float=Field(default=0,ge=0); notes:str=''; purchase_type:str='unregistered'; gst_rate:float=Field(default=18,ge=0,le=100)
class SaleIn(BaseModel): date:str; invoice_no:str=''; customer_id:int; items:list[Item]; adjustments:list[SaleAdjustmentIn]=[]; paid:float=Field(default=0,ge=0); notes:str=''; sale_type:str='unregistered'; gst_rate:float=Field(default=18,ge=0,le=100)
class ProdInput(BaseModel): product_id:int; qty:float=Field(gt=0); unit_cost:float=Field(ge=0)
class ProductionIn(BaseModel): date:str; production_no:str=''; machine_id:int|None=None; finished_product_id:int; finished_qty:float=Field(gt=0); inputs:list[ProdInput]; labor_cost:float=Field(default=0,ge=0); overhead_cost:float=Field(default=0,ge=0); waste_qty:float=Field(default=0,ge=0); notes:str=''
class ExpenseIn(BaseModel): date:str; category:str; description:str=''; amount:float=Field(gt=0); payment_account:str='Cash'; notes:str=''
class CashIn(BaseModel): date:str; direction:str; account:str='Cash'; category:str=''; description:str=''; amount:float=Field(gt=0); reference:str=''; customer_id:int|None=None; supplier_id:int|None=None

# ---------- accounting helpers ----------
def aid(code):
    r=q('SELECT id FROM accounts WHERE code=?',(code,),True)
    if not r: raise HTTPException(500,f'Account {code} missing')
    return r['id']
def ensure_period_open(d):
    # Posting into a closed monthly or yearly period is blocked to preserve closing integrity.
    try: parsed=date.fromisoformat(d)
    except (TypeError,ValueError): raise HTTPException(400,'Invalid transaction date; use YYYY-MM-DD')
    month=parsed.strftime('%Y-%m'); year=parsed.strftime('%Y')
    if q("SELECT id FROM period_closings WHERE period_type='monthly' AND period_key=?",(month,),True):
        raise HTTPException(409,f'Accounting month {month} is closed; reopen it through an authorized accounting process before posting.')
    if q("SELECT id FROM period_closings WHERE period_type='yearly' AND period_key=?",(year,),True):
        raise HTTPException(409,f'Accounting year {year} is closed; reopen it through an authorized accounting process before posting.')

def post_journal(d,ref,memo,source,source_id,lines):
    ensure_period_open(d)
    # Money invariant: debits == credits within 0.005 PKR.
    debit=round(sum(float(x[1]) for x in lines),2); credit=round(sum(float(x[2]) for x in lines),2)
    if abs(debit-credit)>0.005: raise HTTPException(500,f'Accounting imbalance: Dr {debit} / Cr {credit}')
    with conn() as c:
        jid=c.execute('INSERT INTO journals(date,reference,memo,source,source_id) VALUES(?,?,?,?,?)',(d,ref,memo,source,source_id)).lastrowid
        for account,debit_v,credit_v in lines:
            c.execute('INSERT INTO journal_lines(journal_id,account_id,debit,credit) VALUES(?,?,?,?)',(jid,account,debit_v,credit_v))
        c.commit()
    return jid

def stock_state(product_id):
    # Moving weighted-average valuation: each receipt adds its cost; each issue removes stock at the average cost immediately before the issue.
    rows=q('SELECT qty,unit_cost FROM stock_movements WHERE product_id=? ORDER BY date,id',(product_id,))
    qty=0.0; value=0.0
    for row in rows:
        movement_qty=float(row['qty']); unit_cost=float(row['unit_cost'] or 0)
        if movement_qty>0:
            qty+=movement_qty; value+=movement_qty*unit_cost
        elif movement_qty<0:
            issue=-movement_qty
            if qty>1e-9:
                avg=value/qty
                value=max(0.0,value-min(issue,qty)*avg)
            qty+=movement_qty
            if qty<=1e-9:
                qty=0.0; value=0.0
    return {'qty':round(qty,6),'value':round(value,2),'avg_cost':round(value/qty,6) if qty>1e-9 else 0.0}

def stock_balance(product_id):
    return stock_state(product_id)['qty']
def avg_cost(product_id):
    return stock_state(product_id)['avg_cost']

def consume_cost(pid,qty):
    state=stock_state(pid); bal=state['qty']
    if bal+1e-9<qty: raise HTTPException(400,f'Insufficient stock for product {pid}. Available {bal:g}, required {qty:g}.')
    return state['avg_cost']

def ensure_nonnegative(x,name):
    if x< -1e-9: raise HTTPException(400,f'{name} cannot be negative')

@app.get('/api/health')
def health(): return {'ok':True,'db':str(DB),'version':app.version}
@app.get('/api/settings')
def settings(): return {r['key']:r['value'] for r in q('SELECT * FROM settings')}
@app.put('/api/settings')
def set_settings(data:dict):
    with conn() as c:
        for k,v in data.items(): c.execute('INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',(k,str(v)))
        c.commit()
    return settings()

@app.get('/api/customers')
def customers():
    rows=q("SELECT c.*,COALESCE((SELECT SUM(s.total) FROM sales s WHERE s.customer_id=c.id),0) total_sales,COALESCE((SELECT SUM(s.paid) FROM sales s WHERE s.customer_id=c.id),0) total_paid FROM customers c ORDER BY c.name")
    for r in rows: r['balance']=round(float(r['total_sales'] or 0)-float(r['total_paid'] or 0),2)
    return rows
@app.post('/api/customers')
def customer(x:Master):
    if not x.name.strip(): raise HTTPException(400,'Customer name required')
    if q('SELECT id FROM customers WHERE lower(trim(name))=lower(trim(?))',(x.name.strip(),),True): raise HTTPException(409,'A customer with this name already exists.')
    if x.opening_balance < 0: raise HTTPException(400,'Opening balance cannot be negative; use an opening credit/adjustment transaction if required.')
    opening=round(float(x.opening_balance or 0),2)
    with conn() as c:
        cid=c.execute('INSERT INTO customers(name,phone,email,address,opening_balance) VALUES(?,?,?,?,0)',(x.name.strip(),x.phone,x.email,x.address)).lastrowid
        if opening:
            ref=f'OPEN-AR-{cid}'; d=date.today().isoformat()
            sid=c.execute('INSERT INTO sales(date,invoice_no,customer_id,total,paid,notes,sale_type,gst_rate,gst_amount) VALUES(?,?,?,?,0,?,?,0,0)',(d,ref,cid,opening,'Opening customer balance','unregistered')).lastrowid
            c.commit()
        else: sid=None; c.commit()
    if opening: post_journal(date.today().isoformat(),f'OPEN-AR-{cid}',f'Opening receivable: {x.name}','opening-balance',sid,[(aid('1100'),opening,0),(aid('3100'),0,opening)])
    return {'id':cid,'opening_balance_posted':opening}
@app.get('/api/suppliers')
def suppliers():
    rows=q("SELECT s.*,COALESCE((SELECT SUM(p.total) FROM purchases p WHERE p.supplier_id=s.id),0) total_purchases,COALESCE((SELECT SUM(p.paid) FROM purchases p WHERE p.supplier_id=s.id),0) total_paid FROM suppliers s ORDER BY s.name")
    for r in rows: r['balance']=round(float(r['total_purchases'] or 0)-float(r['total_paid'] or 0),2)
    return rows
@app.post('/api/suppliers')
def supplier(x:Master):
    if not x.name.strip(): raise HTTPException(400,'Supplier name required')
    if q('SELECT id FROM suppliers WHERE lower(trim(name))=lower(trim(?))',(x.name.strip(),),True): raise HTTPException(409,'A supplier with this name already exists.')
    if x.opening_balance < 0: raise HTTPException(400,'Opening balance cannot be negative; use an opening debit/adjustment transaction if required.')
    opening=round(float(x.opening_balance or 0),2)
    with conn() as c:
        sid=c.execute('INSERT INTO suppliers(name,phone,email,address,opening_balance) VALUES(?,?,?,?,0)',(x.name.strip(),x.phone,x.email,x.address)).lastrowid
        if opening:
            ref=f'OPEN-AP-{sid}'; d=date.today().isoformat()
            c.execute('INSERT INTO purchases(date,invoice_no,supplier_id,total,paid,notes,purchase_type,gst_rate,gst_amount) VALUES(?,?,?,?,0,?,?,0,0)',(d,ref,sid,opening,'Opening supplier balance','unregistered'))
        c.commit()
    if opening: post_journal(date.today().isoformat(),f'OPEN-AP-{sid}',f'Opening payable: {x.name}','opening-balance',sid,[(aid('3100'),opening,0),(aid('2000'),0,opening)])
    return {'id':sid,'opening_balance_posted':opening}

@app.put('/api/customers/{customer_id}')
def update_customer(customer_id:int,payload:dict):
    old=q('SELECT * FROM customers WHERE id=?',(customer_id,),True)
    if not old: raise HTTPException(404,'Customer not found')
    name=_text(payload.get('name') or old['name'])
    if not name: raise HTTPException(400,'Customer name required')
    if q('SELECT id FROM customers WHERE lower(trim(name))=lower(trim(?)) AND id<>?',(name,customer_id),True): raise HTTPException(409,'A customer with this name already exists.')
    try: q('UPDATE customers SET name=?,phone=?,email=?,address=? WHERE id=?',(name,_text(payload.get('phone',old['phone'])),_text(payload.get('email',old['email'])),_text(payload.get('address',old['address'])),customer_id),commit=True)
    except sqlite3.IntegrityError: raise HTTPException(409,'A customer with this name already exists.')
    return {'ok':True,'id':customer_id}

@app.delete('/api/customers/{customer_id}')
def delete_customer(customer_id:int):
    if not q('SELECT id FROM customers WHERE id=?',(customer_id,),True): raise HTTPException(404,'Customer not found')
    if q('SELECT 1 FROM sales WHERE customer_id=? LIMIT 1',(customer_id,),True): raise HTTPException(409,'This customer has invoices or opening-balance history. Rename it instead of deleting so the ledger remains auditable.')
    q('DELETE FROM customers WHERE id=?',(customer_id,),commit=True)
    return {'ok':True}

@app.put('/api/suppliers/{supplier_id}')
def update_supplier(supplier_id:int,payload:dict):
    old=q('SELECT * FROM suppliers WHERE id=?',(supplier_id,),True)
    if not old: raise HTTPException(404,'Supplier not found')
    name=_text(payload.get('name') or old['name'])
    if not name: raise HTTPException(400,'Supplier name required')
    if q('SELECT id FROM suppliers WHERE lower(trim(name))=lower(trim(?)) AND id<>?',(name,supplier_id),True): raise HTTPException(409,'A supplier with this name already exists.')
    try: q('UPDATE suppliers SET name=?,phone=?,email=?,address=? WHERE id=?',(name,_text(payload.get('phone',old['phone'])),_text(payload.get('email',old['email'])),_text(payload.get('address',old['address'])),supplier_id),commit=True)
    except sqlite3.IntegrityError: raise HTTPException(409,'A supplier with this name already exists.')
    return {'ok':True,'id':supplier_id}

@app.delete('/api/suppliers/{supplier_id}')
def delete_supplier(supplier_id:int):
    if not q('SELECT id FROM suppliers WHERE id=?',(supplier_id,),True): raise HTTPException(404,'Supplier not found')
    if q('SELECT 1 FROM purchases WHERE supplier_id=? LIMIT 1',(supplier_id,),True): raise HTTPException(409,'This supplier has purchases or opening-balance history. Rename it instead of deleting so the ledger remains auditable.')
    q('DELETE FROM suppliers WHERE id=?',(supplier_id,),commit=True)
    return {'ok':True}

@app.get('/api/reports/daily-stock')
def daily_stock_report(report_date: str = Query(default_factory=lambda: date.today().isoformat())):
    """Daily stock activity report: produced, consumed, purchased, issued and current balance."""
    try: date.fromisoformat(report_date)
    except ValueError: raise HTTPException(400, 'report_date must be YYYY-MM-DD')
    products_rows=q('SELECT id,name,stock_category,unit FROM products ORDER BY stock_category,name')
    out=[]
    for p in products_rows:
        movements=q('SELECT movement_type,qty FROM stock_movements WHERE product_id=? AND date=?',(p['id'],report_date))
        produced=sum(float(m['qty']) for m in movements if m['movement_type'] in ('production-in','production_output','production','production-output'))
        purchased=sum(float(m['qty']) for m in movements if 'purchase' in str(m['movement_type']).lower())
        consumed=sum(abs(float(m['qty'])) for m in movements if float(m['qty'])<0 and 'production' in str(m['movement_type']).lower())
        issued=sum(abs(float(m['qty'])) for m in movements if float(m['qty'])<0 and ('adjust' in str(m['movement_type']).lower() or 'manual-stock-out' in str(m['movement_type']).lower()))
        sold_rows=q('SELECT COALESCE(SUM(si.qty),0) qty FROM sale_items si JOIN sales s ON s.id=si.sale_id WHERE si.product_id=? AND s.date=?',(p['id'],report_date),one=True)
        sold=float(sold_rows['qty'] or 0)
        state=stock_state(p['id'])
        if movements or produced or purchased or consumed or issued or sold:
            out.append({'date':report_date,'product':p['name'],'category':p['stock_category'],'unit':p['unit'],'sold_qty':round(sold,6),'produced':produced,'purchased':purchased,'production_consumed':consumed,'manual_stock_out':issued,'closing_quantity':state['qty'],'closing_value':round(state['qty']*state['avg_cost'],2)})
    return {'date':report_date,'rows':out,'totals':{'sold_qty':round(sum(float(x.get('sold_qty') or 0) for x in out),4),'produced':round(sum(float(x.get('produced') or 0) for x in out),4),'purchased':round(sum(float(x.get('purchased') or 0) for x in out),4),'production_consumed':round(sum(float(x.get('production_consumed') or 0) for x in out),4),'manual_stock_out':round(sum(float(x.get('manual_stock_out') or 0) for x in out),4)}}

@app.get('/api/customers/{customer_id}/ledger')
def customer_ledger(customer_id:int):
    c=q('SELECT id,name,opening_balance FROM customers WHERE id=?',(customer_id,),True)
    if not c: raise HTTPException(404,'Customer not found')
    sales_rows=q("SELECT date,CASE WHEN return_of IS NULL THEN 'Sale' ELSE 'Sales return' END kind,COALESCE(invoice_no,'') reference,total debit,initial_paid credit,notes FROM sales WHERE customer_id=? ORDER BY date,id",(customer_id,))
    receipt_rows=q("SELECT ct.date,'Receipt' kind,COALESCE(ct.reference,'') reference,0 debit,ct.amount credit,ct.description notes FROM cash_txns ct JOIN customer_cash_allocations cca ON cca.cash_txn_id=ct.id WHERE cca.customer_id=? GROUP BY ct.id ORDER BY ct.date,ct.id",(customer_id,)) if q("SELECT 1 FROM sqlite_master WHERE type='table' AND name='customer_cash_allocations'",one=True) else []
    rows=sorted(sales_rows+receipt_rows,key=lambda x:(x['date'],x['kind']))
    bal=float(c['opening_balance'] or 0)
    for r in rows: bal+=float(r['debit'] or 0)-float(r['credit'] or 0); r['balance']=round(bal,2)
    return {'customer':c['name'],'opening_balance':c['opening_balance'],'rows':rows,'closing_balance':round(bal,2)}

@app.get('/api/suppliers/{supplier_id}/ledger')
def supplier_ledger(supplier_id:int):
    s=q('SELECT id,name,opening_balance FROM suppliers WHERE id=?',(supplier_id,),True)
    if not s: raise HTTPException(404,'Supplier not found')
    rows=q("SELECT date,'Purchase' kind,COALESCE(invoice_no,'') reference,initial_paid debit,total credit,notes FROM purchases WHERE supplier_id=? ORDER BY date,id",(supplier_id,))
    payment_rows=[]
    if q("SELECT 1 FROM sqlite_master WHERE type='table' AND name='supplier_payment_allocations'",one=True):
        payment_rows=q("SELECT ct.date,'Payment' kind,COALESCE(ct.reference,'') reference,SUM(spa.amount) debit,0 credit,ct.description notes FROM cash_txns ct JOIN supplier_payment_allocations spa ON spa.cash_txn_id=ct.id WHERE spa.supplier_id=? GROUP BY ct.id ORDER BY ct.date,ct.id",(supplier_id,))
    rows=sorted(rows+payment_rows,key=lambda x:(x['date'],x['kind']))
    bal=float(s['opening_balance'] or 0)
    for r in rows: bal+=float(r['credit'] or 0)-float(r['debit'] or 0); r['balance']=round(bal,2)
    return {'supplier':s['name'],'opening_balance':s['opening_balance'],'rows':rows,'closing_balance':round(bal,2)}

@app.get('/api/products')
def products():
    rows=q('SELECT * FROM products ORDER BY kind,name')
    for r in rows:
        state=stock_state(r['id']); r['stock']=state['qty']; r['avg_cost']=state['avg_cost']
    return rows

@app.get('/api/stock-adjustments')
def stock_adjustments_list():
    return q("SELECT sa.*,p.name product,p.stock_category FROM stock_adjustments sa JOIN products p ON p.id=sa.product_id ORDER BY sa.date DESC,sa.id DESC LIMIT 250")
@app.post('/api/products')
def product(x:ProductIn):
    if not x.name.strip(): raise HTTPException(400,'Stock item name is required')
    if q('SELECT id FROM products WHERE lower(trim(name))=lower(trim(?))',(x.name.strip(),),True): raise HTTPException(409,'A stock item with this name already exists.')
    if x.opening_qty and x.opening_cost: ensure_period_open(date.today().isoformat())
    if x.kind not in ('raw','finished'): raise HTTPException(400,'kind must be raw or finished')
    category=x.stock_category or ('raw' if x.kind=='raw' else 'bottle')
    if category not in ('raw','preform','bottle'): raise HTTPException(400,'Stock category must be raw, preform or bottle')
    if x.kind=='raw' and category!='raw': raise HTTPException(400,'Raw material products must use raw category')
    if x.kind=='finished' and category=='raw': raise HTTPException(400,'Finished products must be categorized as preform or bottle')
    if x.opening_qty<0 or x.opening_cost<0: raise HTTPException(400,'Opening quantity/cost cannot be negative')
    with conn() as c:
        try: pid=c.execute('INSERT INTO products(name,sku,kind,stock_category,unit,opening_qty,opening_cost,reorder_level) VALUES(?,?,?,?,?,?,?,?)',(x.name.strip(),x.sku or None,x.kind,category,x.unit,x.opening_qty,x.opening_cost,x.reorder_level)).lastrowid
        except sqlite3.IntegrityError as e: raise HTTPException(400,str(e))
        if x.opening_qty:
            c.execute('INSERT INTO stock_movements(date,product_id,qty,unit_cost,movement_type,reference) VALUES(?,?,?,?,?,?)',(date.today().isoformat(),pid,x.opening_qty,x.opening_cost,'opening','OPENING'))
        c.commit()
    if x.opening_qty and x.opening_cost:
        inventory_account=aid('1200' if x.kind=='raw' else '1210'); equity_account=aid('3000'); opening_value=round(x.opening_qty*x.opening_cost,2)
        post_journal(date.today().isoformat(),f'OPEN-{pid}',f'Opening stock: {x.name}','opening-stock',pid,[(inventory_account,opening_value,0),(equity_account,0,opening_value)])
    return {'id':pid}

@app.put('/api/products/{product_id}')
def update_product(product_id:int,payload:dict):
    old=q('SELECT * FROM products WHERE id=?',(product_id,),True)
    if not old: raise HTTPException(404,'Stock item not found')
    name=_text(payload.get('name') or old['name']); sku=_text(payload.get('sku',old['sku'] or '')) or None
    kind=_text(payload.get('kind') or old['kind']).lower(); category=_text(payload.get('stock_category') or old['stock_category']).lower(); unit=_text(payload.get('unit') or old['unit'])
    try: reorder=float(payload.get('reorder_level',old['reorder_level']) or 0)
    except (ValueError,TypeError): raise HTTPException(400,'Reorder level must be numeric')
    if not name or kind not in ('raw','finished') or category not in ('raw','preform','bottle'): raise HTTPException(400,'Invalid product name/type/category')
    if (kind=='raw') != (category=='raw'): raise HTTPException(400,'Raw materials must use category raw; preforms and bottles must use finished type')
    if q('SELECT id FROM products WHERE lower(trim(name))=lower(trim(?)) AND id<>?',(name,product_id),True): raise HTTPException(409,'A stock item with this name already exists.')
    try: q('UPDATE products SET name=?,sku=?,kind=?,stock_category=?,unit=?,reorder_level=? WHERE id=?',(name,sku,kind,category,unit,reorder,product_id),commit=True)
    except sqlite3.IntegrityError: raise HTTPException(409,'Duplicate product name or SKU.')
    return {'ok':True,'id':product_id}

@app.delete('/api/products/{product_id}')
def delete_product(product_id:int):
    if not q('SELECT id FROM products WHERE id=?',(product_id,),True): raise HTTPException(404,'Stock item not found')
    checks=[('sale_items','product_id'),('purchase_items','product_id'),('production_inputs','product_id'),('productions','finished_product_id'),('recipe_items','product_id'),('recipes','finished_product_id'),('stock_movements','product_id'),('stock_adjustments','product_id')]
    for table,col in checks:
        if q(f'SELECT 1 FROM {table} WHERE {col}=? LIMIT 1',(product_id,),True): raise HTTPException(409,'This stock item has transaction, recipe, or stock-movement history and cannot be deleted. Rename it or leave it inactive instead.')
    q('DELETE FROM products WHERE id=?',(product_id,),commit=True)
    return {'ok':True}

@app.get('/api/machines')
def machines(): return q('SELECT * FROM machines ORDER BY name')
@app.post('/api/machines')
def machine(x:MachineIn): return {'id':q('INSERT INTO machines(name,code,notes) VALUES(?,?,?)',(x.name.strip(),x.code or None,x.notes),commit=True)}

@app.put('/api/machines/{machine_id}')
def machine_update(machine_id:int,x:MachineIn):
    if not q('SELECT id FROM machines WHERE id=?',(machine_id,),True): raise HTTPException(404,'Machine not found')
    if not x.name.strip(): raise HTTPException(400,'Machine name is required')
    try: q('UPDATE machines SET name=?,code=?,notes=? WHERE id=?',(x.name.strip(),x.code or None,x.notes,machine_id),commit=True)
    except sqlite3.IntegrityError: raise HTTPException(409,'Machine name or code is already in use')
    return {'ok':True,'id':machine_id}

@app.post('/api/purchases')
def purchase(x:PurchaseIn):
    ensure_period_open(x.date)
    if not x.items: raise HTTPException(400,'At least one item required')
    if x.purchase_type not in ('registered','unregistered'): raise HTTPException(400,'Invalid purchase type')
    try: date.fromisoformat(x.date)
    except ValueError: raise HTTPException(400,'Invalid purchase date; use YYYY-MM-DD')
    if x.invoice_no.strip() and q('SELECT id FROM purchases WHERE invoice_no=?',(x.invoice_no.strip(),),True): raise HTTPException(409,'Purchase invoice number already exists')
    base=round(sum(i.qty*i.rate for i in x.items),2); gst=round(base*x.gst_rate/100,2) if x.purchase_type=='registered' else 0.0; total=round(base+gst,2)
    if x.paid>total: raise HTTPException(400,'Paid amount cannot exceed invoice total')
    with conn() as c:
        for i in x.items:
            p=c.execute('SELECT * FROM products WHERE id=?',(i.product_id,)).fetchone()
            if not p: raise HTTPException(400,'Purchase product not found')
        pid=c.execute('INSERT INTO purchases(date,invoice_no,supplier_id,total,paid,initial_paid,notes,purchase_type,gst_rate,gst_amount) VALUES(?,?,?,?,?,?,?,?,?,?)',(x.date,x.invoice_no,x.supplier_id,total,x.paid,x.paid,x.notes,x.purchase_type,x.gst_rate if x.purchase_type=='registered' else 0,gst)).lastrowid
        for i in x.items:
            amt=round(i.qty*i.rate,2); c.execute('INSERT INTO purchase_items(purchase_id,product_id,qty,rate,amount) VALUES(?,?,?,?,?)',(pid,i.product_id,i.qty,i.rate,amt))
            c.execute('INSERT INTO stock_movements(date,product_id,qty,unit_cost,movement_type,reference) VALUES(?,?,?,?,?,?)',(x.date,i.product_id,i.qty,i.rate,'purchase',x.invoice_no or f'PUR-{pid}'))
        c.commit()
    inventory_by_account={}
    for i in x.items:
        prd=q('SELECT stock_category FROM products WHERE id=?',(i.product_id,),True)
        inv_account=aid('1200' if prd['stock_category']=='raw' else '1210')
        inventory_by_account[inv_account]=inventory_by_account.get(inv_account,0)+round(i.qty*i.rate,2)
    lines=[(acc,round(val,2),0) for acc,val in inventory_by_account.items()]
    if gst: lines.append((aid('1250'),gst,0))
    if total-x.paid: lines.append((aid('2000'),0,round(total-x.paid,2)))
    if x.paid: lines.append((aid('1000'),0,round(x.paid,2)))
    post_journal(x.date,x.invoice_no or f'PUR-{pid}',f'Purchase {x.invoice_no}', 'purchase',pid,lines)
    return {'id':pid,'base_amount':base,'gst_amount':gst,'total':total}

@app.get('/api/purchases/{purchase_id}/invoice')
def purchase_detail(purchase_id:int):
    p=q('SELECT p.*,s.name supplier FROM purchases p JOIN suppliers s ON s.id=p.supplier_id WHERE p.id=?',(purchase_id,),True)
    if not p: raise HTTPException(404,'Purchase invoice not found')
    p['items']=q('SELECT pi.product_id,pi.qty,pi.rate,pi.amount,pr.name product,pr.unit FROM purchase_items pi JOIN products pr ON pr.id=pi.product_id WHERE pi.purchase_id=?',(purchase_id,))
    return p

@app.put('/api/purchases/{purchase_id}')
def update_purchase(purchase_id:int,x:PurchaseIn):
    old=q('SELECT * FROM purchases WHERE id=?',(purchase_id,),True)
    if not old: raise HTTPException(404,'Purchase invoice not found')
    if 'opening' in str(old.get('notes') or '').lower(): raise HTTPException(409,'Opening payable transactions must be corrected through an opening-balance adjustment.')
    if q('SELECT 1 FROM supplier_payment_allocations WHERE purchase_id=? LIMIT 1',(purchase_id,),True) or float(old['paid'] or 0)>float(old.get('initial_paid') or 0)+0.005:
        raise HTTPException(409,'This purchase has subsequent supplier-payment allocations. Reverse the payments before editing it.')
    ensure_period_open(old['date']); ensure_period_open(x.date)
    try: date.fromisoformat(x.date)
    except ValueError: raise HTTPException(400,'Invalid purchase date; use YYYY-MM-DD')
    if x.purchase_type not in ('registered','unregistered'): raise HTTPException(400,'Invalid purchase type')
    if not q('SELECT id FROM suppliers WHERE id=?',(x.supplier_id,),True): raise HTTPException(400,'Supplier not found')
    if not x.items: raise HTTPException(400,'At least one product line is required')
    if x.invoice_no.strip() and q('SELECT id FROM purchases WHERE invoice_no=? AND id<>?',(x.invoice_no.strip(),purchase_id),True): raise HTTPException(409,'Another purchase already uses this invoice number')
    for item in x.items:
        if not q('SELECT id FROM products WHERE id=?',(item.product_id,),True): raise HTTPException(400,f'Stock item {item.product_id} does not exist')
    base=round(sum(i.qty*i.rate for i in x.items),2); gst=round(base*x.gst_rate/100,2) if x.purchase_type=='registered' else 0.0; total=round(base+gst,2)
    if x.paid>total: raise HTTPException(400,'Paid amount cannot exceed the new purchase total')
    old_ref=_text(old.get('invoice_no')) or f'PUR-{purchase_id}'
    with conn() as c:
        olditems=c.execute('SELECT product_id FROM purchase_items WHERE purchase_id=?',(purchase_id,)).fetchall()
        moves=c.execute("SELECT id,product_id,date FROM stock_movements WHERE date=? AND reference=? AND lower(movement_type) LIKE '%purchase%'",(old['date'],old_ref)).fetchall()
        if olditems and not moves: raise HTTPException(409,'Linked purchase stock movements could not be identified safely. The record was not edited.')
        ids=[m['id'] for m in moves]
        if ids:
            placeholders=','.join('?'*len(ids))
            for m in moves:
                later=c.execute(f'SELECT 1 FROM stock_movements WHERE product_id=? AND (date>? OR (date=? AND id>?)) AND id NOT IN ({placeholders}) LIMIT 1',(m['product_id'],m['date'],m['date'],m['id'],*ids)).fetchone()
                if later: raise HTTPException(409,'Later stock movements depend on this purchase valuation. Make an adjustment or correcting purchase instead.')
            c.execute(f'DELETE FROM stock_movements WHERE id IN ({placeholders})',ids)
        c.execute("DELETE FROM journals WHERE source IN ('purchase','historical-purchase') AND source_id=?",(purchase_id,))
        c.execute('DELETE FROM purchase_items WHERE purchase_id=?',(purchase_id,))
        c.execute('UPDATE purchases SET date=?,invoice_no=?,supplier_id=?,total=?,paid=?,initial_paid=?,notes=?,purchase_type=?,gst_rate=?,gst_amount=? WHERE id=?',(x.date,x.invoice_no,x.supplier_id,total,x.paid,x.paid,x.notes,x.purchase_type,x.gst_rate if x.purchase_type=='registered' else 0,gst,purchase_id))
        new_ref=_text(x.invoice_no) or f'PUR-{purchase_id}'; inventory_by_account=defaultdict(float)
        for item in x.items:
            amount=round(item.qty*item.rate,2)
            c.execute('INSERT INTO purchase_items(purchase_id,product_id,qty,rate,amount) VALUES(?,?,?,?,?)',(purchase_id,item.product_id,item.qty,item.rate,amount))
            c.execute('INSERT INTO stock_movements(date,product_id,qty,unit_cost,movement_type,reference) VALUES(?,?,?,?,?,?)',(x.date,item.product_id,item.qty,item.rate,'purchase',new_ref))
            cat=c.execute('SELECT stock_category FROM products WHERE id=?',(item.product_id,)).fetchone()['stock_category']
            inventory_by_account[aid('1200' if cat=='raw' else '1210')]+=amount
        lines=[(acc,round(val,2),0) for acc,val in inventory_by_account.items()]
        if gst: lines.append((aid('1250'),gst,0))
        if total-x.paid: lines.append((aid('2000'),0,round(total-x.paid,2)))
        if x.paid: lines.append((aid('1000'),0,round(x.paid,2)))
        _import_journal(c,x.date,new_ref,f'Purchase {x.invoice_no}','purchase',purchase_id,lines); c.commit()
    return {'ok':True,'id':purchase_id,'base_amount':base,'gst_amount':gst,'total':total}

@app.post('/api/sales')
def sale(x:SaleIn):
    ensure_period_open(x.date)
    if not x.items: raise HTTPException(400,'At least one item required')
    if x.sale_type not in ('registered','unregistered'): raise HTTPException(400,'Invalid sale type')
    try: date.fromisoformat(x.date)
    except ValueError: raise HTTPException(400,'Invalid sale date; use YYYY-MM-DD')
    if x.invoice_no.strip() and q('SELECT id FROM sales WHERE invoice_no=? AND return_of IS NULL',(x.invoice_no.strip(),),True): raise HTTPException(409,'Sales invoice number already exists')
    base=round(sum(i.qty*i.rate for i in x.items)+sum(a.amount for a in x.adjustments),2); gst=round(base*x.gst_rate/100,2) if x.sale_type=='registered' else 0.0; total=round(base+gst,2)
    if x.paid>total: raise HTTPException(400,'Paid amount cannot exceed invoice total')
    # Client requirement: invoice posting changes customer receivable/ledger only.
    # Stock is issued manually from the Stocks page using a documented adjustment.
    for i in x.items:
        p=q('SELECT * FROM products WHERE id=?',(i.product_id,),True)
        if not p: raise HTTPException(400,'Sales product not found. Add the item under Stocks first. Stock is issued manually after invoicing.')
    with conn() as c:
        sid=c.execute('INSERT INTO sales(date,invoice_no,customer_id,total,paid,initial_paid,notes,sale_type,gst_rate,gst_amount) VALUES(?,?,?,?,?,?,?,?,?,?)',(x.date,x.invoice_no,x.customer_id,total,x.paid,x.paid,x.notes,x.sale_type,x.gst_rate if x.sale_type=='registered' else 0,gst)).lastrowid
        for i in x.items:
            c.execute('INSERT INTO sale_items(sale_id,product_id,qty,rate,amount) VALUES(?,?,?,?,?)',(sid,i.product_id,i.qty,i.rate,round(i.qty*i.rate,2)))
        for a in x.adjustments:
            if a.description.strip() and a.amount:
                c.execute('INSERT INTO sale_adjustments(sale_id,description,amount) VALUES(?,?,?)',(sid,a.description.strip(),round(a.amount,2)))
        c.commit()
    lines=[]
    if total-x.paid: lines.append((aid('1100'),round(total-x.paid,2),0))
    if x.paid: lines.append((aid('1000'),round(x.paid,2),0))
    lines.append((aid('4000'),0,base))
    if gst: lines.append((aid('2050'),0,gst))
    post_journal(x.date,x.invoice_no or f'SAL-{sid}',f'Sale {x.invoice_no}', 'sale',sid,lines)
    return {'id':sid,'base_amount':base,'gst_amount':gst,'total':total,'stock_issue_required':True}

@app.put('/api/sales/{sale_id}')
def update_sale(sale_id:int,x:SaleIn):
    old=q('SELECT * FROM sales WHERE id=?',(sale_id,),True)
    if not old: raise HTTPException(404,'Sales invoice not found')
    if old.get('return_of') is not None or q('SELECT 1 FROM sales WHERE return_of=? LIMIT 1',(sale_id,),True): raise HTTPException(409,'Invoices linked to sales returns cannot be edited. Post a correcting return/credit note instead.')
    if 'opening' in str(old.get('notes') or '').lower(): raise HTTPException(409,'Opening-balance invoices must be corrected through an opening-balance adjustment.')
    if q('SELECT 1 FROM customer_cash_allocations WHERE sale_id=? LIMIT 1',(sale_id,),True) or float(old['paid'] or 0)>float(old.get('initial_paid') or 0)+0.005:
        raise HTTPException(409,'This invoice has receipt allocations. Correct/reverse its receipts first, then edit the invoice.')
    ensure_period_open(old['date']); ensure_period_open(x.date)
    try: date.fromisoformat(x.date)
    except ValueError: raise HTTPException(400,'Invalid sale date; use YYYY-MM-DD')
    if x.sale_type not in ('registered','unregistered'): raise HTTPException(400,'Invalid sale type')
    if not q('SELECT id FROM customers WHERE id=?',(x.customer_id,),True): raise HTTPException(400,'Customer not found')
    if x.invoice_no.strip() and q('SELECT id FROM sales WHERE invoice_no=? AND return_of IS NULL AND id<>?',(x.invoice_no.strip(),sale_id),True): raise HTTPException(409,'Another sales invoice already uses this invoice number')
    if not x.items: raise HTTPException(400,'At least one product line is required')
    for i in x.items:
        if not q('SELECT id FROM products WHERE id=?',(i.product_id,),True): raise HTTPException(400,f'Stock item {i.product_id} does not exist')
    base=round(sum(i.qty*i.rate for i in x.items)+sum(a.amount for a in x.adjustments),2)
    gst=round(base*x.gst_rate/100,2) if x.sale_type=='registered' else 0.0; total=round(base+gst,2)
    if x.paid>total: raise HTTPException(400,'Paid now cannot exceed the new invoice total')
    with conn() as c:
        c.execute("DELETE FROM journals WHERE source IN ('sale','historical-sale') AND source_id=?",(sale_id,))
        c.execute('UPDATE sales SET date=?,invoice_no=?,customer_id=?,total=?,paid=?,initial_paid=?,notes=?,sale_type=?,gst_rate=?,gst_amount=? WHERE id=?',(x.date,x.invoice_no,x.customer_id,total,x.paid,x.paid,x.notes,x.sale_type,x.gst_rate if x.sale_type=='registered' else 0,gst,sale_id))
        c.execute('DELETE FROM sale_items WHERE sale_id=?',(sale_id,)); c.execute('DELETE FROM sale_adjustments WHERE sale_id=?',(sale_id,))
        for i in x.items: c.execute('INSERT INTO sale_items(sale_id,product_id,qty,rate,amount) VALUES(?,?,?,?,?)',(sale_id,i.product_id,i.qty,i.rate,round(i.qty*i.rate,2)))
        for a in x.adjustments:
            if a.description.strip() and a.amount: c.execute('INSERT INTO sale_adjustments(sale_id,description,amount) VALUES(?,?,?)',(sale_id,a.description.strip(),round(a.amount,2)))
        ar_cash=aid('1100'); cash=aid('1000'); revenue=aid('4000'); gst_account=aid('2050')
        lines=[]
        if total-x.paid: lines.append((ar_cash,round(total-x.paid,2),0))
        if x.paid: lines.append((cash,round(x.paid,2),0))
        lines.append((revenue,0,base))
        if gst: lines.append((gst_account,0,gst))
        _import_journal(c,x.date,x.invoice_no.strip() or f'SAL-{sale_id}',f'Sale {x.invoice_no}','sale',sale_id,lines)
        c.commit()
    return {'ok':True,'id':sale_id,'base_amount':base,'gst_amount':gst,'total':total,'stock_issue_required':True}

@app.post('/api/sales/{sale_id}/return')
def sales_return(sale_id:int, payload:dict):
    ensure_period_open(payload.get('date',date.today().isoformat()))
    sale=q('SELECT * FROM sales WHERE id=?',(sale_id,),True)
    if not sale: raise HTTPException(404,'Sale not found')
    items=payload.get('items') or []
    if not items: raise HTTPException(400,'At least one return item required')
    original=q('SELECT * FROM sale_items WHERE sale_id=?',(sale_id,))
    returned=q("SELECT si.product_id,COALESCE(SUM(si.qty),0) qty FROM sale_items si JOIN sales s ON s.id=si.sale_id WHERE s.return_of=? GROUP BY si.product_id",(sale_id,))
    already={r['product_id']:-r['qty'] for r in returned}
    originals={r['product_id']:r for r in original}
    requested_returns={}
    for it in items:
        try: pid=int(it.get('product_id')); qty=float(it.get('qty',0))
        except (TypeError,ValueError): raise HTTPException(400,'Return product and quantity must be valid numbers')
        requested_returns[pid]=requested_returns.get(pid,0)+qty
    for pid,qty in requested_returns.items():
        if qty<=0 or pid not in originals: raise HTTPException(400,'Invalid return item')
        allowed=originals[pid]['qty']-already.get(pid,0)
        if qty>allowed+1e-9: raise HTTPException(400,'Combined return quantity exceeds quantity sold')
    total=0; cogs=0; normalized=[]
    for it in items:
        pid=int(it.get('product_id')); qty=float(it.get('qty',0))
        if qty<=0 or pid not in originals: raise HTTPException(400,'Invalid return item')
        allowed=originals[pid]['qty']-already.get(pid,0)
        if qty>allowed+1e-9: raise HTTPException(400,'Return quantity exceeds sold quantity')
        rate=float(it.get('rate',originals[pid]['rate']))
        uc=avg_cost(pid)
        amount=round(qty*rate,2); total+=amount; cogs+=qty*uc; normalized.append((pid,qty,rate,uc))
    d=payload.get('date',date.today().isoformat()); ref=payload.get('invoice_no') or f'RET-{sale_id}'
    gst_rate=float(sale.get('gst_rate') or 0) if sale.get('sale_type')=='registered' else 0.0
    gst=round(total*gst_rate/100,2); refund_total=round(total+gst,2)
    with conn() as c:
        rid=c.execute('INSERT INTO sales(date,invoice_no,customer_id,total,paid,return_of,notes,sale_type,gst_rate,gst_amount) VALUES(?,?,?,?,?,?,?,?,?,?)',(d,ref,sale['customer_id'],-refund_total,0,sale_id,'Sales return',sale.get('sale_type','unregistered'),gst_rate,-gst)).lastrowid
        for pid,qty,rate,uc in normalized:
            c.execute('INSERT INTO sale_items(sale_id,product_id,qty,rate,amount) VALUES(?,?,?,?,?)',(rid,pid,-qty,rate,-round(qty*rate,2)))
        c.commit()
    # A sales return adjusts the customer ledger only. Physical stock is corrected manually
    # through Stocks, matching the client's explicit manual-dispatch requirement.
    return_lines=[(aid('4100'),round(total,2),0)]
    if gst: return_lines.append((aid('2050'),gst,0))
    return_lines.append((aid('1100'),0,refund_total))
    post_journal(d,ref,f'Sales return against {sale["invoice_no"]}', 'sales-return',rid,return_lines)
    return {'id':rid,'base_amount':round(total,2),'gst_amount':gst,'total':refund_total,'cogs_reversed':round(cogs,2)}

@app.post('/api/production')
def production(x:ProductionIn):
    ensure_period_open(x.date)
    if not x.inputs: raise HTTPException(400,'At least one raw-material or preform input required')
    finished=q('SELECT * FROM products WHERE id=?',(x.finished_product_id,),True)
    if not finished or finished['stock_category'] not in ('preform','bottle'): raise HTTPException(400,'Production output must be a preform or bottle product')
    aggregate_inputs={}
    for i in x.inputs: aggregate_inputs[i.product_id]=aggregate_inputs.get(i.product_id,0)+i.qty
    input_products={}
    for pid,qty in aggregate_inputs.items():
        item_product=q('SELECT * FROM products WHERE id=?',(pid,),True)
        if not item_product: raise HTTPException(400,f'Production input product {pid} was not found')
        input_products[pid]=item_product
        consume_cost(pid,qty)
    if finished['stock_category']=='preform' and any(p['stock_category']!='raw' for p in input_products.values()):
        raise HTTPException(400,'Preform production must consume raw material such as resin/crush; preform inputs are not valid for preform production.')
    if finished['stock_category']=='bottle' and not any(p['stock_category']=='preform' for p in input_products.values()):
        raise HTTPException(400,'Bottle production must include at least one preform input. Add preform quantity and optionally handles/caps as raw-material inputs.')
    input_total=0
    normalized_inputs=[]
    for i in x.inputs:
        p=input_products[i.product_id]
        if p['stock_category'] not in ('raw','preform'): raise HTTPException(400,'Production inputs must be raw materials or preforms')
        actual_uc=consume_cost(i.product_id,i.qty)
        if actual_uc <= 0 and i.unit_cost > 0: actual_uc=i.unit_cost
        normalized_inputs.append((i.product_id,i.qty,actual_uc))
        input_total+=i.qty*actual_uc
    total=round(input_total+x.labor_cost+x.overhead_cost,2)
    unit=total/x.finished_qty
    with conn() as c:
        pr=c.execute('INSERT INTO productions(date,production_no,machine_id,finished_product_id,finished_qty,labor_cost,overhead_cost,waste_qty,total_cost,notes) VALUES(?,?,?,?,?,?,?,?,?,?)',(x.date,x.production_no,x.machine_id,x.finished_product_id,x.finished_qty,x.labor_cost,x.overhead_cost,x.waste_qty,total,x.notes)).lastrowid
        for pid,qty,uc in normalized_inputs:
            amt=round(qty*uc,2); c.execute('INSERT INTO production_inputs(production_id,product_id,qty,unit_cost,amount) VALUES(?,?,?,?,?)',(pr,pid,qty,uc,amt)); c.execute('INSERT INTO stock_movements(date,product_id,qty,unit_cost,movement_type,reference) VALUES(?,?,?,?,?,?)',(x.date,pid,-qty,uc,'production-consumption',x.production_no or f'PROD-{pr}'))
        c.execute('INSERT INTO stock_movements(date,product_id,qty,unit_cost,movement_type,reference) VALUES(?,?,?,?,?,?)',(x.date,x.finished_product_id,x.finished_qty,unit,'production-output',x.production_no or f'PROD-{pr}'))
        c.commit()
    fg=aid('1210'); raw=aid('1200'); accr=aid('2100')
    # Capitalize all manufacturing cost into finished goods; labour/overhead are held in an accrual/absorption account until paid/allocated.
    lines=[(fg,total,0)]
    # Credit each consumed inventory category to its own inventory account.
    by_account={}
    for pid,qty,uc in normalized_inputs:
        product_row=q('SELECT stock_category FROM products WHERE id=?',(pid,),True)
        account=aid('1200' if product_row['stock_category']=='raw' else '1210')
        by_account[account]=by_account.get(account,0)+qty*uc
    for account,amount in by_account.items():
        if amount: lines.append((account,0,round(amount,2)))
    extra=round(x.labor_cost+x.overhead_cost,2)
    if extra: lines.append((accr,0,extra))
    post_journal(x.date,x.production_no,f'Production {x.production_no}', 'production',pr,lines)
    return {'id':pr,'total_cost':total,'unit_cost':round(unit,4)}

def expense_account_for(category_name):
    catmap={'Electricity':'5100','Salaries':'5110','Fuel / Diesel':'5120','Repairs & Maintenance':'5130','Machine Expenses':'5140','Factory Expenses':'5150','Office Expenses':'5160','Transportation':'5170','Other':'5190'}
    if category_name in catmap: return aid(catmap[category_name])
    existing=q("SELECT id FROM accounts WHERE type='expense' AND lower(name)=lower(?)",(category_name,),True)
    if existing: return existing['id']
    max_code=q("SELECT COALESCE(MAX(CAST(code AS INTEGER)),5190) m FROM accounts WHERE type='expense'",one=True)['m']
    code=str(max(5200,int(max_code or 5190)+10))
    try: return q("INSERT INTO accounts(code,name,type) VALUES(?,?,'expense')",(code,category_name),commit=True)
    except sqlite3.IntegrityError:
        row=q("SELECT id FROM accounts WHERE name=? AND type='expense'",(category_name,),True)
        if row: return row['id']
        raise

@app.post('/api/expenses')
def expense(x:ExpenseIn):
    ensure_period_open(x.date)
    debit=expense_account_for(x.category.strip() or 'Other'); credit=aid('1000' if x.payment_account=='Cash' else '1010')
    eid=q('INSERT INTO expenses(date,category,description,amount,payment_account_id,notes) VALUES(?,?,?,?,?,?)',(x.date,x.category,x.description,x.amount,credit,x.notes),commit=True)
    post_journal(x.date,f'EXP-{eid}',x.description or x.category,'expense',eid,[(debit,x.amount,0),(credit,0,x.amount)])
    return {'id':eid}

@app.put('/api/expenses/{expense_id}')
def expense_update(expense_id:int,x:ExpenseIn):
    old=q('SELECT * FROM expenses WHERE id=?',(expense_id,),True)
    if not old: raise HTTPException(404,'Expense not found')
    ensure_period_open(old['date']); ensure_period_open(x.date)
    if not x.category.strip() or x.amount<=0: raise HTTPException(400,'Expense category and positive amount are required')
    debit=expense_account_for(x.category.strip()); credit=aid('1000' if x.payment_account=='Cash' else '1010')
    with conn() as c:
        c.execute("DELETE FROM journals WHERE source='expense' AND source_id=?",(expense_id,))
        c.execute('UPDATE expenses SET date=?,category=?,description=?,amount=?,payment_account_id=?,notes=? WHERE id=?',(x.date,x.category.strip(),x.description,x.amount,credit,x.notes,expense_id))
        _import_journal(c,x.date,f'EXP-{expense_id}',x.description or x.category,'expense',expense_id,[(debit,x.amount,0),(credit,0,x.amount)])
        c.commit()
    return {'ok':True,'id':expense_id}

@app.post('/api/cash')
def cash_txn(x:CashIn):
    ensure_period_open(x.date)
    if x.direction not in ('receipt','payment'): raise HTTPException(400,'direction must be receipt or payment')
    cash=aid('1000' if x.account=='Cash' else '1010'); contra=aid('5190')
    if x.direction=='receipt' and x.customer_id:
        customer=q('SELECT id FROM customers WHERE id=?',(x.customer_id,),True)
        if not customer: raise HTTPException(404,'Customer not found')
        outstanding=round(sum(r['total']-r['paid'] for r in q('SELECT total,paid FROM sales WHERE customer_id=? AND return_of IS NULL ORDER BY date,id',(x.customer_id,))),2)
        if x.amount>outstanding+0.005: raise HTTPException(400,f'Receipt exceeds customer outstanding balance ({outstanding:.2f})')
        left=round(x.amount,2)
        with conn() as c:
            invoices=c.execute('SELECT id,total,paid FROM sales WHERE customer_id=? AND return_of IS NULL AND total>paid ORDER BY date,id',(x.customer_id,)).fetchall()
            allocations=[]
            for inv in invoices:
                alloc=min(left,round(inv['total']-inv['paid'],2))
                if alloc>0:
                    c.execute('UPDATE sales SET paid=paid+? WHERE id=?',(alloc,inv['id']))
                    allocations.append((inv['id'],alloc)); left=round(left-alloc,2)
                if left<=0.005: break
            cid=c.execute('INSERT INTO cash_txns(date,account_id,direction,category,description,amount,reference) VALUES(?,?,?,?,?,?,?)',(x.date,cash,x.direction,x.category,x.description,x.amount,x.reference)).lastrowid
            for sale_id,alloc in allocations: c.execute('INSERT INTO customer_cash_allocations(cash_txn_id,customer_id,sale_id,amount) VALUES(?,?,?,?)',(cid,x.customer_id,sale_id,alloc))
            c.commit()
        lines=[(cash,x.amount,0),(aid('1100'),0,x.amount)]
    elif x.direction=='payment' and x.supplier_id:
        supplier=q('SELECT id FROM suppliers WHERE id=?',(x.supplier_id,),True)
        if not supplier: raise HTTPException(404,'Supplier not found')
        outstanding=round(sum(r['total']-r['paid'] for r in q('SELECT total,paid FROM purchases WHERE supplier_id=? ORDER BY date,id',(x.supplier_id,))),2)
        if x.amount>outstanding+0.005: raise HTTPException(400,f'Payment exceeds supplier outstanding balance ({outstanding:.2f})')
        left=round(x.amount,2)
        with conn() as c:
            invoices=c.execute('SELECT id,total,paid FROM purchases WHERE supplier_id=? AND total>paid ORDER BY date,id',(x.supplier_id,)).fetchall()
            allocations=[]
            for inv in invoices:
                alloc=min(left,round(inv['total']-inv['paid'],2))
                if alloc>0:
                    c.execute('UPDATE purchases SET paid=paid+? WHERE id=?',(alloc,inv['id']))
                    allocations.append((inv['id'],alloc)); left=round(left-alloc,2)
                if left<=0.005: break
            cid=c.execute('INSERT INTO cash_txns(date,account_id,direction,category,description,amount,reference) VALUES(?,?,?,?,?,?,?)',(x.date,cash,x.direction,x.category,x.description,x.amount,x.reference)).lastrowid
            for purchase_id,alloc in allocations: c.execute('INSERT INTO supplier_payment_allocations(cash_txn_id,supplier_id,purchase_id,amount) VALUES(?,?,?,?)',(cid,x.supplier_id,purchase_id,alloc))
            c.commit()
        lines=[(aid('2000'),x.amount,0),(cash,0,x.amount)]
    else:
        if x.direction=='receipt': lines=[(cash,x.amount,0),(contra,0,x.amount)]
        else: lines=[(contra,x.amount,0),(cash,0,x.amount)]
        cid=q('INSERT INTO cash_txns(date,account_id,direction,category,description,amount,reference) VALUES(?,?,?,?,?,?,?)',(x.date,cash,x.direction,x.category,x.description,x.amount,x.reference),commit=True)
    post_journal(x.date,x.reference,x.description,'cash',cid,lines)
    return {'id':cid,'customer_id':x.customer_id,'supplier_id':x.supplier_id}

@app.get('/api/cash')
def cash_txns_list():
    rows=q("SELECT ct.id,ct.date,ct.direction,ct.category,ct.description,ct.amount,ct.reference,a.name account FROM cash_txns ct JOIN accounts a ON a.id=ct.account_id ORDER BY ct.date DESC,ct.id DESC LIMIT 500")
    for r in rows:
        customers_rows=q('SELECT DISTINCT c.name FROM customer_cash_allocations x JOIN customers c ON c.id=x.customer_id WHERE x.cash_txn_id=?',(r['id'],))
        suppliers_rows=q('SELECT DISTINCT s.name FROM supplier_payment_allocations x JOIN suppliers s ON s.id=x.supplier_id WHERE x.cash_txn_id=?',(r['id'],))
        r['customer']=', '.join(x['name'] for x in customers_rows); r['supplier']=', '.join(x['name'] for x in suppliers_rows)
        r['linked']=bool(r['customer'] or r['supplier'])
    return rows

@app.put('/api/cash/{cash_id}')
def cash_update(cash_id:int,payload:dict):
    old=q('SELECT * FROM cash_txns WHERE id=?',(cash_id,),True)
    if not old: raise HTTPException(404,'Cash/bank transaction not found')
    if str(old.get('category') or '').lower()=='historical import': raise HTTPException(409,'Historical-import receipts are tied to imported sales and cannot be edited here.')
    d=_date_iso(payload.get('date')) or old['date']; ensure_period_open(old['date']); ensure_period_open(d)
    amount=_number(payload.get('amount',old['amount']))
    if amount is None or amount<=0: raise HTTPException(400,'Amount must be greater than zero')
    ca=q('SELECT * FROM customer_cash_allocations WHERE cash_txn_id=?',(cash_id,)); pa=q('SELECT * FROM supplier_payment_allocations WHERE cash_txn_id=?',(cash_id,))
    if (ca or pa) and abs(amount-float(old['amount']))>0.005:
        raise HTTPException(409,'Amount cannot be changed on an allocated receipt/payment. Reverse the linked invoice allocations first; date, account, description and reference can still be edited.')
    account_name=_text(payload.get('account') or ('Cash' if old['account_id']==aid('1000') else 'Bank'))
    if account_name not in ('Cash','Bank'): raise HTTPException(400,'Account must be Cash or Bank')
    cash_account=aid('1000' if account_name=='Cash' else '1010'); direction=old['direction']; contra=aid('5190')
    category=_text(payload.get('category',old['category'] or '')); description=_text(payload.get('description',old['description'] or '')); reference=_text(payload.get('reference',old['reference'] or ''))
    if ca: lines=[(cash_account,amount,0),(aid('1100'),0,amount)]
    elif pa: lines=[(aid('2000'),amount,0),(cash_account,0,amount)]
    elif direction=='receipt': lines=[(cash_account,amount,0),(contra,0,amount)]
    else: lines=[(contra,amount,0),(cash_account,0,amount)]
    with conn() as c:
        c.execute("DELETE FROM journals WHERE source='cash' AND source_id=?",(cash_id,))
        c.execute('UPDATE cash_txns SET date=?,account_id=?,category=?,description=?,amount=?,reference=? WHERE id=?',(d,cash_account,category,description,amount,reference,cash_id))
        _import_journal(c,d,reference,description,'cash',cash_id,lines); c.commit()
    return {'ok':True,'id':cash_id,'amount':amount}

class StockAdjustmentIn(BaseModel):
    date:str
    product_id:int
    direction:str
    qty:float=Field(gt=0)
    unit_cost:float=Field(default=0,ge=0)
    reason:str
    notes:str=''

@app.post('/api/stock-adjustments')
def stock_adjustment(x:StockAdjustmentIn):
    ensure_period_open(x.date)
    if x.direction not in ('in','out'): raise HTTPException(400,'Direction must be in or out')
    p=q('SELECT * FROM products WHERE id=?',(x.product_id,),True)
    if not p: raise HTTPException(404,'Product not found')
    qty=x.qty if x.direction=='in' else -x.qty
    cost=x.unit_cost or avg_cost(x.product_id)
    if x.direction=='out' and stock_balance(x.product_id)+1e-9<x.qty: raise HTTPException(400,'Insufficient stock for manual issue')
    with conn() as c:
        aid_=c.execute('INSERT INTO stock_adjustments(date,product_id,qty,unit_cost,reason,notes) VALUES(?,?,?,?,?,?)',(x.date,x.product_id,qty,cost,x.reason.strip(),x.notes)).lastrowid
        c.execute('INSERT INTO stock_movements(date,product_id,qty,unit_cost,movement_type,reference) VALUES(?,?,?,?,?,?)',(x.date,x.product_id,qty,cost,'manual-stock-'+x.direction,f'STOCK-{aid_}'))
        c.commit()
    # Manual issue reduces inventory and books COGS; stock-in is recorded against owner equity pending accountant-approved opening/adjustment treatment.
    value=round(x.qty*cost,2)
    inv=aid('1200' if p['stock_category']=='raw' else '1210')
    if x.direction=='out': lines=[(aid('5000'),value,0),(inv,0,value)]
    else: lines=[(inv,value,0),(aid('3000'),0,value)]
    post_journal(x.date,f'STOCK-{aid_}',x.reason,'stock-adjustment',aid_,lines)
    return {'id':aid_,'quantity_change':qty,'value':value,'stock_after':stock_balance(x.product_id)}

@app.put('/api/stock-adjustments/{adjustment_id}')
def stock_adjustment_update(adjustment_id:int,x:StockAdjustmentIn):
    old=q('SELECT * FROM stock_adjustments WHERE id=?',(adjustment_id,),True)
    if not old: raise HTTPException(404,'Stock adjustment not found')
    ensure_period_open(old['date']); ensure_period_open(x.date)
    if x.direction not in ('in','out'): raise HTTPException(400,'Direction must be in or out')
    p=q('SELECT * FROM products WHERE id=?',(x.product_id,),True)
    if not p: raise HTTPException(404,'Stock item not found')
    if x.product_id!=old['product_id']: raise HTTPException(400,'To change the product, delete the adjustment if safe and create a new one for the correct item.')
    move=q("SELECT * FROM stock_movements WHERE reference=? AND movement_type LIKE 'manual-stock-%' ORDER BY id DESC LIMIT 1",(f'STOCK-{adjustment_id}',),True)
    if not move: raise HTTPException(409,'Linked stock movement not found; adjustment was not changed.')
    later=q('SELECT 1 FROM stock_movements WHERE product_id=? AND (date>? OR (date=? AND id>?)) LIMIT 1',(x.product_id,move['date'],move['date'],move['id']),True)
    if later: raise HTTPException(409,'Later stock movements depend on this valuation. Post a correcting stock adjustment instead of editing this one.')
    current=stock_balance(x.product_id); qty_before=round(current-float(old['qty'] or 0),6)
    if x.direction=='out' and qty_before+1e-9<x.qty: raise HTTPException(400,f'Insufficient stock before this adjustment ({qty_before:g} available).')
    change=float(x.qty) if x.direction=='in' else -float(x.qty)
    cost=float(x.unit_cost or old['unit_cost'] or 0)
    with conn() as c:
        c.execute('UPDATE stock_adjustments SET date=?,qty=?,unit_cost=?,reason=?,notes=? WHERE id=?',(x.date,change,cost,x.reason.strip(),x.notes,adjustment_id))
        c.execute('UPDATE stock_movements SET date=?,qty=?,unit_cost=?,movement_type=?,reference=? WHERE id=?',(x.date,change,cost,f'manual-stock-{x.direction}',f'STOCK-{adjustment_id}',move['id']))
        c.execute("DELETE FROM journals WHERE source='stock-adjustment' AND source_id=?",(adjustment_id,))
        value=round(abs(change)*cost,2); inv=aid('1200' if p['stock_category']=='raw' else '1210')
        lines=[(aid('5000'),value,0),(inv,0,value)] if change<0 else [(inv,value,0),(aid('3000'),0,value)]
        _import_journal(c,x.date,f'STOCK-{adjustment_id}',x.reason,'stock-adjustment',adjustment_id,lines); c.commit()
    return {'ok':True,'id':adjustment_id,'quantity_change':change,'stock_after':stock_balance(x.product_id)}

@app.get('/api/dashboard')
def dashboard():
    stock=round(sum(r['value'] for r in inventory()),2)
    sales=q('SELECT COALESCE(SUM(total),0) v FROM sales WHERE date>=date("now","start of month")',one=True)['v']
    purchases=q('SELECT COALESCE(SUM(total),0) v FROM purchases WHERE date>=date("now","start of month")',one=True)['v']
    ar=q('SELECT COALESCE(SUM(total-paid),0) v FROM sales',one=True)['v']; ap=q('SELECT COALESCE(SUM(total-paid),0) v FROM purchases',one=True)['v']
    return {'stock_value':round(stock,2),'month_sales':round(sales,2),'month_purchases':round(purchases,2),'receivables':round(ar,2),'payables':round(ap,2)}

def _validate_dates(start_date: str | None, end_date: str | None):
    for label,value in [('start date',start_date),('end date',end_date)]:
        if value:
            try: datetime.strptime(value,'%Y-%m-%d')
            except ValueError: raise HTTPException(400,f'Invalid {label}; use YYYY-MM-DD')
    if start_date and end_date and start_date>end_date: raise HTTPException(400,'Start date must be on or before end date')

@app.get('/api/reports/trial-balance')
def trial_balance(start_date: str | None = None, end_date: str | None = None):
    _validate_dates(start_date,end_date)
    clauses=[]; args=[]
    if start_date: clauses.append('j.date>=?'); args.append(start_date)
    if end_date: clauses.append('j.date<=?'); args.append(end_date)
    join=' LEFT JOIN journals j ON j.id=jl.journal_id'
    if clauses: join += ' AND ' + ' AND '.join(clauses)
    rows=q(f'''SELECT a.code,a.name,a.type,ROUND(COALESCE(SUM(CASE WHEN j.id IS NOT NULL THEN jl.debit ELSE 0 END),0),2) debit,ROUND(COALESCE(SUM(CASE WHEN j.id IS NOT NULL THEN jl.credit ELSE 0 END),0),2) credit FROM accounts a LEFT JOIN journal_lines jl ON jl.account_id=a.id{join} GROUP BY a.id ORDER BY a.code''',args)
    for r in rows: r['balance']=round(r['debit']-r['credit'],2)
    return rows
@app.get('/api/reports/ledger')
def ledger(account_id:int|None=None, start_date: str | None = None, end_date: str | None = None):
    _validate_dates(start_date,end_date)
    sql='''SELECT j.date,j.reference,j.memo,a.code,a.name,jl.debit,jl.credit FROM journal_lines jl JOIN journals j ON j.id=jl.journal_id JOIN accounts a ON a.id=jl.account_id'''; clauses=[]; args=[]
    if account_id: clauses.append('a.id=?'); args.append(account_id)
    if start_date: clauses.append('j.date>=?'); args.append(start_date)
    if end_date: clauses.append('j.date<=?'); args.append(end_date)
    if clauses: sql+=' WHERE '+' AND '.join(clauses)
    sql+=' ORDER BY j.date,j.id,jl.id'; return q(sql,args)
@app.get('/api/reports/pl')
def pl(start_date: str | None = None, end_date: str | None = None):
    _validate_dates(start_date,end_date)
    clauses=["a.type IN ('income','expense')"]; args=[]
    if start_date: clauses.append('j.date>=?'); args.append(start_date)
    if end_date: clauses.append('j.date<=?'); args.append(end_date)
    rows=q(f'''SELECT a.code,a.name,a.type,ROUND(COALESCE(SUM(CASE WHEN j.id IS NOT NULL THEN jl.debit ELSE 0 END),0),2) d,ROUND(COALESCE(SUM(CASE WHEN j.id IS NOT NULL THEN jl.credit ELSE 0 END),0),2) c FROM accounts a LEFT JOIN journal_lines jl ON jl.account_id=a.id LEFT JOIN journals j ON j.id=jl.journal_id WHERE {' AND '.join(clauses)} GROUP BY a.id ORDER BY a.code''',args)
    income=sum(r['c']-r['d'] for r in rows if r['type']=='income'); expenses=sum(r['d']-r['c'] for r in rows if r['type']=='expense')
    return {'income':round(income,2),'expenses':round(expenses,2),'net_profit':round(income-expenses,2),'lines':rows}
@app.get('/api/reports/balance-sheet')
def bs(as_of: str | None = None):
    _validate_dates(None,as_of)
    date_join=' LEFT JOIN journals j ON j.id=jl.journal_id'
    if as_of: date_join += ' AND j.date<=?'
    rows=q(f'''SELECT a.code,a.name,a.type,ROUND(COALESCE(SUM(CASE WHEN j.id IS NOT NULL THEN jl.debit-jl.credit ELSE 0 END),0),2) bal FROM accounts a LEFT JOIN journal_lines jl ON jl.account_id=a.id{date_join} WHERE a.type IN ('asset','liability','equity') GROUP BY a.id ORDER BY a.code''',[as_of] if as_of else [])
    assets=sum(r['bal'] for r in rows if r['type']=='asset'); liabilities=sum(-r['bal'] for r in rows if r['type']=='liability'); equity=sum(-r['bal'] for r in rows if r['type']=='equity')
    profit=pl(end_date=as_of)['net_profit'] if as_of else pl()['net_profit']; equity+=profit
    return {'assets':round(assets,2),'liabilities':round(liabilities,2),'equity':round(equity,2),'balanced':abs(assets-(liabilities+equity))<0.01,'lines':rows}
@app.get('/api/reports/inventory')
def inventory():
    rows=q('SELECT id,name,sku,kind,stock_category,unit,reorder_level FROM products ORDER BY stock_category,name')
    for r in rows:
        state=stock_state(r['id']); r.update(state); r['low_stock']=r['qty']<=r['reorder_level']
    return rows
@app.get('/api/reports/production-cost')
def prod_cost(start_date: str | None = None, end_date: str | None = None):
    _validate_dates(start_date,end_date)
    clauses=[]; args=[]
    if start_date: clauses.append('date>=?'); args.append(start_date)
    if end_date: clauses.append('date<=?'); args.append(end_date)
    where=(' WHERE '+' AND '.join(clauses)) if clauses else ''
    return q(f'SELECT date,production_no,finished_qty,labor_cost,overhead_cost,total_cost,CASE WHEN finished_qty>0 THEN total_cost/finished_qty ELSE 0 END unit_cost FROM productions{where} ORDER BY date DESC,id DESC',args)
@app.get('/api/reports/ar')
def ar(start_date: str | None = None, end_date: str | None = None):
    _validate_dates(start_date,end_date); clauses=[]; args=[]
    if start_date: clauses.append('s.date>=?'); args.append(start_date)
    if end_date: clauses.append('s.date<=?'); args.append(end_date)
    where=(' WHERE '+' AND '.join(clauses)) if clauses else ''
    return q(f'SELECT c.name customer,ROUND(SUM(s.total),2) sales,ROUND(SUM(s.paid),2) paid,ROUND(SUM(s.total-s.paid),2) outstanding FROM sales s JOIN customers c ON c.id=s.customer_id{where} GROUP BY c.id ORDER BY outstanding DESC',args)
@app.get('/api/reports/ap')
def ap(start_date: str | None = None, end_date: str | None = None):
    _validate_dates(start_date,end_date); clauses=[]; args=[]
    if start_date: clauses.append('p.date>=?'); args.append(start_date)
    if end_date: clauses.append('p.date<=?'); args.append(end_date)
    where=(' WHERE '+' AND '.join(clauses)) if clauses else ''
    return q(f'SELECT s.name supplier,ROUND(SUM(p.total),2) purchases,ROUND(SUM(p.paid),2) paid,ROUND(SUM(p.total-p.paid),2) outstanding FROM purchases p JOIN suppliers s ON s.id=p.supplier_id{where} GROUP BY s.id ORDER BY outstanding DESC',args)

@app.get('/api/reports/cash-flow')
def cash_flow(start_date: str | None = None, end_date: str | None = None):
    _validate_dates(start_date,end_date); clauses=["a.code IN ('1000','1010')"]; args=[]
    if start_date: clauses.append('j.date>=?'); args.append(start_date)
    if end_date: clauses.append('j.date<=?'); args.append(end_date)
    rows=q(f"SELECT j.date,j.reference,j.memo,a.name account,ROUND(SUM(jl.debit-jl.credit),2) net FROM journal_lines jl JOIN journals j ON j.id=jl.journal_id JOIN accounts a ON a.id=jl.account_id WHERE {' AND '.join(clauses)} GROUP BY j.id,a.id ORDER BY j.date,j.id",args)
    return {'rows':rows,'net_cash_change':round(sum(r['net'] for r in rows),2)}

@app.get('/api/export/{report}')
def export_report(report:str):
    routes={'trial-balance':'/api/reports/trial-balance','inventory':'/api/reports/inventory','production-cost':'/api/reports/production-cost','ar':'/api/reports/ar','ap':'/api/reports/ap'}
    # direct dispatch avoids HTTP client dependency
    data={'trial-balance':trial_balance(),'inventory':inventory(),'production-cost':prod_cost(),'ar':ar(),'ap':ap()}.get(report)
    if data is None: raise HTTPException(404,'Unknown report')
    if isinstance(data,dict): data=data.get('lines',[])
    out=io.StringIO(); w=csv.DictWriter(out,fieldnames=list(data[0].keys()) if data else ['message']); w.writeheader(); w.writerows(data)
    return JSONResponse({'filename':f'{report}.csv','csv':out.getvalue()})

@app.post('/api/backup')
def backup():
    # SQLite's online backup API gives a consistent snapshot even if the ERP is open.
    out=DB_DIR/f'backup_{datetime.now().strftime("%Y%m%d_%H%M%S")}.db'
    with sqlite3.connect(DB) as source, sqlite3.connect(out) as target:
        source.backup(target)
        target.execute('PRAGMA integrity_check')
    return {'path':str(out),'filename':out.name}

# ---------- Extended business modules (recipes, ownership, payroll, closing) ----------
class RecipeItemIn(BaseModel): product_id:int; qty_per_unit:float=Field(gt=0)
class RecipeExtraCostIn(BaseModel): name:str; amount_per_unit:float=Field(ge=0)
class RecipeIn(BaseModel): name:str; finished_product_id:int; labor_cost:float=Field(default=0,ge=0); molding_cost:float=Field(default=0,ge=0); electricity_cost:float=Field(default=0,ge=0); packaging_cost:float=Field(default=0,ge=0); petty_expense:float=Field(default=0,ge=0); line_losses:float=Field(default=0,ge=0); other_factory_expenses:float=Field(default=0,ge=0); rent_cost:float=Field(default=0,ge=0); notes:str=''; items:list[RecipeItemIn]; extra_costs:list[RecipeExtraCostIn]=[]
class InvestorIn(BaseModel): name:str; share_per_kg:float=Field(default=0,ge=0); notes:str=''
class OwnershipTxnIn(BaseModel): date:str; kind:str; amount:float=Field(default=0,ge=0); kg:float=Field(default=0,ge=0); service_charge:float=Field(default=0,ge=0); notes:str=''
class PartnerIn(BaseModel): name:str; share_percent:float=Field(default=0,ge=0,le=100); investment:float=Field(default=0,ge=0); date:str=''; notes:str=''
class PartnerTxnIn(BaseModel): date:str; kind:str; amount:float=Field(gt=0); notes:str=''
class AssetIn(BaseModel): name:str; asset_type:str; acquisition_date:str=''; value:float=Field(ge=0); notes:str=''
class PayrollIn(BaseModel): date:str; employee_name:str; role:str=''; base_salary:float=Field(ge=0); allowances:float=Field(default=0,ge=0); deductions:float=Field(default=0,ge=0); paid:float=Field(default=0,ge=0); notes:str=''

@app.get('/api/sales')
def sales_list():
    return q('SELECT s.*,c.name customer FROM sales s JOIN customers c ON c.id=s.customer_id ORDER BY s.date DESC,s.id DESC')

@app.get('/api/sales/{sale_id}/invoice')
def invoice_detail(sale_id:int):
    s=q('SELECT s.*,c.name customer,c.phone,c.address FROM sales s JOIN customers c ON c.id=s.customer_id WHERE s.id=?',(sale_id,),True)
    if not s: raise HTTPException(404,'Invoice not found')
    s['items']=q('SELECT si.product_id,si.qty,si.rate,si.amount,si.kg,p.name product,p.unit FROM sale_items si JOIN products p ON p.id=si.product_id WHERE si.sale_id=?',(sale_id,))
    s['adjustments']=q('SELECT description,amount FROM sale_adjustments WHERE sale_id=? ORDER BY id',(sale_id,)) if q("SELECT 1 FROM sqlite_master WHERE type='table' AND name='sale_adjustments'",one=True) else []
    s['base_amount']=round(sum(i['amount'] for i in s['items'])+sum(a['amount'] for a in s['adjustments']),2)
    return s

@app.get('/api/purchases')
def purchases_list():
    return q('SELECT p.*,s.name supplier FROM purchases p JOIN suppliers s ON s.id=p.supplier_id ORDER BY p.date DESC,p.id DESC')

@app.get('/api/recipes')
def recipes_list():
    rows=q('SELECT r.*,p.name finished_product FROM recipes r JOIN products p ON p.id=r.finished_product_id ORDER BY r.name')
    for r in rows:
        r['items']=q('SELECT ri.product_id,ri.qty_per_unit,p.name product,p.unit FROM recipe_items ri JOIN products p ON p.id=ri.product_id WHERE ri.recipe_id=?',(r['id'],))
        r['extra_costs']=q('SELECT name,amount_per_unit FROM recipe_extra_costs WHERE recipe_id=? ORDER BY id',(r['id'],))
    return rows

def _validate_recipe_composition(finished_product_id:int, items:list[RecipeItemIn]):
    # Validate inputs against the client-defined preform/bottle workflow.
    fg=q('SELECT * FROM products WHERE id=?',(finished_product_id,),True)
    if not fg or fg['stock_category'] not in ('preform','bottle'):
        raise HTTPException(400,'Recipe output must be a preform or bottle product')
    categories=[]
    for item in items:
        product_row=q('SELECT * FROM products WHERE id=?',(item.product_id,),True)
        if not product_row:
            raise HTTPException(400,f'Recipe input product {item.product_id} was not found')
        categories.append(product_row['stock_category'])
    if fg['stock_category']=='preform' and any(cat!='raw' for cat in categories):
        raise HTTPException(400,'A preform recipe must consume raw material such as resin/crush only.')
    if fg['stock_category']=='bottle' and 'preform' not in categories:
        raise HTTPException(400,'A bottle recipe must include at least one preform input; caps/handles may be added as raw materials.')
    if any(cat not in ('raw','preform') for cat in categories):
        raise HTTPException(400,'Recipe ingredients must be raw materials or preforms')
    return fg

@app.post('/api/recipes')
def recipe_create(x:RecipeIn):
    if not x.name.strip() or not x.items: raise HTTPException(400,'Recipe name and at least one raw material are required')
    fg=_validate_recipe_composition(x.finished_product_id,x.items)
    with conn() as c:
        try:
            rid=c.execute('INSERT INTO recipes(name,finished_product_id,labor_cost,molding_cost,electricity_cost,packaging_cost,petty_expense,line_losses,other_factory_expenses,rent_cost,notes) VALUES(?,?,?,?,?,?,?,?,?,?,?)',(x.name.strip(),x.finished_product_id,x.labor_cost,x.molding_cost,x.electricity_cost,x.packaging_cost,x.petty_expense,x.line_losses,x.other_factory_expenses,x.rent_cost,x.notes)).lastrowid
            c.executemany('INSERT INTO recipe_items(recipe_id,product_id,qty_per_unit) VALUES(?,?,?)',[(rid,i.product_id,i.qty_per_unit) for i in x.items]);
            c.executemany('INSERT INTO recipe_extra_costs(recipe_id,name,amount_per_unit) VALUES(?,?,?)',[(rid,e.name.strip(),e.amount_per_unit) for e in x.extra_costs if e.name.strip()]); c.commit()
        except sqlite3.IntegrityError as e: raise HTTPException(400,'A recipe already exists for this finished product, or the data is invalid.')
    return {'id':rid}

@app.put('/api/recipes/{recipe_id}')
def recipe_update(recipe_id:int,x:RecipeIn):
    old=q('SELECT * FROM recipes WHERE id=?',(recipe_id,),True)
    if not old: raise HTTPException(404,'Recipe not found')
    if q('SELECT 1 FROM productions WHERE notes LIKE ? LIMIT 1',(f'%Recipe: {old["name"]}%',),True):
        raise HTTPException(409,'This recipe has been used for production. Keep its historical version and create a new recipe instead.')
    if not x.name.strip() or not x.items: raise HTTPException(400,'Recipe name and at least one ingredient are required')
    fg=_validate_recipe_composition(x.finished_product_id,x.items)
    with conn() as c:
        try:
            other=c.execute('SELECT id FROM recipes WHERE finished_product_id=? AND id<>?',(x.finished_product_id,recipe_id)).fetchone()
            if other: raise HTTPException(409,'Another recipe already exists for this finished product')
            c.execute('UPDATE recipes SET name=?,finished_product_id=?,labor_cost=?,molding_cost=?,electricity_cost=?,packaging_cost=?,petty_expense=?,line_losses=?,other_factory_expenses=?,rent_cost=?,notes=? WHERE id=?',(x.name.strip(),x.finished_product_id,x.labor_cost,x.molding_cost,x.electricity_cost,x.packaging_cost,x.petty_expense,x.line_losses,x.other_factory_expenses,x.rent_cost,x.notes,recipe_id))
            c.execute('DELETE FROM recipe_items WHERE recipe_id=?',(recipe_id,)); c.execute('DELETE FROM recipe_extra_costs WHERE recipe_id=?',(recipe_id,))
            c.executemany('INSERT INTO recipe_items(recipe_id,product_id,qty_per_unit) VALUES(?,?,?)',[(recipe_id,i.product_id,i.qty_per_unit) for i in x.items])
            c.executemany('INSERT INTO recipe_extra_costs(recipe_id,name,amount_per_unit) VALUES(?,?,?)',[(recipe_id,e.name.strip(),e.amount_per_unit) for e in x.extra_costs if e.name.strip()])
            c.commit()
        except sqlite3.IntegrityError: raise HTTPException(409,'Recipe update conflicts with an existing recipe or invalid data')
    return {'ok':True,'id':recipe_id}

@app.get('/api/recipes/{recipe_id}/cost')
def recipe_cost(recipe_id:int, quantity:float=1):
    if quantity<=0: raise HTTPException(400,'Quantity must be greater than zero')
    r=q('SELECT * FROM recipes WHERE id=?',(recipe_id,),True)
    if not r: raise HTTPException(404,'Recipe not found')
    items=q('SELECT ri.product_id,ri.qty_per_unit,p.name product,p.unit FROM recipe_items ri JOIN products p ON p.id=ri.product_id WHERE ri.recipe_id=?',(recipe_id,))
    total=0
    for i in items:
        i['qty_required']=round(i['qty_per_unit']*quantity,6); i['unit_cost']=round(avg_cost(i['product_id']),4); i['amount']=round(i['qty_required']*i['unit_cost'],2); total+=i['amount']
    labor=round(r['labor_cost']*quantity,2); molding=round(r['molding_cost']*quantity,2)
    extras={k:round(float(r[k] or 0)*quantity,2) for k in ('electricity_cost','packaging_cost','petty_expense','line_losses','other_factory_expenses','rent_cost')}
    extra_items=q('SELECT name,amount_per_unit FROM recipe_extra_costs WHERE recipe_id=? ORDER BY id',(recipe_id,))
    extra_total=round(sum(float(e['amount_per_unit'] or 0)*quantity for e in extra_items),2)
    total=round(total+labor+molding+sum(extras.values())+extra_total,2)
    return {'recipe':r['name'],'quantity':quantity,'items':items,'material_cost':round(total-labor-molding-sum(extras.values())-extra_total,2),'labor_cost':labor,'molding_cost':molding,**extras,'extra_costs':[{'name':e['name'],'amount':round(e['amount_per_unit']*quantity,2)} for e in extra_items],'extra_cost_total':extra_total,'total_cost':total,'unit_cost':round(total/quantity,4)}

def _stock_state_excluding(product_id:int, excluded_ids:set[int]):
    rows=q('SELECT id,date,qty,unit_cost FROM stock_movements WHERE product_id=? ORDER BY date,id',(product_id,))
    qty=0.0; value=0.0
    for row in rows:
        if row['id'] in excluded_ids: continue
        delta=float(row['qty']); cost=float(row['unit_cost'] or 0)
        if delta>0: qty+=delta; value+=delta*cost
        elif delta<0:
            issue=-delta
            if qty>1e-9:
                avg=value/qty; value=max(0.0,value-min(issue,qty)*avg)
            qty+=delta
            if qty<=1e-9: qty=0.0; value=0.0
    return {'qty':round(qty,6),'value':round(value,2),'avg_cost':round(value/qty,6) if qty>1e-9 else 0.0}

@app.get('/api/productions/{production_id}')
def production_detail(production_id:int):
    row=q('SELECT * FROM productions WHERE id=?',(production_id,),True)
    if not row: raise HTTPException(404,'Production record not found')
    row['inputs']=q('SELECT product_id,qty,unit_cost FROM production_inputs WHERE production_id=? ORDER BY id',(production_id,))
    return row

@app.put('/api/productions/{production_id}')
def production_update(production_id:int,x:ProductionIn):
    old=q('SELECT * FROM productions WHERE id=?',(production_id,),True)
    if not old: raise HTTPException(404,'Production record not found')
    if not x.inputs: raise HTTPException(400,'At least one raw-material or preform input is required')
    try: date.fromisoformat(x.date)
    except ValueError: raise HTTPException(400,'Production date must be YYYY-MM-DD')
    ensure_period_open(old['date']); ensure_period_open(x.date)
    finished=q('SELECT * FROM products WHERE id=?',(x.finished_product_id,),True)
    if not finished or finished['stock_category'] not in ('preform','bottle'): raise HTTPException(400,'Production output must be a preform or bottle product')
    input_products=[]
    for item in x.inputs:
        pr=q('SELECT * FROM products WHERE id=?',(item.product_id,),True)
        if not pr or pr['stock_category'] not in ('raw','preform'): raise HTTPException(400,'Production inputs must be raw materials or preforms')
        input_products.append(pr)
    if finished['stock_category']=='preform' and any(p['stock_category']!='raw' for p in input_products):
        raise HTTPException(400,'Preform production must consume raw material such as resin/crush only.')
    if finished['stock_category']=='bottle' and not any(p['stock_category']=='preform' for p in input_products):
        raise HTTPException(400,'Bottle production must include at least one preform input; handles and caps are optional raw-material inputs.')
    old_ref=old['production_no'] or f'PROD-{production_id}'
    with conn() as c:
        move_rows=c.execute("SELECT id,product_id,date FROM stock_movements WHERE date=? AND reference=? AND lower(movement_type) LIKE 'production-%' ORDER BY id",(old['date'],old_ref)).fetchall()
        old_input_count=c.execute('SELECT COUNT(*) n FROM production_inputs WHERE production_id=?',(production_id,)).fetchone()['n']
        if len(move_rows) != int(old_input_count)+1:
            raise HTTPException(409,'Cannot confidently identify the original production stock movements. Use a correcting stock adjustment instead.')
        move_ids={int(m['id']) for m in move_rows}
        impacted={int(old['finished_product_id']),int(x.finished_product_id)}
        impacted.update(int(r['product_id']) for r in c.execute('SELECT product_id FROM production_inputs WHERE production_id=?',(production_id,)).fetchall())
        impacted.update(int(i.product_id) for i in x.inputs)
        cutoff=min(old['date'],x.date)
        for pid in impacted:
            later=c.execute(f'SELECT 1 FROM stock_movements WHERE product_id=? AND date>? AND id NOT IN ({','.join('?' for _ in move_ids)}) LIMIT 1',(pid,cutoff,*sorted(move_ids))).fetchone()
            if later:
                raise HTTPException(409,'Later stock movements depend on this product valuation. To protect inventory valuation, post a correcting stock adjustment rather than editing this production.')
        # Validate input availability and compute weighted average costs with this production removed.
        grouped={}
        for item in x.inputs: grouped[int(item.product_id)]=grouped.get(int(item.product_id),0.0)+float(item.qty)
        states={pid:_stock_state_excluding(pid,move_ids) for pid in grouped}
        for pid,qty in grouped.items():
            if states[pid]['qty']+1e-9<qty: raise HTTPException(400,f'Insufficient stock for product {pid}: available {states[pid]["qty"]:g}, required {qty:g}.')
        normalized=[]; input_total=0.0
        for item in x.inputs:
            uc=states[int(item.product_id)]['avg_cost']
            if uc<=0 and item.unit_cost>0: uc=float(item.unit_cost)
            normalized.append((int(item.product_id),float(item.qty),uc))
            input_total+=float(item.qty)*uc
        total=round(input_total+float(x.labor_cost)+float(x.overhead_cost),2)
        if x.finished_qty<=0: raise HTTPException(400,'Finished quantity must be greater than zero')
        unit=round(total/float(x.finished_qty),8)
        placeholders=','.join('?' for _ in move_ids)
        c.execute(f'DELETE FROM stock_movements WHERE id IN ({placeholders})',tuple(sorted(move_ids)))
        c.execute("DELETE FROM journals WHERE source='production' AND source_id=?",(production_id,))
        c.execute('DELETE FROM production_inputs WHERE production_id=?',(production_id,))
        c.execute('UPDATE productions SET date=?,production_no=?,machine_id=?,finished_product_id=?,finished_qty=?,labor_cost=?,overhead_cost=?,waste_qty=?,total_cost=?,notes=? WHERE id=?',(x.date,x.production_no,x.machine_id,x.finished_product_id,x.finished_qty,x.labor_cost,x.overhead_cost,x.waste_qty,total,x.notes,production_id))
        ref=x.production_no or f'PROD-{production_id}'
        for pid,qty,uc in normalized:
            amount=round(qty*uc,2)
            c.execute('INSERT INTO production_inputs(production_id,product_id,qty,unit_cost,amount) VALUES(?,?,?,?,?)',(production_id,pid,qty,uc,amount))
            c.execute('INSERT INTO stock_movements(date,product_id,qty,unit_cost,movement_type,reference) VALUES(?,?,?,?,?,?)',(x.date,pid,-qty,uc,'production-consumption',ref))
        c.execute('INSERT INTO stock_movements(date,product_id,qty,unit_cost,movement_type,reference) VALUES(?,?,?,?,?,?)',(x.date,x.finished_product_id,x.finished_qty,unit, 'production-output',ref))
        fg_account=aid('1210'); extra=round(float(x.labor_cost)+float(x.overhead_cost),2)
        lines=[(fg_account,total,0)]; inventory_by_account={}
        for pid,qty,uc in normalized:
            cat=c.execute('SELECT stock_category FROM products WHERE id=?',(pid,)).fetchone()['stock_category']
            inv_account=aid('1200' if cat=='raw' else '1210')
            inventory_by_account[inv_account]=inventory_by_account.get(inv_account,0.0)+qty*uc
        for account,amount in inventory_by_account.items():
            if amount: lines.append((account,0,round(amount,2)))
        if extra: lines.append((aid('2100'),0,extra))
        _import_journal(c,x.date,ref,f'Production {ref}','production',production_id,lines)
        c.commit()
    return {'ok':True,'id':production_id,'total_cost':total,'unit_cost':round(unit,4)}

@app.post('/api/production/from-recipe/{recipe_id}')
def production_from_recipe(recipe_id:int, payload:dict):
    qty=float(payload.get('finished_qty',0)); d=payload.get('date',date.today().isoformat())
    if qty<=0: raise HTTPException(400,'Finished quantity must be greater than zero')
    r=q('SELECT * FROM recipes WHERE id=?',(recipe_id,),True)
    if not r: raise HTTPException(404,'Recipe not found')
    ingredients=q('SELECT product_id,qty_per_unit FROM recipe_items WHERE recipe_id=?',(recipe_id,))
    inputs=[]
    for i in ingredients:
        required=round(i['qty_per_unit']*qty,6)
        if stock_balance(i['product_id'])+1e-9<required: raise HTTPException(400,f'Insufficient raw material stock for product ID {i["product_id"]}; required {required:g}.')
        inputs.append({'product_id':i['product_id'],'qty':required,'unit_cost':avg_cost(i['product_id'])})
    # Recipe records store the entered recipe overhead categories as per-unit costs.
    # Apply all overheads when posting production, not just molding, so posted cost
    # matches the recipe estimate and includes the client's required categories.
    overhead_keys=('molding_cost','electricity_cost','packaging_cost','petty_expense','line_losses','other_factory_expenses','rent_cost')
    overhead_per_unit=sum(float(r.get(k) or 0) for k in overhead_keys)
    extra_rows=q('SELECT amount_per_unit FROM recipe_extra_costs WHERE recipe_id=?',(recipe_id,))
    overhead_per_unit+=sum(float(item.get('amount_per_unit') or 0) for item in extra_rows)
    result=production(ProductionIn(date=d,production_no=payload.get('production_no',''),machine_id=payload.get('machine_id'),finished_product_id=r['finished_product_id'],finished_qty=qty,inputs=inputs,labor_cost=float(r['labor_cost'] or 0)*qty,overhead_cost=overhead_per_unit*qty,waste_qty=float(payload.get('waste_qty',0)),notes=payload.get('notes','Recipe: '+r['name'])))
    return result

@app.get('/api/investors')
def investors_list():
    rows=q('SELECT * FROM investors ORDER BY name')
    for r in rows:
        r['investments']=q("SELECT COALESCE(SUM(amount),0) v FROM investor_transactions WHERE investor_id=? AND kind='investment'",(r['id'],),True)['v']
        r['drawings']=q("SELECT COALESCE(SUM(amount),0) v FROM investor_transactions WHERE investor_id=? AND kind='drawing'",(r['id'],),True)['v']
        r['monthly_shares']=q("SELECT COALESCE(SUM(amount),0) v FROM investor_transactions WHERE investor_id=? AND kind='monthly_share'",(r['id'],),True)['v']
        r['service_charges']=q("SELECT COALESCE(SUM(service_charge),0) v FROM investor_transactions WHERE investor_id=? AND kind='monthly_share'",(r['id'],),True)['v']
    return rows

@app.get('/api/investors/{investor_id}/transactions')
def investor_transactions(investor_id:int):
    inv=q('SELECT * FROM investors WHERE id=?',(investor_id,),True)
    if not inv: raise HTTPException(404,'Investor not found')
    txns=q('SELECT * FROM investor_transactions WHERE investor_id=? ORDER BY date,id',(investor_id,))
    rows=[]; balance=0.0
    for t in txns:
        gross=round(float(t['amount'] or 0)+float(t.get('service_charge') or 0),2) if t['kind']=='monthly_share' else float(t['amount'] or 0)
        credit=float(t['amount'] or 0) if t['kind'] in ('investment','monthly_share') else 0.0
        debit=float(t['amount'] or 0) if t['kind']=='drawing' else 0.0
        balance=round(balance+credit-debit,2)
        rows.append({'id':t['id'],'date':t['date'],'kind':t['kind'],'kg':t['kg'],'gross_amount':gross,'service_charge':float(t.get('service_charge') or 0),'amount':float(t['amount'] or 0),'credit':credit,'debit':debit,'balance':balance,'notes':t['notes']})
    return {'investor':inv['name'],'share_per_kg':inv['share_per_kg'],'rows':rows,'closing_balance':balance}
@app.post('/api/investors')
def investor_create(x:InvestorIn):
    if not x.name.strip(): raise HTTPException(400,'Investor name required')
    return {'id':q('INSERT INTO investors(name,share_per_kg,notes) VALUES(?,?,?)',(x.name.strip(),x.share_per_kg,x.notes),commit=True)}

@app.put('/api/investors/{investor_id}')
def investor_update(investor_id:int,x:InvestorIn):
    if not q('SELECT id FROM investors WHERE id=?',(investor_id,),True): raise HTTPException(404,'Investor not found')
    if not x.name.strip(): raise HTTPException(400,'Investor name is required')
    q('UPDATE investors SET name=?,share_per_kg=?,notes=? WHERE id=?',(x.name.strip(),x.share_per_kg,x.notes,investor_id),commit=True)
    return {'ok':True,'id':investor_id}

@app.delete('/api/investors/{investor_id}')
def investor_delete(investor_id:int):
    if not q('SELECT id FROM investors WHERE id=?',(investor_id,),True): raise HTTPException(404,'Investor not found')
    if q('SELECT 1 FROM investor_transactions WHERE investor_id=? LIMIT 1',(investor_id,),True): raise HTTPException(409,'This investor has transaction history. Keep the ledger and edit the investor details instead.')
    q('DELETE FROM investors WHERE id=?',(investor_id,),commit=True)
    return {'ok':True}
@app.post('/api/investors/{investor_id}/transactions')
def investor_txn(investor_id:int,x:OwnershipTxnIn):
    inv=q('SELECT * FROM investors WHERE id=?',(investor_id,),True)
    if not inv: raise HTTPException(404,'Investor not found')
    if x.kind not in ('investment','drawing','monthly_share'): raise HTTPException(400,'Invalid investor transaction type')
    gross=round(x.kg*inv['share_per_kg'],2) if x.kind=='monthly_share' else round(x.amount,2)
    service_charge=round(float(x.service_charge or 0),2) if x.kind=='monthly_share' else 0.0
    if x.kind=='monthly_share' and x.kg<=0: raise HTTPException(400,'Monthly share requires kilograms greater than zero')
    if x.kind!='monthly_share' and gross<=0: raise HTTPException(400,'Amount must be greater than zero')
    if service_charge>gross: raise HTTPException(400,'Service charges cannot exceed the calculated gross share.')
    amount=round(gross-service_charge,2) if x.kind=='monthly_share' else gross
    tid=q('INSERT INTO investor_transactions(investor_id,date,kind,amount,kg,service_charge,notes) VALUES(?,?,?,?,?,?,?)',(investor_id,x.date,x.kind,amount,x.kg,service_charge,x.notes),commit=True)
    return {'id':tid,'gross_share':gross,'service_charge':service_charge,'amount':amount}

@app.get('/api/partners')
def partners_list():
    rows=q('SELECT * FROM partners ORDER BY name')
    for r in rows:
        r['investments_total']=q("SELECT COALESCE(SUM(amount),0) v FROM partner_transactions WHERE partner_id=? AND kind='investment'",(r['id'],),True)['v']
        r['drawings']=q("SELECT COALESCE(SUM(amount),0) v FROM partner_transactions WHERE partner_id=? AND kind='drawing'",(r['id'],),True)['v']
        r['profit']=q("SELECT COALESCE(SUM(amount),0) v FROM partner_transactions WHERE partner_id=? AND kind='profit'",(r['id'],),True)['v']
        r['balance']=round(float(r['investment'] or 0)+float(r['investments_total'] or 0)+float(r['profit'] or 0)-float(r['drawings'] or 0),2)
    return rows
@app.post('/api/partners')
def partner_create(x:PartnerIn):
    if not x.name.strip(): raise HTTPException(400,'Partner name required')
    return {'id':q('INSERT INTO partners(name,share_percent,investment,notes,investment_date) VALUES(?,?,?,?,?)',(x.name.strip(),x.share_percent,x.investment,x.notes,x.date or date.today().isoformat()),commit=True)}

@app.put('/api/partners/{partner_id}')
def partner_update(partner_id:int,x:PartnerIn):
    old=q('SELECT * FROM partners WHERE id=?',(partner_id,),True)
    if not old: raise HTTPException(404,'Partner not found')
    if not x.name.strip(): raise HTTPException(400,'Partner name is required')
    if q('SELECT 1 FROM partner_transactions WHERE partner_id=? LIMIT 1',(partner_id,),True) and (abs(float(old['investment'])-float(x.investment))>0.005 or (x.date and x.date!=old.get('investment_date'))):
        raise HTTPException(409,'This partner has historical transactions. Use a dated investment or drawing entry to change the balance; only name/share/notes can be edited.')
    investment_date=x.date or old.get('investment_date') or date.today().isoformat()
    q('UPDATE partners SET name=?,share_percent=?,investment=?,notes=?,investment_date=? WHERE id=?',(x.name.strip(),x.share_percent,x.investment,x.notes,investment_date,partner_id),commit=True)
    return {'ok':True,'id':partner_id}

@app.delete('/api/partners/{partner_id}')
def partner_delete(partner_id:int):
    if not q('SELECT id FROM partners WHERE id=?',(partner_id,),True): raise HTTPException(404,'Partner not found')
    if q('SELECT 1 FROM partner_transactions WHERE partner_id=? LIMIT 1',(partner_id,),True): raise HTTPException(409,'This partner has dated transaction history. Keep the ledger and edit the partner details instead.')
    q('DELETE FROM partners WHERE id=?',(partner_id,),commit=True)
    return {'ok':True}
@app.post('/api/partners/{partner_id}/transactions')
def partner_txn(partner_id:int,x:PartnerTxnIn):
    p=q('SELECT * FROM partners WHERE id=?',(partner_id,),True)
    if not p: raise HTTPException(404,'Partner not found')
    if x.kind not in ('investment','drawing','profit'): raise HTTPException(400,'Invalid partner transaction type')
    tid=q('INSERT INTO partner_transactions(partner_id,date,kind,amount,notes) VALUES(?,?,?,?,?)',(partner_id,x.date,x.kind,round(x.amount,2),x.notes),commit=True)
    return {'id':tid,'amount':round(x.amount,2)}

@app.put('/api/partner-transactions/{transaction_id}')
def partner_txn_update(transaction_id:int,x:PartnerTxnIn):
    old=q('SELECT * FROM partner_transactions WHERE id=?',(transaction_id,),True)
    if not old: raise HTTPException(404,'Partner transaction not found')
    if x.kind not in ('investment','drawing','profit'): raise HTTPException(400,'Invalid partner transaction type')
    try: date.fromisoformat(x.date)
    except ValueError: raise HTTPException(400,'Date must be YYYY-MM-DD')
    q('UPDATE partner_transactions SET date=?,kind=?,amount=?,notes=? WHERE id=?',(x.date,x.kind,round(x.amount,2),x.notes,transaction_id),commit=True)
    return {'ok':True,'id':transaction_id}

@app.put('/api/investor-transactions/{transaction_id}')
def investor_txn_update(transaction_id:int,x:OwnershipTxnIn):
    old=q('SELECT * FROM investor_transactions WHERE id=?',(transaction_id,),True)
    if not old: raise HTTPException(404,'Investor transaction not found')
    try: date.fromisoformat(x.date)
    except ValueError: raise HTTPException(400,'Date must be YYYY-MM-DD')
    inv=q('SELECT * FROM investors WHERE id=?',(old['investor_id'],),True)
    if x.kind not in ('investment','drawing','monthly_share'): raise HTTPException(400,'Invalid investor transaction type')
    gross=round(float(x.kg)*float(inv['share_per_kg']),2) if x.kind=='monthly_share' else round(float(x.amount),2)
    service=round(float(x.service_charge or 0),2) if x.kind=='monthly_share' else 0.0
    if (x.kind=='monthly_share' and x.kg<=0) or gross<=0: raise HTTPException(400,'Investor transaction amount/kg must be greater than zero')
    if service>gross: raise HTTPException(400,'Service charges cannot exceed gross share')
    amount=round(gross-service,2) if x.kind=='monthly_share' else gross
    q('UPDATE investor_transactions SET date=?,kind=?,amount=?,kg=?,service_charge=?,notes=? WHERE id=?',(x.date,x.kind,amount,x.kg,service,x.notes,transaction_id),commit=True)
    return {'ok':True,'id':transaction_id,'gross_amount':gross,'service_charge':service,'amount':amount}

class PartnerProfitCalc(BaseModel): date:str; total_profit:float=Field(ge=0); notes:str=''
@app.post('/api/partners/{partner_id}/calculate-profit')
def partner_calculate_profit(partner_id:int,x:PartnerProfitCalc):
    p=q('SELECT * FROM partners WHERE id=?',(partner_id,),True)
    if not p: raise HTTPException(404,'Partner not found')
    try: date.fromisoformat(x.date)
    except ValueError: raise HTTPException(400,'Date must be YYYY-MM-DD')
    share=round(float(x.total_profit)*float(p['share_percent'])/100,2)
    tid=q('INSERT INTO partner_transactions(partner_id,date,kind,amount,notes) VALUES(?,?,?,?,?)',(partner_id,x.date,'profit',share,x.notes or f'Monthly profit share: {p["share_percent"]}% of {x.total_profit:.2f}'),commit=True) if share>0 else None
    return {'id':tid,'total_profit':round(x.total_profit,2),'share_percent':p['share_percent'],'partner_share':share}

@app.get('/api/partners/{partner_id}/transactions')
def partner_transactions(partner_id:int):
    p=q('SELECT * FROM partners WHERE id=?',(partner_id,),True)
    if not p: raise HTTPException(404,'Partner not found')
    rows=[]
    if float(p.get('investment') or 0)>0: rows.append({'id':None,'date':p.get('investment_date') or '', 'kind':'initial investment','reference':'INITIAL','credit':float(p['investment']),'debit':0.0,'notes':'Initial investment'})
    for r in q('SELECT * FROM partner_transactions WHERE partner_id=? ORDER BY date,id',(partner_id,)):
        credit=float(r['amount']) if r['kind'] in ('investment','profit') else 0.0
        debit=float(r['amount']) if r['kind']=='drawing' else 0.0
        rows.append({'id':r['id'],'date':r['date'],'kind':r['kind'],'reference':f'PARTNER-{r["id"]}','credit':credit,'debit':debit,'notes':r['notes']})
    rows.sort(key=lambda r:(r['date'],r['id'] or 0))
    bal=0.0
    for r in rows: bal=round(bal+float(r['credit'])-float(r['debit']),2); r['balance']=bal
    return {'partner':p['name'],'share_percent':p['share_percent'],'rows':rows,'closing_balance':bal}

@app.get('/api/assets')
def assets_list(): return q('SELECT * FROM assets ORDER BY acquisition_date DESC,id DESC')
@app.post('/api/assets')
def asset_create(x:AssetIn):
    if not x.name.strip() or not x.asset_type.strip(): raise HTTPException(400,'Asset name and type required')
    return {'id':q('INSERT INTO assets(name,asset_type,acquisition_date,value,notes) VALUES(?,?,?,?,?)',(x.name.strip(),x.asset_type.strip(),x.acquisition_date,x.value,x.notes),commit=True)}

@app.put('/api/assets/{asset_id}')
def asset_update(asset_id:int,x:AssetIn):
    if not q('SELECT id FROM assets WHERE id=?',(asset_id,),True): raise HTTPException(404,'Asset not found')
    if not x.name.strip() or not x.asset_type.strip() or x.value < 0: raise HTTPException(400,'Asset name, type and a non-negative value are required')
    try: date.fromisoformat(x.acquisition_date) if x.acquisition_date else None
    except ValueError: raise HTTPException(400,'Acquisition date must be YYYY-MM-DD')
    q('UPDATE assets SET name=?,asset_type=?,acquisition_date=?,value=?,notes=? WHERE id=?',(x.name.strip(),x.asset_type.strip(),x.acquisition_date,x.value,x.notes,asset_id),commit=True)
    return {'ok':True,'id':asset_id}

@app.delete('/api/assets/{asset_id}')
def asset_delete(asset_id:int):
    if not q('SELECT id FROM assets WHERE id=?',(asset_id,),True): raise HTTPException(404,'Asset not found')
    q('DELETE FROM assets WHERE id=?',(asset_id,),commit=True)
    return {'ok':True}

@app.delete('/api/machines/{machine_id}')
def machine_delete(machine_id:int):
    if not q('SELECT id FROM machines WHERE id=?',(machine_id,),True): raise HTTPException(404,'Machine not found')
    if q('SELECT 1 FROM productions WHERE machine_id=? LIMIT 1',(machine_id,),True): raise HTTPException(409,'This machine is referenced by production history. Keep it for audit accuracy or update the production records first.')
    q('DELETE FROM machines WHERE id=?',(machine_id,),commit=True)
    return {'ok':True}

@app.delete('/api/recipes/{recipe_id}')
def recipe_delete(recipe_id:int):
    row=q('SELECT id,name FROM recipes WHERE id=?',(recipe_id,),True)
    if not row: raise HTTPException(404,'Recipe not found')
    if q("SELECT 1 FROM productions WHERE notes LIKE ? LIMIT 1",(f'%Recipe: {row["name"]}%',),True):
        raise HTTPException(409,'This recipe has production history. Keep it for audit accuracy or create a new version instead.')
    with conn() as c:
        c.execute('DELETE FROM recipe_extra_costs WHERE recipe_id=?',(recipe_id,))
        c.execute('DELETE FROM recipe_items WHERE recipe_id=?',(recipe_id,))
        c.execute('DELETE FROM recipes WHERE id=?',(recipe_id,))
        c.commit()
    return {'ok':True}
@app.get('/api/valuation/stock')
def stock_valuation():
    rows=inventory()
    return {'total_value':round(sum(r['value'] for r in rows),2),'items':rows}
@app.get('/api/valuation/assets')
def asset_valuation():
    rows=assets_list()
    return {'total_value':round(sum(r['value'] for r in rows),2),'items':rows}

@app.get('/api/payroll')
def payroll_list(): return q('SELECT *,ROUND(base_salary+allowances-deductions,2) net_pay FROM payroll ORDER BY date DESC,id DESC')
@app.post('/api/payroll')
def payroll_create(x:PayrollIn):
    ensure_period_open(x.date)
    net=round(x.base_salary+x.allowances-x.deductions,2)
    if x.deductions>x.base_salary+x.allowances: raise HTTPException(400,'Deductions cannot exceed salary plus allowances')
    if x.paid>net: raise HTTPException(400,'Paid amount cannot exceed net salary')
    with conn() as c:
        pid=c.execute('INSERT INTO payroll(date,employee_name,role,base_salary,allowances,deductions,paid,notes) VALUES(?,?,?,?,?,?,?,?)',(x.date,x.employee_name.strip(),x.role,x.base_salary,x.allowances,x.deductions,x.paid,x.notes)).lastrowid;c.commit()
    # Add payroll expense and cash/payment liability journals.
    lines=[(aid('5110'),net,0)]
    if x.paid: lines.append((aid('1000'),0,x.paid))
    if net-x.paid: lines.append((aid('2150'),0,round(net-x.paid,2)))
    post_journal(x.date,f'PAY-{pid}',f'Payroll: {x.employee_name}','payroll',pid,lines)
    return {'id':pid,'net_pay':net,'outstanding':round(net-x.paid,2)}

@app.put('/api/payroll/{payroll_id}')
def payroll_update(payroll_id:int,x:PayrollIn):
    old=q('SELECT * FROM payroll WHERE id=?',(payroll_id,),True)
    if not old: raise HTTPException(404,'Payroll record not found')
    ensure_period_open(old['date']); ensure_period_open(x.date)
    net=round(x.base_salary+x.allowances-x.deductions,2)
    if not x.employee_name.strip() or x.deductions>x.base_salary+x.allowances or x.paid>net: raise HTTPException(400,'Invalid employee name, deductions, or paid amount')
    with conn() as c:
        c.execute("DELETE FROM journals WHERE source='payroll' AND source_id=?",(payroll_id,))
        c.execute('UPDATE payroll SET date=?,employee_name=?,role=?,base_salary=?,allowances=?,deductions=?,paid=?,notes=? WHERE id=?',(x.date,x.employee_name.strip(),x.role,x.base_salary,x.allowances,x.deductions,x.paid,x.notes,payroll_id))
        lines=[(aid('5110'),net,0)]
        if x.paid: lines.append((aid('1000'),0,x.paid))
        if net-x.paid: lines.append((aid('2150'),0,round(net-x.paid,2)))
        _import_journal(c,x.date,f'PAY-{payroll_id}',f'Payroll: {x.employee_name}','payroll',payroll_id,lines)
        c.commit()
    return {'ok':True,'id':payroll_id,'net_pay':net,'outstanding':round(net-x.paid,2)}

@app.get('/api/reports/production')
def production_report(start_date: str | None = None, end_date: str | None = None):
    _validate_dates(start_date,end_date); clauses=[]; args=[]
    if start_date: clauses.append('p.date>=?'); args.append(start_date)
    if end_date: clauses.append('p.date<=?'); args.append(end_date)
    where=(' WHERE '+' AND '.join(clauses)) if clauses else ''
    return q(f'SELECT p.id,p.date,p.production_no,m.name machine,pr.name product,p.finished_qty,p.waste_qty,p.labor_cost,p.overhead_cost,p.total_cost,ROUND(p.total_cost/NULLIF(p.finished_qty,0),4) unit_cost FROM productions p LEFT JOIN machines m ON m.id=p.machine_id JOIN products pr ON pr.id=p.finished_product_id{where} ORDER BY p.date DESC,p.id DESC',args)
@app.get('/api/reports/expenses')
def expenses_report(start_date: str | None = None, end_date: str | None = None):
    _validate_dates(start_date,end_date)
    eclauses=[]; pclauses=[]; eargs=[]; pargs=[]
    if start_date:
        eclauses.append('e.date>=?'); eargs.append(start_date)
        pclauses.append('p.date>=?'); pargs.append(start_date)
    if end_date:
        eclauses.append('e.date<=?'); eargs.append(end_date)
        pclauses.append('p.date<=?'); pargs.append(end_date)
    ew=(' WHERE '+' AND '.join(eclauses)) if eclauses else ''
    pw=(' WHERE '+' AND '.join(pclauses)) if pclauses else ''
    return q(f"SELECT e.id,'expense' entry_type,e.date,e.category,e.description,e.amount,e.notes FROM expenses e{ew} UNION ALL SELECT p.id,'payroll' entry_type,p.date,'Payroll' category,p.employee_name description,ROUND(p.base_salary+p.allowances-p.deductions,2) amount,p.notes FROM payroll p{pw} ORDER BY date DESC",eargs+pargs)
@app.get('/api/reports/ledger/all')
def full_ledger(start_date: str | None = None, end_date: str | None = None): return ledger(None,start_date,end_date)
@app.get('/api/reports/monthly-closing/{period_key}')
def monthly_close_check(period_key:str):
    if len(period_key)!=7 or period_key[4]!='-': raise HTTPException(400,'Use YYYY-MM')
    try: datetime.strptime(period_key,'%Y-%m')
    except ValueError: raise HTTPException(400,'Invalid month. Use YYYY-MM.')
    return close_check('monthly',period_key)
@app.get('/api/reports/yearly-closing/{period_key}')
def yearly_close_check(period_key:str):
    if len(period_key)!=4 or not period_key.isdigit(): raise HTTPException(400,'Use YYYY')
    try: datetime.strptime(period_key,'%Y')
    except ValueError: raise HTTPException(400,'Invalid year. Use YYYY.')
    return close_check('yearly',period_key)
def close_check(kind,key):
    if kind=='monthly': where='substr(date,1,7)=?'
    else: where='substr(date,1,4)=?'
    with conn() as c:
        journals=c.execute(f'SELECT id FROM journals WHERE {where}',(key,)).fetchall()
        imbalance=[]
        for j in journals:
            totals=c.execute('SELECT COALESCE(SUM(debit),0) d,COALESCE(SUM(credit),0) cr FROM journal_lines WHERE journal_id=?',(j['id'],)).fetchone()
            if abs(totals['d']-totals['cr'])>0.005: imbalance.append(j['id'])
        already=c.execute('SELECT * FROM period_closings WHERE period_type=? AND period_key=?',(kind,key)).fetchone()
    return {'period_type':kind,'period_key':key,'journal_count':len(journals),'unbalanced_journal_ids':imbalance,'balanced':not imbalance,'already_closed':bool(already)}
@app.post('/api/closing/{kind}/{period_key}')
def close_period(kind:str,period_key:str):
    if kind not in ('monthly','yearly'): raise HTTPException(400,'Closing type must be monthly or yearly')
    if kind=='monthly':
        if len(period_key)!=7 or period_key[4]!='-': raise HTTPException(400,'Use YYYY-MM')
        try: datetime.strptime(period_key,'%Y-%m')
        except ValueError: raise HTTPException(400,'Invalid month. Use YYYY-MM.')
    else:
        if len(period_key)!=4 or not period_key.isdigit(): raise HTTPException(400,'Use YYYY')
        try: datetime.strptime(period_key,'%Y')
        except ValueError: raise HTTPException(400,'Invalid year. Use YYYY.')
    check=close_check(kind,period_key)
    if not check['balanced']: raise HTTPException(400,'Cannot close period: one or more journals are unbalanced')
    if check['already_closed']: raise HTTPException(409,'This period has already been closed')
    q('INSERT INTO period_closings(period_type,period_key,closed_at,trial_balance_ok,notes) VALUES(?,?,?,?,?)',(kind,period_key,datetime.now().isoformat(timespec='seconds'),1,'Validated all journal entries are balanced.'),commit=True)
    return {'closed':True,**check}
@app.get('/api/closing')
def closings_list(): return q('SELECT * FROM period_closings ORDER BY period_key DESC')

# ---------- Client data import, expense categories and daily-stock PDF export ----------
def init_client_extensions():
    """Safe additive migrations; no business records are removed or overwritten."""
    with conn() as c:
        for table in ('sales', 'purchases'):
            cols={r['name'] for r in c.execute(f'PRAGMA table_info({table})').fetchall()}
            if 'initial_paid' not in cols:
                c.execute(f'ALTER TABLE {table} ADD COLUMN initial_paid REAL NOT NULL DEFAULT 0')
                c.execute(f'UPDATE {table} SET initial_paid=COALESCE(paid,0)')
        investor_cols={r['name'] for r in c.execute('PRAGMA table_info(investor_transactions)').fetchall()}
        if 'service_charge' not in investor_cols:
            c.execute('ALTER TABLE investor_transactions ADD COLUMN service_charge REAL NOT NULL DEFAULT 0')
        partner_cols={r['name'] for r in c.execute('PRAGMA table_info(partners)').fetchall()}
        if 'investment_date' not in partner_cols:
            c.execute("ALTER TABLE partners ADD COLUMN investment_date TEXT NOT NULL DEFAULT ''")
        c.executescript('''
        CREATE TABLE IF NOT EXISTS sale_adjustments(
          id INTEGER PRIMARY KEY, sale_id INTEGER NOT NULL, description TEXT NOT NULL,
          amount REAL NOT NULL, FOREIGN KEY(sale_id) REFERENCES sales(id) ON DELETE CASCADE);
        CREATE TABLE IF NOT EXISTS customer_cash_allocations(
          id INTEGER PRIMARY KEY, cash_txn_id INTEGER NOT NULL, customer_id INTEGER NOT NULL,
          sale_id INTEGER NOT NULL, amount REAL NOT NULL,
          FOREIGN KEY(cash_txn_id) REFERENCES cash_txns(id) ON DELETE CASCADE,
          FOREIGN KEY(customer_id) REFERENCES customers(id), FOREIGN KEY(sale_id) REFERENCES sales(id));
        CREATE TABLE IF NOT EXISTS supplier_payment_allocations(
          id INTEGER PRIMARY KEY, cash_txn_id INTEGER NOT NULL, supplier_id INTEGER NOT NULL,
          purchase_id INTEGER NOT NULL, amount REAL NOT NULL,
          FOREIGN KEY(cash_txn_id) REFERENCES cash_txns(id) ON DELETE CASCADE,
          FOREIGN KEY(supplier_id) REFERENCES suppliers(id), FOREIGN KEY(purchase_id) REFERENCES purchases(id));
        CREATE TABLE IF NOT EXISTS import_batches(
          id INTEGER PRIMARY KEY, token TEXT NOT NULL UNIQUE, filename TEXT NOT NULL,
          sha256 TEXT NOT NULL, import_type TEXT NOT NULL, status TEXT NOT NULL,
          payload_json TEXT NOT NULL, summary_json TEXT NOT NULL, warnings_json TEXT NOT NULL,
          created_at TEXT NOT NULL, committed_at TEXT, imported_count INTEGER NOT NULL DEFAULT 0,
          UNIQUE(sha256,import_type));
        CREATE TABLE IF NOT EXISTS expense_categories(
          id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, is_active INTEGER NOT NULL DEFAULT 1);
        ''')
        for cat in ('Electricity','Salaries','Fuel / Diesel','Repairs & Maintenance','Machine Expenses','Factory Expenses','Office Expenses','Transportation','Rent','Packaging','Petty Expenses','Other'):
            c.execute('INSERT OR IGNORE INTO expense_categories(name) VALUES(?)',(cat,))
        c.commit()

init_client_extensions()


def _norm_header(value):
    return re.sub(r'[^a-z0-9]+','',str(value or '').strip().lower())

def _number(value):
    if value is None or value == '': return None
    if isinstance(value,(int,float)): return float(value)
    t=str(value).strip().replace(',','').replace('PKR','').replace('Rs.','').replace('Rs','').strip()
    if not t or t in ('-','—','N/A'): return None
    neg=t.startswith('(') and t.endswith(')')
    if neg: t=t[1:-1]
    try:
        v=float(t); return -v if neg else v
    except ValueError: return None

def _text(value):
    return '' if value is None else str(value).strip()

def _date_iso(value,year_hint=None):
    if isinstance(value,datetime): return value.date().isoformat()
    if isinstance(value,date): return value.isoformat()
    raw=_text(value)
    if not raw: return ''
    # Handle the client's yearless dates such as `1-Aug` explicitly instead of
    # relying on datetime's implicit year 1900 (deprecated in newer Python).
    short_date=re.fullmatch(r'(\d{1,2})[-\s]([A-Za-z]{3})',raw)
    if short_date:
        year=int(year_hint or date.today().year)
        try: return datetime.strptime(f'{short_date.group(1)}-{short_date.group(2)}-{year}','%d-%b-%Y').date().isoformat()
        except ValueError: return ''
    for fmt in ('%Y-%m-%d','%d/%m/%Y','%m/%d/%Y','%d-%m-%Y','%d-%b-%Y','%d-%b-%y','%d %b %Y'):
        try: return datetime.strptime(raw,fmt).date().isoformat()
        except ValueError: pass
    try: return datetime.fromisoformat(raw).date().isoformat()
    except ValueError: return ''

def _kind_for_product(name):
    n=_norm_header(name)
    if 'preform' in n or 'prefrom' in n or n in ('14gmixblue','28gmixblue'): return 'finished','preform','pcs'
    if any(t in n for t in ('resin','crush','petflake','hdpe','ldpe','masterbatch','granule','shrinkwrap')):
        return 'raw','raw','kg' if any(t in n for t in ('resin','crush','petflake','hdpe','ldpe','masterbatch','granule')) else 'pcs'
    if any(t in n for t in ('cap','seal','handle')): return 'raw','raw','pcs'
    return 'finished','bottle','pcs'

def _detect_year(rows):
    for row in rows[:20]:
        for val in row:
            match=re.search(r'(?:19|20)\d{2}',str(val or ''))
            if match: return int(match.group(0))
    return date.today().year

def _read_xlsx_or_csv(content,filename):
    ext=Path(filename).suffix.lower()
    if ext=='.csv': return list(csv.reader(io.StringIO(content.decode('utf-8-sig', errors='replace')))), 'CSV'
    if ext=='.xls':
        try: import xlrd
        except ImportError: raise HTTPException(400,'This is an older .xls file. Save it as .xlsx or CSV, then import it again.')
        book=xlrd.open_workbook(file_contents=content); sheet=book.sheet_by_index(0)
        return [[sheet.cell_value(r,c) for c in range(sheet.ncols)] for r in range(sheet.nrows)],sheet.name
    try: wb=load_workbook(io.BytesIO(content),read_only=True,data_only=True)
    except Exception as exc: raise HTTPException(400,f'Cannot read workbook: {exc}. Please save as .xlsx and retry.')
    selected=[]; name=''
    for ws in wb.worksheets:
        rows=[list(r) for r in ws.iter_rows(values_only=True)]
        if len(rows)>len(selected): selected,name=rows,ws.title
        for row in rows[:25]:
            heads={_norm_header(x) for x in row if x is not None}
            if {'customer','date','description','unitprice','pieces','amount'}.issubset(heads): selected,name=rows,ws.title; break
        if selected and name==ws.title and any({'customer','date','description','unitprice','pieces','amount'}.issubset({_norm_header(x) for x in row if x is not None}) for row in rows[:25]): break
    wb.close(); return selected,name

def _header_map(header):
    aliases={
      'serial':('srno','serialno','serial','sno'),
      'customer':('customer','customername','buyer','client','party','partyname'),
      'supplier':('supplier','suppliername','vendor','vendorname','seller'),
      'date':('date','invoicedate','transactiondate','billdate','purchasedate','saledate'),
      'invoice_no':('invoiceno','invoicenumber','invoice','billno','billnumber','referenceno','voucher'),
      'description':('description','product','productname','item','itemname','stockitem','particulars'),
      'unit_price':('unitprice','rate','price','unitrate','saleprice','purchaserate'),
      'qty':('pieces','quantity','qty','units'),
      'unit_name':('unitname','unit','uom','unitofmeasure'),
      'kg':('inkgs','kg','kgs','weight','weightkg'),
      'amount':('amount','lineamount','netamount','value','totalvalue'),
      'total':('totalamount','invoicetotal','grandtotal','billamount'),
      'status':('status','paymentstatus','paidstatus','settlement'),
      'paid':('paid','paidnow','payment','amountpaid','received'),
      'kind':('kind','type','producttype'), 'category':('category','stockcategory','productcategory'),
      'opening_qty':('openingqty','openingquantity','stockqty','quantityonhand','currentqty'),
      'opening_cost':('openingcost','unitcost','costperunit','averagecost'), 'reorder_level':('reorderlevel','minimumstock'), 'sku':('sku','code','productcode'),
      'opening_date':('openingdate','balanceasof','asofdate','openingbalancedate'),
      'email':('email','emailaddress'), 'phone':('phone','mobile','contact'), 'address':('address','location'),
      'gst_rate':('gstrate','taxrate','gstpercent'), 'purchase_type':('purchasetype','saletype','registeredstatus'),
      'payment_account':('paymentaccount','paidfrom','account'), 'category_expense':('expensecategory','category'),
    }
    normalized=[_norm_header(x) for x in header]; out={}
    for key,opts in aliases.items():
        for ix,value in enumerate(normalized):
            if value in opts: out[key]=ix; break
    return out

def _cell(row,mapping,key,default=None):
    ix=mapping.get(key)
    return row[ix] if ix is not None and ix<len(row) else default

def _status_payment(statuses,total,warnings,customer,invoice_no):
    texts=[_text(x) for x in statuses if _text(x)]; merged=' '.join(texts).lower()
    for text in texts:
        if 'pend' in text.lower():
            numbers=re.findall(r'\d[\d,]*(?:\.\d+)?',text)
            pending=_number(numbers[0]) if numbers else float(total)
            pending=max(0,min(float(total),float(pending or 0)))
            return round(total-pending,2),round(pending,2),'PENDING'
    if any(x in merged for x in ('received','paid','completed','complete')): return round(total,2),0.0,'RECEIVED'
    if any(x in merged for x in ('pending','unpaid','due')): return 0.0,round(total,2),'PENDING'
    warnings.append(f'{customer} / {invoice_no}: payment status is blank or unclear; treated as outstanding until confirmed.')
    return 0.0,round(total,2),'UNKNOWN'

def _parse_sales_report(rows,filename):
    header_idx=None; mapping=None
    for i,row in enumerate(rows[:35]):
        m=_header_map(row)
        if all(k in m for k in ('customer','date','description','unit_price','qty','amount')):
            header_idx=i; mapping=m; break
    if header_idx is None: raise HTTPException(400,'Could not identify the sales report header. Expected Customer, Date, Description, Unit price/Rate, Pieces/Quantity and Amount columns.')
    year=_detect_year(rows[:header_idx+1]); invoices=[]; current=None; pending_desc=[]; warnings=[]
    def flush():
        nonlocal current
        if not current: return
        items=current['items']; adjustments=current['adjustments']
        current_total=round(sum(float(i['amount']) for i in items)+sum(float(a['amount']) for a in adjustments),2)
        prev=round(float(current.get('previous_balance') or 0),2); computed=round(prev+current_total,2)
        reported=current.get('reported_total')
        if reported is not None and abs(float(reported)-computed)>0.02:
            warnings.append(f"{current['customer']} / {current['invoice_no']}: printed total {reported:.2f} differs from extracted lines plus previous balance {computed:.2f}; review before confirming.")
        current.update(total=current_total,previous_balance=prev,report_total=computed)
        current['paid_report'],current['pending_report'],current['status_label']=_status_payment(current.pop('statuses',[]),computed,warnings,current['customer'],current['invoice_no'])
        if current_total<=0 and prev<=0: warnings.append(f"{current['customer']} / {current['invoice_no']}: empty invoice was skipped.")
        else: invoices.append(current)
        current=None
    for row in rows[header_idx+1:]:
        if not row or not any(v not in (None,'') for v in row): continue
        sr=_cell(row,mapping,'serial'); customer=_text(_cell(row,mapping,'customer')); iso=_date_iso(_cell(row,mapping,'date'),year); inv_src=_text(_cell(row,mapping,'invoice_no'))
        serial_num=_number(sr)
        identity_changed = bool(current and (customer.casefold() != current['customer'].casefold() or (iso and iso != current['date']) or (inv_src and inv_src != current.get('source_invoice_no', ''))))
        new_header = bool(customer and (serial_num is not None or (iso and (current is None or identity_changed))))
        if new_header:
            flush(); pending_desc=[]
            serial=int(serial_num) if serial_num is not None else len(invoices)+1
            invoice_date=iso or (date.today().isoformat() if False else '')
            invoice_no=inv_src or (f'HIST-{year:04d}-MISSING-{serial:03d}' if not iso else f'HIST-{iso[:7].replace("-","")}-{serial:03d}')
            current={'serial':serial,'customer':customer,'date':invoice_date,'invoice_no':invoice_no,'source_invoice_no':inv_src,'items':[],'adjustments':[],'previous_balance':0.0,'reported_total':_number(_cell(row,mapping,'total')),'statuses':[]}
            if not invoice_date: warnings.append(f'{customer} / {invoice_no}: source report has no invoice date; enter the date in the preview before importing.')
        if current is None: continue
        status=_cell(row,mapping,'status')
        if _text(status): current['statuses'].append(status)
        if current.get('reported_total') is None:
            current['reported_total']=_number(_cell(row,mapping,'total'))
        desc=_text(_cell(row,mapping,'description')); desc_lines=[a.strip() for a in desc.splitlines() if a.strip()] if desc else []
        qty=_number(_cell(row,mapping,'qty')); rate=_number(_cell(row,mapping,'unit_price')); amount=_number(_cell(row,mapping,'amount'))
        if len(desc_lines)>1: pending_desc.extend(desc_lines[1:]); desc=desc_lines[0]
        elif not desc_lines and qty and pending_desc: desc=pending_desc.pop(0)
        elif desc_lines: desc=desc_lines[0]
        if not desc: continue
        normalized=_norm_header(desc)
        if any(t in normalized for t in ('prevbalance','previousbalance','balancebroughtforward','openingbalance')):
            amt=amount if amount is not None else (rate*qty if rate and qty else 0)
            current['previous_balance']=round(float(current.get('previous_balance') or 0)+(amt or 0),2); continue
        if qty is None or qty<=0:
            if amount is None or amount<=0:
                warnings.append(f"{current['customer']} / {current['invoice_no']}: '{desc}' has no quantity or amount and was skipped."); continue
            current['adjustments'].append({'description':desc,'amount':round(float(amount),2)}); continue
        if rate is None or rate<=0:
            if amount is None or amount<=0:
                warnings.append(f"{current['customer']} / {current['invoice_no']}: '{desc}' has quantity but no rate/amount and was skipped."); continue
            rate=float(amount)/float(qty)
        if amount is None or amount<=0: amount=float(qty)*float(rate)
        kind,category,unit=_kind_for_product(desc)
        current['items'].append({'product':desc,'qty':round(float(qty),6),'rate':round(float(rate),6),'amount':round(float(amount),2),'kind':kind,'stock_category':category,'unit':unit,'kg':_number(_cell(row,mapping,'kg'))})
    flush()
    if not invoices: raise HTTPException(400,'No sales invoices could be extracted. Check the worksheet rows and column names.')
    return {'type':'sales','records':invoices,'warnings':warnings,'source':filename,'count':len(invoices),'report_total':round(sum(r['report_total'] for r in invoices),2),'line_count':sum(len(r['items'])+len(r['adjustments']) for r in invoices)}

def _parse_standard_rows(rows,import_type,filename):
    header_idx=None; mapping=None
    required={'customers':['customer'],'suppliers':['supplier'],'products':['description'],'expenses':['date','amount'],'purchases':['supplier','date','description','qty','unit_price'],'sales':['customer','date','description','qty','unit_price']}.get(import_type,[])
    for i,row in enumerate(rows[:35]):
        m=_header_map(row)
        # Standard template files use a generic 'name' column for master lists.
        header_norm=[_norm_header(v) for v in row]
        if import_type=='customers' and 'name' in header_norm and 'customer' not in m: m['customer']=header_norm.index('name')
        if import_type=='suppliers' and 'name' in header_norm and 'supplier' not in m: m['supplier']=header_norm.index('name')
        if import_type=='products' and 'name' in header_norm and 'description' not in m: m['description']=header_norm.index('name')
        if import_type=='products' and 'unit' in header_norm and 'unit_name' not in m: m['unit_name']=header_norm.index('unit')
        if import_type=='products' and 'sku' in header_norm and 'sku' not in m: m['sku']=header_norm.index('sku')
        if import_type in ('sales','purchases') and 'product' in header_norm and 'description' not in m: m['description']=header_norm.index('product')
        if import_type in ('sales','purchases') and 'quantity' in header_norm and 'qty' not in m: m['qty']=header_norm.index('quantity')
        if all(k in m for k in required): header_idx=i; mapping=m; break
    if header_idx is None: raise HTTPException(400,f'Could not recognize a {import_type} worksheet. Download the matching template from Data Import and use its column names.')
    records=[]; warnings=[]
    if import_type in ('customers','suppliers','products','expenses'):
        for n,row in enumerate(rows[header_idx+1:],header_idx+2):
            if not any(v not in (None,'') for v in row): continue
            name=_text(_cell(row,mapping,'customer' if import_type=='customers' else 'supplier' if import_type=='suppliers' else 'description'))
            if import_type in ('customers','suppliers','products') and not name: continue
            if import_type in ('customers','suppliers'):
                opendate=_date_iso(_cell(row,mapping,'opening_date') or _cell(row,mapping,'date'))
                records.append({'name':name,'phone':_text(_cell(row,mapping,'phone')),'email':_text(_cell(row,mapping,'email')),'address':_text(_cell(row,mapping,'address')),'opening_date':opendate,'opening_balance':_number(_cell(row,mapping,'amount')) or 0})
            elif import_type=='products':
                guessed=_kind_for_product(name); cat=_text(_cell(row,mapping,'category')).lower() or guessed[1]
                kind=_text(_cell(row,mapping,'kind')).lower() or ('raw' if cat=='raw' else 'finished')
                records.append({'name':name,'kind':kind,'stock_category':cat,'unit':_text(_cell(row,mapping,'unit_name')) or guessed[2],'opening_qty':_number(_cell(row,mapping,'opening_qty')) or 0,'opening_cost':_number(_cell(row,mapping,'opening_cost')) or 0,'reorder_level':_number(_cell(row,mapping,'reorder_level')) or 0,'sku':_text(_cell(row,mapping,'sku'))})
            else:
                d=_date_iso(_cell(row,mapping,'date')); amt=_number(_cell(row,mapping,'amount'))
                if not d or amt is None or amt<=0: warnings.append(f'Row {n}: invalid date/amount, skipped.'); continue
                records.append({'date':d,'category':_text(_cell(row,mapping,'category_expense')) or 'Other','description':_text(_cell(row,mapping,'description')),'amount':round(amt,2),'payment_account':_text(_cell(row,mapping,'payment_account')) or 'Cash'})
    else:
        grouped={}
        for n,row in enumerate(rows[header_idx+1:],header_idx+2):
            if not any(v not in (None,'') for v in row): continue
            partykey='customer' if import_type=='sales' else 'supplier'
            party=_text(_cell(row,mapping,partykey)); d=_date_iso(_cell(row,mapping,'date')); prod=_text(_cell(row,mapping,'description')); qty=_number(_cell(row,mapping,'qty')); rate=_number(_cell(row,mapping,'unit_price')); amount=_number(_cell(row,mapping,'amount')); invoice=_text(_cell(row,mapping,'invoice_no'))
            if not party or not d or not prod or qty is None or qty<=0 or (not rate and not amount): warnings.append(f'Row {n}: required party/date/product/quantity/rate missing; skipped.'); continue
            rate=float(amount)/qty if (rate is None or rate<=0) and amount else float(rate or 0)
            amount=float(qty)*rate if amount is None or amount<=0 else float(amount)
            key=(party.casefold(),d,invoice or f'NOINV:{party.casefold()}:{d}')
            if key not in grouped:
                typ=_text(_cell(row,mapping,'purchase_type')).lower()
                grouped[key]={'date':d,'invoice_no':invoice or f'HIST-{d[:7].replace("-","")}-{len(grouped)+1:04d}',partykey:party,'items':[],'status':_text(_cell(row,mapping,'status')),'paid_raw':_number(_cell(row,mapping,'paid')),'purchase_type':'registered' if typ=='registered' else 'unregistered','gst_rate':_number(_cell(row,mapping,'gst_rate')) or 0}
            kind,category,unit=_kind_for_product(prod)
            grouped[key]['items'].append({'product':prod,'qty':round(qty,6),'rate':round(rate,6),'amount':round(amount,2),'kind':kind,'stock_category':category,'unit':unit,'kg':_number(_cell(row,mapping,'kg'))})
        for r in grouped.values():
            total=round(sum(it['amount'] for it in r['items']),2)
            if import_type=='sales':
                paid=r.pop('paid_raw',None)
                if paid is None:
                    paid,pending,status=_status_payment([r.get('status','')],total,warnings,r['customer'],r['invoice_no'])
                paid=max(0,min(total,float(paid or 0)))
                r.update({'type':'sales','total':total,'previous_balance':0.0,'report_total':total,'paid_report':round(paid,2),'pending_report':round(total-paid,2),'status_label':r.get('status') or 'IMPORTED','source_invoice_no':r['invoice_no'],'adjustments':[]})
            else:
                paid=min(total,max(0,float(r.pop('paid_raw',0) or 0)))
                r.update({'type':'purchase','total':total,'paid':round(paid,2)})
            records.append(r)
    if not records: raise HTTPException(400,f'No valid {import_type} rows could be extracted.')
    return {'type':import_type,'records':records,'warnings':warnings,'source':filename,'count':len(records),'line_count':sum(len(r.get('items',[])) for r in records)}

def _parse_pdf_sales(content,filename):
    rows=[]; year_hint=None
    try:
        with pdfplumber.open(io.BytesIO(content)) as pdf:
            for page in pdf.pages:
                text=page.extract_text() or ''
                y=re.search(r'(?:FOR\s+.*?\s*,?\s*)((?:19|20)\d{2})',text,re.I)
                if y: year_hint=int(y.group(1))
                for table_data in (page.extract_tables() or []): rows.extend([list(row or []) for row in table_data])
    except Exception as exc: raise HTTPException(400,f'Could not extract PDF table: {exc}')
    if not rows: raise HTTPException(400,'No extractable table was found. Scanned-image PDFs require OCR and are not currently supported.')
    if year_hint: rows.insert(0,[f'REPORT YEAR {year_hint}'])
    return _parse_sales_report(rows,filename)

@app.get('/api/import/templates/{import_type}')
def import_template(import_type:str):
    columns={
      'sales':['date','invoice_no','customer','product','quantity','unit_price','amount','paid','status'],
      'purchases':['date','invoice_no','supplier','product','quantity','unit_price','amount','paid','status','purchase_type','gst_rate'],
      'customers':['name','phone','email','address','opening_date','amount'], 'suppliers':['name','phone','email','address','opening_date','amount'],
      'products':['name','kind','category','unit','opening_qty','opening_cost','reorder_level','sku'],
      'expenses':['date','category','description','amount','payment_account']}
    if import_type not in columns: raise HTTPException(404,'Unknown import template')
    examples={
      'sales':['2026-08-01','INV-1001','Example Customer','500ML BOTTLE','1000','26.50','26500','26500','RECEIVED'],
      'purchases':['2026-08-01','PUR-1001','Example Supplier','PET Resin','100','200','20000','10000','PARTIAL','unregistered','0'],
      'customers':['Example Customer','','','','2026-01-01','0'],'suppliers':['Example Supplier','','','','2026-01-01','0'],
      'products':['PET Resin','raw','raw','kg','0','0','0','RESIN-001'],
      'expenses':['2026-08-01','Electricity','Factory electricity','15000','Bank']}
    out=io.StringIO(); writer=csv.writer(out); writer.writerow(columns[import_type]); writer.writerow(examples[import_type])
    return StreamingResponse(io.BytesIO(out.getvalue().encode('utf-8-sig')),media_type='text/csv',headers={'Content-Disposition':f'attachment; filename="plastic_bottle_erp_{import_type}_template.csv"'})

@app.post('/api/import/preview')
async def import_preview(file:UploadFile=File(...),import_type:str=Form('auto')):
    filename=file.filename or 'upload'; ext=Path(filename).suffix.lower()
    if ext not in ('.xlsx','.xls','.csv','.pdf'): raise HTTPException(400,'Supported formats are .xlsx, .xls, .csv, and text-based .pdf.')
    content=await file.read()
    if not content: raise HTTPException(400,'The selected file is empty.')
    if len(content)>25*1024*1024: raise HTTPException(413,'File size must be 25 MB or less.')
    sha=hashlib.sha256(content).hexdigest()
    already=q("SELECT id FROM import_batches WHERE sha256=? AND status='imported'",(sha,),True)
    if already: raise HTTPException(409,f'This exact file was already imported (batch {already["id"]}). It was blocked to prevent duplicate transactions.')
    if ext=='.pdf':
        if import_type not in ('auto','sales'): raise HTTPException(400,'PDF imports are supported for sales reports only. Use the supplied CSV/Excel templates for other data types.')
        data=_parse_pdf_sales(content,filename); selected='sales'
    else:
        rows,sheet=_read_xlsx_or_csv(content,filename)
        selected=import_type
        if selected=='auto':
            # Try the client-format sales report first; otherwise direct to a standard import template.
            selected='sales'
        if selected=='sales':
            try: data=_parse_sales_report(rows,filename)
            except HTTPException: data=_parse_standard_rows(rows,'sales',filename)
        elif selected in ('purchases','customers','suppliers','products','expenses'): data=_parse_standard_rows(rows,selected,filename)
        else: raise HTTPException(400,'Choose Sales, Purchases, Customers, Suppliers, Stocks/Products, or Expenses.')
        data['sheet']=sheet
    duplicate=[]
    if selected in ('sales','purchases'):
        seen_in_file=set()
        for rec in data['records']:
            invoice=_text(rec.get('invoice_no'))
            if not invoice: continue
            if invoice in seen_in_file or q(f'SELECT id FROM {selected} WHERE invoice_no=?',(invoice,),True): duplicate.append(invoice)
            seen_in_file.add(invoice)
    token=uuid.uuid4().hex
    with conn() as c:
        c.execute("DELETE FROM import_batches WHERE sha256=? AND import_type=? AND status='preview'",(sha,selected))
        c.execute('INSERT INTO import_batches(token,filename,sha256,import_type,status,payload_json,summary_json,warnings_json,created_at) VALUES(?,?,?,?,?,?,?,?,?)',(token,filename,sha,selected,'preview',json.dumps(data,ensure_ascii=False,default=str),json.dumps({'count':data['count'],'line_count':data.get('line_count',0)}),json.dumps(data.get('warnings',[])),datetime.now().isoformat(timespec='seconds')))
        c.commit()
    page_size=100
    return {'token':token,'filename':filename,'import_type':selected,'sheet':data.get('sheet'),'count':data['count'],'line_count':data.get('line_count',0),'warnings':data.get('warnings',[]),'records':data['records'][:page_size],'offset':0,'page_size':page_size,'pages':max(1,(len(data['records'])+page_size-1)//page_size),'truncated':len(data['records'])>page_size,'duplicates':duplicate,'total_reported':data.get('report_total')}

@app.get('/api/import/preview/{token}')
def import_preview_page(token:str, offset:int=Query(default=0,ge=0), limit:int=Query(default=100,ge=1,le=200)):
    batch=q('SELECT * FROM import_batches WHERE token=?',(token,),True)
    if not batch: raise HTTPException(404,'Import preview not found. Upload and preview the file again.')
    if batch['status']!='preview': raise HTTPException(409,'This import preview has already been completed.')
    data=json.loads(batch['payload_json']); records=data.get('records',[])
    if offset>=len(records) and records: raise HTTPException(416,'Preview page is outside the available records.')
    duplicate=[]
    if batch['import_type'] in ('sales','purchases'):
        table=batch['import_type']; seen=set()
        for rec in records:
            inv=_text(rec.get('invoice_no'))
            if not inv: continue
            if inv in seen or q(f'SELECT id FROM {table} WHERE invoice_no=?',(inv,),True): duplicate.append(inv)
            seen.add(inv)
    return {'token':token,'filename':batch['filename'],'import_type':batch['import_type'],'sheet':data.get('sheet'),'count':len(records),'line_count':data.get('line_count',0),'warnings':data.get('warnings',[]),'records':records[offset:offset+limit],'offset':offset,'page_size':limit,'pages':max(1,(len(records)+limit-1)//limit),'truncated':len(records)>limit,'duplicates':sorted(set(duplicate)),'total_reported':data.get('report_total')}

class ImportCommitIn(BaseModel): token:str; corrections:dict[int,dict[str,object]]=Field(default_factory=dict)

def _import_journal(c,d,ref,memo,source,source_id,lines):
    deb=round(sum(float(i[1]) for i in lines),2); cred=round(sum(float(i[2]) for i in lines),2)
    if abs(deb-cred)>0.01: raise HTTPException(500,f'Import journal is unbalanced for {ref}: debit {deb:.2f}, credit {cred:.2f}. No records were committed.')
    jid=c.execute('INSERT INTO journals(date,reference,memo,source,source_id) VALUES(?,?,?,?,?)',(d,ref,memo,source,source_id)).lastrowid
    for account,dv,cv in lines: c.execute('INSERT INTO journal_lines(journal_id,account_id,debit,credit) VALUES(?,?,?,?)',(jid,account,round(dv,2),round(cv,2)))

def _import_customer(c,name,created):
    row=c.execute('SELECT id FROM customers WHERE lower(trim(name))=lower(trim(?))',(name,)).fetchone()
    if row: return row['id']
    cid=c.execute('INSERT INTO customers(name,phone,email,address,opening_balance) VALUES(?,?,?,?,0)',(name,'','','')).lastrowid; created.add(name); return cid

def _import_supplier(c,name,created):
    row=c.execute('SELECT id FROM suppliers WHERE lower(trim(name))=lower(trim(?))',(name,)).fetchone()
    if row: return row['id']
    sid=c.execute('INSERT INTO suppliers(name,phone,email,address,opening_balance) VALUES(?,?,?,?,0)',(name,'','','')).lastrowid; created.add(name); return sid

def _import_product(c,item,created):
    name=' '.join(_text(item.get('product') or item.get('name')).split())
    if not name: raise HTTPException(400,'A historical invoice line is missing product description.')
    for existing in c.execute('SELECT id,name FROM products').fetchall():
        if ' '.join(str(existing['name']).split()).casefold()==name.casefold(): return existing['id']
    guessed=_kind_for_product(name); cat=item.get('stock_category') or guessed[1]; kind='raw' if cat=='raw' else 'finished'; unit=item.get('unit') or guessed[2]
    if cat not in ('raw','preform','bottle'): kind,cat,unit=guessed
    pid=c.execute('INSERT INTO products(name,sku,kind,stock_category,unit,opening_qty,opening_cost,reorder_level) VALUES(?,NULL,?,?,?,0,0,0)',(name,kind,cat,unit)).lastrowid
    created.add(name); return pid

@app.post('/api/import/commit')
def import_commit(payload:ImportCommitIn):
    batch=q('SELECT * FROM import_batches WHERE token=?',(payload.token,),True)
    if not batch: raise HTTPException(404,'Import preview not found. Upload the file and preview it again.')
    if batch['status']=='imported': raise HTTPException(409,'This preview has already been imported.')
    data=json.loads(batch['payload_json']); typ=batch['import_type']; records=data.get('records',[]); warnings=list(data.get('warnings',[]))
    for raw_index, correction in (payload.corrections or {}).items():
        try: index=int(raw_index)
        except (TypeError,ValueError): continue
        if not 0 <= index < len(records): continue
        rec=records[index]
        if correction.get('date'):
            try: rec['date']=date.fromisoformat(str(correction['date'])).isoformat()
            except ValueError: raise HTTPException(400,f'Invalid corrected date for row {index+1}. Use YYYY-MM-DD.')
        paid_key='paid_report' if typ=='sales' else 'paid'
        if paid_key in correction and typ in ('sales','purchases'):
            val=_number(correction.get(paid_key))
            if val is None or val < 0: raise HTTPException(400,f'Invalid payment amount for row {index+1}.')
            report_total=float(rec.get('report_total') or rec.get('total') or 0)
            if val > report_total+0.005: raise HTTPException(400,f'Paid amount for row {index+1} exceeds the report total.')
            if typ=='sales':
                rec['paid_report']=round(val,2); rec['pending_report']=round(report_total-val,2); rec['status_label']='MANUALLY CONFIRMED'
            else: rec['paid']=round(val,2)
    if not records: raise HTTPException(400,'There are no valid rows to import.')
    if typ in ('sales','purchases'):
        for rec in records:
            if rec.get('invoice_no') and q(f'SELECT id FROM {typ} WHERE invoice_no=?',(rec['invoice_no'],),True): raise HTTPException(409,f'Invoice {rec["invoice_no"]} already exists; duplicate import was blocked.')
            if not rec.get('date'):
                raise HTTPException(400,f'Invoice {rec.get("invoice_no")} is missing a valid date.')
            ensure_period_open(rec['date'])
    created_customers=set(); created_suppliers=set(); created_products=set(); imported=0; line_count=0
    if typ=='sales':
        cash=aid('1000'); arid=aid('1100'); revenue=aid('4000'); opening_equity=aid('3100')
        with conn() as c:
            for rec in records:
                customer_id=_import_customer(c,rec['customer'],created_customers)
                previous=round(float(rec.get('previous_balance') or 0),2); total=round(float(rec.get('total') or 0),2); paid_report=round(float(rec.get('paid_report') or 0),2)
                prev_paid=min(previous,paid_report); current_paid=min(total,max(0,paid_report-prev_paid)); prev_sale_id=None
                if previous>0:
                    opening_date=(date.fromisoformat(rec['date'])-__import__('datetime').timedelta(days=1)).isoformat()
                    opening_ref='OB-'+rec['invoice_no']
                    prev_sale_id=c.execute('INSERT INTO sales(date,invoice_no,customer_id,total,paid,initial_paid,notes,sale_type,gst_rate,gst_amount) VALUES(?,?,?,?,?,0,?,?,0,0)',(opening_date,opening_ref,customer_id,previous,prev_paid,'Imported opening balance from '+batch['filename'],'unregistered')).lastrowid
                    c.execute('INSERT INTO sale_adjustments(sale_id,description,amount) VALUES(?,?,?)',(prev_sale_id,'Previous balance brought forward',previous))
                    _import_journal(c,opening_date,opening_ref,'Historical customer opening balance','historical-opening-balance',prev_sale_id,[(arid,previous-prev_paid,0),(cash,prev_paid,0),(opening_equity,0,previous)])
                if total<=0:
                    imported+=1; continue
                sid=c.execute('INSERT INTO sales(date,invoice_no,customer_id,total,paid,initial_paid,notes,sale_type,gst_rate,gst_amount) VALUES(?,?,?,?,?,0,?,?,0,0)',(rec['date'],rec['invoice_no'],customer_id,total,current_paid,'Imported historical sales report: '+batch['filename'],'unregistered')).lastrowid
                calculated=0.0
                for item in rec.get('items',[]):
                    pid=_import_product(c,item,created_products); qty=float(item['qty']); rate=float(item['rate']); amount=round(float(item.get('amount') if item.get('amount') is not None else qty*rate),2)
                    c.execute('INSERT INTO sale_items(sale_id,product_id,qty,rate,amount,kg) VALUES(?,?,?,?,?,?)',(sid,pid,qty,rate,amount,float(item.get('kg') or 0))); calculated+=amount; line_count+=1
                for adj in rec.get('adjustments',[]):
                    amt=round(float(adj.get('amount') or 0),2)
                    if amt:
                        c.execute('INSERT INTO sale_adjustments(sale_id,description,amount) VALUES(?,?,?)',(sid,adj['description'],amt)); calculated+=amt
                calculated=round(calculated,2)
                if abs(calculated-total)>0.02: raise HTTPException(400,f'Invoice {rec["invoice_no"]} does not reconcile: lines {calculated:.2f} vs invoice {total:.2f}. No records were imported.')
                _import_journal(c,rec['date'],rec['invoice_no'],'Imported historical sale','historical-sale',sid,[(arid,total-current_paid,0),(cash,current_paid,0),(revenue,0,total)])
                receipt_amount=round(prev_paid+current_paid,2)
                if receipt_amount>0:
                    cash_id=c.execute('INSERT INTO cash_txns(date,account_id,direction,category,description,amount,reference) VALUES(?,?,?,?,?,?,?)',(rec['date'],cash,'receipt','Historical import','Receipt amount inferred from client report status',receipt_amount,'IMPORT-'+rec['invoice_no'])).lastrowid
                    if prev_sale_id and prev_paid>0: c.execute('INSERT INTO customer_cash_allocations(cash_txn_id,customer_id,sale_id,amount) VALUES(?,?,?,?)',(cash_id,customer_id,prev_sale_id,prev_paid))
                    if current_paid>0: c.execute('INSERT INTO customer_cash_allocations(cash_txn_id,customer_id,sale_id,amount) VALUES(?,?,?,?)',(cash_id,customer_id,sid,current_paid))
                imported+=1
            summary={'import_type':'sales','invoices_imported':imported,'line_items_imported':line_count,'customers_created':len(created_customers),'products_created':len(created_products),'report_gross_total':round(sum(float(r.get('report_total') or r.get('total') or 0) for r in records),2),'current_sales_total':round(sum(float(r.get('total') or 0) for r in records),2),'opening_balances':round(sum(float(r.get('previous_balance') or 0) for r in records),2),'payments_inferred':round(sum(float(r.get('paid_report') or 0) for r in records),2),'warnings':warnings}
            c.execute("UPDATE import_batches SET status='imported',committed_at=?,imported_count=?,summary_json=? WHERE id=?",(datetime.now().isoformat(timespec='seconds'),imported,json.dumps(summary),batch['id']))
            c.commit()
        return {'ok':True,'summary':summary}
    if typ in ('customers','suppliers','products'):
        skipped=0
        if typ=='customers': open_ar_account=aid('1100'); opening_equity_account=aid('3100')
        elif typ=='suppliers': open_ap_account=aid('2000'); opening_equity_account=aid('3100')
        with conn() as c:
            for row_index,r in enumerate(records,1):
                name=_text(r.get('name'))
                if not name: skipped+=1; continue
                opening=round(float(r.get('opening_balance') or 0),2) if typ in ('customers','suppliers') else 0.0
                if opening < 0:
                    raise HTTPException(400,f'{name}: negative opening balances require a credit/debit adjustment workflow. Correct this value before importing.')
                if typ=='customers':
                    exists=c.execute('SELECT id FROM customers WHERE lower(trim(name))=lower(trim(?))',(name,)).fetchone()
                    if exists: skipped+=1; continue
                    cid=c.execute('INSERT INTO customers(name,phone,email,address,opening_balance) VALUES(?,?,?,?,0)',(name,r.get('phone',''),r.get('email',''),r.get('address',''))).lastrowid
                    if opening>0:
                        opendate=_date_iso(r.get('opening_date')) or date.today().isoformat()
                        if not r.get('opening_date'): warnings.append(f'{name}: no opening date supplied; opening receivable dated {opendate}.')
                        ref=f'IMP-OPEN-AR-{batch["token"][:8]}-{row_index:04d}'
                        sid=c.execute('INSERT INTO sales(date,invoice_no,customer_id,total,paid,initial_paid,notes,sale_type,gst_rate,gst_amount) VALUES(?,?,?,?,0,0,?,?,0,0)',(opendate,ref,cid,opening,'Imported opening customer balance','unregistered')).lastrowid
                        c.execute('INSERT INTO sale_adjustments(sale_id,description,amount) VALUES(?,?,?)',(sid,'Imported opening receivable balance',opening))
                        _import_journal(c,opendate,ref,'Imported opening customer balance','import-opening-customer',sid,[(open_ar_account,opening,0),(opening_equity_account,0,opening)])
                    created_customers.add(name)
                elif typ=='suppliers':
                    exists=c.execute('SELECT id FROM suppliers WHERE lower(trim(name))=lower(trim(?))',(name,)).fetchone()
                    if exists: skipped+=1; continue
                    sid=c.execute('INSERT INTO suppliers(name,phone,email,address,opening_balance) VALUES(?,?,?,?,0)',(name,r.get('phone',''),r.get('email',''),r.get('address',''))).lastrowid
                    if opening>0:
                        opendate=_date_iso(r.get('opening_date')) or date.today().isoformat()
                        if not r.get('opening_date'): warnings.append(f'{name}: no opening date supplied; opening payable dated {opendate}.')
                        ref=f'IMP-OPEN-AP-{batch["token"][:8]}-{row_index:04d}'
                        pid=c.execute('INSERT INTO purchases(date,invoice_no,supplier_id,total,paid,initial_paid,notes,purchase_type,gst_rate,gst_amount) VALUES(?,?,?,?,0,0,?,?,0,0)',(opendate,ref,sid,opening,'Imported opening supplier balance','unregistered')).lastrowid
                        _import_journal(c,opendate,ref,'Imported opening supplier balance','import-opening-supplier',pid,[(opening_equity_account,opening,0),(open_ap_account,0,opening)])
                    created_suppliers.add(name)
                else:
                    if c.execute('SELECT id FROM products WHERE lower(trim(name))=lower(trim(?))',(name,)).fetchone(): skipped+=1; continue
                    cat=r.get('stock_category') or _kind_for_product(name)[1]; kind='raw' if cat=='raw' else 'finished'
                    if cat not in ('raw','preform','bottle'): cat=_kind_for_product(name)[1]; kind='raw' if cat=='raw' else 'finished'
                    qty=float(r.get('opening_qty') or 0); cost=float(r.get('opening_cost') or 0)
                    pid=c.execute('INSERT INTO products(name,sku,kind,stock_category,unit,opening_qty,opening_cost,reorder_level) VALUES(?,?,?,?,?,?,?,?)',(name,r.get('sku') or None,kind,cat,r.get('unit') or 'pcs',qty,cost,float(r.get('reorder_level') or 0))).lastrowid
                    if qty:
                        c.execute('INSERT INTO stock_movements(date,product_id,qty,unit_cost,movement_type,reference) VALUES(?,?,?,?,?,?)',(date.today().isoformat(),pid,qty,cost,'opening-import','IMPORT-'+batch['token'][:8]))
                        value=round(qty*cost,2)
                        if value: _import_journal(c,date.today().isoformat(),f'OPEN-IMPORT-{pid}','Imported opening stock','stock-opening-import',pid,[(aid('1200' if cat=='raw' else '1210'),value,0),(aid('3100'),0,value)])
                    created_products.add(name)
            summary={'import_type':typ,'records_imported':len(created_customers)+len(created_suppliers)+len(created_products),'customers_created':len(created_customers),'suppliers_created':len(created_suppliers),'products_created':len(created_products),'existing_or_invalid_skipped':skipped,'warnings':warnings}
            c.execute("UPDATE import_batches SET status='imported',committed_at=?,imported_count=?,summary_json=? WHERE id=?",(datetime.now().isoformat(timespec='seconds'),summary['records_imported'],json.dumps(summary),batch['id']))
            c.commit()
        return {'ok':True,'summary':summary}
    if typ=='purchases':
        with conn() as c:
            for rec in records:
                supplier_id=_import_supplier(c,rec['supplier'],created_suppliers); items=rec.get('items') or []
                if not items: continue
                base=round(sum(float(i['amount']) for i in items),2); purchase_type=rec.get('purchase_type') or 'unregistered'; gst_rate=float(rec.get('gst_rate') or 0) if purchase_type=='registered' else 0.0; gst=round(base*gst_rate/100,2); total=round(base+gst,2); paid=min(total,max(0,float(rec.get('paid') or 0)))
                pid=c.execute('INSERT INTO purchases(date,invoice_no,supplier_id,total,paid,initial_paid,notes,purchase_type,gst_rate,gst_amount) VALUES(?,?,?,?,?,?,?,?,?,?)',(rec['date'],rec['invoice_no'],supplier_id,total,paid,paid,'Imported historical purchase: '+batch['filename'],purchase_type,gst_rate,gst)).lastrowid
                inventory_accounts=defaultdict(float)
                for item in items:
                    product_id=_import_product(c,item,created_products); qty=float(item['qty']); rate=float(item['rate']); amount=round(float(item['amount']),2)
                    c.execute('INSERT INTO purchase_items(purchase_id,product_id,qty,rate,amount) VALUES(?,?,?,?,?)',(pid,product_id,qty,rate,amount))
                    c.execute('INSERT INTO stock_movements(date,product_id,qty,unit_cost,movement_type,reference) VALUES(?,?,?,?,?,?)',(rec['date'],product_id,qty,rate,'purchase-import',rec['invoice_no']))
                    cat=c.execute('SELECT stock_category FROM products WHERE id=?',(product_id,)).fetchone()['stock_category']; inventory_accounts[aid('1200' if cat=='raw' else '1210')]+=amount; line_count+=1
                lines=[(acc,val,0) for acc,val in inventory_accounts.items()]
                if gst: lines.append((aid('1250'),gst,0))
                if total-paid: lines.append((aid('2000'),0,total-paid))
                if paid: lines.append((aid('1000'),0,paid))
                _import_journal(c,rec['date'],rec['invoice_no'],'Imported historical purchase','historical-purchase',pid,lines); imported+=1
            summary={'import_type':'purchases','invoices_imported':imported,'line_items_imported':line_count,'suppliers_created':len(created_suppliers),'products_created':len(created_products),'warnings':warnings}
            c.execute("UPDATE import_batches SET status='imported',committed_at=?,imported_count=?,summary_json=? WHERE id=?",(datetime.now().isoformat(timespec='seconds'),imported,json.dumps(summary),batch['id'])); c.commit()
        return {'ok':True,'summary':summary}
    if typ=='expenses':
        prepared=[]
        for r in records:
            d=_date_iso(r.get('date')); amount=_number(r.get('amount'))
            if not d or amount is None or amount<=0: raise HTTPException(400,'Expense import contains an invalid date or non-positive amount. Correct the source file and preview again.')
            ensure_period_open(d)
            category=_text(r.get('category')) or 'Other'
            debit=expense_account_for(category)
            account_name='Bank' if _text(r.get('payment_account')).lower()=='bank' else 'Cash'
            prepared.append((d,category,_text(r.get('description')),round(amount,2),aid('1010' if account_name=='Bank' else '1000'),debit,account_name))
        with conn() as c:
            for d,category,description,amount,credit,debit,account_name in prepared:
                eid=c.execute('INSERT INTO expenses(date,category,description,amount,payment_account_id,notes) VALUES(?,?,?,?,?,?)',(d,category,description,amount,credit,'Imported historical expense: '+batch['filename'])).lastrowid
                _import_journal(c,d,f'IMP-EXP-{eid}',description or category,'expense',eid,[(debit,amount,0),(credit,0,amount)])
                imported+=1
            summary={'import_type':'expenses','records_imported':imported,'warnings':warnings}
            c.execute("UPDATE import_batches SET status='imported',committed_at=?,imported_count=?,summary_json=? WHERE id=?",(datetime.now().isoformat(timespec='seconds'),imported,json.dumps(summary),batch['id']))
            c.commit()
        return {'ok':True,'summary':summary}
    raise HTTPException(400,'Unsupported import type')

@app.get('/api/import/batches')
def import_batches():
    rows=q('SELECT id,filename,import_type,status,created_at,committed_at,imported_count,summary_json FROM import_batches ORDER BY id DESC LIMIT 50')
    for r in rows:
        try: r['summary']=json.loads(r.pop('summary_json') or '{}')
        except Exception: r['summary']={}
    return rows

@app.get('/api/expense-categories')
def expense_categories(): return q('SELECT id,name FROM expense_categories WHERE is_active=1 ORDER BY name')

@app.post('/api/expense-categories')
def expense_category_add(payload:dict):
    name=_text(payload.get('name'))
    if not name: raise HTTPException(400,'Expense category name is required.')
    try: cid=q('INSERT INTO expense_categories(name) VALUES(?)',(name,),commit=True)
    except sqlite3.IntegrityError: raise HTTPException(409,'This expense category already exists.')
    expense_account_for(name)
    return {'id':cid,'name':name}

@app.get('/api/reports/daily-stock.pdf')
def daily_stock_pdf(report_date:str=Query(default_factory=lambda:date.today().isoformat())):
    try: date.fromisoformat(report_date)
    except ValueError: raise HTTPException(400,'report_date must be YYYY-MM-DD')
    data=daily_stock_report(report_date)
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import landscape,A4
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.platypus import SimpleDocTemplate,Table,TableStyle,Paragraph,Spacer
    except ImportError: raise HTTPException(500,'PDF reporting dependency is missing. Re-run install_windows.bat.')
    output=io.BytesIO(); doc=SimpleDocTemplate(output,pagesize=landscape(A4),title=f'Daily Stock Report {report_date}')
    styles=getSampleStyleSheet(); story=[Paragraph('Plastic Bottle Manufacturing ERP — Daily Stock Report',styles['Title']),Paragraph(f'Date: {report_date}',styles['Normal']),Spacer(1,10)]
    rows=[['Product','Category','Unit','Sold','Produced','Purchased','Consumed','Manual out','Closing qty','Closing value (PKR)']]
    for r in data['rows']:
        rows.append([r.get('product',''),r.get('category',''),r.get('unit',''),f"{float(r.get('sold_qty') or 0):,.3f}",f"{float(r.get('produced') or 0):,.3f}",f"{float(r.get('purchased') or 0):,.3f}",f"{float(r.get('production_consumed') or 0):,.3f}",f"{float(r.get('manual_stock_out') or 0):,.3f}",'' if r.get('closing_quantity') is None else f"{float(r['closing_quantity']):,.3f}",'' if r.get('closing_value') is None else f"{float(r['closing_value']):,.2f}"])
    if len(rows)==1: rows.append(['No movement','','','','','','','',''])
    tbl=Table(rows,repeatRows=1,colWidths=[120,58,32,45,49,49,53,53,53,78])
    tbl.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#1d3557')),('TEXTCOLOR',(0,0),(-1,0),colors.white),('GRID',(0,0),(-1,-1),0.4,colors.grey),('FONTSIZE',(0,0),(-1,-1),7),('FONTNAME',(0,0),(-1,0),'Helvetica-Bold'),('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,colors.HexColor('#f3f6fb')]),('VALIGN',(0,0),(-1,-1),'MIDDLE')]))
    story.append(tbl); doc.build(story); output.seek(0)
    return StreamingResponse(output,media_type='application/pdf',headers={'Content-Disposition':f'attachment; filename="daily-stock-{report_date}.pdf"'})

# ---------- Guarded transaction correction/deletion ----------
# Posted records are never silently removed if receipts, returns, or later stock
# movements depend on them. In those cases the user must use an adjustment/return.
@app.delete('/api/transactions/{kind}/{record_id}')
def delete_transaction(kind:str,record_id:int):
    kind=kind.strip().lower()
    allowed={'sales','purchases','productions','expenses','cash','payroll','stock-adjustments','investor-transactions','partner-transactions'}
    if kind not in allowed: raise HTTPException(404,'Unsupported transaction type')
    if kind=='sales':
        row=q('SELECT * FROM sales WHERE id=?',(record_id,),True)
        if not row: raise HTTPException(404,'Sales invoice not found')
        if row['return_of'] is not None or q('SELECT 1 FROM sales WHERE return_of=? LIMIT 1',(record_id,),True):
            raise HTTPException(409,'This invoice is linked to a sales return. Correct it with a return/reversal rather than deleting the original.')
        if q('SELECT 1 FROM customer_cash_allocations WHERE sale_id=? LIMIT 1',(record_id,),True):
            raise HTTPException(409,'This invoice has receipt/payment allocation history. Reverse or correct the receipt first; the ledger is protected.')
        if float(row['paid'] or 0)>float(row.get('initial_paid') or 0)+0.005:
            raise HTTPException(409,'This invoice has subsequent receipts. Reverse those receipts before deleting the invoice.')
        ensure_period_open(row['date'])
        with conn() as c:
            c.execute("DELETE FROM journals WHERE source IN ('sale','historical-sale','historical-opening-balance','opening-balance','import-opening-customer') AND source_id=?",(record_id,))
            c.execute('DELETE FROM sale_adjustments WHERE sale_id=?',(record_id,))
            c.execute('DELETE FROM sale_items WHERE sale_id=?',(record_id,))
            c.execute('DELETE FROM sales WHERE id=?',(record_id,)); c.commit()
        return {'ok':True,'deleted':kind,'id':record_id}
    if kind=='purchases':
        row=q('SELECT * FROM purchases WHERE id=?',(record_id,),True)
        if not row: raise HTTPException(404,'Purchase invoice not found')
        if 'opening' in str(row.get('notes') or '').lower(): raise HTTPException(409,'Opening payable transactions are part of customer/supplier opening balances and should be corrected through an opening-balance adjustment.')
        if q('SELECT 1 FROM supplier_payment_allocations WHERE purchase_id=? LIMIT 1',(record_id,),True):
            raise HTTPException(409,'This purchase has supplier-payment allocation history. Reverse the payment before deleting the purchase.')
        ensure_period_open(row['date'])
        ref=_text(row.get('invoice_no')) or f'PUR-{record_id}'
        with conn() as c:
            items=c.execute('SELECT product_id FROM purchase_items WHERE purchase_id=?',(record_id,)).fetchall()
            ids=[m['id'] for m in c.execute("SELECT id,product_id,date FROM stock_movements WHERE date=? AND reference=? AND lower(movement_type) LIKE '%purchase%'",(row['date'],ref)).fetchall()]
            if not ids and items: raise HTTPException(409,'The linked purchase stock movements could not be identified safely; do not delete this purchase from the review build.')
            if ids:
                placeholders=','.join('?'*len(ids))
                own=c.execute(f'SELECT id,product_id,date FROM stock_movements WHERE id IN ({placeholders})',ids).fetchall()
                for m in own:
                    later=c.execute(f"SELECT 1 FROM stock_movements WHERE product_id=? AND (date>? OR (date=? AND id>?)) AND id NOT IN ({placeholders}) LIMIT 1",(m['product_id'],m['date'],m['date'],m['id'],*ids)).fetchone()
                    if later: raise HTTPException(409,'Later stock movements use this purchase stock valuation. Keep the record and use a correction adjustment instead.')
                c.execute(f'DELETE FROM stock_movements WHERE id IN ({placeholders})',ids)
            c.execute("DELETE FROM journals WHERE source IN ('purchase','historical-purchase') AND source_id=?",(record_id,))
            c.execute('DELETE FROM purchase_items WHERE purchase_id=?',(record_id,))
            c.execute('DELETE FROM purchases WHERE id=?',(record_id,)); c.commit()
        return {'ok':True,'deleted':kind,'id':record_id}
    if kind=='productions':
        row=q('SELECT * FROM productions WHERE id=?',(record_id,),True)
        if not row: raise HTTPException(404,'Production record not found')
        ensure_period_open(row['date']); ref=_text(row.get('production_no')) or f'PROD-{record_id}'
        with conn() as c:
            moves=c.execute("SELECT id,product_id,date FROM stock_movements WHERE date=? AND reference=? AND lower(movement_type) LIKE 'production-%'",(row['date'],ref)).fetchall()
            ids=[m['id'] for m in moves]
            if not ids: raise HTTPException(409,'Linked stock movements could not be identified safely; the production record was not deleted.')
            placeholders=','.join('?'*len(ids))
            for m in moves:
                later=c.execute(f'SELECT 1 FROM stock_movements WHERE product_id=? AND (date>? OR (date=? AND id>?)) AND id NOT IN ({placeholders}) LIMIT 1',(m['product_id'],m['date'],m['date'],m['id'],*ids)).fetchone()
                if later: raise HTTPException(409,'Later production, purchase, or stock movements depend on this valuation. Use a correction entry instead of deleting.')
            c.execute(f'DELETE FROM stock_movements WHERE id IN ({placeholders})',ids)
            c.execute("DELETE FROM journals WHERE source='production' AND source_id=?",(record_id,))
            c.execute('DELETE FROM production_inputs WHERE production_id=?',(record_id,))
            c.execute('DELETE FROM productions WHERE id=?',(record_id,)); c.commit()
        return {'ok':True,'deleted':kind,'id':record_id}
    if kind=='stock-adjustments':
        row=q('SELECT * FROM stock_adjustments WHERE id=?',(record_id,),True)
        if not row: raise HTTPException(404,'Stock adjustment not found')
        ensure_period_open(row['date']); ref=f'STOCK-{record_id}'
        with conn() as c:
            moves=c.execute('SELECT id,product_id,date FROM stock_movements WHERE reference=? AND movement_type LIKE ?', (ref,'manual-stock-%')).fetchall()
            if not moves: raise HTTPException(409,'Linked stock movement could not be found; adjustment was not deleted.')
            ids=[m['id'] for m in moves]; placeholders=','.join('?'*len(ids))
            for m in moves:
                later=c.execute(f'SELECT 1 FROM stock_movements WHERE product_id=? AND (date>? OR (date=? AND id>?)) AND id NOT IN ({placeholders}) LIMIT 1',(m['product_id'],m['date'],m['date'],m['id'],*ids)).fetchone()
                if later: raise HTTPException(409,'Later stock activity depends on this valuation. Post a correcting stock adjustment instead.')
            c.execute(f'DELETE FROM stock_movements WHERE id IN ({placeholders})',ids)
            c.execute("DELETE FROM journals WHERE source='stock-adjustment' AND source_id=?",(record_id,))
            c.execute('DELETE FROM stock_adjustments WHERE id=?',(record_id,)); c.commit()
        return {'ok':True,'deleted':kind,'id':record_id}
    if kind=='cash':
        row=q('SELECT * FROM cash_txns WHERE id=?',(record_id,),True)
        if not row: raise HTTPException(404,'Cash/bank transaction not found')
        if str(row.get('category') or '').lower()=='historical import': raise HTTPException(409,'This receipt was imported as part of a historical sales invoice. Correct it through the invoice import/reconciliation workflow.')
        ensure_period_open(row['date'])
        with conn() as c:
            ca=c.execute('SELECT sale_id,amount FROM customer_cash_allocations WHERE cash_txn_id=?',(record_id,)).fetchall()
            for a in ca:
                c.execute('UPDATE sales SET paid=MAX(COALESCE(initial_paid,0),paid-?) WHERE id=?',(a['amount'],a['sale_id']))
            pa=c.execute('SELECT purchase_id,amount FROM supplier_payment_allocations WHERE cash_txn_id=?',(record_id,)).fetchall()
            for a in pa:
                c.execute('UPDATE purchases SET paid=MAX(COALESCE(initial_paid,0),paid-?) WHERE id=?',(a['amount'],a['purchase_id']))
            c.execute('DELETE FROM customer_cash_allocations WHERE cash_txn_id=?',(record_id,))
            c.execute('DELETE FROM supplier_payment_allocations WHERE cash_txn_id=?',(record_id,))
            c.execute("DELETE FROM journals WHERE source='cash' AND source_id=?",(record_id,))
            c.execute('DELETE FROM cash_txns WHERE id=?',(record_id,)); c.commit()
        return {'ok':True,'deleted':kind,'id':record_id,'balances_reversed':True}
    if kind=='expenses':
        row=q('SELECT * FROM expenses WHERE id=?',(record_id,),True)
        if not row: raise HTTPException(404,'Expense not found')
        ensure_period_open(row['date'])
        with conn() as c:
            c.execute("DELETE FROM journals WHERE source='expense' AND source_id=?",(record_id,))
            c.execute('DELETE FROM expenses WHERE id=?',(record_id,)); c.commit()
        return {'ok':True,'deleted':kind,'id':record_id}
    if kind=='payroll':
        row=q('SELECT * FROM payroll WHERE id=?',(record_id,),True)
        if not row: raise HTTPException(404,'Payroll record not found')
        ensure_period_open(row['date'])
        with conn() as c:
            c.execute("DELETE FROM journals WHERE source='payroll' AND source_id=?",(record_id,))
            c.execute('DELETE FROM payroll WHERE id=?',(record_id,)); c.commit()
        return {'ok':True,'deleted':kind,'id':record_id}
    if kind=='investor-transactions':
        if not q('SELECT id FROM investor_transactions WHERE id=?',(record_id,),True): raise HTTPException(404,'Investor transaction not found')
        q('DELETE FROM investor_transactions WHERE id=?',(record_id,),commit=True)
        return {'ok':True,'deleted':kind,'id':record_id}
    if kind=='partner-transactions':
        if not q('SELECT id FROM partner_transactions WHERE id=?',(record_id,),True): raise HTTPException(404,'Partner transaction not found')
        q('DELETE FROM partner_transactions WHERE id=?',(record_id,),commit=True)
        return {'ok':True,'deleted':kind,'id':record_id}
