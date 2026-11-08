# Client requirements matrix — Plastic Bottle ERP 3.1 client review build

Legend: **Implemented + automated coverage** means code path exists and is covered by regression or integration checks. It does not substitute for the client's real-world acceptance test or accountant sign-off.

| Requirement | Status in this build | Notes / verification |
|---|---|---|
| Recipe costing: electricity, packaging, petty expenses, line losses, other factory expenses, rent divided by production quantity | Implemented + regression-tested | Batch overheads are divided by the supplied production quantity; ingredient/labour/molding and custom Add Item costs are included in estimates and in production posted from a recipe. Recipe ratios must be entered from actual production records. |
| Sales invoice quantities/rates can be decimals; alphabetic input rejected | Implemented | Client-side decimal filtering and backend numeric validation. |
| Sales do not automatically reduce stock | Implemented + tested | Normal and historical sales only affect invoice/accounting/customer balance; manual stock-out is separate. |
| Sales update customer balance, dated ledger and A/R | Implemented + integration-tested | Receipt allocations update invoice paid amounts, ledger/customer balances, A/R report and dashboard. |
| Unregistered sales GST defaults to zero | Implemented + tested | UI switches GST to zero for unregistered transactions; API enforces it. |
| Purchases automatically increase stock and update supplier ledger/A/P | Implemented + integration-tested | Purchase lines create stock movements and supplier payable; cash payments allocate to outstanding purchases. |
| Unregistered purchase GST defaults to zero | Implemented + tested | UI and API. |
| Separate preform and bottle production | Implemented + regression-tested | Preform production consumes raw stock; bottle production requires preforms and can consume optional raw input/caps/handles; finished quantity increases stock. Saved recipe posting includes all stored overhead categories/custom costs. |
| Daily stock/production report showing manufactured/used quantities and raw materials | Implemented | Daily stock CSV and PDF routes/actions. |
| Inventory/valuation: raw materials, preforms, bottles; quantity × unit cost | Implemented | Three stock-category sections, quantities, weighted/average unit cost and total valuation. Opening stock quantity/cost must come from client records; master-seed quantities are zero. |
| Custom expense categories and report impact | Implemented | Add category control; expense category creates/uses expense account and flows into P&L/report. |
| Cash/bank receipt selector and A/R reduction | Implemented + integration-tested | Receipt filters to customer; allocates to oldest outstanding invoices and updates A/R. |
| Cash/bank payment selector and A/P reduction | Implemented + integration-tested | Payment filters to supplier; allocates to outstanding purchases and updates A/P. |
| Investor share = production × share rate less service charges | Implemented | Investor monthly-share transaction stores kg, gross share, service charge, and net amount. |
| Partners: date, initial investment, profit share, drawings, monthly profit, rolling balance | Implemented | Dated initial investment and transactions; profit calculator applies share percentage; balance roll-forward. |
| Customer/supplier registers and dated ledgers | Implemented | Customer/supplier tabs show balances, transactions, ledgers and CSV export. |
| Rename Products to Stocks; Raw material / Preform / Bottle; add/edit/delete and in/out | Implemented | Stocks tab uses three stock categories; manual adjustments are audited. Destructive changes are blocked when dependencies exist. |
| Dashboard A/R and A/P reflect balances | Implemented + integration-tested | Dashboard values computed from open sales and purchase balances; reconciled in import test. |
| Edit/delete posted transactions safely | Implemented with conservative protections | Sales, purchases, production, expenses, cash/bank, stock adjustments, payroll and ownership transactions have edit/delete/correction pathways. Where later transactions depend on values, the ERP blocks deletion and explains why. |
| Import prior three years of Excel/CSV and sales PDFs | Implemented + integration-tested | Data Import tab supports `.xlsx`, `.xls`, CSV and text-based PDF sales import, templates, preview, correction, pagination, date/status warnings, duplicate detection and import batches. PDF scanned images/OCR are not supported. |
| August 2026 client report validation | Implemented + tested | Excel and PDF each preview as 29 invoice groups, 57 extracted line/adjustment rows and PKR 5,298,463.07 reported total; 55 billable item lines import. Exact report warnings are in QA file. |
| Reports by week/month/year/custom/all dates, trial balance, P&L, balance sheet, cash flow, ledgers, AR/AP, stock valuation; CSV for Excel; monthly/yearly close | Implemented | CSV exports are Excel-compatible. Daily stock PDF export is included. Other reports can export CSV from Reports & Closing. |
| Standalone desktop installer/executable | Deferred by agreement | This package is the ERP client-review version. Python 3.12 x64 and an internet connection for initial dependency setup are required. Desktop packaging/testing is a later phase. |

## Data not present in the client's supplied sales report

- Supplier names/purchase invoices: not present in the sales report, so the fresh database intentionally has no suppliers. Add them in Suppliers or import a supplier/purchase template; names are not fabricated.
- Opening stock quantity/valuation: no stock balances provided; seeded products start at zero quantity and cost.
- Recipe ingredient ratios, exact resin/crush use per preform, preform/cap/handle use per bottle: need factory recipe/production records; not guessed from sales prices/quantities.
- One invoice date is missing, two payment statuses are unclear, and one CAPS row has no quantity or amount. The importer flags these. User must confirm date/payment values from original records; the unusable CAPS row is skipped and counted in warnings.

## Acceptance cautions

This build has automated syntax, regression and API integration coverage (QA report). It has not yet been installed on a separate clean Windows computer and does not have accountant sign-off. Please back up all existing client data before using import or replacing the earlier folder/database.
