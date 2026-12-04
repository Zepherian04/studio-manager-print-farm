@echo off
rem Installs the print farm plugin into OrcaSlicer. Double-click it, with
rem OrcaSlicer closed. To remove the plugin, run it with -Uninstall.
rem
rem It runs two ways from this one file (README.md in this folder, "One file to
rem download"): from the repository, with install-windows.ps1 beside it; and as
rem the file a member downloads from Studio Manager, which is this file with
rem install-windows.ps1 and the plugin added after marker lines at its end.
rem Then the script is copied out to a temporary file, run and deleted, and
rem PRINT_FARM_BUNDLE tells it which file holds the plugin.
rem
rem No block in brackets and no goto here: a batch file is read a line at a
rem time, so nothing after "exit /b" is ever read as a command.
setlocal
set "PRINT_FARM_BUNDLE="
findstr /x /c:"::==== install-windows.ps1 ====" "%~f0" >nul 2>&1 && set "PRINT_FARM_BUNDLE=%~f0"
set "PRINT_FARM_SCRIPT=%~dp0install-windows.ps1"
if defined PRINT_FARM_BUNDLE set "PRINT_FARM_SCRIPT=%TEMP%\print-farm-setup-%RANDOM%%RANDOM%.ps1"
if defined PRINT_FARM_BUNDLE powershell -NoProfile -Command "$l=[IO.File]::ReadAllLines($env:PRINT_FARM_BUNDLE); $a=[Array]::IndexOf($l,'::==== install-windows.ps1 ===='); $b=[Array]::IndexOf($l,'::==== print_farm.py ===='); if($a -lt 0 -or $b -le $a){exit 1}; [IO.File]::WriteAllLines($env:PRINT_FARM_SCRIPT,$l[($a+1)..($b-1)])"
if not exist "%PRINT_FARM_SCRIPT%" echo This download is incomplete. Download it again from Studio Manager.
if exist "%PRINT_FARM_SCRIPT%" powershell -NoProfile -ExecutionPolicy Bypass -File "%PRINT_FARM_SCRIPT%" %*
if defined PRINT_FARM_BUNDLE del "%PRINT_FARM_SCRIPT%" >nul 2>&1
echo.
pause
exit /b
