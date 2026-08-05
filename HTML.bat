@echo off
chcp 65001 >nul

set "ROOT=%~dp0livevtuber"
set "FRONTEND=%ROOT%\frontend"
set "FRONTEND_PORT=3000"

where npm >nul 2>nul
if errorlevel 1 (
    echo npm was not found. Please install Node.js first.
    exit /b 1
)

set "PYTHON_CMD="
where py >nul 2>nul
if not errorlevel 1 (
    py -3.11 -c "import sys; raise SystemExit(0 if sys.version_info[:2] == (3, 11) else 1)" >nul 2>nul
    if not errorlevel 1 set "PYTHON_CMD=py -3.11"
)

if not defined PYTHON_CMD (
    where python >nul 2>nul
    if not errorlevel 1 (
        python -c "import sys; raise SystemExit(0 if sys.version_info[:2] == (3, 11) else 1)" >nul 2>nul
        if not errorlevel 1 set "PYTHON_CMD=python"
    )
)

if not defined PYTHON_CMD (
    echo Python 3.11 was not found. This release supports Python 3.11 only.
    exit /b 1
)

if not exist "%ROOT%\.env" (
    echo Missing %ROOT%\.env
    echo Copy %ROOT%\.env.example to .env and fill in your local credentials.
)

start "LiveVTuber Frontend" cmd /k "cd /d ""%FRONTEND%"" && npm run dev -- --host 127.0.0.1 --port %FRONTEND_PORT%"
timeout /t 2 /nobreak >nul
start "LiveVTuber Backend" cmd /k "cd /d ""%ROOT%"" && set PYTHONIOENCODING=utf-8 && set PYTHONUTF8=1 && %PYTHON_CMD% -X utf8 server.py"
