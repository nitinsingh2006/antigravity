$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path

if (-not (Test-Path (Join-Path $ScriptDir "launcher.py")) -or -not (Test-Path (Join-Path $ScriptDir "core.py")) -or -not (Test-Path (Join-Path $ScriptDir ".git"))) {
    Write-Host "Error: Please clone the repository first and run setup.ps1 from inside it:" -ForegroundColor Red
    Write-Host "  git clone https://github.com/nitinsingh2006/antigravity-multi.git; cd antigravity-multi; .\setup.ps1"
    exit 1
}

Write-Host "==> Checking Python and Tkinter..."
$PythonCmd = $null
foreach ($candidate in @("python", "py")) {
    if (Get-Command $candidate -ErrorAction SilentlyContinue) {
        $PythonCmd = $candidate
        break
    }
}
if (-not $PythonCmd) {
    Write-Host "Error: Python 3.9+ not found. Install it from https://www.python.org/downloads/ and re-run setup.ps1." -ForegroundColor Red
    exit 1
}

& $PythonCmd -c "import tkinter" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "Error: Tkinter is missing. Reinstall Python with 'tcl/tk and IDLE' enabled." -ForegroundColor Red
    exit 1
}

Write-Host "==> Creating Desktop shortcut..."
$DesktopPath = [Environment]::GetFolderPath("Desktop")
$ShortcutPath = Join-Path $DesktopPath "Antigravity Multi.lnk"
$WshShell = New-Object -ComObject WScript.Shell
$Shortcut = $WshShell.CreateShortcut($ShortcutPath)
$Shortcut.TargetPath = Join-Path $ScriptDir "run.bat"
$Shortcut.WorkingDirectory = $ScriptDir
$IconPath = Join-Path $ScriptDir "assets\icon.ico"
if (Test-Path $IconPath) {
    $Shortcut.IconLocation = "$IconPath,0"
}
$Shortcut.Description = "Multi-account isolated Antigravity launcher"
$Shortcut.Save()

Write-Host "==> Running unit tests..."
Push-Location $ScriptDir
try {
    & $PythonCmd -m unittest discover -s tests
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Error: Unit tests failed." -ForegroundColor Red
        exit $LASTEXITCODE
    }
} finally {
    Pop-Location
}

Write-Host ""
Write-Host "Setup complete! Double-click 'Antigravity Multi' on your Desktop or run .\run.bat" -ForegroundColor Green
