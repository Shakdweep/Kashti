@echo off
cd /d "D:\RCS"
call .venv\Scripts\activate.bat

echo ==========================================
echo 🚀 Starting RCS Filtering Web Interface...
echo ==========================================

REM Start the web server in background
start /B python web_app.py

REM Wait 3 seconds for server to start
timeout /t 3 /nobreak >nul

echo ✅ Web server started!
echo 🌐 Opening browser to http://172.16.50.142:5000

REM Open Chrome automatically
start chrome "http://172.16.50.142:5000"

echo.
echo ✨ RCS Web Interface is now running!
echo 📱 Share this link with friends: http://172.16.50.142:5000
echo ⏹️  To stop: Close this window or press Ctrl+C
echo.
pause