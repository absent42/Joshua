# SPDX-License-Identifier: MIT
# Stages the TMS5220 board run on the Next's SD card: the release folder
# <Drive>\joshua-<Version> as tests\board\install-card.ps1 makes it (replacing one left by
# an earlier run), with every file of roms\tms in its talkie folder, tms.bas (made from
# tests\board\bas\tms.txt) and diner.lpc (spDINER of Demo_Toms_Diner.ino) beside
# install.bas. A copy of diner.lpc stays in build\tms for the Pi side of the run.
# Usage: tms-card.ps1 -Drive E: [-Version 0.6]   (default: VERSION in pi\Makefile)
# Needs what install-card.ps1 needs, and the Talkie files in roms\tms.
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
$tms = Join-Path $repo 'roms\tms'
$diner = Join-Path $tms 'Demo_Toms_Diner.ino'
if (-not (Test-Path $diner)) { throw "no Demo_Toms_Diner.ino in $tms" }

& (Join-Path $PSScriptRoot 'install-card.ps1') -Drive $Drive -Version $Version | Out-Null

$out = Join-Path $repo 'build\tms'
New-Item -ItemType Directory -Force $out | Out-Null
python (Join-Path $repo 'scripts\nextbas.py') (Join-Path $PSScriptRoot 'bas\tms.txt') (Join-Path $out 'tms.bas')
if ($LASTEXITCODE) { throw 'nextbas.py failed: tms.txt' }
python (Join-Path $repo 'scripts\lpc-from-talkie.py') $diner $out spDINER | Out-Null
if ($LASTEXITCODE) { throw 'lpc-from-talkie.py failed' }

$dst = Join-Path $Drive "joshua-$Version"
foreach ($f in Get-ChildItem $tms -File) {
    Copy-Item $f.FullName (Join-Path $dst (Join-Path 'talkie' $f.Name))
}
Copy-Item (Join-Path $out 'tms.bas') (Join-Path $dst 'tms.bas')
Copy-Item (Join-Path $out 'spDINER.lpc') (Join-Path $dst 'diner.lpc')

Get-ChildItem (Join-Path $dst 'talkie'), (Join-Path $dst 'tms.bas'), (Join-Path $dst 'diner.lpc') -File |
    Sort-Object Name | Select-Object Name, Length
