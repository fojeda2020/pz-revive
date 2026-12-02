@echo off
REM Drag players.db onto this file.
where py >nul 2>nul
if %errorlevel%==0 (
    py "%~dp0revive.py" %*
) else (
    python "%~dp0revive.py" %*
)
pause
