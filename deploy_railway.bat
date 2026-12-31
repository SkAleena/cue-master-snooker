@echo off
cd /d "%~dp0"
title Cue Master Snooker Academy - Railway Deploy

echo ============================================================
echo   Cue Master Snooker Academy - Deploy to Railway
echo ============================================================
echo.

where npm >nul 2>nul
if errorlevel 1 (
    echo [!] Node.js / npm is NOT installed.
    echo     Install LTS from https://nodejs.org , then run this file again.
    echo.
    pause
    exit /b 1
)

where railway >nul 2>nul
if errorlevel 1 (
    echo [1/7] Installing Railway CLI...
    call npm install -g @railway/cli
    if errorlevel 1 (
        echo [!] Could not install Railway CLI.
        pause
        exit /b 1
    )
) else (
    echo [1/7] Railway CLI already installed.
)

echo.
echo [2/7] Logging in to Railway - browser will open...
call railway login
if errorlevel 1 goto fail

echo.
echo [3/7] Creating project ^(choose "Create a new project" if asked^)...
call railway init
if errorlevel 1 goto fail

echo.
echo [4/7] Adding MySQL database and web service...
call railway add --database mysql
if errorlevel 1 goto fail
call railway add --service cue-master-web --variables "AUTO_INIT_DB=1"
if errorlevel 1 goto fail
call railway service link cue-master-web
if errorlevel 1 goto fail

echo.
set /p OWNER_PWD="Choose your OWNER PASSWORD (min 10 chars): "
if "%OWNER_PWD%"=="" goto fail
for /f "delims=" %%S in ('python -c "import secrets; print(secrets.token_hex(32))"') do set SECRET=%%S

echo.
echo [5/7] Setting environment variables...
call railway variables set -s cue-master-web MYSQL_HOST="${{MySQL.MYSQL_HOST}}" MYSQL_PORT="${{MySQL.MYSQL_PORT}}" MYSQL_DATABASE="${{MySQL.MYSQL_DATABASE}}" MYSQL_USER="${{MySQL.MYSQL_USER}}" MYSQL_PASSWORD="${{MySQL.MYSQL_PASSWORD}}"
call railway variables set -s cue-master-web SECRET_KEY="%SECRET%" FLASK_ENV=production FLASK_DEBUG=0 OWNER_USERNAME=owner OWNER_PASSWORD="%OWNER_PWD%" OWNER_FULL_NAME="Club Owner" CLUB_NAME="Cue Master Snooker Academy" CLUB_PHONE="+91 91755 55917" CLUB_ADDRESS="Saat Rasta, Near Karigar Petrol Pump, Behind Maxx Hospital, Solapur" CLUB_HOURS="10:00 AM - 10:00 PM" CLUB_TAGLINE="Learn.Practice.Excel" HOURLY_RATE_INR=300 WHATSAPP_ENABLED=0 AUTO_INIT_DB=1
if errorlevel 1 goto fail

echo.
echo [6/7] Uploading and starting the website...
call railway up
if errorlevel 1 goto fail

echo.
echo [7/7] Getting your public link...
set RAILWAY_DOMAIN=
for /f "tokens=*" %%D in ('railway domain ^| findstr /i "https://"') do set RAILWAY_DOMAIN=%%D
if not "%RAILWAY_DOMAIN%"=="" (
    call railway variables set -s cue-master-web BASE_URL="%RAILWAY_DOMAIN%"
)

echo.
echo ============================================================
echo   DONE!
if not "%RAILWAY_DOMAIN%"=="" (
    echo   Share this link with customers:
    echo   %RAILWAY_DOMAIN%
    echo.
    echo   Owner Login: %RAILWAY_DOMAIN%/owner/login
) else (
    echo   Run: railway domain   to see your link, then set BASE_URL
)
echo   Owner username: owner
echo   Owner password: the one you typed above
echo ============================================================
echo.
echo If MySQL variables were not linked automatically, open railway.app
echo -^> your project -^> MySQL -^> Variables -^> "Share variables with app service".
echo.
pause
exit /b 0

:fail
echo.
echo [!] A step failed. Read the message above and run this file again.
pause
exit /b 1
