# Run by GameLogger Setup before its first page. Looks at the PC and writes key=value lines for Setup to read.
# Reads only: it changes nothing.
param([Parameter(Mandatory = $true)][string]$Out)
$ErrorActionPreference = 'SilentlyContinue'
$o = New-Object System.Collections.Generic.List[string]
function Put($k, $v) { $o.Add("$k=$v") }

# graphics cards: Windows' list, and nvidia-smi as a second opinion
$names = @(Get-CimInstance Win32_VideoController | ForEach-Object { "$($_.Name)".Trim() } | Where-Object { $_ })
$smi = Join-Path $env:SystemRoot 'System32\nvidia-smi.exe'
if (Test-Path $smi) {
  $smiOut = @(& $smi --query-gpu=name --format=csv,noheader 2>$null | ForEach-Object { "$_".Trim() } | Where-Object { $_ -and $_ -notmatch '(?i)has failed|couldn''t communicate' })
  if ($LASTEXITCODE -eq 0 -and $smiOut.Count -gt 0) { $names += $smiOut }
}
$names = @($names | Select-Object -Unique)
$nv = @($names | Where-Object { $_ -match '(?i)nvidia|geforce|quadro|titan' })
Put 'gpus' ($names -join '; ')
Put 'nvidia' ([int]($nv.Count -gt 0))
$best = 0; $bestName = ''
foreach ($n in $nv) {
  $s = 0
  if ($n -match '(?i)RTX\s*(\d{2})\d{2}') { $s = [int]$Matches[1] }
  elseif ($n -match '(?i)GTX\s*16\d{2}') { $s = 16 }
  elseif ($n -match '(?i)GTX\s*10\d{2}') { $s = 10 }
  elseif ($n -match '(?i)RTX') { $s = 20 }
  if ($s -ge $best) { $best = $s; $bestName = $n }
}
Put 'series' $best
Put 'gpu' $bestName
Put 'rtx' ([int]($best -ge 20))
# AMD Radeon cards, for the AMD edition: a graphics card, not the graphics built into a Ryzen processor
# ("AMD Radeon(TM) Graphics", "Radeon 780M Graphics", "Radeon Vega 8 Graphics")
$amd = @($names | Where-Object { $_ -match '(?i)radeon|\bamd\b' -and $_ -match '(?i)\bRX\s*\d|\bRX\s*Vega|radeon vii|radeon pro' })
Put 'amd' ([int]($amd.Count -gt 0))
Put 'amdgpu' $(if ($amd.Count) { $amd[0] } else { '' })

