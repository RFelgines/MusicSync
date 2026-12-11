@echo off
chcp 65001 >nul
"%USERPROFILE%\.musicsync\venv\Scripts\python.exe" "%~dp0musicsync.py" ajouter
pause
