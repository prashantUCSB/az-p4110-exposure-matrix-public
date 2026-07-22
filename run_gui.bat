@echo off
cd /d "%~dp0"
start "" /B ".venv\Scripts\pythonw.exe" app_gui.py > gui_error.log 2>&1
