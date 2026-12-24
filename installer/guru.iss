; ==== PC Monitor Master - pemasang PC GURU (semua dalam satu) ====
#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif

[Setup]
AppId={{6C7B2E1A-4F0D-4E8B-9A57-2D1C0B7A9E11}
AppName=PC Monitor Master
AppVersion={#AppVersion}
AppPublisher=PC Monitor Master
DefaultDirName={autopf}\PC Monitor Master
DefaultGroupName=PC Monitor Master
DisableProgramGroupPage=yes
OutputDir=..\dist-installer
OutputBaseFilename=PCMM-Guru-Setup
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\PCMonitorMasterServer.exe
UninstallDisplayName=PC Monitor Master (PC Guru)
Compression=lzma2/max
SolidCompression=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
WizardStyle=modern
CloseApplications=no

[Messages]
FinishedLabel=PC Monitor Master telah dipasang dan sedang berjalan.%n%nDashboard akan dibuka. Cipta password anda, kemudian ikut langkah di Tetapan.

[Files]
Source: "..\dist\PCMonitorMasterServer\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "..\build-extra\cloudflared.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\build-extra\downloads\*"; DestDir: "{app}\downloads"; Flags: ignoreversion
Source: "register-task.ps1"; DestDir: "{app}\tools"; Flags: ignoreversion
Source: "icon.ico"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\docs\manual\Manual-PC-Monitor-Master.pdf"; DestDir: "{app}"; Flags: ignoreversion

[INI]
Filename: "{app}\Dashboard.url"; Section: "InternetShortcut"; Key: "URL"; String: "http://localhost:8000"
Filename: "{app}\Dashboard.url"; Section: "InternetShortcut"; Key: "IconFile"; String: "{app}\icon.ico"
Filename: "{app}\Dashboard.url"; Section: "InternetShortcut"; Key: "IconIndex"; String: "0"

[Icons]
Name: "{autodesktop}\PC Monitor Master"; Filename: "{app}\Dashboard.url"; IconFilename: "{app}\icon.ico"
Name: "{group}\PC Monitor Master"; Filename: "{app}\Dashboard.url"; IconFilename: "{app}\icon.ico"
Name: "{group}\Buku Manual PC Monitor Master"; Filename: "{app}\Manual-PC-Monitor-Master.pdf"
Name: "{autodesktop}\Buku Manual PC Monitor Master"; Filename: "{app}\Manual-PC-Monitor-Master.pdf"
Name: "{group}\Buang PC Monitor Master"; Filename: "{uninstallexe}"

[Run]
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""PC Monitor Master"""; Flags: runhidden
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall add rule name=""PC Monitor Master"" dir=in action=allow program=""{app}\PCMonitorMasterServer.exe"" enable=yes profile=any"; Flags: runhidden
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\tools\register-task.ps1"" -Exe ""{app}\PCMonitorMasterServer.exe"""; Flags: runhidden; StatusMsg: "Menghidupkan server…"
Filename: "http://localhost:8000"; Description: "Buka dashboard sekarang"; Flags: postinstall shellexec nowait runasoriginaluser skipifsilent

[UninstallRun]
Filename: "{sys}\schtasks.exe"; Parameters: "/End /TN PCMonitorMasterServer"; Flags: runhidden; RunOnceId: "EndTask"
Filename: "{sys}\schtasks.exe"; Parameters: "/Delete /TN PCMonitorMasterServer /F"; Flags: runhidden; RunOnceId: "DelTask"
Filename: "{sys}\taskkill.exe"; Parameters: "/F /IM PCMonitorMasterServer.exe"; Flags: runhidden; RunOnceId: "KillServer"
Filename: "{sys}\taskkill.exe"; Parameters: "/F /IM cloudflared.exe"; Flags: runhidden; RunOnceId: "KillTunnel"
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""PC Monitor Master"""; Flags: runhidden; RunOnceId: "DelFirewall"

[Code]
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  { Naik taraf: hentikan server lama supaya fail boleh diganti }
  Exec(ExpandConstant('{sys}\schtasks.exe'), '/End /TN PCMonitorMasterServer', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM PCMonitorMasterServer.exe', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM cloudflared.exe', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Result := '';
end;
