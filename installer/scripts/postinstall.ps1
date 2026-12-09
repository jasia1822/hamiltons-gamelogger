# Run by GameLogger Setup after it has copied GameLogger's files (as admin). Brings sessions and settings across
# from an older edition, sets up the scheduled tasks, shortcuts and firewall rule, installs the helper apps that were
# ticked and aren't there yet, sets HWiNFO's logging hotkey and switches GameLogger on. Asks nothing.
# Every step is logged to setup\setup.log (the help file includes it). A step that fails is noted and the rest go on.
#
# -DryRun: for testing in a scratch folder: no scheduled tasks, firewall, shortcuts, registry, helper installs,
# HWiNFO or switching on; only the file steps and GameLogger's own commands run.
param(
  [Parameter(Mandatory = $true)][string]$App,
  [string]$OldNow = '',
  [string]$Bundle = '',
  [string]$Components = '',
  [int]$Mvolt = 0,
  [switch]$DryRun
)
$ErrorActionPreference = 'Continue'
$App = $App.TrimEnd('\'); $OldNow = $OldNow.TrimEnd('\')
$py = Join-Path $App 'python\python.exe'
$pyw = Join-Path $App 'python\pythonw.exe'
$icon = Join-Path $App 'assets\gamelogger.ico'
$setupDir = Join-Path $App 'setup'
New-Item -ItemType Directory -Force -Path $setupDir, (Join-Path $App 'tools'), (Join-Path $App 'data\logs') | Out-Null
$log = Join-Path $setupDir 'setup.log'
$notes = New-Object System.Collections.Generic.List[string]
function Log($t) { Add-Content -Path $log -Value ("{0:yyyy-MM-dd HH:mm:ss} {1}" -f (Get-Date), $t) -Encoding UTF8 }
function Note($t) { Log "NOTE $t"; $notes.Add($t) }
$comp = @($Components.ToLower().Split(',') | ForEach-Object { $_.Trim() } | Where-Object { $_ })
Log "---- postinstall: App=$App OldNow=$OldNow Components=$($comp -join ',') Mvolt=$Mvolt DryRun=$DryRun"
Get-Content (Join-Path $env:TEMP 'GameLogger-setup-preinstall.log') -ErrorAction SilentlyContinue | ForEach-Object { Log "  pre: $_" }

function Invoke-GL([string[]]$a, [int]$wait = 120) {
  # runs "python -m gamelogger ..." and returns its exit code (-1 if it didn't finish in time)
  $out = Join-Path $env:TEMP ("gl-" + [guid]::NewGuid().ToString('N') + '.txt')
  $p = Start-Process -FilePath $py -ArgumentList (@('-m', 'gamelogger') + $a) -WorkingDirectory $App -WindowStyle Hidden `
    -RedirectStandardOutput $out -RedirectStandardError "$out.err" -PassThru
  $null = $p.Handle      # without this, PowerShell 5.1 loses ExitCode once the process ends (it reads as empty, not 0)
  $done = $p.WaitForExit($wait * 1000)
  foreach ($f in $out, "$out.err") { Get-Content $f -ErrorAction SilentlyContinue | ForEach-Object { Log "    $_" }; Remove-Item $f -ErrorAction SilentlyContinue }
  if (-not $done) { try { $p.Kill() } catch { }; return -1 }
  return $p.ExitCode
}
function Run-Installer($exe, [string[]]$argList, $what, [int]$wait = 600) {
  if (-not (Test-Path $exe)) { Note "$what wasn't in Setup, so it wasn't installed."; return $false }
  Log "installing $what"
  $p = Start-Process -FilePath $exe -ArgumentList $argList -PassThru
  $null = $p.Handle      # keeps ExitCode readable (see Invoke-GL)
  if (-not $p.WaitForExit($wait * 1000)) { Note "$what's installer was still running after $($wait / 60) minutes."; return $false }
  Log "  $what installer exit code $($p.ExitCode)"
  return $true
}

# ---- 1. files: unblock, then bring sessions and settings across from an older edition
Get-ChildItem -Path $App -Recurse -File -ErrorAction SilentlyContinue |
  Where-Object { $_.FullName -notlike "$App\data\*" } | Unblock-File -ErrorAction SilentlyContinue
$carried = $false
if ($OldNow -and (Test-Path $OldNow) -and ($OldNow -ine $App)) {
  if ((Test-Path (Join-Path $OldNow 'data')) -and -not (Test-Path (Join-Path $App 'data\gamelogger.db'))) {
    Log "copying sessions from $OldNow\data"
    robocopy (Join-Path $OldNow 'data') (Join-Path $App 'data') /E /R:2 /W:2 /NFL /NDL /NJH /NJS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) { Note "Some of your old sessions couldn't be copied (robocopy $LASTEXITCODE). They're still in $OldNow." }
    else { Log "  sessions copied" }
  }
  $oc = Join-Path $OldNow 'config.json'
  if ((Test-Path $oc) -and -not (Test-Path (Join-Path $App 'config.json'))) {
    Copy-Item $oc (Join-Path $App 'config.json'); $carried = $true; Log "  settings copied from the older edition"
  }
}
$fresh = -not (Test-Path (Join-Path $App 'config.json'))

# ---- 2. GameLogger's own Python
$r = & $py -c "import gamelogger, numpy, psutil, PIL, pystray, sqlite3; print('ok', gamelogger.__version__)" 2>&1
Log "  python check: $r"
if ("$r" -notmatch '^ok') { Note "GameLogger's Python didn't start ($r). Run Setup again." }

# ---- 3. this PC: worked out, never asked. An upgrade keeps the answers given to the older edition's setup.
if ($fresh) {
  Invoke-GL @('configure') 60 | Out-Null                 # writes config.json with the defaults
  $set = @()
  try {
    $chassis = @((Get-CimInstance Win32_SystemEnclosure -ErrorAction Stop).ChassisTypes)
    $battery = @(Get-CimInstance Win32_Battery -ErrorAction SilentlyContinue).Count -gt 0
    $laptop = (@($chassis | Where-Object { $_ -in 8, 9, 10, 14, 30, 31, 32 }).Count -gt 0) -or ($battery -and @($chassis | Where-Object { $_ -in 1, 2 }).Count -gt 0)
    if ($laptop) { $set += 'psu_watts=240', 'pc_case_fans=2', 'pc_fan_w=1', 'pc_board_w=8', 'pc_other_w=5'; Log "  laptop" }
  } catch { }
  try { $sticks = @(Get-CimInstance Win32_PhysicalMemory -ErrorAction Stop).Count; if ($sticks -gt 0) { $set += "pc_ram_sticks=$sticks" } } catch { }
  # the currency of this PC's Windows region with its typical electricity price, in cents (Settings takes the user's own):
  # US average for 2026 (EIA), EU average for 2025 (Eurostat). Anywhere else keeps the UK default until it's set.
  try {
    $cur = [Globalization.RegionInfo]::CurrentRegion.ISOCurrencySymbol
    $typical = @{ 'USD' = '18'; 'EUR' = '29'; 'CAD' = '16'; 'AUD' = '34'; 'NZD' = '32' }
    if ($typical.ContainsKey($cur)) { $set += "currency=$cur", "electricity_p_per_kwh=$($typical[$cur])"; Log "  region's currency: $cur" }
  } catch { }
  if ($set) {
    $set += 'power_set_by_user=false'           # still typical values: the home page offers to set them
    if ((Invoke-GL (@('configure') + $set) 60) -ne 0) { Log "  couldn't save $($set -join ' ')" } else { Log "  set $($set -join ' ')" }
  }
}
if ($DryRun) { Log "dry run: stopping before Windows changes"; [IO.File]::WriteAllLines((Join-Path $setupDir 'setup-notes.txt'), $notes, (New-Object Text.UTF8Encoding($false))); exit 0 }

# ---- 4. the older edition's leftovers: its uninstall entry and shortcuts pointed at its .venv
$k = 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\GameLogger'
if (Test-Path $k) { Remove-Item $k -Recurse -Force -ErrorAction SilentlyContinue; Log "removed the older edition's uninstall entry" }
$ws = New-Object -ComObject WScript.Shell
foreach ($dir in @([Environment]::GetFolderPath('Desktop'), (Join-Path ([Environment]::GetFolderPath('Programs')) 'GameLogger'),
                    [Environment]::GetFolderPath('Programs'))) {
  Get-ChildItem $dir -Filter '*.lnk' -ErrorAction SilentlyContinue | ForEach-Object {
    try { $t = $ws.CreateShortcut($_.FullName); if ("$($t.TargetPath) $($t.Arguments)" -match '(?i)\\\.venv\\|uninstall\.bat') {
      if ($_.Name -match '(?i)gamelogger') { Remove-Item $_.FullName -Force; Log "  removed old shortcut $($_.FullName)" } } } catch { }
  }
}

# ---- 5. scheduled tasks (same names as before, so an upgrade simply replaces them)
$user = (Get-CimInstance Win32_ComputerSystem -ErrorAction SilentlyContinue).UserName      # who's signed in, not the admin
if (-not $user) { $user = "$env:USERDOMAIN\$env:USERNAME" }
Log "tasks for $user"
$taskOk = $true
function Add-Task($name, $arguments, $level, $desc, $multi, $trigger) {
  try {
    $action = New-ScheduledTaskAction -Execute $pyw -Argument $arguments -WorkingDirectory $App
    $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel $level
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
      -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances $multi -Priority 6
    $p = @{ TaskName = $name; Action = $action; Principal = $principal; Settings = $settings; Description = $desc; Force = $true; ErrorAction = 'Stop' }
    if ($trigger) { $p.Trigger = $trigger }
    Register-ScheduledTask @p | Out-Null
    return $true
  } catch { Note "Couldn't create the scheduled task '$name' ($_)."; return $false }
}
$logon = New-ScheduledTaskTrigger -AtLogOn -User $user
$logon.Delay = 'PT20S'
$taskOk = (Add-Task 'GameLogger Agent' '-m gamelogger agent' 'Highest' 'Starts and stops GameLogger with admin rights (for PresentMon) without a UAC prompt. Started by the GameLogger window.' 'Parallel' $null) -and $taskOk
$taskOk = (Add-Task 'GameLogger Autostart' '-m gamelogger agent --autostart' 'Highest' 'Starts GameLogger when you sign in, if you left it switched on.' 'IgnoreNew' $logon) -and $taskOk
$taskOk = (Add-Task 'GameLogger Panel' '-m gamelogger panel' 'Limited' 'Opens the GameLogger on/off window without admin rights (used by the tray icon).' 'Parallel' $null) -and $taskOk
$taskOk = (Add-Task 'GameLogger Dashboard' '-m gamelogger open-dashboard' 'Limited' 'Opens the GameLogger dashboard without admin rights (used by the tray icon).' 'Parallel' $null) -and $taskOk
Log "  tasks ok=$taskOk"

# ---- 6. shortcuts: desktop, Start menu and the GameLogger folder (the same places as before)
function New-Shortcut($path, $target, $arguments, $desc) {
  try {
    $l = $ws.CreateShortcut($path); $l.TargetPath = $target; $l.Arguments = $arguments; $l.WorkingDirectory = $App
    $l.IconLocation = "$icon,0"; $l.Description = $desc; $l.Save()
  } catch { Note "Couldn't create the shortcut $path ($_)." }
}
$startDir = Join-Path ([Environment]::GetFolderPath('Programs')) 'GameLogger'
New-Item -ItemType Directory -Force -Path $startDir | Out-Null
$desc = 'Switch GameLogger on or off and open your game performance dashboard'
foreach ($dir in @([Environment]::GetFolderPath('Desktop'), $startDir, $App)) {
  if ($dir -and (Test-Path $dir)) { New-Shortcut (Join-Path $dir 'GameLogger.lnk') $pyw '-m gamelogger panel' $desc }
}
$unins = Get-ChildItem $App -Filter 'unins*.exe' -ErrorAction SilentlyContinue | Sort-Object LastWriteTime | Select-Object -Last 1
if ($unins) { New-Shortcut (Join-Path $startDir 'Uninstall GameLogger.lnk') $unins.FullName '' 'Remove GameLogger from this PC' }
Log "shortcuts done"

# ---- 7. firewall: only GameLogger's Python, only the dashboard port, only on home (private) networks
try {
  $port = 8765
  try { $cj = Get-Content (Join-Path $App 'config.json') -Raw | ConvertFrom-Json; if ($cj.dashboard_port) { $port = [int]$cj.dashboard_port } } catch { }
  netsh advfirewall firewall delete rule name="GameLogger (Python)" 2>&1 | Out-Null
  foreach ($exe in @($py, $pyw)) {
    netsh advfirewall firewall add rule name="GameLogger (Python)" dir=in action=allow program="$exe" protocol=TCP localport=$port profile=private enable=yes 2>&1 | Out-Null
  }
  Log "firewall rule for port $port"
} catch { Note "Couldn't add the firewall rule for phone access ($_)." }

# ---- 8. helper apps: only the ones ticked, and only if they aren't on this PC already (never reinstalled or changed)
function Find-HWiNFO {
  $c = @()
  foreach ($p in @(Get-Process -Name 'HWiNFO64','HWiNFO' -ErrorAction SilentlyContinue)) {
    if ($p.Path) { $c += $p.Path }
  }
  foreach ($k in 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\HWiNFO64_is1', 'HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\HWiNFO64_is1') {
    try { $loc = (Get-ItemProperty -Path $k -ErrorAction Stop).InstallLocation; if ($loc) { $c += (Join-Path $loc 'HWiNFO64.exe') } } catch { }
  }
  $c += "$env:ProgramFiles\HWiNFO64\HWiNFO64.exe", "${env:ProgramFiles(x86)}\HWiNFO64\HWiNFO64.exe"
  foreach ($x in $c) { if ($x -and (Test-Path $x)) { return $x } }
  return $null
}
$hwExe = Find-HWiNFO
$hwNew = $false
if (-not $hwExe) {
  Run-Installer (Join-Path $Bundle 'hwinfo-setup.exe') @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/SP-') 'HWiNFO' | Out-Null
  $hwExe = Find-HWiNFO; $hwNew = [bool]$hwExe
  if (-not $hwExe) { Note "HWiNFO didn't install. GameLogger needs it: install it from hwinfo.com, then use Check setup in GameLogger." }
} else { Log "HWiNFO already here: $hwExe (left as it is)" }

$abExe = "${env:ProgramFiles(x86)}\MSI Afterburner\MSIAfterburner.exe"
if ($comp -contains 'afterburner') {
  if (Test-Path $abExe) { Log "Afterburner already here (left as it is)" }
  else {
    $ab = Get-ChildItem $Bundle -Filter 'MSIAfterburnerInstaller*.exe' -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($ab) { Run-Installer $ab.FullName @('/S') 'MSI Afterburner' 900 | Out-Null }
    if (-not (Test-Path $abExe)) { Note "MSI Afterburner didn't install. The Afterburner and Clock sweep features stay greyed out until it's there." }
  }
}
if ($comp -contains 'rhi') {
  if (Test-Path "$env:ProgramFiles\RHI\RHI.exe") { Log "RHI already here (left as it is)" }
  else {
    # Setup already gave the signed-in user RHI's "manage ReShade myself" settings. This covers the account
    # Setup runs as, in case it's a different one: RHI's installer opens RHI as that account at the end.
    $seed = Join-Path $PSScriptRoot 'rhi-seed.ps1'
    if (Test-Path $seed) { & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $seed | ForEach-Object { Log "  $_" } }
    Run-Installer (Join-Path $Bundle 'RHI-Setup.exe') @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/SP-') 'RHI' | Out-Null
    if (-not (Test-Path "$env:ProgramFiles\RHI\RHI.exe")) { Note "RHI didn't install. Update DLSS stays greyed out until it's there." }
  }
}
# SCSKiller installs for the signed-in user, so Setup starts it itself (not as admin) after this script

if ($Mvolt -eq 1) {
  # mVolt+ has no licence on its GitHub page, so it isn't inside Setup: fetched from its own release, if ticked
  try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    $rel = Invoke-RestMethod 'https://api.github.com/repos/b00nz/mVolt/releases/latest' -Headers @{ 'User-Agent' = 'GameLogger-Setup' } -TimeoutSec 30
    $a = $rel.assets | Where-Object { $_.name -eq 'mVolt+.exe' } | Select-Object -First 1
    if (-not $a) { throw "its latest release ($($rel.tag_name)) has no mVolt+.exe" }
    $dir = Join-Path $App 'tools\mVolt+'; New-Item -ItemType Directory -Force $dir | Out-Null
    $dest = Join-Path $dir 'mVolt+.exe'
    Invoke-WebRequest -Uri $a.browser_download_url -OutFile "$dest.part" -UseBasicParsing -TimeoutSec 300
    if ((Get-Item "$dest.part").Length -ne $a.size) { Remove-Item "$dest.part"; throw "the download was incomplete" }
    Move-Item "$dest.part" $dest -Force; Unblock-File $dest
    New-Shortcut (Join-Path $startDir 'mVolt+ (advanced).lnk') $dest '' 'mVolt+: advanced graphics card tuning. Read its warning first.'
    Log "mVolt+ $($rel.tag_name) downloaded"
  } catch { Note "mVolt+ couldn't be downloaded ($_). Get it from github.com/b00nz/mVolt if you still want it." }
}

# ---- 9. HWiNFO: open straight to its sensors (only a copy Setup installed or GameLogger already set up), and the hotkey
if ($hwExe) {
  if ($hwNew -or $OldNow) {
    try {
      $ini = Join-Path (Split-Path $hwExe) 'HWiNFO64.INI'
      $lines = New-Object System.Collections.Generic.List[string]
      if (Test-Path $ini) { foreach ($l in [IO.File]::ReadAllLines($ini, [Text.Encoding]::Default)) { $lines.Add($l) } }
      $start = -1; for ($i = 0; $i -lt $lines.Count; $i++) { if ($lines[$i].Trim() -ieq '[Settings]') { $start = $i; break } }
      if ($start -lt 0) { $lines.Insert(0, '[Settings]'); $start = 0 }
      $end = $lines.Count; for ($i = $start + 1; $i -lt $lines.Count; $i++) { if ($lines[$i].Trim().StartsWith('[')) { $end = $i; break } }
      foreach ($kv in @(@('SensorsOnly', '1'), @('ShowWelcomeAndProgress', '0'), @('OpenSystemSummary', '0'), @('AutoUpdate', '0'))) {
        $found = $false
        for ($i = $start + 1; $i -lt $end; $i++) { if ($lines[$i] -match ('^\s*' + $kv[0] + '\s*=')) { $lines[$i] = "$($kv[0])=$($kv[1])"; $found = $true; break } }
        if (-not $found) { $lines.Insert($end, "$($kv[0])=$($kv[1])"); $end++ }
      }
      [IO.File]::WriteAllLines($ini, $lines, [Text.Encoding]::Default)
      Log "HWiNFO opens straight to its sensors"
    } catch { Log "  couldn't update HWiNFO64.INI ($_)" }
  } else {
    try {
      $ini = Join-Path (Split-Path $hwExe) 'HWiNFO64.INI'
      $iniTxt = if (Test-Path $ini) { Get-Content $ini -Raw -ErrorAction SilentlyContinue } else { '' }
      if ($iniTxt -notmatch '(?mi)^\s*SensorsOnly\s*=\s*1\b') {
        Note "Your existing HWiNFO isn't set to Sensors-only. Tick 'Sensors-only' in HWiNFO's startup box (or use Check setup -> Fix it) so it opens straight to sensors next time."
      }
    } catch { }
  }
  # an existing HWiNFO logging hotkey is kept and GameLogger is set to press it; otherwise one is set up
  if ($true) {
    Log "HWiNFO's logging hotkey (HWiNFO may open and close)"
    $rc = Invoke-GL @('hwsetup') 240
    if ($rc -ne 0) { Note "HWiNFO's logging hotkey couldn't be set by itself. In the GameLogger window, switch it off, click Check setup, then Set it up for me." }
  }
}

# ---- 10. switch on
if ($taskOk) {
  if ((Invoke-GL @('on') 60) -ne 0) { Note "GameLogger didn't switch on by itself. Open it from the desktop icon and press On." }
  else { Log "GameLogger is on" }
} else { Note "GameLogger can't switch on without its scheduled tasks. Run Setup again." }
[IO.File]::WriteAllLines((Join-Path $setupDir 'setup-notes.txt'), $notes, (New-Object Text.UTF8Encoding($false)))
Log "---- postinstall finished with $($notes.Count) note(s)"
exit 0
