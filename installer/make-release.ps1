# Builds all three installers one after the other (NVIDIA Setup, AMD Setup, Update) into installer\Output, then
# zips each with its READ ME FIRST, ready to attach to a GitHub release:
#   Hamiltons-GameLogger-<version>-Setup-NVIDIA.zip, ...-Setup-AMD.zip, ...-Update.zip  (+ SHA256SUMS.txt)
# The Android app (phone\android) is built first when a JDK and the Android SDK are there (see build_apk.py).
# -Fetch runs fetch-bundle.ps1 first. Nothing is installed on this PC.
param([switch]$Fetch)
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$out = Join-Path $here 'Output'
$name = 'Hamiltons GameLogger'
$ver = (Select-String -Path (Join-Path (Split-Path $here -Parent) 'src\gamelogger\__init__.py') -Pattern '__version__\s*=\s*"([^"]+)"').Matches[0].Groups[1].Value
Add-Type -AssemblyName System.IO.Compression, System.IO.Compression.FileSystem

if ($Fetch) {
  & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $here 'fetch-bundle.ps1')
  if ($LASTEXITCODE -ne 0) { throw "fetch-bundle.ps1 failed (see above)" }
}
# the Android app (phone\android): needs a JDK and the Android SDK; without them the installers are built without it
Write-Host ""
Write-Host "==== GameLogger for Android" -ForegroundColor Cyan
$py = (Get-Command py, python -ErrorAction SilentlyContinue | Select-Object -First 1).Source
$apk = Join-Path (Split-Path $here -Parent) 'phone\android\build\GameLogger.apk'
if (Test-Path $apk) { Remove-Item $apk -Force }
if (-not $py) { Write-Warning "No Python on PATH, so the Android app wasn't built. Setup will offer phones the browser instead." }
else {
  & $py (Join-Path (Split-Path $here -Parent) 'phone\android\build_apk.py') --out $apk
  if ($LASTEXITCODE -eq 3) { Write-Warning "Setup will offer phones the browser instead of the Android app." }
  elseif ($LASTEXITCODE -ne 0) { throw "building the Android app failed (see above)" }
}
function Build([string]$what, [string[]]$a) {
  Write-Host ""
  Write-Host "==== $what" -ForegroundColor Cyan
  & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $here 'build.ps1') @a
  if ($LASTEXITCODE -ne 0) { throw "building $what failed (see above)" }
}
function Zip($zip, [hashtable]$files) {
  if (Test-Path $zip) { Remove-Item $zip -Force }
  $z = [IO.Compression.ZipFile]::Open($zip, 'Create')
  try {
    foreach ($n in $files.Keys) {
      [void][IO.Compression.ZipFileExtensions]::CreateEntryFromFile($z, $files[$n], $n, [IO.Compression.CompressionLevel]::Fastest)
    }
  } finally { $z.Dispose() }
  $z = [IO.Compression.ZipFile]::OpenRead($zip)           # read it back: every entry there, at the right size
  try {
    foreach ($n in $files.Keys) {
      $e = $z.GetEntry($n)
      if (-not $e -or $e.Length -ne (Get-Item $files[$n]).Length) { throw "$zip doesn't read back ($n)" }
    }
  } finally { $z.Dispose() }
}

Build "$name Setup (NVIDIA)" @()
Build "$name Setup (AMD)" @('-AMD')
Build "$name Update" @('-Update')

Write-Host ""
Write-Host "==== zips" -ForegroundColor Cyan
$z1 = Join-Path $out "$($name -replace ' ', '-')-$ver-Setup-NVIDIA.zip"
$z2 = Join-Path $out "$($name -replace ' ', '-')-$ver-Setup-AMD.zip"
$z3 = Join-Path $out "$($name -replace ' ', '-')-$ver-Update.zip"
Zip $z1 @{ "$name Setup.exe" = (Join-Path $out "$name Setup.exe"); 'READ ME FIRST.txt' = (Join-Path $here 'files\READ ME FIRST.txt') }
Zip $z2 @{ "$name Setup (AMD).exe" = (Join-Path $out "$name Setup (AMD).exe"); 'READ ME FIRST.txt' = (Join-Path $here 'files-amd\READ ME FIRST.txt') }
Zip $z3 @{ "$name Update.exe" = (Join-Path $out "$name Update.exe"); 'READ ME FIRST.txt' = (Join-Path $here 'files-update\READ ME FIRST.txt') }
$sums = foreach ($f in $z1, $z2, $z3) { "{0}  {1}" -f (Get-FileHash $f -Algorithm SHA256).Hash.ToLower(), (Split-Path $f -Leaf) }
Set-Content (Join-Path $out 'SHA256SUMS.txt') $sums -Encoding ASCII
foreach ($f in $z1, $z2, $z3) { "{0}  {1:N0} MB" -f (Split-Path $f -Leaf), ((Get-Item $f).Length / 1MB) }
Write-Host ""
Write-Host "Done: the zips and SHA256SUMS.txt are in $out" -ForegroundColor Green
exit 0
