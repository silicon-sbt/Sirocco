; Sirocco 安装程序（Inno Setup 6）
; 由 scripts/build_release.py 调用：ISCC.exe /DStage=... /DVersion=... /DOutputDir=... /DSetupName=... /DIconFile=... installer\Sirocco.iss

#ifndef Stage
  #define Stage "C:\SiroccoBuild\stage-full"
#endif
#ifndef Version
  #define Version "0.2.0"
#endif
#ifndef OutputDir
  #define OutputDir "C:\SiroccoBuild\out"
#endif
#ifndef SetupName
  #define SetupName "Sirocco-Setup-" + Version
#endif
#ifndef IconFile
  #define IconFile "C:\SiroccoBuild\icon.ico"
#endif

[Setup]
AppId={{B3E7B2C4-6A1D-4F5E-9C8B-7D2E4A6F1C90}
AppName=Sirocco
AppVersion={#Version}
AppVerName=Sirocco {#Version}
AppPublisher=silicon-sbt
AppPublisherURL=https://github.com/silicon-sbt/Sirocco
AppSupportURL=https://github.com/silicon-sbt/Sirocco/issues
AppUpdatesURL=https://github.com/silicon-sbt/Sirocco/releases
AppCopyright=Copyright (C) silicon-sbt · GPL-3.0
DefaultDirName={localappdata}\Programs\Sirocco
DefaultGroupName=Sirocco
DisableDirPage=yes
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir={#OutputDir}
OutputBaseFilename={#SetupName}
SetupIconFile={#IconFile}
UninstallDisplayIcon={app}\Sirocco.exe
LicenseFile={#Stage}\LICENSE
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
SetupLogging=yes
VersionInfoVersion=0.2.0.0
VersionInfoProductName=Sirocco
VersionInfoProductVersion={#Version}
VersionInfoDescription=Sirocco 主机加速器 安装程序

[Languages]
Name: "chinesesimplified"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加任务："

[Files]
Source: "{#Stage}\*"; DestDir: "{app}"; Excludes: "config.yaml,data\*,logs\*,run\*,*.log"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Sirocco"; Filename: "{app}\Sirocco.exe"; WorkingDir: "{app}"
Name: "{group}\卸载 Sirocco"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Sirocco"; Filename: "{app}\Sirocco.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\Sirocco.exe"; Description: "启动 Sirocco"; WorkingDir: "{app}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}\logs"
Type: filesandordirs; Name: "{app}\run"
Type: filesandordirs; Name: "{app}\sirocco"
Type: filesandordirs; Name: "{app}\runtime"
Type: filesandordirs; Name: "{app}\core"
Type: filesandordirs; Name: "{app}\ui"
Type: filesandordirs; Name: "{app}\tools"
Type: filesandordirs; Name: "{app}\__pycache__"

[Code]
function IsNpcapInstalled(): Boolean;
begin
  Result := FileExists(ExpandConstant('{sys}\Npcap\wpcap.dll')) or FileExists(ExpandConstant('{sys}\wpcap.dll'));
end;

function IsWebView2Installed(): Boolean;
begin
  Result := RegKeyExists(HKLM, 'SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}') or
            RegKeyExists(HKLM, 'SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}') or
            RegKeyExists(HKCU, 'Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}');
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  m: String;
begin
  if CurStep = ssPostInstall then
  begin
    if not IsNpcapInstalled() then
    begin
      Log('Sirocco: Npcap not found');
      m := '未检测到 Npcap。主机加速需要 Npcap 抓包驱动（不随 Sirocco 分发）。' + #13#10 +
           '请安装 Npcap：https://npcap.com/#download' + #13#10 +
           '装好后重新启动 Sirocco 即可。';
      if not WizardSilent then MsgBox(m, mbInformation, MB_OK);
    end;
    if not IsWebView2Installed() then
    begin
      Log('Sirocco: WebView2 Runtime not found');
      m := '未检测到 WebView2 Runtime。' + #13#10 +
           'Windows 11 通常已自带；如缺失请安装：' + #13#10 +
           'https://developer.microsoft.com/microsoft-edge/webview2/';
      if not WizardSilent then MsgBox(m, mbInformation, MB_OK);
    end;
    if not FileExists(ExpandConstant('{app}\core\mihomo.exe')) then
    begin
      Log('Sirocco: core not bundled (lite installer)');
      m := '这个安装包未内置代理内核（mihomo / geodata）。' + #13#10 +
           '首次启动 Sirocco 后，按「首次设置」或到设置页在线下载内核即可（需要联网）。';
      if not WizardSilent then MsgBox(m, mbInformation, MB_OK);
    end;
  end;
end;
