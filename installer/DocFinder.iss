; DocFinder Inno Setup 6 安装脚本
; 编译方式：python scripts/build_installer.py

#define MyAppName "DocFinder"
#define MyAppVersion "3.0.0"
#define MyAppPublisher "CXB"
#define MyAppURL "https://github.com/eliopi614/DocFinder"
#define MyAppExeName "DocFinder.exe"

#ifndef StagingDir
  #define StagingDir "..\build\installer_staging"
#endif
#ifndef OutputDirPath
  #define OutputDirPath "..\dist\installer"
#endif

[Setup]
AppId={{8E9B3B2D-7F61-4C5E-9A14-4C93B72A5E29}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} V{#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}
DefaultDirName={localappdata}\Programs\{#MyAppName}
DefaultGroupName={#MyAppName}
AllowNoIcons=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir={#OutputDirPath}
OutputBaseFilename=DocFinder-Setup-V{#MyAppVersion}
SetupIconFile={#StagingDir}\docfinder.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2/normal
SolidCompression=yes
WizardStyle=modern
AlwaysShowComponentsList=yes
DisableProgramGroupPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UsePreviousAppDir=yes
UsePreviousSetupType=yes
UsePreviousTasks=yes
CloseApplications=yes

[Languages]
Name: "chinesesimplified"; MessagesFile: "compiler:Default.isl"

[LangOptions]
LanguageName=简体中文
LanguageID=$0804
LanguageCodePage=936

[Messages]
SetupAppTitle=安装程序
SetupWindowTitle=安装程序 - %1
UninstallAppTitle=卸载程序
UninstallAppFullTitle=卸载 %1
InformationTitle=信息
ConfirmTitle=确认
ErrorTitle=错误
SetupLdrStartupMessage=即将安装 %1。是否继续？
LdrCannotCreateTemp=无法创建临时文件，安装已中止
LdrCannotExecTemp=无法运行临时文件，安装已中止
SetupFileMissing=安装目录中缺少文件 %1。请修复问题或重新获取安装包。
SetupFileCorrupt=安装文件已损坏，请重新获取安装包。
SetupFileCorruptOrWrongVer=安装文件已损坏，或与此版本的安装程序不兼容。请重新获取安装包。
LastErrorMessage=%1。%n%n错误 %2：%3
InvalidParameter=命令行参数无效：%n%n%1
SetupAlreadyRunning=安装程序已在运行。
WindowsVersionNotSupported=此程序不支持当前的 Windows 版本。
OnlyOnTheseArchitectures=此程序仅支持以下处理器架构的 Windows：%n%n%1
AdminPrivilegesRequired=请使用管理员账户运行安装程序。
SetupAppRunningError=检测到 %1 正在运行。%n%n请关闭所有实例，然后单击「确定」继续，或单击「取消」退出。
UninstallAppRunningError=检测到 %1 正在运行。%n%n请关闭所有实例，然后单击「确定」继续，或单击「取消」退出。
PrivilegesRequiredOverrideTitle=选择安装范围
PrivilegesRequiredOverrideInstruction=请选择安装范围
PrivilegesRequiredOverrideText1=可以为所有用户安装 %1（需要管理员权限），也可以仅为当前用户安装。
PrivilegesRequiredOverrideText2=可以仅为当前用户安装 %1，也可以为所有用户安装（需要管理员权限）。
PrivilegesRequiredOverrideAllUsers=为所有用户安装(&A)
PrivilegesRequiredOverrideAllUsersRecommended=为所有用户安装（推荐）(&A)
PrivilegesRequiredOverrideCurrentUser=仅为当前用户安装(&M)
PrivilegesRequiredOverrideCurrentUserRecommended=仅为当前用户安装（推荐）(&M)
ExitSetupTitle=退出安装
ExitSetupMessage=安装尚未完成。您可以稍后重新运行安装程序。%n%n是否退出安装？
AboutSetupMenuItem=关于安装程序(&A)…
AboutSetupTitle=关于安装程序
AboutSetupMessage=%1 版本 %2%n%3%n%n%1 主页：%n%4
ButtonBack=< 上一步(&B)
ButtonNext=下一步(&N) >
ButtonInstall=安装(&I)
ButtonOK=确定
ButtonCancel=取消
ButtonYes=是(&Y)
ButtonYesToAll=全部选是(&A)
ButtonNo=否(&N)
ButtonNoToAll=全部选否(&O)
ButtonFinish=完成(&F)
ButtonBrowse=浏览(&B)…
ButtonWizardBrowse=浏览(&R)…
ButtonNewFolder=新建文件夹(&M)
ClickNext=单击「下一步」继续，或单击「取消」退出安装。
BrowseDialogTitle=浏览文件夹
BrowseDialogLabel=请选择一个文件夹，然后单击「确定」。
NewFolderName=新建文件夹
WelcomeLabel1=欢迎使用 [name] 安装向导
WelcomeLabel2=此向导将把 [name/ver] 安装到您的电脑。%n%n建议先关闭其他应用程序。
WizardSelectDir=选择安装位置
SelectDirDesc=请选择 [name] 的安装位置。
SelectDirLabel3=安装程序将把 [name] 安装到以下文件夹。
SelectDirBrowseLabel=单击「下一步」继续。如需更改位置，请单击「浏览」。
DiskSpaceGBLabel=至少需要 [gb] GB 可用磁盘空间。
DiskSpaceMBLabel=至少需要 [mb] MB 可用磁盘空间。
CannotInstallToNetworkDrive=无法安装到网络驱动器。
CannotInstallToUNCPath=无法安装到 UNC 路径。
InvalidPath=请输入含盘符的完整路径（例如 C:\APP），或 UNC 路径（例如 \\server\share）。
InvalidDrive=所选驱动器或网络共享不存在或无法访问，请另选位置。
DiskSpaceWarningTitle=磁盘空间不足
DiskSpaceWarning=安装至少需要 %1 KB 可用空间，所选驱动器仅剩 %2 KB。%n%n是否继续？
DirNameTooLong=文件夹名称或路径过长。
InvalidDirName=文件夹名称无效。
BadDirName32=文件夹名称不能包含以下字符：%n%n%1
DirExistsTitle=文件夹已存在
DirExists=以下文件夹已存在：%n%n%1%n%n是否仍安装到此文件夹？
DirDoesntExistTitle=文件夹不存在
DirDoesntExist=以下文件夹不存在：%n%n%1%n%n是否创建此文件夹？
WizardSelectComponents=选择组件
SelectComponentsDesc=请选择需要安装的组件。
SelectComponentsLabel2=请选择需要安装的组件，然后单击「下一步」。
FullInstallation=完整安装
CompactInstallation=精简安装
CustomInstallation=自定义安装
NoUninstallWarningTitle=组件已安装
NoUninstallWarning=以下组件已安装：%n%n%1%n%n取消勾选后，已安装的组件会保留。%n%n是否继续？
ComponentsDiskSpaceGBLabel=当前所选组件至少需要 [gb] GB 磁盘空间。
ComponentsDiskSpaceMBLabel=当前所选组件至少需要 [mb] MB 磁盘空间。
WizardSelectTasks=选择附加任务
SelectTasksDesc=请选择需要执行的附加任务。
SelectTasksLabel2=请选择安装 [name] 时要执行的附加任务，然后单击「下一步」。
WizardReady=准备安装
ReadyLabel1=安装程序已准备好在您的电脑上安装 [name]。
ReadyLabel2a=单击「安装」开始安装，或单击「上一步」检查或更改设置。
ReadyLabel2b=单击「安装」开始安装。
ReadyMemoDir=安装位置：
ReadyMemoType=安装类型：
ReadyMemoComponents=所选组件：
ReadyMemoTasks=附加任务：
WizardPreparing=正在准备安装
PreparingDesc=正在准备安装 [name]。
PreviousInstallNotCompleted=先前的安装或卸载尚未完成。请重新启动电脑，然后重新运行安装程序。
CannotContinue=无法继续安装，请单击「取消」退出。
ApplicationsFound=以下应用程序正在使用待更新的文件。建议允许安装程序自动关闭这些应用程序。
ApplicationsFound2=以下应用程序正在使用待更新的文件。建议允许安装程序关闭它们，安装完成后将尝试重新打开。
CloseApplications=自动关闭应用程序(&A)
DontCloseApplications=保持应用程序运行(&D)
ErrorCloseApplications=无法自动关闭所有应用程序。请先关闭正在使用待更新文件的应用程序。
PrepareToInstallNeedsRestart=安装前需要重新启动电脑。重新启动后，请再次运行安装程序。%n%n是否立即重新启动？
WizardInstalling=正在安装
InstallingLabel=正在安装 [name]，请稍候。
FinishedHeadingLabel=[name] 安装完成
FinishedLabelNoIcons=[name] 已安装到您的电脑。
FinishedLabel=[name] 已安装完成。您可以通过快捷方式启动程序。
ClickFinish=单击「完成」退出安装程序。
FinishedRestartLabel=需要重新启动电脑才能完成 [name] 的安装。是否立即重新启动？
FinishedRestartMessage=需要重新启动电脑才能完成 [name] 的安装。%n%n是否立即重新启动？
YesRadio=是，立即重新启动(&Y)
NoRadio=否，稍后重新启动(&N)
RunEntryExec=运行 %1
RunEntryShellExec=查看 %1
SetupAborted=安装未完成。%n%n请修复问题后重新运行安装程序。
AbortRetryIgnoreSelectAction=选择操作
AbortRetryIgnoreRetry=重试(&T)
AbortRetryIgnoreIgnore=忽略错误并继续(&I)
AbortRetryIgnoreCancel=取消安装
RetryCancelSelectAction=选择操作
RetryCancelRetry=重试(&T)
RetryCancelCancel=取消
StatusClosingApplications=正在关闭应用程序…
StatusCreateDirs=正在创建文件夹…
StatusExtractFiles=正在解压文件…
StatusCreateIcons=正在创建快捷方式…
StatusCreateIniEntries=正在写入配置文件…
StatusCreateRegistryEntries=正在写入注册表…
StatusRegisterFiles=正在注册文件…
StatusSavingUninstall=正在保存卸载信息…
StatusRunProgram=正在完成安装…
StatusRestartingApplications=正在重新打开应用程序…
StatusRollback=正在撤销更改…
ErrorCreatingDir=无法创建文件夹「%1」
ErrorExecutingProgram=无法运行文件：%n%1
ErrorRegOpenKey=无法打开注册表项：%n%1\%2
ErrorRegCreateKey=无法创建注册表项：%n%1\%2
ErrorRegWriteKey=无法写入注册表项：%n%1\%2
SourceIsCorrupted=源文件已损坏
SourceDoesntExist=源文件「%1」不存在
FileAbortRetryIgnoreSkipNotRecommended=跳过此文件（不建议）(&S)
FileAbortRetryIgnoreIgnoreNotRecommended=忽略错误并继续（不建议）(&I)
ExistingFileReadOnly2=现有文件为只读，无法替换。
ExistingFileReadOnlyRetry=清除只读属性后重试(&R)
ExistingFileReadOnlyKeepExisting=保留现有文件(&K)
FileExistsSelectAction=选择操作
FileExists2=文件已存在。
FileExistsOverwriteExisting=覆盖现有文件(&O)
FileExistsKeepExisting=保留现有文件(&K)
FileExistsOverwriteOrKeepAll=对其余冲突执行相同操作(&A)
ExistingFileNewerSelectAction=选择操作
ExistingFileNewer2=现有文件比准备安装的文件更新。
ExistingFileNewerOverwriteExisting=覆盖现有文件(&O)
ExistingFileNewerKeepExisting=保留现有文件（推荐）(&K)
ExistingFileNewerOverwriteOrKeepAll=对其余冲突执行相同操作(&A)
ErrorReadingExistingDest=读取现有文件时发生错误：
ErrorChangingAttr=更改现有文件属性时发生错误：
ErrorCreatingTemp=在目标目录中创建临时文件时发生错误：
ErrorReadingSource=读取源文件时发生错误：
ErrorCopying=复制文件时发生错误：
ErrorReplacingExistingFile=替换现有文件时发生错误：
ErrorRenamingTemp=在目标目录中重命名临时文件时发生错误：
UninstallDisplayNameMark32Bit=32 位
UninstallDisplayNameMark64Bit=64 位
UninstallDisplayNameMarkAllUsers=所有用户
UninstallDisplayNameMarkCurrentUser=当前用户
ErrorRestartingComputer=无法自动重新启动，请手动重新启动电脑。
UninstallNotFound=找不到文件「%1」，无法卸载。
UninstallOpenError=无法打开文件「%1」，无法卸载
UninstallUnsupportedVer=卸载日志「%1」格式不受当前卸载程序支持，无法卸载
UninstallUnknownEntry=卸载日志中存在未知条目（%1）
ConfirmUninstall=确定要卸载 %1 及其全部组件吗？
UninstallOnlyOnWin64=只能在 64 位 Windows 上卸载此程序。
OnlyAdminCanUninstall=卸载此程序需要管理员权限。
UninstallStatusLabel=正在从电脑中移除 %1，请稍候。
UninstalledAll=%1 已成功卸载。
UninstalledMost=%1 卸载完成。%n%n部分项目无法自动移除，可手动清理。
UninstalledAndNeedsRestart=需要重新启动电脑才能完成 %1 的卸载。%n%n是否立即重新启动？
UninstallDataCorrupted=文件「%1」已损坏，无法卸载
ConfirmDeleteSharedFileTitle=删除共享文件？
ConfirmDeleteSharedFile2=系统显示没有程序正在使用此共享文件。是否删除？如果不确定，请选择「否」。
SharedFileNameLabel=文件名：
SharedFileLocationLabel=位置：
WizardUninstalling=卸载进度
StatusUninstalling=正在卸载 %1…
ShutdownBlockReasonInstallingApp=正在安装 %1。
ShutdownBlockReasonUninstallingApp=正在卸载 %1。

[Types]
Name: "full"; Description: "完整安装（含内置 Python 与豆包 AI 引擎）"
Name: "compact"; Description: "精简安装（仅主程序，复用本机已有环境）"
Name: "custom"; Description: "自定义安装（已自动检测本机环境）"; Flags: iscustom

[Components]
Name: "core"; Description: "DocFinder 主程序（必选）"; Types: full compact custom; Flags: fixed
Name: "python_runtime"; Description: "内置 Python 3.10 运行环境（可选，本机已有 Python >= 3.10 时默认不勾选）"; Types: full custom
Name: "doubao_engine"; Description: "内置豆包 AI 引擎（可选，本机 PATH 已有 doubao CLI 时默认不勾选）"; Types: full custom

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "快捷方式与系统集成："
Name: "contextmenu"; Description: "注册资源管理器右键菜单「DocFinder 打标签」"; GroupDescription: "快捷方式与系统集成："

[Files]
; 主程序启动器与源码（必选）
Source: "{#StagingDir}\DocFinder.exe"; DestDir: "{app}"; Components: core; Flags: ignoreversion
Source: "{#StagingDir}\docfinder.ico"; DestDir: "{app}"; Components: core; Flags: ignoreversion
Source: "{#StagingDir}\app\*"; DestDir: "{app}\app"; Components: core; Flags: ignoreversion recursesubdirs createallsubdirs

; 内置 Python 运行环境（可选）
Source: "{#StagingDir}\runtime\python\*"; DestDir: "{app}\runtime\python"; Components: python_runtime; Flags: ignoreversion recursesubdirs createallsubdirs

; 内置豆包 AI 引擎（可选）
Source: "{#StagingDir}\bundled\doubao_cli\*"; DestDir: "{app}\bundled\doubao_cli"; Components: doubao_engine; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\docfinder.ico"
Name: "{group}\卸载 {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\docfinder.ico"; Tasks: desktopicon

[Registry]
; 记录用户选择的资料库目录，供卸载器读取
Root: HKCU; Subkey: "Software\DocFinder"; ValueType: string; ValueName: "InstallDir"; ValueData: "{app}"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\DocFinder"; ValueType: string; ValueName: "DataDir"; ValueData: "{code:GetDataDir}"; Flags: uninsdeletekey

; 资源管理器右键菜单（文件与文件夹）
Root: HKCU; Subkey: "Software\Classes\*\shell\DocFinderTag"; ValueType: string; ValueName: ""; ValueData: "DocFinder 打标签"; Tasks: contextmenu; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\*\shell\DocFinderTag"; ValueType: string; ValueName: "MultiSelectModel"; ValueData: "Document"; Tasks: contextmenu
Root: HKCU; Subkey: "Software\Classes\*\shell\DocFinderTag"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\{#MyAppExeName},0"; Tasks: contextmenu
Root: HKCU; Subkey: "Software\Classes\*\shell\DocFinderTag\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" --tag ""%1"""; Tasks: contextmenu

Root: HKCU; Subkey: "Software\Classes\Directory\shell\DocFinderTag"; ValueType: string; ValueName: ""; ValueData: "DocFinder 打标签"; Tasks: contextmenu; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\Directory\shell\DocFinderTag"; ValueType: string; ValueName: "MultiSelectModel"; ValueData: "Document"; Tasks: contextmenu
Root: HKCU; Subkey: "Software\Classes\Directory\shell\DocFinderTag"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\{#MyAppExeName},0"; Tasks: contextmenu
Root: HKCU; Subkey: "Software\Classes\Directory\shell\DocFinderTag\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" --tag ""%1"""; Tasks: contextmenu

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "立即启动 {#MyAppName}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: files; Name: "{app}\data_dir.txt"
Type: dirifempty; Name: "{app}\app"
Type: dirifempty; Name: "{app}"

[Code]
var
  DataDirPage: TInputDirWizardPage;
  SystemHasPython: Boolean;
  SystemHasDoubao: Boolean;
  CachedDataDir: String;

function GetDataDir(Param: String): String;
begin
  if DataDirPage <> nil then
    Result := DataDirPage.Values[0]
  else
    Result := ExpandConstant('{userappdata}\DocFinder');
end;

function DetectPython310(): Boolean;
var
  ResultCode: Integer;
  Versions: TArrayOfString;
  I: Integer;
  Ver: String;
begin
  Result := False;
  if Exec(ExpandConstant('{cmd}'), '/C python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)"', '', SW_HIDE, ewWaitUntilTerminated, ResultCode) then
  begin
    if ResultCode = 0 then
    begin
      Result := True;
      Exit;
    end;
  end;

  if RegGetSubkeyNames(HKCU, 'Software\Python\PythonCore', Versions) then
  begin
    for I := 0 to GetArrayLength(Versions) - 1 do
    begin
      Ver := Versions[I];
      if (Pos('3.10', Ver) = 1) or (Pos('3.11', Ver) = 1) or (Pos('3.12', Ver) = 1) or (Pos('3.13', Ver) = 1) or (Pos('3.14', Ver) = 1) then
      begin
        Result := True;
        Exit;
      end;
    end;
  end;

  if RegGetSubkeyNames(HKLM, 'Software\Python\PythonCore', Versions) then
  begin
    for I := 0 to GetArrayLength(Versions) - 1 do
    begin
      Ver := Versions[I];
      if (Pos('3.10', Ver) = 1) or (Pos('3.11', Ver) = 1) or (Pos('3.12', Ver) = 1) or (Pos('3.13', Ver) = 1) or (Pos('3.14', Ver) = 1) then
      begin
        Result := True;
        Exit;
      end;
    end;
  end;
end;

function DetectDoubaoCLI(): Boolean;
var
  ResultCode: Integer;
begin
  Result := False;
  if Exec(ExpandConstant('{cmd}'), '/C where doubao >nul 2>nul', '', SW_HIDE, ewWaitUntilTerminated, ResultCode) then
  begin
    if ResultCode = 0 then
    begin
      Result := True;
      Exit;
    end;
  end;
  if FileExists(ExpandConstant('{localappdata}\doubao_cli\app\current\doubao.exe')) then
  begin
    Result := True;
    Exit;
  end;
  if FileExists(ExpandConstant('{userappdata}\npm\doubao.cmd')) then
  begin
    Result := True;
    Exit;
  end;
end;

procedure InitializeWizard();
var
  I, OriginalHeight, ExtraHeight: Integer;
  PrevDataDir, PrevInstallDir: String;
  Pointer: TArrayOfString;
begin
  SystemHasPython := DetectPython310();
  SystemHasDoubao := DetectDoubaoCLI();

  PrevDataDir := '';
  RegQueryStringValue(HKCU, 'Software\DocFinder', 'DataDir', PrevDataDir);
  PrevDataDir := Trim(PrevDataDir);
  PrevInstallDir := '';
  RegQueryStringValue(HKCU, 'Software\DocFinder', 'InstallDir', PrevInstallDir);
  PrevInstallDir := Trim(PrevInstallDir);
  if (PrevDataDir = '') and (PrevInstallDir <> '') then
  begin
    if LoadStringsFromFile(AddBackslash(PrevInstallDir) + 'data_dir.txt', Pointer) then
      if GetArrayLength(Pointer) > 0 then
        PrevDataDir := Trim(Pointer[0]);
  end;
  if PrevDataDir = '' then
    PrevDataDir := ExpandConstant('{userappdata}\DocFinder');

  DataDirPage := CreateInputDirPage(
    wpSelectDir,
    '选择资料库与配置目录',
    'DocFinder 将把索引库、配置及独立豆包登录会话保存在这里。',
    '建议保持默认路径（%AppData%\DocFinder），或指定其他磁盘目录。' + #13#10 +
    '覆盖升级安装时已自动沿用上次的资料库目录，原有索引、标签与豆包登录态将完整保留。',
    False,
    'DocFinder'
  );
  DataDirPage.Add('资料库目录：');
  DataDirPage.Values[0] := PrevDataDir;

  // 若旧安装目录内已自带内置运行环境，覆盖升级时也视为已具备，免重复解压
  if (PrevInstallDir <> '') and FileExists(AddBackslash(PrevInstallDir) + 'runtime\python\python.exe') then
    SystemHasPython := True;
  if (PrevInstallDir <> '') and FileExists(AddBackslash(PrevInstallDir) + 'bundled\doubao_cli\doubao.exe') then
    SystemHasDoubao := True;

  OriginalHeight := WizardForm.SelectComponentsLabel.Height;
  WizardForm.SelectComponentsLabel.Caption :=
    '以下两个可选组件是 DocFinder 运行所需的环境。如果您的电脑尚未安装，或不确定有没有安装过，请勾选进行安装（安装器已自动检测本机环境）。' + #13#10 +
    '【重要提示】「豆包 AI 引擎（豆包 CLI）」不等于电脑上安装的「豆包桌面客户端」；即使已安装豆包客户端，未安装过 CLI 也需要勾选此项。';
  WizardForm.SelectComponentsLabel.WordWrap := True;
  WizardForm.AdjustLabelHeight(WizardForm.SelectComponentsLabel);
  ExtraHeight := WizardForm.SelectComponentsLabel.Height - OriginalHeight;
  WizardForm.TypesCombo.Top := WizardForm.TypesCombo.Top + ExtraHeight;
  WizardForm.ComponentsList.Top := WizardForm.ComponentsList.Top + ExtraHeight;
  WizardForm.ComponentsList.Height := WizardForm.ComponentsList.Height - ExtraHeight;

  // 按本机检测结果自动调整可选组件默认勾选状态
  for I := 0 to WizardForm.ComponentsList.Items.Count - 1 do
  begin
    if SystemHasPython and (Pos('内置 Python', WizardForm.ComponentsList.ItemCaption[I]) > 0) then
      WizardForm.ComponentsList.Checked[I] := False;
    if SystemHasDoubao and (Pos('内置豆包 AI 引擎', WizardForm.ComponentsList.ItemCaption[I]) > 0) then
      WizardForm.ComponentsList.Checked[I] := False;
  end;
  if WizardForm.ComponentsList.OnClickCheck <> nil then
    WizardForm.ComponentsList.OnClickCheck(WizardForm.ComponentsList);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ResultCode: Integer;
begin
  // 覆盖升级前自动结束正在运行的旧版 DocFinder 托盘/主进程，避免文件占用报错
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /T /IM DocFinder.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Result := '';
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  DataDir: String;
  PointerFile: String;
  Pointer: TArrayOfString;
begin
  if CurStep = ssPostInstall then
  begin
    DataDir := GetDataDir('');
    ForceDirectories(DataDir);
    PointerFile := ExpandConstant('{app}\data_dir.txt');
    SetArrayLength(Pointer, 1);
    Pointer[0] := DataDir;
    if not SaveStringsToUTF8File(PointerFile, Pointer, False) then
      MsgBox('无法写入资料库路径文件：' + #13#10 + PointerFile, mbError, MB_OK);
  end;
end;

function InitializeUninstall(): Boolean;
var
  Pointer: TArrayOfString;
begin
  CachedDataDir := '';
  RegQueryStringValue(HKCU, 'Software\DocFinder', 'DataDir', CachedDataDir);
  CachedDataDir := Trim(CachedDataDir);
  if CachedDataDir = '' then
  begin
    if LoadStringsFromFile(ExpandConstant('{app}\data_dir.txt'), Pointer) then
      if GetArrayLength(Pointer) > 0 then
        CachedDataDir := Trim(Pointer[0]);
  end;
  Result := True;
end;

function IsWithinDirectory(Path, Parent: String): Boolean;
begin
  Parent := AddBackslash(Lowercase(ExpandFileName(Parent)));
  Path := AddBackslash(Lowercase(ExpandFileName(Path)));
  Result := Pos(Parent, Path) = 1;
end;

procedure RemovePythonCaches(Directory, DataDir: String);
var
  Entry: TFindRec;
  ChildDir: String;
begin
  if IsWithinDirectory(Directory, DataDir) then
    Exit;
  if FindFirst(AddBackslash(Directory) + '*', Entry) then
  begin
    try
      repeat
        if ((Entry.Attributes and $410) = $10) and
          (Entry.Name <> '.') and (Entry.Name <> '..') then
        begin
          ChildDir := AddBackslash(Directory) + Entry.Name;
          if (CompareText(Entry.Name, '__pycache__') = 0) and
            not IsWithinDirectory(DataDir, ChildDir) then
            DelTree(ChildDir, True, True, True)
          else
            RemovePythonCaches(ChildDir, DataDir);
        end;
      until not FindNext(Entry);
    finally
      FindClose(Entry);
    end;
  end;
  RemoveDir(Directory);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  ResultCode: Integer;
  DataDir, LegacyDataDir, AppCodeDir: String;
  Choice: Integer;
begin
  if CurUninstallStep = usUninstall then
  begin
    // 1. 结束正在运行的 DocFinder 进程
    Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /T /IM DocFinder.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
    // 2. 调用 DocFinder.exe --cleanup 静默清理系统集成残留
    if FileExists(ExpandConstant('{app}\DocFinder.exe')) then
    begin
      Exec(ExpandConstant('{app}\DocFinder.exe'), '--cleanup', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
    end;
  end
  else if CurUninstallStep = usPostUninstall then
  begin
    DataDir := CachedDataDir;
    if DataDir = '' then
      DataDir := ExpandConstant('{userappdata}\DocFinder');

    AppCodeDir := ExpandConstant('{app}\app');
    LegacyDataDir := AddBackslash(AppCodeDir) + 'data';
    if not IsWithinDirectory(DataDir, LegacyDataDir) and
      not IsWithinDirectory(LegacyDataDir, DataDir) then
      DelTree(LegacyDataDir, True, True, True);
    RemovePythonCaches(AppCodeDir, DataDir);
    RemovePythonCaches(ExpandConstant('{app}\runtime\python'), DataDir);
    RemoveDir(ExpandConstant('{app}\runtime'));

    if (DataDir <> '') and DirExists(DataDir) then
    begin
      Choice := MsgBox(
        '是否保留您的 DocFinder 本地资料库与配置？' + #13#10 +
        '位置：' + DataDir + #13#10#13#10 +
        '选择「是」将保留索引库、手动标签与配置。选择「否」将删除此目录及其中的所有内容。',
        mbConfirmation,
        MB_YESNO or MB_DEFBUTTON1
      );
      if Choice = IDNO then
      begin
        if not DelTree(DataDir, True, True, True) then
          MsgBox('无法完整删除资料库目录：' + #13#10 + DataDir, mbError, MB_OK);
      end;
    end;
    RemoveDir(AppCodeDir);
    RemoveDir(ExpandConstant('{app}'));
  end;
end;
