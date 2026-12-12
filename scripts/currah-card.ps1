# SPDX-License-Identifier: MIT
# Writes the Currah stand-in launcher files to <Drive>\currah on the Next's SD card:
# CURRAH (dot, body, writer and ROM stub in one file, no ROM bytes) and currah.bas, the
# launcher tokenised from next\currah\currah.txt by nextbas.py. currah.bas runs ../CURRAH.
# Usage: currah-card.ps1 -Drive E:
# Needs build\currah\writer.bin, stub.bin, body.bin and CURRAH (build-next.ps1 currah).
param(
    [Parameter(Mandatory = $true)][string]$Drive
)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$build = Join-Path $repo 'build\currah'
$dst = Join-Path $Drive 'currah'
New-Item -ItemType Directory -Force $dst | Out-Null

# A refusal below must leave no CURRAH behind.
$out = Join-Path $dst 'CURRAH'
Remove-Item $out -ErrorAction SilentlyContinue

python (Join-Path $repo 'scripts\currah_rom.py') pack $build $out
if ($LASTEXITCODE) { throw 'currah_rom.py pack failed' }

python (Join-Path $repo 'scripts\nextbas.py') (Join-Path $repo 'next\currah\currah.txt') (Join-Path $dst 'currah.bas')
if ($LASTEXITCODE) { throw 'nextbas.py failed' }

Get-ChildItem $dst -File | Select-Object Name, Length
