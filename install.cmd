@echo off
rem Installe MusicSync sous Windows (Python 3.10+ et Google Chrome requis).
py -3 -m venv "%USERPROFILE%\.musicsync\venv"
"%USERPROFILE%\.musicsync\venv\Scripts\python.exe" -m pip install -q -r "%~dp0requirements.txt"
pause
