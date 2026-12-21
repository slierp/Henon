@echo off
rem Profile the Henon browser with the project virtual environment.
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m cProfile -s tottime Henon\Main.py
) else (
    python -m cProfile -s tottime Henon\Main.py
)
pause
