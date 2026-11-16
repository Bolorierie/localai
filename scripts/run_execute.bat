@echo off
cd /d "%~dp0\.."
call venv\Scripts\activate
python scripts\organize_downloads.py --execute %*
pause
