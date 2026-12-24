@echo off
setlocal
set "SCRIPT_DIR=%~dp0"
where python >nul 2>nul
if %errorlevel%==0 (
    python "%SCRIPT_DIR%launcher.py" %*
) else (
    py "%SCRIPT_DIR%launcher.py" %*
)
