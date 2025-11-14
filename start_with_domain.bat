@echo off
echo Starting RCS with Public Domain...
echo.

REM Start RCS web server in background
start /B cmd /c "cd /d D:\RCS && .venv\Scripts\activate.bat && python web_app.py"

echo ⏳ Waiting for RCS server to start...
timeout /t 5 /nobreak >nul

REM Start Ngrok tunnel
echo 🌐 Starting Ngrok tunnel...
ngrok http 5000

pause