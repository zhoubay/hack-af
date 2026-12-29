@echo off
setlocal DisableDelayedExpansion
if defined PYTHON goto selected
where.exe py.exe >nul 2>nul
if not errorlevel 1 goto launcher
set "PYTHON=%USERPROFILE%\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
if exist "%PYTHON%" goto selected
set "PYTHON=python.exe"
:selected
"%PYTHON%" -IB -X utf8 "%~dp0hack-af.py" %*
exit /b %errorlevel%
:launcher
py.exe -3 -IB -X utf8 "%~dp0hack-af.py" %*
exit /b %errorlevel%
