<#
.SYNOPSIS
    Bootstrap the project-local Python .venv and run the shared setup engine on Windows.

.DESCRIPTION
    Idempotently discovers a supported Python installation (3.10-3.12), creates or validates
    the project-local .venv, installs pinned dependencies from requirements.lock into .venv only
    (after explicit consent), and invokes the shared Python setup engine.
    Never modifies global PATH, JAVA_HOME, MAVEN_HOME, Windows Registry, or global Python packages.
#>
[CmdletBinding()]
param(
    [string]$PythonPath = "",
    [string]$Wheelhouse = $env:JAE_WHEELHOUSE,
    [switch]$Offline,
    [switch]$Yes,
    [switch]$ForceReinstall,
    [switch]$CheckOnly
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
$VenvDir = Join-Path $RepoRoot ".venv"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"
$Lockfile = Join-Path $RepoRoot "requirements.lock"
$StateFile = Join-Path $VenvDir ".jae_bootstrap_state.json"

function Write-Info([string]$Message) {
    Write-Host "[bootstrap] $Message"
}

function Write-WarnMsg([string]$Message) {
    Write-Warning "[bootstrap] $Message"
}

function Write-ErrMsg([string]$Message) {
    [Console]::Error.WriteLine("[bootstrap] ERROR: $Message")
}

function Test-PlatformSupported {
    $isWin = $false
    if (Get-Variable -Name IsWindows -ErrorAction SilentlyContinue) {
        $isWin = [bool]$IsWindows
    } else {
        $isWin = ($env:OS -eq "Windows_NT")
    }
    if (-not $isWin) {
        Write-ErrMsg "bootstrap.ps1 is intended for Windows. On Linux, run: bash scripts/bootstrap.sh"
        return $false
    }

    $arch = [System.Runtime.InteropServices.RuntimeInformation]::OSArchitecture.ToString().ToUpperInvariant()
    if ($arch -ne "X64" -and $arch -ne "AMD64") {
        Write-ErrMsg "Unsupported CPU architecture '$arch'. Supported Windows architecture: x86_64 (X64/AMD64)."
        return $false
    }
    return $true
}

function Test-IsWindowsStoreStub([string]$ExePath) {
    if ([string]::IsNullOrWhiteSpace($ExePath)) { return $true }
    return ($ExePath -match '(?i)\\WindowsApps\\python(\d+(\.\d+)?)?\.exe$')
}

function Test-PythonCandidate {
    param(
        [string]$ExePath,
        [string[]]$PrefixArgs = @()
    )

    if ([string]::IsNullOrWhiteSpace($ExePath)) { return $null }
    if (Test-IsWindowsStoreStub $ExePath) { return $null }
    if (-not (Test-Path -LiteralPath $ExePath -PathType Leaf)) { return $null }

    $probeCode = @"
import json, sys
info = {
    "executable": sys.executable,
    "major": sys.version_info.major,
    "minor": sys.version_info.minor,
    "micro": sys.version_info.micro,
    "has_venv": True,
    "has_ensurepip": True,
}
try:
    import venv  # noqa: F401
except Exception:
    info["has_venv"] = False
try:
    import ensurepip  # noqa: F401
except Exception:
    info["has_ensurepip"] = False
print(json.dumps(info))
"@

    try {
        $oldPref = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        $output = & $ExePath @PrefixArgs -I -c $probeCode 2>$null
        $code = $LASTEXITCODE
        $ErrorActionPreference = $oldPref
        if ($code -ne 0 -or -not $output) {
            return $null
        }
        $jsonLine = ($output | Select-Object -Last 1).ToString().Trim()
        $parsed = $jsonLine | ConvertFrom-Json
        $supported = ($parsed.major -eq 3 -and $parsed.minor -ge 10 -and $parsed.minor -lt 13)
        return [PSCustomObject]@{
            Executable   = [string]$parsed.executable
            Version      = "$($parsed.major).$($parsed.minor).$($parsed.micro)"
            Major        = [int]$parsed.major
            Minor        = [int]$parsed.minor
            Supported    = [bool]$supported
            HasVenv      = [bool]$parsed.has_venv
            HasEnsurepip = [bool]$parsed.has_ensurepip
        }
    } catch {
        return $null
    }
}

function Find-SupportedPython {
    param([string]$ExplicitPath)

    $rejected = New-Object System.Collections.Generic.List[string]

    if (-not [string]::IsNullOrWhiteSpace($ExplicitPath)) {
        if (-not (Test-Path -LiteralPath $ExplicitPath -PathType Leaf)) {
            Write-ErrMsg "Specified -PythonPath does not exist: $ExplicitPath"
            return [PSCustomObject]@{ Found = $null; Rejected = $rejected; ExplicitFailed = $true }
        }
        $info = Test-PythonCandidate -ExePath $ExplicitPath
        if ($null -eq $info) {
            Write-ErrMsg "Specified -PythonPath is not a runnable Python interpreter: $ExplicitPath"
            return [PSCustomObject]@{ Found = $null; Rejected = $rejected; ExplicitFailed = $true }
        }
        if (-not $info.Supported) {
            Write-ErrMsg "Specified Python $($info.Version) at '$($info.Executable)' is unsupported. Required: Python 3.10 to 3.12 (>=3.10,<3.13)."
            return [PSCustomObject]@{ Found = $null; Rejected = $rejected; ExplicitFailed = $true }
        }
        if (-not $info.HasVenv -or -not $info.HasEnsurepip) {
            Write-ErrMsg "Specified Python $($info.Version) at '$($info.Executable)' is missing venv or ensurepip support."
            return [PSCustomObject]@{ Found = $null; Rejected = $rejected; ExplicitFailed = $true }
        }
        return [PSCustomObject]@{ Found = $info; Rejected = $rejected; ExplicitFailed = $false }
    }

    $candidates = New-Object System.Collections.Generic.List[object]

    # 1. Windows py launcher (prefer 3.12 -> 3.11 -> 3.10)
    $pyCmd = Get-Command py -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($null -ne $pyCmd -and (Test-Path -LiteralPath $pyCmd.Source -PathType Leaf)) {
        foreach ($ver in @("-3.12", "-3.11", "-3.10")) {
            $candidates.Add([PSCustomObject]@{ Exe = $pyCmd.Source; Args = @($ver) })
        }
    }

    # 2. PATH commands (skip WindowsApps stubs)
    foreach ($cmdName in @("python3.12", "python3.11", "python3.10", "python", "python3")) {
        $cmds = Get-Command $cmdName -All -ErrorAction SilentlyContinue
        foreach ($cmd in $cmds) {
            if ($cmd.CommandType -eq "Application" -and -not (Test-IsWindowsStoreStub $cmd.Source)) {
                $candidates.Add([PSCustomObject]@{ Exe = $cmd.Source; Args = @() })
            }
        }
    }

    # 3. Standard per-user and machine locations (skippable via env var for clean-machine testing)
    if ($env:JAE_BOOTSTRAP_DISABLE_STANDARD_PATHS -ne "1") {
        $stdPaths = @(
            (Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\python.exe"),
            (Join-Path $env:LOCALAPPDATA "Programs\Python\Python311\python.exe"),
            (Join-Path $env:LOCALAPPDATA "Programs\Python\Python310\python.exe"),
            "C:\Python312\python.exe",
            "C:\Python311\python.exe",
            "C:\Python310\python.exe",
            "C:\Program Files\Python312\python.exe",
            "C:\Program Files\Python311\python.exe",
            "C:\Program Files\Python310\python.exe"
        )
        foreach ($p in $stdPaths) {
            if (-not [string]::IsNullOrWhiteSpace($p) -and (Test-Path -LiteralPath $p -PathType Leaf)) {
                $candidates.Add([PSCustomObject]@{ Exe = $p; Args = @() })
            }
        }
    }

    $seen = New-Object System.Collections.Generic.HashSet[string]([System.StringComparer]::OrdinalIgnoreCase)
    $validMatches = New-Object System.Collections.Generic.List[object]

    foreach ($cand in $candidates) {
        $info = Test-PythonCandidate -ExePath $cand.Exe -PrefixArgs $cand.Args
        if ($null -eq $info) { continue }
        if (-not $seen.Add($info.Executable)) { continue }

        if ($info.Supported -and $info.HasVenv -and $info.HasEnsurepip) {
            $validMatches.Add($info)
        } else {
            $reason = if (-not $info.Supported) {
                "unsupported version $($info.Version) (need 3.10-3.12)"
            } else {
                "missing venv/ensurepip module"
            }
            $rejected.Add("$($info.Executable): $reason")
        }
    }

    if ($validMatches.Count -gt 0) {
        # Prefer highest supported minor version (3.12 > 3.11 > 3.10)
        $best = $validMatches | Sort-Object -Property Minor -Descending | Select-Object -First 1
        return [PSCustomObject]@{ Found = $best; Rejected = $rejected; ExplicitFailed = $false }
    }

    return [PSCustomObject]@{ Found = $null; Rejected = $rejected; ExplicitFailed = $false }
}

function Show-MissingPythonGuidance([System.Collections.Generic.List[string]]$RejectedList) {
    Write-Host ""
    Write-Host "ERROR: No supported Python installation (Python 3.10 to 3.12, recommended 3.12) was found." -ForegroundColor Red
    if ($RejectedList.Count -gt 0) {
        Write-Host "Checked installations that did not meet requirements:"
        foreach ($item in $RejectedList) {
            Write-Host "  - $item"
        }
    }
    Write-Host ""
    Write-Host "Install Python 3.12 without administrator privileges using one of these verified methods:"
    Write-Host "  1. Windows Package Manager (winget):"
    Write-Host "     winget install --id Python.Python.3.12 --exact --scope user"
    Write-Host "  2. Official Python Windows installer:"
    Write-Host "     https://www.python.org/downloads/windows/"
    Write-Host "     (Enable 'Add python.exe to PATH' or note the install path.)"
    Write-Host ""
    Write-Host "After installing Python, re-run bootstrap from this repository:"
    Write-Host "  .\scripts\bootstrap.ps1"
    Write-Host "Or specify the interpreter explicitly:"
    Write-Host "  .\scripts\bootstrap.ps1 -PythonPath ""C:\path\to\python.exe"""
    Write-Host ""
}

function Request-UserConsent([string]$PromptTitle, [string[]]$Details) {
    if ($Yes) {
        return $true
    }
    Write-Host ""
    Write-Host $PromptTitle -ForegroundColor Cyan
    foreach ($line in $Details) {
        Write-Host "  $line"
    }
    try {
        if ([Console]::IsInputRedirected) {
            Write-WarnMsg "Non-interactive input detected without -Yes. Aborting without changes."
            return $false
        }
    } catch {
        # Proceed to Read-Host fallback
    }
    $reply = Read-Host "Proceed? [y/N]"
    return ($reply -match '^(?i)y(es)?$')
}

function Test-VenvDependenciesHealthy([string]$PythonExe, [string]$ExpectedLockHash) {
    if (-not (Test-Path -LiteralPath $PythonExe -PathType Leaf)) { return $false }
    if (-not (Test-Path -LiteralPath $StateFile -PathType Leaf)) { return $false }

    try {
        $state = Get-Content -LiteralPath $StateFile -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($state.lockfile_sha256 -ne $ExpectedLockHash) {
            return $false
        }
    } catch {
        return $false
    }

    $verifyCode = @"
import PySide6, PySide6.QtWebEngineWidgets, networkx, defusedxml, pytest, java_architecture_explorer
"@
    $oldPref = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    & $PythonExe -c $verifyCode 1>$null 2>$null
    $code = $LASTEXITCODE
    $ErrorActionPreference = $oldPref
    return ($code -eq 0)
}

# --- Main Bootstrap Flow ---

Write-Info "Repository root: $RepoRoot"

if (-not (Test-PlatformSupported)) {
    exit 2
}

if (-not (Test-Path -LiteralPath $Lockfile -PathType Leaf)) {
    Write-ErrMsg "Missing pinned dependency lockfile: $Lockfile"
    exit 3
}

$LockHash = (Get-FileHash -LiteralPath $Lockfile -Algorithm SHA256).Hash.ToLowerInvariant()

# Step 1: Check existing valid .venv first unless an explicit -PythonPath was supplied
$ExistingVenvInfo = $null
if ([string]::IsNullOrWhiteSpace($PythonPath) -and (Test-Path -LiteralPath $VenvPython -PathType Leaf)) {
    $ExistingVenvInfo = Test-PythonCandidate -ExePath $VenvPython
}

$SelectedPython = $null
if ($null -ne $ExistingVenvInfo -and $ExistingVenvInfo.Supported) {
    Write-Info "Found existing project-local .venv (Python $($ExistingVenvInfo.Version))."
    $SelectedPython = $ExistingVenvInfo
} else {
    $discovery = Find-SupportedPython -ExplicitPath $PythonPath
    if ($null -eq $discovery.Found) {
        if (-not $discovery.ExplicitFailed) {
            Show-MissingPythonGuidance -RejectedList $discovery.Rejected
        }
        exit 10
    }
    $SelectedPython = $discovery.Found
    Write-Info "Selected Python $($SelectedPython.Version): $($SelectedPython.Executable)"
}

# Step 2: Create or recreate .venv if needed
$NeedVenvCreate = $true
if (Test-Path -LiteralPath $VenvPython -PathType Leaf) {
    $venvCheck = Test-PythonCandidate -ExePath $VenvPython
    if ($null -ne $venvCheck -and $venvCheck.Supported) {
        $NeedVenvCreate = $false
    } else {
        Write-WarnMsg "Existing .venv is invalid or uses an unsupported Python version and must be recreated."
    }
}

if ($NeedVenvCreate) {
    if ($CheckOnly) {
        Write-ErrMsg "CheckOnly: project-local .venv is missing or invalid at '$VenvDir'."
        exit 12
    }
    $approved = Request-UserConsent -PromptTitle "Create project-local Python virtual environment?" -Details @(
        "Interpreter : $($SelectedPython.Executable) (Python $($SelectedPython.Version))",
        "Target .venv: $VenvDir",
        "Scope       : Project-local only; no global Python packages or PATH/JAVA_HOME/MAVEN_HOME changes."
    )
    if (-not $approved) {
        Write-Info "Cancelled by user before creating .venv."
        exit 11
    }

    if (Test-Path -LiteralPath $VenvDir) {
        Write-Info "Removing broken .venv at $VenvDir..."
        Remove-Item -LiteralPath $VenvDir -Recurse -Force
    }
    Write-Info "Creating project-local .venv at $VenvDir..."
    & $SelectedPython.Executable -m venv $VenvDir
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $VenvPython -PathType Leaf)) {
        Write-ErrMsg "Failed to create .venv using '$($SelectedPython.Executable)'."
        exit 13
    }
}

