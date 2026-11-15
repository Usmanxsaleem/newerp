"""Recipes saved by v4.0 (materials + one production quantity) convert to the v4.1 manual sheets with the same cost."""
import os
import sqlite3
import sys
import tempfile

from conftest import ok


def test_old_recipes_convert(monkeypatch):
    tmp = tempfile.mkdtemp(prefix='newerp_mig_')
    db = os.path.join(tmp, 'newerp.db')
    con = sqlite3.connect(db)
    con.executescript('''
      CREATE TABLE products(id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, category TEXT NOT NULL, unit TEXT NOT NULL DEFAULT 'pcs',
        weight_grams REAL NOT NULL DEFAULT 0, valuation_rate REAL NOT NULL DEFAULT 0, sale_rate REAL NOT NULL DEFAULT 0, reorder_level REAL NOT NULL DEFAULT 0,
        opening_qty REAL NOT NULL DEFAULT 0, opening_date TEXT NOT NULL DEFAULT '2000-01-01', notes TEXT NOT NULL DEFAULT '', active INTEGER NOT NULL DEFAULT 1,
        batch_id INTEGER, created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')));
      CREATE TABLE recipes(id INTEGER PRIMARY KEY, name TEXT NOT NULL, product_id INTEGER, production_qty REAL NOT NULL DEFAULT 1, selling_price REAL NOT NULL DEFAULT 0, notes TEXT NOT NULL DEFAULT '', updated_at TEXT);
      CREATE TABLE recipe_materials(id INTEGER PRIMARY KEY, recipe_id INTEGER NOT NULL, product_id INTEGER, name TEXT NOT NULL DEFAULT '', qty_per_unit REAL NOT NULL DEFAULT 0, rate REAL NOT NULL DEFAULT 0, sort INTEGER NOT NULL DEFAULT 0);
      CREATE TABLE recipe_overheads(id INTEGER PRIMARY KEY, recipe_id INTEGER NOT NULL, name TEXT NOT NULL, total_amount REAL NOT NULL DEFAULT 0, sort INTEGER NOT NULL DEFAULT 0);
      INSERT INTO products(id,name,category) VALUES(1,'1500ML Bottle','bottle'),(2,'28G Preform','preform');
      INSERT INTO recipes(id,name,product_id,production_qty) VALUES(1,'Old bottle recipe',1,100000);
      INSERT INTO recipe_materials(recipe_id,product_id,qty_per_unit,rate) VALUES(1,2,1,12);
      INSERT INTO recipe_overheads(recipe_id,name,total_amount,sort) VALUES(1,'Electricity',300000,0),(1,'Rent',100000,1);
    ''')
    con.commit()
    con.close()
    os.environ['ERP_DATA_DIR'] = tmp
    for m in [m for m in list(sys.modules) if m.startswith('backend')]:
        del sys.modules[m]
    from fastapi.testclient import TestClient
    from backend.app import app
    with TestClient(app) as c:
        r = ok(c.get('/api/recipes'))[0]
        assert r['cost_type'] == 'blowing'
        assert [i['name'] for i in r['items']] == ['Electricity', 'Rent', '28G Preform']
        assert all(i['production'] == 100000 for i in r['items'])
        assert r['total_per_unit'] == 3 + 1 + 12  # same cost per unit as before