# A GameLogger run from its source folder (a developer's own copy) uses the same task names: Setup leaves it alone
# when that folder holds a file named KEEP-SETUP-AWAY (any extension).
$task = Get-ScheduledTask -TaskName 'GameLogger Agent'
$taskDir = if ($task) { "$($task.Actions[0].WorkingDirectory)".TrimEnd('\') } else { '' }
$blocked = [bool]($taskDir -and (Get-ChildItem $taskDir -Filter 'KEEP-SETUP-AWAY*' -File -ErrorAction SilentlyContinue))
Put 'blocked' ([int]$blocked)

# An older GameLogger: the 16 Nov edition and earlier ran from a .venv folder; this one runs from python\
$cands = @()
$k = Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\GameLogger'
if ($k -and $k.InstallLocation) { $cands += "$($k.InstallLocation)".TrimEnd('\') }
$kInno = Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\{6C2F8E41-93B7-4A5D-B0E2-7D4A1F9C3E58}_is1'
if ($kInno -and $kInno.InstallLocation) { $cands += "$($kInno.InstallLocation)".TrimEnd('\') }
if ($taskDir) { $cands += $taskDir }
$cands += 'C:\GameLogger'
$old = ''
$existing = ''; $existingVer = ''; $existingAmd = 0
foreach ($c in ($cands | Select-Object -Unique)) {
  if ((Test-Path (Join-Path $c '.venv\Scripts\python.exe')) -and (Test-Path (Join-Path $c 'gamelogger\__init__.py')) -and
      -not (Test-Path (Join-Path $c 'python\python.exe'))) {
    if (-not $old) { $old = $c }
  }
  if ((Test-Path (Join-Path $c 'python\python.exe')) -and (Test-Path (Join-Path $c 'gamelogger\__init__.py'))) {
    if (-not $existing) {
      $existing = $c
      $vf = Join-Path $c 'VERSION.txt'
      if (Test-Path $vf) {
        $vt = (Get-Content $vf -Raw -ErrorAction SilentlyContinue).Trim()
        if ($vt -match 'GameLogger\s+([0-9.]+)') { $existingVer = $Matches[1] }
        if ($vt -match '\(AMD\)') { $existingAmd = 1 }
      }
      if (-not $existingVer) {
        $init = Get-Content (Join-Path $c 'gamelogger\__init__.py') -Raw -ErrorAction SilentlyContinue
        if ($init -match '__version__\s*=\s*"([^"]+)"') { $existingVer = $Matches[1] }
      }
      if (-not $existingAmd -and ($amd.Count -gt 0) -and ($nv.Count -eq 0)) { $existingAmd = 1 }
    }
  }
}
Put 'old' $old
Put 'oldhasdata' ([int]([bool]$old -and (Test-Path (Join-Path $old 'data'))))
Put 'existing' ([int][bool]$existing)
Put 'appdir' $existing
Put 'existingver' $existingVer
Put 'existingamd' $existingAmd

# helper apps already on this PC (Setup never reinstalls or changes these)
$unins = @(Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*',
  'HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*',
  'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*' | Where-Object { $_.DisplayName })
function Has($rx) { @($unins | Where-Object { $_.DisplayName -match $rx }).Count -gt 0 }
$pfx = ${env:ProgramFiles(x86)}; $pf = $env:ProgramFiles; $la = $env:LOCALAPPDATA
Put 'ab' ([int]((Has '^MSI Afterburner') -or (Test-Path "$pfx\MSI Afterburner\MSIAfterburner.exe")))
$hwProc = @(Get-Process -Name 'HWiNFO64','HWiNFO' -ErrorAction SilentlyContinue | Where-Object { $_.Path })
Put 'hwinfo' ([int]((Has '^HWiNFO') -or (Test-Path "$pf\HWiNFO64\HWiNFO64.EXE") -or ($hwProc.Count -gt 0)))
Put 'rhi' ([int]((Has '^RHI\b') -or (Test-Path "$pf\RHI\RHI.exe")))
Put 'scs' ([int]((Has '^SCSKiller') -or (Test-Path "$la\SCSKiller.App\current\SCSKiller.exe")))
Put 'mvolt' ([int](@(Get-ChildItem "$pf\mVolt+", "$pfx\mVolt+" -Recurse -Filter 'mVolt+.exe').Count -gt 0))
# Standard (non-admin) Windows accounts: UAC elevates Setup to a different admin account, and Task Scheduler's
# RunLevel Highest never elevates a standard user, so PresentMon can't run for them.
$deskUser = (Get-CimInstance Win32_ComputerSystem -ErrorAction SilentlyContinue).UserName
$stdUser = 0
if ($deskUser -and ($deskUser -ine "$env:USERDOMAIN\$env:USERNAME")) {
  $inAdmin = $false
  try {
    $members = @(Get-LocalGroupMember -SID 'S-1-5-32-544' -ErrorAction Stop | ForEach-Object { $_.Name })
    $inAdmin = @($members | Where-Object { $_ -ieq $deskUser }).Count -gt 0
  } catch { }
  if (-not $inAdmin) { $stdUser = 1 }
}
Put 'stduser' $stdUser
$cDrive = Get-PSDrive -Name C -ErrorAction SilentlyContinue
Put 'freegb' $(if ($cDrive -and $null -ne $cDrive.Free) { [math]::Floor($cDrive.Free / 1GB) } else { 0 })
[IO.File]::WriteAllLines($Out, $o, (New-Object Text.UTF8Encoding($false)))
