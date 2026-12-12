# SPDX-License-Identifier: MIT
# Builds the release folder and stages its card folder in <Drive>\joshua-<Version> on the Next's SD
# card for the installer board run, replacing a folder of that name left by an earlier
# run. Adds the four speech ROMs and one file that is not a ROM to its roms folder, and
# POGO.TAP to its currah folder.
# Usage: install-card.ps1 -Drive E: [-Version 0.6]   (default: VERSION in pi\Makefile)
# Needs build\release\joshua-pi-<Version>.zip (bash pi/scripts/build-release.sh <Version>)
# and the ROM files in roms\.
param(
    [Parameter(Mandatory = $true)][string]$Drive,
    [string]$Version = ''
)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
if (-not $Version) {
    $m = Select-String -Path (Join-Path $repo 'pi\Makefile') -Pattern '^VERSION \?= (\S+)'
    if (-not $m) { throw 'pi\Makefile has no VERSION line' }
    $Version = $m.Matches[0].Groups[1].Value
}

pwsh -NoProfile -File (Join-Path $repo 'scripts\release.ps1') -Version $Version | Out-Null
if ($LASTEXITCODE) { throw 'release.ps1 failed' }

$src = Join-Path $repo "build\release\joshua-$Version\joshua"
$dst = Join-Path $Drive "joshua-$Version"
if (Test-Path $dst) { Remove-Item $dst -Recurse -Force }
Copy-Item $src $dst -Recurse

$roms = Join-Path $repo 'roms'
$map = @{ 'cts256a.bin' = 'cts256a.bin'; 'sp0256a-al2.bin' = 'al2.bin'; 'sp0256-012.bin' = '012.bin'; 'currah.rom' = 'currah.rom' }
foreach ($n in $map.Keys) {
    Copy-Item (Join-Path $roms $n) (Join-Path $dst (Join-Path 'roms' $map[$n]))
}
[IO.File]::WriteAllBytes((Join-Path $dst 'roms\notrom.bin'), [byte[]](0..99))
Copy-Item (Join-Path $roms 'programs\POGO.TAP') (Join-Path $dst 'currah\POGO.TAP')

Get-ChildItem $dst -Recurse -File | Select-Object Name, Length
