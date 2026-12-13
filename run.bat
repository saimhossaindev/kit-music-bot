@echo off
title Kit Music Bot
cd /d %~dp0
call venv\Scripts\activate.bat
:loop
python bot.py
echo.
echo Bot stopped. Restarting in 5 seconds... (close window to stop)
timeout /t 5 >nul
goto loop
