# Run by Hamiltons GameLogger Update.exe after preinstall.ps1 has cleanly stopped GameLogger.
# Backs up existing code, applies the lightweight update (code + dashboard + hdrfix + HDRScopes + docs) without touching
# data\, config.json, python\, PresentMon, or any helper apps, verifies imports, and switches GameLogger back on.
param(
  [Parameter(Mandatory = $true)][string]$App,
  [Parameter(Mandatory = $true)][string]$Payload,
  [int]$IsAMD = 0,
  [string]$NewVer = '3.0.0',
  [switch]$DryRun
)
$ErrorActionPreference = 'Continue'
$App = $App.TrimEnd('\')
$Payload = $Payload.TrimEnd('\')
$py = Join-Path $App 'python\python.exe'
$setupDir = Join-Path $App 'setup'
New-Item -ItemType Directory -Force -Path $setupDir, (Join-Path $App 'tools') | Out-Null
$log = Join-Path $setupDir 'update.log'
$notes = New-Object System.Collections.Generic.List[string]
function Log($t) { Add-Content -Path $log -Value ("{0:yyyy-MM-dd HH:mm:ss} {1}" -f (Get-Date), $t) -Encoding UTF8 }
function Note($t) { Log "NOTE $t"; $notes.Add($t) }

Log "---- update-apply: App=$App Payload=$Payload IsAMD=$IsAMD NewVer=$NewVer DryRun=$DryRun"
Get-Content (Join-Path $env:TEMP 'GameLogger-setup-preinstall.log') -ErrorAction SilentlyContinue | ForEach-Object { Log "  pre: $_" }

if (-not (Test-Path $py)) {
  Note "GameLogger's Python wasn't found in $App. Run the full GameLogger Setup instead."
  [IO.File]::WriteAllLines((Join-Path $setupDir 'update-notes.txt'), $notes, (New-Object Text.UTF8Encoding($false)))
  exit 2
}

# 1. Backup existing code folders before replacing (never touches data\ or config.json)
$ts = Get-Date -Format 'yyyyMMdd-HHmmss'
$bk = Join-Path $setupDir "before-update-$ts"
New-Item -ItemType Directory -Force -Path $bk | Out-Null
foreach ($d in 'gamelogger', 'dashboard') {
  $srcD = Join-Path $App $d
  if (Test-Path $srcD) {
    robocopy $srcD (Join-Path $bk $d) /E /XD __pycache__ /XF *.pyc /NFL /NDL /NJH /NJS /NP | Out-Null
  }
}
# ClockSweep: only its code (its results, settings and save backups aren't touched by the update)
if (Test-Path (Join-Path $App 'ClockSweep')) {
  robocopy (Join-Path $App 'ClockSweep') (Join-Path $bk 'ClockSweep') *.py *.md /NFL /NDL /NJH /NJS /NP | Out-Null
}
if (Test-Path (Join-Path $App 'VERSION.txt')) {
  Copy-Item (Join-Path $App 'VERSION.txt') $bk -ErrorAction SilentlyContinue
}
Log "backed up previous code to $bk"

# Keep only the 3 most recent code backups so setup\ stays tidy
Get-ChildItem $setupDir -Directory -Filter 'before-update-*' -ErrorAction SilentlyContinue |
  Sort-Object Name -Descending | Select-Object -Skip 3 |
  ForEach-Object { Remove-Item $_.FullName -Recurse -Force -ErrorAction SilentlyContinue }

# 2. Replace the code folders. gamelogger, dashboard and assets hold only code, so they're mirrored (old files that are
#    gone in the new version go too). ClockSweep also holds the user's Clock sweep results, settings, save backups and
#    the Afterburner restore file (pending_restore.json), so its code is copied over the top and nothing is deleted.
$appSrc = Join-Path $Payload 'app'
$copyOk = $true
foreach ($d in 'gamelogger', 'dashboard', 'ClockSweep', 'assets', 'phone') {
  $from = Join-Path $appSrc $d
  if (Test-Path $from) {
    $mode = if ($d -eq 'ClockSweep') { '/E' } else { '/MIR' }
    robocopy $from (Join-Path $App $d) $mode /XD __pycache__ /XF *.pyc /NFL /NDL /NJH /NJS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) {
      Note "Couldn't update $d (robocopy $LASTEXITCODE)."
      $copyOk = $false
    }
  }
}

# 3. Copy hdrfix.exe and HDRScopes (and never touch PresentMon or anything else in tools\)
$hdrfix = Join-Path $appSrc 'tools\hdrfix.exe'
if (Test-Path $hdrfix) {
  Copy-Item $hdrfix (Join-Path $App 'tools\hdrfix.exe') -Force
  Log "updated tools\hdrfix.exe"
}
# HDRScopes is portable: its files go over the top, so the settings.ini it keeps beside itself stays as it is.
# Files it already has unchanged are skipped, so an open HDRScopes only matters the first time it's added.
$hs = Join-Path $appSrc 'tools\HDRScopes'
if (Test-Path $hs) {
  robocopy $hs (Join-Path $App 'tools\HDRScopes') /E /R:2 /W:2 /NFL /NDL /NJH /NJS /NP | Out-Null
  if ($LASTEXITCODE -ge 8) { Note "HDRScopes couldn't be added (it may have been open). Close it and run the update again." }
  else { Log "updated tools\HDRScopes" }
}

# 4. Copy edition-matched docs, VERSION.txt, and updated setup scripts (never touching setup logs or backups)
$docsDir = Join-Path $Payload $(if ($IsAMD -eq 1) { 'docs-amd' } else { 'docs-nv' })
if (Test-Path $docsDir) {
  Copy-Item (Join-Path $docsDir '*') $App -Force
  Log "updated docs from $(Split-Path $docsDir -Leaf)"
}
$setupSrc = Join-Path $appSrc 'setup'
if (Test-Path $setupSrc) {
  Copy-Item (Join-Path $setupSrc '*.ps1') $setupDir -Force -ErrorAction SilentlyContinue
  Log "updated setup scripts"
}

# 5. Clear stale __pycache__ and unblock new files
foreach ($d in 'gamelogger', 'ClockSweep') {
  Get-ChildItem (Join-Path $App $d) -Recurse -Directory -Filter '__pycache__' -ErrorAction SilentlyContinue |
    Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
}
foreach ($d in 'gamelogger', 'dashboard', 'ClockSweep', 'assets', 'phone', 'tools', 'setup') {
  $p = Join-Path $App $d
  if (Test-Path $p) {
    Get-ChildItem $p -Recurse -File -ErrorAction SilentlyContinue | Unblock-File -ErrorAction SilentlyContinue
  }
}

# 6. Verify GameLogger's Python imports the updated modules cleanly
$r = & $py -c "import gamelogger, gamelogger.server, gamelogger.watcher, gamelogger.tray, gamelogger.hdr, gamelogger.hdrmod, gamelogger.nvprofile, gamelogger.screenshots, gamelogger.fpscap, gamelogger.backups, gamelogger.overlay, gamelogger.features, gamelogger.helpfile, gamelogger.remote, gamelogger.tv, gamelogger.audio, gamelogger.abhistory, numpy, psutil, PIL, pystray, sqlite3; import absafe, afterburner; print('ok', gamelogger.__version__)" 2>&1
Log "python check: $r"
if ("$r" -notmatch '^ok') {
  Note "Python check failed after update ($r). Your previous version was saved in $bk."
  $copyOk = $false
}

if ($DryRun) {
  Log "dry run: skipping registry version bump and switching on"
  [IO.File]::WriteAllLines((Join-Path $setupDir 'update-notes.txt'), $notes, (New-Object Text.UTF8Encoding($false)))
  if ($copyOk) { exit 0 } else { exit 3 }
}

# 7. Update Apps & Features displayed version if the Inno uninstall key exists
$uninsKey = 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\{6C2F8E41-93B7-4A5D-B0E2-7D4A1F9C3E58}_is1'
if (Test-Path $uninsKey) {
  try {
    $ed = if ($IsAMD -eq 1) { "(AMD)" } else { "" }
    Set-ItemProperty -Path $uninsKey -Name 'DisplayVersion' -Value ("$NewVer $ed".Trim()) -ErrorAction SilentlyContinue
    Log "updated DisplayVersion to $NewVer $ed"
  } catch { }
}

# 8. Switch GameLogger back on
$out = Join-Path $env:TEMP ("gl-upd-" + [guid]::NewGuid().ToString('N') + '.txt')
$p = Start-Process -FilePath $py -ArgumentList '-m', 'gamelogger', 'on' -WorkingDirectory $App -WindowStyle Hidden `
  -RedirectStandardOutput $out -RedirectStandardError "$out.err" -PassThru
$null = $p.Handle      # without this, PowerShell 5.1 loses ExitCode once the process ends (it reads as empty, not 0)
$done = $p.WaitForExit(60000)
foreach ($f in $out, "$out.err") {
  Get-Content $f -ErrorAction SilentlyContinue | ForEach-Object { Log "  on: $_" }
  Remove-Item $f -ErrorAction SilentlyContinue
}
if (-not $done) {
  try { $p.Kill() } catch { }
  Note "GameLogger took too long to switch back on. Open it from the desktop icon and press On."
} elseif ($p.ExitCode -ne 0) {
  Note "GameLogger didn't switch back on by itself. Open it from the desktop icon and press On."
} else {
  Log "GameLogger is back on"
}

[IO.File]::WriteAllLines((Join-Path $setupDir 'update-notes.txt'), $notes, (New-Object Text.UTF8Encoding($false)))
Log "---- update-apply finished with $($notes.Count) note(s)"
if ($copyOk) { exit 0 } else { exit 3 }
