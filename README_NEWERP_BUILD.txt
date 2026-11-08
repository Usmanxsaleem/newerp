NEWERP - STANDALONE WINDOWS PACKAGE BUILD
=========================================

Purpose:
Create a Windows client package that bundles the Python runtime and dependencies
inside the PyInstaller application. The client computer does not need Python.

BUILD REQUIREMENTS (developer/build computer only):
- Windows 10/11 x64
- Python 3.12 x64 and Python Launcher
- Internet access for the first build (PyInstaller/dependencies)

BUILD:
1. Extract the complete source folder.
2. Open the inner PlasticBottleERP folder (same folder as requirements.txt).
3. Double-click BUILD_NEWERP_WINDOWS.bat.
4. Wait for BUILD SUCCESS.
5. The generated client package is NewERP.zip in this folder.
6. Test NewERP.zip on a clean Windows 10/11 x64 computer without Python before sending.

The build script and spec are provided; this source archive is NOT itself the finished
standalone client executable. A Windows build is required to generate NewERP.zip.
