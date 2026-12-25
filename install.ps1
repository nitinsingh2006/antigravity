# Antigravity Multi One-Command Installer (Windows PowerShell)
# Run directly:
#   irm https://raw.githubusercontent.com/nitinsingh2006/antigravity-multi/main/install.ps1 | iex
# Or inspect and run with options:
#   irm https://raw.githubusercontent.com/nitinsingh2006/antigravity-multi/main/install.ps1 -OutFile install.ps1; .\install.ps1

param(
    [switch]$Yes,
    [switch]$DryRun,
    [switch]$NoWait,
    [switch]$NoLaunch
)

$ErrorActionPreference = "Stop"

$RepoUrl = "https://github.com/nitinsingh2006/antigravity-multi.git"
$RepoRef = $env:ANTIGRAVITY_MULTI_REF
$InstallDir = if ($env:ANTIGRAVITY_MULTI_DIR) { $env:ANTIGRAVITY_MULTI_DIR } else { Join-Path $env:LOCALAPPDATA "antigravity-multi" }
$OfficialDesktopUrl = "https://antigravity.google/download"
$OfficialCliUrl = "https://antigravity.google/cli/install.ps1"
$OfficialWingetUrl = "https://aka.ms/getwinget"

function Fail([string]$Message) {
    Write-Host "`nError: $Message" -ForegroundColor Red
    exit 1
}

function Prompt-YN([string]$Message) {
    if ($Yes) { return $true }
    $reply = Read-Host "$Message [y/N]"
    return ($reply -in @("y", "Y", "yes", "YES"))
}

function Find-RealPython {
    foreach ($candidate in @("python", "py")) {
        $cmd = Get-Command $candidate -ErrorAction SilentlyContinue
        if (-not $cmd) { continue }
        # Skip Windows Store alias stubs by actually verifying version >= 3.9
        try {
            if ($candidate -eq "py") {
                & py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)" 2>$null
                if ($LASTEXITCODE -eq 0) { return "py -3" }
            } else {
                & python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)" 2>$null
                if ($LASTEXITCODE -eq 0) { return "python" }
            }
        } catch {
            continue
        }
    }
    return $null
}

function Test-Tkinter([string]$PyCmd) {
    if (-not $PyCmd) { return $false }
    try {
        if ($PyCmd -eq "py -3") {
            & py -3 -c "import tkinter" 2>$null
        } else {
            & python -c "import tkinter" 2>$null
        }
        return ($LASTEXITCODE -eq 0)
    } catch {
        return $false
    }
}

function Test-AntigravityDesktop {
    $candidates = @()
    if ($env:LOCALAPPDATA) { $candidates += (Join-Path $env:LOCALAPPDATA "Programs\Antigravity\Antigravity.exe") }
    if ($env:LOCALAPPDATA) { $candidates += (Join-Path $env:LOCALAPPDATA "Google\Antigravity\Antigravity.exe") }
    if ($env:ProgramFiles) { $candidates += (Join-Path $env:ProgramFiles "Antigravity\Antigravity.exe") }
    if ($env:ProgramFiles) { $candidates += (Join-Path $env:ProgramFiles "Google\Antigravity\Antigravity.exe") }
    foreach ($p in $candidates) {
        if (Test-Path $p) { return $true }
    }
    return [bool](Get-Command "Antigravity.exe" -ErrorAction SilentlyContinue)
}

function Write-SelfCheck {
    $results = @(
        @{ Name = "Antigravity Desktop"; Ok = (Test-AntigravityDesktop) },
        @{ Name = "agy CLI"; Ok = (Test-AgyCli) },
        @{ Name = "Python 3.9+"; Ok = [bool](Find-RealPython) },
        @{ Name = "Tkinter"; Ok = (Test-Tkinter (Find-RealPython)) },
        @{ Name = "Desktop shortcut"; Ok = (Test-Path (Join-Path ([Environment]::GetFolderPath("Desktop")) "Antigravity Multi.lnk")) }
    )
    Write-Host "==> Self-check"
    $failed = $false
    foreach ($result in $results) {
        if ($result.Ok) {
            Write-Host "  PASS  $($result.Name)" -ForegroundColor Green
        } else {
            Write-Host "  FAIL  $($result.Name)" -ForegroundColor Red
            $failed = $true
        }
    }
    if ($failed) { Fail "Self-check failed. Fix the FAIL line above, then re-run this command." }
}

