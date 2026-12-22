@echo off
rem ==================================================================
rem  Build LinuxAutoSetup.exe (single file, no console) with PyInstaller.
rem  Requires Python 3.10+ (3.14 recommended) and internet access
rem  (to install PyInstaller). Result: LinuxAutoSetup.exe in this folder.
rem
rem  NOTE: this file must stay ASCII-only with CRLF line endings,
rem  otherwise cmd.exe misreads it (see docs/ENGINEERING.md).
rem ==================================================================
setlocal
cd /d "%~dp0"

rem --- choose interpreter: py launcher if present, otherwise python ---
set "PY=python"
where py >nul 2>nul
if not errorlevel 1 set "PY=py -3"

%PY% --version >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python not found. Install Python 3.10+ from https://www.python.org/
    echo         and tick "Add python.exe to PATH" during installation.
    goto :fail
)

echo [1/3] Installing / updating PyInstaller...
%PY% -m pip install --upgrade pyinstaller
if errorlevel 1 (
    echo [ERROR] Could not install PyInstaller. Check the internet connection.
    goto :fail
)

echo [2/3] Building LinuxAutoSetup.exe ...
rem --onefile  : one .exe file
rem --windowed : no black console window
rem --add-data : docs (instructions) are packed inside the .exe
%PY% -m PyInstaller --noconfirm --clean --onefile --windowed --name LinuxAutoSetup --add-data "docs;docs" main.py
if errorlevel 1 (
    echo [ERROR] PyInstaller failed, see messages above.
    goto :fail
)

echo [3/3] Copying result...
copy /y "dist\LinuxAutoSetup.exe" "LinuxAutoSetup.exe" >nul
if errorlevel 1 (
    echo [ERROR] Could not copy dist\LinuxAutoSetup.exe - is the program running? Close it and retry.
    goto :fail
)
rmdir /s /q build 2>nul
rmdir /s /q dist 2>nul
del /q LinuxAutoSetup.spec 2>nul

echo.
echo Done: %~dp0LinuxAutoSetup.exe
pause
exit /b 0

:fail
echo.
echo Build failed.
pause
exit /b 1
