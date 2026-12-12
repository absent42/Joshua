# SPDX-License-Identifier: MIT
# Builds the board checks for the library's start-up, pump and queue copy and stages
# them in <Drive>\jnr on the Next's SD card, replacing a <Drive>\jnr left by an earlier
# run: nr.bas, nrcheck.bin and SPEAK, and the ticker example (ticker.bas, ticker.bin).
# Usage: nr-card.ps1 -Drive E:
param([Parameter(Mandatory = $true)][string]$Drive)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
. (Join-Path $repo 'scripts\localenv.ps1')
$Sjasm = Get-LocalEnv SJASMPLUS
if (-not $Sjasm) { $Sjasm = (Get-Command sjasmplus -ErrorAction SilentlyContinue).Source }
if (-not $Sjasm) { throw 'sjasmplus not found: set SJASMPLUS (in local.env or the environment) or put it on PATH' }

foreach ($t in @('dot', 'examples')) {
    pwsh -NoProfile -File (Join-Path $repo 'scripts\build-next.ps1') -Target $t | Out-Null
    if ($LASTEXITCODE) { throw "build-next.ps1 -Target $t failed" }
}

$out = Join-Path $repo 'build\nr'
New-Item -ItemType Directory -Force $out | Out-Null

$src = Join-Path $PSScriptRoot 'asm\nrcheck.asm'
& $Sjasm --nologo --msg=war "--raw=$(Join-Path $out 'nrcheck.bin')" "--sym=$(Join-Path $out 'nrcheck.sym')" $src.Replace('\', '/')
if ($LASTEXITCODE) { throw 'sjasmplus failed: nrcheck.asm' }

python (Join-Path $repo 'scripts\nextbas.py') (Join-Path $PSScriptRoot 'bas\nr.txt') (Join-Path $out 'nr.bas')
if ($LASTEXITCODE) { throw 'nextbas.py failed: nr.txt' }
python (Join-Path $repo 'scripts\nextbas.py') (Join-Path $repo 'next\examples\loaders\ticker.txt') (Join-Path $out 'ticker.bas')
if ($LASTEXITCODE) { throw 'nextbas.py failed: ticker.txt' }
foreach ($f in @('SPEAK', 'ticker.bin')) { Copy-Item (Join-Path $repo "build\$f") (Join-Path $out $f) }

$dst = Join-Path $Drive 'jnr'
if (Test-Path $dst) { Remove-Item $dst -Recurse -Force }
New-Item -ItemType Directory -Force $dst | Out-Null
foreach ($f in @('nr.bas', 'nrcheck.bin', 'SPEAK', 'ticker.bas', 'ticker.bin')) {
    Copy-Item (Join-Path $out $f) (Join-Path $dst $f)
}

Get-ChildItem $dst -File | Sort-Object Name | Select-Object Name, Length
