; ==== PC Monitor Master - pemasang PC PELAJAR ====
#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif

[Setup]
AppId={{B9F1D3C2-7A64-4C1E-8E2B-5A0F6D4C3B22}
AppName=PC Monitor Master (Pelajar)
AppVersion={#AppVersion}
AppPublisher=PC Monitor Master
DefaultDirName={autopf}\PCMonitorMaster
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
OutputDir=..\dist-installer
OutputBaseFilename=PCMM-Pelajar-Setup
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\pcmm_agent.exe
UninstallDisplayName=PC Monitor Master (PC Pelajar)
Compression=lzma2/max
SolidCompression=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
WizardStyle=modern
CloseApplications=no

[Files]
Source: "..\dist\pcmm_agent.exe"; DestDir: "{app}"; Flags: ignoreversion

[UninstallRun]
Filename: "{app}\pcmm_agent.exe"; Parameters: "--uninstall"; Flags: runhidden waituntilterminated; RunOnceId: "RemoveAgent"

[Code]
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  Exec(ExpandConstant('{sys}\schtasks.exe'), '/End /TN PCMonitorMaster', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM pcmm_agent.exe', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Result := '';
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Code: Integer;
begin
  if CurStep = ssPostInstall then
  begin
    if WizardSilent() and FileExists(ExpandConstant('{commonappdata}\PCMonitorMaster\config.json')) then
    begin
      { Kemas kini automatik: guna tetapan sedia ada, tiada tetingkap }
      Exec(ExpandConstant('{app}\pcmm_agent.exe'), '--reinstall', '', SW_HIDE, ewWaitUntilTerminated, Code);
      exit;
    end;
    { Tetingkap setup: cari PC guru & masukkan kod 6 digit }
    if not Exec(ExpandConstant('{app}\pcmm_agent.exe'), '--setup', '', SW_SHOW, ewWaitUntilTerminated, Code) or (Code <> 0) then
      MsgBox('Setup PC pelajar belum selesai. Jalankan semula PCMM-Pelajar-Setup.exe untuk cuba lagi.', mbInformation, MB_OK);
  end;
end;
