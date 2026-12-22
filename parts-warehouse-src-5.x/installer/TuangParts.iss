; TuangParts 安装包（Inno Setup 6）。由 build.py 调 ISCC 编译：
;   ISCC /DVERSION=4.0.2 TuangParts.iss   → out\TuangParts-<版本>-Setup.exe
; 源文件是 build.py 准备好的 payload\（dist\TuangParts + 干净的 data\settings.json）。
; 静默升级（应用内更新用）：Setup.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CLOSEAPPLICATIONS /DIR="<安装目录>"

#ifndef VERSION
  #define VERSION "0.0.0"
#endif
#define AppName "TuangParts"
#define OldKey "Software\Microsoft\Windows\CurrentVersion\Uninstall\TuangParts"

[Setup]
; AppId 定下就不能改，否则升级会被当成另一个程序
AppId={{6F2C9B1E-3D4A-4E8B-9C21-7A5D0E4B8F13}
AppName={#AppName}
AppVersion={#VERSION}
AppVerName={#AppName} {#VERSION}
AppPublisher=Tuang
VersionInfoVersion={#VERSION}.0
VersionInfoProductName={#AppName}
VersionInfoDescription={#AppName} 元器件仓库 安装程序
VersionInfoCompany=Tuang
; 按用户安装，不要管理员权限；{autopf} 此时是 %LOCALAPPDATA%\Programs
PrivilegesRequired=lowest
DefaultDirName={code:DefaultDir}
DisableProgramGroupPage=yes
DisableDirPage=auto
UsePreviousAppDir=yes
SourceDir=payload
OutputDir=..\out
OutputBaseFilename={#AppName}-{#VERSION}-Setup
SetupIconFile=..\app.ico
UninstallDisplayIcon={app}\TuangParts.exe
UninstallDisplayName={#AppName} {#VERSION}
WizardStyle=modern
Compression=lzma2/ultra64
SolidCompression=yes
CloseApplications=yes
RestartApplications=no
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "chs"; MessagesFile: "..\ChineseSimplified.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
; 旧版 _internal 整个换掉，避免残留旧库；uninstall.exe 是旧自制安装器留下的
Type: filesandordirs; Name: "{app}\_internal"
Type: files; Name: "{app}\uninstall.exe"

[Files]
Source: "*"; DestDir: "{app}"; Excludes: "data\*"; Flags: ignoreversion recursesubdirs createallsubdirs
; data 只在首次安装时放进去，升级不覆盖，卸载默认不删
Source: "data\*"; DestDir: "{app}\data"; Flags: onlyifdoesntexist uninsneveruninstall recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\TuangParts.exe"; WorkingDir: "{app}"; Comment: "TuangParts 元器件仓库"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\TuangParts.exe"; WorkingDir: "{app}"; Comment: "TuangParts 元器件仓库"; Tasks: desktopicon

[Run]
Filename: "{app}\TuangParts.exe"; WorkingDir: "{app}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}\logs"

[Code]
// 旧自制安装器把目录登记在 HKCU\...\Uninstall\TuangParts；第一次换成 Inno 时沿用那个目录
function DefaultDir(Param: String): String;
var
  Old: String;
begin
  if RegQueryStringValue(HKCU, '{#OldKey}', 'InstallLocation', Old) and (Old <> '') then
    Result := Old
  else
    Result := ExpandConstant('{autopf}\{#AppName}');
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
    RegDeleteKeyIncludingSubkeys(HKCU, '{#OldKey}');
end;

function AppRunning(): Boolean;
var
  Locator, Wmi, Procs: Variant;
  Exe: String;
begin
  Result := False;
  try
    Locator := CreateOleObject('WbemScripting.SWbemLocator');
    Wmi := Locator.ConnectServer('.', 'root\CIMV2');
    // 只认本安装目录里的那个 exe，别处（便携版/另一份安装）在跑不拦
    Exe := ExpandConstant('{app}\TuangParts.exe');
    StringChangeEx(Exe, '\', '\\', True);
    StringChangeEx(Exe, '''', '\''', True);
    Procs := Wmi.ExecQuery('SELECT ProcessId FROM Win32_Process WHERE ExecutablePath = ''' + Exe + '''');
    Result := Procs.Count > 0;
  except
  end;
end;

function InitializeUninstall(): Boolean;
begin
  Result := True;
  // 静默卸载时消息框被压掉、会返回默认的「重试」，不能进循环
  while Result and not UninstallSilent() and AppRunning() do
    Result := MsgBox('TuangParts 正在运行，请先关闭它再卸载。' #13#10 '关好后点「重试」。',
                     mbError, MB_RETRYCANCEL) = IDRETRY;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if (CurUninstallStep = usPostUninstall) and not UninstallSilent() and DirExists(ExpandConstant('{app}\data')) then
    if MsgBox('程序已卸载。是否同时删除安装目录里的库存数据（data 文件夹）？' #13#10#13#10
              '选「否」会保留数据，以后重装可直接用。' #13#10
              '（如果在设置里把数据路径改到了别处，那里的数据不受影响。）',
              mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
      DelTree(ExpandConstant('{app}'), True, True, True);
end;
