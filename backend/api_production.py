"""Production (preform & bottle), manual stock in/out, daily stock report, recipe costing."""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter
from pydantic import BaseModel

from . import books
from .api_masters import assert_not_negative
from .common import audit, bad, exists, iso_date, r2, r6, require_open, text
from .db import one, ro, rows, scalar, tx

router = APIRouter(prefix='/api')


class InputIn(BaseModel):
    product_id: int
    qty: float


class ProductionIn(BaseModel):
    date: str
    production_type: str
    product_id: int
    qty: float
    waste_qty: float = 0
    machine_id: int | None = None
    shift: str = ''
    notes: str = ''
    inputs: list[InputIn] = []


def _production_values(c, x: ProductionIn):
    d = iso_date(x.date, 'Production date')
    if x.production_type not in ('preform', 'bottle'):
        bad('Choose Preform production or Bottle production.')
    out = one(c, 'SELECT * FROM products WHERE id=?', (x.product_id,))
    if not out:
        bad('Choose the product being manufactured.')
    if out['category'] != x.production_type:
        bad(f'"{out["name"]}" is a {books.CATEGORY_LABEL[out["category"]]} item. Choose a {x.production_type} item for {x.production_type} production.')
    if r6(x.qty) <= 0:
        bad('Enter the total quantity manufactured.')
    if x.waste_qty < 0:
        bad('Waste cannot be negative.')
    if x.machine_id and not one(c, 'SELECT id FROM machines WHERE id=?', (x.machine_id,)):
        bad('Machine not found.')
    merged: dict[int, float] = {}
    for n, i in enumerate(x.inputs, 1):
        if r6(i.qty) <= 0:
            continue
        p = one(c, 'SELECT * FROM products WHERE id=?', (i.product_id,))
        if not p:
            bad(f'Material line {n}: choose an item.')
        if p['id'] == out['id']:
            bad('An item cannot be used to make itself.')
        if x.production_type == 'preform' and p['category'] != 'raw':
            bad(f'Preform production uses raw material (resin / crush / colour). "{p["name"]}" is not a raw material.')
        if x.production_type == 'bottle' and p['category'] == 'bottle':
            bad(f'Bottle production uses preforms, handles, caps and other raw material — not "{p["name"]}".')
        merged[p['id']] = r6(merged.get(p['id'], 0) + i.qty)
    if not merged:
        bad('Enter the material used (quantity taken out of stock).')
    if x.production_type == 'bottle' and not any(scalar(c, 'SELECT category FROM products WHERE id=?', (pid,), '') == 'preform' for pid in merged):
        bad('Bottle production must use at least one preform.')
    return d, out, merged


def _production_dict(c, pid):
    p = one(c, 'SELECT pr.*, po.name product, po.unit, po.weight_grams, m.name machine FROM productions pr JOIN products po ON po.id=pr.product_id LEFT JOIN machines m ON m.id=pr.machine_id WHERE pr.id=?', (pid,))
    if not p:
        bad('Production entry not found.', 404)
    p['inputs'] = rows(c, 'SELECT i.product_id, i.qty, p.name product, p.unit, p.category FROM production_inputs i JOIN products p ON p.id=i.product_id WHERE i.production_id=? ORDER BY i.id', (pid,))
    return p


@router.get('/productions')
def productions_list(start: str = '', end: str = '', production_type: str = '', product_id: int | None = None):
    with ro() as c:
        sql = '''SELECT pr.*, po.name product, po.unit, m.name machine,
                 (SELECT GROUP_CONCAT(p.name || ' ' || printf('%g', i.qty) || ' ' || p.unit, ', ') FROM production_inputs i JOIN products p ON p.id=i.product_id WHERE i.production_id=pr.id) inputs_text,
                 (SELECT COALESCE(SUM(i.qty),0) FROM production_inputs i JOIN products p ON p.id=i.product_id WHERE i.production_id=pr.id AND p.unit='kg') input_kg
                 FROM productions pr JOIN products po ON po.id=pr.product_id LEFT JOIN machines m ON m.id=pr.machine_id WHERE 1=1'''
        args = []
        if start:
            sql += ' AND pr.date>=?'
            args.append(start)
        if end:
            sql += ' AND pr.date<=?'
            args.append(end)
        if production_type:
            sql += ' AND pr.production_type=?'
            args.append(production_type)
        if product_id:
            sql += ' AND pr.product_id=?'
            args.append(product_id)
        return rows(c, sql + ' ORDER BY pr.date DESC, pr.id DESC', args)


