# GameLogger Setup: gets RHI ready just before Setup installs it, so RHI opens straight to its game list.
# RHI shows its first-run welcome (ReShade choice, GitHub token, restore a backup) only when it has no
# settings file. This writes one holding exactly what RHI saves for "I'll manage it myself", so RHI never
# puts ReShade or shader packs into anyone's games. An RHI that has been used on this PC before is left alone.
# Checked against RHI 2.9.6.2 (RenoDXCommander\App.xaml.cs, OnLaunched / SetupWindow.OnComplete).
param([string]$Log = '')
function Say($m) {
  $m
  if ($Log) { try { Add-Content -Path $Log -Value ("{0:HH:mm:ss} {1}" -f (Get-Date), $m) } catch { } }
}
try {
  $dir = Join-Path $env:LOCALAPPDATA 'RHI'
  $f = Join-Path $dir 'settings.json'
  if ((Test-Path $f) -or (Test-Path "$f.bak")) { Say "RHI settings already here for $env:USERNAME (left as they are)"; exit 0 }
  New-Item -ItemType Directory -Force -Path $dir | Out-Null
  $json = '{"FirstLaunchSetupDone":"true","GlobalSkipRsUpdates":"true","CacheAllShaders":"false","GlobalShadersOff":"true"}'
  [IO.File]::WriteAllText($f, $json, (New-Object Text.UTF8Encoding($false)))
  Say "RHI set up for $env:USERNAME`: no first-run questions, ReShade left alone"
  exit 0
} catch {
  Say "RHI's settings couldn't be written ($($_.Exception.Message)); RHI will ask its first-run questions"
  exit 1
}
