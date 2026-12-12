@echo off
setlocal
cd /d "%~dp0"

if not exist .venv (
    echo Creating virtual environment...
    python -m venv .venv || goto :fail
)

echo Installing PyInstaller...
.venv\Scripts\python.exe -m pip install --disable-pip-version-check --quiet --upgrade pip || goto :fail
.venv\Scripts\python.exe -m pip install --disable-pip-version-check --quiet pyinstaller || goto :fail

echo Drawing icons...
.venv\Scripts\python.exe gen_icons.py || goto :fail

echo Building SleepToggle.exe...
.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onedir --windowed ^
    --name SleepToggle ^
    --icon assets\sleep_allowed.ico ^
    --add-data "assets;assets" ^
    main.py || goto :fail

echo.
echo Done: %~dp0dist\SleepToggle\SleepToggle.exe
pause
exit /b 0

:fail
echo.
echo Build failed.
pause
exit /b 1
