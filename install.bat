@echo off
title Kit Music Bot - Installer
cd /d %~dp0
echo ============================================
echo   Kit Music Bot - one-time installer
echo ============================================
echo.
where python >nul 2>nul
if errorlevel 1 (
  echo Python not found. Installing Python with winget...
  winget install -e --id Python.Python.3.12 --accept-source-agreements --accept-package-agreements
  echo.
  echo Python installed. Close this window and run install.bat again.
  pause
  exit
)
where ffmpeg >nul 2>nul
if errorlevel 1 (
  echo FFmpeg not found. Installing FFmpeg with winget...
  winget install -e --id Gyan.FFmpeg --accept-source-agreements --accept-package-agreements
  echo FFmpeg installed. If the bot cannot find it later, restart your PC once.
)
echo Creating virtual environment...
python -m venv venv
call venv\Scripts\activate.bat
echo Installing libraries...
python -m pip install --upgrade pip
pip install -r requirements.txt
if not exist .env (
  copy .env.example .env >nul
  echo.
  echo Created .env - opening it in Notepad.
  echo Paste your Discord bot token after DISCORD_TOKEN=
  echo Optional: paste Spotify keys too. Then save and close Notepad.
  start notepad .env
)
echo.
echo Install finished. Now double-click run.bat to start the bot.
pause
