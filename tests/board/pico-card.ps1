# SPDX-License-Identifier: MIT
# Stages the SVOX Pico board run on the Next's SD card, replacing folders of these names
# left by an earlier run:
#   <Drive>\joshua-<Version>  the release's card folder, roms and pico empty, with picotest.bas
#                             (made from tests\board\bas\pico.txt)
#   <Drive>\jpico2            the card folder with the two fr-FR files in pico
#   <Drive>\jpico6            the card folder with all twelve Pico files in pico
# Usage: pico-card.ps1 -Drive E: [-Version 0.6]   (default: VERSION in pi\Makefile)
# Needs build\release\joshua-pi-<Version>.zip (bash pi/scripts/build-release.sh <Version>)
# and the Pico files (pi/scripts/fetch-pico.sh).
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
$lang = Join-Path $repo 'pi\third_party\svox-pico-422a3bb\oldbinfiles'
if (-not (Test-Path (Join-Path $lang 'fr-FR_ta.bin'))) { throw "no Pico files in $lang" }

pwsh -NoProfile -File (Join-Path $repo 'scripts\release.ps1') -Version $Version | Out-Null
if ($LASTEXITCODE) { throw 'release.ps1 failed' }
$src = Join-Path $repo "build\release\joshua-$Version\joshua"

function Copy-Release([string]$name) {
    $dst = Join-Path $Drive $name
    if (Test-Path $dst) { Remove-Item $dst -Recurse -Force }
    Copy-Item $src $dst -Recurse
    return $dst
}

$main = Copy-Release "joshua-$Version"
python (Join-Path $repo 'scripts\nextbas.py') (Join-Path $repo 'tests\board\bas\pico.txt') (Join-Path $main 'picotest.bas')
if ($LASTEXITCODE) { throw 'nextbas.py failed' }

$two = Copy-Release 'jpico2'
Copy-Item (Join-Path $lang 'fr-FR_*.bin') (Join-Path $two 'pico')

$six = Copy-Release 'jpico6'
Copy-Item (Join-Path $lang '*.bin') (Join-Path $six 'pico')

foreach ($d in $main, $two, $six) {
    Get-ChildItem $d -Recurse -File | Where-Object { $_.DirectoryName -notlike '*currah' } |
        Select-Object @{ n = 'Folder'; e = { Split-Path $d -Leaf } }, Name, Length
}
