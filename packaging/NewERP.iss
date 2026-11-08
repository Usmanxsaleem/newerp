; Inno Setup script — builds NewERP-Setup.exe from the PyInstaller output in dist\NewERP.
; Installs per-user (no admin rights needed). The database lives in %LOCALAPPDATA%\NewERP and
; backups in Documents\NewERP Backups, so installing a newer version or uninstalling never deletes data.
#define AppVersion GetEnv("NEWERP_VERSION")
#if AppVersion == ""
  #define AppVersion "4.0.0"
#endif

[Setup]
AppId={{6C1C2B7A-4A55-4E0B-9C2E-7B9D3E1F4A21}
AppName=NewERP
AppVersion={#AppVersion}
AppVerName=NewERP {#AppVersion}
AppPublisher=NewERP
DefaultDirName={localappdata}\Programs\NewERP
DefaultGroupName=NewERP
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=NewERP-Setup-{#AppVersion}
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\NewERP.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "..\dist\NewERP\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\NewERP"; Filename: "{app}\NewERP.exe"
Name: "{group}\Uninstall NewERP"; Filename: "{uninstallexe}"
Name: "{autodesktop}\NewERP"; Filename: "{app}\NewERP.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\NewERP.exe"; Description: "Open NewERP now"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}"
