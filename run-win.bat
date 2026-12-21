@echo off
rem Launch the Henon browser with the project virtual environment.
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" Henon\Main.py
) else (
    python Henon\Main.py
)
pause