# Step 3: Install or repair pinned Python dependencies into .venv only
$DepsHealthy = (-not $ForceReinstall) -and (Test-VenvDependenciesHealthy -PythonExe $VenvPython -ExpectedLockHash $LockHash)

if ($DepsHealthy) {
    Write-Info "Pinned Python dependencies in .venv are already valid and up-to-date."
} else {
    if ($CheckOnly) {
        Write-ErrMsg "CheckOnly: pinned Python dependencies are missing or out-of-date in '$VenvDir'."
        exit 14
    }

    $HasWheelhouse = (-not [string]::IsNullOrWhiteSpace($Wheelhouse))
    if ($HasWheelhouse -and -not (Test-Path -LiteralPath $Wheelhouse -PathType Container)) {
        Write-ErrMsg "Specified wheelhouse directory does not exist: $Wheelhouse"
        exit 15
    }
    if ($Offline -and -not $HasWheelhouse) {
        Write-ErrMsg "Offline mode requested, but pinned Python packages are not installed in .venv and no local -Wheelhouse (or JAE_WHEELHOUSE) was provided."
        Write-Host "Provide a local wheelhouse directory containing the packages from requirements.lock:"
        Write-Host "  .\scripts\bootstrap.ps1 -Offline -Wheelhouse ""C:\path\to\wheelhouse"""
        Write-Host "Or re-run with network access enabled:"
        Write-Host "  .\scripts\bootstrap.ps1"
        exit 15
    }

    $sourceDesc = if ($HasWheelhouse) {
        "Offline local wheelhouse ($Wheelhouse)"
    } else {
        "PyPI (https://pypi.org/simple/) using pinned versions in requirements.lock"
    }

    $approvedInstall = Request-UserConsent -PromptTitle "Install pinned Python dependencies into project-local .venv?" -Details @(
        "Target .venv : $VenvDir",
        "Lockfile     : $Lockfile (SHA256: $($LockHash.Substring(0, 16))...)",
        "Source       : $sourceDesc",
        "Scope        : Installs strictly into .venv via .venv\Scripts\python.exe -m pip; global environment untouched."
    )
    if (-not $approvedInstall) {
        Write-Info "Cancelled by user before installing Python dependencies."
        exit 11
    }

    $env:PYTHONUTF8 = "1"
    $env:PIP_DISABLE_PIP_VERSION_CHECK = "1"

    $pipArgs = @("-m", "pip", "install", "--no-deps")
    if ($HasWheelhouse) {
        $pipArgs += @("--no-index", "--find-links", $Wheelhouse)
    }
    $pipArgs += @("-r", $Lockfile)

    Write-Info "Installing pinned packages into .venv..."
    & $VenvPython @pipArgs
    if ($LASTEXITCODE -ne 0) {
        Write-ErrMsg "Failed to install pinned dependencies from $Lockfile into .venv."
        if ($Offline) {
            Write-Host "Verify that all packages in requirements.lock are present in '$Wheelhouse'."
        } else {
            Write-Host "Check network/proxy settings (HTTPS_PROXY/SSL_CERT_FILE) or pass -Offline -Wheelhouse <dir>."
        }
        exit 16
    }

    Write-Info "Installing java-architecture-explorer package (editable) into .venv..."
    $editableArgs = @("-m", "pip", "install", "--no-build-isolation", "--no-deps")
    if ($HasWheelhouse -or $Offline) {
        $editableArgs += @("--no-index")
    }
    $editableArgs += @("-e", $RepoRoot)
    & $VenvPython @editableArgs
    if ($LASTEXITCODE -ne 0) {
        Write-ErrMsg "Failed to install local project package in editable mode into .venv."
        exit 17
    }
}

# Step 4: Invoke the shared Python setup/configuration engine
Write-Info "Running shared Python setup engine..."
$setupArgs = @("-m", "java_architecture_explorer.setup", "--repo-root", $RepoRoot)
if ($Offline) { $setupArgs += "--offline" }
if ($Yes) { $setupArgs += "--yes" }

$env:PYTHONUTF8 = "1"
& $VenvPython @setupArgs
$setupExit = $LASTEXITCODE
if ($setupExit -ne 0) {
    Write-ErrMsg "Shared setup engine reported blocked environment (exit code $setupExit)."
    exit $setupExit
}

exit 0
