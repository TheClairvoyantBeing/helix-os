@echo off
REM
REM build.bat - Build KERNEL Windows Installer
REM
REM Usage:
REM   build.bat
REM
REM This script creates a standalone Windows executable and installer.
REM

setlocal enabledelayedexpansion

echo ╔════════════════════════════════════════╗
echo ║  KERNEL Build Script                   ║
echo ║  Windows Executable Builder            ║
echo ╚════════════════════════════════════════╝
echo.

REM Check Python
python --version >nul 2>&1
if errorlevel 1 (
    echo ERROR: Python not found. Install Python 3.9+ first.
    exit /b 1
)

echo [1/5] Installing build dependencies...
pip install -r requirements-build.txt -q
if errorlevel 1 (
    echo ERROR: Failed to install build dependencies
    exit /b 1
)

echo [2/5] Building with PyInstaller...
pyinstaller kernel.spec --distpath dist --buildpath build -y
if errorlevel 1 (
    echo ERROR: PyInstaller build failed
    exit /b 1
)

echo [3/5] Creating installer directory...
if not exist "dist\KERNEL_installer" mkdir dist\KERNEL_installer
xcopy dist\kernel dist\KERNEL_installer\kernel /E /I /Y >nul

echo [4/5] Creating portable ZIP...
cd dist
if exist KERNEL_windows_latest.zip del KERNEL_windows_latest.zip
powershell -Command "Add-Type -AssemblyName System.IO.Compression.FileSystem; [System.IO.Compression.ZipFile]::CreateFromDirectory('KERNEL_installer', 'KERNEL_windows_latest.zip')"
cd ..

echo [5/5] Cleanup...
rmdir /S /Q build >nul 2>&1

echo.
echo ╔════════════════════════════════════════╗
echo ║  Build Complete!                       ║
echo ╠════════════════════════════════════════╣
echo ║  Output:                               ║
echo ║  - dist\kernel\               (exe)    ║
echo ║  - dist\KERNEL_windows_latest.zip      ║
echo ║                                        ║
echo ║  Next: Share the ZIP file!             ║
echo ╚════════════════════════════════════════╝
echo.

pause
