# Run by GameLogger Setup just before it copies files (as admin). Closes GameLogger (a session in progress is saved
# first) and, when an older edition lives in the install folder, renames that folder to "GameLogger (old)" so nothing
# of it is overwritten. Exit 0 = go ahead; anything else = Setup stops and nothing has been changed.
param(
  [Parameter(Mandatory = $true)][string]$App,
  [string]$Old = '',
  [Parameter(Mandatory = $true)][string]$State
)
$ErrorActionPreference = 'Continue'
$App = $App.TrimEnd('\'); $Old = $Old.TrimEnd('\')
$log = Join-Path $env:TEMP 'GameLogger-setup-preinstall.log'
function Log($t) { Add-Content -Path $log -Value ("{0:HH:mm:ss} {1}" -f (Get-Date), $t) -Encoding UTF8 }
Log "preinstall: App=$App Old=$Old"

function Stop-GameLogger($py, $folder) {
  if (Test-Path $py) {
    Log "asking GameLogger in $folder to switch off"
    $p = Start-Process -FilePath $py -ArgumentList '-m', 'gamelogger', 'off' -WorkingDirectory $folder -WindowStyle Hidden -PassThru
    if (-not $p.WaitForExit(90000)) { Log "  'off' didn't finish in 90 s"; try { $p.Kill() } catch { } }
  }
  $tools = Join-Path $folder 'tools'
  $pm = Get-ChildItem $tools -Filter 'PresentMon*-x64.exe' -ErrorAction SilentlyContinue | Select-Object -First 1
  if ($pm) { & $pm.FullName --session_name GameLogger --terminate_existing_session 2>&1 | Out-Null }
  # only GameLogger's own Python and its PresentMon, never anything else: not Setup's own copy in setup\ (Repair and
  # the Install buttons run Setup from there), not the uninstaller, not a helper app kept in tools\
  $mine = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
    $x = $_.ExecutablePath
    $x -and ($x.StartsWith($folder + '\python\', 'OrdinalIgnoreCase') -or $x.StartsWith($folder + '\.venv\', 'OrdinalIgnoreCase') -or
             ($x.StartsWith($folder + '\tools\', 'OrdinalIgnoreCase') -and (Split-Path $x -Leaf) -like 'PresentMon*.exe')) }
  foreach ($m in $mine) { Log "  closing $($m.Name) ($($m.ProcessId))"; Stop-Process -Id $m.ProcessId -Force -ErrorAction SilentlyContinue }
  Start-Sleep -Seconds 2
}

if (Test-Path $App) { Stop-GameLogger (Join-Path $App 'python\python.exe') $App }
if ($Old -and (Test-Path $Old)) { Stop-GameLogger (Join-Path $Old '.venv\Scripts\python.exe') $Old }

$oldNow = $Old
if ($Old -and ($Old -ieq $App) -and (Test-Path $Old)) {
  # the older edition is where this one goes: keep it whole under another name
  $dest = "$App (old)"; $n = 2
  while (Test-Path $dest) { $dest = "$App (old $n)"; $n++ }
  $ok = $false
  for ($try = 1; $try -le 5 -and -not $ok; $try++) {
    try { Rename-Item -LiteralPath $Old -NewName (Split-Path $dest -Leaf) -ErrorAction Stop; $ok = $true }
    catch { Log "  rename try $try failed: $_"; Start-Sleep -Seconds 3 }
  }
  if (-not $ok) { Log "couldn't rename $Old"; exit 2 }
  Log "renamed $Old to $dest"
  $oldNow = $dest
}
[IO.File]::WriteAllLines($State, @("oldnow=$oldNow"), (New-Object Text.UTF8Encoding($false)))
exit 0
