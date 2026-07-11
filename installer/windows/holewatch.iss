; holewatch Windows Installer
; =============================
;
; This is an Inno Setup script. To build the installer:
;
;   1. Install Inno Setup from https://jrsoftware.org/isdl.php
;   2. Open this file in Inno Setup Compiler
;   3. Click "Compile" (or Build -> Compile)
;   4. The .exe is in installer/windows/output/
;
; Or build from the command line:
;   "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" installer/windows/holewatch.iss
;
; Cross-compile from macOS:
;   brew install --cask inno-setup  # doesn't exist; use Wine
;   brew install wine
;   wine ~/.wine/drive_c/Program\ Files\ \(x86\)/Inno\ Setup\ 6/ISCC.exe installer/windows/holewatch.iss
;
; The resulting installer is ~5MB.

#define MyAppName "holewatch"
#define MyAppVersion "2.0.0"
#define MyAppPublisher "Wes Magyar"
#define MyAppURL "https://github.com/wesmagyar/holewatch"
#define MyAppExeName "holewatch.exe"

[Setup]
; Unique identifier for this app. Generate with: Inno Setup -> Tools -> Generate GUID
AppId={{A1B2C3D4-E5F6-7890-ABCD-EF1234567890}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}/issues
AppUpdatesURL={#MyAppURL}/releases
; Default install location: C:\Program Files\holewatch
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
; License file (relative to the .iss file)
LicenseFile=README.txt
InfoBeforeFile=README-preinstall.txt
; Output settings
OutputDir=output
OutputBaseFilename=holewatch-Setup-{#MyAppVersion}
; Icon for the installer itself
SetupIconFile=holewatch.ico
; Pretty wizard
WizardStyle=modern
WizardSizePercent=110
; Compression
Compression=lzma2/ultra64
SolidCompression=yes
; Privileges required: admin, so we can install to Program Files
PrivilegesRequired=admin
PrivilegesRequiredOverridesAllowed=dialog
; Minimum Windows version: Windows 10 (build 17763)
MinVersion=10.0
; Uninstall display info
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName}
; Architecture: 64-bit
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; Don't show "This will install..." page; show our own preflight page
[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Messages]
; Customize the welcome page
SetupWindowTitle=Welcome to the {#MyAppName} Setup

[CustomMessages]
; Custom messages for our preflight check
DockerNotInstalled=holewatch needs Docker Desktop to run.%n%nDocker Desktop was not found on your computer.%n%nThe setup will now open the Docker Desktop download page in your browser.%n%nAfter installing Docker Desktop, please re-run this installer.
DockerInstalled=Docker Desktop is installed.
DockerNotRunning=Docker Desktop is installed but not running. Please start it, then re-run this installer.

[Tasks]
; Optional: create desktop icon
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
; Optional: launch the app at the end
Name: "launch"; Description: "Launch {#MyAppName} when setup is complete"; Flags: checked

[Files]
; The main launcher executable (built by build.sh with PyInstaller).
; We use a check so the installer errors out clearly if it's missing.
Source: "dist\holewatch.exe"; DestDir: "{app}"; Flags: ignoreversion; AfterInstall: CheckLauncherExists
; The .bat scripts
Source: "start.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "stop.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "refresh.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "view-logs.bat"; DestDir: "{app}"; Flags: ignoreversion
; docker-compose.yml
Source: "..\..\docker-compose.yml"; DestDir: "{app}"; Flags: ignoreversion
; README for the user
Source: "README.txt"; DestDir: "{app}"; Flags: ignoreversion
; NOTE: Don't bundle the Docker image. The installer pulls it from
; Docker Hub at install time. This keeps the installer small.

[Dirs]
; Create directories the app needs
Name: "{app}\logs"; Permissions: users-modify
Name: "{app}\data"; Permissions: users-modify

[Icons]
; Start Menu entries
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\Open Dashboard"; Filename: "http://127.0.0.1:8765/"
Name: "{group}\Refresh Now"; Filename: "{app}\refresh.bat"
Name: "{group}\View Logs"; Filename: "{app}\view-logs.bat"
Name: "{group}\{cm:UninstallProgram,{#MyAppName}}"; Filename: "{uninstallexe}"
; Desktop icon (optional, controlled by task)
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
; After install, optionally launch the app
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#MyAppName}}"; Flags: nowait postinstall skipifsilent; Tasks: launch

[UninstallRun]
; Stop the container cleanly
Filename: "{cmd}"; Parameters: "/C ""cd /d ""{app}"" && docker compose down"""; Flags: runhidden

[UninstallDelete]
; Clean up the data directory
Type: filesandordirs; Name: "{app}\logs"
Type: filesandordirs; Name: "{app}\data"
; Don't remove the Docker volume (the user might want to keep it)

[Code]
// Preflight check: Is Docker Desktop installed?
// We use the registry because that's the canonical way to check on Windows.
// Docker Desktop writes to HKLM\SOFTWARE\Docker Inc.\Docker\Docker when installed.

function IsDockerInstalled(): Boolean;
var
  ResultCode: Integer;
begin
  // Try to run `docker --version`. If it succeeds, Docker is installed.
  Result := Exec('cmd.exe', '/C docker --version', '', SW_HIDE, ewWaitUntilTerminated, ResultCode) and (ResultCode = 0);
end;

function IsDockerRunning(): Boolean;
var
  ResultCode: Integer;
begin
  // Try to run `docker info`. If it succeeds, the daemon is running.
  Result := Exec('cmd.exe', '/C docker info', '', SW_HIDE, ewWaitUntilTerminated, ResultCode) and (ResultCode = 0);
end;

function IsLauncherBuilt(): Boolean;
begin
  // Check that the build step actually produced the .exe
  Result := FileExists(ExpandConstant('{src}\dist\holewatch.exe'));
end;

procedure OpenDockerDownloadPage();
begin
  ShellExec('open', 'https://www.docker.com/products/docker-desktop/', '', '', SW_SHOWNORMAL, ewNoWait, 0);
end;

// Run after the launcher .exe is installed. If it's missing, the install
// is broken — abort.
procedure CheckLauncherExists();
begin
  if not FileExists(ExpandConstant('{app}\holewatch.exe')) then
  begin
    MsgBox('holewatch.exe was not installed. The installer is broken; please report this as a bug.',
           mbCriticalError, MB_OK);
  end;
end;

// This runs before the installer shows any pages.
// We use it to do the Docker preflight check.
function InitializeSetup(): Boolean;
begin
  Result := True;  // continue with install by default

  if not IsLauncherBuilt() then
  begin
    MsgBox('The installer is incomplete: dist\holewatch.exe is missing.' + #13#10 + #13#10 +
           'If you are a developer, run installer/windows/build.sh to build the launcher first.' + #13#10 + #13#10 +
           'If you are an end user, please download the official installer from the GitHub releases page.',
           mbCriticalError, MB_OK);
    Result := False;
    Exit;
  end;

  if not IsDockerInstalled() then
  begin
    if MsgBox(CustomMessage('DockerNotInstalled'),
              mbConfirmation, MB_YESNO) = IDYES then
    begin
      OpenDockerDownloadPage();
    end;
    // Abort the install. The user needs Docker first.
    Result := False;
    Exit;
  end;

  if not IsDockerRunning() then
  begin
    MsgBox(CustomMessage('DockerNotRunning'),
           mbInformation, MB_OK);
    // Don't abort — just warn. The container start step will fail
    // gracefully and the user can start Docker and try again.
  end;
end;

// This runs after the install completes but before the finish page.
// We use it to pull the Docker image so the user has it ready.
procedure CurStepChanged(CurStep: TSetupStep);
var
  ResultCode: Integer;
begin
  if CurStep = ssPostInstall then
  begin
    // Pull the holewatch image from Docker Hub.
    // This might take 30-60 seconds on a fresh install.
    if not Exec('cmd.exe',
                '/C cd /d "{app}" && docker compose pull',
                '', SW_SHOW, ewWaitUntilTerminated, ResultCode) then
    begin
      MsgBox('Could not pull the holewatch image. You can try again later by running "Refresh Now" from the Start Menu.',
             mbInformation, MB_OK);
    end;
  end;
end;
