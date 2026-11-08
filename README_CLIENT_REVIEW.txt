INSTALLATION NOTE: Extract the ZIP fully, then double-click install_windows.bat. It will try py install 3.12 if Python 3.12 is missing from the launcher, then create .venv and install dependencies. After success, double-click start_windows.bat. This review build requires internet for first dependency installation and is not a compiled standalone EXE.

PLASTIC BOTTLE ERP — CLIENT REVIEW BUILD 3.1

HOW TO RUN
1. Extract the complete ZIP into a NEW folder (do not reuse an old extracted v3.1 folder).
2. Install Python 3.12 x64 (Python Launcher enabled) if not already installed.
3. Run install_windows.bat and wait for it to complete.
4. Run start_windows.bat and keep its black command window open.
5. Open http://127.0.0.1:8000 in Chrome/Edge. If another ERP copy was already running, close its black command window first, then run v3.2 and press Ctrl+F5.
6. Click the visible “Import Excel / PDF” button in the main header or the blue shortcut near the top of the left sidebar. If neither appears, you are not running the v3.2 folder.
7. Click Backup Database before importing old records.

HISTORICAL IMPORT
Open Data Import in the left menu. Select Auto-detect for the client's August sales report, choose the XLSX file, click Preview, review all warnings and use the page controls for large files. Correct the missing date and confirm unclear paid amounts from the source records before importing. Back up the database first. Do not import both the August Excel and PDF as separate invoices: they describe the same sales. Use Excel as the primary file and PDF as cross-check.

FRESH DATABASE CONTENTS
18 customers and 29 product names are preloaded from the supplied sales report to make the Sales dropdown work. They start with zero stock and no historical invoices. No suppliers, opening quantities, supplier purchases, or recipe ratios were supplied in that sales report; enter/import those from the client's actual records. No historical invoices are automatically created by first-run setup.

CLIENT RULES IMPLEMENTED
Sales invoices update the customer ledger/A/R but do not deduct stock; issue stock manually in Stocks. Purchases increase stock and supplier A/P. Unregistered transactions default to zero GST. Preform/bottle production consumes configured inputs and increases finished stock. Recipe costing includes the client's overhead fields and custom Add Item costs. The Reports module includes period filters, CSV exports for Excel, daily stock PDF, ledger and accounting reports, and period close checks.

LIMITATIONS
This is a review build, not a final compiled standalone desktop app. First install needs Python 3.12 x64 and internet for package downloads. Scanned/image-only PDFs are not supported for import; the PDF reader works on text-based PDFs. The August report contains one missing invoice date, two unclear payment statuses, and a CAPS row with no quantity or amount. The importer warns/blocks rather than guessing the date or silently inventing values. Do not use for official accounting until the clean Windows test and accountant review are complete.
