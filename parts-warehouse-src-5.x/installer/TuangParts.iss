; 沿用原版安装标识、路径和快捷方式。只分发明确收集的程序文件。
#ifndef VERSION
  #define VERSION "5.2.4"
#endif
#ifndef Stage
  #error "请先执行 python installer/build.py"
#endif
#define Product "TuangParts"

[Setup]
AppId={{6F2C9B1E-3D4A-4E8B-9C21-7A5D0E4B8F13}
AppName={#Product}
AppVersion={#VERSION}
AppVerName={#Product} {#VERSION}
VersionInfoVersion={#VERSION}.0
VersionInfoProductName={#Product}
VersionInfoDescription=TuangParts 元件库存与项目备料
PrivilegesRequired=lowest
DefaultDirName={localappdata}\Programs\TuangParts
DisableProgramGroupPage=yes
DisableDirPage=no
UsePreviousAppDir=yes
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
Source: "{#Stage}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#Product}"; Filename: "{app}\TuangParts.exe"; WorkingDir: "{app}"
Name: "{autoprograms}\{#Product} 工具\局域网好友服务"; Filename: "{app}\启动好友服务.exe"; WorkingDir: "{app}"
Name: "{autoprograms}\{#Product} 工具\使用说明"; Filename: "{app}\使用说明.html"; WorkingDir: "{app}"; Check: FileExists(ExpandConstant('{app}\使用说明.html'))
Name: "{autodesktop}\{#Product}"; Filename: "{app}\TuangParts.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\TuangParts.exe"; WorkingDir: "{app}"; Description: "{cm:LaunchProgram,{#Product}}"; Flags: nowait postinstall skipifsilent
