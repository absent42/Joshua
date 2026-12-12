# SPDX-License-Identifier: MIT
# Builds the speed-mismatch probe and stages it in <Drive>\jspeed on the Next's SD card,
# replacing a <Drive>\jspeed left by an earlier run.
# Usage: speedprobe-card.ps1 -Drive E:
param([Parameter(Mandatory = $true)][string]$Drive)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$out = Join-Path $repo 'build\speedprobe'
New-Item -ItemType Directory -Force $out | Out-Null

python (Join-Path $repo 'scripts\nextbas.py') (Join-Path $PSScriptRoot 'bas\speedprobe.txt') (Join-Path $out 'speedprobe.bas')
if ($LASTEXITCODE) { throw 'nextbas.py failed: speedprobe.txt' }

$dst = Join-Path $Drive 'jspeed'
if (Test-Path $dst) { Remove-Item $dst -Recurse -Force }
New-Item -ItemType Directory -Force $dst | Out-Null
Copy-Item (Join-Path $out 'speedprobe.bas') (Join-Path $dst 'speedprobe.bas')

Get-ChildItem $dst -File | Select-Object Name, Length
