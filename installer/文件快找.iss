; 文件快找 · 安装程序脚本（Inno Setup 6）
;
; 编译：ISCC.exe installer\文件快找.iss
; 产物：dist\FileFinder-2.2.2-setup.exe
;
; 设计取向：
;   - 默认装给当前用户（%LOCALAPPDATA%\Programs\FileFinder），不弹 UAC，没有管理员权限也能装
;   - 开始菜单建「文件快找」文件夹，里面是程序本体和卸载入口
;   - 卸载时问一句要不要连索引数据一起删（默认保留）

#define AppName "文件快找"
#define AppNameEn "FileFinder"
#define AppVersion "2.2.2"
#define AppExe "文件快找.exe"
#define AppPublisher "贾立冬"
#define AppURL "https://github.com/sjnxm1107/FileFinder"

[Setup]
AppId={{6D3F2A91-84C7-4B52-9E1D-7A0C5B3E8F24}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL={#AppURL}
AppSupportURL={#AppURL}/issues
AppUpdatesURL={#AppURL}/releases
DefaultDirName={autopf}\{#AppNameEn}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
LicenseFile=..\LICENSE
OutputDir=..\dist
OutputBaseFilename={#AppNameEn}-{#AppVersion}-setup
SetupIconFile=..\icon.ico
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
; 不弹语言选择对话框：中文系统直接用中文，其他系统用英文
ShowLanguageDialog=no
PrivilegesRequired=lowest
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName} {#AppVersion}
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
VersionInfoVersion=2.2.2.0
VersionInfoCompany={#AppPublisher}
VersionInfoDescription={#AppName} 安装程序
VersionInfoProductName={#AppNameEn}
VersionInfoProductVersion={#AppVersion}

[Languages]
Name: "chs"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "..\dist\{#AppExe}"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\README.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"; IconFilename: "{app}\{#AppExe}"; Comment: "本地文件检索"
Name: "{group}\{cm:UninstallProgram,{#AppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; IconFilename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[Code]
const
  WEBVIEW2_GUID = '{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';

function WebView2Installed(): Boolean;
begin
  Result :=
    RegKeyExists(HKEY_LOCAL_MACHINE, 'SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\' + WEBVIEW2_GUID) or
    RegKeyExists(HKEY_LOCAL_MACHINE, 'SOFTWARE\Microsoft\EdgeUpdate\Clients\' + WEBVIEW2_GUID) or
    RegKeyExists(HKEY_CURRENT_USER, 'SOFTWARE\Microsoft\EdgeUpdate\Clients\' + WEBVIEW2_GUID);
end;

procedure InitializeWizard();
begin
  if not WebView2Installed() then
    MsgBox('这台电脑上没有检测到 Microsoft WebView2 Runtime。' + #13#10 + #13#10 +
           '文件快找的窗口依赖它。Win11 和近两年的 Win10 都自带；' + #13#10 +
           '如果没有，装完之后程序会提示你去微软官方页面下载。' + #13#10 + #13#10 +
           '安装可以继续。', mbInformation, MB_OK);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DataDir: String;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    DataDir := ExpandConstant('{localappdata}\FileFinder');
    if DirExists(DataDir) then
      if SuppressibleMsgBox('要同时删除索引数据吗？' + #13#10 + #13#10 + DataDir + #13#10 + #13#10 +
                '里面是扫描出来的文件索引（几十万条，约 100MB）和你的设置。' + #13#10 +
                '选「否」会保留：以后重装可以直接用，不用重新扫一遍。',
                mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES then
        DelTree(DataDir, True, True, True);
  end;
end;
