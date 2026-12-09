# Run by GameLogger's uninstaller (as admin) before it removes GameLogger's files: switches GameLogger off, removes its
# scheduled tasks, shortcuts and firewall rules. Sessions (data folder) and the helper apps are left alone here.
param([string]$App = '')
$ErrorActionPreference = 'Continue'
if (-not $App) { $App = Split-Path $PSScriptRoot -Parent }
$App = $App.TrimEnd('\')
$py = Join-Path $App 'python\python.exe'
if (Test-Path $py) {
  $p = Start-Process -FilePath $py -ArgumentList '-m', 'gamelogger', 'off' -WorkingDirectory $App -WindowStyle Hidden -PassThru
  if (-not $p.WaitForExit(90000)) { try { $p.Kill() } catch { } }
}
$pm = Get-ChildItem (Join-Path $App 'tools') -Filter 'PresentMon*-x64.exe' -ErrorAction SilentlyContinue | Select-Object -First 1
if ($pm) { & $pm.FullName --session_name GameLogger --terminate_existing_session 2>&1 | Out-Null }
# only GameLogger's own Python and its PresentMon: the uninstaller itself runs from this folder too
Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
    $x = $_.ExecutablePath
    $x -and ($x.StartsWith($App + '\python\', 'OrdinalIgnoreCase') -or
             ($x.StartsWith($App + '\tools\', 'OrdinalIgnoreCase') -and (Split-Path $x -Leaf) -like 'PresentMon*.exe')) } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
foreach ($t in @('GameLogger Agent', 'GameLogger Autostart', 'GameLogger Panel', 'GameLogger Dashboard')) {
  schtasks /Delete /TN "$t" /F 2>&1 | Out-Null
}
$startDir = Join-Path ([Environment]::GetFolderPath('Programs')) 'GameLogger'
Remove-Item (Join-Path ([Environment]::GetFolderPath('Desktop')) 'GameLogger.lnk') -Force -ErrorAction SilentlyContinue
Remove-Item (Join-Path $App 'GameLogger.lnk') -Force -ErrorAction SilentlyContinue
Remove-Item $startDir -Recurse -Force -ErrorAction SilentlyContinue
netsh advfirewall firewall delete rule name="GameLogger (Python)" 2>&1 | Out-Null
netsh advfirewall firewall delete rule name="GameLogger dashboard (phone access)" 2>&1 | Out-Null
exit 0
