@echo off
echo ==========================================
echo 🌐 Setting up FREE domain for RCS Filter
echo ==========================================
echo.
echo Step 1: Download Ngrok
echo Go to: https://ngrok.com/download
echo Download the Windows version
echo.
echo Step 2: Sign up for free account
echo Go to: https://dashboard.ngrok.com/signup
echo Get your auth token
echo.
echo Step 3: Setup Ngrok
echo Extract ngrok.exe to this folder (D:\RCS)
echo Run: ngrok authtoken YOUR_TOKEN_HERE
echo.
echo Step 4: Start RCS + Ngrok
echo 1. Run: start_rcs_web.bat
echo 2. Run: ngrok http 5000
echo.
echo You'll get a public URL like: https://abc123.ngrok.io
echo Share this URL with anyone worldwide!
echo.
pause