@router.get('/productions/{pid}')
def production_get(pid: int):
    with ro() as c:
        return _production_dict(c, pid)


def _write_inputs(c, pid, merged):
    c.execute('DELETE FROM production_inputs WHERE production_id=?', (pid,))
    for product_id, qty in merged.items():
        c.execute('INSERT INTO production_inputs(production_id,product_id,qty) VALUES(?,?,?)', (pid, product_id, qty))


@router.post('/productions')
def production_create(x: ProductionIn):
    with tx() as c:
        d, out, merged = _production_values(c, x)
        require_open(c, d)
        pid = c.execute('INSERT INTO productions(date,production_type,product_id,qty,waste_qty,machine_id,shift,notes) VALUES(?,?,?,?,?,?,?,?)',
                        (d, x.production_type, out['id'], r6(x.qty), r6(x.waste_qty), x.machine_id, text(x.shift), x.notes)).lastrowid
        _write_inputs(c, pid, merged)
        assert_not_negative(c, list(merged), 'This production')
        audit(c, 'create', 'production', pid, f"{out['name']} {x.qty:g}", x.model_dump())
        return _production_dict(c, pid)


@router.put('/productions/{pid}')
def production_update(pid: int, x: ProductionIn):
    with tx() as c:
        old = _production_dict(c, pid)
        require_open(c, old['date'])
        d, out, merged = _production_values(c, x)
        require_open(c, d)
        c.execute('UPDATE productions SET date=?,production_type=?,product_id=?,qty=?,waste_qty=?,machine_id=?,shift=?,notes=? WHERE id=?',
                  (d, x.production_type, out['id'], r6(x.qty), r6(x.waste_qty), x.machine_id, text(x.shift), x.notes, pid))
        _write_inputs(c, pid, merged)
        assert_not_negative(c, list(merged) + [i['product_id'] for i in old['inputs']] + [old['product_id']], 'This change')
        audit(c, 'update', 'production', pid, f"{old['product']} {old['qty']:g} → {out['name']} {x.qty:g}", {'before': old, 'after': x.model_dump()})
        return _production_dict(c, pid)


@router.delete('/productions/{pid}')
def production_delete(pid: int):
    with tx() as c:
        old = _production_dict(c, pid)
        require_open(c, old['date'])
        c.execute('DELETE FROM productions WHERE id=?', (pid,))
        assert_not_negative(c, [old['product_id']], 'Deleting this production')
        audit(c, 'delete', 'production', pid, f"{old['product']} {old['qty']:g}", old)
    return {'ok': True}


# ---------------------------------------------------------------- manual stock in / out
class AdjustmentIn(BaseModel):
    date: str
    product_id: int
    direction: str
    qty: float
    reason: str = ''
    reference: str = ''
    customer_id: int | None = None
    notes: str = ''


def _adj_values(c, x: AdjustmentIn):
    d = iso_date(x.date)
    p = one(c, 'SELECT * FROM products WHERE id=?', (x.product_id,))
    if not p:
        bad('Choose a stock item.')
    if x.direction not in ('in', 'out'):
        bad('Choose Stock In or Stock Out.')
    if r6(x.qty) <= 0:
        bad('Quantity must be more than zero.')
    if x.customer_id and not one(c, 'SELECT id FROM customers WHERE id=?', (x.customer_id,)):
        bad('Customer not found.')
    reason = text(x.reason) or ('Dispatch to customer' if x.direction == 'out' and x.customer_id else ('Stock out' if x.direction == 'out' else 'Stock in'))
    return d, p, reason


