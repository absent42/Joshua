# SPDX-License-Identifier: MIT
# Copies the board run files to <Drive>\joshua on the Next's SD card.
# Usage: card.ps1 -Drive E: [-Version <v>]   (default: VERSION in pi\Makefile)
# Needs build\SPEAK, build\install.bas, build\release\joshua-pi-<version>.zip, build\c\hello_CODE.bin,
# build\nb.bas and build\ticker.bin (build-next.ps1 -Target examples).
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
$dst = Join-Path $Drive 'joshua'
New-Item -ItemType Directory -Force $dst | Out-Null

Copy-Item (Join-Path $repo 'build\SPEAK') (Join-Path $dst 'SPEAK')
Copy-Item (Join-Path $repo 'build\install.bas') (Join-Path $dst 'install.bas')
Remove-Item (Join-Path $dst 'joshua.bas') -ErrorAction SilentlyContinue
Copy-Item (Join-Path $repo "build\release\joshua-pi-$Version.zip") (Join-Path $dst "joshua-pi-$Version.zip")
Copy-Item (Join-Path $repo 'build\c\hello_CODE.bin') (Join-Path $dst 'hello.bin')
Copy-Item (Join-Path $repo 'build\nb.bas') (Join-Path $dst 'nb.bas')
Copy-Item (Join-Path $repo 'build\ticker.bin') (Join-Path $dst 'ticker.bin')
[IO.File]::WriteAllBytes((Join-Path $dst 'f1024.bin'), [byte[]]((, 65) * 1024))
[IO.File]::WriteAllBytes((Join-Path $dst 'f1025.bin'), [byte[]]((, 65) * 1025))

# .txt2bas reads lines that end in CR. nb.txt is tokenised by the build, not here.
foreach ($f in Get-ChildItem (Join-Path $PSScriptRoot 'bas\*.txt') -Exclude 'nb.txt') {
    $t = ((Get-Content $f.FullName -Raw) -replace "`r`n", "`n").Trim() -replace "`n", "`r"
    [IO.File]::WriteAllText((Join-Path $dst $f.Name), $t + "`r", [Text.Encoding]::ASCII)
}

# TMS5220 words from a Talkie copy kept outside the repository: TALKIE_DIR is
# Talkie's examples tree or a flat folder of its sketches; the sketches are
# found at any depth. spDINER is over 1024 bytes and is streamed by the board run.
. (Join-Path $repo 'scripts\localenv.ps1')
$talkie = Get-LocalEnv TALKIE_DIR
$lpc = Join-Path $dst 'lpc'
foreach ($job in @(
        @('Vocab_US_TI99.ino', @('spHELLO', 'spONE', 'spTWO', 'spTHREE', 'spYES', 'spNO', 'spWHAT', 'spNAME')),
        @('Demo_Toms_Diner.ino', @('spDINER')))) {
    $sketch = if ($talkie -and (Test-Path $talkie)) {
        Get-ChildItem $talkie -Recurse -File -Filter $job[0] | Select-Object -First 1
    }
    if ($sketch) {
        python (Join-Path $repo 'scripts\lpc-from-talkie.py') $sketch.FullName $lpc @($job[1])
        if ($LASTEXITCODE) { throw 'lpc-from-talkie.py failed' }
    }
}

# Speech ROMs from the untracked roms directory, when there is one.
$roms = Join-Path $repo 'roms'
if (Test-Path $roms) {
    $rdst = Join-Path $dst 'roms'
    New-Item -ItemType Directory -Force $rdst | Out-Null
    foreach ($n in 'cts256a.bin', 'al2.bin', 'sp0256-012.bin', 'currah.rom') {
        $src = Join-Path $roms $n
        if (Test-Path $src) { Copy-Item $src (Join-Path $rdst $n) }
    }
}

Get-ChildItem $dst -Recurse -File | Select-Object Name, Length
