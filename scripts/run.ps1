<#
.SYNOPSIS
    Launch Java Architecture Explorer using the project-local .venv on Windows.
#>
[CmdletBinding()]
param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$AppArgs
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
    Write-Host "Run bootstrap first (this script will not install packages silently):"
    Write-Host "  .\scripts\bootstrap.ps1"
    exit 1
}

$env:PYTHONUTF8 = "1"
if ($null -eq $AppArgs) { $AppArgs = @() }
& $VenvPython -m java_architecture_explorer.app @AppArgs
exit $LASTEXITCODE