@router.get('/stock-adjustments')
def adjustments_list(start: str = '', end: str = '', product_id: int | None = None, direction: str = '', category: str = ''):
    with ro() as c:
        sql = 'SELECT a.*, p.name product, p.unit, p.category, cu.name customer FROM stock_adjustments a JOIN products p ON p.id=a.product_id LEFT JOIN customers cu ON cu.id=a.customer_id WHERE 1=1'
        args = []
        for col, val in (('a.date>=', start), ('a.date<=', end), ('a.direction=', direction), ('p.category=', category)):
            if val:
                sql += f' AND {col}?'
                args.append(val)
        if product_id:
            sql += ' AND a.product_id=?'
            args.append(product_id)
        return rows(c, sql + ' ORDER BY a.date DESC, a.id DESC', args)


@router.post('/stock-adjustments')
def adjustment_create(x: AdjustmentIn):
    with tx() as c:
        d, p, reason = _adj_values(c, x)
        require_open(c, d)
        aid = c.execute('INSERT INTO stock_adjustments(date,product_id,direction,qty,reason,reference,customer_id,notes) VALUES(?,?,?,?,?,?,?,?)',
                        (d, p['id'], x.direction, r6(x.qty), reason, text(x.reference), x.customer_id, x.notes)).lastrowid
        if x.direction == 'out':
            assert_not_negative(c, [p['id']], 'This stock out')
        audit(c, 'create', 'stock-' + x.direction, aid, f"{p['name']} {x.qty:g}", x.model_dump())
        stock = books.stock_qty(c, None, p['id']).get(p['id'], 0)
    return {'id': aid, 'stock_after': stock}


@router.put('/stock-adjustments/{aid}')
def adjustment_update(aid: int, x: AdjustmentIn):
    with tx() as c:
        old = exists(c, 'stock_adjustments', aid)
        require_open(c, old['date'])
        d, p, reason = _adj_values(c, x)
        require_open(c, d)
        c.execute('UPDATE stock_adjustments SET date=?,product_id=?,direction=?,qty=?,reason=?,reference=?,customer_id=?,notes=? WHERE id=?',
                  (d, p['id'], x.direction, r6(x.qty), reason, text(x.reference), x.customer_id, x.notes, aid))
        assert_not_negative(c, [p['id'], old['product_id']], 'This change')
        audit(c, 'update', 'stock-adjustment', aid, f"{old['qty']:g} → {x.qty:g}", {'before': old, 'after': x.model_dump()})
    return {'ok': True}


@router.delete('/stock-adjustments/{aid}')
def adjustment_delete(aid: int):
    with tx() as c:
        old = exists(c, 'stock_adjustments', aid)
        require_open(c, old['date'])
        c.execute('DELETE FROM stock_adjustments WHERE id=?', (aid,))
        assert_not_negative(c, [old['product_id']], 'Deleting this entry')
        audit(c, 'delete', 'stock-adjustment', aid, f"{old['qty']:g}", old)
    return {'ok': True}


