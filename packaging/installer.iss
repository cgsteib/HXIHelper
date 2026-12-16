; Inno Setup script: per-user install, no administrator rights (spec §1, §4).
; Build:  ISCC.exe /DAppVersion=0.1.0 packaging\installer.iss   (after PyInstaller)

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{8F3C2A71-5B9E-4D2A-9C61-2E7B4A1D0F55}
AppName=HXIHelper
AppVersion={#AppVersion}
AppVerName=HXIHelper {#AppVersion}
AppPublisher=cgsteib
AppPublisherURL=https://github.com/cgsteib/HXIHelper
AppSupportURL=https://github.com/cgsteib/HXIHelper/issues
AppUpdatesURL=https://github.com/cgsteib/HXIHelper/releases
PrivilegesRequired=lowest
DefaultDirName={localappdata}\Programs\HXIHelper
DisableDirPage=yes
DisableProgramGroupPage=yes
OutputDir=..\dist
OutputBaseFilename=HXIHelper-Setup-{#AppVersion}
SetupIconFile=..\hxihelper\web\static\icon.ico
UninstallDisplayIcon={app}\HXIHelper.exe
UninstallDisplayName=HXIHelper
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; The running app holds this mutex; setup asks the user to quit it first.
AppMutex=HXIHelperRunningMutex

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked

[Files]
Source: "..\dist\HXIHelper\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; Clear the previous version's files so nothing stale is left behind on upgrade.
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{userprograms}\HXIHelper"; Filename: "{app}\HXIHelper.exe"; Comment: "Open HXIHelper in your browser"
Name: "{userdesktop}\HXIHelper"; Filename: "{app}\HXIHelper.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\HXIHelper.exe"; Description: "Start HXIHelper now"; Flags: nowait postinstall skipifsilent

[Code]
// Your notes, settings and downloaded data live in %LOCALAPPDATA%\HXIHelper,
// outside the install folder. They are kept unless you choose to delete them.
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DataDir: string;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    DataDir := ExpandConstant('{localappdata}\HXIHelper');
    if DirExists(DataDir) and not UninstallSilent then
      if MsgBox('Also delete your HXIHelper notes, settings and downloaded wiki data?' + #13#10#13#10 +
                'Choose No to keep them for a future reinstall.',
                mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
        DelTree(DataDir, True, True, True);
  end;
end;
