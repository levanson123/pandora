@echo off
cd /d "%~dp0"
call "%~dp0.venv\Scripts\activate.bat"
set PANDORA_UI_WIDTH=1366
set PANDORA_UI_HEIGHT=768
python -m pandora gui
