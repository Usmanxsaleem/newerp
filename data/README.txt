This ZIP includes a freshly initialized SQLite database for the client review build.
It intentionally contains only 18 customer names and 29 product descriptions from the supplied August 2026 sales report; stock values are zero and no historical invoices/purchases/stock movements are preloaded.
Supplier data and recipe ratios were not in the sales report and are not fabricated. Add/import them from the client's actual records.
When running from source, database path is data/erp.db. The eventual frozen desktop build will store persistent data in %LOCALAPPDATA%\PlasticBottleERP\data.
Before importing historical records or making accounting changes, use Backup Database and retain a separate backup copy.
