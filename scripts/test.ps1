<#
.SYNOPSIS
    Run the Java Architecture Explorer pytest suite using the project-local .venv on Windows.
#>
[CmdletBinding()]
param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$PytestArgs
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

try {
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
} catch {
    # Non-interactive host without console handle
}

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot = (Resolve-Path -LiteralPath (Join-Path $ScriptDir "..")).Path
$VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $VenvPython -PathType Leaf)) {
    Write-Host "ERROR: Project-local Python virtual environment not found at '$VenvPython'." -ForegroundColor Red
    Write-Host "Run bootstrap first before executing tests:"
    Write-Host "  .\scripts\bootstrap.ps1"
    exit 1
}

$env:PYTHONUTF8 = "1"
if ($null -eq $PytestArgs) { $PytestArgs = @() }

Push-Location -LiteralPath $RepoRoot
try {
    & $VenvPython -m pytest @PytestArgs
    $exitCode = $LASTEXITCODE
} finally {
    Pop-Location
}

exit $exitCode