# ---------------------------------------------------------------- daily stock report
def daily_stock(c, start: str, end: str):
    prods = rows(c, 'SELECT * FROM products ORDER BY CASE category WHEN \'raw\' THEN 0 WHEN \'preform\' THEN 1 ELSE 2 END, name')
    opening = books.stock_qty(c, books.day_before(start))
    agg: dict[int, dict] = {}
    for r in rows(c, 'SELECT product_id, source, SUM(qty) q FROM stock_moves WHERE date BETWEEN ? AND ? GROUP BY product_id, source', (start, end)):
        agg.setdefault(r['product_id'], {})[r['source']] = r['q']
    sold = {r['product_id']: r for r in rows(c, '''SELECT l.product_id, SUM(CASE s.kind WHEN 'sale' THEN l.pieces ELSE -l.pieces END) pieces, SUM(CASE s.kind WHEN 'sale' THEN l.kg ELSE -l.kg END) kg
                                                  FROM sale_lines l JOIN sales s ON s.id=l.sale_id WHERE s.date BETWEEN ? AND ? GROUP BY l.product_id''', (start, end))}
    out = []
    for p in prods:
        a = agg.get(p['id'], {})
        op = opening.get(p['id'], 0.0)
        row = {
            'product_id': p['id'], 'product': p['name'], 'category': p['category'], 'unit': p['unit'],
            'opening': r6(op + a.get('opening', 0)),
            'purchased': r6(a.get('purchase', 0) + a.get('purchase_return', 0)),
            'produced': r6(a.get('production_out', 0)),
            'used_in_production': r6(-a.get('production_in', 0)),
            'stock_in': r6(a.get('stock_in', 0)),
            'stock_out': r6(-a.get('stock_out', 0)),
            'sold_pieces': r6((sold.get(p['id']) or {}).get('pieces') or 0),
            'sold_kg': r6((sold.get(p['id']) or {}).get('kg') or 0),
        }
        row['closing'] = r6(row['opening'] + row['purchased'] + row['produced'] - row['used_in_production'] + row['stock_in'] - row['stock_out'])
        if not p['active'] and not any(row[k] for k in ('opening', 'purchased', 'produced', 'used_in_production', 'stock_in', 'stock_out', 'sold_pieces', 'closing')):
            continue
        out.append(row)
    prods_in_range = rows(c, '''SELECT pr.id, pr.date, pr.production_type, po.name product, po.unit, pr.qty, pr.waste_qty, m.name machine, pr.shift
                                FROM productions pr JOIN products po ON po.id=pr.product_id LEFT JOIN machines m ON m.id=pr.machine_id
                                WHERE pr.date BETWEEN ? AND ? ORDER BY pr.date, pr.id''', (start, end))
    last_label = 'Production in this period'
    if not prods_in_range:
        last = one(c, 'SELECT MAX(date) d FROM productions WHERE date<=?', (end,))
        if last and last['d']:
            prods_in_range = rows(c, '''SELECT pr.id, pr.date, pr.production_type, po.name product, po.unit, pr.qty, pr.waste_qty, m.name machine, pr.shift
                                        FROM productions pr JOIN products po ON po.id=pr.product_id LEFT JOIN machines m ON m.id=pr.machine_id
                                        WHERE pr.date=? ORDER BY pr.id''', (last['d'],))
            last_label = f'Last production ({last["d"]})'
    for pr in prods_in_range:
        pr['inputs'] = rows(c, 'SELECT p.name product, p.unit, p.category, i.qty FROM production_inputs i JOIN products p ON p.id=i.product_id WHERE i.production_id=?', (pr['id'],))
    raw_used: dict[str, dict] = {}
    for pr in prods_in_range:
        for i in pr['inputs']:
            k = i['product']
            raw_used.setdefault(k, {'product': k, 'unit': i['unit'], 'category': i['category'], 'qty': 0.0})
            raw_used[k]['qty'] = r6(raw_used[k]['qty'] + i['qty'])
    summary = {
        'preform_produced': r6(sum(r['produced'] for r in out if r['category'] == 'preform')),
        'preform_used': r6(sum(r['used_in_production'] for r in out if r['category'] == 'preform')),
        'bottles_produced': r6(sum(r['produced'] for r in out if r['category'] == 'bottle')),
        'bottles_sold': r6(sum(r['sold_pieces'] for r in out if r['category'] == 'bottle')),
        'bottles_dispatched': r6(sum(r['stock_out'] for r in out if r['category'] == 'bottle')),
        'raw_used_kg': r6(sum(r['used_in_production'] for r in out if r['category'] == 'raw' and r['unit'] == 'kg')),
        'raw_used_pcs': r6(sum(r['used_in_production'] for r in out if r['category'] == 'raw' and r['unit'] != 'kg')),
        'raw_purchased_kg': r6(sum(r['purchased'] for r in out if r['category'] == 'raw' and r['unit'] == 'kg')),
    }
    return {'start': start, 'end': end, 'rows': out, 'productions': prods_in_range, 'productions_label': last_label,
            'raw_material_used': list(raw_used.values()), 'summary': summary}


@router.get('/reports/daily-stock')
def daily_stock_report(start: str = '', end: str = ''):
    s = iso_date(start or date.today().isoformat(), 'Start date')
    e = iso_date(end or s, 'End date')
    if e < s:
        bad('End date must be on or after the start date.')
    with ro() as c:
        return daily_stock(c, s, e)


# ---------------------------------------------------------------- recipe costing
DEFAULT_OVERHEADS = ['Electricity Cost', 'Packaging Cost', 'Petty Expenses', 'Line Losses', 'Other Factory Expenses', 'Rent']


