<#
.SYNOPSIS
    Run Java Architecture Explorer CLI using Python 3.10+ (standard library only, zero external packages).
.EXAMPLE
    .\scripts\run.ps1 analyze "C:\path\to\project" --profile java21 --output report.html
#>
[CmdletBinding()]
param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$CliArgs
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

try {
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
} catch {
}

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot = (Resolve-Path -LiteralPath (Join-Path $ScriptDir "..")).Path
$SrcDir = Join-Path $RepoRoot "src"

function Find-PythonExe {
    $venvPy = Join-Path $RepoRoot ".venv\Scripts\python.exe"
    if (Test-Path -LiteralPath $venvPy -PathType Leaf) {
        return @{ Exe = $venvPy; Prefix = @() }
    }
    foreach ($cmdName in @("python", "python3")) {
        $cmd = Get-Command $cmdName -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($null -ne $cmd -and $cmd.Source -notmatch '(?i)\\WindowsApps\\python(\d+(\.\d+)?)?\.exe$') {
            return @{ Exe = $cmd.Source; Prefix = @() }
        }
    }
    $pyLauncher = Get-Command py -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($null -ne $pyLauncher) {
        return @{ Exe = $pyLauncher.Source; Prefix = @("-3") }
    }
    return $null
}

$pyInfo = Find-PythonExe
if ($null -eq $pyInfo) {
    Write-Host "ERROR: Python 3.10 or newer is required and was not found on PATH." -ForegroundColor Red
    Write-Host "Install Python 3.10+ (no third-party packages required) and retry."
    exit 1
}

$pyExe = $pyInfo.Exe
$pyPrefix = $pyInfo.Prefix

& $pyExe @pyPrefix -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)"
if ($LASTEXITCODE -ne 0) {
    Write-Host "ERROR: Python 3.10 or newer is required (found older version at '$pyExe')." -ForegroundColor Red
    exit 1
}

$oldPyPath = $env:PYTHONPATH
$env:PYTHONUTF8 = "1"
$env:PYTHONPATH = if ([string]::IsNullOrWhiteSpace($oldPyPath)) { $SrcDir } else { "$SrcDir;$oldPyPath" }

if ($null -eq $CliArgs) { $CliArgs = @() }
try {
    & $pyExe @pyPrefix -m java_architecture_explorer @CliArgs
    $exitCode = $LASTEXITCODE
} finally {
    $env:PYTHONPATH = $oldPyPath
}

exit $exitCode
