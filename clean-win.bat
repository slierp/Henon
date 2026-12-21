@echo off
rem Remove Python build artefacts from the project.
cd /d "%~dp0"
del /q Henon\*.c 2>nul
del /q Henon\*.pyc 2>nul
del /q Henon\*.pyd 2>nul
rmdir /s /q Henon\build 2>nul
rmdir /s /q Henon\dist 2>nul
rmdir /s /q Henon\Henon.egg-info 2>nul
rmdir /s /q Henon\__pycache__ 2>nul
for /d /r %%d in (__pycache__) do rmdir /s /q "%%d" 2>nul
pause
