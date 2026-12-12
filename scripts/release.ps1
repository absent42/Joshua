# SPDX-License-Identifier: MIT
# Assembles the release folder build\release\joshua-<Version>\ and zips it to
# build\release\joshua-<Version>.zip. Top: READ-ME-FIRST.txt, LICENSE-MIT, LICENSE-GPL3, LICENSING.md.
# joshua\ (the card folder): SPEAK, JSEND, JSPI, install.bas, update.bas, uninstall.bas, demo.bas,
# joshua-pi-<Version>.zip, empty roms, pico and talkie folders, currah\CURRAH, currah\currah.bas,
# examples\ (asm, c, boriel, basic: each program ready to run, a .bas loader beside each code file).
# docs\: user-guide.md, reference.md, library.md, protocol.md. dev\: tracked files of next\lib, next\examples and
# protocol, and scripts\lpc-from-talkie.py, under their repository paths.
# Usage: release.ps1 -Version 0.6   (refused unless it is VERSION in pi\Makefile)
# Needs build\release\joshua-pi-<Version>.zip and build\release\JSPI (bash pi/scripts/build-release.sh <Version>).
# Needs next\prebuilt in step with its sources (python scripts\prebuilt.py check).
param(
    [Parameter(Mandatory = $true)][string]$Version
)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$m = Select-String -Path (Join-Path $repo 'pi/Makefile') -Pattern '^VERSION \?= (\S+)'
if (-not $m) { throw 'pi\Makefile has no VERSION line' }
$made = $m.Matches[0].Groups[1].Value
if ($Version -ne $made) { throw "-Version $Version but pi\Makefile has VERSION $made" }
$build = Join-Path $repo 'build'
$rel = Join-Path $build 'release'
$piZip = Join-Path $rel "joshua-pi-$Version.zip"
if (-not (Test-Path $piZip)) { throw "missing $piZip" }
$jspi = Join-Path $rel 'JSPI'
if (-not (Test-Path $jspi)) { throw 'build\release\JSPI is missing: run pi/scripts/build-release.sh' }

python (Join-Path $PSScriptRoot 'prebuilt.py') check
if ($LASTEXITCODE) { throw 'pre-built examples are out of date: run scripts\build-next.ps1 -Target prebuilt and commit next\prebuilt' }

pwsh -NoProfile -File (Join-Path $PSScriptRoot 'build-next.ps1') all -Version $Version
if ($LASTEXITCODE) { throw 'build-next.ps1 failed' }

$dir = Join-Path $rel "joshua-$Version"
if (Test-Path $dir) { Remove-Item -Recurse -Force $dir }
$zip = Join-Path $rel "joshua-$Version.zip"
Remove-Item $zip -ErrorAction SilentlyContinue
$card = Join-Path $dir 'joshua'
New-Item -ItemType Directory -Force (Join-Path $card 'roms'), (Join-Path $card 'pico'), (Join-Path $card 'talkie'), (Join-Path $card 'currah') | Out-Null

foreach ($f in 'SPEAK', 'JSEND', 'install.bas', 'update.bas', 'uninstall.bas', 'demo.bas') {
    Copy-Item (Join-Path $build $f) (Join-Path $card $f)
}
Copy-Item $jspi (Join-Path $card 'JSPI')
Copy-Item $piZip (Join-Path $card "joshua-pi-$Version.zip")

python (Join-Path $PSScriptRoot 'currah_rom.py') pack (Join-Path $build 'currah') (Join-Path $card 'currah/CURRAH')
if ($LASTEXITCODE) { throw 'currah_rom.py pack failed' }
python (Join-Path $PSScriptRoot 'nextbas.py') (Join-Path $repo 'next/currah/currah.txt') (Join-Path $card 'currah/currah.bas')
if ($LASTEXITCODE) { throw 'nextbas.py failed' }

$ex = Join-Path $card 'examples'
foreach ($d in 'asm', 'c', 'boriel', 'basic') { New-Item -ItemType Directory -Force (Join-Path $ex $d) | Out-Null }
foreach ($n in 'hello', 'ticker', 'game', 'voices', 'chip') {
    Copy-Item (Join-Path $build "$n.bin") (Join-Path $ex "asm/$n.bin")
    python (Join-Path $PSScriptRoot 'nextbas.py') (Join-Path $repo "next/examples/loaders/$n.txt") (Join-Path $ex "asm/$n.bas")
    if ($LASTEXITCODE) { throw "nextbas.py failed on loaders/$n.txt" }
}
Copy-Item (Join-Path $repo 'next/prebuilt/hello_c.bin') (Join-Path $ex 'c/hello.bin')
python (Join-Path $PSScriptRoot 'nextbas.py') (Join-Path $repo 'next/examples/loaders/hello_c.txt') (Join-Path $ex 'c/hello.bas')
if ($LASTEXITCODE) { throw 'nextbas.py failed on loaders/hello_c.txt' }
foreach ($n in 'hello', 'game') {
    Copy-Item (Join-Path $repo "next/prebuilt/$n.nex") (Join-Path $ex "boriel/$n.nex")
}
python (Join-Path $PSScriptRoot 'nextbas.py') (Join-Path $repo 'next/examples/falken.bas') (Join-Path $ex 'basic/falken.bas')
if ($LASTEXITCODE) { throw 'nextbas.py failed on falken.bas' }

# READ-ME-FIRST.txt with CRLF line ends whatever the checkout's.
$lines = [IO.File]::ReadAllLines((Join-Path $PSScriptRoot 'READ-ME-FIRST.txt')) | ForEach-Object { $_.Replace('@VERSION@', $Version) }
[IO.File]::WriteAllText((Join-Path $dir 'READ-ME-FIRST.txt'), (($lines -join "`r`n") + "`r`n"), [Text.Encoding]::ASCII)
foreach ($f in 'LICENSE-MIT', 'LICENSE-GPL3', 'LICENSING.md') {
    Copy-Item (Join-Path $repo $f) (Join-Path $dir $f)
}

$docs = Join-Path $dir 'docs'
New-Item -ItemType Directory -Force $docs | Out-Null
foreach ($f in 'user-guide.md', 'reference.md', 'library.md', 'protocol.md') {
    Copy-Item (Join-Path $repo "docs/$f") (Join-Path $docs $f)
}

$tracked = @(git -C $repo ls-files next/lib next/examples protocol)
if ($LASTEXITCODE -or $tracked.Count -eq 0) { throw 'git ls-files listed no dev files' }
foreach ($f in $tracked + 'scripts/lpc-from-talkie.py') {
    $to = Join-Path $dir "dev/$f"
    New-Item -ItemType Directory -Force (Split-Path -Parent $to) | Out-Null
    Copy-Item (Join-Path $repo $f) $to
}

Add-Type -AssemblyName System.IO.Compression.FileSystem
[IO.Compression.ZipFile]::CreateFromDirectory($dir, $zip, [IO.Compression.CompressionLevel]::Optimal, $true)

Get-ChildItem $dir -Recurse -File | Select-Object FullName, Length
