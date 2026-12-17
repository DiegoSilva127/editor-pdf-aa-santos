@echo off
setlocal
set "EXE=%~dp0dist\Editor PDF AA Santos\Editor PDF AA Santos.exe"
if exist "%EXE%" (
    start "" "%EXE%" %*
) else (
    "%~dp0.venv\Scripts\pythonw.exe" "%~dp0app_main.py" %*
)
