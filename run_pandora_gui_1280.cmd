@echo off
cd /d "%~dp0"
cd /d "%~dp0"
call "%~dp0.venv\Scripts\activate.bat"
set PANDORA_UI_WIDTH=1280
set PANDORA_UI_HEIGHT=720
python -m pandora gui
