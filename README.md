# NewERP v4 — Plastic Bottle Manufacturing ERP

Desktop ERP for a preform / bottle factory: sales, purchases, customers & suppliers ledgers, preform and bottle
production, stocks, inventory valuation, recipe costing, cash & bank, expenses, payroll, partners, investors,
full double-entry accounts, Excel/PDF exports and historical data import.

The client installs **one Windows installer** (`NewERP-Setup-x.y.z.exe`). No Python, no browser setup, no internet.

## How it is built

| Part | What |
|---|---|
| `backend/` | FastAPI + SQLite. One file per area (`api_trade.py` sales/purchases, `api_cash.py`, `api_production.py`, `api_people.py`, `api_reports.py`, `api_import.py`, …). |
| `backend/db.py` | Database location, schema, **SQL views** and backups. |
| `backend/books.py` | Balances, ledgers, trial balance, P&L, balance sheet, stock valuation. |
| `frontend/` | Plain HTML/CSS/JS (ES modules, no build step, works offline). `js/core.js` = shared UI toolkit, `js/pages/*.js` = screens. |
| `launcher.py` | Desktop entry point: starts the server on a free local port and opens it in a native window (pywebview / Edge WebView2). |
| `packaging/` | PyInstaller spec, Inno Setup installer script, icons. |
| `.github/workflows/build-windows.yml` | Builds, tests and packages the Windows installer on GitHub Actions. |
| `legacy/` | The previous v3 code, kept only for reference and for the v3 → v4 data migration test. |

### Design decisions that protect the data

* **One transaction per save.** Every API write runs inside `with tx():` — an invoice, its lines, its "paid now"
  receipt and the audit record are saved together or not at all.
* **Durable storage.** SQLite in WAL mode with `synchronous=FULL`: a saved entry survives the window being closed or a power cut.
* **Ledgers can never drift.** The general ledger (`gl` view) and stock ledger (`stock_moves` view) are *computed*
  from the source documents. Editing or deleting an invoice automatically corrects customer balance, A/R, GL,
  P&L and stock — so every entry can be edited or deleted (except in a closed month).
* **Self-checks** on the dashboard: books balanced, customer balances = A/R, supplier balances = A/P, no negative stock.
* **Backups**: automatic on start (at most every 12 h) and on close, before every import / undo / restore; manual
  "Back up now"; one-click restore (current data is backed up first). Desktop backups go to `Documents\NewERP Backups`.
* **Audit log** of every create / update / delete with old values.
* **Month closing** locks a month against changes (can be unlocked).

### Accounting method
Periodic inventory: stock quantities come from the stock ledger and are valued at the **rate the client enters**
per item (Inventory & Valuation — exactly what the client asked for). Cost of goods sold = opening stock + purchases
− closing stock. Sales invoices do **not** move stock (client rule) — dispatch is a manual Stock OUT
(the invoice form offers an optional "also take out of stock now" tick).

### Client rules added in v4.1
* **Recipe costing** is two fully manual sheets, `cost_type` = `injection` (preforms) or `blowing` (bottles).
  Each row is item | expense | production | expense ÷ production, and the sheet total is the sum of the last column.
  It is intentionally not linked to Expenses, Production or stock rates. Older recipes are converted once in `db._migrate_costing_sheets`.
* **Print order:** any table whose first column is a date exports (Excel/PDF) oldest first, ties by entry id
  (`core.js` `table()` → `chronological`). The screen keeps newest first. A column the user clicked to sort is respected.

### Data locations
| Mode | Database | Backups | Excel/PDF exports |
|---|---|---|---|
| Desktop app (Windows) | `%LOCALAPPDATA%\NewERP\newerp.db` | `Documents\NewERP Backups` | `Documents\NewERP Exports` |
| Running from source | `data/newerp.db` | `data/backups` | `data/exports` |

`ERP_DATA_DIR`, `ERP_DB_PATH`, `ERP_BACKUP_DIR`, `ERP_EXPORT_DIR` override these.

## Developing

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m uvicorn backend.app:app --reload --port 8000   # open http://127.0.0.1:8000
.venv/bin/python -m pytest -q tests                                # end-to-end tests
```

Run as the desktop app: `.venv/bin/pip install -r requirements-desktop.txt && .venv/bin/python launcher.py`

## Building the Windows installer

**Option A — GitHub Actions (no Windows PC needed):** push this folder to a private GitHub repo, open
*Actions → Build Windows installer → Run workflow*. Download the artifact `NewERP-Windows`: it contains
`NewERP-Setup-4.1.0.exe` (send this to the client) and `NewERP-Portable.zip`.
Pushing a tag such as `v4.0.1` also builds automatically.

**Option B — on any Windows 10/11 PC with Python 3.12 x64:**
```bat
py -3.12 -m venv .venv
.venv\Scripts\pip install -r requirements-desktop.txt
.venv\Scripts\python -m PyInstaller --noconfirm --clean packaging\NewERP.spec
"C:\Program Files (x86)\Inno Setup 6\ISCC.exe" packaging\NewERP.iss
```
The installer is written to `dist\NewERP-Setup-4.1.0.exe`.

### Updating the client later
Bump the version (`backend/api_system.py` `VERSION`, `packaging/NewERP.iss`, `packaging/version_info.txt`),
build, send the new installer. Installing over the old version keeps all data (the database is outside the
program folder). Schema changes must be additive (`CREATE TABLE IF NOT EXISTS`, `ALTER TABLE ADD COLUMN`) in `db.init_db()`.

### Moving data from the old v3 build
Data Import → type *Old ERP database* → choose the old `erp.db`
(`%LOCALAPPDATA%\PlasticBottleERP\data\erp.db` or the `data` folder of the old package). Only into an empty database.
