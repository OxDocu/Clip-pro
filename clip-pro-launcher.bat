@echo off
rem Klik dua kali clip-pro-launcher.bat untuk membuka tampilan Clip-Pro (mode project).
cd /d %~dp0
if exist venv\Scripts\activate.bat call venv\Scripts\activate.bat
python project_app.py
pause
