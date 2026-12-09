# Fills installer\bundle with the apps Setup carries, each from its official download, each checked against the
# SHA-256 pinned below, and writes bundle\MANIFEST.txt. Safe to run again: files already there and correct are kept.
# Nothing is installed on this PC. Needs Python 3 (py or python on PATH) for pip to fetch the wheels.
#
# MSI Afterburner isn't here: its licence doesn't allow re-hosting it, so GameLogger's buttons open MSI's own page.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'     # Windows PowerShell's progress bar makes big downloads crawl
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$b = Join-Path $PSScriptRoot 'bundle'
$ua = @{ 'User-Agent' = 'hamiltons-gamelogger-build' }
$ghHeaders = @{ 'User-Agent' = 'hamiltons-gamelogger-build' }
if ($env:GITHUB_TOKEN) { $ghHeaders['Authorization'] = "Bearer $($env:GITHUB_TOKEN)" }
$log = New-Object System.Collections.Generic.List[string]
function Say($t) { Write-Host $t; $log.Add($t) }
function Sha($f) { (Get-FileHash $f -Algorithm SHA256).Hash.ToUpper() }

function Get-Pinned($url, $dest, $sha) {
  # downloads $url to $dest unless it's already there with the right SHA-256; three tries
  if ((Test-Path $dest) -and (Sha $dest) -eq $sha) { Say "  have $(Split-Path $dest -Leaf)"; return }
  New-Item -ItemType Directory -Force (Split-Path $dest) | Out-Null
  for ($i = 1; $i -le 3; $i++) {
    try {
      Say "  downloading $url"
      Invoke-WebRequest -Uri $url -OutFile "$dest.part" -UseBasicParsing -Headers $ua
      break
    } catch { if ($i -eq 3) { throw "couldn't download $url ($($_.Exception.Message))" }; Start-Sleep -Seconds (5 * $i) }
  }
  $got = Sha "$dest.part"
  if ($got -ne $sha) { Remove-Item "$dest.part"; throw "$(Split-Path $dest -Leaf): SHA-256 $got isn't the pinned $sha" }
  Move-Item "$dest.part" $dest -Force
}
New-Item -ItemType Directory -Force $b | Out-Null
Add-Type -AssemblyName System.IO.Compression, System.IO.Compression.FileSystem

Say "RHI 2.9.6.2 (GPL-3.0, github.com/RankFTW/RHI)"
Get-Pinned 'https://github.com/RankFTW/RHI/releases/download/RHI-2.9.6.2/RHI-Setup.exe' (Join-Path $b 'RHI\RHI-Setup.exe') `
  '0E60F581651394B1F56841D30729EAE00FB5C7187DB8A52DB4FBB09C3B505EFA'

Say "SCSKiller 1.4.9 (GPL-3.0 with additional permissions, github.com/BlueHeisenberg/SCSKiller)"
Get-Pinned 'https://github.com/BlueHeisenberg/SCSKiller/releases/download/v1.4.9/SCSKiller-Setup.exe' (Join-Path $b 'SCSKiller\SCSKiller-Setup.exe') `
  '44F24C90D623FC358953D60FE2E03BFF173BEEA1CA1BE2DD6DFEF11C726528BB'

