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

where python >nul 2>nul
if errorlevel 1 (
    echo python was not found. Please install Python first.
    exit /b 1
)

if not exist "%ROOT%\.env" (
    echo Missing %ROOT%\.env
    echo Copy %ROOT%\.env.example to .env and fill in your local credentials.
)

start "LiveVTuber Frontend" cmd /k "cd /d ""%FRONTEND%"" && npm run dev -- --host 127.0.0.1 --port %FRONTEND_PORT%"
timeout /t 2 /nobreak >nul
start "LiveVTuber Backend" cmd /k "cd /d ""%ROOT%"" && set PYTHONIOENCODING=utf-8 && set PYTHONUTF8=1 && python -X utf8 server.py"
