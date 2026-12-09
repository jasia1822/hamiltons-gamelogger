# Builds one of Hamiltons GameLogger's installers into installer\Output:
#   (default) Hamiltons GameLogger Setup.exe, for NVIDIA cards
#   -AMD      Hamiltons GameLogger Setup (AMD).exe, for AMD Radeon cards (no NVIDIA-only extras)
#   -Update   Hamiltons GameLogger Update.exe, the small updater for an existing install (either edition)
# Steps: stage the program (src\), the docs (installer\files*) and a private embeddable Python in installer\stage,
# check that the staged Python runs GameLogger, then compile with Inno Setup 6. -StageOnly stops before compiling.
# installer\bundle must be filled first (fetch-bundle.ps1). Nothing is installed or registered on this PC.
# If installer\leakcheck.py exists (it's yours, not part of the repository), it checks the staged files too.
param([switch]$StageOnly, [switch]$AMD, [switch]$Update)
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$root = Split-Path $here -Parent
$src = Join-Path $root 'src'
$bundle = Join-Path $here 'bundle'
$stage = if ($Update) { Join-Path $here 'stage-update' } else { Join-Path $here 'stage' }
$app = Join-Path $stage 'app'
$name = 'Hamiltons GameLogger'
Add-Type -AssemblyName System.IO.Compression.FileSystem
$ver = (Select-String -Path (Join-Path $src 'gamelogger\__init__.py') -Pattern '__version__\s*=\s*"([^"]+)"').Matches[0].Groups[1].Value
$built = Get-Date -Format 'yyyy-MM-dd'
$iscc = @((Join-Path $env:LOCALAPPDATA 'Programs\Inno Setup 6\ISCC.exe'), (Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6\ISCC.exe'),
          (Join-Path $env:ProgramFiles 'Inno Setup 6\ISCC.exe')) | Where-Object { Test-Path $_ } | Select-Object -First 1

foreach ($need in 'hdrfix\hdrfix.exe', 'HDRScopes\HDRScopes.exe', 'PresentMon\PresentMon-2.6.0-x64.exe', 'HWiNFO\hwinfo-setup.exe',
                  'Python\python-3.12.10-embed-amd64.zip', 'RHI\RHI-Setup.exe', 'SCSKiller\SCSKiller-Setup.exe') {
  if (-not (Test-Path (Join-Path $bundle $need))) { throw "installer\bundle\$need is missing: run installer\fetch-bundle.ps1 first" }
}

function Copy-Program($to) {
  foreach ($d in 'gamelogger', 'dashboard', 'ClockSweep', 'assets') {
    # ClockSweep: only its code and README, never results or settings a test run left in src\ClockSweep
    $xd = @('__pycache__'); $xf = @('*.pyc', '*.bak*')
    if ($d -eq 'ClockSweep') { $xd += 'sweeps', 'stability', 'save-backups', 'launch'; $xf += '*.json', '*.flag', '*.log' }
    robocopy (Join-Path $src $d) (Join-Path $to $d) /E /XD @xd /XF @xf /NFL /NDL /NJH /NJS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "copying $d failed (robocopy $LASTEXITCODE)" }
  }
  Copy-Item (Join-Path $bundle 'hdrfix\hdrfix.exe') (Join-Path $to 'tools')
  # HDRScopes (GPL-3.0, portable): the release as published, plus its source in tools\HDRScopes\source
  robocopy (Join-Path $bundle 'HDRScopes') (Join-Path $to 'tools\HDRScopes') /E /R:2 /W:2 /NFL /NDL /NJH /NJS /NP | Out-Null
  if ($LASTEXITCODE -ge 8) { throw "copying HDRScopes failed (robocopy $LASTEXITCODE)" }
  # the Android app, when make-release.ps1 (or phone\android\build_apk.py) has built it
  $apk = Join-Path $root 'phone\android\build\GameLogger.apk'
  if (Test-Path $apk) { New-Item -ItemType Directory -Force (Join-Path $to 'phone') | Out-Null; Copy-Item $apk (Join-Path $to 'phone\GameLogger.apk') }
  else { Write-Host "   (no Android app: phone\android\build\GameLogger.apk isn't built, so phones get the browser instead)" }
}
function Check-Leaks($dir, $py) {
  $lc = Join-Path $here 'leakcheck.py'
  if (-not (Test-Path $lc)) { return }
  & $py -I $lc $dir | Select-Object -Last 3
  if ($LASTEXITCODE -ne 0) { throw "the leak check found something personal in $dir" }
}