Say "PresentMon 2.6.0 (MIT, Intel, github.com/GameTechDev/PresentMon)"
Get-Pinned 'https://github.com/GameTechDev/PresentMon/releases/download/v2.6.0/PresentMon-2.6.0-x64.exe' (Join-Path $b 'PresentMon\PresentMon-2.6.0-x64.exe') `
  'B2A706BC6AD475749E3B7E3409263AA1E6906D45BDCF993F6DBC0F660188F1AF'

Say "HWiNFO (freeware, free to distribute unmodified, hwinfo.com)"
# 8.60 from the mirror winget uses. That mirror only keeps the newest HWiNFO, so when 8.60 has gone, the newest
# version is taken from winget's own list on GitHub (download address and SHA-256 together): no winget needed.
$hw = Join-Path $b 'HWiNFO\hwinfo-setup.exe'
$hwVer = '8.60'
try {
  Get-Pinned 'https://www.sac.sk/download/utildiag/hwi_860x.exe' $hw 'A91126CF6BDBA645DA00B95BE7CA54157666391798042BB2037BC23BFFE791F9'
} catch {
  Say "  8.60 isn't there any more ($($_.Exception.Message)); taking the newest from winget's list"
  $dir = 'manifests/r/REALiX/HWiNFO'
  $vers = @(Invoke-RestMethod "https://api.github.com/repos/microsoft/winget-pkgs/contents/$dir" -Headers $ghHeaders |
            Where-Object { $_.type -eq 'dir' -and $_.name -match '^\d+(\.\d+)+$' } | ForEach-Object { $_.name } |
            Sort-Object { [version]$_ } -Descending)
  if (-not $vers) { throw "couldn't read winget's HWiNFO list" }
  $hwVer = $vers[0]
  $yaml = Invoke-RestMethod "https://raw.githubusercontent.com/microsoft/winget-pkgs/master/$dir/$hwVer/REALiX.HWiNFO.installer.yaml" -Headers $ua
  $url = [regex]::Match($yaml, 'InstallerUrl:\s*(\S+)').Groups[1].Value
  $sha = [regex]::Match($yaml, 'InstallerSha256:\s*([0-9A-Fa-f]{64})').Groups[1].Value.ToUpper()
  if (-not $url -or -not $sha) { throw "winget's HWiNFO $hwVer entry has no download address or SHA-256" }
  Get-Pinned $url $hw $sha
}
if ((Get-AuthenticodeSignature $hw).Status -ne 'Valid') { throw "HWiNFO installer signature isn't valid" }
Say "  HWiNFO $hwVer, signature valid$(if ($hwVer -ne '8.60') { ' (update the HWiNFO version in installer\files*\THIRD-PARTY.txt)' })"

Say "hdrfix 1.0.5 (MIT, github.com/bvibber/hdrfix)"
$hf = Join-Path $b 'hdrfix\hdrfix.exe'
if (-not ((Test-Path $hf) -and (Sha $hf) -eq '1F874F83BC19EF0801CC4616295CAB99BF63E098B1179B9B9B640773331613E4')) {
  $zip = Join-Path $b 'hdrfix\hdrfix-1.0.5-windows-x64.zip'
  New-Item -ItemType Directory -Force (Split-Path $zip) | Out-Null
  Invoke-WebRequest 'https://github.com/bvibber/hdrfix/releases/download/1.0.5/hdrfix-1.0.5-windows-x64.zip' -OutFile $zip -UseBasicParsing -Headers $ua
  $z = [IO.Compression.ZipFile]::OpenRead($zip)
  try {
    $e = $z.Entries | Where-Object { $_.Name -ieq 'hdrfix.exe' } | Select-Object -First 1
    if (-not $e) { throw "hdrfix.exe isn't in the hdrfix zip" }
    [IO.Compression.ZipFileExtensions]::ExtractToFile($e, $hf, $true)
  } finally { $z.Dispose() }
  Remove-Item $zip
  if ((Sha $hf) -ne '1F874F83BC19EF0801CC4616295CAB99BF63E098B1179B9B9B640773331613E4') { throw "hdrfix.exe isn't the pinned build" }
}
Say "  hdrfix.exe ok"

Say "HDRScopes 1.0.7 (GPL-3.0, github.com/Shadetail/HDRScopes), with its source"
$hs = Join-Path $b 'HDRScopes'
$rel = Join-Path $b 'HDRScopes-v1.0.7-win64.zip'
if (-not (Test-Path (Join-Path $hs 'HDRScopes.exe'))) {
  Get-Pinned 'https://github.com/Shadetail/HDRScopes/releases/download/v1.0.7/HDRScopes-v1.0.7-win64.zip' $rel `
    'FBA07EEDC0AC4C1900AA2938CE58AE615ADA17D3EDE65674E1C213E2F08AA653'
  $tmp = Join-Path $b 'HDRScopes-unzip'
  if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
  [IO.Compression.ZipFile]::ExtractToDirectory($rel, $tmp)
  New-Item -ItemType Directory -Force $hs | Out-Null
  Copy-Item (Join-Path $tmp 'HDRScopes-v1.0.7-win64\*') $hs -Recurse -Force
  Remove-Item $tmp -Recurse -Force
  Remove-Item $rel
}
$src = Join-Path $hs 'source\HDRScopes-1.0.7-source.zip'
if (-not (Test-Path $src)) {
  # the tag's source, without the README's screenshots (6 MB of pictures that nothing is built from)
  New-Item -ItemType Directory -Force (Split-Path $src) | Out-Null
  $full = Join-Path $b 'HDRScopes-1.0.7-source-full.zip'
  Invoke-WebRequest 'https://github.com/Shadetail/HDRScopes/archive/refs/tags/v1.0.7.zip' -OutFile $full -UseBasicParsing -Headers $ua
  $in = [IO.Compression.ZipFile]::OpenRead($full)
  $out = [IO.Compression.ZipFile]::Open($src, 'Create')
  try {
    foreach ($e in $in.Entries) {
      if ($e.FullName -like 'HDRScopes-1.0.7/docs/img/*') { continue }
      $ne = $out.CreateEntry($e.FullName, [IO.Compression.CompressionLevel]::Optimal)
      if (-not $e.FullName.EndsWith('/')) { $s = $e.Open(); $d = $ne.Open(); $s.CopyTo($d); $d.Dispose(); $s.Dispose() }
    }
  } finally { $out.Dispose(); $in.Dispose() }
  Remove-Item $full
}
Say "  HDRScopes.exe and its source ok"