function Test-AgyCli {
    if (Get-Command "agy" -ErrorAction SilentlyContinue) { return $true }
    $candidates = @()
    if ($env:LOCALAPPDATA) { $candidates += (Join-Path $env:LOCALAPPDATA "agy\bin\agy.exe") }
    if ($env:USERPROFILE) { $candidates += (Join-Path $env:USERPROFILE ".local\bin\agy.exe") }
    foreach ($p in $candidates) {
        if (Test-Path $p) { return $true }
    }
    return $false
}

function Confirm-GoogleWingetPackage([string]$PackageId) {
    # Verify metadata before install: an ID alone is not a publisher identity.
    $showOutput = & winget show --id $PackageId -e --source winget --accept-source-agreements 2>&1 | Out-String
    if ($LASTEXITCODE -ne 0) {
        Fail "winget could not inspect $PackageId before install. Install it manually from $OfficialDesktopUrl. Details: $showOutput"
    }
    if ($showOutput -notmatch '(?im)^\s*Publisher\s*:\s*Google(?:\s|$)') {
        Fail "Refusing to install ${PackageId}: winget publisher was not verified as Google. Details: $showOutput"
    }
    Write-Host "  [verified] $PackageId publisher is Google"
}

Write-Host "==> Antigravity Multi Installer (Windows)"
Write-Host "==> Checking prerequisites (nothing already installed will be modified)..."

$MissingLabels = @()
$WingetPkgs = @()
$InstallAgy = $false
$DesktopMissing = $false

# 1. Git
if (Get-Command "git" -ErrorAction SilentlyContinue) {
    Write-Host "  [ok] git"
} else {
    Write-Host "  [missing] git"
    $MissingLabels += "Git (via winget: Git.Git)"
    $WingetPkgs += "Git.Git"
}

# 2. Python 3.9+ and Tkinter
$PyCmd = Find-RealPython
if ($PyCmd) {
    Write-Host "  [ok] Python 3.9+ ($PyCmd)"
} else {
    Write-Host "  [missing] Python 3.9+"
    $MissingLabels += "Python 3.12 with Tkinter (via winget: Python.Python.3.12)"
    $WingetPkgs += "Python.Python.3.12"
}

if (Test-Tkinter $PyCmd) {
    Write-Host "  [ok] Tkinter"
} elseif ($PyCmd) {
    Write-Host "  [missing] Tkinter (reinstall Python with 'tcl/tk and IDLE' enabled)"
    $MissingLabels += "Tkinter (reinstall Python from https://www.python.org/downloads/ with tcl/tk enabled)"
}

# 3. Official Google Antigravity Desktop
if (Test-AntigravityDesktop) {
    Write-Host "  [ok] Google Antigravity Desktop"
} else {
    Write-Host "  [missing] Google Antigravity Desktop (via winget: Google.Antigravity)"
    $MissingLabels += "Google Antigravity Desktop (via winget: Google.Antigravity; publisher will be verified)"
    $WingetPkgs += "Google.Antigravity"
    $DesktopMissing = $true
}

# 4. Official Google Antigravity CLI (agy)
if (Test-AgyCli) {
    Write-Host "  [ok] agy CLI (Web Hub)"
} else {
    Write-Host "  [missing] agy CLI (via winget: Google.AntigravityCLI)"
    $MissingLabels += "agy CLI (via winget: Google.AntigravityCLI; publisher will be verified)"
    $WingetPkgs += "Google.AntigravityCLI"
    $InstallAgy = $true
}

Write-Host ""
if ($MissingLabels.Count -eq 0) {
    Write-Host "==> All installable dependencies are already present."
} else {
    Write-Host "==> The following missing items will be installed:"
    foreach ($item in $MissingLabels) {
        Write-Host "    - $item"
    }
    Write-Host ""
    Write-Host "Repository will be cloned/updated at: $InstallDir"
}

if ($DryRun) {
    Write-Host "==> Dry run complete. No changes were made."
    exit 0
}

# Fail cleanly if winget is needed but missing
if ($WingetPkgs.Count -gt 0 -and -not (Get-Command "winget" -ErrorAction SilentlyContinue)) {
    Write-Host "`nwinget (App Installer) is not available on this Windows system." -ForegroundColor Yellow
    Write-Host "Install it from Microsoft's official page, then re-run this command:"
    Write-Host "  1. Open $OfficialWingetUrl (or Microsoft Store -> 'App Installer')"
    Write-Host "  2. Or install Git and Python 3.12 manually:"
    Write-Host "     - https://git-scm.com/download/win"
    Write-Host "     - https://www.python.org/downloads/ (check 'tcl/tk and IDLE' and 'Add to PATH')"
    if (-not $NoWait -and -not $Yes) {
        if (Prompt-YN "Open the official winget download page now?") {
            Start-Process $OfficialWingetUrl
        }
    }
    Fail "Missing prerequisites cannot be auto-installed without winget."
}

