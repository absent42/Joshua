# SPDX-License-Identifier: MIT
# Prepares the folder jNext is pointed at so that it starts scripts\pcpi.py as its Pi,
# builds what the box needs, and prints the jNext options. See docs\emulator.md.
param(
    [string]$Dir = (Join-Path $HOME '.jnext' 'pcpi'),
    [switch]$SkipBuild
)
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot

# jNext checks for a NextPi folder before it starts its QEMU program: placeholders do.
New-Item -ItemType Directory -Force (Join-Path $Dir 'boot') | Out-Null
foreach ($f in 'nextpi.img', 'overlay.qcow2', (Join-Path 'boot' 'kernel.img'), (Join-Path 'boot' 'bcm2708-rpi-zero.dtb')) {
    [IO.File]::WriteAllBytes((Join-Path $Dir $f), [byte[]](0))
}
[IO.File]::WriteAllText((Join-Path $Dir 'release'), "1_93D`n")
$pcpi = Join-Path $Root 'scripts' 'pcpi.py'
$cmd = Join-Path $Dir 'pcpi.cmd'
[IO.File]::WriteAllText($cmd, "@echo off`r`npython `"$pcpi`" %*`r`n")
[IO.File]::WriteAllText((Join-Path $Dir 'qemu-img.cmd'), "@exit /b 0`r`n")

if (-not $SkipBuild) {
    docker build -t joshua-dev -f (Join-Path $Root 'pi' 'Dockerfile.dev') (Join-Path $Root 'pi')
    if ($LASTEXITCODE) { throw 'docker build failed: is Docker running?' }
    $src = $Root.Replace('\', '/') + ':/src'
    docker run --rm -v $src -w /src joshua-dev sh -c 'sh pi/scripts/fetch-espeak.sh && sh pi/scripts/fetch-pico.sh && make -C pi host'
    if ($LASTEXITCODE) { throw 'building eSpeak NG, SVOX Pico or the host programs failed' }
}

Write-Output "Start jNext with:"
Write-Output "  --nextpi --nextpi-dir `"$Dir`" --nextpi-qemu `"$cmd`""
Write-Output "or set them under Settings > Preferences > NextPi: directory $Dir, QEMU $cmd"