Say "Python 3.12.10 embeddable (PSF licence, python.org)"
Get-Pinned 'https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip' (Join-Path $b 'Python\python-3.12.10-embed-amd64.zip') `
  '4ACBED6DD1C744B0376E3B1CF57CE906F9DC9E95E68824584C8099A63025A3C3'
Say "Python packages from PyPI (numpy BSD, psutil BSD, pystray LGPL-3.0, Pillow MIT-CMU, six MIT)"
$wheels = [ordered]@{
  'numpy-2.5.5-cp312-cp312-win_amd64.whl'    = '919EB420662B0B4BA34889DF503F3D5329775B0C1D5F7E5F5AF4FBA8315B1E30'
  'pillow-13.0.0-cp312-cp312-win_amd64.whl'  = 'FF3FE9EB621FBB9DB4C4BE33AB946F6BAC5F98AB50CA8D3260503653656C961B'
  'psutil-7.2.2-cp37-abi3-win_amd64.whl'     = 'EB7E81434C8D223EC4A219B5FC1C47D0417B12BE7EA866E24FB5AD6E84B3D988'
  'pystray-0.19.5-py2.py3-none-any.whl'      = 'A0C2229D02CF87207297C22D86FFC57C86C227517B038C0D3C59DF79295AC617'
  'six-1.17.0-py2.py3-none-any.whl'          = '4721F391ED90541FDDACAB5ACF947AA0D3DC7D27B2E1E8EDA2BE8970586C3274'
}
$wh = Join-Path $b 'Python\wheels'
New-Item -ItemType Directory -Force $wh | Out-Null
$missing = @($wheels.Keys | Where-Object { -not ((Test-Path (Join-Path $wh $_)) -and (Sha (Join-Path $wh $_)) -eq $wheels[$_]) })
if ($missing) {
  # @(...) keeps a one-item list a list ("python" alone would otherwise be read letter by letter below)
  $py = @(if (Get-Command python -ErrorAction SilentlyContinue) { 'python' } elseif (Get-Command py -ErrorAction SilentlyContinue) { 'py', '-3' } else { throw "Python 3 isn't installed (pip is used to fetch the wheels)" })
  $pipArgs = @($py | Select-Object -Skip 1) + @('-m', 'pip', 'download', '--disable-pip-version-check', '-q', '--no-deps',
    '--only-binary=:all:', '--platform', 'win_amd64', '--python-version', '3.12', '--implementation', 'cp', '-d', $wh,
    'numpy==2.5.5', 'pillow==13.0.0', 'psutil==7.2.2', 'pystray==0.19.5', 'six==1.17.0')
  & $py[0] @pipArgs
  if ($LASTEXITCODE -ne 0) { throw "pip download failed" }
}
foreach ($w in $wheels.Keys) {
  $f = Join-Path $wh $w
  if (-not (Test-Path $f)) { throw "$w wasn't downloaded" }
  if ((Sha $f) -ne $wheels[$w]) { throw "$w isn't the pinned build" }
}
Get-ChildItem $wh -Filter '*.whl' | Where-Object { -not $wheels.Contains($_.Name) } | Remove-Item -Force
Say "  wheels ok"

$rows = foreach ($f in Get-ChildItem $b -Recurse -File | Where-Object { $_.Name -ne 'MANIFEST.txt' }) {
  '{0,-62} {1,10:N0} KB  sha256={2}' -f $f.FullName.Substring($b.Length + 1), ($f.Length / 1KB), (Sha $f.FullName)
}
Set-Content -Path (Join-Path $b 'MANIFEST.txt') -Value (@("What Hamiltons GameLogger Setup carries. Made $(Get-Date -Format 'yyyy-MM-dd HH:mm').", "") + $rows) -Encoding UTF8
Say "Done: $([math]::Round((Get-ChildItem $b -Recurse -File | Measure-Object Length -Sum).Sum / 1MB)) MB in $b"
