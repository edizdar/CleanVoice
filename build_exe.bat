@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\pyinstaller.exe" (
    echo PyInstaller not found in .venv.
    exit /b 1
)
".venv\Scripts\pyinstaller.exe" --noconfirm --clean CleanVoice.spec
if %ERRORLEVEL% neq 0 (
    echo Build failed!
    exit /b %ERRORLEVEL%
)
echo Build complete: dist\CleanVoice.exe
