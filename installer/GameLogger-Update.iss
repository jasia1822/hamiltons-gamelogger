; Hamiltons GameLogger: Quick Updater (~4 MB).
; Updates an existing GameLogger install (both NVIDIA and AMD editions) in a few seconds without re-downloading
; Python, PresentMon, HWiNFO or any helper apps. Never touches data\, config.json, python\, helper apps, or the
; Clock sweep results, backups and restore file kept in ClockSweep\.
#ifndef AppVer
#define AppVer "3.0.0"
#endif
#ifndef BuildNo
#define BuildNo "1208"
#endif
#define Stage "stage-update"

[Setup]
AppName=Hamiltons GameLogger Update
AppVersion={#AppVer}
AppVerName=Hamiltons GameLogger Update {#AppVer}
AppPublisher=Hamiltons GameLogger
VersionInfoVersion={#AppVer}.{#BuildNo}
OutputBaseFilename=Hamiltons GameLogger Update
OutputDir=Output
DefaultDirName=C:\GameLogger
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
CreateAppDir=no
Uninstallable=no
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
WizardStyle=modern
SetupIconFile={#Stage}\app\assets\gamelogger.ico
Compression=lzma2/ultra64
SolidCompression=yes
SetupLogging=yes
UsedUserAreasWarning=no
CloseApplications=no
RestartApplications=no
AllowCancelDuringInstall=no

[Messages]
WelcomeLabel1=Update GameLogger to {#AppVer}
ButtonNext=&Update >
FinishedHeadingLabel=GameLogger is updated to {#AppVer}

[Files]
Source: "{#Stage}\*"; DestDir: "{tmp}\payload"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "scripts\preflight.ps1"; Flags: dontcopy
Source: "scripts\preinstall.ps1"; Flags: dontcopy
Source: "scripts\update-apply.ps1"; Flags: dontcopy

[Run]
Filename: "{code:GetAppDir}\python\pythonw.exe"; Parameters: "-m gamelogger panel"; WorkingDir: "{code:GetAppDir}"; Description: "Open GameLogger"; Flags: postinstall nowait skipifsilent runasoriginaluser

[Code]
var
  PFKeys, PFVals: TArrayOfString;
  TargetDir: String;
  UpdateOk: Boolean;

function PF(Key: String): String;
var I: Integer;
begin
  Result := '';
  for I := 0 to GetArrayLength(PFKeys) - 1 do
    if PFKeys[I] = Key then begin Result := PFVals[I]; exit; end;
end;

function LoadPreflight(FileName: String): Boolean;
var Lines: TArrayOfString; I, P, N: Integer;
begin
  Result := LoadStringsFromFile(FileName, Lines);
  if not Result then exit;
  SetArrayLength(PFKeys, GetArrayLength(Lines));
  SetArrayLength(PFVals, GetArrayLength(Lines));
  N := 0;
  for I := 0 to GetArrayLength(Lines) - 1 do
  begin
    P := Pos('=', Lines[I]);
    if P > 1 then
    begin
      PFKeys[N] := Copy(Lines[I], 1, P - 1);
      PFVals[N] := Copy(Lines[I], P + 1, Length(Lines[I]));
      N := N + 1;
    end;
  end;
  SetArrayLength(PFKeys, N);
  SetArrayLength(PFVals, N);
  Result := N > 0;
end;

function GetAppDir(Param: String): String;
begin
  Result := TargetDir;
end;

function InitializeSetup(): Boolean;
var RC: Integer; Ps1, OutF: String;
begin
  Result := True;
  UpdateOk := False;
  ExtractTemporaryFile('preflight.ps1');
  Ps1 := ExpandConstant('{tmp}\preflight.ps1');
  OutF := ExpandConstant('{tmp}\preflight.txt');
  if (not Exec('powershell.exe', '-NoProfile -ExecutionPolicy Bypass -File "' + Ps1 + '" -Out "' + OutF + '"', '',
      SW_HIDE, ewWaitUntilTerminated, RC)) or (not LoadPreflight(OutF)) then
  begin
    SuppressibleMsgBox('The updater couldn''t check this PC because Windows PowerShell didn''t run. Nothing has been changed.',
      mbError, MB_OK, IDOK);
    Result := False;
    exit;
  end;
  if PF('blocked') = '1' then
  begin
    SuppressibleMsgBox('GameLogger on this PC runs from a folder marked KEEP-SETUP-AWAY, so the updater won''t touch it. ' +
      'Nothing has been changed.', mbInformation, MB_OK, IDOK);
    Result := False;
    exit;
  end;
  if PF('existing') <> '1' then
  begin
    if PF('old') <> '' then
      SuppressibleMsgBox('Your PC has an older version of GameLogger that needs the full GameLogger Setup once (to switch to its built-in Python).' + #13#10 + #13#10 +
        'Run Hamiltons GameLogger Setup.exe (or Hamiltons GameLogger Setup (AMD).exe on an AMD card) instead — your sessions and settings will come across automatically. Nothing has been changed.',
        mbInformation, MB_OK, IDOK)
    else
      SuppressibleMsgBox('GameLogger isn''t installed on this PC yet.' + #13#10 + #13#10 +
        'Run the full Hamiltons GameLogger Setup.exe (or Hamiltons GameLogger Setup (AMD).exe on an AMD card) first. Nothing has been changed.',
        mbInformation, MB_OK, IDOK);
    Result := False;
    exit;
  end;
  TargetDir := PF('appdir');
  if TargetDir = '' then TargetDir := 'C:\GameLogger';
end;

procedure InitializeWizard;
var T, CurVer, Ed: String;
begin
  CurVer := PF('existingver');
  if PF('existingamd') = '1' then Ed := 'AMD edition' else Ed := 'NVIDIA edition';
  T := 'Quick update for your installed GameLogger (' + Ed;
  if CurVer <> '' then T := T + ', currently ' + CurVer;
  T := T + ') in ' + TargetDir + '.' + #13#10 + #13#10 +
       'What''s new in {#AppVer}:' + #13#10 +
       '• A redesigned dashboard: recap slides, a trophy cabinet, a full Guide and share cards' + #13#10 +
       '• Light, dark or OLED black looks, and Ctrl+K to find anything' + #13#10 +
       '• Sessions grouped by day, a live cockpit and health trend lines' + #13#10 +
       '• Automatic FPS caps, and curve history in the Overclock lab (NVIDIA)' + #13#10 +
       '• HDRScopes for live HDR scopes, under Tools in the side bar' + #13#10 + #13#10 +
       'Takes about 10 seconds. Your sessions, settings, Clock sweep results and helper apps stay untouched.';
  WizardForm.WelcomeLabel2.Caption := T;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var RC: Integer;
begin
  Result := '';
  ExtractTemporaryFile('preinstall.ps1');
  if (not Exec('powershell.exe', '-NoProfile -ExecutionPolicy Bypass -File "' + ExpandConstant('{tmp}\preinstall.ps1') +
      '" -App "' + TargetDir + '" -Old "" -State "' + ExpandConstant('{tmp}\state.txt') + '"',
      '', SW_HIDE, ewWaitUntilTerminated, RC)) or (RC <> 0) then
    Result := 'GameLogger couldn''t be closed so it can be updated. Close any game that''s running and the GameLogger ' +
              'window, then run the updater again. Nothing has been changed.';
end;

procedure CurStepChanged(CurStep: TSetupStep);
var RC: Integer; AmdFlag: String;
begin
  if CurStep <> ssPostInstall then exit;
  WizardForm.StatusLabel.Caption := 'Updating GameLogger files and restarting...';
  WizardForm.ProgressGauge.Style := npbstMarquee;
  ExtractTemporaryFile('update-apply.ps1');
  if PF('existingamd') = '1' then AmdFlag := '1' else AmdFlag := '0';
  if Exec('powershell.exe', '-NoProfile -ExecutionPolicy Bypass -File "' + ExpandConstant('{tmp}\update-apply.ps1') +
      '" -App "' + TargetDir + '" -Payload "' + ExpandConstant('{tmp}\payload') + '" -IsAMD ' + AmdFlag +
      ' -NewVer "{#AppVer}"', '', SW_HIDE, ewWaitUntilTerminated, RC) and (RC = 0) then
    UpdateOk := True
  else
    UpdateOk := False;
  WizardForm.ProgressGauge.Style := npbstNormal;
end;

procedure CurPageChanged(CurPageID: Integer);
var Lines: TArrayOfString; I: Integer; T: String;
begin
  if CurPageID <> wpFinished then exit;
  if UpdateOk then
    T := 'GameLogger has been updated to {#AppVer} and switched back on. Your sessions, settings and helper apps were kept.'
  else
    T := 'The update ran with a warning (your previous files were backed up in ' + TargetDir + '\setup\).' + #13#10 +
         'If GameLogger doesn''t open properly, run the full Hamiltons GameLogger Setup.exe: it repairs everything and keeps your sessions.';
  if LoadStringsFromFile(TargetDir + '\setup\update-notes.txt', Lines) and (GetArrayLength(Lines) > 0) then
  begin
    T := T + #13#10 + #13#10 + 'Notes:';
    for I := 0 to GetArrayLength(Lines) - 1 do
      if Trim(Lines[I]) <> '' then T := T + #13#10 + '- ' + Lines[I];
  end;
  WizardForm.FinishedLabel.Caption := T;
end;
