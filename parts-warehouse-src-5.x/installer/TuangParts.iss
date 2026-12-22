; 沿用原版安装标识、路径和快捷方式。只分发明确收集的程序文件。
#ifndef VERSION
  #define VERSION "5.2.9"
#endif
#ifndef Stage
  #error "请先执行 python installer/build.py"
#endif
#define Product "TuangParts"

[Setup]
#ifdef UpgradeTest
AppId=TuangPartsUpgradeTest
UsePreviousAppDir=no
Uninstallable=no
CreateUninstallRegKey=no
SetupMutex=TuangPartsUpgradeTest
#else
UsePreviousAppDir=yes
SetupMutex=TuangPartsSetup
AppId={{6F2C9B1E-3D4A-4E8B-9C21-7A5D0E4B8F13}
#endif
AppName={#Product}
AppVersion={#VERSION}
AppVerName={#Product} {#VERSION}
VersionInfoVersion={#VERSION}.0
VersionInfoProductName={#Product}
VersionInfoDescription=TuangParts 元件库存与项目备料
PrivilegesRequired=lowest
DefaultDirName={localappdata}\Programs\TuangParts
DisableProgramGroupPage=yes
DisableDirPage=auto
OutputDir=out
OutputBaseFilename=TuangParts-{#VERSION}-Setup
SetupIconFile=app.ico
UninstallDisplayIcon={app}\TuangParts.exe
UninstallDisplayName={#Product} {#VERSION}
WizardStyle=modern
Compression=lzma2/normal
SolidCompression=yes
CloseApplications=yes
RestartApplications=no
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "chs"; MessagesFile: "ChineseSimplified.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "{#Stage}\LegacyMcp.exe"; Flags: dontcopy
Source: "{#Stage}\*"; Excludes: "\TuangParts-MCP.exe,\LegacyMcp.exe"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#Stage}\TuangParts-MCP.exe"; DestDir: "{app}"; Flags: ignoreversion; Check: InstallRelay

[UninstallDelete]
Type: files; Name: "{app}\.tuangparts-mcp.lock"

#ifndef UpgradeTest

[Icons]
Name: "{autoprograms}\{#Product}"; Filename: "{app}\TuangParts.exe"; WorkingDir: "{app}"
Name: "{autoprograms}\{#Product} 工具\局域网好友服务"; Filename: "{app}\启动好友服务.exe"; WorkingDir: "{app}"
Name: "{autoprograms}\{#Product} 工具\使用说明"; Filename: "{app}\使用说明.html"; WorkingDir: "{app}"; Check: FileExists(ExpandConstant('{app}\使用说明.html'))
Name: "{autodesktop}\{#Product}"; Filename: "{app}\TuangParts.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\TuangParts.exe"; WorkingDir: "{app}"; Description: "{cm:LaunchProgram,{#Product}}"; Flags: nowait postinstall skipifsilent
#endif

[Code]
var
  Lease: Integer;

function OpenLease(Name: String; Access, Share, Security, Creation, Flags, Template: LongWord): Integer;
  external 'CreateFileW@kernel32.dll stdcall';
function CloseLease(Handle: Integer): Boolean;
  external 'CloseHandle@kernel32.dll stdcall';

procedure ReleaseLease;
begin
  if Lease > 0 then CloseLease(Lease);
  Lease := 0;
end;

// Only the relay's independent protocol version changes when the relay itself changes.
function InstallRelay: Boolean;
var
  Version: String;
begin
  Result := not GetVersionNumbersString(ExpandConstant('{app}\TuangParts-MCP.exe'), Version)
            or (Version <> '1.0.0.0');
end;

procedure ReleaseLegacy(const Path: String);
var
  Hash: String;
  ExitCode: Integer;
begin
  // Only the known 5.2.4 and 5.2.5 read-only stdin readers lack a relay.
  Hash := Uppercase(GetSHA256OfFile(Path));
  if (Hash <> 'A99D90C657586B437B3DD917C3C940A66F25EEE3844870EEC6A46B8C5CF9AD54') and
     (Hash <> 'ED7B592C8A3B7EA840DDB2D30C59195B76789C2E6F3E31148F416ACDFF769CAA') then exit;
  ExtractTemporaryFile('LegacyMcp.exe');
  Log('Releasing idle legacy TuangParts MCP connections in the target directory');
  Exec(ExpandConstant('{tmp}\LegacyMcp.exe'), '"' + Path + '"', ExpandConstant('{tmp}'),
       SW_HIDE, ewWaitUntilTerminated, ExitCode);
end;

function ExistingVersion: String;
var
  Path, Version: String;
begin
  Result := '';
  Path := ExpandConstant('{app}\TuangParts.exe');
  if not GetVersionNumbersString(Path, Version) then exit;
  // 5.2.7 的字符串版本正确，数字资源误沿用了 5.2.6。只修正这一个已发布的程序。
  if Version = '5.2.6.0' then begin
    try
      if Uppercase(GetSHA256OfFile(Path)) = 'A1B0C6F07ED84B231DB8DD649BCC597F8C7E6599D43F031F88303531FEC1D526' then
        Version := '5.2.7.0';
    except
      Log('Could not identify the legacy build. Using its numeric version.');
    end;
  end;
  if Copy(Version, Length(Version)-1, 2) = '.0' then
    SetLength(Version, Length(Version)-2);
  Result := Version;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Path, Previous: String;
  I: Integer;
begin
  ReleaseLease;
  Result := '';
  Previous := ExistingVersion;
  if Previous <> '' then Log('TuangParts upgrade ' + Previous + ' -> {#VERSION}');
  Path := ExpandConstant('{app}\TuangParts-MCP.exe');
  if not FileExists(Path) then exit;
  WizardForm.PreparingLabel.Caption := '正在等待本机查料完成，随后将自动继续…';
  WizardForm.PreparingLabel.Update;
  for I := 1 to 150 do begin
    Lease := OpenLease(ExpandConstant('{app}\.tuangparts-mcp.lock'), $80000000,
                       0, 0, 4, $80, 0);
    if Lease > 0 then break;
    if DLLGetLastError <> 32 then break;
    Sleep(100);
  end;
  if Lease <= 0 then begin
    Result := '暂时无法更新本机查料程序。请等查询完成，并确认安装目录可写后重试。';
    exit;
  end;
  Log('TuangParts MCP workers drained');
  if InstallRelay then ReleaseLegacy(Path);
  WizardForm.PreparingLabel.Caption := '正在检查需要更新的程序文件…';
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then ReleaseLease;
end;

procedure ShowUpgradeSummary;
var
  Version, Summary: String;
begin
  Version := ExistingVersion;
  if Version = '' then exit;
  if Version = '{#VERSION}' then
    Summary := '重新安装 TuangParts {#VERSION}'
  else
    Summary := 'TuangParts  ' + Version + '  →  {#VERSION}';
  if Pos(ExpandConstant('{app}'), WizardForm.ReadyMemo.Text) = 0 then
    Summary := Summary + #13#10 + ExpandConstant('{app}');
  Summary := Summary + #13#10#13#10 + '保留原仓库、设置和查料授权。请先保存工作并关闭桌面窗口。';
  if FileExists(ExpandConstant('{app}\TuangParts-MCP.exe')) then begin
    if InstallRelay then
      Summary := Summary + #13#10 + '旧版后台查料将断开一次。若旧会话无法查料，请重新连接。'
    else
      Summary := Summary + #13#10 + '安装时会等待查料完成，无需关闭 Codex。';
  end;
  WizardForm.ReadyMemo.Text := Summary + #13#10#13#10 + WizardForm.ReadyMemo.Text;
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if CurPageID < wpPreparing then ReleaseLease;
  if CurPageID = wpReady then ShowUpgradeSummary;
end;

procedure DeinitializeSetup;
begin
  ReleaseLease;
end;
