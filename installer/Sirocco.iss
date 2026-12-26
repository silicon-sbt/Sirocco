; Sirocco 安装程序（Inno Setup 6）
; 由 scripts/build_release.py 调用：ISCC.exe /DStage=... /DVersion=... /DOutputDir=... /DSetupName=... /DIconFile=... installer\Sirocco.iss

#ifndef Stage
  #define Stage "C:\SiroccoBuild\stage-full"
#endif
#ifndef Version
  #define Version "0.2.2"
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
; WebView2 Evergreen Bootstrapper（微软允许随应用分发；由 build_release.py 缓存并传入）
#ifndef WebView2Setup
  #define WebView2Setup "C:\SiroccoBuild\cache\MicrosoftEdgeWebview2Setup.exe"
#endif
; Npcap 官方安装包地址（免费版许可不允许随包分发，安装时按需从 npcap.com 下载）
#ifndef NpcapUrl
  #define NpcapUrl "https://npcap.com/dist/npcap-1.90.exe"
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
VersionInfoVersion=0.2.2.0
VersionInfoProductName=Sirocco
VersionInfoProductVersion={#Version}
VersionInfoDescription=Sirocco 主机加速器 安装程序

[Languages]
Name: "chinesesimplified"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加任务："

[Files]
Source: "{#Stage}\*"; DestDir: "{app}"; Excludes: "config.yaml,data\*,logs\*,run\*,*.log"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#WebView2Setup}"; DestDir: "{tmp}"; Flags: deleteafterinstall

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
#ifdef ForceMissing
  Result := False;
#else
  Result := FileExists(ExpandConstant('{sys}\Npcap\wpcap.dll')) or FileExists(ExpandConstant('{sys}\wpcap.dll'));
#endif
end;

function IsWebView2Installed(): Boolean;
begin
#ifdef ForceMissing
  Result := False;
#else
  Result := RegKeyExists(HKLM, 'SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}') or
            RegKeyExists(HKLM, 'SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}') or
            RegKeyExists(HKCU, 'Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}');
#endif
end;

function DownloadFile(const Url, Dest: String): Boolean;
var
  Params: String;
  Rc: Integer;
begin
  Result := False;
  Params := '-NoProfile -NonInteractive -Command "try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -UseBasicParsing -Uri ''' + Url + ''' -OutFile ''' + Dest + ''' -TimeoutSec 180; exit 0 } catch { exit 1 }"';
  if not Exec('powershell.exe', Params, '', SW_HIDE, ewWaitUntilTerminated, Rc) then
    Exit;
  Result := (Rc = 0) and FileExists(Dest);
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  m: String;
  wv2: String;
  npcapPath: String;
  Rc: Integer;
begin
  if CurStep = ssPostInstall then
  begin
    { ---- WebView2 Runtime：随安装包带的微软 Evergreen Bootstrapper；缺失时静默安装（需联网） ---- }
    if not IsWebView2Installed() then
    begin
      Log('Sirocco: WebView2 Runtime not found - running bundled bootstrapper silently');
      wv2 := ExpandConstant('{tmp}\MicrosoftEdgeWebview2Setup.exe');
      if FileExists(wv2) then
      begin
        Exec(wv2, '/silent /install', '', SW_HIDE, ewWaitUntilTerminated, Rc);
        Log(Format('Sirocco: WebView2 bootstrapper exit=%d', [Rc]));
      end;
      if IsWebView2Installed() then
        Log('Sirocco: WebView2 installed OK')
      else
      begin
        Log('Sirocco: WebView2 still missing after bootstrapper');
        if not WizardSilent then
        begin
          m := 'WebView2 Runtime 未安装成功（需要联网）。' + #13#10 +
               '请手动安装后重新运行 Sirocco：' + #13#10 +
               'https://developer.microsoft.com/microsoft-edge/webview2/';
          MsgBox(m, mbInformation, MB_OK);
        end;
      end;
    end;

    { ---- Npcap：免费版许可不允许随包分发、也没有静默安装参数；自动下载官方安装包并拉起安装向导 ---- }
    if not IsNpcapInstalled() then
    begin
      Log('Sirocco: Npcap not found');
      if not WizardSilent then
      begin
        m := '未检测到 Npcap —— 主机加速的抓帧 / 注入依赖它（免费版许可不允许随 Sirocco 分发）。' + #13#10#13#10 +
             '现在从 npcap.com 下载官方安装包并启动安装向导吗？' + #13#10 +
             '（需要联网；会弹 UAC 提权，按提示点 Install 即可，装完自动继续）';
        if MsgBox(m, mbConfirmation, MB_YESNO) = IDYES then
        begin
          npcapPath := ExpandConstant('{tmp}\npcap-setup.exe');
          if DownloadFile('{#NpcapUrl}', npcapPath) then
          begin
            Log('Sirocco: launching Npcap installer');
            ShellExec('open', npcapPath, '', '', SW_SHOWNORMAL, ewWaitUntilTerminated, Rc);
            Log(Format('Sirocco: Npcap installer exit=%d', [Rc]));
          end
          else
          begin
            Log('Sirocco: Npcap download failed');
            MsgBox('下载 Npcap 安装包失败（网络问题？）。' + #13#10 +
                   '请手动到 https://npcap.com/#download 下载安装。', mbInformation, MB_OK);
          end;
        end;
      end;
      if IsNpcapInstalled() then
        Log('Sirocco: Npcap installed OK')
      else
      begin
        Log('Sirocco: Npcap still not installed');
        if not WizardSilent then
        begin
          m := 'Npcap 仍未安装。装好 Npcap 后才能启动加速；' + #13#10 +
               '也可以在 Sirocco 的「首次设置」页点「一键下载并安装 Npcap」。';
          MsgBox(m, mbInformation, MB_OK);
        end;
      end;
    end;

    { ---- lite 安装包：不含 mihomo 内核 ---- }
    if not FileExists(ExpandConstant('{app}\core\mihomo.exe')) then
    begin
      Log('Sirocco: core not bundled (lite installer)');
      m := '这个安装包未内置代理内核（mihomo / geodata）。' + #13#10 +
           '首次启动 Sirocco 后，按「首次设置」或到设置页在线下载内核即可（需要联网）。';
      if not WizardSilent then MsgBox(m, mbInformation, MB_OK);
    end;
  end;
end;
