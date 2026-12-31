@echo off
cd /d "%~dp0"
title Cue Master Snooker Academy
if not exist ".env" (
    echo First-time setup: configuring MySQL database and owner account...
    echo.
    python setup_db.py
    if errorlevel 1 (
        echo.
        echo Setup did not complete. Check the messages above and try again.
        pause
        exit /b 1
    )
)
echo.
echo Starting Cue Master Snooker Academy at http://127.0.0.1:5000
echo Press Ctrl+C to stop the server.
echo.
python app.py
pause