if ($MissingLabels.Count -gt 0) {
    if (-not (Prompt-YN "Proceed with installing the missing items above?")) {
        Write-Host "Cancelled by user. Nothing was changed."
        exit 0
    }
}

# Install missing system packages via winget
foreach ($pkg in $WingetPkgs) {
    if ($pkg -in @("Google.Antigravity", "Google.AntigravityCLI")) {
        Confirm-GoogleWingetPackage $pkg
    }
    Write-Host "==> Installing $pkg via winget..."
    winget install --id $pkg -e --source winget --silent --disable-interactivity --accept-source-agreements --accept-package-agreements
    if ($LASTEXITCODE -ne 0) {
        Fail "winget failed to install $pkg. Fix: check App Installer, network access, and package agreements, then re-run install.ps1."
    }
}
if ($WingetPkgs.Count -gt 0) {
    $env:Path = [System.Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path", "User")
}

# Re-verify required tools
if (-not (Get-Command "git" -ErrorAction SilentlyContinue)) {
    Fail "git is still not available in PATH. Restart PowerShell and re-run install.ps1."
}
$PyCmd = Find-RealPython
if (-not $PyCmd) {
    Fail "Python 3.9+ is still not available in PATH. Restart PowerShell and re-run install.ps1."
}
if (-not (Test-Tkinter $PyCmd)) {
    Fail "Tkinter is missing. Reinstall Python with 'tcl/tk and IDLE' enabled, then re-run install.ps1."
}
if ($DesktopMissing -and -not (Test-AntigravityDesktop)) {
    Fail "Google Antigravity Desktop was not detected after winget install. Restart PowerShell, then run install.ps1 again; otherwise use $OfficialDesktopUrl."
}
if ($InstallAgy -and -not (Test-AgyCli)) {
    Fail "agy CLI was not detected after winget install. Restart PowerShell, then run install.ps1 again; otherwise use $OfficialDesktopUrl."
}

# Clone or safely update repository (idempotent)
Write-Host "==> Preparing repository at $InstallDir..."
$ParentDir = Split-Path -Parent $InstallDir
if (-not (Test-Path $ParentDir)) {
    New-Item -ItemType Directory -Path $ParentDir -Force | Out-Null
}

if (Test-Path (Join-Path $InstallDir ".git")) {
    Write-Host "    Existing repo found; checking for updates..."
    Push-Location $InstallDir
    try {
        git diff --quiet
        $clean1 = ($LASTEXITCODE -eq 0)
        git diff --cached --quiet
        $clean2 = ($LASTEXITCODE -eq 0)
        if ($clean1 -and $clean2) {
            git pull --ff-only
            if ($LASTEXITCODE -ne 0) { Fail "git pull failed in $InstallDir." }
        } else {
            Write-Host "    Note: Local changes detected in $InstallDir; skipping git pull."
        }
    } finally {
        Pop-Location
    }
} elseif (Test-Path $InstallDir) {
    Fail "$InstallDir exists but is not a git repository. Remove it or set ANTIGRAVITY_MULTI_DIR."
} else {
    if ($RepoRef) {
        git clone --branch $RepoRef --single-branch $RepoUrl $InstallDir
    } else {
        git clone $RepoUrl $InstallDir
    }
    if ($LASTEXITCODE -ne 0) { Fail "Failed to clone $RepoUrl." }
}

# Run setup.ps1 to create Desktop shortcut, icon, and run tests
Write-Host "==> Running setup.ps1..."
Push-Location $InstallDir
try {
    & (Join-Path $InstallDir "setup.ps1")
    if ($LASTEXITCODE -ne 0) { Fail "setup.ps1 failed." }
} finally {
    Pop-Location
}

Write-SelfCheck

Write-Host ""
Write-Host "All set! Double-click 'Antigravity Multi' on your Desktop or run:" -ForegroundColor Green
Write-Host "  $InstallDir\run.bat"
if ($NoLaunch) {
    Write-Host "Launcher not auto-opened: -NoLaunch was requested."
} else {
    try {
        Start-Process -FilePath (Join-Path $InstallDir "run.bat") -WorkingDirectory $InstallDir
    } catch {
        Fail "Launcher could not be opened: $($_.Exception.Message). Fix: run $InstallDir\run.bat to see the error."
    }
}
