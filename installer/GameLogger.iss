; Hamiltons GameLogger: Setup. Built by build.ps1 from the staged files in stage\ and the helper installers
; in bundle\ (fetch-bundle.ps1 downloads them). Asks nothing about the PC: only which extras to add, and (RTX 50
; only) the mVolt+ warning. build.ps1 -AMD compiles the AMD edition, which has none of the NVIDIA-only extras.
#ifndef AppVer
#define AppVer "3.0.0"
#endif
#ifndef BuildNo
#define BuildNo "1208"
#endif
#define Stage "stage"
#define Bundle "bundle"

[Setup]
AppId={{6C2F8E41-93B7-4A5D-B0E2-7D4A1F9C3E58}
AppName=Hamiltons GameLogger
#ifdef AMD
AppVersion={#AppVer} (AMD)
OutputBaseFilename=Hamiltons GameLogger Setup (AMD)
#else
AppVersion={#AppVer}
OutputBaseFilename=Hamiltons GameLogger Setup
#endif
AppVerName=Hamiltons GameLogger {#AppVer}
AppPublisher=Hamiltons GameLogger
VersionInfoVersion={#AppVer}.{#BuildNo}
DefaultDirName=C:\GameLogger
DisableDirPage=yes
UsePreviousAppDir=no
DisableProgramGroupPage=yes
DisableReadyPage=yes
CreateUninstallRegKey=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
WizardStyle=modern
SetupIconFile={#Stage}\app\assets\gamelogger.ico
UninstallDisplayIcon={app}\assets\gamelogger.ico
UninstallDisplayName=Hamiltons GameLogger
OutputDir=Output
Compression=lzma2/fast
SolidCompression=no
SetupLogging=yes
UsedUserAreasWarning=no
CloseApplications=no
RestartApplications=no
AllowCancelDuringInstall=no

[Messages]
WelcomeLabel1=Install Hamiltons GameLogger
FinishedHeadingLabel=Hamiltons GameLogger is installed
SelectComponentsLabel2=GameLogger works on its own. These extras add features; untick any you don't want. Apps you already have are never changed, so they aren't listed.

[Types]
Name: "custom"; Description: "GameLogger"; Flags: iscustom

[Components]
Name: "main"; Description: "GameLogger (logs every game and shows how it ran)"; Types: custom; Flags: fixed
#ifndef AMD
Name: "rhi"; Description: "RHI: keeps your games' DLSS files up to date"; Types: custom; Check: IsRTX and NeedApp('rhi')
Name: "scskiller"; Description: "SCSKiller: builds game shaders before you play, so games stutter less"; Types: custom; Check: NeedApp('scs')
#endif

[Files]
Source: "{#Stage}\app\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion; Components: main
Source: "{#Bundle}\HWiNFO\hwinfo-setup.exe"; DestDir: "{tmp}"; Check: NeedApp('hwinfo')
#ifndef AMD
Source: "{#Bundle}\RHI\RHI-Setup.exe"; DestDir: "{tmp}"; Components: rhi
Source: "{#Bundle}\SCSKiller\SCSKiller-Setup.exe"; DestDir: "{tmp}"; Components: scskiller
#endif
Source: "scripts\preflight.ps1"; Flags: dontcopy
Source: "scripts\preinstall.ps1"; Flags: dontcopy

[Run]
Filename: "{app}\python\pythonw.exe"; Parameters: "-m gamelogger panel"; WorkingDir: "{app}"; Description: "Open GameLogger"; Flags: postinstall nowait skipifsilent runasoriginaluser

[UninstallRun]
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\setup\uninstall-steps.ps1"" -App ""{app}"""; Flags: runhidden waituntilterminated; RunOnceId: "GameLoggerSteps"

[UninstallDelete]
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\gamelogger"
Type: filesandordirs; Name: "{app}\ClockSweep\__pycache__"
Type: files; Name: "{app}\ClockSweep\*.py"
Type: files; Name: "{app}\ClockSweep\README.md"
Type: dirifempty; Name: "{app}\ClockSweep"
Type: filesandordirs; Name: "{app}\dashboard"
Type: filesandordirs; Name: "{app}\assets"
Type: filesandordirs; Name: "{app}\phone"
Type: filesandordirs; Name: "{app}\tools"
Type: filesandordirs; Name: "{app}\setup"
Type: files; Name: "{app}\GameLogger.lnk"

[Code]
var
  PFKeys, PFVals: TArrayOfString;
  MvoltPage: TInputOptionWizardPage;
  AddOnly: Boolean;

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

function IsRTX: Boolean;
begin
  Result := PF('rtx') = '1';
end;

function NeedApp(Key: String): Boolean;
begin
  Result := PF(Key) <> '1';
end;

function RhiInstalled: Boolean;
begin
  Result := FileExists(ExpandConstant('{commonpf64}\RHI\RHI.exe'));
end;

function AnyExtras: Boolean;
begin
#ifdef AMD
  Result := False;                  // the AMD edition has no extras: Setup goes straight from Welcome to installing
#else
  Result := NeedApp('scs') or (IsRTX and NeedApp('rhi'));
#endif
end;

function WantsMvoltPage: Boolean;
begin
#ifdef AMD
  Result := False;
#else
  Result := (PF('series') = '50') and NeedApp('mvolt');
  if AddOnly then
    Result := Result and (Pos('MVOLT', Uppercase(GetCmdTail)) > 0);
#endif
end;

function GpuName: String;
begin
#ifdef AMD
  Result := PF('amdgpu');
#else
  Result := PF('gpu');
#endif
end;

function InitializeSetup(): Boolean;
var RC: Integer; Ps1, OutF, Msg, T: String;
begin
  Result := True;
  AddOnly := Pos('/ADDONLY', Uppercase(GetCmdTail)) > 0;
  ExtractTemporaryFile('preflight.ps1');
  Ps1 := ExpandConstant('{tmp}\preflight.ps1');
  OutF := ExpandConstant('{tmp}\preflight.txt');
  if (not Exec('powershell.exe', '-NoProfile -ExecutionPolicy Bypass -File "' + Ps1 + '" -Out "' + OutF + '"', '',
      SW_HIDE, ewWaitUntilTerminated, RC)) or (not LoadPreflight(OutF)) then
  begin
    SuppressibleMsgBox('Setup couldn''t check this PC, because Windows PowerShell didn''t run. Nothing has been changed.',
      mbError, MB_OK, IDOK);
    Result := False;
    exit;
  end;
  if PF('blocked') = '1' then
  begin
    SuppressibleMsgBox('GameLogger on this PC runs from a folder marked KEEP-SETUP-AWAY, so Setup won''t touch it. ' +
      'Nothing has been changed.', mbInformation, MB_OK, IDOK);
    Result := False;
    exit;
  end;
  if PF('stduser') = '1' then
  begin
    SuppressibleMsgBox('Hamiltons GameLogger needs a Windows Administrator account (PresentMon and HWiNFO need admin rights ' +
      'while you play, and Windows won''t grant them to a standard account).' + #13#10 + #13#10 +
      'Sign in to an Administrator account and run Setup again. Nothing has been changed.', mbInformation, MB_OK, IDOK);
    Result := False;
    exit;
  end;
  Msg := PF('gpus');
  if Msg = '' then Msg := 'no graphics card Windows could name';
#ifdef AMD
  if PF('amd') <> '1' then
  begin
    T := 'This is the AMD edition of GameLogger. It needs an AMD Radeon graphics card (RX 400 series or newer).';
    if PF('nvidia') = '1' then T := T + ' This PC has an NVIDIA card, so use Hamiltons GameLogger Setup (the one without AMD in its name) instead.';
    SuppressibleMsgBox(T + #13#10 + #13#10 + 'This PC has: ' + Msg + '.' + #13#10 + #13#10 +
      'Setup will close. Nothing has been changed.', mbInformation, MB_OK, IDOK);
    Result := False;
    exit;
  end;
#else
  if PF('nvidia') <> '1' then
  begin
    T := 'This Setup needs an NVIDIA graphics card (GTX 10 series or newer).';
    if PF('amd') = '1' then T := T + ' This PC has an AMD Radeon card: use Hamiltons GameLogger Setup (AMD) instead.';
    SuppressibleMsgBox(T + #13#10 + #13#10 + 'This PC has: ' + Msg + '.' + #13#10 + #13#10 +
      'Setup will close. Nothing has been changed.', mbInformation, MB_OK, IDOK);
    Result := False;
    exit;
  end;
#endif
  if StrToIntDef(PF('freegb'), 0) < 3 then
  begin
    SuppressibleMsgBox('Drive C: has less than 3 GB free. Free up some space, then run Setup again. Nothing has been changed.',
      mbInformation, MB_OK, IDOK);
    Result := False;
  end;
end;

procedure InitializeWizard;
var T: String;
begin
  if (PF('existing') = '1') and (not AddOnly) then
  begin
    WizardForm.WelcomeLabel1.Caption := 'Update GameLogger';
    T := 'GameLogger is already installed on this PC';
    if PF('existingver') <> '' then T := T + ' (version ' + PF('existingver') + ')';
    T := T + '. Setup will update it to version {#AppVer}.' + #13#10 + #13#10 +
#ifdef AMD
         'New in 3.0: a redesigned dashboard with recap slides, trophies, a full Guide, share cards, light and dark ' +
         'looks and Ctrl+K search, plus sessions grouped by day and automatic FPS caps. HDRScopes, for live HDR ' +
         'scopes, now comes with it too.' + #13#10 + #13#10 +
#else
         'New in 3.0: a redesigned dashboard with recap slides, trophies, a full Guide, share cards, light and dark ' +
         'looks and Ctrl+K search, plus curve history in the Overclock lab and automatic FPS caps. HDRScopes, for live ' +
         'HDR scopes, now comes with it too.' + #13#10 + #13#10 +
#endif
         'Your saved sessions, settings, Clock sweep results and helper apps stay untouched. Click Next to update.';
  end
  else
  begin
    T := 'GameLogger records how every game you play runs (frame rate, smoothness, stutter, temperatures and power) ' +
         'and shows it on your own dashboard.' + #13#10 + #13#10 +
         'Graphics card: ' + GpuName + #13#10 + #13#10;
    if CompareText(PF('old'), 'C:\GameLogger') = 0 then
      T := T + 'Your older GameLogger is updated. Your sessions and settings come across, and the old folder is kept as ' +
           '"C:\GameLogger (old)" until you delete it.' + #13#10 + #13#10
    else if PF('old') <> '' then
      T := T + 'Your older GameLogger in ' + PF('old') + ' is replaced by this one. Your sessions and settings come across, ' +
           'and that folder is left as it is until you delete it.' + #13#10 + #13#10;
    T := T + 'Setup asks nothing about your PC. It takes about three minutes, then GameLogger is on and watching for games.';
  end;
  WizardForm.WelcomeLabel2.Caption := T;

  MvoltPage := CreateInputOptionPage(wpSelectComponents,
    'mVolt+ (advanced, most people should skip this)', 'Only for RTX 50 graphics cards',
    'mVolt+ unlocks settings your graphics card normally keeps locked: power past the card''s own maximum, and the XBAR ' +
    'and SYS clocks. Wrong settings can crash games or black-screen your PC. Extra power through the card''s 12V power ' +
    'connector can overheat or melt it, and it may affect your warranty. GameLogger works fully without it.',
    True, False);
  MvoltPage.Add('Don''t install mVolt+ (recommended)');
  MvoltPage.Add('Install mVolt+. I understand it''s an advanced tool that can damage my graphics card if used wrongly.');
  MvoltPage.Values[0] := True;
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := False;
  if (PageID = wpWelcome) and AddOnly then Result := True;
  if (PageID = wpSelectComponents) and ((not AnyExtras) or ((PF('existing') = '1') and (not AddOnly))) then Result := True;
  if (MvoltPage <> nil) and (PageID = MvoltPage.ID) then Result := (not WantsMvoltPage) or ((PF('existing') = '1') and (not AddOnly));
end;

function ReadState(Key: String): String;
var Lines: TArrayOfString; I: Integer;
begin
  Result := '';
  if LoadStringsFromFile(ExpandConstant('{tmp}\state.txt'), Lines) then
    for I := 0 to GetArrayLength(Lines) - 1 do
      if Pos(Key + '=', Lines[I]) = 1 then Result := Copy(Lines[I], Length(Key) + 2, Length(Lines[I]));
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var RC: Integer;
begin
  Result := '';
  ExtractTemporaryFile('preinstall.ps1');
  if (not Exec('powershell.exe', '-NoProfile -ExecutionPolicy Bypass -File "' + ExpandConstant('{tmp}\preinstall.ps1') +
      '" -App "' + ExpandConstant('{app}') + '" -Old "' + PF('old') + '" -State "' + ExpandConstant('{tmp}\state.txt') + '"',
      '', SW_HIDE, ewWaitUntilTerminated, RC)) or (RC <> 0) then
    Result := 'GameLogger couldn''t be closed so it can be updated. Close any game that''s running and the GameLogger ' +
              'window, then run Setup again. Nothing has been changed.';
end;

procedure CurStepChanged(CurStep: TSetupStep);
var RC: Integer; Mv, Dst: String;
begin
  if CurStep <> ssPostInstall then exit;
  Mv := '0';
  if WantsMvoltPage and MvoltPage.Values[1] then Mv := '1';
  WizardForm.StatusLabel.Caption := 'Setting GameLogger up for this PC (a minute or two)...';
  WizardForm.ProgressGauge.Style := npbstMarquee;
#ifndef AMD
  // RHI asks first-run questions only when it has no settings: give it the "I'll manage ReShade myself" ones,
  // as the signed-in user (RHI keeps them in their AppData), before postinstall installs RHI.
  // RHI's own installer opens RHI at the end of a silent install, so this has to come first.
  if WizardIsComponentSelected('rhi') and (not RhiInstalled) then
    ExecAsOriginalUser('powershell.exe', '-NoProfile -ExecutionPolicy Bypass -File "' + ExpandConstant('{app}\setup\rhi-seed.ps1') +
      '" -Log "' + ExpandConstant('{app}\setup\setup.log') + '"', '', SW_HIDE, ewWaitUntilTerminated, RC);
#endif
  Exec('powershell.exe', '-NoProfile -ExecutionPolicy Bypass -File "' + ExpandConstant('{app}\setup\postinstall.ps1') +
    '" -App "' + ExpandConstant('{app}') + '" -OldNow "' + ReadState('oldnow') + '" -Bundle "' + ExpandConstant('{tmp}') +
    '" -Components "' + WizardSelectedComponents(False) + '" -Mvolt ' + Mv, '', SW_HIDE, ewWaitUntilTerminated, RC);
#ifndef AMD
  if WizardIsComponentSelected('scskiller') and FileExists(ExpandConstant('{tmp}\SCSKiller-Setup.exe')) then
  begin
    // SCSKiller installs for the signed-in user, so it runs as them, not as admin. Copy it out of the admin {tmp}
    // first so the original user always has read access, and note it if the install fails.
    WizardForm.StatusLabel.Caption := 'Installing SCSKiller...';
    Dst := ExpandConstant('{app}\setup\SCSKiller-Setup.exe');
    if CopyFile(ExpandConstant('{tmp}\SCSKiller-Setup.exe'), Dst, False) then
    begin
      if (not ExecAsOriginalUser(Dst, '--silent', '', SW_SHOWNORMAL, ewWaitUntilTerminated, RC)) or (RC <> 0) then
        SaveStringToFile(ExpandConstant('{app}\setup\setup-notes.txt'),
          'SCSKiller didn''t finish installing (code ' + IntToStr(RC) + '). You can install it later from Settings, This PC.' + #13#10, True);
      DeleteFile(Dst);
    end;
  end;
#endif
  // a copy of Setup, for the Install buttons in GameLogger's Settings and home page
  Dst := ExpandConstant('{app}\setup\GameLogger Setup.exe');
  if CompareText(ExpandConstant('{srcexe}'), Dst) <> 0 then
    CopyFile(ExpandConstant('{srcexe}'), Dst, False);
  WizardForm.ProgressGauge.Style := npbstNormal;
end;

procedure CurPageChanged(CurPageID: Integer);
var Lines: TArrayOfString; I: Integer; T: String;
begin
  if CurPageID <> wpFinished then exit;
  T := 'GameLogger is on and watching for games. Just play: each session appears on the dashboard a few seconds ' +
       'after you quit the game. The GameLogger icon on your desktop opens it.';
#ifndef AMD
  if WizardIsComponentSelected('rhi') and RhiInstalled then
    T := T + #13#10 + #13#10 + 'RHI has opened and is looking through your games for the first time. That can take ' +
         'several minutes, and its list stays grey until it''s done: leave it open until your games appear.';
#endif
  if LoadStringsFromFile(ExpandConstant('{app}\setup\setup-notes.txt'), Lines) and (GetArrayLength(Lines) > 0) then
  begin
    T := T + #13#10 + #13#10 + 'A few things to look at:';
    for I := 0 to GetArrayLength(Lines) - 1 do
      if Trim(Lines[I]) <> '' then T := T + #13#10 + '- ' + Lines[I];
  end;
  WizardForm.FinishedLabel.Caption := T;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var D: String;
begin
  if CurUninstallStep <> usPostUninstall then exit;
  D := ExpandConstant('{app}');
  if DirExists(D + '\data') and (not UninstallSilent) then
  begin
    if MsgBox('GameLogger is removed. Your saved sessions and settings are still in ' + D + '.' + #13#10 + #13#10 +
              'Delete them too? This can''t be undone.', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
      DelTree(D, True, True, True);
  end;
end;