if ($Update) {
  Write-Host "1. staging the updater ($ver)"
  if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
  New-Item -ItemType Directory -Force $app, (Join-Path $app 'tools'), (Join-Path $app 'setup'), (Join-Path $stage 'docs-nv'), (Join-Path $stage 'docs-amd') | Out-Null
  Copy-Program $app
  Copy-Item (Join-Path $here 'scripts\postinstall.ps1'), (Join-Path $here 'scripts\uninstall-steps.ps1'), (Join-Path $here 'scripts\rhi-seed.ps1') (Join-Path $app 'setup')
  Copy-Item (Join-Path $here 'files\*') (Join-Path $stage 'docs-nv')
  Copy-Item (Join-Path $here 'files-amd\*') (Join-Path $stage 'docs-amd')
  Set-Content (Join-Path $stage 'docs-nv\VERSION.txt') "$name $ver, built $built" -Encoding ASCII
  Set-Content (Join-Path $stage 'docs-amd\VERSION.txt') "$name $ver (AMD), built $built" -Encoding ASCII
  $py = (Get-Command python, py -ErrorAction SilentlyContinue | Select-Object -First 1).Source
  if ($py) { foreach ($chk in $app, (Join-Path $stage 'docs-nv'), (Join-Path $stage 'docs-amd')) { Check-Leaks $chk $py } }
  if ($StageOnly) { exit 0 }
  Write-Host "2. compiling the updater"
  if (-not $iscc) { throw "Inno Setup 6 isn't installed (https://jrsoftware.org/isdl.php)" }
  & $iscc /Q "/DAppVer=$ver" (Join-Path $here 'GameLogger-Update.iss')
  if ($LASTEXITCODE -ne 0) { throw "Inno Setup couldn't build the updater (exit $LASTEXITCODE)" }
  $out = Get-Item (Join-Path $here "Output\$name Update.exe")
  "{0}  {1:N2} MB  sha256 {2}" -f $out.FullName, ($out.Length / 1MB), (Get-FileHash $out.FullName -Algorithm SHA256).Hash
  exit 0
}

Write-Host "1. staging $(if ($AMD) { 'the AMD edition' } else { 'the NVIDIA edition' }) ($ver)"
if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
New-Item -ItemType Directory -Force $app, (Join-Path $app 'tools'), (Join-Path $app 'setup') | Out-Null
Copy-Program $app
Copy-Item (Join-Path $bundle 'PresentMon\PresentMon-2.6.0-x64.exe') (Join-Path $app 'tools')
Copy-Item (Join-Path $here 'files\*') $app
if ($AMD) { Copy-Item (Join-Path $here 'files-amd\*') $app -Force }        # the AMD edition's own READ ME, README, THIRD-PARTY
Copy-Item (Join-Path $here 'scripts\postinstall.ps1'), (Join-Path $here 'scripts\uninstall-steps.ps1'), (Join-Path $here 'scripts\rhi-seed.ps1') (Join-Path $app 'setup')
Set-Content (Join-Path $app 'VERSION.txt') "$name $ver$(if ($AMD) { ' (AMD)' }), built $built" -Encoding ASCII

# Python: the embeddable build, its packages unpacked into Lib\site-packages, and a path file that finds GameLogger
$py = Join-Path $app 'python'
[IO.Compression.ZipFile]::ExtractToDirectory((Join-Path $bundle 'Python\python-3.12.10-embed-amd64.zip'), $py)
$sp = Join-Path $py 'Lib\site-packages'
New-Item -ItemType Directory -Force $sp | Out-Null
Get-ChildItem (Join-Path $bundle 'Python\wheels\*.whl') | ForEach-Object { [IO.Compression.ZipFile]::ExtractToDirectory($_.FullName, $sp) }
# ".." is GameLogger's folder (for -m gamelogger); ClockSweep's scripts import each other by name
Set-Content (Join-Path $py 'python312._pth') "python312.zip`r`n.`r`nLib\site-packages`r`n..`r`n..\ClockSweep`r`nimport site" -Encoding ASCII
$r = & (Join-Path $py 'python.exe') -c "import gamelogger, gamelogger.server, gamelogger.watcher, gamelogger.tray, gamelogger.hdr, gamelogger.hdrmod, gamelogger.nvprofile, gamelogger.screenshots, gamelogger.fpscap, gamelogger.backups, gamelogger.overlay, gamelogger.features, gamelogger.helpfile, gamelogger.remote, gamelogger.tv, gamelogger.audio, gamelogger.abhistory, gamelogger.panel, numpy, psutil, PIL, pystray, sqlite3; import absafe, afterburner, sweep, stability; print('ok', gamelogger.__version__)" 2>&1
Get-ChildItem $app -Recurse -Directory -Filter __pycache__ | Remove-Item -Recurse -Force
if ("$r" -notmatch '^ok') { throw "the staged Python can't run GameLogger: $r" }
Write-Host "   staged Python runs GameLogger $ver"
Check-Leaks $app (Join-Path $py 'python.exe')
if ($StageOnly) { exit 0 }

Write-Host "2. compiling"
if (-not $iscc) { throw "Inno Setup 6 isn't installed (https://jrsoftware.org/isdl.php)" }
if ($AMD) { & $iscc /Q /DAMD "/DAppVer=$ver" (Join-Path $here 'GameLogger.iss') }
else { & $iscc /Q "/DAppVer=$ver" (Join-Path $here 'GameLogger.iss') }
if ($LASTEXITCODE -ne 0) { throw "Inno Setup couldn't build Setup (exit $LASTEXITCODE)" }
$out = Get-Item (Join-Path $here "Output\$name Setup$(if ($AMD) { ' (AMD)' }).exe")
"{0}  {1:N0} MB  sha256 {2}" -f $out.FullName, ($out.Length / 1MB), (Get-FileHash $out.FullName -Algorithm SHA256).Hash
exit 0
