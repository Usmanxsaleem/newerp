# Client review QA report — v3.2.2

## Changes in this package
- Prevents launching into an older ERP server when port 8000 is already in use. Selects an available port from 8000–8030 and opens the browser only after the new server responds.
- Version label and static cache-busting URLs are updated to 3.2.2.
- The bundled review database was regenerated from the supplied August sales master names, and contains no test-generated transactions.
- Data Import is wired in the sidebar nav, a persistent blue sidebar shortcut, and a main-header button.

## Automated checks executed
- `python -m py_compile run.py backend/app.py select_free_port.py`: passed.
- `node --check frontend/app.js`: passed.
- `ERP_DB_PATH=/tmp/erp_v322_regression.sqlite PYTHONPATH=. pytest -q`: **20 passed**.
- Clean database counts: 18 customers, 0 suppliers, 29 products, 0 sales, 0 purchases, 0 stock movements, 0 import batches, 0 recipes, 0 production records, 0 cash transactions, 0 expenses.
- UI smoke test asserts import buttons and all sidebar labels exist.
- Import integration test coverage includes August report parsing, preview, warning states, duplicate protection, customer/product deduplication, and no automatic stock issue from sales imports.

## Important limitation / clean Windows verification
No clean Windows browser run is possible in this build environment. The new launcher code has been inspected and should avoid the known port collision by selecting an available port; the user's machine must confirm the printed URL and a footer showing v3.2.2. This package is not a standalone EXE and requires Python 3.12 x64 plus internet for dependency installation. Accountant sign-off and reconciliation against all three years of source data are still required.

## August report data warnings
The source sales report has a CAPS row without quantity/amount, a missing invoice date, and unclear/blank payment statuses. Those values must be confirmed from client records before importing; do not guess them.
