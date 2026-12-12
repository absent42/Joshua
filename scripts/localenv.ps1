# SPDX-License-Identifier: MIT
# Dot-source for Get-LocalEnv. See local.env.example for the names.

# The variable's value: from the environment when set (not empty), else from
# <repo>\local.env (NAME=value lines, # comments), else empty. Sets nothing.
function Get-LocalEnv([string]$Name, [string]$File = (Join-Path (Split-Path -Parent $PSScriptRoot) 'local.env')) {
    $v = [Environment]::GetEnvironmentVariable($Name)
    if ($v) { return $v }
    if (-not (Test-Path $File)) { return '' }
    foreach ($line in Get-Content $File) {
        $t = $line.Trim()
        $i = $t.IndexOf('=')
        if ($t.StartsWith('#') -or $i -lt 1) { continue }
        if ($t.Substring(0, $i).Trim() -eq $Name) { return $t.Substring($i + 1).Trim() }
    }
    return ''
}
