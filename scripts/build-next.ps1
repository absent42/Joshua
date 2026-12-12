# SPDX-License-Identifier: MIT
# Assembles the Next-side sources with sjasmplus into build\. The install target
# tokenises next\install\joshua.txt three ways, by the line 1 put in front, to
# build\install.bas, update.bas and uninstall.bas, and to the test builds
# itest.bas, utest.bas and ntest.bas (canned Pi replies), stest.bas (SPI tried)
# and iuart.bas (UART only), each with only its program's lines (the #: markers),
# and next\demo\demo.txt to
# build\demo.bas and its test build dtest.bas (marker files). The examples target
# assembles next\examples\hello.asm, ticker.asm, game.asm, voices.asm and
# chip.asm to build\hello.bin, build\ticker.bin, build\game.bin, build\voices.bin
# and build\chip.bin, and tokenises the board check menu
# tests\board\bas\nb.txt to build\nb.bas. The prebuilt target (not part of all)
# builds next\examples\hello.c with z88dk and hello.bas and game.bas with
# NextBuild into next\prebuilt, with their source hashes (scripts\prebuilt.py);
# it needs Z88DK_DIR and NEXTBUILD_DIR.
param(
    [ValidateSet('lib', 'dot', 'fixtures', 'currah', 'install', 'examples', 'prebuilt', 'all')]
    [string]$Target = 'all',
    [string]$Version = ''
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
if (-not $Version) {
    # the release version is set once, in pi\Makefile
    $m = Select-String -Path (Join-Path $Root 'pi/Makefile') -Pattern '^VERSION \?= (\S+)'
    if (-not $m) { throw 'pi\Makefile has no VERSION line' }
    $Version = $m.Matches[0].Groups[1].Value
}
. (Join-Path $PSScriptRoot 'localenv.ps1')

if ($Target -eq 'prebuilt') {
    $z88dk = Get-LocalEnv Z88DK_DIR
    if (-not $z88dk) { throw 'Z88DK_DIR is not set' }
    $nextbuild = Get-LocalEnv NEXTBUILD_DIR
    if (-not $nextbuild) { throw 'NEXTBUILD_DIR is not set' }
    & python (Join-Path $Root 'scripts/prebuilt.py') build --z88dk $z88dk --nextbuild $nextbuild --root $Root
    if ($LASTEXITCODE -ne 0) { exit 1 }
    exit 0
}

$Sjasm = Get-LocalEnv SJASMPLUS
if (-not $Sjasm) { $Sjasm = (Get-Command sjasmplus -ErrorAction SilentlyContinue).Source }
if (-not $Sjasm) { throw 'sjasmplus not found: set SJASMPLUS (in local.env or the environment) or put it on PATH' }

function Build-Fixtures {
    $out = Join-Path $Root 'build/fixtures'
    New-Item -ItemType Directory -Force $out | Out-Null
    $failed = 0
    $dir = Join-Path $Root 'tests/next/fixtures'
    if (-not (Test-Path $dir)) { return 0 }
    foreach ($src in Get-ChildItem -Path $dir -Filter '*.asm') {
        $bin = Join-Path $out ($src.BaseName + '.bin')
        $sym = Join-Path $out ($src.BaseName + '.sym')
        & $Sjasm --nologo --msg=war "--raw=$bin" "--sym=$sym" $src.FullName.Replace('\', '/') | Out-Host
        if ($LASTEXITCODE -ne 0) {
            Write-Host "sjasmplus failed: $($src.Name)"
            $failed++
        }
    }
    return $failed
}

function Build-Lib {
    $out = Join-Path $Root 'build'
    New-Item -ItemType Directory -Force $out | Out-Null
    $src = Join-Path $Root 'next/lib/speech_sjasm.asm'
    $bin = Join-Path $out 'speech_lib.bin'
    $sym = Join-Path $out 'speech_lib.sym'
    & $Sjasm --nologo --msg=war "--raw=$bin" "--sym=$sym" $src.Replace('\', '/') | Out-Host
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'sjasmplus failed: speech_sjasm.asm'
        return 1
    }
    # build\speech_min.asm: the library without omit groups list, mark, stream and pump
    & python (Join-Path $Root 'next/lib/speech_subset.py') (Join-Path $out 'speech_min.asm') list mark stream pump | Out-Host
    if ($LASTEXITCODE -ne 0) { throw 'speech_subset.py failed' }
    $src = Join-Path $Root 'tests/next/speech_min.asm'
    $bin = Join-Path $out 'speech_min.bin'
    $sym = Join-Path $out 'speech_min.sym'
    & $Sjasm --nologo --msg=war "--raw=$bin" "--sym=$sym" $src.Replace('\', '/') | Out-Host
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'sjasmplus failed: speech_min.asm'
        return 1
    }
    return 0
}

# build\speech_dot.asm, the library the dot commands include: speech.asm
# without the blocks of omit group dot (next/lib/speech_subset.py).
function Write-DotLib {
    $out = Join-Path $Root 'build'
    New-Item -ItemType Directory -Force $out | Out-Null
    & python (Join-Path $Root 'next/lib/speech_subset.py') (Join-Path $out 'speech_dot.asm') dot | Out-Host
    if ($LASTEXITCODE -ne 0) { throw 'speech_subset.py failed' }
}

function Build-Dot {
    $out = Join-Path $Root 'build'
    New-Item -ItemType Directory -Force $out | Out-Null
    Write-DotLib
    $src = Join-Path $Root 'next/dot/speak.asm'
    $bin = Join-Path $out 'SPEAK'
    $sym = Join-Path $out 'SPEAK.sym'
    & $Sjasm --nologo --msg=war "--raw=$bin" "--sym=$sym" $src.Replace('\', '/') | Out-Host
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'sjasmplus failed: speak.asm'
        return 1
    }
    $src = Join-Path $Root 'next/dot/jsend.asm'
    $bin = Join-Path $out 'JSEND'
    $sym = Join-Path $out 'JSEND.sym'
    & $Sjasm --nologo --msg=war "--raw=$bin" "--sym=$sym" $src.Replace('\', '/') | Out-Host
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'sjasmplus failed: jsend.asm'
        return 1
    }
    return 0
}

function Build-Install {
    $out = Join-Path $Root 'build'
    New-Item -ItemType Directory -Force $out | Out-Null
    $src = [IO.File]::ReadAllText((Join-Path $Root 'next/install/joshua.txt'), [Text.Encoding]::Latin1)
    $src = $src.Replace('@VERSION@', $Version)
    $failed = 0
    # name, j, t, xf; stest and iuart are test builds, not released
    $builds = @(
        @('install', 1, 0, 0), @('update', 2, 0, 0), @('uninstall', 3, 0, 0),
        @('itest', 1, 1, 0), @('utest', 2, 1, 0), @('ntest', 3, 1, 0),
        @('stest', 1, 1, 1), @('iuart', 1, 0, 2)
    )
    foreach ($b in $builds) {
        $txt = Join-Path $out ($b[0] + '.txt')
        $text = "#autostart 1`n1 LET j=$($b[1]): LET t=$($b[2]): LET xf=$($b[3])`n" + $src
        [IO.File]::WriteAllText($txt, $text, [Text.Encoding]::Latin1)
        # each build keeps the lines of its program (j) and, with t=1, the test lines
        $keep = @('--keep', @('install', 'update', 'uninstall')[$b[1] - 1])
        if ($b[2] -eq 1) { $keep += '--test' }
        python (Join-Path $Root 'scripts/nextbas.py') @keep $txt (Join-Path $out ($b[0] + '.bas')) | Out-Host
        if ($LASTEXITCODE -ne 0) {
            Write-Host "nextbas.py failed: joshua.txt as $($b[0])"
            $failed++
        }
        Remove-Item $txt
    }
    $demo = [IO.File]::ReadAllText((Join-Path $Root 'next/demo/demo.txt'), [Text.Encoding]::Latin1)
    foreach ($b in @(@('demo', 0), @('dtest', 1))) {
        $txt = Join-Path $out ($b[0] + '.txt')
        [IO.File]::WriteAllText($txt, "#autostart 1`n1 LET t=$($b[1])`n" + $demo, [Text.Encoding]::Latin1)
        python (Join-Path $Root 'scripts/nextbas.py') $txt (Join-Path $out ($b[0] + '.bas')) | Out-Host
        if ($LASTEXITCODE -ne 0) {
            Write-Host "nextbas.py failed: demo.txt as $($b[0])"
            $failed++
        }
        Remove-Item $txt
    }
    return $failed
}

function Build-Examples {
    $out = Join-Path $Root 'build'
    New-Item -ItemType Directory -Force $out | Out-Null
    $failed = 0
    foreach ($name in @('hello', 'ticker', 'game', 'voices', 'chip')) {
        $src = Join-Path $Root "next/examples/$name.asm"
        $bin = Join-Path $out "$name.bin"
        $sym = Join-Path $out "$name.sym"
        & $Sjasm --nologo --msg=war "--raw=$bin" "--sym=$sym" $src.Replace('\', '/') | Out-Host
        if ($LASTEXITCODE -ne 0) {
            Write-Host "sjasmplus failed: $name.asm"
            $failed++
        }
    }
    python (Join-Path $Root 'scripts/nextbas.py') (Join-Path $Root 'tests/board/bas/nb.txt') (Join-Path $out 'nb.bas') | Out-Host
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'nextbas.py failed: nb.txt'
        $failed++
    }
    return $failed
}

function Build-Currah {
    $out = Join-Path $Root 'build/currah'
    New-Item -ItemType Directory -Force $out | Out-Null
    Write-DotLib
    $failed = 0
    foreach ($name in @('body', 'stub', 'writer')) {
        $src = Join-Path $Root "next/currah/$name.asm"
        $bin = Join-Path $out "$name.bin"
        $sym = Join-Path $out "$name.sym"
        & $Sjasm --nologo --msg=war "--raw=$bin" "--sym=$sym" $src.Replace('\', '/') | Out-Host
        if ($LASTEXITCODE -ne 0) {
            Write-Host "sjasmplus failed: $name.asm"
            $failed++
        }
    }
    # build\CURRAH would name the build\currah folder on Windows, so the dot goes inside it.
    $src = Join-Path $Root 'next/dot/currah.asm'
    $bin = Join-Path $out 'CURRAH'
    $sym = Join-Path $out 'CURRAH.sym'
    & $Sjasm --nologo --msg=war "--raw=$bin" "--sym=$sym" $src.Replace('\', '/') | Out-Host
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'sjasmplus failed: currah.asm'
        $failed++
    }
    return $failed
}

$errors = 0
foreach ($t in @('lib', 'dot', 'fixtures', 'currah', 'install', 'examples')) {
    if ($Target -ne 'all' -and $Target -ne $t) { continue }
    if ($t -eq 'fixtures') {
        $errors += Build-Fixtures
    } elseif ($t -eq 'install') {
        $errors += Build-Install
    } elseif ($t -eq 'lib') {
        $errors += Build-Lib
    } elseif ($t -eq 'currah') {
        $errors += Build-Currah
    } elseif ($t -eq 'examples') {
        $errors += Build-Examples
    } else {
        $errors += Build-Dot
    }
}
if ($errors -ne 0) { exit 1 }
exit 0
