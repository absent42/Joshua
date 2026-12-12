# SPDX-License-Identifier: MIT
# Builds the installer probe and stages it in <Drive>\jprobe on the Next's SD card,
# replacing a <Drive>\jprobe left by an earlier run.
# Usage: probe-card.ps1 -Drive E:
param([Parameter(Mandatory = $true)][string]$Drive)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$out = Join-Path $repo 'build\probe'
New-Item -ItemType Directory -Force $out | Out-Null

python (Join-Path $repo 'scripts\nextbas.py') (Join-Path $PSScriptRoot 'bas\probe.txt') (Join-Path $out 'probe.bas')
if ($LASTEXITCODE) { throw 'nextbas.py failed: probe.txt' }

$dst = Join-Path $Drive 'jprobe'
if (Test-Path $dst) { Remove-Item $dst -Recurse -Force }
New-Item -ItemType Directory -Force $dst | Out-Null
Copy-Item (Join-Path $out 'probe.bas') (Join-Path $dst 'probe.bas')
python (Join-Path $PSScriptRoot 'probe_read.py') --make $dst
if ($LASTEXITCODE) { throw 'probe_read.py --make failed' }

Get-ChildItem $dst -Recurse -File | Select-Object Name, Length
