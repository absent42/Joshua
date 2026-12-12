# SPDX-License-Identifier: MIT
# Builds the owed board checks and stages them in <Drive>\jowed on the Next's SD card,
# replacing a <Drive>\jowed left by an earlier run: owed.bas and tickcheck.bin, and
# p3b.bas, speak.bas and p3q.bas for the speed leg, and pleak.bas (does .p3 keep a
# memory page each run).
# Usage: owed-card.ps1 -Drive E:
param([Parameter(Mandatory = $true)][string]$Drive)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
. (Join-Path $repo 'scripts\localenv.ps1')
$Sjasm = Get-LocalEnv SJASMPLUS
if (-not $Sjasm) { $Sjasm = (Get-Command sjasmplus -ErrorAction SilentlyContinue).Source }
if (-not $Sjasm) { throw 'sjasmplus not found: set SJASMPLUS (in local.env or the environment) or put it on PATH' }

$out = Join-Path $repo 'build\owed'
New-Item -ItemType Directory -Force $out | Out-Null

$src = Join-Path $PSScriptRoot 'asm\tickcheck.asm'
& $Sjasm --nologo --msg=war "--raw=$(Join-Path $out 'tickcheck.bin')" "--sym=$(Join-Path $out 'tickcheck.sym')" $src.Replace('\', '/')
if ($LASTEXITCODE) { throw 'sjasmplus failed: tickcheck.asm' }

$progs = @{ 'owed.txt' = 'owed.bas'; 'owedp3b.txt' = 'p3b.bas'; 'owedspk.txt' = 'speak.bas'; 'owedp3q.txt' = 'p3q.bas'; 'pleak.txt' = 'pleak.bas' }
foreach ($t in $progs.Keys) {
    python (Join-Path $repo 'scripts\nextbas.py') (Join-Path $PSScriptRoot "bas\$t") (Join-Path $out $progs[$t])
    if ($LASTEXITCODE) { throw "nextbas.py failed: $t" }
}

$dst = Join-Path $Drive 'jowed'
if (Test-Path $dst) { Remove-Item $dst -Recurse -Force }
New-Item -ItemType Directory -Force $dst | Out-Null
foreach ($f in @('owed.bas', 'tickcheck.bin', 'p3b.bas', 'speak.bas', 'p3q.bas', 'pleak.bas')) {
    Copy-Item (Join-Path $out $f) (Join-Path $dst $f)
}

Get-ChildItem $dst -File | Sort-Object Name | Select-Object Name, Length
