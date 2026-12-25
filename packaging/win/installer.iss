; Inno Setup script for Focus Guard (per-user Windows installer)

#ifndef MyAppVersion
  #define MyAppVersion "0.5.1"
#endif

#define MyAppName "Focus Guard"
#define MyAppPublisher "Omar"
#define MyAppURL "https://github.com/omar-m-h18/focus-guard"
#define MyAppExeName "focus-guard-gui.exe"
#define MyAppUserModelID "FocusGuard.App"

[Setup]
AppId={{8F4C7B6E-3D1A-4E9C-9B2A-1A2B3C4D5E6F}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}/issues
AppUpdatesURL={#MyAppURL}/releases
DefaultDirName={localappdata}\Programs\Focus Guard
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
CloseApplications=yes
RestartApplications=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\..\dist
OutputBaseFilename=FocusGuard-Setup-{#MyAppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
LicenseFile=..\..\LICENSE
ChangesEnvironment=yes
UninstallDisplayIcon={app}\{#MyAppExeName}
#if FileExists("..\..\assets\focus-guard.ico")
SetupIconFile=..\..\assets\focus-guard.ico
#endif

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "addtopath"; Description: "Add focus-guard CLI to user PATH"; GroupDescription: "Additional options:"; Flags: unchecked
Name: "autostart"; Description: "Start Focus Guard automatically when signing in to Windows"; GroupDescription: "Additional options:"; Flags: unchecked

[Files]
Source: "..\..\dist\focus-guard\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; AppUserModelID: "{#MyAppUserModelID}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; AppUserModelID: "{#MyAppUserModelID}"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Environment"; ValueType: expandsz; ValueName: "Path"; ValueData: "{code:GetUpdatedUserPath}"; Tasks: addtopath; Check: NeedsAddPath(ExpandConstant('{app}'))
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "FocusGuard"; ValueData: """{app}\{#MyAppExeName}"" --minimized"; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent

[Code]
function NeedsAddPath(Param: string): boolean;
var
  OrigPath: string;
begin
  if not RegQueryStringValue(HKEY_CURRENT_USER, 'Environment', 'Path', OrigPath) then
  begin
    Result := True;
    exit;
  end;
  Result := Pos(';' + Uppercase(Param) + ';', ';' + Uppercase(OrigPath) + ';') = 0;
end;

function GetUpdatedUserPath(Param: string): string;
var
  OrigPath: string;
  AppDir: string;
begin
  AppDir := ExpandConstant('{app}');
  if (not RegQueryStringValue(HKEY_CURRENT_USER, 'Environment', 'Path', OrigPath)) or (Trim(OrigPath) = '') then
  begin
    Result := AppDir;
    exit;
  end;
  if OrigPath[Length(OrigPath)] = ';' then
    Result := OrigPath + AppDir
  else
    Result := OrigPath + ';' + AppDir;
end;

procedure RemoveAppFromUserPath();
var
  OrigPath: string;
  AppDir: string;
  NewPath: string;
  P: Integer;
begin
  if not RegQueryStringValue(HKEY_CURRENT_USER, 'Environment', 'Path', OrigPath) then
    exit;
  AppDir := ExpandConstant('{app}');
  NewPath := ';' + OrigPath + ';';
  P := Pos(';' + Uppercase(AppDir) + ';', Uppercase(NewPath));
  while P > 0 do
  begin
    Delete(NewPath, P, Length(AppDir) + 1);
    P := Pos(';' + Uppercase(AppDir) + ';', Uppercase(NewPath));
  end;
  if (Length(NewPath) > 0) and (NewPath[1] = ';') then
    Delete(NewPath, 1, 1);
  if (Length(NewPath) > 0) and (NewPath[Length(NewPath)] = ';') then
    Delete(NewPath, Length(NewPath), 1);
  if NewPath <> OrigPath then
    RegWriteExpandStringValue(HKEY_CURRENT_USER, 'Environment', 'Path', NewPath);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
    RemoveAppFromUserPath();
end;
