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
# Two separate, fully manual costing sheets (client request, Nov 2026):
#   injection = preform costing, blowing = bottle costing.
# Each row: item | expense (typed) | production (typed) | = expense / production.
# The sheet total is the sum of the per-unit values. Nothing is pulled from other screens.
COST_TYPES = {'injection': 'Injection costing (Preforms)', 'blowing': 'Blowing costing (Bottles)'}
DEFAULT_ITEMS = ['Electricity', 'Packaging', 'Petty Expenses', 'Line Losses', 'Other Factory Expenses', 'Rent']


class CostItemIn(BaseModel):
    name: str = ''
    expense: float = 0
    production: float = 0


class RecipeIn(BaseModel):
    name: str
    cost_type: str = 'injection'
    notes: str = ''
    items: list[CostItemIn] = []


def recipe_calc(recipe: dict, items: list[dict]) -> dict:
    out = []
    for it in items:
        exp, prod = float(it['expense'] or 0), float(it['production'] or 0)
        out.append({'name': it['name'], 'expense': r2(exp), 'production': r6(prod), 'per_unit': r6(exp / prod) if prod else 0.0})
    return {**recipe, 'cost_type_label': COST_TYPES.get(recipe['cost_type'], recipe['cost_type']), 'items': out,
            'total_expense': r2(sum(i['expense'] for i in out)), 'total_per_unit': r6(sum(i['per_unit'] for i in out))}


def _recipe_dict(c, rid):
    r = one(c, 'SELECT id, name, cost_type, notes, updated_at FROM recipes WHERE id=?', (rid,))
    if not r:
        bad('Costing sheet not found.', 404)
    items = rows(c, 'SELECT name, total_amount expense, production FROM recipe_overheads WHERE recipe_id=? ORDER BY sort, id', (rid,))
    return recipe_calc(r, items)


@router.get('/recipes')
def recipes_list(cost_type: str = ''):
    with ro() as c:
        sql, args = 'SELECT id FROM recipes', []
        if cost_type:
            sql += ' WHERE cost_type=?'
            args.append(cost_type)
        return [_recipe_dict(c, r['id']) for r in rows(c, sql + ' ORDER BY name', args)]


@router.get('/recipes/defaults')
def recipe_defaults():
    return {'items': DEFAULT_ITEMS, 'types': COST_TYPES}


@router.get('/recipes/{rid}')
def recipe_get(rid: int):
    with ro() as c:
        return _recipe_dict(c, rid)


def _recipe_values(x: RecipeIn):
    name = text(x.name)
    if not name:
        bad('Sheet name is required.')
    if x.cost_type not in COST_TYPES:
        bad('Choose Injection (preform) or Blowing (bottle) costing.')
    items = []
    for n, it in enumerate(x.items, 1):
        label = text(it.name)
        if not label and not it.expense and not it.production:
            continue
        if not label:
            bad(f'Row {n}: enter the item name (for example Electricity).')
        if it.expense < 0 or it.production < 0:
            bad(f'{label}: expense and production cannot be negative.')
        if it.expense and not it.production:
            bad(f'{label}: enter the production to divide the expense by.')
        items.append((label, r2(it.expense), r6(it.production)))
    if not items:
        bad('Add at least one item.')
    return name, items


def _write_items(c, rid, items):
    c.execute('DELETE FROM recipe_overheads WHERE recipe_id=?', (rid,))
    c.execute('DELETE FROM recipe_materials WHERE recipe_id=?', (rid,))
    for n, (label, exp, prod) in enumerate(items):
        c.execute('INSERT INTO recipe_overheads(recipe_id,name,total_amount,production,sort) VALUES(?,?,?,?,?)', (rid, label, exp, prod, n))


@router.post('/recipes')
def recipe_create(x: RecipeIn):
    name, items = _recipe_values(x)
    with tx() as c:
        rid = c.execute("INSERT INTO recipes(name,cost_type,production_qty,notes,updated_at) VALUES(?,?,1,?,datetime('now','localtime'))",
                        (name, x.cost_type, x.notes)).lastrowid
        _write_items(c, rid, items)
        audit(c, 'create', 'recipe', rid, f'{COST_TYPES[x.cost_type]}: {name}', x.model_dump())
        return _recipe_dict(c, rid)


@router.put('/recipes/{rid}')
def recipe_update(rid: int, x: RecipeIn):
    name, items = _recipe_values(x)
    with tx() as c:
        exists(c, 'recipes', rid)
        c.execute("UPDATE recipes SET name=?,cost_type=?,notes=?,updated_at=datetime('now','localtime') WHERE id=?", (name, x.cost_type, x.notes, rid))
        _write_items(c, rid, items)
        audit(c, 'update', 'recipe', rid, f'{COST_TYPES[x.cost_type]}: {name}', x.model_dump())
        return _recipe_dict(c, rid)


@router.delete('/recipes/{rid}')
def recipe_delete(rid: int):
    with tx() as c:
        old = exists(c, 'recipes', rid)
        c.execute('DELETE FROM recipes WHERE id=?', (rid,))
        audit(c, 'delete', 'recipe', rid, old['name'])
    return {'ok': True}