class MaterialIn(BaseModel):
    product_id: int | None = None
    name: str = ''
    qty_per_unit: float = 0
    rate: float = 0


class OverheadIn(BaseModel):
    name: str
    total_amount: float = 0


class RecipeIn(BaseModel):
    name: str
    product_id: int | None = None
    production_qty: float = 1
    selling_price: float = 0
    notes: str = ''
    materials: list[MaterialIn] = []
    overheads: list[OverheadIn] = []


def recipe_calc(recipe: dict, materials: list[dict], overheads: list[dict]) -> dict:
    qty = float(recipe['production_qty'] or 1)
    mats = []
    for m in materials:
        cost = r6(float(m['qty_per_unit'] or 0) * float(m['rate'] or 0))
        mats.append({**m, 'cost_per_unit': cost})
    ohs = []
    for o in overheads:
        per = r6(float(o['total_amount'] or 0) / qty) if qty else 0
        ohs.append({**o, 'per_unit': per})
    material_per_unit = r6(sum(m['cost_per_unit'] for m in mats))
    overhead_per_unit = r6(sum(o['per_unit'] for o in ohs))
    unit_cost = r6(material_per_unit + overhead_per_unit)
    sp = float(recipe.get('selling_price') or 0)
    return {**recipe, 'materials': mats, 'overheads': ohs, 'material_per_unit': material_per_unit,
            'overhead_per_unit': overhead_per_unit, 'overhead_total': r2(sum(float(o['total_amount'] or 0) for o in ohs)),
            'unit_cost': unit_cost, 'batch_cost': r2(unit_cost * qty),
            'margin_per_unit': r6(sp - unit_cost) if sp else None,
            'margin_percent': round((sp - unit_cost) * 100 / sp, 2) if sp else None}


def _recipe_dict(c, rid):
    r = one(c, 'SELECT r.*, p.name product, p.category, p.unit, p.valuation_rate FROM recipes r LEFT JOIN products p ON p.id=r.product_id WHERE r.id=?', (rid,))
    if not r:
        bad('Recipe not found.', 404)
    mats = rows(c, 'SELECT m.product_id, COALESCE(p.name, m.name) name, p.unit, m.qty_per_unit, m.rate FROM recipe_materials m LEFT JOIN products p ON p.id=m.product_id WHERE m.recipe_id=? ORDER BY m.sort, m.id', (rid,))
    ohs = rows(c, 'SELECT name, total_amount FROM recipe_overheads WHERE recipe_id=? ORDER BY sort, id', (rid,))
    return recipe_calc(r, mats, ohs)


@router.get('/recipes')
def recipes_list():
    with ro() as c:
        return [_recipe_dict(c, r['id']) for r in rows(c, 'SELECT id FROM recipes ORDER BY name')]


@router.get('/recipes/defaults')
def recipe_defaults():
    return {'overheads': DEFAULT_OVERHEADS}


@router.get('/recipes/suggest')
def recipe_suggest(month: str, product_id: int | None = None):
    """Fill overhead totals and production quantity from a month's real expenses and production."""
    if len(month) != 7:
        bad('Choose a month (YYYY-MM).')
    start, end = month + '-01', month + '-31'
    with ro() as c:
        exp = {r['name'].lower(): r2(r['amount']) for r in rows(c, 'SELECT ec.name, SUM(e.amount) amount FROM expenses e JOIN expense_categories ec ON ec.id=e.category_id WHERE e.date BETWEEN ? AND ? GROUP BY ec.id', (start, end))}
        prod_qty = 0.0
        total_qty = r6(scalar(c, 'SELECT COALESCE(SUM(qty),0) FROM productions WHERE date BETWEEN ? AND ?', (start, end)))
        if product_id:
            prod_qty = r6(scalar(c, 'SELECT COALESCE(SUM(qty),0) FROM productions WHERE product_id=? AND date BETWEEN ? AND ?', (product_id, start, end)))
    mapping = {'Electricity Cost': ['electricity'], 'Packaging Cost': ['packaging'], 'Petty Expenses': ['petty expenses', 'petty'],
               'Line Losses': ['line losses'], 'Other Factory Expenses': ['other factory expenses', 'factory expenses'], 'Rent': ['rent']}
    over = []
    for head in DEFAULT_OVERHEADS:
        amt = 0.0
        for key in mapping[head]:
            if key in exp:
                amt = exp[key]
                break
        over.append({'name': head, 'total_amount': amt})
    return {'month': month, 'production_qty': prod_qty, 'total_production_all_items': total_qty, 'overheads': over, 'expenses_by_category': exp}


