# NewERP — Quick Guide

## Installing
1. Double-click **NewERP-Setup-4.0.0.exe** → Next → Install. (No administrator password and no internet needed.)
2. Open **NewERP** from the desktop icon. It opens in its own window — no browser, no black command window.
3. Only one copy runs at a time. Closing the window stops it safely and makes a backup.

Your data is saved **the moment you click Save**. Closing the window or a power cut does not lose saved entries.
Backups are kept in **Documents → NewERP Backups** (copy that folder to a USB/Google Drive once a week).

## Your requested changes — where to find them

| You asked for | Where it is |
|---|---|
| **Recipe costing:** electricity, packaging, petty exp, line losses, other factory expenses, rent ÷ production = value; *Add item*; sum = final cost | **Recipe Costing → New recipe.** Part B lists the six heads: enter the total amount, it is divided by the production quantity automatically and shows the value per unit. **+ Add item** adds your own heads. The final cost per unit is summed at the bottom. *“Fill from this month's expenses”* fills the amounts from the Expenses you entered. *“Use as stock valuation rate”* copies the cost into Inventory. |
| **Sale:** do not reduce stock; add to customer balance, ledger and receivables | **Sales → New invoice.** The customer balance, ledger and receivables update instantly. Stock is **not** reduced. When goods leave the factory, use **Stocks → Stock OUT** (or tick *“Also take these items out of stock now”* on the invoice if you want). |
| **Purchase:** add to stock; increase supplier balance, ledger, payables | **Purchases → New purchase.** Items are added to stock automatically; supplier balance, ledger and payables update. |
| **Production:** daily; separate Preform and Bottle headings | **Production → 1. Preform production**: product, resin/crush used → total preforms made. **2. Bottle production**: product, preforms, handles (if used), caps (if used) → total bottles made. Materials go out of stock and the finished items come into stock automatically. |
| **Daily stock report** (preforms made/used, bottles made/sold, raw material used in last production) in Excel or PDF | **Daily Stock Report.** Pick a day (or Previous / Next day) or a date range. Buttons **Excel** and **PDF**. |
| **Inventory & valuation:** all stocks, quantity × amount we enter = value | **Inventory & Valuation.** Raw material, preforms, bottles with quantity × rate. Type a new rate directly in the table — the total updates. |
| **Expenses:** add more categories, show impact in reports | **Expenses → Categories → + Add category** (or **+ New category** inside the expense form). Every category appears as its own line in **Reports → Profit & Loss** and in **Expenses → Summary**. |
| **Cash & Bank:** receipt → customer list → reduces their balance & receivables; payment → supplier list → reduces their balance & payables | **Cash & Bank → + Receipt** (choose Customer) or **− Payment** (choose Supplier). It shows the balance before and after. Add your bank accounts in the **Bank accounts** tab. |
| **Investor sheet:** share × production − service charges | **Investors → open investor → Calculate monthly share.** It reads the month's preform production (kg) automatically: kg × share rate − service charges = investor's share. |
| **Partners sheet:** date, initial investment, profit share, drawings, monthly profit, balance up/down | **Partners → open partner.** Dated sheet with Investment / Profit share / Drawings / Balance columns and a month-by-month table. **Distribute monthly profit** takes the month's net profit from P&L and splits it by each partner's %. |
| **Customers:** balance, reports and proper dated ledger | **Customers → click a name.** Full ledger (sales, payments, dates, running balance) + *Invoices & status* (which invoices are paid/unpaid). Excel / PDF buttons. |
| **Suppliers:** same as customers | **Suppliers → click a name.** |
| **Products → Stocks** with Raw material / Preform / Bottles and *Add item*; present quantity | **Stocks.** Three tabs, present quantity, **+ Add item**, ⬆ Stock IN / ⬇ Stock OUT, and a stock card (every movement) for each item. |
| **Edit or delete after posting** | Every list has ✎ (edit) and 🗑 (delete). All balances, stock and reports recalculate automatically. Every change is recorded in **Settings & Backup → Activity log**. |
| **Receivables/payables not updating on dashboard after changing balances** | Fixed. Dashboard, customer/supplier balances and the accounts all come from the same entries, and the dashboard shows self-checks that confirm they match. |
| **Unregistered sale/purchase → GST zero** | Choose *Unregistered (no GST)* — GST is forced to 0. *Registered* uses your GST %. |
| **Edit / in & out option in all heads** | Edit and delete everywhere; Stock IN / OUT on every stock item. |
| **Upload past 3 years of Excel data** | **Data Import.** Your monthly sales report (like *aug sale.xlsx*) imports directly. Templates for items, customers, suppliers, purchases, receipts, payments and expenses. Every import shows a preview first, makes a backup, and can be **undone** with one click. |

## Suggested first steps
1. **Settings & Backup → Company**: company name, address, phone, NTN (printed on invoices).
2. **Cash & Bank → Bank accounts**: add your bank accounts with their balance on your start date; set the Cash in Hand opening balance.
3. **Stocks**: add/check items; set weight (grams) for preforms/bottles and the valuation rate. Enter opening stock.
4. **Customers / Suppliers**: enter opening balances (or import them).
5. **Data Import**: import past data, one month or year at a time, and compare customer balances with your records.
6. Start daily entries: Production, Sales, Purchases, Cash & Bank, Expenses.

## Good to know
* **Dashboard** “Self-checks” should all be green. If one turns red, tell us — nothing is hidden.
* **Reports**: Profit & Loss, Balance Sheet, Trial Balance, Monthly P&L, Sales / Purchase summaries, Receivables (aging), Payables, Month closing.
* **Month closing** (Reports → Month closing) locks a finished month so nobody changes it by mistake.
* **Print invoice**: open the invoice → 🖨 Print / PDF.
* Every table has a search box and **Excel / PDF** buttons. Files are saved in **Documents → NewERP Exports** and open automatically.
