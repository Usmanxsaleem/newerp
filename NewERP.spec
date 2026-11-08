# PyInstaller one-folder build. Built on Windows with Python 3.12 x64.
from PyInstaller.utils.hooks import collect_all
from pathlib import Path

root = Path(SPECPATH)
datas = [
    (str(root / 'frontend'), 'frontend'),
    (str(root / 'client_reference_data' / 'august_2026_master_seed.json'), 'client_reference_data'),
]
binaries = []
hiddenimports = [
    'uvicorn.logging', 'uvicorn.loops', 'uvicorn.loops.auto',
    'uvicorn.protocols', 'uvicorn.protocols.http', 'uvicorn.protocols.http.auto',
    'uvicorn.protocols.websockets', 'uvicorn.protocols.websockets.auto',
    'uvicorn.lifespan', 'uvicorn.lifespan.on',
    'multipart', 'multipart.multipart', 'openpyxl.cell._writer',
    'pdfminer', 'pdfminer.high_level', 'pdfplumber', 'pypdfium2',
    'pydantic_core', 'sqlite3', 'webbrowser',
]
for package in ['fastapi', 'starlette', 'uvicorn', 'pydantic', 'pydantic_core', 'openpyxl', 'pdfplumber', 'pdfminer', 'reportlab', 'multipart', 'pypdfium2']:
    try:
        d, b, h = collect_all(package)
        datas += d
        binaries += b
        hiddenimports += h
    except Exception:
        pass

analysis = Analysis(
    ['launcher.py'], pathex=[str(root)], binaries=binaries, datas=datas,
    hiddenimports=hiddenimports, hookspath=[], hooksconfig={}, runtime_hooks=[],
    excludes=['tkinter', 'matplotlib', 'numpy', 'pandas'], noarchive=False,
)
pyz = PYZ(analysis.pure)
exe = EXE(
    pyz, analysis.scripts, [], exclude_binaries=True, name='NewERP',
    debug=False, bootloader_ignore_signals=False, strip=False, upx=False,
    console=True, disable_windowed_traceback=False,
)
coll = COLLECT(
    exe, analysis.binaries, analysis.datas, strip=False, upx=False,
    upx_exclude=[], name='NewERP',
)
