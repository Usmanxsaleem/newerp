# Plastic Bottle Manufacturing ERP — Client Review Build 3.2.1

This is a local, browser-based ERP review build prepared against the client's requirements and supplied August 2026 sales report. It is not yet a compiled one-click Windows desktop installer. For this review build, the computer needs Python 3.12 x64 and internet access for first-time package installation.

## Start on Windows

1. Extract the entire ZIP to a normal writable folder (not inside a ZIP preview).
2. Install Python 3.12 x64 from https://www.python.org/downloads/release/python-31210/ if it is not installed. Enable the Python Launcher.
3. Double-click `INSTALL_AND_KEEP_WINDOW_OPEN.bat` (or `install_windows.bat`) and wait for it to complete successfully. The installer saves diagnostic output to `install-log.txt`.
4. Double-click `start_windows.bat`. Keep the console window open while using the ERP.
5. Open `http://127.0.0.1:8000` in Chrome or Edge.
6. Use **Backup Database** before imports or major corrections.

The database is SQLite in `data/erp.db` while running from source. The supplied database is freshly initialized for this package. It contains the 18 customer names and 29 product descriptions extracted from the client's August sales workbook, with zero opening stock, no historical invoices, no sales/purchase transactions, no suppliers, and no recipes. Supplier names and recipe ingredient ratios were not present in the sales report and are not invented. Add/import the real supplier master and setup recipe quantities from the client's records.

## Historical data import inside the app

1. Open **Data Import** in the left sidebar.
2. Choose the import type. For the supplied August report select **Auto-detect client sales report**.
3. Select the Excel file (`.xlsx`, `.xls`) or supported CSV. Text-based PDF sales reports are supported for preview/cross-check or sales import; scanned/image-only PDFs are not supported.
4. Click **Preview selected file**. Review warnings, invoice dates, invoice totals, previous balances, and paid amounts. The list is paginated for large (multi-year) files.
5. Correct missing dates and confirm payment amounts where the source status is unclear. Don't guess missing data; ask the client to confirm it.
6. Before committing, back up the database. Click **Confirm and import** only after checking the preview.
7. Use **Import history** to review the batch result. Exact files and invoice numbers are duplicate-protected.

**August 2026 source report note:** the Excel and PDF each parse to 29 invoice groups, 57 extracted source line/adjustment rows, and PKR 5,298,463.07 in reported totals. After grouping, 55 billable item lines are imported; the source row `CAPS` has neither quantity nor amount and is skipped with a warning. One invoice date is blank and two payment statuses are unclear in the source. The importer blocks commit while the missing date is unresolved and flags unclear paid amounts. Use Excel as the primary source; use the PDF for cross-check. Do not import both copies of the same invoices.

Sales imports and normal sales invoice posting **do not deduct stock**. Stock dispatch must be entered manually via **Stocks**. Historical purchase imports increase stock; only import purchases from actual supplier records. Historical opening balances and payment inference are shown in the preview/summary; review before applying to official books.

## Sidebar modules

Dashboard, Customers, Suppliers, Stocks, Data Import, Generate Invoice, Sales, Purchases, Production, Recipe Costing, Inventory & Valuation, Expenses, Cash & Bank, Payroll, Investors, Partners, Factory Assets, Machines, and Reports & Closing.

- **Customers / Suppliers:** lists, current balances, ledgers with dates, editing and CSV export. Receipt/payment entries allocate to outstanding items and update A/R or A/P.
- **Stocks:** Raw materials, Preforms, Bottles; item creation; current quantities and valuation; manual stock-in/out and safe adjustments.
- **Sales / Purchases:** decimal quantities and rates; unregistered transactions default to zero GST. Sales do not issue stock; purchases increase stock and supplier payable.
- **Production:** separate preform and bottle workflows; input stock consumption and output-stock creation; daily production register; daily stock report CSV/PDF.
- **Recipe Costing:** recipe inputs and labour/molding; electricity, packaging, petty expense, line losses, other factory expenses and rent overheads divided by production quantity, with extra custom costs.
- **Expenses / Cash & Bank / Payroll / Investors / Partners / Factory Assets / Machines:** include editable registers where safe, configurable expense categories, receipt/payment allocation, investor share less service charge, partner dated investments/drawings/profit share, and asset valuation.
- **Reports & Closing:** period filters (last 7 days, month, year, custom range, all dates), trial balance, P&L, balance sheet, A/R, A/P, ledgers, production, production costs, expense, inventory valuation, cash flow, CSV exports (open in Excel) and monthly/yearly close checks.

## Important safety notes

- Use a copy/backup first. Keep the provided clean database untouched until you have a backup.
- Editing/deleting is restricted when a posted transaction has later stock movements, receipts, payments, returns, or a closed period. Reverse linked transactions first or post a correcting adjustment; this protects the ledger.
- Imported product categories are derived from descriptions in the sales report and should be checked by the client. No source stock quantity, current valuation, supplier master, production recipe ratio, or purchase history was supplied in the August sales report.
- The supplied August sales file is included only as reference data and test material; it is **not automatically imported** into the fresh client database.
- This is a client review build. The automated test suite and API integration checks passed in the model environment, but a separate clean Windows installation, real client three-year migration, and accountant sign-off still must be completed before production use.
