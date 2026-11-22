# PyInstaller build for the NewERP desktop app (one-folder build).
# Build:  pyinstaller --noconfirm --clean packaging/NewERP.spec
import sys
from pathlib import Path
from PyInstaller.utils.hooks import collect_all, collect_submodules

root = Path(SPECPATH).parent
datas = [(str(root / 'frontend'), 'frontend')]
binaries = []
hiddenimports = collect_submodules('backend') + ['uvicorn.logging', 'uvicorn.loops.auto', 'uvicorn.protocols.http.auto',
                                                 'uvicorn.protocols.websockets.auto', 'uvicorn.lifespan.on', 'multipart', 'xlrd']
for pkg in ('pdfplumber', 'pdfminer', 'pypdfium2', 'reportlab', 'openpyxl', 'webview'):
    d, b, h = collect_all(pkg)
    datas += d; binaries += b; hiddenimports += h

icon = str(root / 'packaging' / ('icon.ico' if sys.platform.startswith('win') else 'icon.icns'))

a = Analysis([str(root / 'launcher.py')], pathex=[str(root)], binaries=binaries, datas=datas, hiddenimports=hiddenimports,
             excludes=['tkinter', 'matplotlib', 'numpy', 'pandas', 'PyQt5', 'PyQt6', 'PySide2', 'PySide6', 'IPython', 'pytest'], noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='NewERP', console=False, icon=icon, upx=False,
          version=str(root / 'packaging' / 'version_info.txt') if sys.platform.startswith('win') else None)
coll = COLLECT(exe, a.binaries, a.datas, name='NewERP', upx=False)
if sys.platform == 'darwin':
    app = BUNDLE(coll, name='NewERP.app', icon=icon, bundle_identifier='com.newerp.desktop',
                 info_plist={'CFBundleShortVersionString': '4.2.0', 'NSHighResolutionCapable': True})