def _write_recipe(c, rid, x: RecipeIn):
    c.execute('DELETE FROM recipe_materials WHERE recipe_id=?', (rid,))
    c.execute('DELETE FROM recipe_overheads WHERE recipe_id=?', (rid,))
    for n, m in enumerate(x.materials):
        if not m.product_id and not text(m.name):
            continue
        name = text(m.name)
        if m.product_id:
            p = one(c, 'SELECT name FROM products WHERE id=?', (m.product_id,))
            if not p:
                bad('A recipe material item was not found.')
            name = p['name']
        if m.qty_per_unit < 0 or m.rate < 0:
            bad(f'{name}: quantity and rate cannot be negative.')
        c.execute('INSERT INTO recipe_materials(recipe_id,product_id,name,qty_per_unit,rate,sort) VALUES(?,?,?,?,?,?)', (rid, m.product_id, name, r6(m.qty_per_unit), r6(m.rate), n))
    for n, o in enumerate(x.overheads):
        if not text(o.name):
            continue
        if o.total_amount < 0:
            bad(f'{o.name}: amount cannot be negative.')
        c.execute('INSERT INTO recipe_overheads(recipe_id,name,total_amount,sort) VALUES(?,?,?,?)', (rid, text(o.name), r2(o.total_amount), n))


def _recipe_check(c, x: RecipeIn):
    if not text(x.name):
        bad('Recipe name is required.')
    if x.production_qty <= 0:
        bad('Production quantity (the number to divide by) must be more than zero.')
    if x.product_id and not one(c, 'SELECT id FROM products WHERE id=?', (x.product_id,)):
        bad('Product not found.')


@router.post('/recipes')
def recipe_create(x: RecipeIn):
    with tx() as c:
        _recipe_check(c, x)
        rid = c.execute("INSERT INTO recipes(name,product_id,production_qty,selling_price,notes,updated_at) VALUES(?,?,?,?,?,datetime('now','localtime'))",
                        (text(x.name), x.product_id, r6(x.production_qty), r6(x.selling_price), x.notes)).lastrowid
        _write_recipe(c, rid, x)
        audit(c, 'create', 'recipe', rid, text(x.name), x.model_dump())
        return _recipe_dict(c, rid)


@router.put('/recipes/{rid}')
def recipe_update(rid: int, x: RecipeIn):
    with tx() as c:
        exists(c, 'recipes', rid)
        _recipe_check(c, x)
        c.execute("UPDATE recipes SET name=?,product_id=?,production_qty=?,selling_price=?,notes=?,updated_at=datetime('now','localtime') WHERE id=?",
                  (text(x.name), x.product_id, r6(x.production_qty), r6(x.selling_price), x.notes, rid))
        _write_recipe(c, rid, x)
        audit(c, 'update', 'recipe', rid, text(x.name), x.model_dump())
        return _recipe_dict(c, rid)


@router.delete('/recipes/{rid}')
def recipe_delete(rid: int):
    with tx() as c:
        old = exists(c, 'recipes', rid)
        c.execute('DELETE FROM recipes WHERE id=?', (rid,))
        audit(c, 'delete', 'recipe', rid, old['name'])
    return {'ok': True}


@router.post('/recipes/{rid}/apply-rate')
def recipe_apply_rate(rid: int):
    """Use the recipe's final cost per unit as the item's stock valuation rate."""
    with tx() as c:
        r = _recipe_dict(c, rid)
        if not r['product_id']:
            bad('Link this recipe to a stock item first.')
        c.execute('UPDATE products SET valuation_rate=? WHERE id=?', (round(r['unit_cost'], 4), r['product_id']))
        audit(c, 'update', 'product-rate', r['product_id'], f"From recipe {r['name']}: {round(r['unit_cost'], 4)}")
    return {'ok': True, 'rate': round(r['unit_cost'], 4)}
