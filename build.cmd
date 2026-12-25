@echo off
rem Builds the desktop installer on Windows. Same options as build.py:  build.cmd
cd /d "%~dp0"
where py >nul 2>nul && (py -3 build.py %* & exit /b)
where python >nul 2>nul && (python build.py %* & exit /b)
echo Python 3.10 or newer is needed: https://www.python.org/downloads/
exit /b 1
